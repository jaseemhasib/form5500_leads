# Archived Context

This document is historical context only. The live product and execution spec is `agentic_lead_mining_plan.md` in the project root. Do not treat this archived file as current implementation guidance for lead mining, SerpApi usage, LinkedIn discovery, or outreach workflow.

# Master Architecture: Form 5500 Data Pipeline

## 🎯 Project Objective
An automated, high-performance Python data pipeline designed to ingest, relate, and visualize massive raw historical Department of Labor Form 5500 CSV filings and official SEC corporate EDGAR data straight into a localized MySQL engine.

---

## 🏗️ 1. Core Data Ingestion (MySQL Loader)
**Objective:** Parse the original multi-year Form 5500 datasets dynamically, preserving explicit leading zeros and typing strict financial columns for data integrity. 
*   **Modules:** `mysql_loader.py`, `main.py (-lm flag)`
*   **Target Tables:** 
    *   `historical_filings`: Holds unstructured raw entries.
    *   `historical_filings_clean`: **(The Authority Table)** Uses advanced `ROW_NUMBER() OVER(PARTITION BY ein, pn, plan_year ORDER BY date_received DESC)` constraints to drop superseded 5500 amendments, strictly holding the final filings per plan. (Generated via `cleanup_historical.py`).

## 📊 2. EFAST FOIA Schedule Mappers (D & H)
**Objective:** Automatically query the DOL AskEBSA open REST servers, extract `Latest.zip` layout formats, and securely tie financial schedule arrays back to their parent `historical_filings` entries utilizing dynamic `ACK_ID` linkage constraints.
*   **Modules:** `download_schedules.py`, `schedule_loader.py`, `main.py (-sa flag)`
*   **Target Tables:**
    *   `schedule_d`: Targeted `DFE` MTIA structural identifiers mapping participating pension linkages.
    *   `schedule_h`: End-Of-Year (`EOY`) absolute massive financial metrics (`NET_ASSETS_EOY_AMT`, `TOT_INCOME_AMT`, `PARTCP_LOANS_EOY_AMT`). Mapped fully into `BIGINT` SQL structures natively to prevent memory overflow precision errors.

## 📈 3. SEC Mapping Engine (CIK/Ticker Linkage)
**Objective:** Synchronize public company EDGAR financial metrics seamlessly onto Form 5500 entries (so we can tie `AAPL` directly to its internal corporate pension structures). 
*   **Modules:** `sec_cik_mapper.py`
*   **Target Tables:**
    *   `sec_company_map`: Generates the official EDGAR triangle mapping `Title -> Ticker -> CIK -> EIN`. 
*   **Current Vulnerability:** The SEC's internal JSON submissions API physically returns `null` for `irsNumber` (EIN) on many large enterprise entities (e.g. Boeing). 
*   **Next Steps:** We will pivot to an advanced bridge mapping strategy—utilizing either **Fuzzy NLP Array String Matching** against `sponsor_name` logic, or by deeply scraping 10-K physical cover page XML structures. 

## 🌐 4. Interactive Web Visualization (Plan 2F Explorer)
**Objective:** Surface the data intelligently outside of the terminal structure into a deeply aesthetically pleasing, reactive Glassmorphism web engine. 
*   **Modules:** `app.py`, `templates/index.html`
*   **Structure:** Evaluates a strict cross-table SQL execution merging only absolute maximized `plan_year` constraints for `2F` (ERISA 404c compliant) plans. 
*   **Integrations:** Merged `googlesearch-python` API endpoints to dynamically physicalize corporate URL routing queries directly on the backend, bypassing modern CORS cross-origin limits. 

---

## 🛠️ CLI Execution Orchestration
Execute the engine easily through the centralized `main.py` architectural handler:
*   `python main.py -lm`: Bulk insert base historical arrays and automatically trigger rigorous `cleanup_historical.py` partitioning deduplication arrays.
*   `python main.py -sa`: Bulk acquire and map nested Schedule D & Schedule H relational structures from the DOL endpoints. 
*   `python sec_cik_mapper.py`: Execute the heavy SEC EDGAR parsing array in the background loop asynchronously.
*   `python app.py`: Serve the Flask backend intelligence engine via TCP `localhost:5003`. 
