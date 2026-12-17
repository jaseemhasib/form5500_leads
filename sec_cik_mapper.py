import os
import requests
import time
from sqlalchemy import create_engine, text
from env_loader import load_local_env

load_local_env()

# SEC strict requirements mandate a declared User-Agent. 
# Format: "Company_Name (Email)"
USER_AGENT = "Form5500_Project (data@example.com)" 

ERROR_LOG = "failed_ciks.txt"

# Configure MySQL Connection Parameters
DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

def get_engine():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    return create_engine(connection_string)

def setup_db(engine):
    """Initializes the MySQL sec_company_map table."""
    with engine.begin() as conn:
        conn.execute(text('''
            CREATE TABLE IF NOT EXISTS sec_company_map (
                cik VARCHAR(50) PRIMARY KEY,
                ticker VARCHAR(50),
                title VARCHAR(255),
                irsNumber VARCHAR(50),
                sic VARCHAR(50),
                sicDescription VARCHAR(255)
            )
        '''))

def fetch_tickers(engine):
    """Hits the SEC company_tickers endpoint to populate base CIKs and Tickers."""
    print("Fetching active CIKs and Tickers from SEC...")
    url = "https://www.sec.gov/files/company_tickers.json"
    headers = {"User-Agent": USER_AGENT}
    
    try:
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        data = response.json()
        
        inserted = 0
        with engine.begin() as conn:
            for key, info in data.items():
                conn.execute(text('''
                    INSERT IGNORE INTO sec_company_map (cik, ticker, title)
                    VALUES (:cik, :ticker, :title)
                '''), {"cik": str(info['cik_str']), "ticker": info['ticker'], "title": info['title']})
                inserted += 1
                
        print(f"Successfully evaluated/loaded {inserted} basic CIK/Ticker bindings into MySQL.")
        
    except Exception as e:
        print(f"Failed to fetch initial company tickers: {e}")

def fetch_metadata(engine):
    """Iterates through CIKs, hits the Submission API, and grabs IRS/SIC data."""
    print("Beginning metadata extraction from SEC submissions API...")
    
    with engine.connect() as conn:
        result = conn.execute(text('SELECT cik FROM sec_company_map WHERE irsNumber IS NULL'))
        unprocessed_ciks = [row[0] for row in result]
    
    print(f"Found {len(unprocessed_ciks)} CIKs awaiting IRS/SIC processing.")
    
    headers = {"User-Agent": USER_AGENT}
    
    for cik in unprocessed_ciks:
        padded_cik = str(cik).zfill(10)
        url = f"https://data.sec.gov/submissions/CIK{padded_cik}.json"
        
        try:
            res = requests.get(url, headers=headers, timeout=10)
            res.raise_for_status()
            sub_data = res.json()
            
            irs_number = sub_data.get("irsNumber")
            sic = sub_data.get("sic")
            sic_desc = sub_data.get("sicDescription")
            
            if irs_number:
                irs_number = irs_number.replace("-", "") # Strip out hyphens for native matching
                
            with engine.begin() as conn:
                conn.execute(text('''
                    UPDATE sec_company_map
                    SET irsNumber = :irs, sic = :sic, sicDescription = :sicd
                    WHERE cik = :cik
                '''), {"irs": irs_number, "sic": sic, "sicd": sic_desc, "cik": cik})
            
            print(f"Processed: {padded_cik} | EIN: {irs_number} | SIC: {sic}")
            
        except requests.exceptions.RequestException as e:
            print(f"Network error on CIK {padded_cik}: {e}")
            with open(ERROR_LOG, "a") as f:
                f.write(f"{cik},Network_Error,{e}\n")
                
        except Exception as e:
            print(f"Parse error on CIK {padded_cik}: {e}")
            with open(ERROR_LOG, "a") as f:
                f.write(f"{cik},Parsing_Error,{e}\n")
                
        # SEC Limit: Max 10 requests per second.
        time.sleep(0.2)

def main():
    engine = get_engine()
    setup_db(engine)
    fetch_tickers(engine)
    fetch_metadata(engine)
    print("\nPipeline execution complete! SEC table synced natively into MySQL.")

if __name__ == "__main__":
    main()
