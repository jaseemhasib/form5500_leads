import hashlib
import json
import os
import re
import threading
import urllib.parse
from datetime import datetime

from .config import settings
from .filtering import normalize_company_name


DIRECTORY_DOMAINS = {
    "linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
    "glassdoor.com", "indeed.com", "yelp.com", "opencorporates.com",
    "buzzfile.com", "dnb.com", "zoominfo.com", "apollo.io", "rocketreach.co",
    "datanyze.com", "crunchbase.com", "bbb.org", "mapquest.com", "yellowpages.com",
    "manta.com", "bizapedia.com", "corporationwiki.com", "chamberofcommerce.com",
    "fmcsa.dot.gov", "safer.fmcsa.dot.gov", "sec.gov", "nytimes.com", "aea.net",
    "sanynj.org", "nucleardirectories.com", "progressiverailroading.com",
    "naics.com", "bubba.ai", "onlyboth.com", "rsiweb.org", "nycforfree.co",
    "airlinesofficespot.com",
}

COMPANY_TOKEN_STOPWORDS = {
    "THE", "AND", "OF", "IN", "ON", "FOR", "INC", "INCORPORATED", "LLC", "LTD",
    "CO", "CORP", "CORPORATION", "COMPANY", "GROUP", "HOLDINGS", "HOLDING",
    "LP", "LLP", "PLC", "USA", "US",
}

CACHE_LOCK = threading.Lock()
CREDIT_ERROR_RE = re.compile(
    r"\b("
    r"credit|credits|quota|exhausted|limit|rate limit|rate_limit|billing|"
    r"subscription|insufficient|account"
    r")\b",
    re.I,
)


def is_rejected_domain(url):
    domain = domain_for_url(url)
    if domain.endswith(".gov"):
        return True
    return any(domain == bad or domain.endswith(f".{bad}") for bad in DIRECTORY_DOMAINS)


class SerpApiBudget:
    def __init__(self, max_calls=None, max_calls_per_company=None):
        self.max_calls = settings.serpapi_max_calls if max_calls is None else max_calls
        self.max_calls_per_company = (
            settings.serpapi_max_calls_per_company
            if max_calls_per_company is None
            else max_calls_per_company
        )
        self.calls_used = 0
        self.calls_by_company = {}
        self.lock = threading.Lock()

    def can_call(self, company_key):
        with self.lock:
            if self.calls_used >= self.max_calls:
                return False
            return self.calls_by_company.get(company_key, 0) < self.max_calls_per_company

    def record(self, company_key):
        with self.lock:
            self.calls_used += 1
            self.calls_by_company[company_key] = self.calls_by_company.get(company_key, 0) + 1

    def try_reserve(self, company_key):
        with self.lock:
            if self.calls_used >= self.max_calls:
                return False
            if self.calls_by_company.get(company_key, 0) >= self.max_calls_per_company:
                return False
            self.calls_used += 1
            self.calls_by_company[company_key] = self.calls_by_company.get(company_key, 0) + 1
            return True


class SerpApiError(RuntimeError):
    pass


class SerpApiCreditError(SerpApiError):
    pass


def serpapi_error_message(results):
    if not isinstance(results, dict):
        return ""

    error = results.get("error")
    if isinstance(error, dict):
        message = error.get("message") or error.get("error") or json.dumps(error, sort_keys=True)
    else:
        message = str(error or "")

    metadata = results.get("search_metadata") or {}
    status = str(metadata.get("status") or "")
    if status and status.lower() not in {"success", "cached"}:
        message = f"{message}; status={status}" if message else f"status={status}"

    return message.strip()


def raise_for_serpapi_error(results):
    message = serpapi_error_message(results)
    if not message:
        return
    if CREDIT_ERROR_RE.search(message):
        raise SerpApiCreditError(message)
    raise SerpApiError(message)


def load_cache(path=None):
    path = path or settings.cache_path
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (json.JSONDecodeError, OSError):
        return {}


def write_cache(cache, path=None):
    path = path or settings.cache_path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(cache, handle, indent=2, sort_keys=True)
    os.replace(tmp_path, path)


def cache_key(query):
    return hashlib.sha256(query.encode("utf-8")).hexdigest()


def result_count():
    return max(10, min(int(settings.serpapi_num_results or 10), 100))


def google_search_url(query):
    return f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"


def domain_for_url(url):
    domain = urllib.parse.urlparse(url or "").netloc.lower()
    if domain.startswith("www."):
        domain = domain[4:]
    return domain


def tokens_for_company(name):
    value = re.sub(r"[^A-Z0-9\s]", " ", normalize_company_name(name or ""))
    return {token for token in value.split() if len(token) > 2 and token not in COMPANY_TOKEN_STOPWORDS}


def official_name_clause(name):
    name = (name or "").strip()
    if not name:
        return '""'

    tokens = name.split()
    first_token = tokens[0] if tokens else ""
    if (
        len(tokens) > 1
        and 2 <= len(first_token) <= 4
        and first_token.isalpha()
        and first_token.upper() not in COMPANY_TOKEN_STOPWORDS
    ):
        return f'("{name}" OR "{first_token}")'
    return f'"{name}"'


def official_site_query(company):
    name = normalize_company_name(company.get("sponsor_name")) or company.get("sponsor_name") or ""
    name_clause = official_name_clause(name)
    city = company.get("city") or ""
    state = company.get("state") or ""
    if city and state:
        return f'{name_clause} "{city}" "{state}" official website'
    if state:
        return f'{name_clause} "{state}" official website'
    return f'{name_clause} official website'


def address_site_query(company):
    address = (company.get("address") or "").strip()
    city = (company.get("city") or "").strip()
    state = (company.get("state") or "").strip()
    zip_code = str(company.get("zip") or "").strip()[:5]
    location_parts = [part for part in (address, city, state, zip_code) if part]
    if not location_parts:
        return official_site_query(company)
    quoted_location = " ".join(f'"{part}"' for part in location_parts)
    return f'{quoted_location} business website'


def linkedin_company_query(company):
    name = normalize_company_name(company.get("sponsor_name")) or company.get("sponsor_name") or ""
    city = company.get("city") or ""
    state = company.get("state") or ""
    location = f' "{city}" OR "{state}"' if city and state else f' "{state}"' if state else ""
    return f'site:linkedin.com/company "{name}"{location}'


def linkedin_people_query(company):
    name = normalize_company_name(company.get("sponsor_name")) or company.get("sponsor_name") or ""
    return (
        f'site:linkedin.com/in "{name}" '
        '("CEO" OR "Chief Executive" OR "Founder" OR "Co-Founder" OR "Owner" OR "President" '
        'OR "Principal" OR "Managing Partner" OR "Managing Director" '
        'OR "Chairman" OR "Chairwoman" OR "Chair" OR "General Manager" '
        'OR "CFO" OR "Chief Financial" '
        'OR "COO" OR "Chief Operating" OR "CHRO" OR "Chief People" OR "Head of HR" '
        'OR "CRO" OR "Chief Revenue" OR "CTO" OR "Chief Technology" '
        'OR "Executive Vice President" OR "EVP" OR "Senior Vice President" OR "Sr. Vice President" '
        'OR "SVP" OR "VP" OR "Vice President" OR "Head of" OR "Senior Director" OR "Sr. Director")'
    )


TARGETED_PEOPLE_TERMS = {
    "chief_executive": (
        '"CEO" OR "Chief Executive Officer" OR "Chief Executive" OR "Founder" '
        'OR "Co-Founder" OR "Owner" OR "President" OR "Principal" OR "Managing Partner"'
    ),
    "finance": '"CFO" OR "Chief Financial Officer" OR "Chief Financial" OR "Controller" OR "Treasurer"',
    "operations": '"COO" OR "Chief Operating Officer" OR "Chief Operating" OR "Chief Operations" OR "General Manager"',
    "technology": (
        '"CTO" OR "CIO" OR "Chief Technology Officer" OR "Chief Information Officer" '
        'OR "Chief Digital" OR "VP Technology" OR "Head of IT"'
    ),
    "people": (
        '"CHRO" OR "Chief Human Resources Officer" OR "Chief People Officer" '
        'OR "Chief People" OR "Head of HR" OR "VP HR" OR "VP People"'
    ),
    "revenue": (
        '"CRO" OR "Chief Revenue Officer" OR "Chief Commercial Officer" '
        'OR "Chief Sales" OR "VP Sales" OR "VP Revenue" OR "Head of Sales"'
    ),
}


def targeted_linkedin_people_query(company, role_group):
    name = normalize_company_name(company.get("sponsor_name")) or company.get("sponsor_name") or ""
    terms = TARGETED_PEOPLE_TERMS.get(role_group)
    if not terms:
        return linkedin_people_query(company)
    return f'site:linkedin.com/in "{name}" ({terms})'


def score_result(result, company, target_type):
    url = result.get("link", "")
    title = result.get("title", "") or ""
    snippet = result.get("snippet", "") or ""
    domain = domain_for_url(url)
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.strip("/").lower()
    depth = 0 if not path else len(path.split("/"))
    haystack = f"{title} {snippet} {domain}".upper()
    score = 0.0

    tokens = tokens_for_company(company.get("sponsor_name"))
    domain_text = domain.replace("-", " ").replace(".", " ").upper()
    if tokens:
        matched = [token for token in tokens if token in haystack or token in domain_text]
        score += 45 * (len(matched) / len(tokens))

    city = company.get("city") or ""
    state = company.get("state") or ""
    zip_code = str(company.get("zip") or "")[:5]
    if city and city.upper() in haystack:
        score += 18
    if state and re.search(rf"\b{re.escape(state.upper())}\b", haystack):
        score += 12
    if zip_code and zip_code in haystack:
        score += 18

    if target_type == "website":
        if is_rejected_domain(url):
            score -= 100
        if depth == 0:
            score += 8
        else:
            score -= min(depth * 3, 15)
        if any(domain == bad or domain.endswith(f".{bad}") for bad in DIRECTORY_DOMAINS):
            score -= 60
        if any(word in url.lower() for word in ["career", "careers", "jobs", "job-openings"]):
            score -= 25
        if path.endswith(".pdf") or ".pdf" in path:
            score -= 20
    elif target_type == "linkedin_company":
        score += 40 if "linkedin.com" in domain and "/company/" in parsed.path.lower() else -40
    elif target_type == "linkedin_people":
        score += 40 if "linkedin.com" in domain and "/in/" in parsed.path.lower() else -35

    return round(max(0.0, min(100.0, score)), 2)


def serpapi_query(query, budget, company_key, cache=None, refresh=False, dry_run=False):
    cache = cache if cache is not None else load_cache()
    num_results = result_count()
    key = cache_key(f"{query}\nnum={num_results}")
    if not refresh:
        with CACHE_LOCK:
            if key in cache:
                payload = dict(cache[key])
                payload["from_cache"] = True
                return payload

    if dry_run:
        return {
            "query": query,
            "organic_results": [],
            "from_cache": False,
            "dry_run": True,
            "google_url": google_search_url(query),
        }

    if not settings.serpapi_key:
        raise RuntimeError("SERPAPI_KEY is missing. Add it to .env before paid enrichment.")
    if not budget.try_reserve(company_key):
        raise RuntimeError("SerpApi hard cap reached for this run or company.")

    from serpapi import GoogleSearch

    params = {
        "engine": "google",
        "q": query,
        "num": num_results,
        "api_key": settings.serpapi_key,
    }
    results = GoogleSearch(params).get_dict()
    raise_for_serpapi_error(results)
    payload = {
        "query": query,
        "num_results": num_results,
        "organic_results": results.get("organic_results", []),
        "from_cache": False,
        "fetched_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    }
    with CACHE_LOCK:
        cache[key] = payload
        write_cache(cache)
    return payload


def best_search_result(company, query, target_type, budget, cache, refresh=False, dry_run=False):
    company_key = str(company.get("candidate_id") or company.get("ein") or company.get("sponsor_name"))
    payload = serpapi_query(
        query=query,
        budget=budget,
        company_key=company_key,
        cache=cache,
        refresh=refresh,
        dry_run=dry_run,
    )
    scored = []
    for rank, result in enumerate(payload.get("organic_results", []), start=1):
        if not result.get("link"):
            continue
        scored.append(
            {
                "rank": rank,
                "url": result.get("link"),
                "title": result.get("title", ""),
                "snippet": result.get("snippet", ""),
                "domain": domain_for_url(result.get("link")),
                "score": score_result(result, company, target_type),
            }
        )
    scored.sort(key=lambda item: item["score"], reverse=True)
    return (scored[0] if scored else None), scored, payload
