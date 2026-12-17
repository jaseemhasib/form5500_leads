import os
import tempfile
import unittest

from lead_miner.config_query import (
    company_output_columns,
    load_query_config,
    validate_filters,
    validate_output,
)
from lead_miner.geo import filter_rows_by_zip_radius, resolve_msa_center


class ConfigQueryTests(unittest.TestCase):
    def test_validates_filter_aliases(self):
        validate_filters(
            {
                "state": "CA",
                "location": {"city": "San Diego", "state": "CA"},
                "naics": ["5415"],
                "emp_min": 50,
                "emp_max": 500,
                "assets_min": 1000000,
                "assets_per_employee_min": 25000,
                "limit": 25,
            }
        )

    def test_rejects_unknown_output_source(self):
        with self.assertRaises(ValueError):
            validate_output({"columns": [{"source": "DROP TABLE companies"}]})

    def test_company_output_columns_preserve_labels(self):
        columns = company_output_columns(
            {
                "columns": [
                    {"source": "sponsor_name", "label": "company_name"},
                    {"source": "plan_assets_per_employee", "label": "avg_asset_info"},
                ]
            }
        )
        self.assertEqual(
            columns,
            [
                ("sponsor_name", "company_name"),
                ("plan_assets_per_employee", "avg_asset_info"),
            ],
        )

    def test_loads_yaml_config(self):
        with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as handle:
            handle.write(
                """
run_id: unit-test
filters:
  location:
    city: San Diego
    state: CA
  naics: ["5415"]
output:
  include_contacts: true
  columns:
    - source: sponsor_name
      label: company_name
"""
            )
            path = handle.name
        try:
            config = load_query_config(path)
            self.assertEqual(config.run_id, "unit-test")
            self.assertTrue(config.output["include_contacts"])
        finally:
            os.unlink(path)


class GeoTests(unittest.TestCase):
    def test_resolves_msa_alias(self):
        center = resolve_msa_center("NYC")
        self.assertEqual(center["name"], "New York City")
        self.assertIn("NY", center["states"])

    def test_filters_rows_by_zip_radius(self):
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as handle:
            handle.write("zip,lat,lon\n10001,40.7506,-73.9972\n90001,33.9739,-118.2487\n")
            path = handle.name
        try:
            rows = [
                {"ein": "1", "zip": "10001", "plan_assets_per_employee": 100},
                {"ein": "2", "zip": "90001", "plan_assets_per_employee": 200},
            ]
            center = {"lat": 40.7128, "lon": -74.0060}
            filtered = filter_rows_by_zip_radius(rows, center, 10, csv_path=path)
            self.assertEqual([row["ein"] for row in filtered], ["1"])
            self.assertIn("distance_miles", filtered[0])
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
