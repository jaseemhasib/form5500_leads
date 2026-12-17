# Schedule D Data Dictionary & Ingestion Logic

## Overview
This document specifies the schema, mapping rules, and relationships for processing the Official Department of Labor Schedule D (DFE/Participating Plan Information) CSV datasets and ingesting them into the MySQL `form5500` database.

## MySQL Schema Definition (`schedule_d`)
Every row uploaded into the database must strictly match the following schema to enforce foreign-key fidelity and clean analytics.

| Column Name | MySQL Type | Origin | Purpose / Note |
| :--- | :--- | :--- | :--- |
| `id` | `INT AUTO_INCREMENT PRIMARY KEY` | N/A | Row-level tracking. |
| `form5500_id` | `INT` | Derived | **Foreign Key**: Link to `historical_filings.id`. |
| `ACK_ID` | `VARCHAR(50)` | DOL CSV | The common identifier utilized dynamically to find `form5500_id`. |
| `DFE_P1_ENTITY_NAME` | `VARCHAR(255)` | DOL CSV | Name of MTIA |
| `DFE_P1_SPONS_NAME` | `VARCHAR(255)` | DOL CSV | Name of sponsor |
| `DFE_P1_PLAN_EIN` | `VARCHAR(15)` | DOL CSV | EIN (padded/varchar to prevent zero-loss) |
| `DFE_P1_PLAN_PN` | `VARCHAR(10)` | DOL CSV | PN |
| `DFE_P1_ENTITY_CODE` | `VARCHAR(10)` | DOL CSV | Entity Code |
| `DFE_P1_PLAN_INT_EOY_AMT` | `BIGINT` | DOL CSV | Financial value of interest. Stored as BIGINT. |
| `run_date` | `DATE` | Generated | Execution timestamp of the ingest script. |

## Script Ingestion Logic (`schedule_d_loader.py`)
1. **Extraction**: Pass a specific `CSV` file path, or optionally pass an entire directory. The system will recursive-glob search for all `*SCH_D*` or `*D_PART1*` files using `get_files_to_process()`.
2. **Chunking**: Pass each matched CSV into Python Pandas in `chunksize` blocks of 10,000 to prevent RAM crashes.
3. **Linkage Check**: For each row in the CSV, match its `ACK_ID` against the master `historical_filings` table. If a match is found, append the exact master table `id` into `form5500_id`.
4. **Purge Unlinked Entities**: Any Schedule D entries in the bulk CSV that do *not* have an existing corresponding entry in your master DB must be ignored and not uploaded.
5. **Dumping**: Push directly to `schedule_d` utilizing SQLAlchemy.
