import argparse
import datetime
import os
from urllib.parse import urljoin

import pandas as pd
import requests
from bs4 import BeautifulSoup
from sqlalchemy import Boolean, Date, Integer, SmallInteger, String, create_engine, inspect, text
from env_loader import load_local_env

load_local_env()

DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "alldata")
TABLE_NAME = "naics_codes"

DEFAULT_YEAR = 2022
START_URL = "https://www.census.gov/naics/?58967?yearbck=2022"
DEFAULT_XLSX_URL = "https://www.census.gov/naics/2022NAICS/2022_NAICS_Structure.xlsx"

SECTOR_RANGES = {
    "31": "31-33",
    "32": "31-33",
    "33": "31-33",
    "44": "44-45",
    "45": "44-45",
    "48": "48-49",
    "49": "48-49",
}

LEVEL_NAMES = {
    2: "sector",
    3: "subsector",
    4: "industry_group",
    5: "naics_industry",
    6: "national_industry",
}

MYSQL_SCHEMA = {
    "naics_code": String(20),
    "naics_title": String(1000),
    "level": SmallInteger(),
    "level_name": String(50),
    "parent_code": String(20),
    "sector_code": String(20),
    "sector_title": String(1000),
    "subsector_code": String(20),
    "subsector_title": String(1000),
    "industry_group_code": String(20),
    "industry_group_title": String(1000),
    "naics_industry_code": String(20),
    "naics_industry_title": String(1000),
    "national_industry_code": String(20),
    "national_industry_title": String(1000),
    "change_indicator": String(20),
    "is_trilateral": Boolean(),
    "source_year": SmallInteger(),
    "source_page_url": String(1000),
    "source_xlsx_url": String(1000),
    "run_date": Date(),
}


def get_engine():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    return create_engine(connection_string)


def xlsx_path(year):
    return os.path.join(DATA_DIR, f"{year}_NAICS_Structure.xlsx")


def discover_xlsx_url(start_url=START_URL, year=DEFAULT_YEAR):
    response = requests.get(start_url, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    expected_text = f"{year} NAICS Structure"
    for anchor in soup.find_all("a"):
        text = " ".join(anchor.get_text(" ", strip=True).split())
        href = anchor.get("href") or ""
        if expected_text in text and href.lower().endswith(".xlsx"):
            return urljoin(start_url, href)

    for anchor in soup.find_all("a"):
        href = anchor.get("href") or ""
        if str(year) in href and href.lower().endswith(".xlsx"):
            return urljoin(start_url, href)

    raise ValueError(f"Could not discover {year} NAICS Structure XLSX from {start_url}")


def ensure_xlsx(year=DEFAULT_YEAR, start_url=START_URL):
    os.makedirs(DATA_DIR, exist_ok=True)
    target = xlsx_path(year)
    if os.path.exists(target):
        return target, DEFAULT_XLSX_URL if year == DEFAULT_YEAR else ""

    xlsx_url = discover_xlsx_url(start_url=start_url, year=year)

    print(f"Downloading {xlsx_url}...")
    response = requests.get(xlsx_url, timeout=60)
    response.raise_for_status()
    with open(target, "wb") as handle:
        handle.write(response.content)

    return target, xlsx_url


def normalize_title(raw_title):
    title = " ".join(str(raw_title).split()).strip()
    is_trilateral = title.endswith("T")
    if is_trilateral:
        title = title[:-1].rstrip()
    return title, is_trilateral


def row_level(code):
    if "-" in code:
        return 2
    return len(code)


def sector_for_code(code, current_sector):
    if "-" in code:
        return code
    return SECTOR_RANGES.get(code[:2], code[:2] if len(code) >= 2 else current_sector)


def parse_hierarchy_frame(year=DEFAULT_YEAR, start_url=START_URL):
    path, xlsx_url = ensure_xlsx(year=year, start_url=start_url)
    print(f"Parsing Census NAICS hierarchy from {path}...")

    raw = pd.read_excel(path, skiprows=2, dtype=str)
    raw = raw.rename(columns=lambda column: str(column).strip())
    raw = raw[["Change Indicator", f"{year} NAICS Code", f"{year} NAICS Title"]]
    raw = raw.dropna(subset=[f"{year} NAICS Code", f"{year} NAICS Title"])

    lookup = {}
    current = {}
    rows = []

    for _, source_row in raw.iterrows():
        code = str(source_row[f"{year} NAICS Code"]).strip()
        title, is_trilateral = normalize_title(source_row[f"{year} NAICS Title"])
        change_indicator = source_row["Change Indicator"]
        if pd.isna(change_indicator):
            change_indicator = None
        else:
            change_indicator = str(change_indicator).strip()

        level = row_level(code)
        level_name = LEVEL_NAMES.get(level, "unknown")

        if level == 2:
            parent_code = None
        else:
            parent_code = None
            for parent_level in range(level - 1, 1, -1):
                if parent_level in current:
                    parent_code = current[parent_level]["code"]
                    break

        current[level] = {"code": code, "title": title}
        for deeper_level in list(current):
            if deeper_level > level:
                current.pop(deeper_level)

        sector_code = sector_for_code(code, current.get(2, {}).get("code"))
        if sector_code in lookup:
            sector_title = lookup[sector_code]
        elif level == 2:
            sector_title = title
        else:
            sector_title = current.get(2, {}).get("title")

        lookup[code] = title

        row = {
            "naics_code": code,
            "naics_title": title,
            "level": level,
            "level_name": level_name,
            "parent_code": parent_code,
            "sector_code": sector_code,
            "sector_title": sector_title,
            "subsector_code": None,
            "subsector_title": None,
            "industry_group_code": None,
            "industry_group_title": None,
            "naics_industry_code": None,
            "naics_industry_title": None,
            "national_industry_code": None,
            "national_industry_title": None,
            "change_indicator": change_indicator,
            "is_trilateral": is_trilateral,
            "source_year": year,
            "source_page_url": start_url,
            "source_xlsx_url": xlsx_url,
            "run_date": datetime.datetime.now().date(),
        }

        for hierarchy_level, prefix in [
            (3, "subsector"),
            (4, "industry_group"),
            (5, "naics_industry"),
            (6, "national_industry"),
        ]:
            if hierarchy_level in current:
                row[f"{prefix}_code"] = current[hierarchy_level]["code"]
                row[f"{prefix}_title"] = current[hierarchy_level]["title"]

        rows.append(row)

    df = pd.DataFrame(rows)
    df = df.drop_duplicates(subset=["naics_code"], keep="first")
    return df.sort_values(["level", "naics_code"]).reset_index(drop=True)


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
        conn.execute(text(f"ALTER TABLE {TABLE_NAME} ADD PRIMARY KEY (naics_code);"))
        conn.execute(text(f"CREATE INDEX idx_{TABLE_NAME}_level ON {TABLE_NAME} (level);"))
        conn.execute(text(f"CREATE INDEX idx_{TABLE_NAME}_sector ON {TABLE_NAME} (sector_code);"))
        conn.execute(text(f"CREATE INDEX idx_{TABLE_NAME}_parent ON {TABLE_NAME} (parent_code);"))


def load_census_naics_hierarchy(
    year=DEFAULT_YEAR,
    start_url=START_URL,
    replace=False,
    dry_run=False,
):
    df = parse_hierarchy_frame(year=year, start_url=start_url)
    output_csv = os.path.join(DATA_DIR, f"census_naics_hierarchy_{year}.csv")
    df.to_csv(output_csv, index=False)
    print(f"Parsed {len(df):,} hierarchy rows. Local CSV: {output_csv}")
    print(df.groupby(["level", "level_name"]).size().to_string())

    if dry_run:
        print("\nDry run preview:")
        print(df.head(25).to_string(index=False))
        print(f"\nWould load {len(df):,} rows into {TABLE_NAME}.")
        return df

    engine = get_engine()
    table_exists = initialize_table(engine, replace=replace)
    df.to_sql(
        name=TABLE_NAME,
        con=engine,
        if_exists="append",
        index=False,
        dtype=MYSQL_SCHEMA,
        chunksize=10000,
        method="multi",
    )

    if replace or not table_exists:
        add_indexes(engine)

    print(f"Loaded {len(df):,} rows into {TABLE_NAME}.")
    return df


def main():
    parser = argparse.ArgumentParser(description="Scrape/load Census 2022 NAICS hierarchy.")
    parser.add_argument("--year", type=int, default=DEFAULT_YEAR)
    parser.add_argument("--url", default=START_URL)
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    load_census_naics_hierarchy(
        year=args.year,
        start_url=args.url,
        replace=args.replace,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
