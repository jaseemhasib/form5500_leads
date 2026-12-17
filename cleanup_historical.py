import os
from sqlalchemy import create_engine, text
from env_loader import load_local_env

load_local_env()

# Configure your MySQL Connection Parameters
DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")

def run_cleanup():
    connection_string = f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}"
    engine = create_engine(connection_string)

    print("\n--- Running Post-Process Deduplication Cleanup ---")
    print("Extracting max employees per EIN/Plan Year into 'historical_filings_clean'...")

    try:
        with engine.begin() as conn:
            # 0. Drop the clean table if it exists to allow re-runs
            conn.execute(text("DROP TABLE IF EXISTS historical_filings_clean;"))

            # 1. Create the clean table via Window Function row number ranking
            sql_create = """
            CREATE TABLE historical_filings_clean AS
            SELECT * FROM (
                SELECT *,
                       ROW_NUMBER() OVER(
                           PARTITION BY ein, pn, plan_year 
                           ORDER BY date_received DESC, participants DESC
                       ) as rn
                FROM historical_filings
            ) as ranked
            WHERE rn = 1;
            """
            conn.execute(text(sql_create))

            # 2. Drop the functional row number sorting column
            conn.execute(text("ALTER TABLE historical_filings_clean DROP COLUMN rn;"))

            # 3. Modify the ID to act natively as a primary key again
            conn.execute(text("ALTER TABLE historical_filings_clean MODIFY COLUMN id INT PRIMARY KEY;"))

        print("✅ Cleanup successful! Clean duplicates safely moved to `historical_filings_clean`.")
        
    except Exception as e:
        print(f"Error during post-process cleanup: {e}")

if __name__ == "__main__":
    run_cleanup()
