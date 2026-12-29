import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from invoice_generator import (
    choose_from_menu,
    load_available_data,
    load_data_file,
    render_invoice,
)


class InvoiceGeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_loads_csv_and_json_and_reports_invalid_data(self) -> None:
        csv_path = self.directory / "invoices.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as data_file:
            writer = csv.DictWriter(data_file, fieldnames=["Invoice ID", "amount"])
            writer.writeheader()
            writer.writerow({"Invoice ID": "42", "amount": "125"})

        json_path = self.directory / "invoices.json"
        json_path.write_text(
            json.dumps({"invoices": [{"id": 43, "amount": 200}]}),
            encoding="utf-8",
        )
        invalid_path = self.directory / "invalid.json"
        invalid_path.write_text('{"amount": 300}', encoding="utf-8")

        paths, loaded, errors = load_available_data(self.directory)

        self.assertEqual(len(paths), 3)
        self.assertEqual(loaded[csv_path][0]["invoice_id"], "42")
        self.assertEqual(loaded[json_path][0]["invoice_id"], "43")
        self.assertIn(invalid_path, errors)

    def test_render_escapes_values_and_exposes_matching_records(self) -> None:
        template = (
            "<html><head></head><body>{{ invoice.customer }}:"
            "{% for row in records %}{{ row.amount }}{% endfor %}</body></html>"
        )
        records = [
            {"invoice_id": "42", "customer": "<Иван>", "amount": "10"},
            {"invoice_id": "42", "customer": "<Иван>", "amount": "20"},
            {"invoice_id": "99", "customer": "Другой", "amount": "30"},
        ]

        rendered = render_invoice(template, records, "42")

        self.assertIn("&lt;Иван&gt;:1020", rendered)
        self.assertIn("DejaVu Sans", rendered)
        self.assertNotIn("30", rendered)

    def test_menu_retries_invalid_choice(self) -> None:
        with (
            patch("builtins.input", side_effect=["x", "0", "2"]),
            patch("builtins.print"),
        ):
            self.assertEqual(choose_from_menu(["первый", "второй"], "Выбор"), "второй")

    def test_requires_invoice_id_field(self) -> None:
        path = self.directory / "missing-id.json"
        path.write_text(json.dumps({"amount": 10}), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "invoice_id или id"):
            load_data_file(path)


if __name__ == "__main__":
    unittest.main()
