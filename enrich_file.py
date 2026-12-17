#!/usr/bin/env python3
import argparse
import csv
import json
import os
import shutil
from collections import Counter
from pathlib import Path

from lead_miner.config import settings
from lead_miner.db import get_engine, table_exists, utc_now
from lead_miner.enrichment import (
    contact_rows_for_results,
    evaluate_website_candidates,
    merge_search_results,
)
from lead_miner.filtering import normalize_company_name
from lead_miner.search import (
    SerpApiBudget,
    SerpApiCreditError,
    SerpApiError,
    best_search_result,
    google_search_url,
    linkedin_company_query,
    load_cache,
    official_site_query,
    targeted_linkedin_people_query,
)
from sqlalchemy import text


COMPANY_FIELDS = [
    "company_name",
    "website",
    "website_status",
    "website_confidence",
    "candidate_website",
    "linkedin_company",
    "linkedin_people",
    "emails",
    "phones",
    "address",
    "city",
    "state",
    "zip",
    "distance_miles",
    "assets",
    "employees",
    "avg_assets_per_employee",
    "naics_code",
    "naics_title",
    "people_results_count",
    "credit_warning",
    "serpapi_calls_used",
    "status",
]

CONTACT_FIELDS = [
    "company_name",
    "person_name",
    "title",
    "function_bucket",
    "seniority_bucket",
    "linkedin_profile_url",
    "confidence",
    "source_snippet",
]

EXECUTIVE_FUNCTIONS = {
    "Founder/Owner",
    "CEO",
    "Chair",
    "President",
    "CFO",
    "COO",
    "CHRO",
    "CRO",
    "CTO/CIO",
}


def high_level_linkedin_people_query(company):
    name = normalize_company_name(company.get("sponsor_name")) or company.get("sponsor_name") or ""
    return (
        f'site:linkedin.com/in "{name}" '
        '("CEO" OR "Chief Executive Officer" OR "Chief Executive" OR "Founder" OR "Co-Founder" '
        'OR "Owner" OR "President" OR "Principal" OR "Managing Partner" OR "Chairman" '
        'OR "Chairwoman" OR "Chair" OR "CFO" OR "Chief Financial Officer" OR "COO" '
        'OR "Chief Operating Officer" OR "CHRO" OR "Chief People Officer" OR "CRO" '
        'OR "Chief Revenue Officer" OR "CTO" OR "CIO" OR "Chief Technology Officer")'
    )


def clean_json_list(value):
    if value in (None, ""):
        return []
    if isinstance(value, list):
        return value
    raw = str(value).strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return [part.strip() for part in raw.split(";") if part.strip()]
    return parsed if isinstance(parsed, list) else [parsed]


def row_to_candidate(row, index, run_id):
    company_name = row.get("company_name") or row.get("sponsor_name") or row.get("Company") or ""
    address = row.get("address") or ""
    return {
        "candidate_id": f"file-{index}",
        "run_id": run_id,
        "ein": row.get("ein") or "",
        "sponsor_name": company_name,
        "normalized_company_name": normalize_company_name(company_name),
        "address": address,
        "city": row.get("city") or "",
        "state": row.get("state") or "",
        "zip": row.get("zip") or "",
        "company_plan_assets": row.get("assets") or row.get("company_plan_assets") or "",
        "employee_proxy_count": row.get("employees") or row.get("employee_proxy_count") or "",
        "plan_assets_per_employee": row.get("avg_assets_per_employee") or row.get("plan_assets_per_employee") or "",
        "naics_code": row.get("naics_code") or "",
        "naics_title": row.get("naics_title") or "",
    }


def executive_contacts(candidate, people_results, max_contacts=5):
    rows = contact_rows_for_results(candidate, people_results, now=utc_now(), max_contacts=max_contacts)
    executives = [
        row
        for row in rows
        if row.get("seniority_bucket") == "executive"
        and row.get("function_bucket") in EXECUTIVE_FUNCTIONS
        and row.get("is_decision_maker")
    ]
    executives.sort(key=lambda row: (float(row.get("confidence") or 0), row.get("function_bucket") == "Founder/Owner"), reverse=True)
    return executives[:max_contacts]


def load_existing_executive_contacts(company_names, max_contacts=5):
    try:
        engine = get_engine()
        if not table_exists(engine, "company_candidates") or not table_exists(engine, "executive_contacts"):
            return {}
    except Exception:
        return {}

    normalized_names = {
        normalize_company_name(name): name
        for name in company_names
        if normalize_company_name(name)
    }
    if not normalized_names:
        return {}

    params = {}
    placeholders = []
    for index, normalized in enumerate(normalized_names):
        key = f"name_{index}"
        params[key] = normalized
        placeholders.append(f":{key}")

    query = text(
        f"""
        SELECT
            cc.normalized_company_name,
            cc.sponsor_name,
            ec.person_name,
            ec.title,
            ec.seniority_bucket,
            ec.function_bucket,
            ec.linkedin_profile_url,
            ec.confidence,
            ec.source_snippet
        FROM company_candidates cc
        JOIN executive_contacts ec ON ec.candidate_id = cc.candidate_id
        WHERE cc.normalized_company_name IN ({", ".join(placeholders)})
          AND ec.is_decision_maker = 1
          AND ec.seniority_bucket = 'executive'
          AND ec.function_bucket IN ('Founder/Owner', 'CEO', 'Chair', 'President', 'CFO', 'COO', 'CHRO', 'CRO', 'CTO/CIO')
        ORDER BY cc.normalized_company_name, ec.confidence DESC
        """
    )

    contacts = {}
    seen = set()
    with engine.connect() as conn:
        for row in conn.execute(query, params):
            item = dict(row._mapping)
            key = item["normalized_company_name"]
            dedupe_key = (
                key,
                str(item.get("linkedin_profile_url") or "").lower(),
                str(item.get("person_name") or "").strip().lower(),
                str(item.get("title") or "").strip().lower(),
            )
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            bucket = contacts.setdefault(key, [])
            if len(bucket) < max_contacts:
                bucket.append(
                    {
                        "person_name": item.get("person_name") or "",
                        "title": item.get("title") or "",
                        "function_bucket": item.get("function_bucket") or "",
                        "seniority_bucket": item.get("seniority_bucket") or "",
                        "linkedin_profile_url": item.get("linkedin_profile_url") or "",
                        "confidence": item.get("confidence") or "",
                        "source_snippet": item.get("source_snippet") or "",
                        "source": "existing_scan",
                    }
                )
    return contacts


def enrich_row(
    row,
    index,
    run_id,
    budget,
    cache,
    refresh=False,
    dry_run=False,
    include_company_linkedin=False,
    max_contacts=5,
    people_only=False,
):
    candidate = row_to_candidate(row, index, run_id)
    company_key = str(candidate["candidate_id"])
    calls_before = budget.calls_used
    payload = {
        "website": row.get("website") or "",
        "website_status": "",
        "website_confidence": "",
        "candidate_website": "",
        "linkedin_company": row.get("linkedin_company") or "",
        "linkedin_people": row.get("linkedin_people") or "",
        "emails": clean_json_list(row.get("emails")),
        "phones": clean_json_list(row.get("phones")),
        "status": "succeeded",
        "contacts": [],
        "people_results_count": "",
        "credit_warning": "",
    }

    if not people_only and not payload["website"] and budget.can_call(company_key):
        website_query = official_site_query(candidate)
        best_website, website_results, _ = best_search_result(
            candidate,
            query=website_query,
            target_type="website",
            budget=budget,
            cache=cache,
            refresh=refresh,
            dry_run=dry_run,
        )
        accepted, review_candidate, verification, candidate_url = evaluate_website_candidates(
            candidate,
            website_results,
            source_label="file_name_location_search",
            source_query=website_query,
            source_url=google_search_url(website_query),
        )
        selected = accepted or review_candidate or {}
        payload["website"] = selected.get("website_url") or payload["website"]
        payload["candidate_website"] = selected.get("candidate_website_url") or candidate_url or (best_website or {}).get("url", "")
        payload["website_status"] = selected.get("official_website_status") or (verification or {}).get("status") or ""
        payload["website_confidence"] = selected.get("website_confidence") or (best_website or {}).get("score", "")
        if selected.get("generic_emails"):
            payload["emails"] = selected.get("generic_emails")
        if selected.get("phones"):
            payload["phones"] = selected.get("phones")

    people_results = []
    if budget.can_call(company_key):
        people_query = high_level_linkedin_people_query(candidate)
        best_people, broad_results, broad_raw = best_search_result(
            candidate,
            query=people_query,
            target_type="linkedin_people",
            budget=budget,
            cache=cache,
            refresh=refresh,
            dry_run=dry_run,
        )
        payload["linkedin_people"] = (best_people or {}).get("url") or payload["linkedin_people"]
        people_results = list(broad_results)
        payload["people_results_count"] = len(broad_raw.get("organic_results", []))
        contacts = executive_contacts(candidate, people_results, max_contacts=max_contacts)

        if not contacts and budget.can_call(company_key):
            targeted_query = targeted_linkedin_people_query(candidate, "chief_executive")
            best_targeted, targeted_results, targeted_raw = best_search_result(
                candidate,
                query=targeted_query,
                target_type="linkedin_people",
                budget=budget,
                cache=cache,
                refresh=refresh,
                dry_run=dry_run,
            )
            payload["linkedin_people"] = payload["linkedin_people"] or (best_targeted or {}).get("url", "")
            people_results = merge_search_results(people_results, targeted_results)
            payload["people_results_count"] += len(targeted_raw.get("organic_results", []))

        payload["contacts"] = executive_contacts(candidate, people_results, max_contacts=max_contacts)

    if include_company_linkedin and not payload["linkedin_company"] and budget.can_call(company_key):
        company_query = linkedin_company_query(candidate)
        best_company, _, _ = best_search_result(
            candidate,
            query=company_query,
            target_type="linkedin_company",
            budget=budget,
            cache=cache,
            refresh=refresh,
            dry_run=dry_run,
        )
        payload["linkedin_company"] = (best_company or {}).get("url", "")

    payload["serpapi_calls_used"] = budget.calls_used - calls_before
    return candidate, payload


def default_output_dir(input_path):
    stem = Path(input_path).stem
    return Path("output") / "file_enrichment" / stem


def write_company_rows(rows, output_path):
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COMPANY_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def write_contact_rows(rows, output_path):
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CONTACT_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def markdown_cell(value):
    return str(value or "").replace("|", " ").replace("\n", " ").strip()


def grouped_report(prefix, input_path, companies, contacts, output_path, serpapi_calls_used):
    contacts_by_company = {}
    for contact in contacts:
        contacts_by_company.setdefault(contact["company_name"], []).append(contact)

    function_counts = Counter(contact.get("function_bucket") or "" for contact in contacts)
    companies_with_contacts = len(contacts_by_company)
    warnings = [row for row in companies if row.get("credit_warning")]

    with open(output_path, "w", encoding="utf-8") as handle:
        handle.write(f"# {prefix}\n\n")
        handle.write(f"Input file: `{input_path}`\n\n")
        handle.write(f"Report ID: `{prefix}`\n\n")
        handle.write("Run summary:\n\n")
        handle.write(f"- Companies processed: {len(companies)}\n")
        handle.write(f"- Decision makers found: {len(contacts)}\n")
        handle.write(f"- Companies with at least one decision maker: {companies_with_contacts}\n")
        handle.write(f"- SerpApi calls used: {serpapi_calls_used}\n")
        if function_counts:
            counts = ", ".join(f"{name} {count}" for name, count in function_counts.most_common())
            handle.write(f"- Function buckets: {counts}\n")
        if warnings:
            handle.write(f"- Warning rows: {len(warnings)}\n")
        handle.write("\nOutputs:\n\n")
        handle.write("| File | Rows |\n")
        handle.write("| --- | ---: |\n")
        handle.write(f"| `{prefix}_companies_enriched.csv` | {len(companies)} companies |\n")
        handle.write(f"| `{prefix}_decision_makers.csv` | {len(contacts)} decision makers |\n")
        handle.write("\nCompany Details:\n\n")

        for company in companies:
            name = company.get("company_name") or "Unknown Company"
            handle.write(f"## {name}\n\n")
            handle.write("| Field | Value |\n")
            handle.write("| --- | --- |\n")
            handle.write(f"| Location | {markdown_cell(company.get('address'))} |\n")
            handle.write(f"| Employees | {markdown_cell(company.get('employees'))} |\n")
            handle.write(f"| Assets | {markdown_cell(company.get('assets'))} |\n")
            handle.write(f"| Avg Assets / Employee | {markdown_cell(company.get('avg_assets_per_employee'))} |\n")
            handle.write(f"| NAICS | {markdown_cell(company.get('naics_code'))} {markdown_cell(company.get('naics_title'))} |\n")
            handle.write(f"| LinkedIn People Seed | {markdown_cell(company.get('linkedin_people'))} |\n")
            if company.get("credit_warning"):
                handle.write(f"| Warning | {markdown_cell(company.get('credit_warning'))} |\n")
            handle.write("\n")

            people = contacts_by_company.get(name, [])
            if people:
                handle.write("| Person | Title | Function | LinkedIn | Confidence |\n")
                handle.write("| --- | --- | --- | --- | ---: |\n")
                for person in people:
                    handle.write(
                        f"| {markdown_cell(person.get('person_name'))} | "
                        f"{markdown_cell(person.get('title'))} | "
                        f"{markdown_cell(person.get('function_bucket'))} | "
                        f"{markdown_cell(person.get('linkedin_profile_url'))} | "
                        f"{markdown_cell(person.get('confidence'))} |\n"
                    )
                handle.write("\n")
            else:
                handle.write("_No strict executive/founder decision maker found._\n\n")


def enrich_file(
    input_path,
    output_dir=None,
    limit=None,
    refresh=False,
    dry_run=False,
    include_company_linkedin=False,
    max_contacts=5,
    people_only=False,
):
    input_path = Path(input_path)
    output_dir = Path(output_dir) if output_dir else default_output_dir(input_path)
    output_dir.mkdir(parents=True, exist_ok=True)

    with open(input_path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    if limit:
        rows = rows[: int(limit)]

    existing_contacts = load_existing_executive_contacts(
        [row.get("company_name") or row.get("sponsor_name") or "" for row in rows],
        max_contacts=max_contacts,
    )

    budget = SerpApiBudget()
    cache = load_cache()
    company_rows = []
    contact_rows = []
    run_id = input_path.stem
    consecutive_zero_people_results = 0
    zero_result_warning_active = False
    credit_exhausted_warning = ""

    for index, row in enumerate(rows, start=1):
        company_name = row.get("company_name") or row.get("sponsor_name") or "Unknown"
        print(f"[{index}/{len(rows)}] Enriching {company_name}", flush=True)
        if credit_exhausted_warning:
            candidate = row_to_candidate(row, index, run_id)
            payload = {
                "website": row.get("website") or "",
                "website_status": "",
                "website_confidence": "",
                "candidate_website": "",
                "linkedin_company": row.get("linkedin_company") or "",
                "linkedin_people": row.get("linkedin_people") or "",
                "emails": clean_json_list(row.get("emails")),
                "phones": clean_json_list(row.get("phones")),
                "status": f"skipped: {credit_exhausted_warning}",
                "contacts": [],
                "serpapi_calls_used": 0,
                "people_results_count": "",
                "credit_warning": credit_exhausted_warning,
            }
        else:
            try:
                candidate, payload = enrich_row(
                    row,
                    index,
                    run_id,
                    budget,
                    cache,
                    refresh=refresh,
                    dry_run=dry_run,
                    include_company_linkedin=include_company_linkedin,
                    max_contacts=max_contacts,
                    people_only=people_only,
                )
            except (SerpApiCreditError, SerpApiError) as exc:
                candidate = row_to_candidate(row, index, run_id)
                error_type = "credit/account" if isinstance(exc, SerpApiCreditError) else "api"
                warning = f"SerpApi {error_type} error: {exc}"
                print(f"WARNING: {warning}", flush=True)
                if isinstance(exc, SerpApiCreditError):
                    credit_exhausted_warning = warning
                payload = {
                    "website": row.get("website") or "",
                    "website_status": "",
                    "website_confidence": "",
                    "candidate_website": "",
                    "linkedin_company": row.get("linkedin_company") or "",
                    "linkedin_people": row.get("linkedin_people") or "",
                    "emails": clean_json_list(row.get("emails")),
                    "phones": clean_json_list(row.get("phones")),
                    "status": f"error: {warning}",
                    "contacts": [],
                    "serpapi_calls_used": 0,
                    "people_results_count": 0,
                    "credit_warning": warning,
                }
            except Exception as exc:
                candidate = row_to_candidate(row, index, run_id)
                payload = {
                    "website": row.get("website") or "",
                    "website_status": "",
                    "website_confidence": "",
                    "candidate_website": "",
                    "linkedin_company": row.get("linkedin_company") or "",
                    "linkedin_people": row.get("linkedin_people") or "",
                    "emails": clean_json_list(row.get("emails")),
                    "phones": clean_json_list(row.get("phones")),
                    "status": f"error: {exc}",
                    "contacts": [],
                    "serpapi_calls_used": 0,
                    "people_results_count": "",
                    "credit_warning": "",
                }

        people_results_count = payload.get("people_results_count")
        calls_used_for_row = int(payload.get("serpapi_calls_used") or 0)
        if people_results_count == 0 and calls_used_for_row > 0:
            consecutive_zero_people_results += 1
        elif people_results_count not in ("", None):
            consecutive_zero_people_results = 0

        if consecutive_zero_people_results >= 3:
            warning = (
                f"{consecutive_zero_people_results} consecutive companies returned zero "
                "organic people-search results. SerpApi credits/account may be exhausted "
                "or Google is returning empty result pages."
            )
            payload["credit_warning"] = warning
            if not zero_result_warning_active:
                print(f"WARNING: {warning}", flush=True)
                zero_result_warning_active = True
        elif people_results_count not in ("", None):
            zero_result_warning_active = False

        if (
            people_results_count in ("", None)
            and calls_used_for_row == 0
            and not dry_run
            and int(budget.calls_used or 0) >= int(budget.max_calls or 0)
        ):
            payload["credit_warning"] = (
                f"Local SerpApi call cap reached ({budget.max_calls}); this company was not searched."
            )

        company_rows.append(
            {
                "company_name": candidate.get("sponsor_name"),
                "website": payload.get("website") or "",
                "website_status": payload.get("website_status") or "",
                "website_confidence": payload.get("website_confidence") or "",
                "candidate_website": payload.get("candidate_website") or "",
                "linkedin_company": payload.get("linkedin_company") or "",
                "linkedin_people": payload.get("linkedin_people") or "",
                "emails": json.dumps(payload.get("emails") or []),
                "phones": json.dumps(payload.get("phones") or []),
                "address": row.get("address") or "",
                "city": row.get("city") or "",
                "state": row.get("state") or "",
                "zip": row.get("zip") or "",
                "distance_miles": row.get("distance_miles") or "",
                "assets": row.get("assets") or "",
                "employees": row.get("employees") or "",
                "avg_assets_per_employee": row.get("avg_assets_per_employee") or "",
                "naics_code": row.get("naics_code") or "",
                "naics_title": row.get("naics_title") or "",
                "people_results_count": payload.get("people_results_count") if payload.get("people_results_count") != "" else "",
                "credit_warning": payload.get("credit_warning") or "",
                "serpapi_calls_used": payload.get("serpapi_calls_used") or 0,
                "status": payload.get("status") or "succeeded",
            }
        )

        for contact in payload.get("contacts") or []:
            contact["source"] = contact.get("source") or "live_search"
        normalized_name = normalize_company_name(candidate.get("sponsor_name"))
        existing_for_company = existing_contacts.get(normalized_name, [])
        if existing_for_company:
            seen_urls = {str(contact.get("linkedin_profile_url") or "").lower() for contact in payload.get("contacts") or []}
            for contact in existing_for_company:
                if str(contact.get("linkedin_profile_url") or "").lower() in seen_urls:
                    continue
                payload.setdefault("contacts", []).append(contact)
                seen_urls.add(str(contact.get("linkedin_profile_url") or "").lower())

        for contact in payload.get("contacts") or []:
            contact_rows.append(
                {
                    "company_name": candidate.get("sponsor_name"),
                    "person_name": contact.get("person_name") or "",
                    "title": contact.get("title") or "",
                    "function_bucket": contact.get("function_bucket") or "",
                    "seniority_bucket": contact.get("seniority_bucket") or "",
                    "linkedin_profile_url": contact.get("linkedin_profile_url") or "",
                    "confidence": contact.get("confidence") or "",
                    "source_snippet": f"[{contact.get('source') or 'live_search'}] {contact.get('source_snippet') or ''}".strip(),
                }
            )

        print(
            f"[{index}/{len(rows)}] Done {company_name}; "
            f"calls={payload.get('serpapi_calls_used', 0)} contacts={len(payload.get('contacts') or [])}",
            flush=True,
        )

    companies_path = output_dir / "companies_enriched.csv"
    contacts_path = output_dir / "decision_makers.csv"
    prefix = input_path.stem
    prefixed_companies_path = output_dir / f"{prefix}_companies_enriched.csv"
    prefixed_contacts_path = output_dir / f"{prefix}_decision_makers.csv"
    report_path = output_dir / f"{prefix}_report.md"
    write_company_rows(company_rows, companies_path)
    write_contact_rows(contact_rows, contacts_path)
    shutil.copyfile(companies_path, prefixed_companies_path)
    shutil.copyfile(contacts_path, prefixed_contacts_path)
    grouped_report(prefix, str(input_path), company_rows, contact_rows, report_path, budget.calls_used)
    return {
        "companies_csv": str(companies_path),
        "contacts_csv": str(contacts_path),
        "prefixed_companies_csv": str(prefixed_companies_path),
        "prefixed_contacts_csv": str(prefixed_contacts_path),
        "report": str(report_path),
        "companies": len(company_rows),
        "contacts": len(contact_rows),
        "serpapi_calls_used": budget.calls_used,
    }


def build_parser():
    parser = argparse.ArgumentParser(description="Enrich a company CSV with websites and executive LinkedIn decision makers.")
    parser.add_argument("filename", help="Input CSV file.")
    parser.add_argument("--output-dir", default=None, help="Output directory. Defaults to output/file_enrichment/<input-stem>.")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of input rows processed.")
    parser.add_argument("--refresh", action="store_true", help="Bypass SerpApi cache.")
    parser.add_argument("--dry-run", action="store_true", help="Build queries without paid SerpApi calls.")
    parser.add_argument("--include-company-linkedin", action="store_true", help="Also search LinkedIn company pages when budget allows.")
    parser.add_argument("--max-contacts", type=int, default=5, help="Max executive/founder contacts per company.")
    parser.add_argument("--people-only", action="store_true", help="Skip website discovery and spend the budget on executive/founder people search.")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if not settings.serpapi_key and not args.dry_run:
        raise SystemExit("SERPAPI_KEY is missing. Add it to .env or run with --dry-run.")
    result = enrich_file(
        args.filename,
        output_dir=args.output_dir,
        limit=args.limit,
        refresh=args.refresh,
        dry_run=args.dry_run,
        include_company_linkedin=args.include_company_linkedin,
        max_contacts=args.max_contacts,
        people_only=args.people_only,
    )
    print(f"Processed {result['companies']} companies.")
    print(f"Found {result['contacts']} executive/founder decision makers.")
    print(f"SerpApi calls used: {result['serpapi_calls_used']}")
    print(f"Companies: {result['companies_csv']}")
    print(f"Decision makers: {result['contacts_csv']}")
    print(f"Prefixed companies: {result['prefixed_companies_csv']}")
    print(f"Prefixed decision makers: {result['prefixed_contacts_csv']}")
    print(f"Report: {result['report']}")


if __name__ == "__main__":
    main()
