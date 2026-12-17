import os
from dataclasses import dataclass

from env_loader import load_local_env


load_local_env()


@dataclass(frozen=True)
class Settings:
    db_user: str = os.getenv("FORM5500_DB_USER", "")
    db_pass: str = os.getenv("FORM5500_DB_PASS", "")
    db_host: str = os.getenv("FORM5500_DB_HOST", "localhost")
    db_name: str = os.getenv("FORM5500_DB_NAME", "form5500")
    serpapi_key: str = os.getenv("SERPAPI_KEY", "")
    serpapi_bulk_enabled: bool = os.getenv("SERPAPI_BULK_ENABLED", "1") != "0"
    serpapi_max_calls: int = int(os.getenv("SERPAPI_MAX_CALLS", "100"))
    serpapi_max_calls_per_company: int = int(os.getenv("SERPAPI_MAX_CALLS_PER_COMPANY", "2"))
    serpapi_num_results: int = int(os.getenv("SERPAPI_NUM_RESULTS", "100"))
    website_verify_max_candidates: int = int(os.getenv("WEBSITE_VERIFY_MAX_CANDIDATES", "5"))
    enrich_workers: int = int(os.getenv("LEAD_MINER_ENRICH_WORKERS", "1"))
    linkedin_people_fill_missing_enabled: bool = os.getenv("LINKEDIN_PEOPLE_FILL_MISSING_ENABLED", "1") != "0"
    linkedin_people_fill_missing_max_queries: int = int(os.getenv("LINKEDIN_PEOPLE_FILL_MISSING_MAX_QUERIES", "1"))
    linkedin_profile_bridge_enabled: bool = os.getenv("LINKEDIN_PROFILE_BRIDGE_ENABLED", "0") == "1"
    linkedin_profile_bridge_max_profiles: int = int(os.getenv("LINKEDIN_PROFILE_BRIDGE_MAX_PROFILES", "3"))
    cache_path: str = os.getenv("LEAD_MINER_CACHE_PATH", "output/serpapi_cache.json")
    output_dir: str = os.getenv("LEAD_MINER_OUTPUT_DIR", "output/runs")

    @property
    def mysql_url(self):
        return f"mysql+mysqlconnector://{self.db_user}:{self.db_pass}@{self.db_host}/{self.db_name}"


settings = Settings()
