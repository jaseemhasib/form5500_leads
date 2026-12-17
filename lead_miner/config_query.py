import csv
import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text

try:
    import yaml
except ImportError:  # pragma: no cover - exercised only in unprepared envs
    yaml = None

from .db import columns_for_table, get_engine, table_exists
from .filtering import naics_condition, normalize_company_name, source_table
from .geo import (
    filter_rows_by_zip_radius,
    geo_zip_table_available,
    resolve_msa_center,
)


DEFAULT_COMPANY_COLUMNS = [
    {"source": "sponsor_name", "label": "company_name"},
    {"source": "website_url", "label": "website"},
    {"source": "address_full", "label": "address"},
    {"source": "city", "label": "city"},
    {"source": "state", "label": "state"},
    {"source": "zip", "label": "zip"},
    {"source": "company_plan_assets", "label": "assets"},
    {"source": "employee_proxy_count", "label": "employees"},
    {"source": "plan_assets_per_employee", "label": "avg_assets_per_employee"},
    {"source": "naics_code", "label": "naics_code"},
    {"source": "naics_title", "label": "naics_title"},
]


ALLOWED_COMPANY_FIELDS = {
    "run_id",
    "ein",
    "sponsor_name",
    "normalized_company_name",
    "plan_year",
    "state",
    "city",
    "zip",
    "address",
    "address_full",
    "naics_code",
    "naics_title",
    "employee_proxy_count",
    "employee_proxy_source",
    "company_plan_assets",
    "plan_assets_per_employee",
    "plan_assets_per_employee_method",
    "source_ack_ids",
    "source_plan_names",
    "source_links",
    "website_url",
    "website_confidence",
    "candidate_website_url",
    "official_website_status",
    "linkedin_company_url",
    "linkedin_company_confidence",
    "linkedin_company_source",
    "linkedin_company_review_status",
    "linkedin_company_url_manual",
    "linkedin_people_search_url",
    "linkedin_people_confidence",
    "generic_emails",
    "phones",
    "serpapi_calls_used",
    "enrichment_status",
    "distance_miles",
}


CONTACT_FIELDS = [
    "ein",
    "sponsor_name",
    "candidate_id",
    "contact_id",
    "person_name",
    "title",
    "seniority_bucket",
    "function_bucket",
    "role_type",
    "role_type_manual",
    "linkedin_profile_url",
    "email",
    "phone",
    "contact_source_url",
    "confidence",
    "is_decision_maker",
    "source_snippet",
]


@dataclass
class QueryConfig:
    path: str
    run_id: str
    filters: dict
    output: dict


def require_yaml():
    if yaml is None:
        raise RuntimeError("PyYAML is required. Install it with: python -m pip install PyYAML")


def load_query_config(path):
    require_yaml()
    with open(path, "r", encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or {}
    if not isinstance(payload, dict):
        raise ValueError("Config root must be a YAML mapping.")

    run_id = str(payload.get("run_id") or Path(path).stem).strip()
    if not run_id:
        raise ValueError("Config must provide a non-empty run_id or filename.")

    filters = payload.get("filters") or {}
    output = payload.get("output") or {}
    if not isinstance(filters, dict):
        raise ValueError("filters must be a mapping.")
    if not isinstance(output, dict):
        raise ValueError("output must be a mapping.")

    validate_filters(filters)
    validate_output(output)
    return QueryConfig(path=path, run_id=run_id, filters=filters, output=output)


def as_list(value):
    if value in (None, ""):
        return []
    if isinstance(value, (list, tuple, set)):
        raw_values = value
    else:
        raw_values = [value]
    items = []
    for raw in raw_values:
        for part in str(raw).split(","):
            part = part.strip()
            if part:
                items.append(part)
    return items


def int_or_none(value, field):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer.") from exc


def float_or_none(value, field):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be numeric.") from exc


def validate_filters(filters):
    allowed = {
        "latest_year",
        "plan_year",
        "location",
        "state",
        "states",
        "city",
        "naics",
        "emp_min",
        "emp_max",
        "min_employees",
        "max_employees",
        "assets_min",
        "min_plan_assets",
        "assets_per_employee_min",
        "min_plan_assets_per_employee",
        "limit",
        "random",
        "geo_zip_centroids",
    }
    unknown = sorted(set(filters) - allowed)
    if unknown:
        raise ValueError(f"Unknown filter key(s): {', '.join(unknown)}")

    location = filters.get("location") or {}
    if location and not isinstance(location, dict):
        raise ValueError("filters.location must be a mapping.")
    allowed_location = {"state", "states", "city", "msa", "radius_miles", "geo_zip_centroids", "msa_centers"}
    unknown_location = sorted(set(location) - allowed_location)
    if unknown_location:
        raise ValueError(f"Unknown filters.location key(s): {', '.join(unknown_location)}")

    int_or_none(filters.get("plan_year"), "plan_year")
    int_or_none(filters.get("emp_min", filters.get("min_employees")), "emp_min")
    int_or_none(filters.get("emp_max", filters.get("max_employees")), "emp_max")
    int_or_none(filters.get("limit"), "limit")
    float_or_none(filters.get("assets_min", filters.get("min_plan_assets")), "assets_min")
    float_or_none(
        filters.get("assets_per_employee_min", filters.get("min_plan_assets_per_employee")),
        "assets_per_employee_min",
    )
    float_or_none(location.get("radius_miles"), "location.radius_miles")


def validate_output(output):
    allowed = {"directory", "companies_file", "contacts_file", "include_contacts", "columns"}
    unknown = sorted(set(output) - allowed)
    if unknown:
        raise ValueError(f"Unknown output key(s): {', '.join(unknown)}")
    columns = output.get("columns", DEFAULT_COMPANY_COLUMNS)
    if not isinstance(columns, list):
        raise ValueError("output.columns must be a list.")
    for column in columns:
        if not isinstance(column, dict):
            raise ValueError("Each output column must be a mapping with source and optional label.")
        source = column.get("source")
        if source not in ALLOWED_COMPANY_FIELDS:
            raise ValueError(f"Unsupported output column source '{source}'.")


def states_from_filters(filters):
    location = filters.get("location") or {}
    states = []
    states.extend(as_list(filters.get("state")))
    states.extend(as_list(filters.get("states")))
    states.extend(as_list(location.get("state")))
    states.extend(as_list(location.get("states")))
    return tuple(dict.fromkeys(state.upper() for state in states if state))


def build_address_full(row):
    state_zip = " ".join(str(part).strip() for part in (row.get("state"), row.get("zip")) if part not in (None, ""))
    city_state_zip = ", ".join(part for part in [row.get("city"), state_zip] if part)
    return ", ".join(part for part in [row.get("address"), city_state_zip] if part)


def naics_title_expression(engine):
    columns = columns_for_table(engine, "naics_codes")
    if "naics_title" in columns:
        return "MAX(nc.naics_title)"
    if "activity_name" in columns:
        return "MAX(nc.activity_name)"
    return "NULL"


def build_company_query(engine, config, use_geo_table=False, center=None, radius_miles=None, limit_override=None):
    filters = config.filters
    location = filters.get("location") or {}
    src = source_table(engine)
    title_expr = naics_title_expression(engine)
    params = {"run_id": config.run_id}

    where = [
        "hf.ein IS NOT NULL",
        "hf.ein != ''",
        "UPPER(hf.sponsor_name) NOT REGEXP 'BOARD OF TRUSTEES|401K|401 K|RETIREMENT|PENSION|PLAN$|BENEFIT PLAN|SAVINGS PLAN'",
        "hf.participants_eoy IS NOT NULL",
        "hf.participants_eoy > 0",
        "h.net_assets_eoy_amt IS NOT NULL",
        "h.net_assets_eoy_amt > 0",
    ]

    plan_year = int_or_none(filters.get("plan_year"), "plan_year")
    latest_year = filters.get("latest_year", plan_year is None)
    latest_join = ""
    if plan_year is not None:
        where.append("hf.plan_year = :plan_year")
        params["plan_year"] = plan_year
    elif latest_year:
        latest_join = f"""
            JOIN (
                SELECT ein, MAX(plan_year) AS latest_plan_year
                FROM {src}
                WHERE ein IS NOT NULL AND ein != '' AND plan_year IS NOT NULL
                GROUP BY ein
            ) latest_hf
              ON latest_hf.ein = hf.ein
             AND latest_hf.latest_plan_year = hf.plan_year
        """

    states = states_from_filters(filters)
    if center and center.get("states") and not states:
        states = center["states"]
    if states:
        placeholders = []
        for index, state in enumerate(states):
            key = f"state_{index}"
            params[key] = state.upper()
            placeholders.append(f":{key}")
        where.append(f"UPPER(hf.state) IN ({', '.join(placeholders)})")

    city = location.get("city", filters.get("city"))
    if city:
        params["city"] = str(city).upper()
        where.append("UPPER(hf.city) = :city")

    naics_sql = naics_condition(as_list(filters.get("naics")), params)
    if naics_sql:
        where.append(naics_sql[5:])

    having = []
    emp_min = int_or_none(filters.get("emp_min", filters.get("min_employees")), "emp_min")
    emp_max = int_or_none(filters.get("emp_max", filters.get("max_employees")), "emp_max")
    assets_min = float_or_none(filters.get("assets_min", filters.get("min_plan_assets")), "assets_min")
    assets_per_employee_min = float_or_none(
        filters.get("assets_per_employee_min", filters.get("min_plan_assets_per_employee")),
        "assets_per_employee_min",
    )
    if emp_min is not None:
        having.append("employee_proxy_count >= :emp_min")
        params["emp_min"] = emp_min
    if emp_max is not None:
        having.append("employee_proxy_count <= :emp_max")
        params["emp_max"] = emp_max
    if assets_min is not None:
        having.append("company_plan_assets >= :assets_min")
        params["assets_min"] = assets_min
    if assets_per_employee_min is not None:
        having.append("plan_assets_per_employee >= :assets_per_employee_min")
        params["assets_per_employee_min"] = assets_per_employee_min

    geo_select = ""
    geo_join = ""
    if use_geo_table:
        geo_select = """,
            ROUND(MIN(
                2 * 3958.7613 * ASIN(
                    SQRT(
                        POWER(SIN((RADIANS(gz.lat) - RADIANS(:center_lat)) / 2), 2)
                        + COS(RADIANS(:center_lat))
                        * COS(RADIANS(gz.lat))
                        * POWER(SIN((RADIANS(gz.lon) - RADIANS(:center_lon)) / 2), 2)
                    )
                )
            ), 2) AS distance_miles"""
        geo_join = "JOIN geo_zip_centroids gz ON gz.zip = LEFT(REGEXP_REPLACE(hf.zip, '[^0-9]', ''), 5)"
        having.append("distance_miles <= :radius_miles")
        params["center_lat"] = center["lat"]
        params["center_lon"] = center["lon"]
        params["radius_miles"] = radius_miles

    limit = limit_override or int_or_none(filters.get("limit"), "limit") or 500
    params["limit"] = limit
    order_sql = "RAND()" if filters.get("random") else ("distance_miles ASC, plan_assets_per_employee DESC" if use_geo_table else "plan_assets_per_employee DESC")

    query = f"""
        SELECT
            hf.ein,
            MAX(hf.sponsor_name) AS sponsor_name,
            MAX(hf.plan_year) AS plan_year,
            MAX(hf.state) AS state,
            MAX(hf.city) AS city,
            MAX(hf.zip) AS zip,
            MAX(hf.address) AS address,
            MAX(bf.naics_code) AS naics_code,
            {title_expr} AS naics_title,
            SUM(COALESCE(hf.participants_eoy, 0)) AS employee_proxy_count,
            'Form 5500 participants_eoy' AS employee_proxy_source,
            SUM(COALESCE(h.net_assets_eoy_amt, 0)) AS company_plan_assets,
            SUM(COALESCE(h.net_assets_eoy_amt, 0)) / NULLIF(SUM(COALESCE(hf.participants_eoy, 0)), 0) AS plan_assets_per_employee,
            'SUM(schedule_h.net_assets_eoy_amt) / SUM(historical_filings.participants_eoy)' AS plan_assets_per_employee_method,
            GROUP_CONCAT(DISTINCT hf.ack_id ORDER BY hf.ack_id SEPARATOR ',') AS source_ack_ids,
            GROUP_CONCAT(DISTINCT hf.plan_name ORDER BY hf.plan_name SEPARATOR ' | ') AS source_plan_names,
            GROUP_CONCAT(DISTINCT hf.link ORDER BY hf.link SEPARATOR ' | ') AS source_links
            {geo_select}
        FROM {src} hf
        {latest_join}
        JOIN schedule_h h ON h.ack_id = hf.ack_id
        LEFT JOIN base_filings bf ON bf.ack_id = hf.ack_id
        LEFT JOIN naics_codes nc ON nc.naics_code = bf.naics_code
        {geo_join}
        WHERE {" AND ".join(where)}
        GROUP BY hf.ein
        {"HAVING " + " AND ".join(having) if having else ""}
        ORDER BY {order_sql}
        LIMIT :limit
    """
    return query, params


def load_company_rows(config, engine):
    location = config.filters.get("location") or {}
    center = None
    radius_miles = None
    use_geo_table = False
    radius_requested = bool(location.get("msa") or location.get("radius_miles"))
    if radius_requested:
        if not location.get("msa"):
            raise ValueError("Radius filtering requires filters.location.msa.")
        center = resolve_msa_center(location["msa"], location.get("msa_centers"))
        radius_miles = float_or_none(location.get("radius_miles"), "location.radius_miles")
        radius_miles = radius_miles or center.get("default_radius_miles") or 50
        use_geo_table = geo_zip_table_available(engine)

    final_limit = int_or_none(config.filters.get("limit"), "limit") or 500
    limit_override = None
    if radius_requested and not use_geo_table:
        limit_override = max(final_limit * 20, 5000)
    query, params = build_company_query(
        engine,
        config,
        use_geo_table=use_geo_table,
        center=center,
        radius_miles=radius_miles,
        limit_override=limit_override,
    )
    with engine.connect() as conn:
        rows = [dict(row._mapping) for row in conn.execute(text(query), params)]

    if radius_requested and not use_geo_table:
        rows = filter_rows_by_zip_radius(
            rows,
            center,
            radius_miles,
            csv_path=location.get("geo_zip_centroids") or config.filters.get("geo_zip_centroids"),
        )
        rows = rows[:final_limit]

    for row in rows:
        row["run_id"] = config.run_id
        row["normalized_company_name"] = normalize_company_name(row.get("sponsor_name"))
        row["address_full"] = build_address_full(row)
    return rows


def load_existing_enrichment(engine, eins):
    if not eins or not table_exists(engine, "company_candidates") or not table_exists(engine, "company_enrichment"):
        return {}

    params = {}
    placeholders = []
    for index, ein in enumerate(eins):
        key = f"ein_{index}"
        params[key] = ein
        placeholders.append(f":{key}")

    query = text(
        f"""
        SELECT
            cc.ein,
            ce.website_url,
            ce.website_confidence,
            ce.candidate_website_url,
            ce.official_website_status,
            ce.linkedin_company_url,
            ce.linkedin_company_confidence,
            ce.linkedin_company_source,
            ce.linkedin_company_review_status,
            ce.linkedin_company_url_manual,
            ce.linkedin_people_search_url,
            ce.linkedin_people_confidence,
            ce.generic_emails,
            ce.phones,
            ce.serpapi_calls_used,
            ce.status AS enrichment_status
        FROM company_candidates cc
        JOIN company_enrichment ce ON ce.candidate_id = cc.candidate_id
        WHERE cc.ein IN ({", ".join(placeholders)})
        ORDER BY
            CASE WHEN ce.website_url IS NOT NULL AND ce.website_url != '' THEN 0 ELSE 1 END,
            ce.website_confidence DESC,
            ce.enrichment_id DESC
        """
    )
    selected = {}
    with engine.connect() as conn:
        for row in conn.execute(query, params):
            item = dict(row._mapping)
            selected.setdefault(str(item["ein"]), item)
    return selected


def merge_enrichment(rows, enrichment_by_ein):
    for row in rows:
        enrichment = enrichment_by_ein.get(str(row.get("ein")), {})
        for field in ALLOWED_COMPANY_FIELDS:
            if field not in row and field in enrichment:
                row[field] = enrichment[field]
    return rows


def load_existing_contacts(engine, company_rows):
    if not company_rows or not table_exists(engine, "company_candidates") or not table_exists(engine, "executive_contacts"):
        return []

    company_by_ein = {str(row["ein"]): row for row in company_rows if row.get("ein")}
    params = {}
    placeholders = []
    for index, ein in enumerate(company_by_ein):
        key = f"ein_{index}"
        params[key] = ein
        placeholders.append(f":{key}")

    query = text(
        f"""
        SELECT
            cc.ein,
            cc.sponsor_name,
            ec.candidate_id,
            ec.contact_id,
            ec.person_name,
            ec.title,
            ec.seniority_bucket,
            ec.function_bucket,
            ec.role_type,
            ec.role_type_manual,
            ec.linkedin_profile_url,
            ec.email,
            ec.phone,
            ec.contact_source_url,
            ec.confidence,
            ec.is_decision_maker,
            ec.source_snippet
        FROM company_candidates cc
        JOIN executive_contacts ec ON ec.candidate_id = cc.candidate_id
        WHERE cc.ein IN ({", ".join(placeholders)})
          AND ec.is_decision_maker = 1
        ORDER BY cc.ein, ec.confidence DESC, ec.contact_id DESC
        """
    )
    seen = set()
    contacts = []
    with engine.connect() as conn:
        for row in conn.execute(query, params):
            contact = dict(row._mapping)
            company = company_by_ein.get(str(contact.get("ein")), {})
            contact["sponsor_name"] = company.get("sponsor_name") or contact.get("sponsor_name")
            dedupe_key = (
                str(contact.get("ein") or ""),
                str(contact.get("linkedin_profile_url") or "").lower(),
                str(contact.get("person_name") or "").strip().lower(),
                str(contact.get("title") or "").strip().lower(),
            )
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            contacts.append(contact)
    return contacts


def company_output_columns(output):
    columns = output.get("columns") or DEFAULT_COMPANY_COLUMNS
    return [(column["source"], column.get("label") or column["source"]) for column in columns]


def write_companies_csv(rows, path, columns):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    labels = [label for _, label in columns]
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=labels)
        writer.writeheader()
        for row in rows:
            writer.writerow({label: row.get(source, "") for source, label in columns})


def write_contacts_csv(contacts, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CONTACT_FIELDS)
        writer.writeheader()
        for contact in contacts:
            writer.writerow({field: contact.get(field, "") for field in CONTACT_FIELDS})


def run_query_config(config_path, engine=None):
    engine = engine or get_engine()
    config = load_query_config(config_path)
    company_rows = load_company_rows(config, engine)
    eins = [str(row["ein"]) for row in company_rows if row.get("ein")]
    company_rows = merge_enrichment(company_rows, load_existing_enrichment(engine, eins))

    output = config.output
    output_dir = output.get("directory") or os.path.join("output", "runs", config.run_id)
    companies_file = output.get("companies_file") or "companies.csv"
    contacts_file = output.get("contacts_file") or "contacts.csv"
    companies_path = os.path.join(output_dir, companies_file)
    contacts_path = os.path.join(output_dir, contacts_file)

    write_companies_csv(company_rows, companies_path, company_output_columns(output))

    contacts = []
    if output.get("include_contacts", False):
        contacts = load_existing_contacts(engine, company_rows)
        write_contacts_csv(contacts, contacts_path)

    return {
        "run_id": config.run_id,
        "companies_csv": companies_path,
        "contacts_csv": contacts_path if output.get("include_contacts", False) else None,
        "row_count": len(company_rows),
        "contact_count": len(contacts),
    }
