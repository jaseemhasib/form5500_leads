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

output = "# Top 10 Companies: Career Page Extraction Test\n\n"
output += "Testing the logic of looking for sitelinks containing: `career`, `job`, `opportunit`, `join`, `opening`, `about`.\n\n"

for sponsor in sponsors:
    output += f"### {sponsor}\n"
    
    params = {
        "q": f"{sponsor} official website",
        "api_key": SERPAPI_KEY
    }
    search = GoogleSearch(params)
    results = search.get_dict()
    
    if "organic_results" in results and len(results["organic_results"]) > 0:
        top = results["organic_results"][0]
        main_link = top.get('link')
        output += f"- **Main Link**: `{main_link}`\n"
        
        final_link = main_link
        matched_title = None
        all_sitelinks = []
        
        if "sitelinks" in top:
            sitelinks = top["sitelinks"]
            if "inline" in sitelinks:
                all_sitelinks.extend(sitelinks["inline"])
            if "expanded" in sitelinks:
                all_sitelinks.extend(sitelinks["expanded"])
                
            for sl in all_sitelinks:
                title = sl.get("title", "").lower()
                if any(kw in title for kw in ["career", "job", "opportunit", "join", "opening", "about"]):
                    final_link = sl.get("link", final_link)
                    matched_title = sl.get("title")
                    break
        
        if final_link != main_link:
            output += f"- **Extracted Link**: `{final_link}` (Matched Sitelink: *{matched_title}*)\n"
        else:
            if all_sitelinks:
                output += f"- **Extracted Link**: NONE (Sitelinks existed, but no keywords matched)\n"
            else:
                output += f"- **Extracted Link**: NONE (No Sitelinks found by Google)\n"
    else:
        output += "- **Error**: No organic results found.\n"
    output += "\n"

os.makedirs("output", exist_ok=True)
with open(os.path.join("output", "career_logic_test.md"), "w") as f:
    f.write(output)
print("Finished!")
