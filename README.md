# Form 5500 B2B Lead Mining & Enrichment Platform (`form5500_leads`)

End-to-end B2B lead mining, filtering, and web-enrichment system built on multi-year US Department of Labor (DOL) **Form 5500** retirement plan filings (2019–2024).

It ingests Form 5500 historical filings, Schedule D / Schedule H financial records, official base filings, and NAICS industry hierarchies into MySQL (`form5500`), filters for target small-to-mid-sized companies (by employee proxy count, 401(k) plan assets per employee, NAICS code, and city/state/ZIP radius), enriches candidate firms via SerpApi + Playwright (company website verification, generalized career-portal scoring, and LinkedIn senior decision-maker discovery), and exports outreach-ready CSV/Markdown lead packages.

---

## Key Components

| Path | Role |
|---|---|
| `lead_miner/` | Modular CLI & enrichment engine (`cli.py`, `config_query.py`, `filtering.py`, `enrichment.py`, `geo.py`, `linkedin_bridge.py`, `export.py`) |
| `configs/` & `examples/query_config.yml` | Declarative YAML query & export configs (city/radius, NAICS, headcount, assets-per-employee thresholds) |
| `app.py` & `templates/` | Flask web dashboard for interactive Form 5500 filtering and one-click company/careers enrichment |
| `main.py` | Central MySQL ingestion orchestrator (`-lm` main filings, `-sd`/`-sh`/`-sa` Schedules D & H, `-bf` base filings, `-nc`/`-cnh` NAICS loaders) |
| `gemini.py` / `efast_scraper.py` / `download_schedules.py` | Playwright & HTTP scrapers for DOL EFAST Form 5500 & schedule bulk archives |
| `mysql_loader.py` / `cleanup_historical.py` | Bulk CSV-to-MySQL loader and `historical_filings_clean` deduplication pipeline |
| `schedule_loader.py` / `base_filings_loader.py` | Loaders for Schedule D, Schedule H (plan assets), and official Form 5500 base fields |
| `naics_code_loader.py` / `census_naics_scraper.py` | Form 5500 & US Census NAICS code hierarchy loaders |
| `enrich_file.py` / `generate_leads.py` | File-based batch enrichment and lead report generators |
| `data/geo_zip_centroids.csv` | US ZIP centroid lookup table used for geographic radius filtering |
| `agentic_lead_mining_plan.md` & `search_strategy.md` | Canonical product architecture and web/LinkedIn enrichment search strategy specs |

---

## Setup

### 1. Python Environment
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

### 2. Environment Configuration
Copy `.env.example` to `.env` and populate your local MySQL and SerpApi credentials:
```bash
cp .env.example .env
```

Required variables in `.env`:
- `FORM5500_DB_HOST` (default `localhost`)
- `FORM5500_DB_NAME` (default `form5500`)
- `FORM5500_DB_USER` / `FORM5500_DB_PASS`
- `SERPAPI_KEY` (or multi-account JSON via `SERPAPI_ACCOUNTS_PATH` / `SERPAPI_ACCOUNT_NAME`)

*(Note: Raw DOL bulk downloads in `alldata/`, scraped chunks in `data_files/`, and generated lead exports in `output/` are gitignored to keep the repository lightweight and free of cached API responses.)*

---

## Usage

### Load / Refresh MySQL Data
```bash
# Load historical filings, Schedule D & H, base filings, and NAICS codes
python main.py -lm
python main.py -sa
python main.py -bf
python main.py -cnh

# Build deduplicated historical_filings_clean table
python cleanup_historical.py
```

### Run Config-Driven Lead Mining CLI
```bash
python -m lead_miner.cli --config examples/query_config.yml
# Or run a regional config:
python -m lead_miner.cli --config configs/SanDiego.yml
```
See `docs/query_config_cli.md` for full YAML filter and column mapping options.

### Launch Interactive Flask UI
```bash
python app.py
```

### Run Tests
```bash
python -m unittest discover -s tests
```
