import csv
import os

from sqlalchemy import text

from .config import settings
from .db import get_engine


def number_value(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def format_count(value):
    numeric = number_value(value)
    if numeric is None:
        return ""
    return f"{int(numeric):,}"


def format_currency(value):
    numeric = number_value(value)
    if numeric is None:
        return ""
    return f"${numeric:,.2f}"


def format_currency_whole(value):
    numeric = number_value(value)
    if numeric is None:
        return ""
    return f"${numeric:,.0f}"


def format_currency_millions(value):
    numeric = number_value(value)
    if numeric is None:
        return ""
    return f"${numeric / 1_000_000:,.1f} million"


def compact_parts(*parts):
    return ", ".join(str(part).strip() for part in parts if part not in (None, "") and str(part).strip())


def format_location(row):
    state_zip = " ".join(str(part).strip() for part in (row.get("state"), row.get("zip")) if part not in (None, "") and str(part).strip())
    city_state_zip = compact_parts(row.get("city"), state_zip)
    return compact_parts(row.get("address"), city_state_zip)


def format_assets_summary(row):
    return (
        f"{format_currency_millions(row.get('company_plan_assets'))}; "
        f"{format_count(row.get('employee_proxy_count'))} employees; "
        f"{format_currency_whole(row.get('plan_assets_per_employee'))} PA/E"
    )


def load_naics_titles(engine):
    query = text("SELECT naics_code, naics_title FROM naics_codes")
    with engine.connect() as conn:
        return {str(row.naics_code): row.naics_title for row in conn.execute(query) if row.naics_title}


def resolve_naics_display(code, title, titles_by_code):
    code = str(code or "").strip()
    if not code:
        return title or ""
    if title:
        return title

    candidates = []
    stripped = code.rstrip("0")
    if stripped:
        candidates.append(stripped)
    candidates.extend(code[:length] for length in range(min(len(code), 6), 1, -1))

    seen = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if candidate in titles_by_code:
            return titles_by_code[candidate]
    return code


def export_run(run_id, output_dir=None, engine=None):
    engine = engine or get_engine()
    output_dir = output_dir or os.path.join(settings.output_dir, run_id)
    os.makedirs(output_dir, exist_ok=True)

    companies_path = os.path.join(output_dir, "companies.csv")
    contacts_path = os.path.join(output_dir, "contacts.csv")
    markdown_path = os.path.join(output_dir, "report.md")
    query = text(
        """
        SELECT
            cc.candidate_id,
            cc.run_id,
            cc.ein,
            cc.sponsor_name,
            cc.normalized_company_name,
            cc.plan_year,
            cc.state,
            cc.city,
            cc.zip,
            cc.address,
            cc.naics_code,
            cc.naics_title,
            cc.employee_proxy_count,
            cc.company_plan_assets,
            cc.plan_assets_per_employee,
            ce.website_url,
            ce.website_confidence,
            ce.candidate_website_url,
            ce.official_website_status,
            ce.website_source_query,
            ce.linkedin_company_url,
            ce.linkedin_company_confidence,
            ce.linkedin_company_source,
            ce.linkedin_company_review_status,
            ce.linkedin_company_url_manual,
            ce.linkedin_people_search_url,
            ce.linkedin_people_confidence,
            ce.serpapi_calls_used,
            ce.status AS enrichment_status
        FROM company_candidates cc
        LEFT JOIN company_enrichment ce ON ce.candidate_id = cc.candidate_id
        WHERE cc.run_id = :run_id
        ORDER BY cc.plan_assets_per_employee DESC
        """
    )
    with engine.connect() as conn:
        rows = [dict(row._mapping) for row in conn.execute(query, {"run_id": run_id})]

    titles_by_code = load_naics_titles(engine)
    for row in rows:
        row["naics_display"] = resolve_naics_display(
            row.get("naics_code"),
            row.get("naics_title"),
            titles_by_code,
        )

    if rows:
        fieldnames = list(rows[0].keys())
    else:
        fieldnames = [
            "candidate_id", "run_id", "ein", "sponsor_name", "normalized_company_name",
            "plan_year", "state", "city", "zip", "address", "naics_code", "naics_title", "naics_display",
            "employee_proxy_count", "company_plan_assets", "plan_assets_per_employee",
            "website_url", "website_confidence", "website_source_query",
            "linkedin_company_url", "linkedin_company_confidence", "linkedin_company_source",
            "linkedin_company_review_status", "linkedin_company_url_manual",
            "linkedin_people_search_url", "linkedin_people_confidence",
            "serpapi_calls_used", "enrichment_status",
        ]

    with open(companies_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    contacts_query = text(
        """
        SELECT
            contact_id,
            candidate_id,
            run_id,
            person_name,
            title,
            seniority_bucket,
            function_bucket,
            role_type,
            role_type_manual,
            linkedin_profile_url,
            confidence,
            is_decision_maker,
            source_snippet
        FROM executive_contacts
        WHERE run_id = :run_id
        ORDER BY candidate_id, confidence DESC
        """
    )
    with engine.connect() as conn:
        contacts = [dict(row._mapping) for row in conn.execute(contacts_query, {"run_id": run_id})]

    contact_fields = list(contacts[0].keys()) if contacts else [
        "contact_id", "candidate_id", "run_id", "person_name", "title", "seniority_bucket", "function_bucket",
        "role_type", "role_type_manual", "linkedin_profile_url", "confidence", "is_decision_maker", "source_snippet",
    ]
    with open(contacts_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=contact_fields)
        writer.writeheader()
        writer.writerows(contacts)

    contacts_by_candidate = {}
    for contact in contacts:
        contacts_by_candidate.setdefault(contact["candidate_id"], []).append(contact)

    with open(markdown_path, "w", encoding="utf-8") as handle:
        handle.write(f"# Lead Mining Run: {run_id}\n\n")
        handle.write(f"Companies: {len(rows)}  \n")
        handle.write(f"LinkedIn people results: {len(contacts)}\n\n")

        for row in rows:
            company_name = row.get("sponsor_name") or "Unknown Company"
            plan_year = row.get("plan_year")
            heading = f"{company_name} ({plan_year})" if plan_year else company_name
            handle.write(f"## {heading}\n\n")
            handle.write("| Field | Value |\n")
            handle.write("| --- | --- |\n")
            handle.write(f"| EIN | {row.get('ein') or ''} |\n")
            handle.write(f"| Location | {format_location(row)} |\n")
            handle.write(f"| NAICS | {row.get('naics_display') or ''} |\n")
            handle.write(f"| Plan Assets / Employees | {format_assets_summary(row)} |\n")
            website = row.get("website_url") or ""
            linkedin_company = row.get("linkedin_company_url") or ""
            handle.write(f"| Company Website | {website} |\n")
            handle.write(f"| LinkedIn Company | {linkedin_company} |\n")
            handle.write(f"| LinkedIn Company Source | {row.get('linkedin_company_source') or ''} |\n")
            handle.write("\n")

            people = contacts_by_candidate.get(row["candidate_id"], [])
            if people:
                handle.write("| Person | Title | Seniority | Function | Role Type | LinkedIn | Confidence |\n")
                handle.write("| --- | --- | --- | --- | --- | --- | --- |\n")
                for person in people[:5]:
                    handle.write(
                        f"| {person.get('person_name') or ''} | "
                        f"{(person.get('title') or '').replace('|', ' ')} | "
                        f"{person.get('seniority_bucket') or ''} | "
                        f"{person.get('function_bucket') or ''} | "
                        f"{person.get('role_type_manual') or person.get('role_type') or ''} | "
                        f"{person.get('linkedin_profile_url') or ''} | "
                        f"{person.get('confidence') or ''} |\n"
                    )
                handle.write("\n")
            else:
                handle.write("_No LinkedIn people results captured._\n\n")

    return {
        "companies_csv": companies_path,
        "contacts_csv": contacts_path,
        "markdown_report": markdown_path,
        "row_count": len(rows),
        "contact_count": len(contacts),
    }
