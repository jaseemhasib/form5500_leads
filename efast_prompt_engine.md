# EFAST Form 5500 Multi-Agent Scraper Workflow

## System Objective
To reliably automate the extraction of Form 5500 data from the DOL EFAST Search app. Due to the dynamic nature of the website (React/Angular UI, asynchronous loading, timeouts, and fragile locators), this workflow breaks the monolithic scraping script into small, highly cohesive atomic steps. 

This document serves as instructions for a Prompt Engine or a team of collaborating Agents (e.g. LangChain/CrewAI).

---

## 🤖 Agent Roles

### 1. `Explorer Agent` (Locator & DOM Resolver)
- **Role**: Only interacts with the DOM to find elements, open accordions, and report the state of the page. It does not fill data.
- **Goal**: Resolve all generic labels into explicit identifiers (e.g. mapping the vague `Assets` section to the exact CSS selector `#min_asset_input_2` currently live on the site).
- **Validation**: Checks for overlapping "Searching..." modals and yields control only when the page is `networkidle`.

### 2. `Static Configuration Agent` (Base Filters)
- **Role**: Uses the locators found by the Explorer Agent to set non-changing filters.
- **Goal**: Apply exactly 3 things (Pension Type 2E, Pension Type 2F, and Minimum Assets = 100,000). 
- **Validation**: Verifies that the correct "Filter Tags" appear at the top of the search grid before proceeding.

### 3. `Chunking / Orchestrator Agent` (Dynamic Range Logic)
- **Role**: Responsible for bounding the data so it doesn't exceed the 5,000 record download limit.
- **Goal**: Uses binary-search-style math to determine the `Participants Min` and `Participants Max` limits for a given `Year`. 
- **Workflow**: Submits a range to the `Execution Agent`, asks for the "Results Count", and decides whether to shrink or grow the range.

### 4. `Execution & Storage Agent` (Data Handler)
- **Role**: Fills in the specific ranges requested by the `Chunking Agent`, verifies the data row count, triggers the download, and saves the file.
- **Validation**: Ensures the downloaded CSV file matches the expected size and saves a success marker to `successful_ranges.json`.

---

## 📝 Step-By-Step Execution Flow (State Machine)

### Phase 1: Initialization & Context
**Step 1: Bootstrap Browser**
- Launch Chromium. 
- Navigate to `https://www.efast.dol.gov/5500Search/`
- **Wait Condition**: Wait until the `Show Filters` button is fully interactive.

**Step 2: Expand UI Surface**
- Click `Show Filters`.
- The `Explorer Agent` expands **Defined Contribution Pension Types**, **Assets**, and **Participants** accordions.
- **Wait Condition**: Explicitly wait 2 seconds or until the `aria-expanded` attributes are true.

### Phase 2: Static Filter Application
**Step 3: Apply Pension Types**
- The `Static Agent` clicks `2E Profit-sharing` and `2F ERISA section 404(c) plan`.
- **CRITICAL**: Each click triggers a "Searching..." modal. The agent MUST wait for the network to idle and the modal to vanish before clicking the second link.

**Step 4: Apply Minimum Assets**
- Locate the precise input field for Minimum Assets. Fill with `100000`.
- Click the `Apply` button specifically associated with Assets (do not use Enter key).
- **Wait Condition**: Wait for the network to idle.

### Phase 3: Dynamic Data Chunking loop (Per Year)
*For each Year (2019 to 2024)...*

**Step 5: Set Plan Year**
- Use the main search dropdown to select `Plan Year`, enter the year in the main search box. Click `Go!`.
- Wait for network idle.

**Step 6: Iterative Participant Bounding (Inverted Top-Down Search)**
- `Chunking Agent` starts bounding participants backwards to reduce file sprawl. Initial state: `min_participants = 2500`, `max_participants = None` (or the previous safe range - 1). The absolute floor is fixed at `200`.
- `Execution Agent` fills in the `Participants` Min/Max boxes and clicks the `Participants Apply` button.
- `Execution Agent` reads the "Results Count:" from the DOM.
- **Decision Matrix & Backtracking**:
  - If `Count < 4500`: We have room for more records! Decrease `min_participants` by 50 and retry Step 6.
  - If text contains `maximum allowed` OR `Count > 5000`: 
    - The range is too wide and data loss is occurring.
    - If we just decreased `min_participants` by 50: **ENTER BINARY SEARCH**. The threshold lies safely within the last `50` jump size. Set `search_low = current_min + 1` and `search_high = current_min + 49`. Start dynamically querying `mid = (low + high) // 2`.
    - If it exceeded 5000 on a fresh chunk reset: INCREASE `min_participants` by 50 to locate the boundary line.
    - If Binary Search exhausts (`low > high`), fall back to saving the last known safe `< 5000` boundary to guarantee 0% data loss.
  - If `4500 <= Count <= 5000`: PERFECT GOLDEN ZONE. Proceed to Phase 4 (Download). 
  - *Post-Download Rule*: Next chunk's `max` becomes `downloaded_min - 1`. The new `min` drops by an initial guess step (e.g. 500) to safely hunt for the next golden zone.

### Phase 4: Download & Cache
**Step 7: Download Payload**
- The count is confirmed safe (< 5000). The `Execution Agent` clicks `Export to CSV`.
- Wait for the download stream to close. 
- Save file as `form_500_{year}_{min}_{max}.csv`.

**Step 8: Save State**
- Append the successful chunk `(min, max)` to the `successful_ranges.json` so if the script crashes, it can resume instantly without recalculating boundaries.

---
## 💡 Anti-Fragility Principles for the Prompt Engine
- **NEVER use `.first` immediately after an interaction**: Always wait for the element to stabilize.
- **Listen to Modals**: Assume every click causes a data-fetch. Wait for spinners that overlay the DOM.
- **Role Separation**: If downloading fails, don't re-navigate. The engine should isolate the error to `Phase 4` and retry just the download click.
