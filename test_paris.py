import json
import os
from serpapi import GoogleSearch

SERPAPI_KEY = os.getenv("SERPAPI_KEY", "")

sponsor = "Paris Cleaners"
state = "" # Or whatever state it is

# 1. Test normal website query
q1 = f"{sponsor} official website"
print(f"Query 1: {q1}")
search1 = GoogleSearch({"q": q1, "api_key": SERPAPI_KEY})
res1 = search1.get_dict()
if "organic_results" in res1 and res1["organic_results"]:
    top = res1["organic_results"][0]
    print(f"Top 1: {top.get('link')}")
    if "sitelinks" in top:
        print("Sitelinks:")
        for k, v in top["sitelinks"].items():
            print(f"  {k}: {v}")

# 2. Test explicit career search query
q2 = f'"{sponsor}" careers OR jobs page -glassdoor -indeed -linkedin'
print(f"\nQuery 2: {q2}")
search2 = GoogleSearch({"q": q2, "api_key": SERPAPI_KEY})
res2 = search2.get_dict()
if "organic_results" in res2 and res2["organic_results"]:
    for i in range(min(3, len(res2["organic_results"]))):
        top = res2["organic_results"][i]
        print(f"[{i+1}] {top.get('title')} -> {top.get('link')}")

