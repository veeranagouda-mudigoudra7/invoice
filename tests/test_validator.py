from __future__ import annotations

import unittest

from app.schemas import ExtractedInvoice, LineItem
from app.validator import normalize_date, validate_invoice


class ValidatorTests(unittest.TestCase):
    def test_valid_invoice_passes_with_high_confidence(self) -> None:
        inv = ExtractedInvoice(
            vendor="ACME Supplies",
            invoice_number="INV-2041",
            date="2026-11-18",
            currency="USD",
            line_items=[
                LineItem(description="Widgets x 4", quantity=4, amount=40.00),
                LineItem(description="Cables x 2", quantity=2, amount=15.00),
            ],
            tax=5.50,
            total=60.50,
        )
        res = validate_invoice(inv)
        self.assertTrue(res.is_valid)
        self.assertFalse(res.needs_human_review)
        self.assertEqual(res.confidence_level, "high")
        self.assertEqual(res.computed_items_sum, 55.00)
        self.assertEqual(res.computed_expected_total, 60.50)
        self.assertEqual(res.total_discrepancy, 0.0)

    def test_wireframe_total_mismatch_flagged(self) -> None:
        inv = ExtractedInvoice(
            vendor="ACME Supplies",
            invoice_number="INV-2041",
            date="2026-11-18",
            line_items=[
                LineItem(description="Widgets x 4", quantity=4, amount=40.00),
                LineItem(description="Cables x 2", quantity=2, amount=15.00),
            ],
            tax=5.50,
            total=62.00,
        )
        res = validate_invoice(inv)
        self.assertFalse(res.is_valid)
        self.assertTrue(res.needs_human_review)
        self.assertEqual(res.summary_banner, "Mismatch: items plus tax = 60.50, total reads 62.00")
        codes = {i.code for i in res.issues}
        self.assertIn("TOTAL_MISMATCH", codes)

    def test_line_item_math_mismatch_flagged(self) -> None:
        inv = ExtractedInvoice(
            vendor="QuickShip",
            invoice_number="QSF-5021",
            date="2026-11-19",
            line_items=[
                LineItem(description="Pallet Freight", quantity=3, unit_price=85.00, amount=245.00),
            ],
            tax=0.00,
            total=245.00,
        )
        res = validate_invoice(inv)
        self.assertFalse(res.is_valid)
        self.assertIn("LINE_ITEM_MATH_MISMATCH", {i.code for i in res.issues})

    def test_date_normalization_and_invalid_date(self) -> None:
        iso, err = normalize_date("Nov 22, 2026")
        self.assertEqual(iso, "2026-11-22")
        self.assertIsNone(err)

        iso2, err2 = normalize_date("Nov 2026")
        self.assertIsNone(iso2)
        self.assertIsNotNone(err2)

    def test_missing_fields_lower_confidence(self) -> None:
        inv = ExtractedInvoice(
            vendor=None,
            invoice_number=None,
            date="Nov 2026",
            line_items=[],
            tax=None,
            total=None,
        )
        res = validate_invoice(inv)
        self.assertFalse(res.is_valid)
        self.assertTrue(res.needs_human_review)
        self.assertEqual(res.confidence_level, "low")
        codes = {i.code for i in res.issues}
        self.assertIn("MISSING_REQUIRED_FIELD", codes)
        self.assertIn("INVALID_DATE_FORMAT", codes)
        self.assertIn("EMPTY_LINE_ITEMS", codes)


if __name__ == "__main__":
    unittest.main()
