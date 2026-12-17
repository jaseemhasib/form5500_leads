import json
import os


DEFAULT_SERPAPI_ACCOUNTS_PATH = ".serpapi_accounts.json"


def load_local_env(path=".env"):
    if not os.path.exists(path):
        return

    with open(path, "r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value

    load_serpapi_account()


def load_serpapi_account():
    account_name = os.getenv("SERPAPI_ACCOUNT_NAME", "").strip()
    if not account_name:
        return

    accounts_path = os.getenv("SERPAPI_ACCOUNTS_PATH", DEFAULT_SERPAPI_ACCOUNTS_PATH)
    if not os.path.exists(accounts_path):
        return

    with open(accounts_path, "r", encoding="utf-8") as handle:
        accounts = json.load(handle)

    account = accounts.get(account_name)
    if isinstance(account, dict):
        api_key = account.get("api_key", "")
    else:
        api_key = account or ""

    if api_key:
        os.environ["SERPAPI_KEY"] = api_key
