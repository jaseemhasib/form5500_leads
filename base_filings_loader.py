import argparse
import csv
import datetime
import os
import urllib.request
import zipfile

import pandas as pd
from sqlalchemy import BigInteger, Date, Integer, String, create_engine, inspect, text
from env_loader import load_local_env

load_local_env()

DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "alldata")
YEARS = range(2019, 2025)
TABLE_NAME = "base_filings"

SOURCE_COLUMNS = [
    "ACK_ID",
    "BUSINESS_CODE",
    "ADMIN_NAME",
    "ADMIN_EIN",
    "TOT_ACT_PARTCP_BOY_CNT",
    "TOT_PARTCP_BOY_CNT",
    "TOT_ACTIVE_PARTCP_CNT",
    "PARTCP_ACCOUNT_BAL_CNT",
    "PARTCP_ACCOUNT_BAL_CNT_BOY",
]

COLUMN_RENAME = {
    "ACK_ID": "ack_id",
    "BUSINESS_CODE": "naics_code",
    "ADMIN_NAME": "admin_name",
    "ADMIN_EIN": "admin_ein",
    "TOT_ACT_PARTCP_BOY_CNT": "tot_act_partcp_boy_cnt",
    "TOT_PARTCP_BOY_CNT": "tot_partcp_boy_cnt",
    "TOT_ACTIVE_PARTCP_CNT": "tot_active_partcp_cnt",
    "PARTCP_ACCOUNT_BAL_CNT": "partcp_account_bal_cnt",
    "PARTCP_ACCOUNT_BAL_CNT_BOY": "partcp_account_bal_cnt_boy",
}

INTEGER_COLUMNS = [
    "tot_act_partcp_boy_cnt",
    "tot_partcp_boy_cnt",
    "tot_active_partcp_cnt",
    "partcp_account_bal_cnt",
    "partcp_account_bal_cnt_boy",
]

OUTPUT_COLUMNS = [
    "ack_id",
    "plan_year",
    "naics_code",
    "admin_name",
    "admin_ein",
    "tot_act_partcp_boy_cnt",
    "tot_partcp_boy_cnt",
    "tot_active_partcp_cnt",
    "partcp_account_bal_cnt",
    "partcp_account_bal_cnt_boy",
    "run_date",
]

MYSQL_SCHEMA = {
    "ack_id": String(100),
    "plan_year": Integer(),
    "naics_code": String(20),
    "admin_name": String(500),
    "admin_ein": String(20),
    "tot_act_partcp_boy_cnt": BigInteger(),
    "tot_partcp_boy_cnt": BigInteger(),
    "tot_active_partcp_cnt": BigInteger(),
    "partcp_account_bal_cnt": BigInteger(),
    "partcp_account_bal_cnt_boy": BigInteger(),
    "run_date": Date(),
}


def get_engine():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    return create_engine(connection_string)


def source_url(year):
    return f"https://www.askebsa.dol.gov/FOIA%20Files/{year}/Latest/F_5500_{year}_Latest.zip"


def csv_path(year):
    return os.path.join(DATA_DIR, f"f_5500_{year}_latest.csv")


def zip_path(year):
    return os.path.join(DATA_DIR, f"F_5500_{year}_Latest.zip")


def ensure_source_file(year):
    os.makedirs(DATA_DIR, exist_ok=True)

    target_csv = csv_path(year)
    if os.path.exists(target_csv):
        return target_csv

    target_zip = zip_path(year)
    if not os.path.exists(target_zip):
        url = source_url(year)
        print(f"Downloading {url}...")
        urllib.request.urlretrieve(url, target_zip)

    print(f"Extracting {os.path.basename(target_zip)}...")
    with zipfile.ZipFile(target_zip) as archive:
        archive.extractall(DATA_DIR)

    if not os.path.exists(target_csv):
        raise FileNotFoundError(f"Expected CSV was not found after extract: {target_csv}")

    return target_csv


def load_year_frame(year):
    path = ensure_source_file(year)
    print(f"Reading selected columns from {path}...")
    with open(path, newline="", encoding="utf-8", errors="replace") as handle:
        available_columns = next(csv.reader(handle))

    missing_columns = [column for column in SOURCE_COLUMNS if column not in available_columns]
    if missing_columns:
        print(f"{year}: missing columns will be loaded as NULL: {', '.join(missing_columns)}")

    df = pd.read_csv(
        path,
        usecols=[column for column in SOURCE_COLUMNS if column in available_columns],
        dtype={
            "ACK_ID": "string",
            "BUSINESS_CODE": "string",
            "ADMIN_NAME": "string",
            "ADMIN_EIN": "string",
        },
        low_memory=False,
    )

    for column in missing_columns:
        df[column] = pd.NA

    df = df.rename(columns=COLUMN_RENAME)
    df.insert(1, "plan_year", year)

    for column in INTEGER_COLUMNS:
        df[column] = pd.to_numeric(df[column], errors="coerce").astype("Int64")

    df["run_date"] = datetime.datetime.now().date()
    return df[OUTPUT_COLUMNS]


def initialize_table(engine, replace=False):
    inspector = inspect(engine)
    table_exists = inspector.has_table(TABLE_NAME)

    if replace and table_exists:
        with engine.begin() as conn:
            conn.execute(text(f"DROP TABLE {TABLE_NAME};"))
        table_exists = False

    return table_exists


def add_indexes(engine):
    with engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {TABLE_NAME} ADD PRIMARY KEY (ack_id);"))
        conn.execute(text(f"CREATE INDEX idx_{TABLE_NAME}_plan_year ON {TABLE_NAME} (plan_year);"))
        conn.execute(text(f"CREATE INDEX idx_{TABLE_NAME}_naics_code ON {TABLE_NAME} (naics_code);"))
        conn.execute(text(f"CREATE INDEX idx_{TABLE_NAME}_admin_ein ON {TABLE_NAME} (admin_ein);"))


def load_base_filings(years, replace=False, dry_run=False):
    frames = []
    if dry_run:
        for year in years:
            df = load_year_frame(year)
            print(
                f"{year}: {len(df):,} rows; "
                f"naics_code populated in {df['naics_code'].notna().sum():,} rows"
            )
            frames.append(df)

        combined = pd.concat(frames, ignore_index=True)
        print("\nDry run preview:")
        print(combined.head(10).to_string(index=False))
        print(f"\nWould load {len(combined):,} rows into {TABLE_NAME}.")
        return combined

    engine = get_engine()
    table_exists = initialize_table(engine, replace=replace)

    if replace or not table_exists:
        empty_df = pd.DataFrame(columns=OUTPUT_COLUMNS)
        empty_df.to_sql(
            name=TABLE_NAME,
            con=engine,
            if_exists="append",
            index=False,
            dtype=MYSQL_SCHEMA,
        )
        add_indexes(engine)

    total_loaded = 0
    for year in years:
        df = load_year_frame(year)
        print(
            f"{year}: {len(df):,} rows; "
            f"naics_code populated in {df['naics_code'].notna().sum():,} rows"
        )
        df.to_sql(
            name=TABLE_NAME,
            con=engine,
            if_exists="append",
            index=False,
            dtype=MYSQL_SCHEMA,
            chunksize=10000,
            method="multi",
        )
        total_loaded += len(df)
        print(f"{year}: loaded {len(df):,} rows into {TABLE_NAME}.")

    print(f"Loaded {total_loaded:,} total rows into {TABLE_NAME}.")
    return total_loaded


def parse_years(raw_years):
    years = [int(year) for year in raw_years]
    invalid = [year for year in years if year not in YEARS]
    if invalid:
        valid = f"{min(YEARS)}-{max(YEARS)}"
        raise argparse.ArgumentTypeError(f"Invalid years {invalid}; expected {valid}.")
    return years


def main():
    parser = argparse.ArgumentParser(description="Load official Form 5500 base filing fields.")
    parser.add_argument(
        "--years",
        nargs="+",
        default=[str(year) for year in YEARS],
        help="Plan years to process. Defaults to 2019 2020 2021 2022 2023 2024.",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help=f"Drop and recreate {TABLE_NAME} before loading.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read and type-check the files without loading MySQL.",
    )
    args = parser.parse_args()

    years = parse_years(args.years)
    load_base_filings(years, replace=args.replace, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
