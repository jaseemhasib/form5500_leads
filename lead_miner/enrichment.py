import re
from concurrent.futures import ThreadPoolExecutor, as_completed

from sqlalchemy import text

from .config import settings
from .db import get_engine, initialize_lead_miner_tables, json_dumps, utc_now
from .linkedin_bridge import bridge_company_from_profiles
from .search import (
    SerpApiBudget,
    address_site_query,
    best_search_result,
    linkedin_company_query,
    linkedin_people_query,
    load_cache,
    official_site_query,
    targeted_linkedin_people_query,
)
from .verify import verify_website


SUPPORT_TITLE_RE = re.compile(
    r"\b("
    r"assistant to|executive assistant|administrative assistant|assistant vice president|"
    r"assistant manager|coordinator|specialist|analyst|supervisor|accountant|estimator|"
    r"buyer|technician|programmer|barge master"
    r")\b",
    re.I,
)

FUNCTION_TERMS = (
    "finance", "financial", "accounting", "controller", "treasurer", "hr",
    "human resources", "people", "benefits", "talent", "operations", "revenue",
    "sales", "business development", "commercial", "it", "technology", "data",
    "analytics", "digital",
)

COMPANY_TOKEN_STOPWORDS = {
    "THE", "AND", "INC", "LLC", "LTD", "CO", "CORP", "CORPORATION", "COMPANY",
    "GROUP", "HOLDINGS", "HOLDING", "LP", "LLP", "PLC", "USA", "US",
}

TITLE_EMPLOYER_RE = re.compile(r"\s+(?:at|@)\s+", re.I)
CURRENT_ROLE_RE = re.compile(
    r"\b(present|current|currently|serves as|is the|now)\b|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4}\s*[-–]\s*present\b|"
    r"\b\d{4}\s*[-–]\s*present\b",
    re.I,
)
DISQUALIFYING_STATUS_RE = re.compile(r"\b(retired|former|previously|past role|ex-)\b", re.I)
ROLE_PHRASE_RE = re.compile(
    r"\b("
    r"chief executive officer|chief financial officer|chief operating officer|chief operations officer|"
    r"chief revenue officer|chief commercial officer|chief people officer|chief human resources officer|"
    r"chief technology officer|chief information officer|ceo|cfo|coo|cro|chro|cto|cio|"
    r"founder|co-founder|owner|principal|managing partner|managing director|"
    r"chairman|chairwoman|chair|president|senior vice president|sr\.? vice president|"
    r"executive vice president|evp|vice[\s-]?president|vp|controller|treasurer|"
    r"director of finance|finance director|corporate controller|head of [a-z &]+|director [a-z &]+|director of [a-z &]+"
    r")\b",
    re.I,
)
HYPHEN_TRANSLATION = str.maketrans({
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
})

ROLE_PRIORITY = {
    "Founder/Owner": 100,
    "CEO": 95,
    "Chair": 94,
    "President": 92,
    "CFO": 90,
    "COO": 88,
    "CHRO": 86,
    "CRO": 84,
    "CTO/CIO": 82,
    "Finance": 78,
    "HR/People": 76,
    "Revenue": 74,
    "Technology": 72,
    "Operations": 70,
    "VP": 68,
    "Director": 62,
    "Senior Manager": 50,
    "Senior": 40,
    "Support/Admin": 0,
}

EXECUTIVE_BUCKETS = {
    "Founder/Owner", "CEO", "Chair", "President", "CFO", "COO", "CHRO", "CRO", "CTO/CIO",
}

SENIOR_FALLBACK_BUCKETS = {
    "VP", "Finance", "HR/People", "Revenue", "Technology", "Operations", "Director",
    "Senior Manager",
}

ROLE_TYPE_BY_FUNCTION = {
    "Founder/Owner": "executive",
    "CEO": "executive",
    "Chair": "executive",
    "President": "executive",
    "CFO": "executive",
    "COO": "executive",
    "CHRO": "executive",
    "CRO": "executive",
    "CTO/CIO": "executive",
    "Finance": "accounting",
    "HR/People": "hr",
    "Revenue": "sales_revenue",
    "Technology": "engineering_technology",
    "Operations": "operations",
    "VP": "executive",
    "Director": "functional_leadership",
    "Senior Manager": "functional_leadership",
}

PEOPLE_ROLE_GROUPS = (
    "chief_executive",
    "finance",
    "operations",
    "technology",
    "people",
    "revenue",
)

ROLE_GROUP_BUCKETS = {
    "chief_executive": {"Founder/Owner", "CEO", "President", "Chair"},
    "finance": {"CFO", "Finance"},
    "operations": {"COO", "Operations"},
    "technology": {"CTO/CIO", "Technology"},
    "people": {"CHRO", "HR/People"},
    "revenue": {"CRO", "Revenue"},
}

THIRD_PARTY_ADDRESS_PAGE_RE = re.compile(
    r"\b("
    r"association|member|members|board|directors|past chair|chairmen|chairman|directory|"
    r"listing|profile|jobs|job|career|careers|hiring|review|reviews|pdf"
    r")\b",
    re.I,
)


def parse_linkedin_title(raw_title):
    title = (raw_title or "").replace(" | LinkedIn", "").replace(" - LinkedIn", "").strip()
    parts = [part.strip() for part in title.split(" - ") if part.strip()]
    if not parts:
        return "", ""
    person_name = parts[0]
    role_title = " - ".join(parts[1:]) if len(parts) > 1 else ""
    return person_name, role_title


def normalize_role_text(value):
    return " ".join((value or "").translate(HYPHEN_TRANSLATION).split())


def split_role_and_employer(role_title):
    normalized = normalize_role_text(role_title)
    parts = TITLE_EMPLOYER_RE.split(normalized, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    return normalized, ""


def role_type_for_function(function_bucket):
    return ROLE_TYPE_BY_FUNCTION.get(function_bucket, "other")


def derive_role_from_snippet(candidate, role_title, snippet):
    if has_target_person_title(role_title):
        return role_title

    pieces = re.split(r"\s*[·|;]\s*", normalize_role_text(snippet or ""))
    for piece in pieces[:4]:
        match = ROLE_PHRASE_RE.search(piece)
        if not match:
            continue
        if re.search(r"\s+(at|@)\s+", piece, re.I):
            _, employer_fragment = split_role_and_employer(piece)
            if company_evidence_ratio(candidate, employer_fragment) > 0:
                return piece.strip()

    return role_title


def title_text(role_title):
    role_fragment, _ = split_role_and_employer(role_title)
    return role_fragment.lower()


def has_support_title(role_title):
    role_fragment, _ = split_role_and_employer(role_title)
    return bool(SUPPORT_TITLE_RE.search(role_fragment))


def has_c_suite_title(role_title, bucket=None):
    text = title_text(role_title)
    checks = {
        "CEO": (
            r"\bceo\b", r"\bchief executive\b", r"\bchief executive officer\b",
        ),
        "CFO": (
            r"\bcfo\b", r"\bchief financial\b", r"\bchief finance\b",
        ),
        "COO": (
            r"\bcoo\b", r"\bchief operating\b", r"\bchief operations\b",
        ),
        "CRO": (
            r"\bcro\b", r"\bchief revenue\b", r"\bchief commercial\b", r"\bchief sales\b",
        ),
        "CHRO": (
            r"\bchro\b", r"\bchief human resources\b", r"\bchief people\b", r"\bchief talent\b",
        ),
        "CTO/CIO": (
            r"\bcto\b", r"\bcio\b", r"\bchief technology\b", r"\bchief information\b",
            r"\bchief digital\b",
        ),
    }
    buckets = [bucket] if bucket else checks.keys()
    return any(re.search(pattern, text) for name in buckets for pattern in checks[name])


def has_function_term(role_title):
    text = title_text(role_title)
    return any(term in text for term in FUNCTION_TERMS)


def has_founder_owner_title(role_title):
    text = title_text(role_title)
    if re.search(r"\b(co[- ]?founder|founder)\b", text):
        return True
    if re.fullmatch(r"(?:co[- ]?)?owner", text):
        return True
    return bool(
        re.search(r"\bfounder\s*(?:/|and)?\s*owner\b", text)
        or re.search(r"\bowner\s*(?:/|and)?\s*founder\b", text)
    )


def has_midlevel_owner_title(role_title):
    return bool(re.search(r"\bproduct\s+owner\b", title_text(role_title)))


def classify_role(role_title, snippet=""):
    text = title_text(role_title)
    if has_support_title(role_title):
        return "Support/Admin"
    if has_midlevel_owner_title(role_title):
        return "Senior"
    if has_founder_owner_title(role_title) or re.search(r"\b(principal|managing partner|partner)\b", text):
        return "Founder/Owner"
    if has_c_suite_title(role_title, "CEO"):
        return "CEO"
    if re.search(r"\b(chairman|chairwoman|chair)\b", text):
        return "Chair"
    if has_c_suite_title(role_title, "CFO"):
        return "CFO"
    if has_c_suite_title(role_title, "COO"):
        return "COO"
    if has_c_suite_title(role_title, "CHRO"):
        return "CHRO"
    if has_c_suite_title(role_title, "CRO"):
        return "CRO"
    if has_c_suite_title(role_title, "CTO/CIO"):
        return "CTO/CIO"
    if re.search(r"\b(svp|evp|senior vice president|sr\.? vice president|vice[\s-]?president|vp)\b", text):
        return "VP"
    if re.search(r"\bpresident\b", text):
        return "President"
    if re.search(r"\b(controller|treasurer|director of finance|finance director|accounting director)\b", text):
        return "Finance"
    if re.search(r"\b(hr|human resources|people|benefits|talent)\b", text):
        return "HR/People"
    if re.search(r"\b(revenue|sales|business development|commercial)\b", text):
        return "Revenue"
    if re.search(r"\b(it|technology|information technology|data|analytics|digital)\b", text):
        return "Technology"
    if re.search(r"\b(operations|general manager|head of operations)\b", text):
        return "Operations"
    if re.search(r"\b(managing director|senior director|sr\.? director|director|head of)\b", text):
        return "Director"
    if re.search(r"\b(senior manager|sr\.? manager)\b", text) and has_function_term(role_title):
        return "Senior Manager"
    if re.search(r"\b(senior executive|sr\.? executive)\b", text):
        return "Senior"
    return "Senior"


def is_decision_maker(role_title, snippet=""):
    return classify_role(role_title, snippet) not in {"Support/Admin", "Senior"}


def has_target_person_title(role_title, snippet=""):
    if not role_title or has_support_title(role_title):
        return False
    if has_midlevel_owner_title(role_title):
        return False
    text = title_text(role_title)
    if has_c_suite_title(role_title):
        return True
    patterns = (
        r"\b(principal|managing partner|partner)\b",
        r"\b(chairman|chairwoman|chair)\b",
        r"\b(managing director|general manager)\b",
        r"\b(svp|evp|senior vice president|sr\.? vice president|vice[\s-]?president|vp)\b",
        r"\bpresident\b",
        r"\b(head of|director|senior director|sr\.? director)\b",
        r"\b(controller|treasurer|general manager)\b",
    )
    if has_founder_owner_title(role_title):
        return True
    if any(re.search(pattern, text) for pattern in patterns):
        return True
    return bool(re.search(r"\b(senior manager|sr\.? manager)\b", text) and has_function_term(role_title))


def has_company_evidence(candidate, role_title, snippet=""):
    text = f"{role_title} {snippet}".upper()
    tokens = company_tokens(candidate)
    if not tokens:
        return False
    return any(token_in_text(token, text) for token in tokens)


def company_tokens(candidate):
    return [
        token
        for token in (candidate.get("normalized_company_name") or "").split()
        if len(token) > 2 and token not in COMPANY_TOKEN_STOPWORDS
    ]


def token_variants(token):
    variants = {token}
    if token.endswith("S") and len(token) > 4:
        variants.add(token[:-1])
    return variants


def token_in_text(token, text):
    upper_text = (text or "").upper()
    return any(re.search(rf"\b{re.escape(variant)}\b", upper_text) for variant in token_variants(token))


def company_evidence_ratio(candidate, text):
    tokens = company_tokens(candidate)
    if not tokens:
        return 0.0
    matches = [token for token in tokens if token_in_text(token, text)]
    return len(matches) / len(tokens)


def has_company_evidence_in_title(candidate, role_title):
    _, employer_fragment = split_role_and_employer(role_title)
    return company_evidence_ratio(candidate, employer_fragment or role_title) > 0


def title_points_to_other_company(candidate, role_title):
    _, employer_fragment = split_role_and_employer(role_title)
    if not employer_fragment:
        return False
    return not has_company_evidence_in_title(candidate, role_title)


def has_disqualifying_status(role_title, snippet):
    return bool(DISQUALIFYING_STATUS_RE.search(f"{role_title} {snippet}"))


def has_current_target_company_evidence(candidate, role_title, snippet):
    _, employer_fragment = split_role_and_employer(role_title)
    if employer_fragment and company_evidence_ratio(candidate, employer_fragment) > 0:
        return True
    if company_evidence_ratio(candidate, snippet) == 0:
        return False
    return has_current_role_language(snippet)


def person_priority(row):
    function_bucket = row.get("function_bucket") or "Senior"
    priority = ROLE_PRIORITY.get(function_bucket, 1)
    confidence = float(row.get("confidence") or 0)
    return priority, confidence


def seniority_bucket_for_function(function_bucket):
    if function_bucket in EXECUTIVE_BUCKETS:
        return "executive"
    if function_bucket in SENIOR_FALLBACK_BUCKETS:
        return "senior_fallback"
    return "other"


def title_confidence_points(function_bucket):
    if function_bucket in {"Founder/Owner", "CEO", "Chair", "President", "CFO", "COO", "CHRO", "CRO", "CTO/CIO"}:
        return 35
    if function_bucket in {"VP", "Finance", "HR/People", "Revenue", "Technology", "Operations"}:
        return 30
    if function_bucket == "Director":
        return 25
    if function_bucket == "Senior Manager":
        return 18
    return 8


def has_current_role_language(snippet):
    text = (snippet or "").lower()
    return bool(CURRENT_ROLE_RE.search(text))


def location_evidence_points(candidate, role_title, snippet):
    text = f"{role_title} {snippet}".upper()
    points = 0
    city = (candidate.get("city") or "").upper()
    state = (candidate.get("state") or "").upper()
    if city and city in text:
        points += 6
    if state and re.search(rf"\b{re.escape(state)}\b", text):
        points += 4
    return min(points, 10)


def contact_confidence(candidate, result, role_title, function_bucket):
    snippet = result.get("snippet", "")
    score = 0.0

    score += title_confidence_points(function_bucket)

    title_ratio = company_evidence_ratio(candidate, role_title)
    snippet_ratio = company_evidence_ratio(candidate, snippet)
    if title_ratio >= 0.75:
        score += 30
    elif title_ratio > 0:
        score += 22
    elif snippet_ratio >= 0.75 and has_current_role_language(snippet):
        score += 24
    elif snippet_ratio > 0 and has_current_role_language(snippet):
        score += 18
    elif snippet_ratio > 0:
        score += 10

    if result.get("url") and "linkedin.com/in/" in result.get("url", ""):
        score += 10

    score += location_evidence_points(candidate, role_title, snippet)

    retrieval_score = float(result.get("score") or 0)
    score += min(retrieval_score, 100) * 0.15

    text = f"{role_title} {snippet}".lower()
    if has_support_title(role_title):
        score -= 60
    if title_points_to_other_company(candidate, role_title):
        score -= 60
    if "retired" in text or "former" in text:
        score -= 15
    if function_bucket == "Senior":
        score -= 20

    if title_ratio == 0:
        score = min(score, 85)
    if title_ratio == 0 and not has_current_role_language(snippet):
        score = min(score, 70)
    if snippet_ratio == 0 and title_ratio == 0:
        score = min(score, 45)

    return round(max(0.0, min(100.0, score)), 2)


def contact_rows_for_results(candidate, people_results, now=None, max_contacts=5):
    now = now or utc_now()
    executive_rows = []
    fallback_rows = []
    seen = set()
    for result in people_results:
        url = result.get("url")
        if not url or "linkedin.com/in/" not in url:
            continue
        if url in seen:
            continue
        seen.add(url)

        person_name, role_title = parse_linkedin_title(result.get("title", ""))
        if not person_name:
            continue
        snippet = result.get("snippet", "")
        role_title = derive_role_from_snippet(candidate, role_title, snippet)
        if not has_target_person_title(role_title, snippet):
            continue
        if title_points_to_other_company(candidate, role_title):
            continue
        if has_disqualifying_status(role_title, snippet):
            continue
        if not has_current_target_company_evidence(candidate, role_title, snippet):
            continue
        if not has_company_evidence(candidate, role_title, snippet):
            continue
        function_bucket = classify_role(role_title, snippet)
        if function_bucket == "Support/Admin":
            continue
        seniority_bucket = seniority_bucket_for_function(function_bucket)
        if seniority_bucket == "other":
            continue
        confidence = contact_confidence(candidate, result, role_title, function_bucket)
        if confidence < 60:
            continue
        row = {
            "candidate_id": candidate["candidate_id"],
            "run_id": candidate["run_id"],
            "person_name": person_name,
            "title": role_title,
            "seniority_bucket": seniority_bucket,
            "function_bucket": function_bucket,
            "role_type": role_type_for_function(function_bucket),
            "role_type_manual": None,
            "linkedin_profile_url": url,
            "email": None,
            "phone": None,
            "contact_source_url": url,
            "source_snippet": result.get("snippet", ""),
            "confidence": confidence,
            "is_decision_maker": is_decision_maker(role_title, snippet),
            "created_at": now,
        }
        if seniority_bucket == "executive":
            executive_rows.append(row)
        else:
            fallback_rows.append(row)

    executive_rows.sort(key=person_priority, reverse=True)
    fallback_rows.sort(key=person_priority, reverse=True)
    return (executive_rows + fallback_rows)[:max_contacts]


def missing_people_role_groups(contact_rows):
    filled_buckets = {row.get("function_bucket") for row in contact_rows}
    return [
        role_group
        for role_group in PEOPLE_ROLE_GROUPS
        if not (ROLE_GROUP_BUCKETS[role_group] & filled_buckets)
    ]


def merge_search_results(*result_lists):
    merged = []
    seen = set()
    for result_list in result_lists:
        for result in result_list or []:
            url = result.get("url")
            if not url or url in seen:
                continue
            seen.add(url)
            merged.append(result)
    return merged


def candidates_for_run(engine, run_id, limit=None, only_missing=False):
    params = {"run_id": run_id}
    missing_join = ""
    missing_where = ""
    if only_missing:
        missing_join = "LEFT JOIN company_enrichment ce ON ce.candidate_id = cc.candidate_id"
        missing_where = "AND ce.candidate_id IS NULL"
    limit_sql = ""
    if limit:
        params["limit"] = limit
        limit_sql = "LIMIT :limit"

    query = text(
        f"""
        SELECT cc.*
        FROM company_candidates cc
        {missing_join}
        WHERE cc.run_id = :run_id
        {missing_where}
        ORDER BY cc.plan_assets_per_employee DESC
        {limit_sql}
        """
    )
    with engine.connect() as conn:
        return [dict(row._mapping) for row in conn.execute(query, params)]


def upsert_enrichment(engine, candidate, payload):
    now = utc_now()
    params = {
        "candidate_id": candidate["candidate_id"],
        "run_id": candidate["run_id"],
        "website_url": payload.get("website_url"),
        "website_confidence": payload.get("website_confidence"),
        "website_source_query": payload.get("website_source_query"),
        "website_source_url": payload.get("website_source_url"),
        "candidate_website_url": payload.get("candidate_website_url"),
        "official_website_status": payload.get("official_website_status"),
        "verification_evidence_json": json_dumps(payload.get("verification_evidence", {})),
        "linkedin_company_url": payload.get("linkedin_company_url"),
        "linkedin_company_confidence": payload.get("linkedin_company_confidence"),
        "linkedin_company_source": payload.get("linkedin_company_source"),
        "linkedin_company_bridge_evidence_json": json_dumps(payload.get("linkedin_company_bridge_evidence", [])),
        "linkedin_company_review_status": payload.get("linkedin_company_review_status"),
        "linkedin_company_url_manual": payload.get("linkedin_company_url_manual"),
        "linkedin_people_search_url": payload.get("linkedin_people_search_url"),
        "linkedin_people_confidence": payload.get("linkedin_people_confidence"),
        "generic_emails": json_dumps(payload.get("generic_emails", [])),
        "phones": json_dumps(payload.get("phones", [])),
        "evidence_json": json_dumps(payload.get("evidence", {})),
        "serpapi_calls_used": payload.get("serpapi_calls_used", 0),
        "status": payload.get("status", "succeeded"),
        "last_enriched_at": now,
    }
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO company_enrichment (
                    candidate_id, run_id, website_url, website_confidence, website_source_query,
                    website_source_url, candidate_website_url, official_website_status,
                    verification_evidence_json, linkedin_company_url, linkedin_company_confidence,
                    linkedin_company_source, linkedin_company_bridge_evidence_json,
                    linkedin_company_review_status, linkedin_company_url_manual,
                    linkedin_people_search_url, linkedin_people_confidence, generic_emails,
                    phones, evidence_json, serpapi_calls_used, status, last_enriched_at
                )
                VALUES (
                    :candidate_id, :run_id, :website_url, :website_confidence, :website_source_query,
                    :website_source_url, :candidate_website_url, :official_website_status,
                    :verification_evidence_json, :linkedin_company_url, :linkedin_company_confidence,
                    :linkedin_company_source, :linkedin_company_bridge_evidence_json,
                    :linkedin_company_review_status, :linkedin_company_url_manual,
                    :linkedin_people_search_url, :linkedin_people_confidence, :generic_emails,
                    :phones, :evidence_json, :serpapi_calls_used, :status, :last_enriched_at
                )
                ON DUPLICATE KEY UPDATE
                    website_url = VALUES(website_url),
                    website_confidence = VALUES(website_confidence),
                    website_source_query = VALUES(website_source_query),
                    website_source_url = VALUES(website_source_url),
                    candidate_website_url = VALUES(candidate_website_url),
                    official_website_status = VALUES(official_website_status),
                    verification_evidence_json = VALUES(verification_evidence_json),
                    linkedin_company_url = VALUES(linkedin_company_url),
                    linkedin_company_confidence = VALUES(linkedin_company_confidence),
                    linkedin_company_source = VALUES(linkedin_company_source),
                    linkedin_company_bridge_evidence_json = VALUES(linkedin_company_bridge_evidence_json),
                    linkedin_company_review_status = VALUES(linkedin_company_review_status),
                    linkedin_company_url_manual = VALUES(linkedin_company_url_manual),
                    linkedin_people_search_url = VALUES(linkedin_people_search_url),
                    linkedin_people_confidence = VALUES(linkedin_people_confidence),
                    generic_emails = VALUES(generic_emails),
                    phones = VALUES(phones),
                    evidence_json = VALUES(evidence_json),
                    serpapi_calls_used = VALUES(serpapi_calls_used),
                    status = VALUES(status),
                    last_enriched_at = VALUES(last_enriched_at)
                """
            ),
            params,
        )


def replace_contacts(engine, candidate, people_results):
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM executive_contacts WHERE candidate_id = :candidate_id"),
            {"candidate_id": candidate["candidate_id"]},
        )

        rows = contact_rows_for_results(candidate, people_results, now=now)

        if rows:
            conn.execute(
                text(
                    """
                    INSERT INTO executive_contacts (
                        candidate_id, run_id, person_name, title, seniority_bucket, function_bucket,
                        role_type, role_type_manual, linkedin_profile_url, email, phone, contact_source_url, source_snippet,
                        confidence, is_decision_maker, created_at
                    )
                    VALUES (
                        :candidate_id, :run_id, :person_name, :title, :seniority_bucket, :function_bucket,
                        :role_type, :role_type_manual, :linkedin_profile_url, :email, :phone, :contact_source_url, :source_snippet,
                        :confidence, :is_decision_maker, :created_at
                    )
                    """
                ),
                rows,
            )
    return len(rows)


def is_third_party_address_candidate(candidate_result):
    value = " ".join(
        str(candidate_result.get(field) or "")
        for field in ("url", "title", "snippet", "domain")
    )
    return bool(THIRD_PARTY_ADDRESS_PAGE_RE.search(value))


def has_strong_address_fallback_evidence(verification, candidate_result):
    if is_third_party_address_candidate(candidate_result):
        return False
    return (
        bool(verification.get("address_match") or verification.get("zip_match"))
        and bool(verification.get("city_match") or verification.get("state_match"))
        and bool(verification.get("phones") or verification.get("emails"))
    )


def evaluate_website_candidates(
    candidate,
    website_results,
    source_label,
    source_query=None,
    source_url=None,
    allow_address_dba=False,
):
    review_candidate = None
    last_verification = None
    last_candidate_url = None

    max_candidates = max(1, int(settings.website_verify_max_candidates or 5))
    for candidate_result in website_results[:max_candidates]:
        verification = verify_website(candidate_result["url"], candidate)
        last_verification = verification
        last_candidate_url = candidate_result["url"]

        if (
            verification.get("status") == "accepted"
            and verification.get("domain_match_score", 0) == 0
            and candidate_result.get("score", 0) < 90
            and not (allow_address_dba and has_strong_address_fallback_evidence(verification, candidate_result))
        ):
            verification["status"] = "needs_review"
            verification["rejection_reason"] = "weak_official_domain_match"
        if (
            allow_address_dba
            and verification.get("status") == "accepted"
            and verification.get("domain_match_score", 0) == 0
            and not has_strong_address_fallback_evidence(verification, candidate_result)
        ):
            verification["status"] = "needs_review"
            verification["rejection_reason"] = "weak_address_fallback_candidate"

        result_payload = {
            "candidate_website_url": candidate_result["url"],
            "website_source_query": source_query,
            "website_source_url": source_url,
            "official_website_status": verification.get("status"),
            "verification_evidence": verification,
            "website_confidence": candidate_result["score"],
            "website_discovery_source": source_label,
        }

        if verification.get("status") == "needs_review" and review_candidate is None:
            review_candidate = result_payload
        if verification.get("status") == "accepted":
            result_payload.update(
                {
                    "website_url": verification.get("final_url") or candidate_result["url"],
                    "generic_emails": verification.get("emails", []),
                    "phones": verification.get("phones", []),
                }
            )
            return result_payload, review_candidate, last_verification, last_candidate_url

    return None, review_candidate, last_verification, last_candidate_url


def enrich_candidate(candidate, budget, mode="company", cache=None, refresh=False, dry_run=False):
    cache = cache if cache is not None else load_cache()
    payload = {
        "evidence": {},
        "status": "succeeded",
        "serpapi_calls_used": 0,
        "linkedin_company_review_status": "not_reviewed",
    }
    calls_before = budget.calls_used

    if mode != "people-only":
        website_query = official_site_query(candidate)
        best_website, website_results, website_raw = best_search_result(
            candidate,
            query=website_query,
            target_type="website",
            budget=budget,
            cache=cache,
            refresh=refresh,
            dry_run=dry_run,
        )
        payload["website_source_query"] = website_query
        payload["website_source_url"] = website_raw.get("google_url") or ""
        payload["evidence"]["website_results"] = website_results[:5]
        accepted_candidate, review_candidate, verification, candidate_url = evaluate_website_candidates(
            candidate,
            website_results,
            source_label="name_location_search",
            source_query=website_query,
            source_url=website_raw.get("google_url") or "",
        )
        if verification:
            payload["candidate_website_url"] = candidate_url
            payload["verification_evidence"] = verification
            payload["official_website_status"] = verification.get("status")
        if accepted_candidate:
            payload.update(accepted_candidate)

        if (
            mode == "company"
            and not payload.get("website_url")
            and candidate.get("address")
            and budget.can_call(str(candidate["candidate_id"]))
        ):
            address_query = address_site_query(candidate)
            best_address, address_results, address_raw = best_search_result(
                candidate,
                query=address_query,
                target_type="website",
                budget=budget,
                cache=cache,
                refresh=refresh,
                dry_run=dry_run,
            )
            payload["evidence"]["address_website_query"] = address_query
            payload["evidence"]["address_website_results"] = address_results[:5]
            address_accepted, address_review, address_verification, address_candidate_url = evaluate_website_candidates(
                candidate,
                address_results,
                source_label="address_business_search",
                source_query=address_query,
                source_url=address_raw.get("google_url") or "",
                allow_address_dba=True,
            )
            if address_review and review_candidate is None:
                review_candidate = address_review
            if address_accepted:
                payload.update(address_accepted)

        if not payload.get("website_url") and review_candidate:
            payload.update(review_candidate)
        if not payload.get("website_url") and best_website and not review_candidate:
            payload["candidate_website_url"] = best_website["url"]
            payload["official_website_status"] = payload.get("official_website_status") or "rejected"
            payload["website_confidence"] = best_website["score"]

    if mode in {"company", "both"} and budget.can_call(str(candidate["candidate_id"])):
        linkedin_query = linkedin_company_query(candidate)
        best_linkedin, linkedin_results, linkedin_raw = best_search_result(
            candidate,
            query=linkedin_query,
            target_type="linkedin_company",
            budget=budget,
            cache=cache,
            refresh=refresh,
            dry_run=dry_run,
        )
        payload["evidence"]["linkedin_company_query"] = linkedin_query
        payload["evidence"]["linkedin_company_results"] = linkedin_results[:5]
        if best_linkedin:
            payload["linkedin_company_url"] = best_linkedin["url"]
            payload["linkedin_company_confidence"] = best_linkedin["score"]
            payload["linkedin_company_source"] = "serpapi_company_search"
            payload["linkedin_company_review_status"] = "found_from_company_search"

    if mode in {"people", "both", "people-only"} and budget.can_call(str(candidate["candidate_id"])):
        people_query = linkedin_people_query(candidate)
        best_people, people_results, people_raw = best_search_result(
            candidate,
            query=people_query,
            target_type="linkedin_people",
            budget=budget,
            cache=cache,
            refresh=refresh,
            dry_run=dry_run,
        )
        payload["evidence"]["linkedin_people_query"] = people_query
        payload["evidence"]["linkedin_people_results"] = people_results
        if best_people:
            payload["linkedin_people_search_url"] = best_people["url"]
            payload["linkedin_people_confidence"] = best_people["score"]
        combined_people_results = list(people_results)
        contact_rows = contact_rows_for_results(candidate, combined_people_results)

        targeted_searches = []
        if settings.linkedin_people_fill_missing_enabled:
            targeted_queries_used = 0
            for role_group in missing_people_role_groups(contact_rows):
                if targeted_queries_used >= settings.linkedin_people_fill_missing_max_queries:
                    break
                if len(contact_rows) >= 5:
                    break
                if not budget.can_call(str(candidate["candidate_id"])):
                    break
                targeted_query = targeted_linkedin_people_query(candidate, role_group)
                best_targeted, targeted_results, targeted_raw = best_search_result(
                    candidate,
                    query=targeted_query,
                    target_type="linkedin_people",
                    budget=budget,
                    cache=cache,
                    refresh=refresh,
                    dry_run=dry_run,
                )
                targeted_queries_used += 1
                targeted_searches.append(
                    {
                        "role_group": role_group,
                        "reason": "highest_priority_missing_hierarchy_group",
                        "query": targeted_query,
                        "results": targeted_results,
                        "best_url": best_targeted["url"] if best_targeted else None,
                    }
                )
                combined_people_results = merge_search_results(combined_people_results, targeted_results)
                contact_rows = contact_rows_for_results(candidate, combined_people_results)
        missing_role_groups = missing_people_role_groups(contact_rows)

        payload["evidence"]["linkedin_people_targeted_searches"] = targeted_searches
        payload["evidence"]["linkedin_people_missing_role_groups"] = missing_role_groups
        payload["evidence"]["linkedin_people_results"] = combined_people_results
        payload["evidence"]["linkedin_people_selected_contacts"] = [
            {
                "person_name": row.get("person_name"),
                "title": row.get("title"),
                "function_bucket": row.get("function_bucket"),
                "seniority_bucket": row.get("seniority_bucket"),
                "linkedin_profile_url": row.get("linkedin_profile_url"),
                "confidence": row.get("confidence"),
            }
            for row in contact_rows
        ]
        profile_urls = [row["linkedin_profile_url"] for row in contact_rows]
        if profile_urls and not payload.get("linkedin_company_url"):
            if settings.linkedin_profile_bridge_enabled and not dry_run:
                linkedin_company_url, bridge_evidence = bridge_company_from_profiles(
                    profile_urls,
                    company_name=candidate.get("sponsor_name"),
                )
                payload["linkedin_company_bridge_evidence"] = bridge_evidence
                payload["evidence"]["linkedin_company_bridge"] = bridge_evidence
                payload["linkedin_company_source"] = "profile_bridge"
                if linkedin_company_url:
                    payload["linkedin_company_url"] = linkedin_company_url
                    payload["linkedin_company_confidence"] = 75
                    payload["linkedin_company_review_status"] = "found_from_profile"
                else:
                    payload["linkedin_company_review_status"] = "not_found_from_profile"
            else:
                payload["linkedin_company_review_status"] = "profile_bridge_disabled"

    payload["serpapi_calls_used"] = budget.calls_used - calls_before
    return payload


def enrich_run(
    run_id,
    limit=None,
    mode="company",
    only_missing=True,
    refresh=False,
    dry_run=False,
    engine=None,
    verbose=False,
    workers=None,
):
    engine = engine or get_engine()
    initialize_lead_miner_tables(engine)
    candidates = candidates_for_run(engine, run_id, limit=limit, only_missing=only_missing)
    budget = SerpApiBudget()
    cache = load_cache()
    results = []
    worker_count = max(1, int(workers or settings.enrich_workers or 1))

    def process_candidate(index, candidate):
        if verbose:
            print(f"[{index}/{len(candidates)}] Enriching {candidate['sponsor_name']}", flush=True)
        payload = enrich_candidate(
            candidate,
            budget=budget,
            mode=mode,
            cache=cache,
            refresh=refresh,
            dry_run=dry_run,
        )
        if not dry_run:
            upsert_enrichment(engine, candidate, payload)
            if payload.get("evidence", {}).get("linkedin_people_results"):
                replace_contacts(engine, candidate, payload["evidence"]["linkedin_people_results"])
        result = {
            "candidate_id": candidate["candidate_id"],
            "sponsor_name": candidate["sponsor_name"],
            "website_url": payload.get("website_url"),
            "linkedin_company_url": payload.get("linkedin_company_url"),
            "linkedin_people_search_url": payload.get("linkedin_people_search_url"),
            "serpapi_calls_used": payload.get("serpapi_calls_used", 0),
        }
        if verbose:
            print(
                f"[{index}/{len(candidates)}] Done {candidate['sponsor_name']} "
                f"calls={payload.get('serpapi_calls_used', 0)} "
                f"website_status={payload.get('official_website_status')} "
                f"linkedin_status={payload.get('linkedin_company_review_status')}",
                flush=True,
            )
        return result

    if worker_count == 1 or len(candidates) <= 1:
        for index, candidate in enumerate(candidates, start=1):
            results.append(process_candidate(index, candidate))
    else:
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = [
                executor.submit(process_candidate, index, candidate)
                for index, candidate in enumerate(candidates, start=1)
            ]
            for future in as_completed(futures):
                results.append(future.result())

    return {
        "processed": len(results),
        "serpapi_calls_used": budget.calls_used,
        "results": results,
    }
