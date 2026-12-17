import os
import glob
import datetime
import pandas as pd
from sqlalchemy import create_engine, text, inspect
from sqlalchemy.types import String, BigInteger, Integer, Date
from env_loader import load_local_env

load_local_env()

# Configure your MySQL Connection Parameters
DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

def get_engine():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    return create_engine(connection_string)

def get_ack_to_id_mapping(engine):
    """
    Pulls a complete dictionary mapping of {ACK_ID : ID} from the historical_filings table.
    This ensures we properly generate our foreign keys dynamically.
    """
    print("Fetching master ACK_ID linkage map from DB...")
    query = "SELECT id, ack_id FROM historical_filings;"
    try:
        mapping_df = pd.read_sql(query, con=engine)
        # Create a fast lookup dictionary
        return dict(zip(mapping_df['ack_id'], mapping_df['id']))
    except Exception as e:
        print(f"Failed to fetch master ID map. Make sure --load-main was executed first! Error: {e}")
        return {}

def inject_primary_key(engine, table_name):
    """
    Safely injects the AUTO_INCREMENT PRIMARY KEY into a table newly minted by Pandas.
    """
    inspector = inspect(engine)
    if not inspector.has_table(table_name):
        return # Safety check

    # Look at columns to see if 'id' is already there
    columns = [col['name'] for col in inspector.get_columns(table_name)]
    if 'id' not in columns:
        print(f"    -> Injecting hardware primary key (`id`) into `{table_name}`...")
        try:
            with engine.connect() as conn:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN id INT AUTO_INCREMENT PRIMARY KEY FIRST;"))
                conn.commit()
        except Exception as e:
            print(f"Warning: Primary key injection failed: {e}")

def get_files_to_process(base_path, schedule_code):
    if os.path.isfile(base_path):
        return [base_path]
    elif os.path.isdir(base_path):
        files = glob.glob(os.path.join(base_path, f"**/*{schedule_code}*.csv"), recursive=True)
        if not files and schedule_code == "SCH_D":
            files = glob.glob(os.path.join(base_path, "**/*D_PART1*.csv"), recursive=True)
        return files
    return []

def process_schedule_d(base_path):
    files = get_files_to_process(base_path, "SCH_D")
    if not files:
        print(f"Error: Could not find any Schedule D CSV files in {base_path}")
        return

    engine = get_engine()
    ack_map = get_ack_to_id_mapping(engine)
    
    if not ack_map:
        return

    # Requested Schedule D mapping schema
    # Everything mapped precisely to D_LOGIC
    MYSQL_SCHEMA_D = {
        'form5500_id': Integer(),
        'ack_id': String(100),
        'dfe_p1_entity_name': String(255),
        'dfe_p1_spons_name': String(255),
        'dfe_p1_plan_ein': String(20),
        'dfe_p1_plan_pn': String(10),
        'dfe_p1_entity_code': String(10),
        'dfe_p1_plan_int_eoy_amt': BigInteger(),
        'run_date': Date()
    }
    
    # Specific targeted columns we want to retain from the CSV
    target_columns = [
        "ACK_ID", "DFE_P1_ENTITY_NAME", "DFE_P1_SPONS_NAME", 
        "DFE_P1_PLAN_EIN", "DFE_P1_PLAN_PN", "DFE_P1_ENTITY_CODE", 
        "DFE_P1_PLAN_INT_EOY_AMT"
    ]

    total_inserted = 0
    inspector = inspect(engine)
    has_table = inspector.has_table("schedule_d")
    current_run_date = datetime.datetime.now().date()

    print(f"Processing Schedule D from {len(files)} files in memory-safe chunks...")
    
    for file in files:
        print(f"  -> Bulk loading chunk: {os.path.basename(file)}...")
        for chunk in pd.read_csv(file, chunksize=10000, dtype=str, usecols=lambda c: c in target_columns):
            # 1. Map to form5500_id using our fast lookup
            chunk['form5500_id'] = chunk['ACK_ID'].map(ack_map)

            # 2. Drop any rows that DO NOT have a matching record in our historical database
            chunk = chunk.dropna(subset=['form5500_id'])

            if chunk.empty:
                continue

            # Clean string formats to numbers where applicable
            chunk['DFE_P1_PLAN_INT_EOY_AMT'] = pd.to_numeric(chunk['DFE_P1_PLAN_INT_EOY_AMT'], errors='coerce')
            chunk['run_date'] = current_run_date

            # Clean headers to simple lowercase
            chunk.columns = [c.lower() for c in chunk.columns]

            # Push to MySQL
            try:
                chunk.to_sql(name="schedule_d", con=engine, if_exists="append", index=False, dtype=MYSQL_SCHEMA_D)
                total_inserted += len(chunk)
                
                # Inject primary key physically on first pass
                if not has_table:
                    inject_primary_key(engine, "schedule_d")
                    has_table = True
            except Exception as e:
                print(f"Chunk insertion failed! {e}")

    print(f"✅ Schedule D Processing Complete! {total_inserted} records securely linked and saved.")


def process_schedule_h(base_path):
    files = get_files_to_process(base_path, "SCH_H")
    if not files:
        print(f"Error: Could not find any Schedule H CSV files in {base_path}")
        return

    engine = get_engine()
    ack_map = get_ack_to_id_mapping(engine)
    
    if not ack_map:
        return

    # Requested Schedule H financial mappings all set to BigInt
    target_columns = [
        "ACK_ID", 
        "EMPLR_CONTRIB_BOY_AMT", "EMPLR_CONTRIB_EOY_AMT",
        "PARTCP_CONTRIB_BOY_AMT", "PARTCP_CONTRIB_EOY_AMT",
        "PARTCP_LOANS_BOY_AMT", "PARTCP_LOANS_EOY_AMT",
        "INT_REG_INVST_CO_BOY_AMT", "INT_REG_INVST_CO_EOY_AMT",
        "NET_ASSETS_BOY_AMT", "NET_ASSETS_EOY_AMT",
        "BNFTS_PAYABLE_BOY_AMT", "BNFTS_PAYABLE_EOY_AMT",
        "OPRTNG_PAYABLE_BOY_AMT", "OPRTNG_PAYABLE_EOY_AMT",
        "ACQUIS_INDBT_BOY_AMT", "ACQUIS_INDBT_EOY_AMT",
        "OTHER_LIAB_BOY_AMT", "OTHER_LIAB_EOY_AMT",
        "TOT_LIABILITIES_BOY_AMT", "TOT_LIABILITIES_EOY_AMT",
        "EMPLR_CONTRIB_INCOME_AMT", "PARTICIPANT_CONTRIB_AMT", 
        "OTH_CONTRIB_RCVD_AMT", "NON_CASH_CONTRIB_BS_AMT", "TOT_CONTRIB_AMT",
        "TOTAL_INTEREST_AMT",
        "GAIN_LOSS_COM_TRUST_AMT", "GAIN_LOSS_POOL_SEP_AMT", 
        "GAIN_LOSS_MASTER_TR_AMT", "GAIN_LOSS_103_12_INVST_AMT", "GAIN_LOSS_REG_INVST_AMT",
        "TOT_INCOME_AMT",
        "TOT_DISTRIB_BNFT_AMT", "TOT_CORRECTIVE_DISTRIB_AMT", "TOT_INT_EXPENSE_AMT",
        "PROFESSIONAL_FEES_AMT", "CONTRACT_ADMIN_FEES_AMT", "TOT_EXPENSES_AMT",
        "NET_INCOME_AMT", "TOT_TRANSFERS_TO_AMT", "TOT_TRANSFERS_FROM_AMT"
    ]

    total_inserted = 0
    inspector = inspect(engine)
    has_table = inspector.has_table("schedule_h")
    current_run_date = datetime.datetime.now().date()

    print(f"Processing Schedule H from {len(files)} files in memory-safe chunks...")

    for file in files:
        print(f"  -> Bulk loading chunk: {os.path.basename(file)}...")
        # We read exactly what we need
        for chunk in pd.read_csv(file, chunksize=10000, dtype=str, usecols=lambda c: c in target_columns):
            chunk['form5500_id'] = chunk['ACK_ID'].map(ack_map)

            # Drop any records we don't have matching historical files for
            chunk = chunk.dropna(subset=['form5500_id'])
            if chunk.empty:
                continue

            # Force convert every numeric column we extracted into floats and then int formats internally
            for col in target_columns:
                if col != "ACK_ID" and col in chunk.columns:
                    chunk[col] = pd.to_numeric(chunk[col], errors='coerce')

            chunk['run_date'] = current_run_date
            chunk.columns = [c.lower() for c in chunk.columns]

            schema_h = { 'form5500_id': Integer(), 'ack_id': String(100), 'run_date': Date() }
            for col in target_columns:
                if col != "ACK_ID":
                    schema_h[col.lower()] = BigInteger()

            try:
                chunk.to_sql(name="schedule_h", con=engine, if_exists="append", index=False, dtype=schema_h)
                total_inserted += len(chunk)
                
                if not has_table:
                    inject_primary_key(engine, "schedule_h")
                    has_table = True
            except Exception as e:
                print(f"Chunk insertion failed! {e}")

    print(f"✅ Schedule H Processing Complete! {total_inserted} records securely linked and saved.")
