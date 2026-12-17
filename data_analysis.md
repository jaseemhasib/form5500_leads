# EFAST Form 5500: MySQL Data Analysis Guide

Because you lack a natively installed database, **MySQL** is an excellent, industry-proven option for robust data aggregations. This guide dictates exactly how to set up the engine on your Mac, automatically pipe the CSV data deep into the SQL database, and extract limited Excel blocks.

## Step 1: Install Required Python Libraries
Our ingestion scripts require Pandas (for CSV joining), SQLAlchemy (for MySQL compilation), and Openpyxl (to export natively to Excel).

```bash
# Assuming you are inside your venv
source venv/bin/activate
pip install pandas sqlalchemy mysql-connector-python openpyxl
```

## Step 2: Loading the Data (`mysql_loader.py`)
I have generated a script called `mysql_loader.py` within your root folder. 

1. Configure `FORM5500_DB_USER` and `FORM5500_DB_PASS` in `.env` (see `.env.example`).
2. Execute the script: `python mysql_loader.py`

This script crawls through the `data_files/` directory, extracts all chunks across 2019-2024 simultaneously, cleans the column spacing, and bulk imports them directly into `form5500` as a unified super-table called `historical_filings`.

## Step 3: Extracting into Excel (`excel_extractor.py`)
Attempting to pull hundreds of thousands of lines natively into Excel will completely freeze the software. I have provided a secondary script called `excel_extractor.py`.

This script runs **limited aggregate queries** directly against the SQL database, and safely dumps the strict results directly into `.xlsx` formats for rapid spreadsheet viewing! Open it to customize the SQL query parameters.

## Database Add-Ons: Schedule D & Schedule H
If you are processing Form 5500 peripheral schedules, please consult the independent logic dictionaries to understand the specific MySQL schema types utilized to maintain foreign key integrity across your `ACK_ID` records.

*   [Schedule D Logic Document](schedule_d_logic.md) - Maps DFE/Participating Plan entity/sponsor strings to `historical_filings.id`.
*   [Schedule H Logic Document](schedule_h_logic.md) - Maps explicit financial fields (Assets, Liabilities, Income) formatted exclusively as `BIGINT`.
