import os
import datetime
import urllib.parse
import pandas as pd
from sqlalchemy import create_engine, text
from env_loader import load_local_env

load_local_env()

# ==========================================
# CONFIGURATION
# ==========================================
DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")
ENABLE_SERPAPI_ENRICHMENT = bool(SERPAPI_KEY) and os.getenv("SERPAPI_BULK_ENABLED", "1") != "0"
SERPAPI_MAX_CALLS = int(os.getenv("SERPAPI_MAX_CALLS", "25"))
SERPAPI_MAX_CALLS_PER_COMPANY = int(os.getenv("SERPAPI_MAX_CALLS_PER_COMPANY", "2"))

TARGET_STATE = "FL"  # Set to "ALL" to iterate over all available states
PLAN_YEAR = 2024
MIN_PARTICIPANTS = 250
MAX_PARTICIPANTS = 500
LIMIT_PER_STATE = 500


def clean_sponsor_name(name):
    if not name:
        return ""
    cleaned = str(name).upper()
    for marker in [" D/B/A ", " DBA "]:
        if marker in cleaned:
            cleaned = cleaned.split(marker)[-1]
    for suffix in [" INC", " LLC", " L.L.C", " CORP", " CORPORATION", " LTD", " COMPANY", " CO"]:
        cleaned = cleaned.replace(suffix, " ")
    return " ".join(cleaned.replace(".", " ").replace(",", " ").split())


def google_url(query):
    return f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"


def official_site_query(sponsor, city="", state="", zip_code=""):
    cleaned = clean_sponsor_name(sponsor) or sponsor
    if city and state:
        return f'"{cleaned}" "{city}" "{state}" official website'
    if zip_code:
        return f'"{cleaned}" "{zip_code}" company'
    if state:
        return f'"{cleaned}" "{state}" official website'
    return f'"{cleaned}" official website'


def linkedin_company_query(sponsor, city="", state=""):
    cleaned = clean_sponsor_name(sponsor) or sponsor
    location = f' "{city}" OR "{state}"' if city and state else f' "{state}"' if state else ""
    return f'site:linkedin.com/company "{cleaned}"{location}'

# ==========================================
# HTML TEMPLATE (Premium Dark Mode)
# ==========================================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Form 5500 Lead Report - {state}</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
    <style>
        :root {{
            --bg-color: #0f172a;
            --surface-color: #1e293b;
            --text-primary: #f8fafc;
            --text-secondary: #94a3b8;
            --accent-primary: #3b82f6;
            --accent-hover: #2563eb;
            --border-color: #334155;
            --success-color: #10b981;
            --warning-color: #f59e0b;
        }}
        
        body {{
            font-family: 'Inter', sans-serif;
            background-color: var(--bg-color);
            color: var(--text-primary);
            margin: 0;
            padding: 2rem;
            line-height: 1.5;
        }}

        header {{
            margin-bottom: 2rem;
            border-bottom: 1px solid var(--border-color);
            padding-bottom: 1rem;
        }}

        h1 {{
            font-size: 2rem;
            font-weight: 700;
            margin: 0;
            background: linear-gradient(to right, #60a5fa, #3b82f6);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }}

        p.subtitle {{
            color: var(--text-secondary);
            font-size: 0.95rem;
            margin-top: 0.5rem;
        }}

        .table-container {{
            background-color: var(--surface-color);
            border-radius: 12px;
            box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -1px rgba(0, 0, 0, 0.06);
            overflow-x: auto; /* Added horizontal scrollbar */
            border: 1px solid var(--border-color);
            width: 100%;
        }}

        table {{
            width: 100%;
            min-width: 1200px; /* Force minimum width to trigger scrollbar on smaller screens */
            border-collapse: collapse;
            text-align: left;
        }}

        th {{
            background-color: rgba(15, 23, 42, 0.4);
            color: var(--text-secondary);
            font-weight: 600;
            font-size: 0.85rem;
            text-transform: uppercase;
            letter-spacing: 0.05em;
            padding: 1rem;
            position: sticky;
            top: 0;
            z-index: 10;
        }}

        td {{
            padding: 1rem;
            border-top: 1px solid var(--border-color);
            font-size: 0.9rem;
            color: var(--text-primary);
        }}

        tr:hover td {{
            background-color: rgba(59, 130, 246, 0.05);
        }}

        .sponsor-name {{
            font-weight: 600;
            color: #e2e8f0;
        }}
        
        .numeric {{
            text-align: right;
            font-variant-numeric: tabular-nums;
        }}

        .badge {{
            display: inline-flex;
            align-items: center;
            padding: 0.25rem 0.5rem;
            border-radius: 9999px;
            font-size: 0.75rem;
            font-weight: 500;
            background-color: rgba(59, 130, 246, 0.1);
            color: #60a5fa;
        }}

        .btn {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 0.4rem 0.75rem;
            font-size: 0.8rem;
            font-weight: 500;
            border-radius: 6px;
            text-decoration: none;
            transition: all 0.2s ease;
            margin-right: 0.5rem;
            margin-bottom: 0.25rem;
            border: 1px solid transparent;
        }}

        .btn-google {{
            background-color: rgba(255, 255, 255, 0.1);
            color: #f8fafc;
            border-color: rgba(255, 255, 255, 0.2);
        }}

        .btn-google:hover {{
            background-color: rgba(255, 255, 255, 0.2);
            transform: translateY(-1px);
        }}

        .btn-linkedin {{
            background-color: rgba(10, 102, 194, 0.15);
            color: #60a5fa;
            border-color: rgba(10, 102, 194, 0.3);
        }}

        .btn-linkedin:hover {{
            background-color: rgba(10, 102, 194, 0.3);
            transform: translateY(-1px);
        }}

        .actions-cell {{
            white-space: nowrap;
        }}
    </style>
</head>
<body>

    <header>
        <h1>Plan Sponsor Leads - {state}</h1>
        <p class="subtitle">Generated on {date} | Plan Year: {plan_year} | Participants: {min_p} - {max_p}</p>
    </header>

    <div class="table-container">
        <table>
            <thead>
                <tr>
                    <th>EIN</th>
                    <th>Sponsor Name</th>
                    <th>Plan Name</th>
                    <th class="numeric">Participants</th>
                    <th class="numeric">EOY Assets</th>
                    <th class="numeric">Avg Asset/Partcp</th>
                    <th class="numeric">Asset Grwth %</th>
                    <th class="numeric">Loan Pct %</th>
                    <th>Company Website</th>
                    <th>LinkedIn Page</th>
                </tr>
            </thead>
            <tbody>
                {table_rows}
            </tbody>
        </table>
    </div>

</body>
</html>
"""

def get_engine():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    return create_engine(connection_string)

def generate_leads():
    engine = get_engine()
    
    # Check if ALL or single state
    states_to_process = []
    
    if TARGET_STATE.upper() == "ALL":
        # Get all distinct states where condition is met to iterate through
        state_query = text(f"""
            SELECT DISTINCT state 
            FROM historical_filings hf JOIN schedule_h h USING (ack_id)
            WHERE hf.plan_year = :year
            AND hf.participants_eoy BETWEEN :min_p AND :max_p
            AND h.partcp_loans_eoy_amt > 0
            AND state IS NOT NULL AND state != ''
        """)
        with engine.connect() as conn:
            result = conn.execute(state_query, {
                "year": PLAN_YEAR, 
                "min_p": MIN_PARTICIPANTS, 
                "max_p": MAX_PARTICIPANTS
            })
            states_to_process = [row[0] for row in result]
            print(f"Discovered {len(states_to_process)} states to process for 'ALL' flag.")
    else:
        states_to_process = [TARGET_STATE]

    # Create output directory
    output_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
    os.makedirs(output_dir, exist_ok=True)
    
    date_str = datetime.datetime.now().strftime("%Y%m%d")
    
    for state in states_to_process:
        print(f"Processing state: {state}...")
        
        query = text(f"""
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
                h.net_assets_eoy_amt / NULLIF(hf.participants_eoy, 0) AS avg_asset_participant
            FROM historical_filings hf 
            JOIN schedule_h h USING (ack_id)
            WHERE hf.plan_year = :year
              AND hf.participants_eoy BETWEEN :min_p AND :max_p
              AND h.partcp_loans_eoy_amt > 0
              AND hf.state = :state
            ORDER BY hf.plan_year, avg_asset_participant DESC
            LIMIT :limit
        """)
        
        # Execute query into pandas DataFrame
        with engine.connect() as conn:
            df = pd.read_sql(query, conn, params={
                "year": PLAN_YEAR,
                "min_p": MIN_PARTICIPANTS,
                "max_p": MAX_PARTICIPANTS,
                "state": state,
                "limit": LIMIT_PER_STATE
            })
            
        if df.empty:
            print(f"  No records found for {state}. Skipping.")
            continue
            
        # Add search links. Paid SerpApi enrichment is opt-in for cost control.
        GoogleSearch = None
        serpapi_calls = 0
        if ENABLE_SERPAPI_ENRICHMENT and SERPAPI_KEY:
            from serpapi import GoogleSearch
        
        website_urls = []
        linkedin_urls = []
        is_direct_web = []
        is_direct_lin = []
        
        counter = 0
        for _, row in df.iterrows():
            sponsor = str(row['sponsor_name']) if pd.notnull(row['sponsor_name']) else ""
            state_val = str(row['state']) if pd.notnull(row['state']) else ""
            city_val = str(row['city']) if 'city' in row and pd.notnull(row['city']) else ""
            zip_val = str(row['zip']) if 'zip' in row and pd.notnull(row['zip']) else ""
            
            web_url = ""
            lin_url = ""
            api_web = False
            api_lin = False
            per_company_calls = 0
            
            if sponsor and ENABLE_SERPAPI_ENRICHMENT and GoogleSearch and serpapi_calls < SERPAPI_MAX_CALLS:
                # Paid website enrichment uses one location-aware query per company until the cap is hit.
                if serpapi_calls < SERPAPI_MAX_CALLS and per_company_calls < SERPAPI_MAX_CALLS_PER_COMPANY:
                    print(f"  [SerpApi] Fetching Website for: {sponsor}")
                    try:
                        params = {
                            "q": official_site_query(sponsor, city=city_val, state=state_val, zip_code=zip_val),
                            "api_key": SERPAPI_KEY,
                            "engine": "google",
                            "num": 10,
                        }
                        search = GoogleSearch(params)
                        results = search.get_dict()
                        serpapi_calls += 1
                        per_company_calls += 1
                        if "organic_results" in results and len(results["organic_results"]) > 0:
                            web_url = results["organic_results"][0]["link"]
                            api_web = True
                    except Exception as e:
                        print(f"  Error fetching website: {e}")
                
                if serpapi_calls < SERPAPI_MAX_CALLS and per_company_calls < SERPAPI_MAX_CALLS_PER_COMPANY:
                    print(f"  [SerpApi] Fetching LinkedIn for: {sponsor}")
                    try:
                        params = {
                            "q": linkedin_company_query(sponsor, city=city_val, state=state_val),
                            "api_key": SERPAPI_KEY,
                            "engine": "google",
                            "num": 10,
                        }
                        search = GoogleSearch(params)
                        results = search.get_dict()
                        serpapi_calls += 1
                        per_company_calls += 1
                        if "organic_results" in results and len(results["organic_results"]) > 0:
                            lin_url = results["organic_results"][0]["link"]
                            api_lin = True
                    except Exception as e:
                        print(f"  Error fetching linkedin: {e}")

            # Fallbacks for empty or beyond limit
            if not web_url:
                web_url = google_url(official_site_query(sponsor, city=city_val, state=state_val, zip_code=zip_val))
            if not lin_url:
                lin_url = google_url(linkedin_company_query(sponsor, city=city_val, state=state_val))
                
            website_urls.append(web_url)
            linkedin_urls.append(lin_url)
            is_direct_web.append(api_web)
            is_direct_lin.append(api_lin)
            
            counter += 1
            
        df['website_url'] = website_urls
        df['linkedin_url'] = linkedin_urls
        
        # Generate CSV
        csv_filename = os.path.join(output_dir, f"{state}_{date_str}.csv")
        df.to_csv(csv_filename, index=False)
        print(f"  -> Generated {csv_filename} ({len(df)} records)")
        
        # Generate HTML
        html_rows = []
        counter = 0
        for _, row in df.iterrows():
            sponsor = row['sponsor_name'] if pd.notnull(row['sponsor_name']) else 'Unknown'
            # Format numbers safely
            assets_eoy = f"${row['net_assets_eoy_amt']:,.0f}" if pd.notnull(row['net_assets_eoy_amt']) else 'N/A'
            avg_asset = f"${row['avg_asset_participant']:,.0f}" if pd.notnull(row['avg_asset_participant']) else 'N/A'
            growth = f"{row['asset_pct_growth']:.1f}%" if pd.notnull(row['asset_pct_growth']) else 'N/A'
            loan_pct = f"{row['loan_pct_assets']:.1f}%" if pd.notnull(row['loan_pct_assets']) else 'N/A'
            
            # Growth color formatting
            growth_color = "var(--success-color)" if pd.notnull(row['asset_pct_growth']) and row['asset_pct_growth'] > 0 else "var(--warning-color)"
            
            # Formatting the buttons based on if they are API resolved
            api_web = is_direct_web[counter]
            api_lin = is_direct_lin[counter]
            
            web_class = "btn-google" if not api_web else "btn-google"
            web_label = "Google Search" if not api_web else "★ Direct Website"
            web_style = "" if not api_web else "border-color: var(--success-color); color: var(--success-color);"
            
            lin_class = "btn-linkedin" if not api_lin else "btn-linkedin"
            lin_label = "LinkedIn Search" if not api_lin else "★ Direct LinkedIn"
            lin_style = "" if not api_lin else "border-color: var(--success-color); color: var(--success-color);"
            
            html_rows.append(f"""
                <tr>
                    <td><span class="badge">{row['ein']}</span></td>
                    <td class="sponsor-name">{sponsor}</td>
                    <td><div style="max-width: 250px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="{row['plan_name']}">{row['plan_name']}</div></td>
                    <td class="numeric">{row['participants_eoy']:.0f}</td>
                    <td class="numeric">{assets_eoy}</td>
                    <td class="numeric">{avg_asset}</td>
                    <td class="numeric" style="color: {growth_color}; font-weight: 500;">{growth}</td>
                    <td class="numeric">{loan_pct}</td>
                    <td>
                        <a href="{row['website_url']}" target="_blank" class="btn {web_class}" style="{web_style}">{web_label}</a>
                    </td>
                    <td>
                        <a href="{row['linkedin_url']}" target="_blank" class="btn {lin_class}" style="{lin_style}">{lin_label}</a>
                    </td>
                </tr>
            """)
            counter += 1
            
        html_content = HTML_TEMPLATE.format(
            state=state,
            date=datetime.datetime.now().strftime("%B %d, %Y"),
            plan_year=PLAN_YEAR,
            min_p=MIN_PARTICIPANTS,
            max_p=MAX_PARTICIPANTS,
            table_rows="\n".join(html_rows)
        )
        
        html_filename = os.path.join(output_dir, f"{state}_{date_str}.html")
        with open(html_filename, "w", encoding="utf-8") as f:
            f.write(html_content)
        print(f"  -> Generated {html_filename}")

    print("✅ Lead generation complete.")

if __name__ == "__main__":
    generate_leads()
