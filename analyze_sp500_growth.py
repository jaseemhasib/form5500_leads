import os
import pandas as pd
from sqlalchemy import create_engine, text
import numpy as np
import re
from thefuzz import fuzz, process
from env_loader import load_local_env

load_local_env()

# Config
DB_USER = os.getenv("FORM5500_DB_USER", "")
DB_PASS = os.getenv("FORM5500_DB_PASS", "")
DB_HOST = os.getenv("FORM5500_DB_HOST", "localhost")
DB_NAME = os.getenv("FORM5500_DB_NAME", "form5500")
INPUT_CSV = "sp500_0428.csv"
OUTPUT_CSV = "sp500_employee_growth.csv"

def normalize_company_name(name):
    """Sanitizes company names for highly accurate exact and fuzzy matching."""
    if pd.isna(name): return ""
    name = str(name).upper()
    # Remove punctuation
    name = re.sub(r'[^\w\s&]', '', name)
    # Replace & with AND
    name = name.replace('&', ' AND ')
    # Strip common corporate suffixes and words
    stop_words = r'\b(INC|LLC|CORP|CORPORATION|LTD|CO|COMPANY|LP|PLC|INCORPORATED|INTERNATIONAL|INTL|HOLDINGS|GROUP|THE)\b'
    name = re.sub(stop_words, '', name)
    # Strip extra whitespace
    return " ".join(name.split())

def custom_word_match_score(sp_name, db_name):
    """
    Calculates a match score based on exact word overlaps.
    Averages the Jaccard Similarity (intersection/union) and the 
    Subset Ratio (intersection / len(sp_name)) to safely handle 
    companies with extra words without being too permissive.
    """
    if not sp_name or not db_name: return 0.0
    
    words1 = set(sp_name.split())
    words2 = set(db_name.split())
    
    if not words1 or not words2: return 0.0
    
    intersection = words1.intersection(words2)
    union = words1.union(words2)
    
    jaccard_score = len(intersection) / len(union)
    subset_score = len(intersection) / len(words1)
    
    avg_score = ((jaccard_score + subset_score) / 2) * 100
    return avg_score

def fetch_and_pivot_historical(engine, eins):
    """Executes the core SQL aggregation and pivots chronological data."""
    if not eins:
        return pd.DataFrame()
        
    placeholders = ", ".join([f":ein_{i}" for i in range(len(eins))])
    query = f"""
        SELECT ein, plan_year, SUM(participants_eoy) as total_participants, SUM(assets) as total_assets
        FROM historical_filings
        WHERE ein IN ({placeholders})
          AND plan_year IS NOT NULL
          AND plan_codes LIKE '%2F%'
        GROUP BY ein, plan_year
        ORDER BY ein, plan_year ASC
    """
    params = {f"ein_{i}": str(ein) for i, ein in enumerate(eins)}
    
    with engine.connect() as conn:
        filings_df = pd.read_sql(text(query), conn, params=params)
        
    if filings_df.empty:
        return pd.DataFrame(), pd.DataFrame()
        
    part_df = filings_df.pivot(index='ein', columns='plan_year', values='total_participants')
    asset_df = filings_df.pivot(index='ein', columns='plan_year', values='total_assets')
    return part_df, asset_df

def calculate_growth_interleaved(part_df, asset_df):
    """Calculates YoY growth and interleaves chronological columns."""
    if part_df.empty:
        return pd.DataFrame()
        
    years = sorted(part_df.columns.tolist())
    final_cols = {}
    
    # Calculate Most_Recent_Emp_Count and Most_Recent_Assets by forward-filling timeline
    most_recent_emps = part_df.ffill(axis=1).iloc[:, -1]
    final_cols['Most_Recent_Emp_Count'] = most_recent_emps
    
    most_recent_assets = asset_df.ffill(axis=1).iloc[:, -1]
    valid_emps = most_recent_emps.replace(0, np.nan)
    final_cols['Avg_Asset_Per_Employee'] = most_recent_assets / valid_emps
    
    for i, yr in enumerate(years):
        emp_col_name = f"Emp_Count_{yr}"
        final_cols[emp_col_name] = part_df[yr]
        
        if i > 0:
            prev_yr = years[i-1]
            growth_col_name = f"YoY_Growth_{yr}_Pct"
            # Prevent zero division
            prev_vals = part_df[prev_yr].replace(0, np.nan)
            final_cols[growth_col_name] = ((part_df[yr] - prev_vals) / prev_vals) * 100
            
    interleaved_df = pd.DataFrame(final_cols)
    interleaved_df.index = interleaved_df.index.astype(str)
    return interleaved_df

def analyze_growth():
    try:
        print(f"Loading {INPUT_CSV}...")
        df = pd.read_csv(INPUT_CSV)
    except FileNotFoundError:
        print(f"ERROR: Could not find '{INPUT_CSV}'. Please ensure it is in the current directory.")
        return

    # Clean EINs
    df['EIN_Clean'] = df['EIN'].astype(str).str.replace('-', '', regex=False).str.strip()
    valid_eins = [str(e) for e in df['EIN_Clean'].tolist() if pd.notna(e) and str(e).strip() != 'nan' and str(e).strip().isdigit()]
    valid_eins = list(set(valid_eins))
    
    if not valid_eins:
        print("No valid EINs found in the dataset.")
        return

    print("=== PHASE 1: DIRECT EIN MATCHING ===")
    print(f"Connecting to database to query historical filings for {len(valid_eins)} companies...")
    engine = create_engine(f"mysql+mysqlconnector://{DB_USER}:{DB_PASS}@{DB_HOST}/{DB_NAME}")
    
    part_df_1, asset_df_1 = fetch_and_pivot_historical(engine, valid_eins)
    interleaved_df_1 = calculate_growth_interleaved(part_df_1, asset_df_1)
    
    # Merge Phase 1
    result_df = df.merge(interleaved_df_1, left_on='EIN_Clean', right_index=True, how='left')
    
    # Initialize Match_Type
    result_df['Match_Type'] = np.where(result_df['Most_Recent_Emp_Count'].notna(), 'E', None)
    
    print("\n=== PHASE 2: FUZZY NAME MATCHING ===")
    # Identify Unmatched
    unmatched_mask = result_df['Most_Recent_Emp_Count'].isna()
    unmatched_rows = result_df[unmatched_mask]
    
    if not unmatched_rows.empty:
        print(f"Attempting Fuzzy Match for {len(unmatched_rows)} unmatched companies...")
        
        with engine.connect() as conn:
            # Get a unique dictionary of all sponsors and their states
            print("  Fetching distinct sponsor database...")
            sponsors_df = pd.read_sql(text("SELECT DISTINCT ein, sponsor_name, state FROM historical_filings WHERE sponsor_name IS NOT NULL"), conn)
            
        sponsors_df['Norm_Sponsor'] = sponsors_df['sponsor_name'].apply(normalize_company_name)
        
        new_eins = {} # {S&P Company Name: matched EIN}
        
        for idx, sp_row in unmatched_rows.iterrows():
            sp_name = sp_row['Company']
            sp_state = str(sp_row['State_or_Country']).strip().upper()
            
            norm_sp_name = normalize_company_name(sp_name)
            if not norm_sp_name: continue
            
            # Attempt 1: Exact Normalized Match
            exact_match = sponsors_df[sponsors_df['Norm_Sponsor'] == norm_sp_name]
            if not exact_match.empty:
                # If multiple exact matches, prioritize the one with a matching state
                state_exact = exact_match[exact_match['state'] == sp_state]
                if not state_exact.empty:
                    match_row = state_exact.iloc[0]
                else:
                    match_row = exact_match.iloc[0]
                    
                new_eins[sp_name] = match_row['ein']
                print(f"  [EXACT] '{sp_name}' -> matched -> '{match_row['sponsor_name']}'")
                continue
                
            # Attempt 2: Custom Word Overlap Match
            best_score = 0
            best_match_row = None
            
            for _, row in sponsors_df.iterrows():
                db_norm = row['Norm_Sponsor']
                db_state = str(row['state']).strip().upper()
                
                score = custom_word_match_score(norm_sp_name, db_norm)
                
                # Apply State Bonus if it's a 2-letter US state and it matches
                if len(sp_state) == 2 and sp_state == db_state:
                    score += 15.0  # State match confidently boosts score
                    
                if score > best_score:
                    best_score = score
                    best_match_row = row
                    
            # Set a strict threshold of 75% for this custom word-overlap logic
            if best_score >= 75.0 and best_match_row is not None:
                new_eins[sp_name] = best_match_row['ein']
                print(f"  [CUSTOM {best_score:.1f}%] '{sp_name}' -> matched -> '{best_match_row['sponsor_name']}'")
            else:
                if best_match_row is not None:
                    print(f"  [FAILED] '{sp_name}' top match was '{best_match_row['sponsor_name']}' at {best_score:.1f}%.")
                else:
                    print(f"  [FAILED] Could not confidently match '{sp_name}'.")
                
        if new_eins:
            print("\nRe-Aggregating newly discovered EINs...")
            phase_2_eins = list(set(new_eins.values()))
            part_df_2, asset_df_2 = fetch_and_pivot_historical(engine, phase_2_eins)
            interleaved_df_2 = calculate_growth_interleaved(part_df_2, asset_df_2)
            
            if not interleaved_df_2.empty:
                # Patch into result_df
                for sp_name, matched_ein in new_eins.items():
                    matched_ein_str = str(matched_ein)
                    if matched_ein_str in interleaved_df_2.index:
                        idx = result_df[result_df['Company'] == sp_name].index[0]
                        
                        # Overwrite columns with new data
                        for col in interleaved_df_2.columns:
                            result_df.at[idx, col] = interleaved_df_2.at[matched_ein_str, col]
                        
                        # Mark this as a Name (Fuzzy/Exact Name) Match
                        result_df.at[idx, 'Match_Type'] = 'N'
                        
                        # Optionally save the matched EIN back to the output
                        result_df.at[idx, 'EIN_Clean'] = matched_ein_str
                        
    # Clean up output
    result_df.drop(columns=['EIN_Clean', 'EDGAR_URL'], inplace=True, errors='ignore')
    
    # Reorder columns to put Match_Type directly after EIN
    cols = result_df.columns.tolist()
    if 'Match_Type' in cols and 'EIN' in cols:
        cols.remove('Match_Type')
        ein_idx = cols.index('EIN')
        cols.insert(ein_idx + 1, 'Match_Type')
        result_df = result_df[cols]
    
    # Round percentages to 2 decimal places safely
    for col in result_df.columns:
        if 'YoY_Growth' in col:
            # Some NaN might exist so we use pd.to_numeric then round
            result_df[col] = pd.to_numeric(result_df[col], errors='coerce').round(2)
            
    print(f"\nExporting final patched matrix to {OUTPUT_CSV}...")
    result_df.to_csv(OUTPUT_CSV, index=False)
    print("Done! Analysis successfully written.")

if __name__ == "__main__":
    analyze_growth()
