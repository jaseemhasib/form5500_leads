import re
import urllib.parse
from collections import deque

import requests
from bs4 import BeautifulSoup

from .filtering import normalize_company_name
from .search import domain_for_url


BAD_DOMAINS = {
    "osha.gov", "pacermonitor.com", "govtribe.com", "zoominfo.com", "dnb.com",
    "buzzfile.com", "opencorporates.com", "yahoo.com", "mapquest.com", "yelp.com",
    "bbb.org", "meetbeagle.com", "parttarget.com", "wheree.com", "panjiva.com",
    "moving.com", "greatguysmove.com", "checkbca.org", "datanyze.com", "apollo.io",
    "rocketreach.co", "manta.com", "bizapedia.com", "corporationwiki.com",
    "chamberofcommerce.com", "yellowpages.com", "facebook.com", "instagram.com",
    "x.com", "twitter.com", "linkedin.com",
    "fmcsa.dot.gov", "safer.fmcsa.dot.gov", "sec.gov", "nytimes.com", "aea.net",
    "sanynj.org", "nucleardirectories.com", "progressiverailroading.com",
    "naics.com", "bubba.ai", "onlyboth.com", "rsiweb.org", "nycforfree.co",
    "airlinesofficespot.com",
}

REJECT_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".zip", ".doc",
    ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".css", ".js",
)

HIGH_PRIORITY_TERMS = (
    "about", "contact", "leadership", "team", "management", "executive",
    "company", "who-we-are", "locations", "our-team", "people", "staff", "board",
)

REJECT_LINK_TERMS = (
    "career", "careers", "jobs", "login", "account", "cart", "checkout",
    "privacy", "terms", "javascript:", "mailto:", "tel:",
)

PHONE_RE = re.compile(r"(?:(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4})")
EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
COMPANY_TOKEN_STOPWORDS = {
    "THE", "AND", "OF", "IN", "ON", "FOR", "INC", "INCORPORATED", "LLC", "LTD",
    "CO", "CORP", "CORPORATION", "COMPANY", "GROUP", "HOLDINGS", "HOLDING",
    "LP", "LLP", "PLC", "USA", "US",
}


def is_bad_domain(url):
    domain = domain_for_url(url)
    if domain.endswith(".gov"):
        return True
    return any(domain == bad or domain.endswith(f".{bad}") for bad in BAD_DOMAINS)


def same_registered_domain(left, right):
    left_parts = domain_for_url(left).split(".")
    right_parts = domain_for_url(right).split(".")
    if len(left_parts) < 2 or len(right_parts) < 2:
        return domain_for_url(left) == domain_for_url(right)
    return left_parts[-2:] == right_parts[-2:]


def normalize_url(url):
    parsed = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, parsed.path.rstrip("/") or "/", "", "", ""))


def should_skip_url(url):
    lower = url.lower()
    if any(lower.endswith(ext) for ext in REJECT_EXTENSIONS):
        return True
    return any(term in lower for term in REJECT_LINK_TERMS)


def link_priority(url, text):
    value = f"{url} {text}".lower()
    if should_skip_url(value):
        return -100
    if any(term in value for term in HIGH_PRIORITY_TERMS):
        return 100
    if any(term in value for term in ("services", "products", "industries")):
        return 40
    return 0


def text_from_html(html):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return " ".join(soup.get_text(" ", strip=True).split()), soup


def token_match_score(company_name, text):
    tokens = [
        token
        for token in normalize_company_name(company_name).split()
        if len(token) > 2 and token not in COMPANY_TOKEN_STOPWORDS
    ]
    if not tokens:
        return 0
    upper_text = text.upper()
    matched = [token for token in tokens if token in upper_text]
    return len(matched) / len(tokens)


def domain_match_score(url, company_name):
    domain_text = domain_for_url(url).replace("-", " ").replace(".", " ").upper()
    return token_match_score(company_name, domain_text)


def extract_links(base_url, soup):
    links = []
    for anchor in soup.find_all("a"):
        href = anchor.get("href")
        if not href:
            continue
        absolute = urllib.parse.urljoin(base_url, href)
        if urllib.parse.urlparse(absolute).scheme not in {"http", "https"}:
            continue
        priority = link_priority(absolute, anchor.get_text(" ", strip=True))
        if priority < 0:
            continue
        links.append((priority, absolute))
    links.sort(key=lambda item: item[0], reverse=True)
    return [url for _, url in links]


def fetch_page(url, timeout=5):
    response = requests.get(
        url,
        timeout=timeout,
        headers={"User-Agent": "Mozilla/5.0 lead-miner verification"},
        allow_redirects=True,
    )
    content_type = response.headers.get("content-type", "").lower()
    if response.status_code >= 400 or "text/html" not in content_type:
        return None, None, response.url
    return response.text, response.url, response.url


def verify_website(url, company, max_pages=10, max_depth=2):
    evidence = {
        "candidate_url": url,
        "final_url": None,
        "visited_urls": [],
        "name_match_score": 0,
        "city_match": False,
        "state_match": False,
        "zip_match": False,
        "address_match": False,
        "domain_match_score": 0,
        "phones": [],
        "emails": [],
        "matched_pages": [],
        "rejection_reason": None,
    }

    if not url or is_bad_domain(url) or should_skip_url(url):
        evidence["status"] = "rejected"
        evidence["rejection_reason"] = "bad_or_non_html_domain"
        return evidence

    queue = deque([(url, 0)])
    seen = set()
    all_text = []
    root_url = url

    while queue and len(seen) < max_pages:
        current_url, depth = queue.popleft()
        norm = normalize_url(current_url)
        if norm in seen or should_skip_url(norm):
            continue
        if not same_registered_domain(root_url, norm):
            continue
        seen.add(norm)

        try:
            html, final_url, _ = fetch_page(norm)
        except requests.RequestException:
            continue
        if not html:
            continue

        if evidence["final_url"] is None:
            evidence["final_url"] = final_url
        text, soup = text_from_html(html)
        all_text.append(text)
        evidence["visited_urls"].append(final_url)

        page_name_score = token_match_score(company.get("sponsor_name"), text)
        if page_name_score > 0:
            evidence["matched_pages"].append({"url": final_url, "name_match_score": round(page_name_score, 2)})

        evidence["phones"].extend(PHONE_RE.findall(text)[:5])
        evidence["emails"].extend(EMAIL_RE.findall(text)[:5])

        if depth < max_depth:
            for link in extract_links(final_url, soup):
                if len(seen) + len(queue) >= max_pages:
                    break
                queue.append((link, depth + 1))

    combined = " ".join(all_text)
    evidence["name_match_score"] = round(token_match_score(company.get("sponsor_name"), combined), 2)
    evidence["domain_match_score"] = round(domain_match_score(evidence["final_url"] or url, company.get("sponsor_name")), 2)
    city = (company.get("city") or "").upper()
    state = (company.get("state") or "").upper()
    zip_code = str(company.get("zip") or "")[:5]
    address = (company.get("address") or "").upper()
    combined_upper = combined.upper()
    evidence["city_match"] = bool(city and city in combined_upper)
    evidence["state_match"] = bool(state and re.search(rf"\b{re.escape(state)}\b", combined_upper))
    evidence["zip_match"] = bool(zip_code and zip_code in combined_upper)
    evidence["address_match"] = bool(address and address in combined_upper)
    evidence["phones"] = sorted(set(evidence["phones"]))[:10]
    evidence["emails"] = sorted(set(evidence["emails"]))[:10]

    independent_signals = 0
    if evidence["name_match_score"] >= 0.5:
        independent_signals += 1
    if evidence["city_match"] or evidence["state_match"] or evidence["zip_match"] or evidence["address_match"]:
        independent_signals += 1
    if evidence["phones"] or evidence["emails"]:
        independent_signals += 1

    has_strong_local_evidence = (
        evidence["zip_match"]
        or evidence["address_match"]
        or bool(evidence["phones"])
        or bool(evidence["emails"])
    )

    if independent_signals >= 2 and (evidence["domain_match_score"] > 0 or has_strong_local_evidence):
        evidence["status"] = "accepted"
    elif independent_signals >= 1:
        evidence["status"] = "needs_review"
    else:
        evidence["status"] = "rejected"
        evidence["rejection_reason"] = "insufficient_verification_evidence"

    return evidence
