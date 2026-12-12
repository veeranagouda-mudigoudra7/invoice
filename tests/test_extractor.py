from __future__ import annotations

import unittest

from app.extractor import extract_invoice
from app.prompts import build_extraction_prompt


class ExtractorTests(unittest.TestCase):
    def test_wireframe_memo_extraction(self) -> None:
        text = (
            "ACME Supplies\n"
            "Invoice INV-2041\n"
            "Date 2026-11-18\n\n"
            "Widgets x 4          40.00\n"
            "Cables x 2           15.00\n"
            "Tax                   5.50\n"
            "Total                62.00\n"
        )
        inv, method = extract_invoice(text, mode="local")
        self.assertEqual(method, "local-parser")
        self.assertEqual(inv.vendor, "ACME Supplies")
        self.assertEqual(inv.invoice_number, "INV-2041")
        self.assertEqual(inv.date, "2026-11-18")
        self.assertEqual(len(inv.line_items), 2)
        self.assertEqual(inv.line_items[0].amount, 40.00)
        self.assertEqual(inv.line_items[1].amount, 15.00)
        self.assertEqual(inv.tax, 5.50)
        self.assertEqual(inv.total, 62.00)

    def test_pipe_table_eur_extraction(self) -> None:
        text = (
            "Vendor: Nordic Cloud AB\n"
            "Invoice #: NRD-901\n"
            "Invoice Date: 12-11-2026\n"
            "Currency: EUR\n\n"
            "Description | Qty | Unit Price | Amount\n"
            "GPU Node | 2 | €150.00 | €300.00\n"
            "VAT: €60.00\n"
            "Total Due: €360.00\n"
        )
        inv, _ = extract_invoice(text, mode="local")
        self.assertEqual(inv.vendor, "Nordic Cloud AB")
        self.assertEqual(inv.currency, "EUR")
        self.assertEqual(inv.tax, 60.00)
        self.assertEqual(inv.total, 360.00)
        self.assertEqual(len(inv.line_items), 1)
        self.assertEqual(inv.line_items[0].quantity, 2.0)

    def test_llm_mode_without_key_raises(self) -> None:
        with self.assertRaises(ValueError):
            extract_invoice("ACME Supplies\nTotal 10.00", mode="llm")

    def test_prompt_contains_schema_and_text(self) -> None:
        prompt = build_extraction_prompt("Vendor: Test\nTotal: 10.00")
        self.assertIn("invoice_number", prompt)
        self.assertIn("line_items", prompt)
        self.assertIn("Vendor: Test", prompt)


if __name__ == "__main__":
    unittest.main()
