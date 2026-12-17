# Agentic Form 5500 Lead Mining Plan

## Canonical Status
This is the single live product and execution spec for the lead mining tool. Older planning docs have been moved to `docs/archive/` and should be treated as historical context only.

Search behavior is governed by `search_strategy.md`. Review that file before changing SerpApi queries, company website verification, website crawling, or LinkedIn people discovery.

## Objective
Build an end-to-end mining tool that starts from Form 5500 retirement plan data, filters for small-to-mid sized companies that may lack mature AI capability, enriches those companies from public web sources, identifies senior decision makers, and exports outreach-ready leads for AI implementation services.

This document is intended as an execution brief for coding agents. Agents should implement the system in code, hand off structured artifacts between stages, and run non-interactively from CLI flags or GUI inputs.

## Current Workspace Reality
The repository already contains these useful pieces:

- `historical_filings` / `historical_filings_clean`: compact Form 5500 plan sponsor and plan participant data.
- `schedule_h`: plan asset and financial metrics keyed by `ack_id` or mapped filing id.
- `base_filings`: official Form 5500 base filing fields, including `BUSINESS_CODE` as `naics_code`.
- `naics_codes`: industry labels and/or NAICS hierarchy loaded from Form 5500 instructions or Census files.
- `app.py` and `templates/leads.html`: existing Flask dashboard for lead filtering and one-off enrichment.
- `generate_leads.py`: older batch-style lead report generator.

The next version should unify these into a real pipeline with a shared query layer, persistent enrichment tables, batch CLI, GUI parity, confidence scoring, and exportable results.

## What Exists Vs What The New Vision Needs

### `implementation_plan.md`
What exists:

- A useful map of the ingestion system.
- Clear identification of `historical_filings_clean` as the deduplicated authority table for final filings.
- Schedule H loading is already recognized as the plan asset source.
- There is a central `main.py` orchestrator for loading historical filings, schedules, base filings, and NAICS data.

How to leverage it:

- Keep the ingestion/load architecture.
- Reuse `historical_filings_clean`, `schedule_h`, `base_filings`, and `naics_codes` as the data foundation.
- Extend the plan from "visualize plans" to "create persistent company lead runs."

What is missing for the new vision:

- No company-level canonical candidate table.
- No durable enrichment state or restartable task queue.
- No company-level 401(k) plan-assets-per-employee filter.
- No executive/person/contact discovery model.
- No batch-safe non-interactive enrichment commands.
- No QA/confidence scoring contract.

### `lead_generation_logic.md`
What exists:

- A working Flask dashboard concept.
- `/api/lead_filters`, `/api/generate_leads`, and `/api/enrich_url` are already defined.
- Current filters include plan year, states, min/max participants, employee growth, and EOY plan assets.
- Current calculations include asset growth, loan percent of assets, average asset per participant, and employee growth.
- SerpApi is used for website and LinkedIn-style search. Historical archived docs mention careers/ATS queries, but those are out of scope for V1.

How to leverage it:

- Keep the dashboard as the interactive front end.
- Reuse the existing filter layout and endpoint pattern.
- Reuse the sponsor-name cleaner and URL scoring as first-pass utilities.
- Reuse the sponsor-name cleaner and URL scoring as first-pass utilities for official company and LinkedIn discovery.

What is missing for the new vision:

- No NAICS/industry multi-select filter.
- No minimum 401(k) plan-assets-per-employee filter.
- No company-level aggregation across multiple plans/EIN records.
- No executive search or people/contact data.
- No persistent enrichment results. Current enrichment happens on click and disappears.
- No confidence score, evidence trail, or source URL storage.
- No export workflow beyond table results.
- No shared service layer between GUI and CLI.

### `generate_leads.py`
What exists:

- A batch-style report generator.
- Direct MySQL query against `historical_filings` and `schedule_h`.
- Hardcoded state/year/participant filters.
- CSV and static HTML output into `output/`.
- Some SerpApi search support for website and LinkedIn links.

How to leverage it:

- Treat it as the ancestor of the new CLI/export path.
- Reuse the report/export idea, but move SQL and enrichment into reusable modules.
- Keep CSV/HTML export as a quick human-readable artifact.

What should change:

- Replace hardcoded constants with `argparse` flags.
- Move credentials and API keys into environment variables.
- Remove the current `counter < 1` / `counter < 2` enrichment limit and replace with explicit `--limit`, rate limits, and resumable tasks.
- Query `historical_filings_clean` plus `base_filings` for final filings and NAICS.
- Persist enrichment to database tables instead of only writing URLs into one CSV.
- Add `--run-id`, `--resume`, `--dry-run`, and `--export-format`.

### Existing Code Reuse Decision
This should not be a rewrite from scratch. The right implementation path is:

- Preserve ingestion scripts and current MySQL tables.
- Extract common DB connection/config code.
- Extract current lead query logic from `app.py` into a reusable service.
- Add NAICS joins and company-level aggregation to that service.
- Add persistent run/enrichment tables.
- Modify Flask to call the new services.
- Convert `generate_leads.py` into either a wrapper around the new CLI or retire it after parity is reached.

## Important Gaps To Resolve
Form 5500 is strong for plan sponsor identity, address, participant counts, plan assets, plan-assets-per-employee, and NAICS/business code. It is weak or nonexistent for:

- Verified current employee count.
- Executive identity.
- Direct emails.
- AI capability maturity.

Therefore the system must treat these as enriched or inferred fields, not native Form 5500 fields.

Recommended stance:

- Use Form 5500 participants as the initial employee proxy.
- Use 401(k) / plan assets per employee as a native Form 5500-derived filter.
- Calculate `plan_assets_per_employee` as company-level aggregated plan assets divided by company-level participant/employee proxy count.
- Store the method and components: `company_plan_assets`, `employee_proxy_count`, `plan_assets_per_employee`, and `plan_assets_per_employee_method`.
- Treat external company revenue as optional context only, not a required V1 filter.

## Target Filters
The tool must support these filters in both GUI and CLI:

- `--industry`: text search over NAICS titles and/or predefined vertical labels.
- `--naics`: multi-select list of 2, 3, 4, 5, or 6 digit NAICS codes. Matching rules should include descendants when a parent code is selected.
- `--min-employees`: minimum employee/participant proxy.
- `--max-employees`: maximum employee/participant proxy.
- `--min-plan-assets`: minimum company-level retirement plan assets.
- `--min-plan-assets-per-employee`: minimum company-level 401(k) / plan assets per employee.
- `--plan-year`: default latest available clean filing year.
- `--states`: optional state filter.
- `--limit`: maximum companies to enrich in one run.
- `--batch-id`: reusable run id for restartability.

GUI must expose the same controls, especially NAICS multi-select. CLI and GUI should call the same backend query/enrichment services rather than duplicating SQL logic.

## Data Model
Create persistent tables or equivalent local structured files for enrichment. Prefer MySQL tables if the rest of the app is using MySQL.

### `company_candidates`
One row per deduplicated company/run candidate.

Required fields:

- `candidate_id`
- `run_id`
- `ein`
- `sponsor_name`
- `normalized_company_name`
- `plan_year`
- `state`
- `city`
- `zip`
- `naics_code`
- `naics_title`
- `employee_proxy_count`
- `employee_proxy_source`
- `company_plan_assets`
- `plan_assets_per_employee`
- `plan_assets_per_employee_method`
- `source_ack_ids`
- `source_plan_names`
- `source_links`
- `filter_snapshot_json`
- `created_at`
- `run_id`
- `ein`
- `sponsor_name`
- `normalized_company_name`
- `plan_year`
- `state`
- `city`
- `zip`
- `naics_code`
- `naics_title`
- `employee_proxy_count`
- `employee_proxy_source`
- `company_plan_assets`
- `avg_plan_assets_per_employee`
- `source_ack_ids`
- `source_plan_names`
- `source_links`
- `filter_snapshot_json`
- `created_at`

Notes:

- Deduplicate by EIN first, then normalized sponsor name + state when EIN is missing or suspect.
- Aggregate multiple plans under one company/EIN for company-level plan assets.
- Use `historical_filings_clean` for final filings where possible, and join `base_filings` by `ack_id` for NAICS.

### `company_enrichment`
Company-level web enrichment.

Required fields:

- `candidate_id`
- `website_url`
- `website_confidence`
- `website_source_query`
- `website_source_url`
- `linkedin_company_url`
- `linkedin_company_id`
- `optional_revenue_estimate`
- `optional_revenue_currency`
- `optional_revenue_year`
- `optional_revenue_source_url`
- `optional_revenue_confidence`
- `verified_employee_count`
- `employee_count_source_url`
- `ai_maturity_score`
- `ai_maturity_evidence_json`
- `last_enriched_at`

### `executive_contacts`
One row per discovered person.

Required fields:

- `candidate_id`
- `person_name`
- `title`
- `seniority_bucket`
- `function_bucket`
- `role_type`
- `role_type_manual`
- `linkedin_profile_url`
- `linkedin_profile_id`
- `email`
- `phone`
- `contact_source_url`
- `source_snippet`
- `confidence`
- `is_decision_maker`
- `created_at`

Target title buckets:

- CEO / founder / owner / president / managing partner.
- CFO / finance leader / controller.
- HR / people / benefits leader.
- CRO / sales / revenue / business development leader.
- COO / operations leader.
- Technology / IT / digital leader when present.

Small firms may not have C-suite titles. Treat owner, president, principal, managing director, VP, director, head of department, partner, and general manager as valid senior targets when evidence is strong.

Default people discovery must be executive-first:

- Primary role type is `executive`: C-suite, founder/owner, chair, president, EVP/SVP/VP when configured.
- Fallback role types are `accounting`, `hr`, `sales_revenue`, `engineering_technology`, `operations`, and `functional_leadership`.
- Export senior fallback roles only when no primary executive survives current-company evidence for that company.
- `role_type_manual` is reserved for a later GUI/manual override workflow; when present, GUI and exports should prefer the manual value over classifier output.

### `enrichment_tasks`
Restartable task queue.

Required fields:

- `task_id`
- `run_id`
- `candidate_id`
- `task_type`
- `status`
- `attempt_count`
- `last_error`
- `input_json`
- `output_json`
- `created_at`
- `updated_at`

Statuses: `pending`, `running`, `succeeded`, `failed`, `skipped`, `needs_review`.

## Agent Architecture

### Agent 1: Data Foundation Agent
Responsibilities:

- Verify required tables exist: `historical_filings_clean`, `base_filings`, `schedule_h`, `naics_codes`.
- Add indexes for `ack_id`, `ein`, `plan_year`, `naics_code`, and relevant asset/participant fields.
- Build a canonical SQL view or query module that returns one row per company/EIN/year with NAICS and aggregated plan assets.
- Document exact table/column assumptions in code comments and a generated schema report.

Outputs:

- `company_candidate_query.sql` or Python query service.
- Schema validation command.
- Sample candidate export.

### Agent 2: Filter And Candidate Selection Agent
Responsibilities:

- Implement shared filter logic used by CLI and GUI.
- Support NAICS parent/child expansion.
- Support min/max employees, min plan assets, plan year, state, and limit.
- Write matching companies into `company_candidates`.
- Record the full filter snapshot for reproducibility.

Outputs:

- `lead_miner/filtering.py`
- `lead_miner/cli.py search-candidates ...`
- API endpoint for GUI candidate search.

### Agent 3: Company Website Agent
Responsibilities:

- Search the web for official company website.
- Prefer SerpApi, Google Custom Search, or another configured search API over direct scraping.
- Score candidate domains against sponsor name, location, title/snippet, and known bad domains.
- Extract main website, contact/about/leadership/team pages, generic phone, generic emails, and address evidence from public pages.

Outputs:

- `company_enrichment.website_url`
- `company_enrichment.linkedin_company_url`
- Confidence score and source evidence.

### SerpApi / Google Search Strategy
Current code usage:

- `app.py` has `/api/search`, which now returns a location-aware Google fallback URL rather than making a paid/API call.
- `app.py` has `/api/enrich_url`, which uses SerpApi for official company website, LinkedIn company, and LinkedIn people searches.
- Historical archived docs mention old careers/ATS queries:
  - Website/career search: `"{cleaned_sponsor}" {state} careers OR jobs -glassdoor -indeed -linkedin -yelp`
  - ATS search: `"{cleaned_sponsor}" {state} (site:boards.greenhouse.io OR site:jobs.lever.co OR site:bamboohr.com OR site:workdayjobs.com)`
- `generate_leads.py` uses automatic SerpApi enrichment when `SERPAPI_KEY` is present, bounded by `SERPAPI_MAX_CALLS` and `SERPAPI_MAX_CALLS_PER_COMPANY`.

V1 scope decision:

- Careers, jobs, hiring, and ATS searches are out of scope for now.
- Do not spend SerpApi credits on `careers OR jobs`, Greenhouse, Lever, BambooHR, Workday, or similar ATS queries in V1.
- Focus search spend on official company pages, key people, and LinkedIn result discovery.

Recommended changes:

- Use SerpApi or Google Custom Search consistently; avoid `googlesearch-python` for production because it is less controlled and more likely to fail/rate-limit unpredictably.
- Move the API key to `.env` / environment variables.
- Include city, state, and zip in search queries. Use street address only as a controlled fallback when the primary official-site query fails.
- Run one company website query and one LinkedIn people query per company in default lead-mining mode, then score the returned result sets locally instead of trusting the first organic result.
- Store query, result rank, title, snippet, URL, displayed link/domain, and confidence.
- Cache by normalized company name + city + state + zip so reruns do not spend API credits again.
- Bulk runs should call SerpApi automatically when `SERPAPI_KEY` is present.
- Bulk runs must never exceed the configured `SERPAPI_MAX_CALLS_PER_COMPANY` cap. Use `2` for website + broad people, or `3` when targeted highest-missing-role follow-up is required.
- Bulk runs must also obey a global `SERPAPI_MAX_CALLS` cap.

Default lead-mining query contract:

1. Official website:
   - `"{cleaned_sponsor}" "{city}" "{state}" official website`
   - Use `search_strategy.md` for fallbacks and verification rules.
   - Do not use street address as the default first search.
2. LinkedIn people:
   - Follow `search_strategy.md`.
   - Prioritize founder, owner, CEO, president, CFO, COO, CHRO, VP, head-of-function, director, and senior executive titles.
   - Avoid broad standalone `Senior` / `Sr.` searches that return regular employees.

Company-focused enrichment modes may use a second paid address fallback or LinkedIn company-page query instead of LinkedIn people discovery. Default lead-mining mode must reserve the second call for people.

Recommended website scoring:

- Strong positive: result domain appears in official site title/snippet and location matches city/state/zip.
- Strong positive: website page has address/phone matching Form 5500 city/state/zip.
- Moderate positive: domain name has high token overlap with cleaned sponsor name.
- Negative: result is a directory, social network, review site, job board, PDF, government filing, or data aggregator.
- Negative: snippet location conflicts with Form 5500 city/state/zip.
- Negative: domain belongs to plan provider, payroll provider, TPA, recordkeeper, or law/accounting firm rather than plan sponsor.

The first accepted official website should be crawled lightly for `contact`, `about`, `leadership`, `team`, `management`, `executive`, `company`, and `privacy/contact` links. Extract generic emails, phone numbers, address matches, and people/title evidence from those pages.

### Search Cost Control
The goal is to spend paid search calls only where they add unique signal. Bulk runs should use SerpApi automatically when a key is configured, but they must be bounded by hard caps so a run cannot accidentally burn credits.

Required hard controls:

- `SERPAPI_KEY`: enables automatic SerpApi enrichment.
- `SERPAPI_BULK_ENABLED=0`: disables automatic paid enrichment for legacy/bulk scripts when needed.
- `SERPAPI_MAX_CALLS`: global cap for a process/run.
- `SERPAPI_MAX_CALLS_PER_COMPANY`: hard maximum paid searches for one company. Use `2` for website + broad people only; use `3` when the run should also execute a highest-missing-role people follow-up.
- `SERPAPI_NUM_RESULTS=100`: request the maximum organic results per paid search before adding more paid searches.
- `WEBSITE_VERIFY_MAX_CANDIDATES=5`: maximum scored website candidates to crawl/verify per company.
- `LEAD_MINER_ENRICH_WORKERS`: number of companies to enrich concurrently. Start with `5` to `8` workers for bulk runs and lower it if websites or SerpApi begin timing out.
- `LINKEDIN_PEOPLE_FILL_MISSING_ENABLED=1`: after broad people search, run one targeted highest-missing-role search if budget allows.
- `LINKEDIN_PEOPLE_FILL_MISSING_MAX_QUERIES=1`: maximum missing-role follow-up search per company.
- `--limit`: maximum companies in a run.
- `--dry-run`: preview companies and estimated maximum calls without making paid calls.
- `--resume`: reuse cached results and continue incomplete records only.
- `--refresh`: explicitly bypass cache; default behavior must use cache.

Default V1 call allocation per company:

1. Official website query using cleaned company name + city/state evidence.
2. LinkedIn executive/profile query using cleaned company name and senior-title terms.
3. Highest-missing-role LinkedIn query when the broad people result set does not fill the target hierarchy and `SERPAPI_MAX_CALLS_PER_COMPANY` still allows it.

Do not spend the people-search budget on address fallback in default lead-mining mode. If the website query fails, keep the best candidate and verification evidence for review, then still run the LinkedIn people query.

For LinkedIn people discovery, run one high-recall executive query with `SERPAPI_NUM_RESULTS=100`, classify the selected contacts against the target hierarchy, then run one targeted highest-missing-role query when budget allows. Target hierarchy groups are executive lead, finance, operations, technology, people/HR, and revenue. Export true executives first, then fill remaining rows up to 5 with the strongest senior leaders.

Use standard `--mode people` for the normal workflow: website first, LinkedIn people second, and targeted missing-role third when the cap is set to `3`. Use `--mode people-only` for debugging people classification when website discovery should be skipped; with a cap of `2`, it can run broad people plus targeted missing-role.

Recommended cost-saving sequence:

1. Normalize company identity locally:
   - Strip legal suffixes, DBA prefixes, punctuation, and plan words.
   - Keep city, state, zip, street address, EIN, NAICS, and plan sponsor name together.
2. Try deterministic domain guesses before paid search:
   - Convert cleaned names to likely domains such as `companyname.com`, `companynameinc.com`, and acronym domains.
   - Do a cheap HTTP/DNS check and verify page text contains company/location evidence.
3. Search once for the official website:
   - Use one high-quality query with company + city + state or zip.
   - Pull organic results and score them locally.
   - Crawl/verify the top 5 scored website candidates by default.
   - Do not issue separate paid queries for every candidate result.
4. Crawl the accepted official website locally:
   - Use internal links to find contact, about, leadership, team, management, and executive pages without paying for more Google searches.
   - Extract names, titles, emails, phones, and address evidence from those pages.
5. Only search for people when website crawling fails:
   - Use role-bucket queries against public web and LinkedIn search results.
   - Combine multiple titles in a single query when practical.
6. Cache aggressively:
   - Cache every query and raw result JSON by normalized query hash.
   - Cache accepted domains by EIN and normalized company name + city/state/zip.
   - Never re-query SerpApi if a cached successful result already exists unless `--refresh` is passed.
7. Batch intelligently:
   - Deduplicate companies by EIN/name before enrichment.
   - Process a small sample per NAICS/state first to tune scoring.
   - Use `--limit` and `--max-serpapi-calls` so a run cannot accidentally burn credits.
8. Stop early:
   - Website crawl evidence can enrich contact data, but default lead-mining runs should still use the second paid call for LinkedIn people discovery when people output is requested.
   - If company identity is ambiguous after two paid queries, mark `needs_review` instead of continuing to spend.

Practical paid-search budget for V1:

- Target 1 SerpApi call to find the official website when a cached/known domain does not already exist.
- Target at most 1 additional SerpApi call for LinkedIn executive/profile discovery by default.
- Never exceed 2 paid SerpApi calls per company.
- Avoid job, careers, ATS, general news, and broad social searches in V1.

### Agent 4: Plan Assets And AI Maturity Agent
Responsibilities:

- Calculate and validate company-level 401(k) / plan assets per employee from Form 5500 data.
- Preserve the numerator and denominator used for the calculation so the score is auditable.
- Optionally estimate company revenue from public web sources as supplementary context, but do not make it a required V1 filter.
- Identify AI maturity signals from official website pages, press releases, product/service pages, case studies, and technology pages.
- Score AI maturity conservatively. Low AI evidence should not mean no AI capability; it means no public evidence was found.

Suggested AI maturity signals:

- Published AI products, automation case studies, or AI press releases.
- Internal data/analytics leadership.
- Public cloud/data stack signals.
- Absence of AI, automation, data, analytics, or digital transformation language on official pages.

Outputs:

- `company_plan_assets`
- `employee_proxy_count`
- `plan_assets_per_employee`
- `ai_maturity_score`
- Evidence JSON with source URLs.

### Agent 5: Executive Discovery Agent
Responsibilities:

- Search one broad LinkedIn people query per company, then rank locally by corporate hierarchy and role type.
- Identify senior people by role/function, including non-C-suite equivalents.
- Use public pages, company team pages, press releases, Form 5500 signer/admin names, LinkedIn public search results, and business profiles.
- Extract LinkedIn profile URL/ID when found through public search results.

Paid search template:

- `site:linkedin.com/in "{company}" ("CEO" OR "Chief Executive" OR "Founder" OR "President" OR "CFO" OR "COO" OR "CHRO" OR "CRO" OR "CTO" OR "Executive Vice President" OR "Senior Vice President" OR "VP" OR "Head of" OR "Senior Director")`

Do not run separate paid searches for every role. Run at most one targeted follow-up for the highest-priority missing hierarchy group.
- `"{company}" CRO OR sales OR revenue`
- `"{company}" leadership team`
- `site:linkedin.com/in "{company}" "{person or title}"`

Outputs:

- `executive_contacts` rows with title/function/seniority/role_type/confidence.

### Agent 6: Contact Extraction Agent
Responsibilities:

- Extract public email addresses and phone numbers from official company pages and public profiles.
- Match generic emails to company and direct emails to people only when the page clearly associates them.
- Avoid guessing private emails unless the user explicitly approves pattern generation later.
- Normalize phone numbers and emails.

Outputs:

- Contact points with source URLs and confidence.

### Agent 7: QA And Deduplication Agent
Responsibilities:

- Merge duplicate companies and duplicate people.
- Flag suspicious website matches.
- Reject search results from directories when official sources exist.
- Mark candidates as `needs_review` when confidence is below threshold.
- Produce an audit report showing how many records passed each stage.

Outputs:

- Clean candidate/contact tables.
- QA report by run id.

### Agent 8: Export And Outreach Prep Agent
Responsibilities:

- Export CSV/XLSX/JSON for outreach tools.
- Include company context, why they matched, decision makers, source URLs, and confidence.
- Generate optional outreach notes, but do not send email automatically in the first version.

Outputs:

- `output/runs/{run_id}/companies.csv`
- `output/runs/{run_id}/contacts.csv`
- `output/runs/{run_id}/audit.md`
- Optional CRM import format.

### Agent 9: GUI Agent
Responsibilities:

- Replace or extend the current `/leads` dashboard.
- Add NAICS multi-select with search and parent/child expansion.
- Add filters for 401(k) plan assets per employee, minimum plan assets, employee bounds, plan year, states, and limit.
- Show enrichment status per company.
- Allow batch creation, pause/resume, and export download.

Outputs:

- Flask routes and templates using the same backend services as CLI.

## Non-Interactive Execution Contract
Agents must not pause to ask permission before running normal project commands. Implement commands so they are safe, repeatable, and non-interactive.

Required conventions:

- Every long task accepts `--run-id`, `--limit`, `--resume`, and `--dry-run`.
- Every external API call supports rate limits and retries.
- Every task writes progress to `enrichment_tasks`.
- Every task can be restarted without duplicating final records.
- Secrets come from `.env` or environment variables, not hardcoded source.
- Destructive database changes require an explicit flag such as `--replace` or `--drop-existing`.
- Batch jobs never ask interactive questions. Missing config should fail fast with a clear error.

Recommended CLI shape:

```bash
./venv/bin/python -m lead_miner.cli init-db

./venv/bin/python -m lead_miner.cli search-candidates \
  --plan-year 2024 \
  --naics 541511 541512 541519 \
  --min-employees 25 \
  --max-employees 500 \
  --min-plan-assets 1000000 \
  --min-plan-assets-per-employee 25000 \
  --limit 1000 \
  --run-id 2024-ai-services-test

./venv/bin/python -m lead_miner.cli enrich \
  --run-id 2024-ai-services-test \
  --mode people

./venv/bin/python -m lead_miner.cli enrich \
  --run-id 2024-ai-services-test \
  --mode company \
  --include-existing

./venv/bin/python -m lead_miner.cli export \
  --run-id 2024-ai-services-test
```

Current implemented CLI commands:

- `init-db`: create `lead_runs`, `company_candidates`, `company_enrichment`, and `executive_contacts`.
- `search-candidates`: filter Form 5500 rows into a reusable run using employees, NAICS, state, plan assets, and plan-assets-per-employee.
- `enrich`: run bounded SerpApi enrichment. Each company receives an official website query plus at most one LinkedIn query. The default second query targets executive/profile results.
- `export`: write `companies.csv` for the run.

## GUI/API Contract
The GUI should call backend APIs that wrap the same services used by CLI.

Suggested endpoints:

- `GET /api/lead_filters`: plan years, states, NAICS tree.
- `POST /api/runs`: create a run from filter JSON.
- `GET /api/runs/<run_id>`: run summary.
- `POST /api/runs/<run_id>/start`: enqueue or execute enrichment.
- `POST /api/runs/<run_id>/pause`: pause pending tasks.
- `GET /api/runs/<run_id>/candidates`: paginated candidates.
- `GET /api/runs/<run_id>/contacts`: paginated contacts.
- `GET /api/runs/<run_id>/export?format=csv`: export artifact.

## Scoring Rules
Use transparent confidence scoring so agents can hand off records without debating. Confidence scores are always stored on a `0-100` scale. Retrieval scores can help order search results, but they must not be exported as confidence unless they are capped and translated into a field-specific confidence model.

Company website confidence:

- `90+`: official website domain matches company name and location/contact evidence.
- `70-89`: likely official website, minor name/location ambiguity.
- `50-69`: plausible but weak evidence; keep as candidate URL only.
- `<50`: do not use for outreach without review.

Executive confidence:

- `90+`: official company page or strong public result confirms person, current title, and target company.
- `75-89`: LinkedIn/public result strongly links person/title/company.
- `60-74`: source links person to company but current-role or title evidence is incomplete.
- `<60`: needs review or exclude from outreach-ready export.

Executive score composition:

- Title quality: up to `35`.
- Company/current-role evidence: up to `30`.
- LinkedIn profile URL evidence: up to `10`.
- Location evidence: up to `10`.
- Retrieval score tie-breaker: up to `15`.
- Penalties: support/admin title, off-target current company, former/retired language, generic senior title.
- Caps: max `85` if title does not name target company, max `70` without current-role language, max `45` if neither title nor snippet names target company.

Plan-assets-per-employee confidence:

- `95+`: aggregated from final clean Form 5500 filings with nonzero participants and Schedule H assets.
- `80-94`: calculated from valid filings but with possible multi-plan/company ambiguity.
- `60-79`: participant or asset denominator is present but potentially incomplete.
- `<60`: do not apply the plan-assets-per-employee filter without review.

## LinkedIn Browser Strategy
The goal is to identify who to connect with offline, not to scrape LinkedIn at scale. LinkedIn's own User Agreement and Help materials prohibit crawlers, bots, browser plugins/extensions, and other unauthorized automated methods that scrape or automate activity on LinkedIn. Therefore the system should avoid logged-in LinkedIn automation and avoid extracting profile data through browser scraping.

Use browsers in these safer ways:

- Generate search URLs that a human can open and review manually.
- Use public search engine results and snippets from SerpApi or Google Custom Search for `site:linkedin.com/in` and `site:linkedin.com/company` queries.
- Store only the public result URL, title, snippet, query, rank, and timestamp unless another source verifies the person/title.
- Prefer company websites, team pages, press releases, Form 5500 signer/admin names, conference bios, podcasts, local business journals, and chamber pages as the source of truth for names and titles.
- Treat LinkedIn as a routing and validation aid: "this is probably the person's LinkedIn profile," not as the primary database.
- Put LinkedIn URLs in the export so the user can open them offline and decide who to connect with.
- If a paid/contact data provider is later approved, integrate that provider through its API and terms instead of scraping LinkedIn.

Recommended browser-assisted workflow:

1. The enrichment agent creates `linkedin_search_tasks` with search URLs for each company and role bucket.
2. The browser opens search result pages or the LinkedIn URL for human review, one company at a time.
3. The user can mark a profile as `verified`, `wrong_person`, `maybe`, or `skip`.
4. Verified profile URLs are saved with reviewer initials, review timestamp, and source query.
5. Outreach exports include LinkedIn URLs and evidence snippets, but no automated messages are sent.

Search templates:

- `site:linkedin.com/in "{company}" CEO OR president OR founder`
- `site:linkedin.com/in "{company}" CFO OR controller OR finance`
- `site:linkedin.com/in "{company}" HR OR people OR benefits`
- `site:linkedin.com/in "{company}" CRO OR sales OR revenue`
- `site:linkedin.com/company "{company}" "{state}"`

Reference sources:

- LinkedIn Help: `https://www.linkedin.com/help/linkedin/answer/a1341387/prohibited-software-and-extensions`
- LinkedIn User Agreement: `https://www.linkedin.com/legal/user-agreement`

## Compliance And Practical Limits
Do not build the first version around logging into LinkedIn or scraping behind authentication. Use public search results and public pages unless the user later provides an approved data provider.

Add basic outreach compliance fields:

- `source_url`
- `contact_type`
- `is_generic`
- `is_direct`
- `do_not_contact`
- `review_status`

Avoid sending outreach automatically until the data quality and compliance rules are accepted.

## Acceptance Criteria
Version 1 is successful when:

- A user can choose NAICS codes in GUI and CLI.
- A user can filter by employee bounds and minimum plan assets from Form 5500 data.
- A user can filter by 401(k) plan assets per employee from Form 5500 data.
- A batch run can enrich at least 100 companies without interactive prompts.
- Each enriched field has a source URL and confidence score.
- The system exports company and contact CSVs with enough evidence for manual review.
- Failed enrichment tasks can resume without duplicating prior successful work.

## Clarifying Questions For Product Owner
Before implementation, answer these to remove ambiguity:

1. What exact employee range defines "low-level number of employees" for your first campaign?
2. Which industries or NAICS families are the first priority?
3. What minimum 401(k) plan assets per employee should qualify a company for outreach?
4. Are paid enrichment/search APIs allowed, and if yes, which ones do you already have or prefer?
5. Should the tool include only official company websites for contact data, or also directories and public profiles?
6. Are guessed email patterns acceptable, or should V1 only store emails found verbatim on public pages?
7. What export destination matters most: CSV, XLSX, HubSpot, Salesforce, Clay, Apollo, or another CRM?
8. Should the system exclude companies that already show strong AI/data hiring signals, or simply score them lower?
9. What geographic scope should V1 target: all USA, selected states, or regions?
10. What confidence threshold is acceptable before a company/contact appears in an outreach export?

## Suggested First Build Order
1. Refactor candidate filtering into a shared service used by CLI and Flask.
2. Add canonical company candidate persistence and run ids.
3. Add NAICS tree endpoint and GUI multi-select.
4. Add batch CLI with non-interactive run/resume/export commands.
5. Add website enrichment with confidence and source evidence.
6. Add executive/contact enrichment.
7. Add plan-assets-per-employee validation and AI maturity scoring.
8. Add QA reports and CRM-ready exports.
