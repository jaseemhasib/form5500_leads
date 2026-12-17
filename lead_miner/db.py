import json
from datetime import datetime

from sqlalchemy import create_engine, inspect, text

from .config import settings


def get_engine():
    return create_engine(settings.mysql_url)


def table_exists(engine, table_name):
    return inspect(engine).has_table(table_name)


def columns_for_table(engine, table_name):
    if not table_exists(engine, table_name):
        return set()
    return {column["name"] for column in inspect(engine).get_columns(table_name)}


def json_dumps(value):
    return json.dumps(value, sort_keys=True, default=str)


def utc_now():
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


def initialize_lead_miner_tables(engine=None):
    engine = engine or get_engine()
    ddl = [
        """
        CREATE TABLE IF NOT EXISTS lead_runs (
            run_id VARCHAR(120) PRIMARY KEY,
            filter_snapshot_json LONGTEXT,
            status VARCHAR(40),
            created_at DATETIME,
            updated_at DATETIME
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS company_candidates (
            candidate_id BIGINT AUTO_INCREMENT PRIMARY KEY,
            run_id VARCHAR(120),
            ein VARCHAR(20),
            sponsor_name VARCHAR(500),
            normalized_company_name VARCHAR(500),
            plan_year INT,
            state VARCHAR(20),
            city VARCHAR(100),
            zip VARCHAR(20),
            address VARCHAR(500),
            naics_code VARCHAR(20),
            naics_title VARCHAR(1000),
            employee_proxy_count BIGINT,
            employee_proxy_source VARCHAR(100),
            company_plan_assets BIGINT,
            plan_assets_per_employee DECIMAL(18,2),
            plan_assets_per_employee_method VARCHAR(255),
            source_ack_ids LONGTEXT,
            source_plan_names LONGTEXT,
            source_links LONGTEXT,
            filter_snapshot_json LONGTEXT,
            created_at DATETIME,
            INDEX idx_company_candidates_run (run_id),
            INDEX idx_company_candidates_ein (ein),
            INDEX idx_company_candidates_naics (naics_code),
            INDEX idx_company_candidates_assets_per_emp (plan_assets_per_employee)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS company_enrichment (
            enrichment_id BIGINT AUTO_INCREMENT PRIMARY KEY,
            candidate_id BIGINT,
            run_id VARCHAR(120),
            website_url VARCHAR(1000),
            website_confidence DECIMAL(8,2),
            website_source_query VARCHAR(1000),
            website_source_url VARCHAR(1000),
            linkedin_company_url VARCHAR(1000),
            linkedin_company_confidence DECIMAL(8,2),
            linkedin_people_search_url VARCHAR(1000),
            linkedin_people_confidence DECIMAL(8,2),
            generic_emails LONGTEXT,
            phones LONGTEXT,
            evidence_json LONGTEXT,
            serpapi_calls_used INT,
            status VARCHAR(40),
            last_enriched_at DATETIME,
            UNIQUE KEY uniq_company_enrichment_candidate (candidate_id),
            INDEX idx_company_enrichment_run (run_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS executive_contacts (
            contact_id BIGINT AUTO_INCREMENT PRIMARY KEY,
            candidate_id BIGINT,
            run_id VARCHAR(120),
            person_name VARCHAR(255),
            title VARCHAR(500),
            seniority_bucket VARCHAR(100),
            function_bucket VARCHAR(100),
            role_type VARCHAR(100),
            role_type_manual VARCHAR(100),
            linkedin_profile_url VARCHAR(1000),
            email VARCHAR(500),
            phone VARCHAR(100),
            contact_source_url VARCHAR(1000),
            source_snippet LONGTEXT,
            confidence DECIMAL(8,2),
            is_decision_maker BOOLEAN,
            created_at DATETIME,
            INDEX idx_executive_contacts_candidate (candidate_id),
            INDEX idx_executive_contacts_run (run_id)
        )
        """,
    ]
    with engine.begin() as conn:
        for statement in ddl:
            conn.execute(text(statement))
        add_missing_columns(conn)


def add_missing_columns(conn):
    additions = [
        ("company_enrichment", "candidate_website_url", "VARCHAR(1000)"),
        ("company_enrichment", "official_website_status", "VARCHAR(40)"),
        ("company_enrichment", "verification_evidence_json", "LONGTEXT"),
        ("company_enrichment", "linkedin_company_source", "VARCHAR(100)"),
        ("company_enrichment", "linkedin_company_bridge_evidence_json", "LONGTEXT"),
        ("company_enrichment", "linkedin_company_review_status", "VARCHAR(40)"),
        ("company_enrichment", "linkedin_company_url_manual", "VARCHAR(1000)"),
        ("executive_contacts", "role_type", "VARCHAR(100)"),
        ("executive_contacts", "role_type_manual", "VARCHAR(100)"),
    ]
    for table_name, column_name, column_type in additions:
        exists = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE()
                  AND TABLE_NAME = :table_name
                  AND COLUMN_NAME = :column_name
                """
            ),
            {"table_name": table_name, "column_name": column_name},
        ).scalar()
        if not exists:
            conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}"))


def ensure_run(engine, run_id, filters, status="created"):
    initialize_lead_miner_tables(engine)
    now = utc_now()
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO lead_runs (run_id, filter_snapshot_json, status, created_at, updated_at)
                VALUES (:run_id, :filters, :status, :now, :now)
                ON DUPLICATE KEY UPDATE
                    filter_snapshot_json = VALUES(filter_snapshot_json),
                    status = VALUES(status),
                    updated_at = VALUES(updated_at)
                """
            ),
            {
                "run_id": run_id,
                "filters": json_dumps(filters),
                "status": status,
                "now": now,
            },
        )
