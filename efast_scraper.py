import os
import time
import json
from playwright.sync_api import sync_playwright

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data_files")
os.makedirs(DATA_DIR, exist_ok=True)

YEARS = ["2024"]

def safe_click(page, locator):
    """
    Clicks an element and explicitly waits for the UI to stabilize.
    Crucial for EFAST because every filter click triggers a 'Searching...' overlay
    which intercepts subsequent actions if we don't wait.
    """
    locator.scroll_into_view_if_needed()
    locator.click()
    page.wait_for_load_state("networkidle")
    time.sleep(1) # Extra buffer for React/Angular component rendering

def expand_accordion(page, name):
    """Robust mechanism to open an accordion without toggling it closed."""
    print(f"Expanding accordion: '{name}'")
    btn = page.get_by_role("button", name=name)
    btn.wait_for(state="attached", timeout=5000)
    
    if btn.get_attribute("aria-expanded") != "true":
        btn.scroll_into_view_if_needed()
        btn.click()
        time.sleep(1)

def apply_static_filters(page):
    """
    Agent 1 (Static Config): Sets base conditions ensuring we see row changes successfully.
    """
    print("\n[Phase 1] Establishing Base Static Filters...")
    page.get_by_role("button", name="Show Filters").click()
    page.wait_for_load_state("networkidle")

    # 1. Pension Types (2E and 2F)
    expand_accordion(page, "Defined Contribution Pension Types")
    print(" -> Selecting 2E Profit-sharing...")
    safe_click(page, page.locator('a.usa-link:has-text("2E Profit-sharing:")'))
    
    print(" -> Selecting 2F ERISA section 404(c) plan...")
    safe_click(page, page.locator('a.usa-link:has-text("2F ERISA section 404(c) plan:")'))

    # 2. Assets (>= 100,000)
    expand_accordion(page, "Assets")
    print(" -> Setting Minimum Assets to 100,000...")
    
    # Robust Scoped Locator: Find the Assets button, go up to its parent section, find the first input inside.
    assets_container = page.get_by_role("button", name="Assets").locator("..").locator("..")
    assets_container.locator("input").first.fill("100000")
    
    apply_btn = assets_container.get_by_role("button", name="Apply")
    safe_click(page, apply_btn)
    
    print("[Phase 1 Complete] Base filters applied.\n")

def check_results_count(page):
    """Reads the current number of rows to verify our interactions are working."""
    try:
        # Give UI a moment to populate the results tag
        page.wait_for_selector('text="Results Count:"', state="attached", timeout=5000)
        parent_div = page.locator('text="Results Count:"').locator("..")
        text = parent_div.inner_text().strip()
        print(f"    Current UI Validation: {text}")
        
        if "maximum" in text.lower():
            return 5001 # Treat as overflow to force bounding logic!
            
        count_str = ''.join(filter(str.isdigit, text))
        return int(count_str) if count_str else 0
    except Exception as e:
        print("    [Warning] Could not extract result count.")
        return 0

def run_scraper():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=50) # Visible for debugging
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        print("Navigating to EFAST Search...")
        page.goto("https://www.efast.dol.gov/5500Search/", wait_until="networkidle")

        # Execute Phase 1
        apply_static_filters(page)
        base_count = check_results_count(page)
        
        print(f"\n[Phase 2] Beginning Dynamic Year & Participant Chunking... (Base rows: {base_count})")
        
        # Make sure Participant accordion is available for the inner loop
        expand_accordion(page, "Participants")
        parts_container = page.get_by_role("button", name="Participants").locator("..").locator("..")
        parts_apply_btn = parts_container.get_by_role("button", name="Apply")

        for year in YEARS:
            print(f"\n--- Processing Year {year} ---")
            
            # Using Plan Years accordion
            expand_accordion(page, "Plan Years")
            
            # If it's not the first year, unselect the previous one
            if year != YEARS[0]:
                prev_year = YEARS[YEARS.index(year)-1]
                print(f" -> Unselecting previous year {prev_year}...")
                safe_click(page, page.locator(f'a.usa-link:has-text("{prev_year}")').first)
                
            print(f" -> Selecting year {year}...")
            safe_click(page, page.locator(f'a.usa-link:has-text("{year}")').first)
            
            year_count = check_results_count(page)
            print(f" -> Total rows for {year} before breaking down into Participants: {year_count}")
            # Dynamic Participant Bounding Loop (Inverted Top-Down)
            current_max = None
            current_min = 2500 # Configured starting min_participants
            
            min_input = parts_container.locator("input").first
            max_input = parts_container.locator("input").last
            
            def save_payload(min_val, max_val):
                print(f" -> Saving payload for chunk [{min_val} to {'MAX' if max_val is None else max_val}]...")
                try:
                    with page.expect_download(timeout=60000) as download_info:
                        page.get_by_role("button", name="Export to CSV").click()
                    download = download_info.value
                    max_str = str(max_val) if max_val is not None else "MAX"
                    filepath = os.path.join(DATA_DIR, year, f"form_500_{min_val}_{max_str}.csv")
                    download.save_as(filepath)
                    print(f" -> Download saved completely to: {filepath}!")
                except Exception as e:
                    print(f" -> [!] Download failed: {e}")

            bs_mode = False
            search_low = None
            search_high = None
            going_down = False 
            
            while True:
                # Prevent bounds inversion! If min surpasses max, we've zeroed in explicitly.
                if current_max is not None and current_min > current_max:
                    print(f"    [!] Bounds inverted ({current_min} > {current_max}). Clamping min to max.")
                    current_min = current_max
                
                max_display = "unbounded" if current_max is None else str(current_max)
                print(f"\n -> Testing Participant Filter chunk: [{current_min} to {max_display}]")
                min_input.fill(str(current_min))
                
                if current_max is None:
                    max_input.fill("")
                else:
                    max_input.fill(str(current_max))
                    
                safe_click(page, parts_apply_btn)
                
                # Check for "no results found" modal and close it before clicking anything else
                try:
                    if page.locator("efast-modal-not-found").is_visible(timeout=500):
                        print("    [!] 'No Results Found' Modal detected. Closing it.")
                        # Press escape or click close
                        page.keyboard.press("Escape")
                        time.sleep(1)
                except Exception:
                    pass
                    
                chunk_count = check_results_count(page)
                
                if chunk_count > 5000:
                    # If we are already squeezed as tight as possible (min == max)
                    if current_max is not None and current_min == current_max:
                        print(f"    [!] OVERFLOW at exact bound {current_min}. Data is unbreakable. Forcing download!")
                        save_payload(current_min, current_max)
                        bs_mode = False
                        going_down = False
                        current_max = current_min - 1
                        current_min = max(current_max - 500, 200)
                        if current_max < 200:
                            break
                        continue

                    if bs_mode:
                        search_low = current_min + 1
                        if search_low > search_high:
                            print(f"    [!] Binary search exhausted. Saving fallback safe ceiling: {search_high}.")
                            current_min = search_high
                            min_input.fill(str(current_min))
                            safe_click(page, parts_apply_btn) # Revert UI
                            save_payload(current_min, current_max)
                            bs_mode = False
                            going_down = False
                            current_max = current_min - 1
                            current_min = max(current_max - 500, 200)
                            if current_max < 200:
                                break
                        else:
                            current_min = (search_low + search_high) // 2
                            print(f"    [!] Binary search probing mid-point UP: {current_min}")
                    else:
                        if going_down:
                            print(f"    [!] Overflow reached during descent. Entering Binary Search Micro-Bisection.")
                            bs_mode = True
                            search_low = current_min + 1
                            search_high = current_min + 49
                            if current_max is not None and search_high > current_max:
                                search_high = current_max
                            if search_low > search_high:
                                search_low = search_high
                            current_min = (search_low + search_high) // 2
                        else:
                            print("    [!] Bound too large statically. Shrinking window by pushing min UP 50.")
                            current_min += 50
                            if current_max is not None and current_min > current_max:
                                current_min = current_max
                                going_down = True

                elif chunk_count >= 4500:
                    # Target 4500-5000 Golden Zone hit gracefully
                    print(f" -> Golden Zone hit ({chunk_count} rows). Perfect efficiency.")
                    save_payload(current_min, current_max)
                    
                    bs_mode = False
                    going_down = False
                    current_max = current_min - 1
                    current_min = max(current_max - 500, 200)
                    if current_max < 200:
                        break
                        
                else:
                    # Count < 4500
                    if current_min == 200:
                        print(f" -> Reached absolute floor of 200. Saving final {chunk_count} rows.")
                        if chunk_count > 0:
                            save_payload(current_min, current_max)
                        break

                    if bs_mode:
                        search_high = current_min - 1
                        if search_low > search_high:
                            print(f"    [!] Binary search exhausted (< 4500). Saving safe payload immediately.")
                            save_payload(current_min, current_max)
                            bs_mode = False
                            going_down = False
                            current_max = current_min - 1
                            current_min = max(current_max - 500, 200)
                            if current_max < 200:
                                break
                        else:
                            current_min = (search_low + search_high) // 2
                            print(f"    [!] Binary search probing mid-point DOWN: {current_min}")
                    else:
                        print(" -> Room for more records (<4500). Expanding window DOWN by 50.")
                        current_min = max(current_min - 50, 200)
                        going_down = True

        time.sleep(2)
        browser.close()

if __name__ == "__main__":
    run_scraper()
