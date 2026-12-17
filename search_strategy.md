# Lead Miner Search Strategy

## Status
This is the active search and enrichment strategy for the Form 5500 lead miner. Review this file before changing search queries, crawling rules, SerpApi usage, website verification, or LinkedIn people discovery.

## V1 Scope
In scope:

- Official company website discovery.
- Local website verification.
- Company contact/about/leadership/team/management page discovery.
- C-suite, founder, owner, president, partner, VP, head-of-function, director, and function-specific senior people discovery.
- Public LinkedIn search-result discovery through Google/SerpApi.

Out of scope for now:

- Careers/jobs searches.
- ATS searches such as Greenhouse, Lever, BambooHR, Workday, Paylocity, or ADP.
- Broad employee scraping.
- Logged-in LinkedIn scraping or automated LinkedIn browsing.
- Large-run automated LinkedIn profile scraping.
- Free domain-guess fanout such as trying many possible `.com` variants.

## Search Budget
The default budget target is 2 paid SerpApi calls per company:

1. Company website search using cleaned company name + city + state.
2. LinkedIn executive/profile search using cleaned company name and senior-title terms.

If the broad LinkedIn people query does not fill the executive hierarchy, run one targeted highest-missing-role follow-up query when the hard budget still allows it. Website + broad people + targeted missing-role requires `SERPAPI_MAX_CALLS_PER_COMPANY=3`; with a cap of `2`, the targeted missing-role query can run only in `people-only` mode or when another earlier call was skipped/cached without spending.

Hard controls:

- `SERPAPI_MAX_CALLS`: global cap for a run.
- `SERPAPI_MAX_CALLS_PER_COMPANY`: per-company cap. Use `2` for website + broad people only; use `3` when the run should also execute a highest-missing-role people query.
- Cached successful query results must be reused.
- `--refresh` is required to bypass cache.

## Company Website Search
Do not start with domain guessing. The first paid company search should use company name + city + state.

Primary query:

```text
"{cleaned_sponsor}" "{city}" "{state}" official website
```

Fallback query if city is missing:

```text
"{cleaned_sponsor}" "{state}" official website
```

Fallback query if state is missing:

```text
"{cleaned_sponsor}" official website
```

Avoid address-first queries as the default. Street addresses often rank directories, OSHA records, court filings, PDFs, bankruptcy pages, and business databases above the official company domain.

Address can be used as a second paid search only in company-focused enrichment modes where LinkedIn people discovery is not being run. In default lead-mining mode, address fallback must not consume the people-search budget.

Address fallback query:

```text
"{street_address}" "{city}" "{state}" "{zip}" business website
```

Do not run broad address variations at this stage. Suites and shared buildings can produce many unrelated businesses, so the fallback must remain one controlled query per company and must pass local crawl verification before becoming the official website.

For address fallback results, a domain does not need to match the Form 5500 sponsor name if the local evidence is strong. Strong local evidence means address or zip match, city/state match, and phone or email extracted from crawled pages.

Do not accept third-party mention pages from address fallback as official websites. Examples include association board/member pages, directories, review pages, job posts, PDFs, or pages whose purpose is only to list many companies. These can remain as evidence, but they should not populate `website_url`.

## Official Website Scoring
SerpApi should pull enough organic results for ranking, but website verification should crawl at most the top 5 scored website candidates by default. Control this with `WEBSITE_VERIFY_MAX_CANDIDATES=5`.

Strong positive signals:

- Domain or page title contains high token overlap with cleaned company name.
- Snippet contains company name plus city/state.
- Homepage or contact page contains the Form 5500 city/state/zip/address.
- Site has normal company navigation such as About, Contact, Leadership, Team, Services, Products, or Locations.
- Domain is a plausible root company domain rather than a profile/listing page.

Strong negative signals:

- URL is a PDF.
- Domain is a government, court, OSHA, legal filing, bankruptcy, or procurement page.
- Domain is a directory/listing/database/review site.
- Domain is a social profile, unless the target is specifically LinkedIn.
- Domain belongs to a benefits provider, recordkeeper, payroll provider, TPA, law firm, accounting firm, or unrelated vendor.
- Page title/snippet location conflicts with Form 5500 city/state.

Common reject domains:

```text
osha.gov
pacermonitor.com
govtribe.com
zoominfo.com
dnb.com
buzzfile.com
opencorporates.com
yahoo.com
mapquest.com
yelp.com
bbb.org
meetbeagle.com
parttarget.com
wheree.com
panjiva.com
moving.com
greatguysmove.com
checkbca.org
datanyze.com
apollo.io
rocketreach.co
naics.com
bubba.ai
onlyboth.com
rsiweb.org
nycforfree.co
airlinesofficespot.com
```

Recommended confidence behavior:

- `>= 90`: accept as likely official.
- `70-89`: include but flag `needs_review`.
- `< 70`: do not export as official website.

## Local Website Verification
After a candidate website is selected, verify it locally before trusting it as official.

The crawler should:

- Fetch the candidate URL.
- Normalize redirects and canonical URL.
- Stay on the same registered domain.
- Crawl up to depth 2.
- Limit pages per company, e.g. 10 pages max for bulk tests unless a run explicitly raises the crawl budget.
- Respect timeouts and content-type filters.
- Skip PDFs, images, videos, archives, login pages, cart/checkout pages, and irrelevant files.

Pages to prioritize:

```text
/
/about
/about-us
/company
/contact
/contact-us
/locations
/leadership
/team
/management
/executive
/our-team
/who-we-are
```

The crawler should also discover these pages dynamically from links on the homepage and first-level pages. Not every useful page is linked at the top level.

Link priority scoring:

- High priority: URL or anchor contains `about`, `contact`, `leadership`, `team`, `management`, `executive`, `company`, `who-we-are`, `locations`.
- Medium priority: URL or anchor contains `services`, `products`, `industries`, `people`, `staff`, `board`.
- Low priority: blog, news, resources, privacy, terms.
- Reject: careers, jobs, cart, login, account, PDF, image, JavaScript, CSS.

Verification evidence to extract:

- Company name or close normalized match.
- DBA or legal name.
- City/state/zip/address.
- Phone number.
- Generic email.
- Copyright/footer company name.
- About/contact page text.
- Leadership/team/person names and titles.

Decision rule:

- Accept official website only when at least two independent signals match, such as company-name token match plus city/state, or company-name token match plus address/phone.
- Do not promote a URL to official website when the only signals are company-name text plus city/state on an unrelated-looking domain. The domain should resemble the company name, or the crawled pages should provide stronger local/contact evidence such as address, zip, phone, or email.
- Even when local crawl evidence accepts a page, downgrade it to `needs_review` if the domain has no sponsor-name match and the search score is below the high-confidence threshold. This prevents event pages, directories, and database pages from becoming outreach-ready official sites.
- Exception: for the address fallback search only, allow a no-domain-name-match website to remain accepted when crawled pages provide strong local proof: address or zip match, city/state match, and phone or email evidence. This supports DBA/operating-name discovery for small businesses.
- The address fallback exception does not apply to third-party pages such as association member/board pages, directories, job posts, PDFs, or generic listing pages, even when they repeat the company address.
- If only weak evidence exists, keep the URL as `candidate_website_url` but do not treat it as official.
- If evidence conflicts, mark `needs_review`.

## People Discovery
The goal is decision-maker discovery, not general employee collection.

Selection order is strict:

1. First prove the person currently works at the target company.
2. Then classify the role from the parsed role fragment.
3. Export true executive rows first: C-suite, founder, owner, president, managing partner.
4. Use senior fallback rows only when no true executive rows survive for that company.
5. Never fill the report with weaker senior rows just because they exist.

Target title buckets:

- CEO.
- CFO.
- Founder.
- Co-founder.
- Owner.
- President.
- Managing partner.
- Partner.
- COO.
- CRO.
- CHRO.
- Chief people officer.
- VP finance.
- VP operations.
- VP sales.
- VP people.
- Senior director.
- Sr. director.
- Senior vice president.
- Sr. vice president.
- Senior manager only when tied to finance, HR, operations, revenue, IT, data, or technology.

Avoid returning regular employee profiles unless they match senior/decision-maker title rules.

Executive hierarchy fill rule:

- Primary executive buckets: `Founder/Owner`, `CEO`, `Chair`, `President`, `CFO`, `COO`, `CHRO`, `CRO`, `CTO/CIO`.
- Senior fallback buckets: `VP`, `Finance`, `HR/People`, `Revenue`, `Technology`, `Operations`, `Director`, `Senior Manager`.
- Export primary executive rows first.
- If fewer than 5 export rows are available, fill remaining rows with the highest-confidence senior fallback rows.
- Support/admin, generic senior, general employees, and unrelated current employers are always excluded.

Role type taxonomy for current exports and future GUI/manual override:

- `executive`: C-suite, founder/owner, chair, president, EVP/SVP/VP when allowed.
- `accounting`: CFO-adjacent finance/accounting roles such as controller or finance director.
- `hr`: people, HR, benefits, talent.
- `sales_revenue`: revenue, commercial, sales, business development.
- `engineering_technology`: CTO/CIO, IT, engineering, data, analytics, digital.
- `operations`: COO, operations, general management.
- `functional_leadership`: director/head/senior manager fallback roles.
- `other`: anything not explicitly classified.

Store both `role_type` and `role_type_manual`. `role_type` is classifier output; `role_type_manual` is reserved for GUI/manual override in later versions. Exports should display the manual value when present.

## People Result Ranking
Search results should not be exported in raw Google rank order. Rank qualifying profiles by decision-maker value before writing `contacts.csv` or `report.md`.

Important bug rule:

- Do not classify someone as `CEO`, `CFO`, `COO`, `CRO`, `CHRO`, or another C-suite bucket unless the person's own parsed current title contains that C-suite title in abbreviated or fully spelled-out form.
- Snippet mentions are supporting evidence only. They must not override the parsed title.
- Titles such as `Executive Assistant to Vice President`, `Assistant to CEO`, `Station Supervisor`, `Manager`, or `Senior Accountant` are not C-suite, even if the snippet contains `Vice President`, `CEO`, or another executive phrase nearby.

Priority order:

1. Founder, co-founder, owner.
2. CEO, president, managing partner.
3. CFO, chief financial, controller, treasurer, director of finance.
4. COO, chief operating, operations leader.
5. CHRO, chief people, head of HR, VP HR, director of HR, benefits leader.
6. CRO, chief commercial, VP sales, VP revenue, business development leader.
7. CIO, CTO, VP technology, head of IT, director of IT, data/analytics leader.
8. Senior vice president / Sr. vice president.
9. Vice president / VP.
10. Senior director / Sr. director.
11. Senior manager only when tied to finance, HR, operations, revenue, IT, data, technology, or benefits.

Do not let generic `Senior` terms in snippets rank above clear VP, head-of-function, director, founder, president, or C-suite profiles.

Example from the MOL test run:

- Strong target: `Sharon McTighe, Vice President & Head of Corporate Functions at MOL (Americas) LLC`.
- Good target: `Meet Shah, Director of Finance and Accounting at MOL (Americas) LLC`.
- Lower priority: `Senior Accountant`, `IT Project Manager`, or generic senior technical roles unless no stronger finance/HR/operations/revenue/technology leader is found.

Export rule:

- Export at most the top 5 people per company after decision-maker ranking.
- Prefer fewer high-quality people over a full list of weaker employees.
- Keep non-exported raw LinkedIn results in evidence JSON for audit.

## LinkedIn People Search
The second paid query should focus on executive/senior profiles. Ask SerpApi for more organic results per query before adding more paid queries. Default target is `SERPAPI_NUM_RESULTS=100`, capped locally between 10 and 100.

Recommended query:

```text
site:linkedin.com/in "{cleaned_sponsor}" ("CEO" OR "Chief Executive" OR "Founder" OR "Co-Founder" OR "Owner" OR "President" OR "Principal" OR "Managing Partner" OR "Managing Director" OR "Chairman" OR "Chairwoman" OR "Chair" OR "General Manager" OR "CFO" OR "Chief Financial" OR "COO" OR "Chief Operating" OR "CHRO" OR "Chief People" OR "CRO" OR "Chief Revenue" OR "CTO" OR "Chief Technology" OR "Executive Vice President" OR "EVP" OR "Senior Vice President" OR "Sr. Vice President" OR "SVP" OR "VP" OR "Vice President" OR "Head of" OR "Senior Director" OR "Sr. Director")
```

Do not require city/state in the LinkedIn people retrieval query by default. Many executive profile snippets omit the company location. Use city/state as local scoring evidence after retrieval, not as a hard Google filter.

Avoid broad standalone `Senior`, `Sr.`, `Controller`, generic `Director`, or generic `Manager` in the default search query. These pull in mid-level people. Use fuller senior phrases like `Executive Vice President`, `Senior Vice President`, `Sr. Vice President`, `Senior Director`, C-suite terms, founder/owner/principal terms, and explicit head-of-function terms.

After the broad 100-result people query, evaluate whether the target executive hierarchy has coverage:

1. Executive lead: founder, owner, CEO, president, chair, managing partner.
2. Finance: CFO, chief financial, controller, treasurer.
3. Operations: COO, chief operating, general manager.
4. Technology: CTO, CIO, chief technology, chief information, head of IT.
5. People/HR: CHRO, chief people, head of HR, VP people.
6. Revenue: CRO, chief revenue, chief commercial, chief sales, VP sales.

If fewer than 5 strong people are selected and hierarchy seats are missing, run one targeted follow-up search for the highest-priority missing role group when budget allows. The targeted follow-up query uses the cleaned company name plus terms for the missing group, such as CEO/founder/president first, then finance, operations, technology, people/HR, or revenue. Store both the targeted query and the remaining missing hierarchy groups as evidence.

Targeted follow-up is controlled by:

```text
LINKEDIN_PEOPLE_FILL_MISSING_ENABLED=1
LINKEDIN_PEOPLE_FILL_MISSING_MAX_QUERIES=1
SERPAPI_MAX_CALLS_PER_COMPANY=3
```

Reject LinkedIn profile results when:

- Title/snippet does not include one of the target title terms.
- Snippet suggests the person works at a different company.
- Profile is a recruiter, consultant, unrelated banker, or vendor unless clearly employed by the target company.
- The company name only appears as a past role and there is no current-role evidence.
- The parsed title has no target-company employer fragment and the snippet only says generic `Experience`, `職歴`, education, prior role, or another non-current-history label.
- The only qualifying term is a generic `Senior` term without a decision-maker function.
- The parsed title says the person is currently `at` or `@` a different company and does not name the target sponsor, even if the snippet mentions the target company elsewhere.
- The snippet contains retired, former, previously, or comparable past-role language.

Role may come from the snippet only when the snippet explicitly says `ROLE at TARGET COMPANY` or `ROLE @ TARGET COMPANY`, for example `Chief Executive Officer at Dayton-Phoenix Group, Inc.`. If the Google result title is only `Person - Company`, derive the role from that explicit current-role snippet before classification. Do not derive role from generic profile history or incidental words such as `owner's`, student activity `President`, board references, or old job date ranges.

People scoring:

- Confidence must always be capped between `0` and `100`.
- Do not export raw retrieval rank score as contact confidence. Retrieval score only helps rank Google results.
- Contact confidence starts from title quality:
  - `35`: C-suite, founder/owner, president.
  - `30`: VP or clear functional leader such as finance, HR, revenue, technology, operations.
  - `25`: director/head-of-function.
  - `18`: function-specific senior manager.
  - `8`: weak senior/general title.
- Add company evidence:
  - `30`: parsed title directly names the target company.
  - `22`: parsed title partially names the target company.
  - `24`: snippet strongly names the target company and has current-role language such as `Present`, `Current`, `Currently`, `serves as`, `is the`, or a date range ending in `Present`.
  - `18`: snippet partially names the target company and has current-role language.
  - `10`: snippet names the target company without current-role language, but this is not enough for export unless the parsed title/employer also ties the person to the company.
- Add `10` when the URL is a LinkedIn profile URL.
- Add up to `10` for location evidence from city/state.
- Add up to `15` from capped retrieval score as a minor tie-breaker.
- Penalize heavily:
  - `-60`: support/admin title.
  - `-60`: parsed title points to a different current company.
  - `-15`: retired/former language.
  - `-20`: generic senior bucket.
- Apply caps:
  - Max `85` if the parsed title does not name the target company.
  - Max `70` if the parsed title does not name the target company and the snippet lacks current-role language.
  - Max `45` if neither parsed title nor snippet names the target company.
- Export gate: exclude contacts below confidence `60`.

Export only people with strong or reviewable evidence. Store non-qualifying results as raw evidence if useful, but do not include them in outreach-ready contacts.

## Function Bucket Classification
Function buckets must describe the person's actual title, not just any word in the search snippet.

Before classification, split the parsed LinkedIn title into:

- `role_fragment`: text before ` at ` or ` @ `.
- `employer_fragment`: text after ` at ` or ` @ `.

Classify function bucket from `role_fragment`, then validate employer/company evidence against `employer_fragment` and snippet evidence. Normalize hyphen variants before matching titles, so `Vice-President`, `Vice President`, and `Vice President` style variants classify as `VP`, not `President`.

C-suite bucket rules:

- `CEO`: parsed title contains `CEO`, `Chief Executive Officer`, `Chief Executive`, or exact standalone `President` when not preceded by assistant/support terms.
- `Chair`: parsed title contains `Chair`, `Chairman`, or `Chairwoman`.
- `CFO`: parsed title contains `CFO`, `Chief Financial Officer`, `Chief Finance Officer`, `Chief Financial`, or `Chief Finance`.
- `COO`: parsed title contains `COO`, `Chief Operating Officer`, or `Chief Operations Officer`.
- `CRO`: parsed title contains `CRO`, `Chief Revenue Officer`, `Chief Commercial Officer`, or `Chief Sales Officer`.
- `CHRO`: parsed title contains `CHRO`, `Chief Human Resources Officer`, `Chief People Officer`, or `Chief Talent Officer`.
- `CTO/CIO`: parsed title contains `CTO`, `CIO`, `Chief Technology Officer`, `Chief Information Officer`, or `Chief Digital Officer`.

Non-C-suite senior buckets:

- `Founder/Owner`: founder, co-founder, owner, principal, managing partner, partner.
- `VP`: vice president, VP, SVP, EVP, senior vice president, executive vice president.
- `Director`: director, senior director, Sr. director, head of.
- `HR/People`: HR director, benefits director, people leader, talent leader, human resources manager/director/head.
- `Finance`: controller, treasurer, director of finance, finance director, accounting director.
- `Operations`: operations director, operations manager, general manager, head of operations.
- `Technology`: IT director, technology director, data/analytics leader, digital leader.

Assistant/support exclusion rules:

- If parsed title contains `assistant to`, `executive assistant`, `administrative assistant`, `assistant vice president`, `assistant manager`, `coordinator`, `specialist`, `analyst`, or `supervisor`, do not assign a C-suite bucket.
- `Executive Assistant to Vice President` should be classified as support/admin or excluded from outreach-ready contacts, not `CEO`.
- `Station Supervisor` should be classified as non-decision-maker operations staff or excluded, not `CEO`.
- `Assistant Vice President` is not equivalent to `Vice President` unless the user later decides AVP is acceptable.

Regression examples:

- `Vice-President at NETSCo` must classify as `VP`, then be rejected for an OSG run because the employer fragment is not OSG.
- `Vice President at OSG Ship Management` may classify as `VP` for OSG when other evidence supports it.
- `President and Chief Operating Officer` should classify as `COO` rather than generic president when the COO title is explicit.
- `CFO and Business Strategy · 職歴: The Carpet Shoppe, Inc.` must be excluded because the parsed title has no Carpet Shoppe employer fragment and the snippet only shows generic profile-history evidence, not current-role evidence.
- `Christy Fox - Dayton-Phoenix Group, Inc.` with snippet `Chief Executive Officer at Dayton-Phoenix Group, Inc.` must derive `CEO` from the snippet and rank above CFO/controller fallback rows.

Examples from the KLM test run:

- `Paula Ostuni, Executive Assistant to Vice President at KLM` must not be classified as `CEO` or C-suite. It should be excluded from outreach-ready contacts unless assistant/support contacts are explicitly enabled.
- `Amanda Vecchio, Station Supervisor at KLM Royal Dutch Airlines` must not be classified as `CEO`. It should be excluded from outreach-ready contacts.

## Recommended Flow Per Company
1. Normalize sponsor name.
2. Run one SerpApi company query using name + city + state.
3. Score returned website results and crawl/verify the top 5 candidates by default.
4. Reject known bad domains.
5. Locally crawl and verify best candidate website up to depth 2.
6. Extract contact/about/leadership/team/management evidence from verified site.
7. Run one LinkedIn people query when the run is configured for people discovery.
8. Filter LinkedIn people to C-suite, founder, owner, president, partner, VP, head-of-function, director, or function-specific senior titles only.
9. Export company only when website status is accepted or reviewable.
10. Export people only when title and company evidence pass threshold.

## LinkedIn Company Page Discovery
The prior test did not produce LinkedIn company pages because the second paid query was intentionally allocated to LinkedIn people/profile discovery. With a 2-call cap, the system normally cannot run all three of these paid searches:

1. Official website.
2. LinkedIn company page.
3. LinkedIn people profiles.

Recommended company-page path without adding a third paid call:

1. Verify official website.
2. During local website crawl, extract any outbound `linkedin.com/company/...` links from header, footer, contact, about, and team pages.
3. Store that link as `linkedin_company_url` without a paid search.
4. If the official website is rejected or no LinkedIn company link is found, leave `linkedin_company_url` blank when the run is configured to prioritize people.

If LinkedIn company page is mandatory for a run, use `--mode company` for a paid LinkedIn company-page search. That trades off against paid people/profile discovery unless the per-company call cap is raised above 2.

## LinkedIn Profile-To-Company Bridge
The preferred workflow is to use the discovered executive/person LinkedIn profile as a bridge to the company's LinkedIn page. On LinkedIn profiles, the current company is often linked near the top of the profile experience.

For small debugging runs only, the code may use an opt-in experimental bridge:

- Enable with `LINKEDIN_PROFILE_BRIDGE_ENABLED=1`.
- Limit with `LINKEDIN_PROFILE_BRIDGE_MAX_PROFILES`, default `3`.
- Fetch only public profile URLs already found by Google/SerpApi.
- Do not log in, use credentials, bypass access controls, or run browser automation against LinkedIn.
- Store `linkedin_company_source=profile_bridge`, `linkedin_company_review_status`, and `linkedin_company_bridge_evidence_json`.
- Disable before big runs unless a compliant provider/API path is chosen.

This bridge is fragile. LinkedIn profile pages may require login, block public fetches, change markup frequently, and have terms that restrict automated scraping. A failed bridge should not be treated as a company-page failure; it should produce `not_found_from_profile` or `blocked_or_unavailable` evidence.

At scale, use this as a browser-assisted/manual verification step:

1. Export the best executive/profile LinkedIn URLs.
2. Add a `linkedin_company_review_status` field such as `not_reviewed`, `found_from_profile`, `not_found`, or `wrong_company`.
3. Add a `linkedin_company_url_manual` field that the user can fill after opening the profile and clicking the company link near the top.
4. Preserve the person profile URL, title snippet, and source query so the user can audit why that profile was selected.
5. If a company page is already discovered from the verified official website's footer/header/social links, use that without manual review.

Safe automated alternatives:

- Extract `linkedin.com/company/...` links from the verified official company website during local crawling.
- Use a dedicated `site:linkedin.com/company "{cleaned_sponsor}" "{city}" OR "{state}"` query only when a run is explicitly configured for LinkedIn company pages or the per-company cap is raised.
- Keep the people-profile URL as the review target when no company page is discovered automatically.

Optional future compromise:

```text
site:linkedin.com ("{cleaned_sponsor}" "{city}") ("linkedin.com/company" OR "linkedin.com/in") ("CEO" OR "Founder" OR "President" OR "CFO" OR "VP")
```

This may return both company and people results in one query, but it is less reliable and should be tested before becoming default.

## Current Implementation State
Implemented for the next test run:

- Company + city + state is the first official-site query.
- Known bad domains are rejected before website verification.
- Candidate websites are crawled locally to depth 2 with a page cap.
- Official website verification fields are stored: `official_website_status`, `candidate_website_url`, `verification_evidence_json`.
- `needs_review` websites remain candidate URLs and are not promoted to the official `website_url` field.
- LinkedIn people extraction filters to target titles and excludes support/admin titles such as executive assistant, supervisor, coordinator, analyst, specialist, and standalone accountant.
- C-suite function buckets require the parsed person title itself to contain the C-suite title.
- People results are ranked by decision-maker value before export.
- Broad standalone `Senior`/`Sr.` terms are removed from the paid people query.
- Manual/profile-bridge tracking fields are stored: `linkedin_company_source`, `linkedin_company_review_status`, `linkedin_company_url_manual`, and `linkedin_company_bridge_evidence_json`.
- Raw LinkedIn search results are preserved in evidence JSON while general employees are excluded from `contacts.csv` and `report.md`.

Still recommended before scale:

- Extract LinkedIn company-page URLs from verified official websites during the local crawl.
- Add stricter official-domain scoring so the accepted website root must resemble the company name or carry strong local verification evidence.
- Disable `LINKEDIN_PROFILE_BRIDGE_ENABLED` for big runs unless a compliant provider/API path replaces direct profile fetching.
