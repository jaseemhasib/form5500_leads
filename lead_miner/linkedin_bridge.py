import urllib.parse
import re

import requests
from bs4 import BeautifulSoup

from .config import settings
from .filtering import normalize_company_name


def normalize_linkedin_url(url):
    parsed = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse(("https", parsed.netloc.lower(), parsed.path.rstrip("/"), "", "", ""))


def company_tokens(company_name):
    normalized = normalize_company_name(company_name or "")
    return [token.lower() for token in normalized.split() if len(token) > 2]


def singularize(token):
    return token[:-1] if token.endswith("s") and len(token) > 4 else token


def company_url_match_score(company_url, company_name):
    tokens = company_tokens(company_name)
    if not tokens:
        return 0.0
    parsed = urllib.parse.urlparse(company_url)
    slug = re.sub(r"[^a-z0-9]+", " ", parsed.path.lower())
    matches = set()
    for token in tokens:
        variants = {token, singularize(token)}
        if any(re.search(rf"\b{re.escape(variant)}\b", slug) for variant in variants):
            matches.add(token)
    if len(matches) >= 2:
        return len(matches) / len(tokens)
    if len(matches) == 1:
        token = next(iter(matches))
        # Short distinctive sponsor acronyms such as OSG or KLM may be the LinkedIn slug.
        if 3 <= len(token) <= 4 and re.search(rf"\b{re.escape(token)}\b", slug):
            return 0.55
    return len(matches) / len(tokens)


def select_matching_company_url(company_urls, company_name):
    if not company_name:
        return company_urls[0] if company_urls else None
    scored = [
        (company_url_match_score(url, company_name), url)
        for url in company_urls
    ]
    scored.sort(reverse=True)
    if scored and scored[0][0] >= 0.5:
        return scored[0][1]
    return None


def extract_company_links_from_profile(profile_url, timeout=4):
    if not settings.linkedin_profile_bridge_enabled:
        return {
            "status": "disabled",
            "profile_url": profile_url,
            "company_urls": [],
        }

    try:
        response = requests.get(
            profile_url,
            timeout=timeout,
            allow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 lead-miner profile-company-bridge",
                "Accept": "text/html,application/xhtml+xml",
            },
        )
    except requests.RequestException as exc:
        return {
            "status": "fetch_error",
            "profile_url": profile_url,
            "error": str(exc),
            "company_urls": [],
        }

    final_url = response.url
    if response.status_code >= 400:
        return {
            "status": "blocked_or_unavailable",
            "profile_url": profile_url,
            "final_url": final_url,
            "status_code": response.status_code,
            "company_urls": [],
        }

    soup = BeautifulSoup(response.text, "html.parser")
    company_urls = []
    for anchor in soup.find_all("a", href=True):
        href = anchor["href"]
        if "linkedin.com/company/" not in href and "/company/" not in href:
            continue
        absolute = urllib.parse.urljoin(final_url, href)
        parsed = urllib.parse.urlparse(absolute)
        if "linkedin.com" not in parsed.netloc:
            continue
        normalized = normalize_linkedin_url(absolute)
        if normalized not in company_urls:
            company_urls.append(normalized)

    status = "found" if company_urls else "not_found"
    return {
        "status": status,
        "profile_url": profile_url,
        "final_url": final_url,
        "company_urls": company_urls[:5],
    }


def bridge_company_from_profiles(profile_urls, company_name=None):
    evidence = []
    for profile_url in profile_urls[: settings.linkedin_profile_bridge_max_profiles]:
        result = extract_company_links_from_profile(profile_url)
        selected = select_matching_company_url(result.get("company_urls", []), company_name)
        result["selected_company_url"] = selected
        evidence.append(result)
        if selected:
            return selected, evidence
    return None, evidence
