# S&P 500 Employee Growth Pipeline (`spycoemps.md`)

This document outlines the architecture, data inputs, and mathematical logic for the standalone Python script that maps S&P 500 companies against the Form 5500 database to extract historical employee growth metrics.

## 1. System Overview
**Script**: `analyze_sp500_growth.py`
**Purpose**: To take a raw CSV list of S&P 500 companies, grab their Employer Identification Numbers (EINs), and query the local MySQL `form5500` database to extract their historical employee participant counts. The data is then pivoted into a chronological, wide-format matrix to calculate true Year-over-Year (YoY) employee growth percentages.

## 2. File Inputs & Outputs
- **Input File**: `sp500_0428.csv` (Must be located in the same directory as the script).
  - *Expected Columns*: `Ticker`, `Company`, `GICS_Sector`, `State_or_Country`, `CIK`, `EIN`, `EDGAR_URL`.
- **Output File**: `sp500_employee_growth.csv`
  - *Structure*: Contains the original columns from the input file (excluding `EDGAR_URL`), immediately followed by a new `Match_Type` column (`E` for EIN match, `N` for Name match), the `Most_Recent_Emp_Count` column, the `Avg_Asset_Per_Employee` column, and then the chronological participant counts and growth percentages (e.g., `Emp_Count_2019`, `Emp_Count_2020`, `YoY_Growth_2020_Pct`, etc.).

## 3. Data Processing Logic
The script executes the following pipeline:

1. **Ingestion & Cleaning**: Loads `sp500_0428.csv` using Pandas. It strips any hyphens from the `EIN` column to perfectly match the `BigInteger` format used in the `historical_filings` database.
2. **Database Query**: Dynamically injects the valid EINs into a massive `IN (...)` SQLAlchemy query. It enforces a strict filter of `AND plan_codes LIKE '%2F%'` to guarantee only ERISA 404c retirement plans are included. It then groups the results by `ein` and `plan_year`, summing the `participants_eoy` to capture the total workforce if a company sponsors multiple distinct retirement plans.
3. **Data Pivoting & Forward Fill**: The flat SQL results are pivoted so that the `ein` remains the unique identifier, while the `plan_year` values stretch horizontally across the columns. To determine the `Most_Recent_Emp_Count`, the script performs a Pandas "forward fill" across the timeline to carry the last known value forward for any company that reported at different times, effectively extracting the absolute latest workforce size regardless of the specific year.

## 4. Phase 2: Unmatched Name Resolution
For companies in the S&P 500 list that could not be matched by EIN in Phase 1, the script falls back to a robust custom name matching algorithm against the database's `sponsor_name` column:
1. **String Normalization**: Both names are converted to uppercase, punctuation is stripped, and common corporate stop words are removed (`INC`, `LLC`, `CORP`, `CORPORATION`, `LTD`, `CO`, `COMPANY`, `LP`, `PLC`, `INTERNATIONAL`, `INTL`, `HOLDINGS`, `GROUP`, `THE`).
2. **Exact Matching**: The script first attempts a 1:1 match on the normalized names. If there are multiple exact name matches in the database, it prioritizes the one whose `state` matches the S&P 500 company's `State_or_Country`.
3. **Custom Word Overlap & State Bonus**: If exact matching fails, it tokenizes the words in both names and calculates a blended score (averaging Jaccard Similarity and Subset Ratio). If the S&P 500 company is based in a US state and that state matches the Form 5500 sponsor's state, an automatic **+15% State Bonus** is applied to the score. A strict final threshold of `75%` is required to accept the match and patch the missing data.

## 5. Mathematical Calculations
The script automatically loops through the available years (currently 2019 - 2024) to interleave a YoY Growth column between each year's raw participant count.

- **YoY Growth Formula**: 
  ```python
  ((Current_Year_Participants - Previous_Year_Participants) / Previous_Year_Participants) * 100
  ```
- **Error Handling**: The script uses Pandas to safely handle `NaN` (Missing) or `0` values in the denominator to ensure it never throws a ZeroDivisionError.
- **Formatting**: The resulting percentages are rounded to 2 decimal places before export.

## 5. Execution
To run this pipeline, simply ensure `sp500_0428.csv` is present in the directory, and execute:
```bash
python analyze_sp500_growth.py
```
