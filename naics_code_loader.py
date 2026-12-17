import argparse
import datetime
import os
import re
import urllib.request
from collections import defaultdict

import pandas as pd
import pdfplumber
from sqlalchemy import Date, Integer, String, create_engine, inspect, text
from env_loader import load_local_env

load_local_env()

DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "alldata")
TABLE_NAME = "naics_codes"
DEFAULT_YEAR = 2024

SOURCE_URLS = {
    2024: "https://www.dol.gov/sites/dolgov/files/EBSA/employers-and-advisers/plan-administration-and-compliance/reporting-and-filing/form-5500/2024-instructions.pdf",
}

BUSINESS_CODE_PAGES = {
    2024: [94, 95, 96],
}

MYSQL_SCHEMA = {
    "naics_code": String(20),
    "activity_name": String(1000),
    "source_year": Integer(),
    "source_page": Integer(),
    "source_url": String(1000),
    "run_date": Date(),
}

CODE_RE = re.compile(r"^\d{6}$")


def get_engine():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    return create_engine(connection_string)


def source_url(year):
    try:
        return SOURCE_URLS[year]
    except KeyError as exc:
        raise ValueError(f"No Form 5500 instructions URL configured for {year}.") from exc


def pdf_path(year):
    return os.path.join(DATA_DIR, f"{year}-form-5500-instructions.pdf")


def ensure_source_pdf(year):
    os.makedirs(DATA_DIR, exist_ok=True)
    target_pdf = pdf_path(year)
    if os.path.exists(target_pdf):
        return target_pdf

    url = source_url(year)
    print(f"Downloading {url}...")
    urllib.request.urlretrieve(url, target_pdf)
    return target_pdf


def parse_page(page, page_number):
    words = page.extract_words(use_text_flow=False, keep_blank_chars=False)
    code_words = [word for word in words if CODE_RE.match(word["text"])]
    code_x_positions = sorted({round(word["x0"], 1) for word in code_words})
    entries = []

    for column_index, code_x in enumerate(code_x_positions):
        column_start = code_x - 5
        column_end = (
            code_x_positions[column_index + 1] - 8
            if column_index + 1 < len(code_x_positions)
            else page.width - 25
        )
        column_words = [
            word for word in words if column_start <= word["x0"] < column_end
        ]

        lines = defaultdict(list)
        for word in column_words:
            lines[round(word["top"], 1)].append(word)

        line_tops = sorted(lines)
        column_code_words = sorted(
            [
                word
                for word in code_words
                if abs(round(word["x0"], 1) - code_x) < 1
            ],
            key=lambda word: word["top"],
        )

        for code_index, code_word in enumerate(column_code_words):
            line_top = round(code_word["top"], 1)
            next_code_top = (
                round(column_code_words[code_index + 1]["top"], 1)
                if code_index + 1 < len(column_code_words)
                else 9999
            )
            name_parts = []

            for top in line_tops:
                if top < line_top or top >= next_code_top:
                    continue

                line_words = sorted(lines[top], key=lambda word: word["x0"])
                if top == line_top:
                    selected_words = [
                        word["text"]
                        for word in line_words
                        if word["x0"] > code_word["x0"] + 20
                    ]
                else:
                    if not line_words or line_words[0]["x0"] <= code_word["x0"] + 15:
                        continue
                    selected_words = [word["text"] for word in line_words]

                name_parts.extend(selected_words)

            activity_name = " ".join(name_parts).strip()
            if activity_name:
                entries.append(
                    {
                        "naics_code": code_word["text"],
                        "activity_name": activity_name,
                        "source_page": page_number,
                    }
                )

    return entries


def load_code_frame(year):
    path = ensure_source_pdf(year)
    print(f"Parsing NAICS/principal business activity codes from {path}...")

    entries = []
    pages = BUSINESS_CODE_PAGES[year]
    with pdfplumber.open(path) as pdf:
        for page_number in pages:
            entries.extend(parse_page(pdf.pages[page_number - 1], page_number))

    df = pd.DataFrame(entries)
    if df.empty:
        raise ValueError("No NAICS/principal business activity codes were extracted.")

    df = df.drop_duplicates(subset=["naics_code"], keep="first").sort_values("naics_code")
    df.insert(2, "source_year", year)
    df["source_url"] = source_url(year)
    df["run_date"] = datetime.datetime.now().date()
    return df.reset_index(drop=True)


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
        conn.execute(text(f"CREATE INDEX idx_{TABLE_NAME}_source_year ON {TABLE_NAME} (source_year);"))


def load_naics_codes(year=DEFAULT_YEAR, replace=False, dry_run=False):
    df = load_code_frame(year)
    csv_output = os.path.join(DATA_DIR, f"form5500_naics_codes_{year}.csv")
    df.to_csv(csv_output, index=False)
    print(f"Extracted {len(df):,} codes. Local CSV: {csv_output}")

    if dry_run:
        print("\nDry run preview:")
        print(df.head(20).to_string(index=False))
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
    )

    if replace or not table_exists:
        add_indexes(engine)

    print(f"Loaded {len(df):,} rows into {TABLE_NAME}.")
    return df


def main():
    parser = argparse.ArgumentParser(
        description="Load Form 5500 principal business activity code names."
    )
    parser.add_argument("--year", type=int, default=DEFAULT_YEAR)
    parser.add_argument(
        "--replace",
        action="store_true",
        help=f"Drop and recreate {TABLE_NAME} before loading.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Download/parse the code mapping without loading MySQL.",
    )
    args = parser.parse_args()

    load_naics_codes(year=args.year, replace=args.replace, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
