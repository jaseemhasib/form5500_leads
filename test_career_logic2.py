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

def get_url_score(url):
    parsed = urllib.parse.urlparse(url)
    path = parsed.path.strip('/').lower()
    
    depth = 0 if not path else len(path.split('/'))
    
    # Penalize extreme depths (e.g., individual job postings like /job/12345/senior-sous-chef)
    score = depth * 10
    
    url_lower = url.lower()
    
    # Massive bonus for containing high-level career indicators
    if 'career' in url_lower:
        score -= 25
    if 'job' in url_lower:
        score -= 25
    if 'about' in url_lower:
        score -= 10
        
    # Penalize homepage if we are actively looking for a careers page
    if depth == 0:
        score += 20
        
    # Penalize common job boards unless they are a company ATS subdomain
    if any(b in url_lower for b in ['glassdoor', 'indeed', 'linkedin', 'yelp', 'facebook', 'twitter', 'instagram']):
        score += 100
        
    return score

for sponsor, state in sponsors:
    print(f"\n============================\nSearching for: {sponsor}")
    
    q = f'"{sponsor}" {state} careers OR jobs'
    search = GoogleSearch({"q": q, "api_key": SERPAPI_KEY})
    res = search.get_dict()
    
    if "organic_results" in res and res["organic_results"]:
        valid_results = []
        for top in res["organic_results"][:5]:
            link = top.get('link')
            score = get_url_score(link)
            valid_results.append((link, score, top.get('title')))
            print(f"  - [{score}] {link}")
            
        # Sort by score (lowest is best)
        valid_results.sort(key=lambda x: x[1])
        print(f"\n  BEST PICK: {valid_results[0][0]} ({valid_results[0][2]})")
    else:
        print("No organic results.")
