import argparse
from mysql_loader import compile_and_load
from excel_extractor import extract_to_excel
from schedule_loader import process_schedule_d, process_schedule_h
from cleanup_historical import run_cleanup
from base_filings_loader import load_base_filings, parse_years
from naics_code_loader import load_naics_codes
from census_naics_scraper import load_census_naics_hierarchy

def main():
    parser = argparse.ArgumentParser(description="Form 5500 Data Pipeline Orchestrator")
    
    # Define execution flags
    parser.add_argument('-lm', action='store_true', help='Load the main Form 5500 data from data_files/ into MySQL')
    parser.add_argument('-ee', action='store_true', help='Extract the current MySQL data into an Excel spreadsheet')
    parser.add_argument('-sd', nargs='?', const='alldata', default=None, metavar='PATH', help='Load Schedule D. Omit path to auto-scan "alldata" folder.')
    parser.add_argument('-sh', nargs='?', const='alldata', default=None, metavar='PATH', help='Load Schedule H. Omit path to auto-scan "alldata" folder.')
    parser.add_argument('-sa', nargs='?', const='alldata', default=None, metavar='PATH', help='Load ALL Schedules (D and H). Omit path to auto-scan "alldata" folder.')
    parser.add_argument('-bf', nargs='*', default=None, metavar='YEAR', help='Load official base Form 5500 fields. Optional years, e.g. -bf 2019.')
    parser.add_argument('--base-replace', action='store_true', help='Drop and recreate base_filings before loading.')
    parser.add_argument('--base-dry-run', action='store_true', help='Read and type-check base filings without loading MySQL.')
    parser.add_argument('-nc', action='store_true', help='Load Form 5500 principal business activity/NAICS code names.')
    parser.add_argument('--naics-year', type=int, default=2024, help='Instruction year to use for NAICS code names.')
    parser.add_argument('--naics-replace', action='store_true', help='Drop and recreate naics_codes before loading.')
    parser.add_argument('--naics-dry-run', action='store_true', help='Parse NAICS code names without loading MySQL.')
    parser.add_argument('-cnh', action='store_true', help='Scrape/load official Census NAICS codes and hierarchy.')
    parser.add_argument('--cnh-year', type=int, default=2022, help='Census NAICS year to scrape/load.')
    parser.add_argument('--cnh-url', default='https://www.census.gov/naics/?58967?yearbck=2022', help='Starting Census NAICS page URL.')
    parser.add_argument('--cnh-replace', action='store_true', help='Drop and recreate naics_codes before loading.')
    parser.add_argument('--cnh-dry-run', action='store_true', help='Scrape/parse Census NAICS hierarchy without loading MySQL.')

    args = parser.parse_args()

    # Track if any valid flag was passed
    executed = False

    if args.lm:
        print("\n--- Executing Main Form 5500 Loader ---")
        compile_and_load()
        run_cleanup()
        executed = True

    if args.sa:
        print(f"\n--- Loading ALL Schedules from {args.sa} ---")
        process_schedule_d(args.sa)
        process_schedule_h(args.sa)
        executed = True
    else:
        if args.sd:
            print(f"\n--- Loading Schedule D from {args.sd} ---")
            process_schedule_d(args.sd)
            executed = True

        if args.sh:
            print(f"\n--- Loading Schedule H from {args.sh} ---")
            process_schedule_h(args.sh)
            executed = True

    if args.bf is not None:
        raw_years = args.bf if args.bf else ["2019", "2020", "2021", "2022", "2023", "2024"]
        years = parse_years(raw_years)
        print(f"\n--- Loading Base Form 5500 Fields for {', '.join(map(str, years))} ---")
        load_base_filings(years, replace=args.base_replace, dry_run=args.base_dry_run)
        executed = True

    if args.nc:
        print(f"\n--- Loading NAICS Code Names from {args.naics_year} Form 5500 Instructions ---")
        load_naics_codes(
            year=args.naics_year,
            replace=args.naics_replace,
            dry_run=args.naics_dry_run,
        )
        executed = True

    if args.cnh:
        print(f"\n--- Loading Census NAICS Codes and Hierarchy for {args.cnh_year} ---")
        load_census_naics_hierarchy(
            year=args.cnh_year,
            start_url=args.cnh_url,
            replace=args.cnh_replace,
            dry_run=args.cnh_dry_run,
        )
        executed = True

    if args.ee:
        print("\n--- Executing Excel Extractor ---")
        extract_to_excel()
        executed = True

    if not executed:
        parser.print_help()

if __name__ == "__main__":
    main()
