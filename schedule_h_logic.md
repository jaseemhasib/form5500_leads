# Schedule H Data Dictionary & Ingestion Logic

## Overview
This document specifies the schema, mapping rules, and relationships for processing the Official Department of Labor Schedule H (Financial Information) CSV datasets and ingesting them into the MySQL `form5500` database.

## MySQL Schema Definition (`schedule_h`)
Because Schedule H includes large-scale financial assets, liabilities, and income reconciliations, the mathematical fidelity of the data types is crucial.

| Column Name | MySQL Type | Origin | Purpose / Note |
| :--- | :--- | :--- | :--- |
| `id` | `INT AUTO_INCREMENT PRIMARY KEY` | N/A | Row-level tracking. |
| `form5500_id` | `INT` | Derived | **Foreign Key**: Link to `historical_filings.id`. |
| `ACK_ID` | `VARCHAR(50)` | DOL CSV | The common identifier utilized dynamically to find `form5500_id`. |
| `run_date` | `DATE` | Generated | Execution timestamp of the ingest script. |

### Financial Fields
*Note: Every financial amount below must be stored as `BIGINT`. They exist in the CSV natively. Many contain duplicates denoting `_BOY` (Beginning of Year) and `_EOY` (End of Year).*

**Assets**
*   `EMPLR_CONTRIB_BOY_AMT` / `_EOY_AMT`
*   `PARTCP_CONTRIB_BOY_AMT` / `_EOY_AMT`
*   `PARTCP_LOANS_BOY_AMT` / `_EOY_AMT`
*   `INT_REG_INVST_CO_BOY_AMT` / `_EOY_AMT` (Registered Investments)
*   `NET_ASSETS_BOY_AMT` / `_EOY_AMT` 

**Liabilities**
*   `BNFTS_PAYABLE_BOY_AMT` / `_EOY_AMT`
*   `OPRTNG_PAYABLE_BOY_AMT` / `_EOY_AMT`
*   `ACQUIS_INDBT_BOY_AMT` / `_EOY_AMT`
*   `OTHER_LIAB_BOY_AMT` / `_EOY_AMT`
*   `TOT_LIABILITIES_BOY_AMT` / `_EOY_AMT`

**Income**
*   `EMPLR_CONTRIB_INCOME_AMT`
*   `PARTICIPANT_CONTRIB_AMT`
*   `OTH_CONTRIB_RCVD_AMT`
*   `NON_CASH_CONTRIB_BS_AMT`
*   `TOT_CONTRIB_AMT`
*   `TOTAL_INTEREST_AMT`
*   `GAIN_LOSS_...` (Various forms of Trusts/Pools generating Gain/Losses)
*   `TOT_INCOME_AMT`

**Expenses & Recon**
*   `TOT_DISTRIB_BNFT_AMT`
*   `TOT_CORRECTIVE_DISTRIB_AMT`
*   `TOT_INT_EXPENSE_AMT`
*   `PROFESSIONAL_FEES_AMT`
*   `CONTRACT_ADMIN_FEES_AMT`
*   `TOT_EXPENSES_AMT`
*   `NET_INCOME_AMT`
*   `TOT_TRANSFERS_TO_AMT`, `TOT_TRANSFERS_FROM_AMT`

## Script Ingestion Logic (`schedule_h_loader.py`)
1. **Extraction**: Pass a specific `CSV` file path, or optionally pass an entire directory. The system will recursive-glob search for all `*SCH_H*` files natively using `get_files_to_process()`.
2. **Chunking**: Parse each matched CSV via Pandas in chunk sizes of 10,000 to prevent overhead.
3. **Database Insertion**: Perform an index lookup query matching the CSV `ACK_ID` to the master `historical_filings.ACK_ID`. Push the matched ID natively bypassing the constraint layer into `form5500_id`. Any CSV record failing the lookup is immediately discarded.
