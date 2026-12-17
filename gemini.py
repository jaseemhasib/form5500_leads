import os
import json
import time
import platform
import re
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

# ==========================================
# CONFIGURATION
# ==========================================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATA_DIR = os.path.join(BASE_DIR, "data_files")
RANGES_FILE = os.path.join(DATA_DIR, "successful_ranges.json")

YEARS_TO_SCRAPE = ["2019", "2020", "2021", "2022", "2023", "2024"]
MIN_ASSETS = "100000"
ABSOLUTE_MIN_PARTICIPANTS = 50

os.makedirs(DATA_DIR, exist_ok=True)

def load_cached_ranges():
    if os.path.exists(RANGES_FILE):
        with open(RANGES_FILE, 'r') as f:
            return json.load(f)
    return {}

def save_cached_ranges(ranges_dict):
    with open(RANGES_FILE, 'w') as f:
        json.dump(ranges_dict, f, indent=4)

def expand_accordion(page, section_name):
    """Helper function to click the category label to expand the '+' accordion."""
    print(f"Expanding category: {section_name}...")
    try:
        category = page.get_by_role("button", name=section_name)
        category.wait_for(state="attached", timeout=5000)
        
        # Check if it's already expanded
        if category.get_attribute("aria-expanded") != "true":
            category.click()
            time.sleep(1)
    except Exception as e:
        print(f"Note: Could not explicitly expand {section_name}. Error: {e}")

def setup_static_filters(page):
    """Clicks 'Show Filters', expands necessary categories, and sets static filters."""
    print("Opening filters panel...")
    page.get_by_role("button", name="Show Filters").click()
    time.sleep(1) 

    # 1. Expand and select Pension Types
    expand_accordion(page, "Defined Contribution Pension Types")
    print("Clicking links for 2E and 2F...")
    page.locator('a.usa-link:has-text("2E Profit-sharing:")').click()
    time.sleep(2) # Give it time to search
    page.locator('a.usa-link:has-text("2F ERISA section 404(c) plan:")').click()
    time.sleep(2)

    # 2. Expand and set Assets
    expand_accordion(page, "Assets")
    print("Setting Minimum Assets to 100,000...")
    page.locator("div").filter(has_text=re.compile(r"^Assets Range:$")).locator("input").first.fill(MIN_ASSETS)

    # 3. Expand Participants (We do this here so it stays open for the dynamic loop)
    expand_accordion(page, "Participants")

def apply_dynamic_filters(page, year, min_part, max_part):
    """Sets the year and participant ranges, then executes the search."""
    print(f"Applying filters -> Year: {year}, Participants: {min_part} to {max_part if max_part else 'MAX'}")
    
    # For Plan Year, since it's an accordion, we first apply it using the main search drop-down as discovered by the subagent!
    page.locator("#categoryType").select_option("Plan Year")
    page.locator("#search-field").fill(year)

    participants_container = page.locator("div").filter(has_text=re.compile(r"^Participants:$"))
    participants_container.locator("input").first.fill(str(min_part))
    
    if max_part:
        participants_container.locator("input").last.fill(str(max_part))
    else:
        participants_container.locator("input").last.fill("") 

    go_button = page.get_by_role("button", name="Go!")
    if go_button.is_visible():
        go_button.click()
    else:
        participants_container.locator("input").last.press("Enter")

    page.wait_for_load_state("networkidle")
    time.sleep(2) 

def get_results_count(page):
    """Extracts the number of results from the UI."""
    try:
        count_element = page.get_by_text("Results Count:")
        text = count_element.inner_text() 
        count_str = ''.join(filter(str.isdigit, text))
        return int(count_str) if count_str else 0
    except Exception:
        print("Could not read results count. Assuming 0.")
        return 0

def download_data(page, year, min_part, max_part):
    year_dir = os.path.join(DATA_DIR, str(year))
    os.makedirs(year_dir, exist_ok=True)

    filename = f"form_500_{min_part}_{max_part}.csv" if max_part else f"form_500_g{min_part}.csv"
    filepath = os.path.join(year_dir, filename)

    print(f"Downloading to {filepath}...")
    
    with page.expect_download(timeout=60000) as download_info:
        page.get_by_role("button", name="Export to CSV").click()

    download = download_info.value
    download.save_as(filepath)
    print("Download complete.")

def scrape_year(page, year, cached_ranges):
    print(f"\n--- Starting Year: {year} ---")
    
    if cached_ranges:
        print("Using cached ranges from prior execution...")
        for r in cached_ranges:
            apply_dynamic_filters(page, year, r['min'], r['max'])
            download_data(page, year, r['min'], r['max'])
        return cached_ranges

    successful_ranges = []
    current_min = 2900
    current_max = None

    while current_min >= ABSOLUTE_MIN_PARTICIPANTS:
        apply_dynamic_filters(page, year, current_min, current_max)
        count = get_results_count(page)
        print(f"Results count: {count}")

        if count <= 5000:
            if count > 0:
                download_data(page, year, current_min, current_max)
            
            successful_ranges.append({"min": current_min, "max": current_max})
            
            if current_max is None:
                current_max = current_min - 1
            else:
                current_max = current_min - 1
                
            current_min = max(ABSOLUTE_MIN_PARTICIPANTS, current_max // 2)
            
            if current_max < ABSOLUTE_MIN_PARTICIPANTS:
                break 
                
        else:
            print("Row count exceeds 5000. Adjusting minimum up by 25...")
            current_min += 25
            
            if current_max and current_min > current_max:
                print("Error: Minimum exceeded maximum. Data too dense for this window size.")
                break
                
    return successful_ranges

def main():
    cached_ranges_dict = load_cached_ranges()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=500) 
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        print("Navigating to EFAST...")
        page.goto("https://www.efast.dol.gov/5500Search/", wait_until="networkidle")

        setup_static_filters(page)

        prior_year_ranges = []
        for year in YEARS_TO_SCRAPE:
            ranges_to_use = prior_year_ranges if prior_year_ranges else cached_ranges_dict.get(year, [])
            used_ranges = scrape_year(page, year, ranges_to_use)
            
            prior_year_ranges = used_ranges
            cached_ranges_dict[year] = used_ranges
            save_cached_ranges(cached_ranges_dict)

        print("\nAll years processed successfully.")
        browser.close()

if __name__ == "__main__":
    main()