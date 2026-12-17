# Config Query CLI

Run a YAML-configured Form 5500 firm query:

```bash
./venv/bin/python -m lead_miner.cli query-config --config examples/query_config.yml
```

Load ZIP centroid data for MSA/radius searches:

```bash
./venv/bin/python -m lead_miner.cli load-geo-zips --csv data/geo_zip_centroids.csv
```

The ZIP CSV must include `zip`, `lat`, and `lon` columns. Optional `city` and `state` columns are loaded when present.

## Filters

Supported top-level `filters` keys:

- `latest_year`: defaults to `true` when `plan_year` is absent.
- `plan_year`: restrict to a specific Form 5500 plan year.
- `state` or `states`: one or more state codes.
- `city`: city name; usually place this under `location`.
- `location.city` + `location.state`: exact city/state match.
- `location.msa` + `location.radius_miles`: radius search from a configured center such as `NYC` or `Los Angeles`.
- `location.geo_zip_centroids`: optional CSV path for radius searches when the DB table is not loaded.
- `naics`: one or more NAICS prefixes or ranges, e.g. `["5415", "31-33"]`.
- `emp_min`, `emp_max`.
- `assets_min`.
- `assets_per_employee_min`.
- `limit`.

## Output Columns

`output.columns` is an allowlisted field mapping. Each item needs `source` and can set a custom `label`.

Common company sources:

- `sponsor_name`
- `website_url`
- `address_full`
- `city`
- `state`
- `zip`
- `company_plan_assets`
- `employee_proxy_count`
- `plan_assets_per_employee`
- `naics_code`
- `naics_title`
- `distance_miles`
- `linkedin_company_url`
- `linkedin_people_search_url`

Set `output.include_contacts: true` to export previously scanned people from `executive_contacts` for matching EINs. This command does not run new SerpApi enrichment.
