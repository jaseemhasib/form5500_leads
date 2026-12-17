import os
import json
from sqlalchemy import create_engine, text
import os
from serpapi import GoogleSearch
from env_loader import load_local_env

load_local_env()

DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")
SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")

def get_top_10_sponsors():
    engine = create_engine(f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}")
    query = """
    SELECT hf.sponsor_name 
    FROM historical_filings hf
    JOIN schedule_h h USING (ack_id)
    WHERE h.net_assets_eoy_amt IS NOT NULL
    GROUP BY hf.sponsor_name
    ORDER BY MAX(h.net_assets_eoy_amt) DESC
    LIMIT 10
    """
    with engine.connect() as conn:
        res = conn.execute(text(query))
        return [row[0] for row in res]

sponsors = get_top_10_sponsors()
for sponsor in sponsors:
    print(f"\n============================\nSearching for: {sponsor}")
    params = {
        "q": f"{sponsor} official website",
        "api_key": SERPAPI_KEY
    }
    search = GoogleSearch(params)
    results = search.get_dict()
    
    if "organic_results" in results and len(results["organic_results"]) > 0:
        top = results["organic_results"][0]
        print(f"Top Link: {top.get('link')}")
        if "sitelinks" in top:
            sitelinks = top["sitelinks"]
            if "inline" in sitelinks:
                print("Inline Sitelinks:")
                for sl in sitelinks["inline"]:
                    print(f"  - {sl.get('title')} -> {sl.get('link')}")
            if "expanded" in sitelinks:
                print("Expanded Sitelinks:")
                for sl in sitelinks["expanded"]:
                    print(f"  - {sl.get('title')} -> {sl.get('link')}")
        else:
            print("No sitelinks found.")
    else:
        print("No organic results.")
