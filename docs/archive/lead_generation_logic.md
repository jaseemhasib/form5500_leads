# Archived Context

This document is historical context only. The live product and execution spec is `agentic_lead_mining_plan.md` in the project root. In particular, the old careers/jobs/ATS SerpApi flow described below is out of scope for V1 and should not be implemented as active behavior.

# Automated Form 5500 Lead Generation & Enrichment Pipeline

This document serves as the master specification for the Form 5500 Lead Generation tool. It has been updated to reflect the transition from a static Python script to a fully dynamic, interactive Flask web application.

## 1. System Architecture
The application runs as a local web dashboard via Flask (`app.py`). 
- **Backend (`app.py`)**: Handles API routes, establishes SQLAlchemy connections to the `form5500` MySQL database, executes dynamic SQL based on user filters, and performs on-demand SerpApi enrichment.
- **Frontend (`leads.html`)**: A responsive, dark-mode dashboard that sends async AJAX (`fetch`) requests to the backend. It dynamically renders the results table and handles user inputs.

## 2. API Endpoints
- `/leads`: Renders the main dashboard HTML interface.
- `/api/lead_filters`: Executes on page load. Queries the database to extract all distinct `plan_year` values and valid `state` codes (filtered strictly to 50 US States + DC + PR) to populate the frontend dropdowns.
- `/api/generate_leads`: The core search engine. Accepts JSON payloads of the user's filters, safely injects them into a parameterized SQL `WHERE` clause, and returns the top 500 results ordered by plan year and average assets per participant.
- `/api/enrich_url`: Accepts an EIN/Sponsor Name and executes a targeted Google Search via SerpApi.
  - **Name Cleaner**: Before executing any search, the backend mathematically strips formal legal jargon (`INC`, `LLC`, `LTD`, `DBA`, etc.) to isolate the core brand name.
  - **Career Pages**: Executes a query for `{Cleaned Name} careers OR jobs` and applies a "Smart Scoring Algorithm" to the top 5 organic results. This algorithm aggressively penalizes long URL paths (direct job listings) and third-party boards (Indeed, Glassdoor), prioritizing the highest-level, generalized career hub (e.g., `company.com/jobs/`).
  - **ATS (Applicant Tracking Systems)**: Generates a highly targeted Google Dork query aimed exclusively at outsourced hiring platforms (Greenhouse, Lever, BambooHR, Workday) to bypass standard websites and locate active job boards.

## 3. Data & SQL Logic
The core SQL query joins `historical_filings` (for sponsor info) with `schedule_h` (for financial data). 
We also perform a `LEFT JOIN` on `historical_filings` against itself for the *previous year* to calculate accurate Year-Over-Year (YoY) growth.

### Calculated Columns
1. **Asset Growth %**: `100 * (current_year.net_assets_eoy_amt / current_year.net_assets_boy_amt - 1)`
2. **Loan % of Assets**: `100 * (current_year.partcp_loans_eoy_amt / current_year.net_assets_eoy_amt)`
3. **Avg Asset/Participant**: `current_year.net_assets_eoy_amt / current_year.participants_eoy`
4. **Employee Growth %**: `100 * (current_year.participants_eoy / previous_year.participants_eoy - 1)`

## 4. GUI Layout & Design Specifications
The GUI should use a premium, dark-mode aesthetic. 
Based on recent feedback, the GUI layout needs to be carefully structured step-by-step to be highly presentable and user-friendly.

### Filter Section Layout
The filter section utilizes a responsive 3-column CSS Flexbox layout to neatly group logical controls together, separated by generous gaps (3rem).

**Column 1: Geographic Focus & Action**
- **Target States**: Multi-select dropdown (max 3), with an "ALL USA" override toggle. Stretches vertically.
- **Generate Leads Button**: Pinned to the bottom of the column to anchor the form.

**Column 2: Core Plan Details**
- **Plan Year**: Dropdown (dynamically populated from the DB).
- **Employees (Participants)**: Sits underneath Plan Year. Features two vertically stacked inputs for "Min" and "Max". Defaults to completely blank (backend auto-defaults Min to 1 if empty).

**Column 3: Financials & Growth**
- **Employee Growth (%)**: Dropdown for mathematical logic (`Above`, `Below`, `Between`). Based on selection, dynamically reveals 1 or 2 text boxes for the percentage bounds.
- **EOY Assets ($M)**: Sits underneath Employee Growth. Features two vertically stacked inputs for "Min" and "Max". Backend multiplies input values by 1,000,000 before executing SQL.

### Results Table
The table requires a horizontal scrollbar (`overflow-x: auto`) and sticky headers to accommodate the large number of data points.
It features three action buttons per row:
- A standard Google Search fallback link button.
- A **`🔍 API`** enrichment button for the Main Website/Career Page.
- A **`🔍 ATS Board`** enrichment button that directly scans Applicant Tracking Systems (Greenhouse, Lever, etc.) for active job postings.

## 5. UX & Validation Rules
- **Caching Bugs**: All text inputs have `autocomplete="off"` to prevent aggressive browsers from automatically injecting previously entered values (like `1` or `0`) into the form fields.
- **Dynamic Defaults**: If the "Min Employees" field is left entirely blank by the user, the backend will dynamically default the query constraint to `>= 1` to ensure only valid plans are returned.
- **Value Parsing**: The Assets fields visually ask for the value in Millions (`$M`). The backend automatically parses this and multiplies the input by `1,000,000` prior to executing the SQL query.

## 6. Deployment Status
- **Status**: ✅ Completed & Integrated
- **Access**: The dynamic pipeline is actively served by the local Flask instance and is accessible via `http://localhost:5003/leads`.

---
