import os
import urllib.request
import zipfile
import ssl

YEARS = [2019, 2020, 2021, 2022, 2023, 2024]
# Sometimes the DOL capitalizes Latest and sometimes they don't, depending on the year!
CASES = ["Latest", "latest"]

def download_and_extract(url, zip_name):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, context=ctx) as response:
            with open(zip_name, 'wb') as f:
                f.write(response.read())
        print(f"Downloaded: {zip_name}")
        
        # Extract
        with zipfile.ZipFile(zip_name, 'r') as zip_ref:
            zip_ref.extractall()
        print(f"Extracted: {zip_name}")
        os.remove(zip_name)
        return True
    except Exception as e:
        print(f"Failed {url} - {str(e)}")
        return False

def main():
    os.chdir("alldata")
    for year in YEARS:
        # Try Schedule D
        for case in CASES:
            # Note: For some older years, They just used F_SCH_D instead of F_SCH_D_PART1
            url1 = f"https://askebsa.dol.gov/FOIA%20Files/{year}/Latest/F_SCH_D_PART1_{year}_{case}.zip"
            if download_and_extract(url1, f"F_SCH_D_PART1_{year}.zip"):
                break
            # Fallback for years that didn't have partition
            url2 = f"https://askebsa.dol.gov/FOIA%20Files/{year}/Latest/F_SCH_D_{year}_{case}.zip"
            if download_and_extract(url2, f"F_SCH_D_{year}.zip"):
                break
                
        # Try Schedule H
        for case in CASES:
            url_h = f"https://askebsa.dol.gov/FOIA%20Files/{year}/Latest/F_SCH_H_{year}_{case}.zip"
            if download_and_extract(url_h, f"F_SCH_H_{year}.zip"):
                break

if __name__ == "__main__":
    main()
