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

def get_small_sponsors():
    engine = create_engine(f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}")
    query = """
    SELECT hf.sponsor_name, hf.state
    FROM historical_filings hf
    WHERE hf.participants_eoy BETWEEN 50 AND 100
    GROUP BY hf.sponsor_name, hf.state
    ORDER BY RAND()
    LIMIT 5
    """
    with engine.connect() as conn:
        res = conn.execute(text(query))
        return [(row[0], row[1]) for row in res]

sponsors = get_small_sponsors()

for sponsor, state in sponsors:
    print(f"\n============================\nSearching for: {sponsor} ({state})")
    
    query_str = f'"{sponsor}" {state} careers OR jobs OR openings -glassdoor -indeed -linkedin'
    print(f"Query: {query_str}")
    
    params = {
        "q": query_str,
        "api_key": SERPAPI_KEY
    }
    search = GoogleSearch(params)
    results = search.get_dict()
    
    if "organic_results" in results and len(results["organic_results"]) > 0:
        for i in range(min(3, len(results["organic_results"]))):
            top = results["organic_results"][i]
            print(f"[{i+1}] Title: {top.get('title')}")
            print(f"    Link: {top.get('link')}")
    else:
        print("No organic results.")
