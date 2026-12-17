import csv
import hashlib
import json
import os
import re
import urllib.parse
from datetime import datetime
from flask import Flask, render_template, request, jsonify, send_file
from sqlalchemy import create_engine, text
from env_loader import load_local_env

load_local_env()

app = Flask(__name__)

# Config
DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")
SERPAPI_MAX_CALLS = int(os.getenv("SERPAPI_MAX_CALLS", "100"))
SERPAPI_MAX_CALLS_PER_COMPANY = int(os.getenv("SERPAPI_MAX_CALLS_PER_COMPANY", "2"))
SERPAPI_CALL_COUNT = 0
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output", "serpapi_cache.json")

DIRECTORY_DOMAINS = {
    "linkedin.com", "facebook.com", "instagram.com", "twitter.com", "x.com",
    "glassdoor.com", "indeed.com", "yelp.com", "opencorporates.com",
    "buzzfile.com", "dnb.com", "zoominfo.com", "apollo.io", "rocketreach.co",
    "datanyze.com", "crunchbase.com", "bbb.org", "mapquest.com", "yellowpages.com",
}


def load_json_cache(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (json.JSONDecodeError, OSError):
        return {}


def write_json_cache(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
    os.replace(tmp_path, path)


SERPAPI_CACHE = load_json_cache(CACHE_PATH)

def get_engine():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    return create_engine(connection_string)

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/api/plans')
def get_plans():
    """Fetches the deduplicated 2F plans with Schedule H parameters natively."""
    engine = get_engine()
    
    # Retrieves explicitly the single most recent year per EIN that holds a 2F designation
    query = """
    SELECT f.ein, f.sponsor_name, f.state, f.participants_eoy, f.plan_year,
           h.net_assets_eoy_amt, h.partcp_loans_eoy_amt
    FROM (
        SELECT id, ein, sponsor_name, state, participants_eoy, plan_year,
               ROW_NUMBER() OVER(PARTITION BY ein ORDER BY plan_year DESC) as rn
        FROM historical_filings_clean
        WHERE plan_codes LIKE '%2F%'
    ) f
    LEFT JOIN schedule_h h ON f.id = h.form5500_id
    WHERE f.rn = 1
    ORDER BY h.net_assets_eoy_amt DESC
    LIMIT 200;
    """
    
    try:
        with engine.connect() as conn:
            result = conn.execute(text(query))
            plans = []
            for row in result:
                # Convert the Row mapping to a clean dictionary
                plans.append({
                    "ein": row[0],
                    "sponsor_name": row[1] if row[1] else "Unknown Sponsor",
                    "state": row[2] if row[2] else "N/A",
                    "participants": row[3] if row[3] else 0,
                    "plan_year": row[4] if row[4] else "Unknown",
                    "balance": row[5] if row[5] else 0,
                    "loans": row[6] if row[6] else 0
                })
        return jsonify({"status": "success", "data": plans})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/search')
def get_website_url():
    """Builds a Google fallback URL for manual website discovery."""
    sponsor_name = request.args.get('sponsor')
    if not sponsor_name:
        return jsonify({"error": "Missing sponsor parameter"}), 400

    city = request.args.get('city', '')
    state = request.args.get('state', '')
    zip_code = request.args.get('zip', '')
    query = build_official_site_query(sponsor_name, city=city, state=state, zip_code=zip_code)
    fallback_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
    return jsonify({"url": fallback_url, "query": query})

# =====================================================================
# DYNAMIC LEADS GENERATOR
# =====================================================================

@app.route('/leads')
def leads_dashboard():
    return render_template('leads.html')


def report_roots():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return [
        os.path.join(base_dir, "output", "file_enrichment"),
        os.path.join(base_dir, "output", "city_reports"),
        os.path.join(base_dir, "output", "runs"),
    ]


def safe_output_path(relative_path, allowed_extensions):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    output_dir = os.path.realpath(os.path.join(base_dir, "output"))
    candidate = os.path.realpath(os.path.join(base_dir, relative_path))
    if not candidate.startswith(output_dir + os.sep):
        raise ValueError("Invalid output path.")
    if not os.path.exists(candidate) or not any(candidate.endswith(ext) for ext in allowed_extensions):
        raise FileNotFoundError("Output file not found.")
    return candidate


def safe_report_path(relative_path):
    return safe_output_path(relative_path, [".md"])


def safe_csv_path(relative_path):
    return safe_output_path(relative_path, [".csv"])


def csv_row_count(path):
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            return max(sum(1 for _ in csv.reader(handle)) - 1, 0)
    except OSError:
        return None


def related_csv_files(report_path, report_content):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    report_dir = os.path.dirname(report_path)
    report_stem = os.path.splitext(os.path.basename(report_path))[0]
    prefix = report_stem[:-7] if report_stem.endswith("_report") else report_stem
    candidates = []

    for preferred, fallback in (
        (f"{prefix}_companies_enriched.csv", "companies_enriched.csv"),
        (f"{prefix}_decision_makers.csv", "decision_makers.csv"),
    ):
        preferred_path = os.path.join(report_dir, preferred)
        fallback_path = os.path.join(report_dir, fallback)
        candidates.append(preferred_path if os.path.exists(preferred_path) else fallback_path)

    for match in re.findall(r"`([^`]+\.csv)`", report_content):
        candidates.append(os.path.join(base_dir, match))

    related = []
    seen = set()
    for candidate in candidates:
        full_path = os.path.realpath(candidate)
        try:
            relative_path = os.path.relpath(full_path, base_dir)
            safe_csv_path(relative_path)
        except (ValueError, FileNotFoundError):
            continue
        if full_path in seen:
            continue
        seen.add(full_path)
        related.append(
            {
                "filename": os.path.basename(full_path),
                "path": relative_path,
                "rows": csv_row_count(full_path),
            }
        )
    return related


def report_rank(item):
    folder = item["folder"]
    name = item["filename"].lower()
    is_city_report = name.startswith(("nyc_", "sandiego_", "tampa_"))
    if "output/file_enrichment" in folder and is_city_report:
        return 0
    if "output/file_enrichment" in folder:
        return 1
    if folder == os.path.join("output", "city_reports") and is_city_report:
        return 2
    if folder == os.path.join("output", "city_reports"):
        return 3
    return 4


@app.route('/api/reports')
def api_reports():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    reports = []
    for root in report_roots():
        if not os.path.exists(root):
            continue
        for current_root, _, files in os.walk(root):
            for filename in files:
                if not filename.endswith(".md"):
                    continue
                full_path = os.path.join(current_root, filename)
                relative_path = os.path.relpath(full_path, base_dir)
                reports.append(
                    {
                        "filename": filename,
                        "path": relative_path,
                        "folder": os.path.dirname(relative_path),
                        "modified_at": os.path.getmtime(full_path),
                    }
                )

    best_by_filename = {}
    for report in reports:
        key = report["filename"].lower()
        current = best_by_filename.get(key)
        if current is None:
            best_by_filename[key] = report
            continue
        challenger_key = (report_rank(report), -report["modified_at"])
        current_key = (report_rank(current), -current["modified_at"])
        if challenger_key < current_key:
            best_by_filename[key] = report
    reports = list(best_by_filename.values())

    def report_sort_key(item):
        name = item["filename"].lower()
        return (report_rank(item), -item["modified_at"], name)

    reports.sort(key=report_sort_key)
    return jsonify({"status": "success", "reports": reports[:20]})


@app.route('/api/report')
def api_report():
    relative_path = request.args.get("path", "")
    try:
        path = safe_report_path(relative_path)
        with open(path, "r", encoding="utf-8") as handle:
            content = handle.read()
        return jsonify(
            {
                "status": "success",
                "path": relative_path,
                "content": content,
                "related_files": related_csv_files(path, content),
            }
        )
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404


@app.route('/api/report_file')
def api_report_file():
    relative_path = request.args.get("path", "")
    try:
        path = safe_csv_path(relative_path)
        return send_file(path, as_attachment=False, download_name=os.path.basename(path), mimetype="text/csv")
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404


@app.route('/api/report_csv_preview')
def api_report_csv_preview():
    relative_path = request.args.get("path", "")
    limit = min(max(int(request.args.get("limit", "200")), 1), 500)
    try:
        path = safe_csv_path(relative_path)
        rows = []
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            columns = reader.fieldnames or []
            for index, row in enumerate(reader):
                if index >= limit:
                    break
                rows.append(row)
        return jsonify({"status": "success", "path": relative_path, "columns": columns, "rows": rows})
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404


@app.route('/api/lead_filters')
def get_lead_filters():
    engine = get_engine()
    try:
        with engine.connect() as conn:
            # Get distinct plan years
            years_result = conn.execute(text("SELECT DISTINCT plan_year FROM historical_filings WHERE plan_year IS NOT NULL ORDER BY plan_year DESC"))
            years = [row[0] for row in years_result]
            
            # Get distinct states
            states_result = conn.execute(text("SELECT DISTINCT state FROM historical_filings WHERE state IS NOT NULL AND state != '' ORDER BY state ASC"))
            raw_states = [row[0].upper() for row in states_result if row[0]]
            
            # Filter to 50 US states + DC + PR
            valid_us_states = {
                'AL', 'AK', 'AZ', 'AR', 'CA', 'CO', 'CT', 'DE', 'FL', 'GA', 
                'HI', 'ID', 'IL', 'IN', 'IA', 'KS', 'KY', 'LA', 'ME', 'MD', 
                'MA', 'MI', 'MN', 'MS', 'MO', 'MT', 'NE', 'NV', 'NH', 'NJ', 
                'NM', 'NY', 'NC', 'ND', 'OH', 'OK', 'OR', 'PA', 'RI', 'SC', 
                'SD', 'TN', 'TX', 'UT', 'VT', 'VA', 'WA', 'WV', 'WI', 'WY', 
                'DC', 'PR'
            }
            states = sorted(list(set(raw_states).intersection(valid_us_states)))
            
        return jsonify({"status": "success", "years": years, "states": states})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/generate_leads', methods=['POST'])
def api_generate_leads():
    data = request.json
    engine = get_engine()
    
    query = """
        SELECT 
            hf.ein,
            hf.sponsor_name, 
            hf.plan_name, 
            hf.participants_eoy, 
            hf.state,
            hf.city,
            hf.zip,
            hf.address,
            h.net_assets_boy_amt, 
            h.net_assets_eoy_amt, 
            h.partcp_loans_eoy_amt,
            100 * (h.net_assets_eoy_amt / NULLIF(h.net_assets_boy_amt, 0) - 1) AS asset_pct_growth,
            (100 * h.partcp_loans_eoy_amt / NULLIF(h.net_assets_eoy_amt, 0)) AS loan_pct_assets,
            h.net_assets_eoy_amt / NULLIF(hf.participants_eoy, 0) AS avg_asset_participant,
            100 * (hf.participants_eoy / NULLIF(hf_prev.participants_eoy, 0) - 1) AS emp_pct_growth
        FROM historical_filings hf 
        JOIN schedule_h h USING (ack_id)
        LEFT JOIN historical_filings hf_prev 
            ON hf.ein = hf_prev.ein AND hf_prev.plan_year = hf.plan_year - 1
        WHERE h.partcp_loans_eoy_amt > 0
    """
    params = {}
    
    if data.get('plan_year'):
        query += " AND hf.plan_year = :plan_year"
        params['plan_year'] = data['plan_year']
        
    min_emp = data.get('min_emp')
    if min_emp is None or str(min_emp).strip() == "":
        min_emp = 1
    query += " AND hf.participants_eoy >= :min_emp"
    params['min_emp'] = min_emp
        
    if data.get('max_emp') is not None and str(data['max_emp']).strip() != "":
        query += " AND hf.participants_eoy <= :max_emp"
        params['max_emp'] = data['max_emp']
        
    if data.get('min_assets') is not None and str(data['min_assets']).strip() != "":
        query += " AND h.net_assets_eoy_amt >= :min_assets"
        params['min_assets'] = float(data['min_assets']) * 1000000
        
    if data.get('max_assets') is not None and str(data['max_assets']).strip() != "":
        query += " AND h.net_assets_eoy_amt <= :max_assets"
        params['max_assets'] = float(data['max_assets']) * 1000000
        
    emp_op = data.get('emp_growth_op')
    if emp_op:
        val1 = data.get('emp_growth_val1')
        val2 = data.get('emp_growth_val2')
        calc_emp_growth = "(100 * (hf.participants_eoy / NULLIF(hf_prev.participants_eoy, 0) - 1))"
        
        if emp_op == 'above' and val1 is not None and str(val1).strip() != "":
            query += f" AND {calc_emp_growth} > :emp_val1"
            params['emp_val1'] = float(val1)
        elif emp_op == 'below' and val1 is not None and str(val1).strip() != "":
            query += f" AND {calc_emp_growth} < :emp_val1"
            params['emp_val1'] = float(val1)
        elif emp_op == 'between' and val1 is not None and val2 is not None and str(val1).strip() != "" and str(val2).strip() != "":
            query += f" AND {calc_emp_growth} BETWEEN :emp_val1 AND :emp_val2"
            params['emp_val1'] = float(val1)
            params['emp_val2'] = float(val2)
        
    states = data.get('states', [])
    if states and "ALL" not in states:
        # Prevent SQL injection by strictly validating states
        clean_states = [s for s in states if isinstance(s, str) and len(s) == 2]
        if clean_states:
            state_placeholders = ", ".join([f":state_{i}" for i in range(len(clean_states))])
            query += f" AND hf.state IN ({state_placeholders})"
            for i, s in enumerate(clean_states):
                params[f"state_{i}"] = s
                
    query += " ORDER BY hf.plan_year DESC, avg_asset_participant DESC LIMIT 500"
    
    try:
        import urllib.parse
        with engine.connect() as conn:
            result = conn.execute(text(query), params)
            rows = []
            for row in result:
                sponsor = str(row[1]) if row[1] else "Unknown"
                state_val = str(row[4]) if row[4] else ""
                city_val = str(row[5]) if row[5] else ""
                zip_val = str(row[6]) if row[6] else ""
                address_val = str(row[7]) if row[7] else ""
                
                # Pre-calculate fallback URLs
                web_query = build_official_site_query(sponsor, city=city_val, state=state_val, zip_code=zip_val)
                web_fallback = f"https://www.google.com/search?q={urllib.parse.quote_plus(web_query)}"
                lin_query = build_linkedin_company_query(sponsor, city=city_val, state=state_val)
                lin_fallback = f"https://www.google.com/search?q={urllib.parse.quote_plus(lin_query)}"
                
                rows.append({
                    "ein": row[0],
                    "sponsor_name": sponsor,
                    "plan_name": row[2] if row[2] else "",
                    "participants_eoy": float(row[3]) if row[3] else 0,
                    "state": state_val,
                    "city": city_val,
                    "zip": zip_val,
                    "address": address_val,
                    "net_assets_eoy_amt": float(row[9]) if row[9] else 0,
                    "asset_pct_growth": float(row[11]) if row[11] is not None else None,
                    "loan_pct_assets": float(row[12]) if row[12] is not None else None,
                    "avg_asset_participant": float(row[13]) if row[13] is not None else None,
                    "emp_pct_growth": float(row[14]) if row[14] is not None else None,
                    "fallback_website": web_fallback,
                    "fallback_linkedin": lin_fallback
                })
        return jsonify({"status": "success", "data": rows})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"status": "error", "message": str(e)}), 500

def clean_sponsor_name(name):
    if not name:
        return ""
    name = name.upper()
    if " DBA " in name:
        name = name.split(" DBA ")[-1]
    elif " D/B/A " in name:
        name = name.split(" D/B/A ")[-1]
        
    suffixes = [
        r'\bINC\.?', r'\bLLC\.?', r'\bL\.L\.C\.?', r'\bCORP\.?',
        r'\bCORPORATION\b', r'\bLTD\.?', r'\bCOMPANY\b', r'\bCO\.?',
        r'\bPLC\b', r'\bGROUP\b', r'\bHOLDINGS\b', r'\b401K\b',
        r'\b401\(K\)\b', r'\bRETIREMENT\b', r'\bPLAN\b',
    ]
    for suffix in suffixes:
        name = re.sub(suffix, '', name)
        
    name = re.sub(r'[^\w\s]', '', name)
    name = re.sub(r'\s+', ' ', name).strip()
    return name


def tokenize_name(value):
    cleaned = re.sub(r"[^A-Z0-9\s]", " ", clean_sponsor_name(value or ""))
    return {token for token in cleaned.split() if len(token) > 2}


def domain_for_url(url):
    domain = urllib.parse.urlparse(url).netloc.lower()
    if domain.startswith("www."):
        domain = domain[4:]
    return domain


def build_official_site_query(sponsor, city="", state="", zip_code="", address=""):
    cleaned = clean_sponsor_name(sponsor) or sponsor
    if address and city:
        return f'"{cleaned}" "{address}" "{city}"'
    if city and state:
        return f'"{cleaned}" "{city}" "{state}" official website'
    if zip_code:
        return f'"{cleaned}" "{zip_code}" company'
    if state:
        return f'"{cleaned}" "{state}" official website'
    return f'"{cleaned}" official website'


def build_linkedin_company_query(sponsor, city="", state=""):
    cleaned = clean_sponsor_name(sponsor) or sponsor
    location = f' "{city}" OR "{state}"' if city and state else f' "{state}"' if state else ""
    return f'site:linkedin.com/company "{cleaned}"{location}'


def build_linkedin_people_query(sponsor, city="", state=""):
    cleaned = clean_sponsor_name(sponsor) or sponsor
    location = f' "{city}"' if city else f' "{state}"' if state else ""
    return (
        f'site:linkedin.com/in "{cleaned}"{location} '
        '(CEO OR president OR founder OR CFO OR controller OR "human resources" OR HR OR benefits)'
    )


def score_search_result(result, sponsor, city="", state="", zip_code="", target_type="website"):
    url = result.get("link", "")
    title = result.get("title", "") or ""
    snippet = result.get("snippet", "") or ""
    domain = domain_for_url(url)
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.strip('/').lower()
    depth = 0 if not path else len(path.split('/'))

    score = 0
    haystack = f"{title} {snippet} {domain}".upper()
    sponsor_tokens = tokenize_name(sponsor)
    domain_text = domain.replace("-", " ").replace(".", " ").upper()
    matched_tokens = [token for token in sponsor_tokens if token in haystack or token in domain_text]

    if sponsor_tokens:
        score += 45 * (len(matched_tokens) / len(sponsor_tokens))
    if city and city.upper() in haystack:
        score += 18
    if state and re.search(rf"\b{re.escape(state.upper())}\b", haystack):
        score += 12
    if zip_code and str(zip_code)[:5] in haystack:
        score += 18
    if depth == 0:
        score += 8
    else:
        score -= min(depth * 3, 15)

    if target_type == "linkedin_company":
        if "linkedin.com" in domain and "/company/" in parsed.path.lower():
            score += 40
        else:
            score -= 40
    elif target_type == "linkedin_people":
        if "linkedin.com" in domain and "/in/" in parsed.path.lower():
            score += 40
        else:
            score -= 35
    else:
        if any(domain == bad or domain.endswith(f".{bad}") for bad in DIRECTORY_DOMAINS):
            score -= 60
        if any(word in url.lower() for word in ["career", "careers", "jobs", "job-openings"]):
            score -= 25
        if "pdf" in path:
            score -= 20

    return round(score, 2)


def serpapi_query(query, num_results=10):
    global SERPAPI_CALL_COUNT

    if not SERPAPI_KEY:
        raise RuntimeError("SERPAPI_KEY is not set. Add it to your environment before using API enrichment.")

    cache_key = hashlib.sha256(query.encode("utf-8")).hexdigest()
    cached = SERPAPI_CACHE.get(cache_key)
    if cached:
        cached["from_cache"] = True
        return cached

    if SERPAPI_CALL_COUNT >= SERPAPI_MAX_CALLS:
        raise RuntimeError(f"SerpApi call cap reached for this app session ({SERPAPI_MAX_CALLS}).")

    from serpapi import GoogleSearch

    params = {
        "q": query,
        "api_key": SERPAPI_KEY,
        "engine": "google",
        "num": num_results,
    }
    search = GoogleSearch(params)
    results = search.get_dict()
    SERPAPI_CALL_COUNT += 1

    payload = {
        "query": query,
        "fetched_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "organic_results": results.get("organic_results", []),
        "from_cache": False,
    }
    SERPAPI_CACHE[cache_key] = payload
    write_json_cache(CACHE_PATH, SERPAPI_CACHE)
    return payload


def best_result_for_query(query, sponsor, city="", state="", zip_code="", target_type="website"):
    payload = serpapi_query(query)
    scored = []
    for rank, result in enumerate(payload.get("organic_results", [])[:10], start=1):
        link = result.get("link")
        if not link:
            continue
        score = score_search_result(
            result,
            sponsor=sponsor,
            city=city,
            state=state,
            zip_code=zip_code,
            target_type=target_type,
        )
        scored.append({
            "rank": rank,
            "title": result.get("title", ""),
            "snippet": result.get("snippet", ""),
            "url": link,
            "domain": domain_for_url(link),
            "score": score,
        })

    scored.sort(key=lambda item: item["score"], reverse=True)
    best = scored[0] if scored else None
    return best, scored, payload.get("from_cache", False)

@app.route('/api/enrich_url', methods=['POST'])
def enrich_url():
    data = request.json
    target_type = data.get('type') # website, linkedin, people
    sponsor = data.get('sponsor')
    state = data.get('state', '')
    city = data.get('city', '')
    zip_code = data.get('zip', '')
    address = data.get('address', '')
    
    if not sponsor:
        return jsonify({"error": "Missing sponsor parameter"}), 400

    if target_type == "ats":
        return jsonify({"status": "error", "message": "ATS/careers enrichment is out of scope for V1."}), 400

    try:
        if target_type == 'website':
            q = build_official_site_query(sponsor, city=city, state=state, zip_code=zip_code, address=address)
            result_type = "website"
        elif target_type == 'people':
            q = build_linkedin_people_query(sponsor, city=city, state=state)
            result_type = "linkedin_people"
        else:
            q = build_linkedin_company_query(sponsor, city=city, state=state)
            result_type = "linkedin_company"

        best, scored_results, from_cache = best_result_for_query(
            q,
            sponsor=sponsor,
            city=city,
            state=state,
            zip_code=zip_code,
            target_type=result_type,
        )

        if not best:
            return jsonify({"status": "error", "message": "No results found."})

        return jsonify({
            "status": "success",
            "url": best["url"],
            "query": q,
            "score": best["score"],
            "from_cache": from_cache,
            "serpapi_calls_used": SERPAPI_CALL_COUNT,
            "serpapi_call_cap": SERPAPI_MAX_CALLS,
            "results": scored_results[:5],
        })
            
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

if __name__ == '__main__':
    print("🚀 Booting SEC/DOL Form 5500 Exploration Subsystem...")
    app.run(debug=True, port=5003)
