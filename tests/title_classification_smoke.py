from lead_miner.enrichment import (
    classify_role,
    contact_rows_for_results,
    has_target_person_title,
    missing_people_role_groups,
    split_role_and_employer,
    title_points_to_other_company,
)
from lead_miner.filtering import normalize_company_name
from lead_miner.search import official_site_query, tokens_for_company
from lead_miner.search import linkedin_people_query
from lead_miner.verify import token_match_score


def check(title, expected_bucket, expected_target=True, candidate=None, other_company=False):
    candidate = candidate or {"normalized_company_name": "OSG BULK SHIPS"}
    bucket = classify_role(title)
    target = has_target_person_title(title)
    points_elsewhere = title_points_to_other_company(candidate, title)
    assert bucket == expected_bucket, f"{title!r}: expected {expected_bucket}, got {bucket}"
    assert target is expected_target, f"{title!r}: expected target={expected_target}, got {target}"
    assert points_elsewhere is other_company, f"{title!r}: expected other_company={other_company}, got {points_elsewhere}"


def main():
    assert official_site_query({
        "sponsor_name": "OSG Bulk Ships, Inc.",
        "city": "Tampa",
        "state": "FL",
    }) == '("OSG BULK SHIPS" OR "OSG") "Tampa" "FL" official website'
    assert official_site_query({
        "sponsor_name": "THE CARPET SHOPPE, INC.",
        "city": "HONOLULU",
        "state": "HI",
    }) == '"CARPET SHOPPE" "HONOLULU" "HI" official website'
    assert tokens_for_company("THE CARPET SHOPPE, INC.") == {"CARPET", "SHOPPE"}
    assert token_match_score("THE CARPET SHOPPE, INC.", "TheBus Honolulu HI") == 0
    assert normalize_company_name("Acme Logistics, LLC") == "ACME LOGISTICS"
    assert normalize_company_name("Northstar Marine Corp.") == "NORTHSTAR MARINE"
    assert normalize_company_name("Blue Harbor L.L.P.") == "BLUE HARBOR"
    people_query = linkedin_people_query({
        "sponsor_name": "THE CARPET SHOPPE, INC.",
        "city": "HONOLULU",
        "state": "HI",
    })
    assert '"CARPET SHOPPE"' in people_query
    assert '"HONOLULU"' not in people_query
    assert '"Managing Partner"' in people_query
    assert '"SVP"' in people_query

    role, employer = split_role_and_employer("Vice-President at NETSCo")
    assert role == "Vice-President"
    assert employer == "NETSCo"

    check("Vice-President at NETSCo", "VP", other_company=True)
    check("Vice President at OSG Ship Management", "VP", other_company=False)
    check("Senior Vice President at Sause Bros", "VP", candidate={"normalized_company_name": "SAUSE BROS"})
    check("President and Chief Operating Officer", "COO")
    klm = {"normalized_company_name": "KLM ROYAL DUTCH AIRLINES"}
    check("Executive Assistant to Vice President at KLM", "Support/Admin", expected_target=False, candidate=klm)
    check("Assistant Vice President at KLM", "Support/Admin", expected_target=False, candidate=klm)
    check("Station Supervisor at KLM Royal Dutch Airlines", "Support/Admin", expected_target=False, candidate=klm)
    check("Corporate Controller @ Dayton-Phoenix Group, Inc.", "Finance", candidate={"normalized_company_name": "DAYTON PHOENIX"})
    check("Managing Director at OSG Ship Management", "Director")
    check("Principal at OSG Ship Management", "Founder/Owner")
    check("Owner at OSG Ship Management", "Founder/Owner")
    check("Founder/Owner at OSG Ship Management", "Founder/Owner")
    check("Co-Founder and Owner at OSG Ship Management", "Founder/Owner")
    check("Product Owner at OSG Ship Management", "Senior", expected_target=False)
    check("Sr. Director, Technology Product Owner at OSG Ship Management", "Senior", expected_target=False)
    check("General Manager at OSG Ship Management", "Operations")

    carpet = {
        "candidate_id": 1,
        "run_id": "test",
        "normalized_company_name": "THE CARPET SHOPPE",
        "city": "HONOLULU",
        "state": "HI",
    }
    rows = contact_rows_for_results(
        carpet,
        [
            {
                "url": "https://www.linkedin.com/in/dmori/ja",
                "title": "森口 ダリエン - CFO and Business Strategy",
                "snippet": "CFO and Business Strategy · 職歴: The Carpet Shoppe, Inc. · 学歴: Boston ... Controller & Senior FP&A Manager. Ocean Investments. 2019年 – 2021年 2年.",
                "score": 85,
            },
            {
                "url": "https://www.linkedin.com/in/alvin-yoshioka-301202189",
                "title": "Alvin Yoshioka - Controller at The Carpet Shoppe, Inc.",
                "snippet": "Alvin Yoshioka · Controller at The Carpet Shoppe, Inc. · View mutual connections with Alvin.",
                "score": 85,
            },
        ],
    )
    assert [row["person_name"] for row in rows] == ["Alvin Yoshioka"]

    rows = contact_rows_for_results(
        carpet,
        [
            {
                "url": "https://www.linkedin.com/in/bob-sabel-08ba332a",
                "title": "Bob Sabel - President at The Carpet Shoppe",
                "snippet": "Experience ; President. The Carpet Shoppe. Sep 1991 ; President. K Travel.",
                "score": 85,
            },
            {
                "url": "https://www.linkedin.com/in/alvin-yoshioka-301202189",
                "title": "Alvin Yoshioka - Controller at The Carpet Shoppe, Inc.",
                "snippet": "Alvin Yoshioka · Controller at The Carpet Shoppe, Inc. · View mutual connections with Alvin.",
                "score": 85,
            },
        ],
    )
    assert [row["person_name"] for row in rows] == ["Bob Sabel", "Alvin Yoshioka"]
    assert rows[0]["seniority_bucket"] == "executive"

    dayton = {
        "candidate_id": 2,
        "run_id": "test",
        "sponsor_name": "Dayton-Phoenix Group, Inc.",
        "normalized_company_name": "DAYTON PHOENIX",
        "city": "Dayton",
        "state": "OH",
    }
    rows = contact_rows_for_results(
        dayton,
        [
            {
                "url": "https://www.linkedin.com/in/christy-fox-71324b16",
                "title": "Christy Fox - Dayton-Phoenix Group, Inc.",
                "snippet": "Chief Executive Officer at Dayton-Phoenix Group, Inc. · Experience: Dayton-Phoenix Group, Inc. · Location: Dayton",
                "score": 100,
            },
            {
                "url": "https://www.linkedin.com/in/darryl-patak-9a6a9616b",
                "title": "Darryl Patak - CFO at Dayton-Phoenix Group, Inc.",
                "snippet": "CFO at Dayton-Phoenix Group, Inc. · Experience: Dayton-Phoenix Group, Inc ... Chief Financial Officer. Dayton-Phoenix Group, Inc. Jan 2020 - Present",
                "score": 100,
            },
            {
                "url": "https://www.linkedin.com/in/nicholas-frazier-6517399b",
                "title": "Nicholas Frazier - Dayton-Phoenix Group, Inc.",
                "snippet": "Experience: Dayton-Phoenix Group, Inc. · Education: Central State University · Location: Dayton ... - Negotiated profitable rate plans to meet owner's ...",
                "score": 100,
            },
            {
                "url": "https://www.linkedin.com/in/grantroot",
                "title": "Grant Root - Corporate IT Manager",
                "snippet": "Experience. Dayton-Phoenix Group, Inc. Graphic. Corporate IT Manager. Dayton ... Activities and Societies: ACM (President) Pride of Dayton UD Band Math Club.",
                "score": 100,
            },
        ],
    )
    assert rows[0]["person_name"] == "Christy Fox"
    assert rows[0]["function_bucket"] == "CEO"
    assert rows[0]["role_type"] == "executive"
    assert "Nicholas Frazier" not in [row["person_name"] for row in rows]
    assert "Grant Root" not in [row["person_name"] for row in rows]

    rows = contact_rows_for_results(
        dayton,
        [
            {
                "url": "https://www.linkedin.com/in/product-owner",
                "title": "Pat Product - Product Owner at Dayton-Phoenix Group, Inc.",
                "snippet": "Product Owner at Dayton-Phoenix Group, Inc. · Present",
                "score": 100,
            },
        ],
    )
    assert rows == []

    rows = contact_rows_for_results(
        dayton,
        [
            {
                "url": "https://www.linkedin.com/in/ceo",
                "title": "Jane CEO - Chief Executive Officer at Dayton-Phoenix Group, Inc.",
                "snippet": "Chief Executive Officer at Dayton-Phoenix Group, Inc. · Present",
                "score": 100,
            },
            {
                "url": "https://www.linkedin.com/in/vphr",
                "title": "Pat People - VP People at Dayton-Phoenix Group, Inc.",
                "snippet": "VP People at Dayton-Phoenix Group, Inc. · Present",
                "score": 95,
            },
        ],
    )
    assert [row["person_name"] for row in rows] == ["Jane CEO", "Pat People"]
    assert missing_people_role_groups(rows)[0] == "finance"


if __name__ == "__main__":
    main()
