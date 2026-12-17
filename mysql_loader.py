import os
import datetime
import pandas as pd
from sqlalchemy import create_engine, text, inspect
from sqlalchemy.types import String, BigInteger, Integer, Date
import glob
import shutil
from env_loader import load_local_env

load_local_env()

# Configure your MySQL Connection Parameters
DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

# ==========================================
# SANITY RUN TOGGLE
# ==========================================
# Set to True: Checks 1 file from 2 different year folders and exports to "alldata"
# Set to False: Bypasses sanity run and completely loads ALL scraped files at once.
SANITY_RUN = False  
# ==========================================

# Explicit Schema Definition Mapping
MYSQL_SCHEMA = {
    'ack_id': String(100),
    'ein': String(20),               
    'pn': String(10),                
    'plan_name': String(500),        
    'sponsor_name': String(500),
    'address': String(500),
    'city': String(100),
    'state': String(20),
    'zip': String(20),               
    'date_received': Date(),
    'plan_codes': String(500),
    'plan_type': String(255),
    'plan_year': Integer(),
    'participants': BigInteger(),    
    'participants_eoy': BigInteger(),
    'assets_boy': BigInteger(),
    'assets': BigInteger(),
    'link': String(1000),
    'run_date': Date()               # Dynamically stamped on insert
}

def compile_and_load():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    engine = create_engine(connection_string)

    # Determine if 'historical_filings' is a brand new table
    # This dictates whether we need to inject the PRIMARY KEY later down the line
    inspector = inspect(engine)
    has_table = inspector.has_table("historical_filings")

    base_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data_files")
    alldata_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alldata")
    
    os.makedirs(alldata_dir, exist_ok=True)
    
    year_folders = sorted([f.path for f in os.scandir(base_dir) if f.is_dir()])
    csv_to_process = []
    
    if SANITY_RUN:
        print("========================================")
        print("      SANITY RUN INITIATED (TEST MODE)  ")
        print("========================================")
        test_folders = year_folders[:2]
        for folder in test_folders:
            files = glob.glob(os.path.join(folder, "*.csv"))
            if files:
                csv_to_process.append(files[0])
        print(f"Sanity Check: Queued {len(csv_to_process)} initial chunks.\n")
    else:
        print("========================================")
        print("            FULL BATCH INGESTION        ")
        print("========================================")
        csv_to_process = glob.glob(os.path.join(base_dir, "**", "*.csv"), recursive=True)
    
    if not csv_to_process:
        print("System Error: No CSV files found!")
        return
        
    total_inserted = 0
    all_data_frames = []
    
    # Store the exact timestamp of execution
    current_run_date = datetime.datetime.now().date()
    
    for file in csv_to_process:
        year_name = os.path.basename(os.path.dirname(file))
        print(f"[{year_name} Directory] >> Loading chunk: {os.path.basename(file)}...")
        
        df = pd.read_csv(file, dtype=str) 
        
        # Sanitize headers
        df.columns = [
            c.replace(' ', '_').replace('(', '').replace(')', '').replace('-', '_').lower()
            for c in df.columns
        ]
        
        # ---- DATA CLEANSING ---- #
        numeric_cols = ['plan_year', 'participants', 'participants_eoy', 'assets_boy', 'assets']
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors='coerce')
        
        if 'date_received' in df.columns:
            df['date_received'] = pd.to_datetime(df['date_received'], errors='coerce')
            
        # ---- DYNAMIC INJECTIONS ---- #
        # Add the tracking variable for the date of the run dynamically
        df['run_date'] = current_run_date
        
        all_data_frames.append(df)
        
        # Push to MySQL
        try:
            df.to_sql(name="historical_filings", con=engine, if_exists="append", index=False, dtype=MYSQL_SCHEMA)
            total_inserted += len(df)
            
            # If this was the absolute first insert and the table was literally just created by Pandas,
            # We must immediately add the Primary Key column BEFORE continuing the loop!
            # (Pandas to_sql bypasses auto_increment IDs entirely, so we force-inject it using ALTER TABLE)
            if not has_table:
                with engine.connect() as conn:
                    conn.execute(text("ALTER TABLE historical_filings ADD COLUMN id INT AUTO_INCREMENT PRIMARY KEY FIRST;"))
                    conn.commit()
                has_table = True # Toggle to True to immediately stop it from firing again
                print(f"    -> [Table Initialized] Successfully attached 'id' Primary Key to new table.")
                
        except Exception as e:
            print(f"\n[CRITICAL ERROR] Failed inserting to MySQL. Exception: {e}")
            
    if all_data_frames:
        consolidated_df = pd.concat(all_data_frames, ignore_index=True)
        export_file = "sanity_filings.csv" if SANITY_RUN else "master_filings.csv"
        export_path = os.path.join(alldata_dir, export_file)
        
        print(f"\nGenerating native copy in alldata directory...")
        consolidated_df.to_csv(export_path, index=False)
        print(f"✅ Flat-file copy synced locally to: {export_path}")

    print(f"✅ Executed MySQL pipeline. Total Records Broadcasted: {total_inserted}")

if __name__ == "__main__":
    compile_and_load()
