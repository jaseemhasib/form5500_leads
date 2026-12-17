import urllib.parse
import os
from serpapi import GoogleSearch

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")

sponsors = [
    ("Paris Cleaners", ""),
    ("Lockheed Martin", ""),
    ("Accell North America", "WA"),
    ("The Genuine Hospitality Group", "FL")
]

def get_path_depth(url):
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.strip('/')
    if not path:
        return 0
    return len(path.split('/'))

for sponsor, state in sponsors:
    print(f"\n============================\nSearching for: {sponsor}")
    
    q = f'"{sponsor}" {state} careers OR jobs -glassdoor -indeed -linkedin -yelp'
    search = GoogleSearch({"q": q, "api_key": SERPAPI_KEY})
    res = search.get_dict()
    
    if "organic_results" in res and res["organic_results"]:
        valid_results = []
        for top in res["organic_results"][:5]:
            link = top.get('link')
            depth = get_path_depth(link)
            valid_results.append((link, depth, top.get('title')))
            print(f"  - {link} (Depth: {depth})")
            
        # Sort by depth to prefer high-level pages
        valid_results.sort(key=lambda x: x[1])
        print(f"\n  BEST PICK: {valid_results[0][0]} ({valid_results[0][2]})")
    else:
        print("No organic results.")
