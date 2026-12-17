import argparse
import sys
from datetime import datetime

from .db import get_engine, initialize_lead_miner_tables
from .enrichment import enrich_run
from .export import export_run
from .filtering import CandidateFilters, search_candidates
from .config_query import run_query_config
from .geo import load_geo_zip_centroids


def parse_csv_values(raw_values):
    values = []
    for raw in raw_values or []:
        for part in str(raw).split(","):
            part = part.strip()
            if part:
                values.append(part)
    return tuple(values)


def default_run_id():
    return "run-" + datetime.now().strftime("%Y%m%d-%H%M%S")


def add_common_filters(parser):
    parser.add_argument("--run-id", default=None, help="Reusable run id. Defaults to a timestamped id.")
    parser.add_argument("--plan-year", type=int, default=None)
    parser.add_argument("--naics", nargs="*", default=[], help="NAICS codes/prefixes/ranges, e.g. 541511 5415 31-33.")
    parser.add_argument("--industry", default=None, help="Text search against NAICS title when naics_codes has titles.")
    parser.add_argument("--states", nargs="*", default=[], help="State codes, comma-separated or space-separated.")
    parser.add_argument("--min-employees", type=int, default=None)
    parser.add_argument("--max-employees", type=int, default=None)
    parser.add_argument("--min-plan-assets", type=float, default=None)
    parser.add_argument("--min-plan-assets-per-employee", type=float, default=None)
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--random", action="store_true", help="Randomize selected companies before applying limit.")
    parser.add_argument("--exclude-previous-runs", action="store_true", help="Exclude EINs already selected in earlier lead-miner runs.")


def command_init_db(args):
    engine = get_engine()
    initialize_lead_miner_tables(engine)
    print("Initialized lead_miner tables.")


def command_search_candidates(args):
    run_id = args.run_id or default_run_id()
    filters = CandidateFilters(
        run_id=run_id,
        plan_year=args.plan_year,
        naics=parse_csv_values(args.naics),
        industry=args.industry,
        states=parse_csv_values(args.states),
        min_employees=args.min_employees,
        max_employees=args.max_employees,
        min_plan_assets=args.min_plan_assets,
        min_plan_assets_per_employee=args.min_plan_assets_per_employee,
        limit=args.limit,
        random=args.random,
        exclude_previous_runs=args.exclude_previous_runs,
    )
    rows = search_candidates(filters, replace=args.replace, dry_run=args.dry_run)
    action = "Would select" if args.dry_run else "Selected and stored"
    print(f"{action} {len(rows)} candidates for run_id={run_id}.")
    for row in rows[:10]:
        print(
            f"- {row.get('sponsor_name')} | EIN {row.get('ein')} | "
            f"{row.get('city')}, {row.get('state')} | "
            f"assets/employee {row.get('plan_assets_per_employee')}"
        )
    if len(rows) > 10:
        print(f"... {len(rows) - 10} more")


def command_enrich(args):
    summary = enrich_run(
        run_id=args.run_id,
        limit=args.limit,
        mode=args.mode,
        only_missing=not args.include_existing,
        refresh=args.refresh,
        dry_run=args.dry_run,
        workers=args.workers,
        verbose=True,
    )
    action = "Would enrich" if args.dry_run else "Enriched"
    print(
        f"{action} {summary['processed']} candidates for run_id={args.run_id}; "
        f"SerpApi calls used: {summary['serpapi_calls_used']}."
    )
    for row in summary["results"][:10]:
        print(
            f"- {row['sponsor_name']} | website={row.get('website_url')} | "
            f"linkedin_company={row.get('linkedin_company_url')} | "
            f"linkedin_people={row.get('linkedin_people_search_url')} | "
            f"calls={row.get('serpapi_calls_used')}"
        )
    if len(summary["results"]) > 10:
        print(f"... {len(summary['results']) - 10} more")


def command_export(args):
    result = export_run(args.run_id, output_dir=args.output_dir)
    print(f"Exported {result['row_count']} companies to {result['companies_csv']}")
    print(f"Exported {result['contact_count']} contacts to {result['contacts_csv']}")
    print(f"Wrote markdown report to {result['markdown_report']}")


def command_query_config(args):
    result = run_query_config(args.config)
    print(f"Exported {result['row_count']} companies to {result['companies_csv']}")
    if result.get("contacts_csv"):
        print(f"Exported {result['contact_count']} contacts to {result['contacts_csv']}")


def command_load_geo_zips(args):
    engine = get_engine()
    count = load_geo_zip_centroids(engine, args.csv, replace=args.replace)
    print(f"Loaded {count} ZIP centroids into geo_zip_centroids.")


def build_parser():
    parser = argparse.ArgumentParser(description="Form 5500 lead mining CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init-db", help="Create lead_miner tables.")
    init_parser.set_defaults(func=command_init_db)

    search_parser = subparsers.add_parser("search-candidates", help="Filter Form 5500 companies into a run.")
    add_common_filters(search_parser)
    search_parser.add_argument("--replace", action="store_true", help="Delete existing candidates for this run before insert.")
    search_parser.add_argument("--dry-run", action="store_true")
    search_parser.set_defaults(func=command_search_candidates)

    enrich_parser = subparsers.add_parser("enrich", help="Run bounded SerpApi enrichment for a run.")
    enrich_parser.add_argument("--run-id", required=True)
    enrich_parser.add_argument("--limit", type=int, default=None)
    enrich_parser.add_argument(
        "--mode",
        choices=["company", "people", "both", "people-only"],
        default="people",
        help="Enrichment mode. Default people mode uses website discovery, broad LinkedIn people discovery, then one targeted missing-role search if budget allows.",
    )
    enrich_parser.add_argument("--include-existing", action="store_true", help="Reprocess rows that already have enrichment.")
    enrich_parser.add_argument("--refresh", action="store_true", help="Bypass SerpApi cache.")
    enrich_parser.add_argument("--dry-run", action="store_true")
    enrich_parser.add_argument("--workers", type=int, default=None, help="Number of companies to enrich concurrently.")
    enrich_parser.set_defaults(func=command_enrich)

    export_parser = subparsers.add_parser("export", help="Export a run to CSV.")
    export_parser.add_argument("--run-id", required=True)
    export_parser.add_argument("--output-dir", default=None)
    export_parser.set_defaults(func=command_export)

    query_config_parser = subparsers.add_parser("query-config", help="Run a YAML-configured company query and export CSVs.")
    query_config_parser.add_argument("--config", required=True, help="Path to YAML query config.")
    query_config_parser.set_defaults(func=command_query_config)

    geo_parser = subparsers.add_parser("load-geo-zips", help="Load a ZIP centroid CSV into geo_zip_centroids.")
    geo_parser.add_argument("--csv", required=True, help="CSV with zip, lat, lon columns and optional city/state.")
    geo_parser.add_argument("--replace", action="store_true", help="Drop and recreate geo_zip_centroids before loading.")
    geo_parser.set_defaults(func=command_load_geo_zips)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
