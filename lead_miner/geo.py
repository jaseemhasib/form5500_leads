import csv
import math
import os
from functools import lru_cache
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - exercised only in unprepared envs
    yaml = None

from sqlalchemy import inspect, text


PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_MSA_CENTERS_PATH = PACKAGE_DIR / "data" / "geo_msa_centers.yml"
DEFAULT_ZIP_CENTROIDS_PATH = PACKAGE_DIR.parent / "data" / "geo_zip_centroids.csv"


def normalize_zip(value):
    if value in (None, ""):
        return ""
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    return digits[:5].zfill(5) if digits else ""


def normalize_place_key(value):
    return " ".join(str(value or "").strip().lower().replace("-", " ").split())


def haversine_miles(lat1, lon1, lat2, lon2):
    radius = 3958.7613
    phi1 = math.radians(float(lat1))
    phi2 = math.radians(float(lat2))
    delta_phi = math.radians(float(lat2) - float(lat1))
    delta_lambda = math.radians(float(lon2) - float(lon1))
    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * radius * math.atan2(math.sqrt(a), math.sqrt(1 - a))


@lru_cache(maxsize=4)
def load_msa_centers(path=None):
    if yaml is None:
        raise RuntimeError("PyYAML is required for MSA center configuration.")
    centers_path = Path(path or DEFAULT_MSA_CENTERS_PATH)
    with open(centers_path, "r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}

    centers = {}
    for item in payload.get("centers", []):
        names = [item.get("name"), *(item.get("aliases") or [])]
        for name in names:
            key = normalize_place_key(name)
            if key:
                centers[key] = item
    return centers


def resolve_msa_center(name, path=None):
    centers = load_msa_centers(path)
    key = normalize_place_key(name)
    center = centers.get(key)
    if not center:
        available = sorted({value["name"] for value in centers.values() if value.get("name")})
        sample = ", ".join(available[:12])
        raise ValueError(f"Unknown MSA/city center '{name}'. Known centers include: {sample}")
    return {
        "name": center["name"],
        "lat": float(center["lat"]),
        "lon": float(center["lon"]),
        "default_radius_miles": center.get("default_radius_miles"),
        "states": tuple(str(state).upper() for state in center.get("states", []) if state),
    }


def geo_zip_table_available(engine):
    inspector = inspect(engine)
    if not inspector.has_table("geo_zip_centroids"):
        return False
    columns = {column["name"] for column in inspector.get_columns("geo_zip_centroids")}
    return {"zip", "lat", "lon"}.issubset(columns)


def load_zip_centroids_from_csv(path=None):
    csv_path = Path(path or DEFAULT_ZIP_CENTROIDS_PATH)
    if not csv_path.exists():
        raise FileNotFoundError(
            "Radius filtering needs ZIP centroid data. Load a geo_zip_centroids table "
            f"or provide a CSV with zip, lat, lon columns at {csv_path}."
        )

    centroids = {}
    with open(csv_path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        lower_names = {name.lower(): name for name in reader.fieldnames or []}
        zip_key = lower_names.get("zip") or lower_names.get("zipcode") or lower_names.get("zip_code")
        lat_key = lower_names.get("lat") or lower_names.get("latitude")
        lon_key = lower_names.get("lon") or lower_names.get("lng") or lower_names.get("longitude")
        if not all([zip_key, lat_key, lon_key]):
            raise ValueError("ZIP centroid CSV must include zip, lat, and lon columns.")

        for row in reader:
            zip_code = normalize_zip(row.get(zip_key))
            if not zip_code:
                continue
            try:
                centroids[zip_code] = (float(row[lat_key]), float(row[lon_key]))
            except (TypeError, ValueError):
                continue
    return centroids


def filter_rows_by_zip_radius(rows, center, radius_miles, csv_path=None):
    centroids = load_zip_centroids_from_csv(csv_path)
    filtered = []
    for row in rows:
        zip_code = normalize_zip(row.get("zip"))
        coords = centroids.get(zip_code)
        if not coords:
            continue
        distance = haversine_miles(center["lat"], center["lon"], coords[0], coords[1])
        if distance <= float(radius_miles):
            row["distance_miles"] = round(distance, 2)
            filtered.append(row)
    filtered.sort(key=lambda value: (value.get("distance_miles", 999999), -(value.get("plan_assets_per_employee") or 0)))
    return filtered


def load_geo_zip_centroids(engine, csv_path, replace=False):
    rows = []
    with open(csv_path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        lower_names = {name.lower(): name for name in reader.fieldnames or []}
        zip_key = lower_names.get("zip") or lower_names.get("zipcode") or lower_names.get("zip_code")
        lat_key = lower_names.get("lat") or lower_names.get("latitude")
        lon_key = lower_names.get("lon") or lower_names.get("lng") or lower_names.get("longitude")
        city_key = lower_names.get("city")
        state_key = lower_names.get("state")
        if not all([zip_key, lat_key, lon_key]):
            raise ValueError("ZIP centroid CSV must include zip, lat, and lon columns.")

        for row in reader:
            zip_code = normalize_zip(row.get(zip_key))
            if not zip_code:
                continue
            try:
                rows.append(
                    {
                        "zip": zip_code,
                        "lat": float(row[lat_key]),
                        "lon": float(row[lon_key]),
                        "city": row.get(city_key) if city_key else None,
                        "state": str(row.get(state_key) or "").upper() if state_key else None,
                    }
                )
            except (TypeError, ValueError):
                continue

    ddl = """
        CREATE TABLE IF NOT EXISTS geo_zip_centroids (
            zip VARCHAR(10) PRIMARY KEY,
            lat DECIMAL(10, 6) NOT NULL,
            lon DECIMAL(10, 6) NOT NULL,
            city VARCHAR(120),
            state VARCHAR(20),
            INDEX idx_geo_zip_centroids_state_city (state, city)
        )
    """
    with engine.begin() as conn:
        if replace:
            conn.execute(text("DROP TABLE IF EXISTS geo_zip_centroids"))
        conn.execute(text(ddl))
        if rows:
            conn.execute(
                text(
                    """
                    INSERT INTO geo_zip_centroids (zip, lat, lon, city, state)
                    VALUES (:zip, :lat, :lon, :city, :state)
                    ON DUPLICATE KEY UPDATE
                        lat = VALUES(lat),
                        lon = VALUES(lon),
                        city = VALUES(city),
                        state = VALUES(state)
                    """
                ),
                rows,
            )
    return len(rows)


def default_zip_centroids_path_exists():
    return os.path.exists(DEFAULT_ZIP_CENTROIDS_PATH)
