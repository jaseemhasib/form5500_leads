import pandas as pd
from sqlalchemy import create_engine
import os
from env_loader import load_local_env

load_local_env()

# Configure your MySQL Connection Parameters
DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

def extract_to_excel():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    engine = create_engine(connection_string)

    # ---------------------------------------------------------
    # WRITE YOUR SQL QUERY HERE
    # We highly recommend using LIMIT if pulling raw rows to avoid
    # completely freezing Microsoft Excel. 
    # Or, use aggregates (GROUP BY) for broad statistical extractions.
    # ---------------------------------------------------------
    query = """
    SELECT plan_year, plan_name, participants_eoy, assets
    FROM historical_filings
    WHERE participants_eoy IS NOT NULL 
      AND participants_eoy != 'None' 
      AND participants_eoy != ''
    ORDER BY CAST(participants_eoy AS UNSIGNED) DESC
    LIMIT 20000;
    """

    print("Executing query against MySQL Database... (This may take a moment for large datasets)")
    
    try:
        # Read the SQL query output directly into a Pandas DataFrame
        results_df = pd.read_sql(query, con=engine)
        
        output_file = "analysis_extract.xlsx"
        
        print(f"Data retrieved! {len(results_df)} rows found. Writing to native Microsoft Excel format...")
        
        # We drop the index to keep the Excel sheet clean
        results_df.to_excel(output_file, index=False)
        
        print(f"✅ SUCCESS! Data safely exported to: {os.path.abspath(output_file)}")
        
    except Exception as e:
        print(f"An error occurred while extracting: {e}")

if __name__ == "__main__":
    extract_to_excel()
