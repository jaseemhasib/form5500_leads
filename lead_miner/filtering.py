import re
from dataclasses import asdict, dataclass

from sqlalchemy import text

from .db import columns_for_table, ensure_run, get_engine, json_dumps, table_exists, utc_now


def normalize_company_name(name):
    if not name:
        return ""
    value = str(name).upper()
    for marker in [" D/B/A ", " DBA "]:
        if marker in value:
            value = value.split(marker)[-1]
    value = re.sub(r"\bL\s*[.\s]\s*L\s*[.\s]\s*C\b", " LLC ", value)
    value = re.sub(r"\bL\s*[.\s]\s*L\s*[.\s]\s*P\b", " LLP ", value)
    value = re.sub(r"\bP\s*[.\s]\s*L\s*[.\s]\s*L\s*[.\s]\s*C\b", " PLLC ", value)
    value = re.sub(r"\bL\s*[.\s]\s*P\b", " LP ", value)
    value = re.sub(r"\bP\s*[.\s]\s*C\b", " PC ", value)
    value = re.sub(r"\bP\s*[.\s]\s*A\b", " PA ", value)
    suffixes = [
        "THE", "INC", "INCORPORATED", "LLC", "L.L.C", "L L C", "CORP",
        "CORPORATION", "LTD", "LIMITED", "COMPANY", "CO", "GROUP", "HOLDINGS",
        "HOLDING", "LP", "L.P", "L P", "LLP", "L.L.P", "L L P", "PLC", "PC",
        "P.C", "P C", "PA", "P.A", "P A", "PLLC", "P.L.L.C", "P L L C",
        "401K", "401", "RETIREMENT", "PLAN",
    ]
    value = re.sub(r"[^A-Z0-9\s]", " ", value)
    tokens = [token for token in value.split() if token not in suffixes]
    return " ".join(tokens)


@dataclass
class CandidateFilters:
    run_id: str
    plan_year: int | None = None
    naics: tuple[str, ...] = ()
    industry: str | None = None
    states: tuple[str, ...] = ()
    min_employees: int | None = None
    max_employees: int | None = None
    min_plan_assets: float | None = None
    min_plan_assets_per_employee: float | None = None
    limit: int = 500
    random: bool = False
    exclude_previous_runs: bool = False

    def snapshot(self):
        payload = asdict(self)
        payload["naics"] = list(self.naics)
        payload["states"] = list(self.states)
        return payload


def naics_condition(selected_codes, params):
    if not selected_codes:
        return ""

    clauses = []
    for index, raw_code in enumerate(selected_codes):
        code = str(raw_code).strip()
        if not code:
            continue
        if "-" in code:
            parts = code.split("-", 1)
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                start_key = f"naics_range_start_{index}"
                end_key = f"naics_range_end_{index}"
                params[start_key] = parts[0]
                params[end_key] = parts[1]
                clauses.append(f"LEFT(bf.naics_code, 2) BETWEEN :{start_key} AND :{end_key}")
            continue
        if not code.isdigit():
            continue
        key = f"naics_prefix_{index}"
        params[key] = f"{code}%"
        clauses.append(f"bf.naics_code LIKE :{key}")

    if not clauses:
        return ""
    return " AND (" + " OR ".join(clauses) + ")"


def naics_title_expression(engine):
    columns = columns_for_table(engine, "naics_codes")
    if "naics_title" in columns:
        return "MAX(nc.naics_title)"
    if "activity_name" in columns:
        return "MAX(nc.activity_name)"
    return "NULL"


def naics_title_filter_column(engine):
    columns = columns_for_table(engine, "naics_codes")
    if "naics_title" in columns:
        return "nc.naics_title"
    if "activity_name" in columns:
        return "nc.activity_name"
    return None


def source_table(engine):
    return "historical_filings_clean" if table_exists(engine, "historical_filings_clean") else "historical_filings"


def build_candidate_query(engine, filters):
    src = source_table(engine)
    title_expr = naics_title_expression(engine)
    title_filter_column = naics_title_filter_column(engine)
    params = {}

    where = [
        "hf.ein IS NOT NULL",
        "hf.ein != ''",
        "UPPER(hf.sponsor_name) NOT REGEXP 'BOARD OF TRUSTEES|401K|401 K|RETIREMENT|PENSION|PLAN$|BENEFIT PLAN|SAVINGS PLAN'",
        "hf.participants_eoy IS NOT NULL",
        "hf.participants_eoy > 0",
        "h.net_assets_eoy_amt IS NOT NULL",
        "h.net_assets_eoy_amt > 0",
    ]
    if filters.exclude_previous_runs:
        where.append(
            """
            NOT EXISTS (
                SELECT 1
                FROM company_candidates prior_cc
                WHERE prior_cc.ein = hf.ein
                  AND prior_cc.run_id <> :run_id
            )
            """
        )
        params["run_id"] = filters.run_id

    if filters.plan_year is not None:
        where.append("hf.plan_year = :plan_year")
        params["plan_year"] = filters.plan_year
    if filters.min_employees is not None:
        where.append("hf.participants_eoy >= :min_employees")
        params["min_employees"] = filters.min_employees
    if filters.max_employees is not None:
        where.append("hf.participants_eoy <= :max_employees")
        params["max_employees"] = filters.max_employees
    if filters.min_plan_assets is not None:
        where.append("h.net_assets_eoy_amt >= :min_plan_assets")
        params["min_plan_assets"] = filters.min_plan_assets
    if filters.states:
        placeholders = []
        for index, state in enumerate(filters.states):
            key = f"state_{index}"
            params[key] = state.upper()
            placeholders.append(f":{key}")
        where.append(f"UPPER(hf.state) IN ({', '.join(placeholders)})")

    naics_sql = naics_condition(filters.naics, params)
    if naics_sql:
        where.append(naics_sql[5:])

    if filters.industry and title_filter_column:
        params["industry"] = f"%{filters.industry}%"
        where.append(f"{title_filter_column} LIKE :industry")

    having = []
    if filters.min_plan_assets_per_employee is not None:
        having.append("plan_assets_per_employee >= :min_plan_assets_per_employee")
        params["min_plan_assets_per_employee"] = filters.min_plan_assets_per_employee

    params["limit"] = filters.limit

    order_sql = "RAND()" if filters.random else "plan_assets_per_employee DESC"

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
            SUM(COALESCE(h.net_assets_eoy_amt, 0)) AS company_plan_assets,
            SUM(COALESCE(h.net_assets_eoy_amt, 0)) / NULLIF(SUM(COALESCE(hf.participants_eoy, 0)), 0) AS plan_assets_per_employee,
            GROUP_CONCAT(DISTINCT hf.ack_id ORDER BY hf.ack_id SEPARATOR ',') AS source_ack_ids,
            GROUP_CONCAT(DISTINCT hf.plan_name ORDER BY hf.plan_name SEPARATOR ' | ') AS source_plan_names,
            GROUP_CONCAT(DISTINCT hf.link ORDER BY hf.link SEPARATOR ' | ') AS source_links
        FROM {src} hf
        JOIN schedule_h h ON h.ack_id = hf.ack_id
        LEFT JOIN base_filings bf ON bf.ack_id = hf.ack_id
        LEFT JOIN naics_codes nc ON nc.naics_code = bf.naics_code
        WHERE {" AND ".join(where)}
        GROUP BY hf.ein
        {"HAVING " + " AND ".join(having) if having else ""}
        ORDER BY {order_sql}
        LIMIT :limit
    """
    return query, params


def search_candidates(filters, replace=False, dry_run=False, engine=None):
    engine = engine or get_engine()
    ensure_run(engine, filters.run_id, filters.snapshot(), status="candidate_search")
    query, params = build_candidate_query(engine, filters)

    with engine.connect() as conn:
        rows = [dict(row._mapping) for row in conn.execute(text(query), params)]

    if dry_run:
        return rows

    if replace:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM company_candidates WHERE run_id = :run_id"), {"run_id": filters.run_id})

    now = utc_now()
    filter_snapshot = json_dumps(filters.snapshot())
    insert_sql = text(
        """
        INSERT INTO company_candidates (
            run_id, ein, sponsor_name, normalized_company_name, plan_year, state, city, zip, address,
            naics_code, naics_title, employee_proxy_count, employee_proxy_source, company_plan_assets,
            plan_assets_per_employee, plan_assets_per_employee_method, source_ack_ids, source_plan_names,
            source_links, filter_snapshot_json, created_at
        )
        VALUES (
            :run_id, :ein, :sponsor_name, :normalized_company_name, :plan_year, :state, :city, :zip, :address,
            :naics_code, :naics_title, :employee_proxy_count, :employee_proxy_source, :company_plan_assets,
            :plan_assets_per_employee, :plan_assets_per_employee_method, :source_ack_ids, :source_plan_names,
            :source_links, :filter_snapshot_json, :created_at
        )
        """
    )
    payload = []
    for row in rows:
        row["run_id"] = filters.run_id
        row["normalized_company_name"] = normalize_company_name(row.get("sponsor_name"))
        row["employee_proxy_source"] = "Form 5500 participants_eoy"
        row["plan_assets_per_employee_method"] = "SUM(schedule_h.net_assets_eoy_amt) / SUM(historical_filings.participants_eoy)"
        row["filter_snapshot_json"] = filter_snapshot
        row["created_at"] = now
        payload.append(row)

    if payload:
        with engine.begin() as conn:
            conn.execute(insert_sql, payload)

    return rows
