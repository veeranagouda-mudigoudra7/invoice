from __future__ import annotations

import re
from datetime import datetime
from typing import List, Optional, Tuple

from app.schemas import ExtractedInvoice, ValidationIssue, ValidationResult

SUM_TOLERANCE = 0.02

DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%Y.%m.%d",
    "%d.%m.%Y",
]


def normalize_date(raw_date: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Parse common invoice date strings and return (iso_date, error_reason)."""
    if not raw_date or not raw_date.strip():
        return None, "missing"

    cleaned = raw_date.strip()
    # Strip ordinal suffixes like 1st, 2nd, 3rd, 18th
    cleaned = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned)

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        try:
            datetime.strptime(cleaned, "%Y-%m-%d")
            return cleaned, None
        except ValueError:
            return None, f"Invalid calendar date: {raw_date}"

    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(cleaned, fmt)
            return dt.strftime("%Y-%m-%d"), None
        except ValueError:
            continue

    return None, f"Unrecognized date format '{raw_date}' (expected YYYY-MM-DD)"


def _round2(value: float) -> float:
    return round(value + 1e-9 if value >= 0 else value - 1e-9, 2)


def validate_invoice(
    invoice: ExtractedInvoice, raw_text: Optional[str] = None
) -> ValidationResult:
    """Run rule-based validation checks and compute a confidence score."""
    issues: List[ValidationIssue] = []
    confidence = 1.0

    # 1. Missing required fields
    required_scalars = [
        ("vendor", invoice.vendor, 0.15, "error"),
        ("invoice_number", invoice.invoice_number, 0.12, "warning"),
        ("date", invoice.date, 0.10, "warning"),
        ("total", invoice.total, 0.25, "error"),
    ]
    for field_name, val, penalty, severity in required_scalars:
        is_missing = val is None or (isinstance(val, str) and not val.strip())
        if is_missing:
            confidence -= penalty
            issues.append(
                ValidationIssue(
                    code="MISSING_REQUIRED_FIELD",
                    severity=severity,
                    field=field_name,
                    message=f"Required field '{field_name}' is missing.",
                )
            )

    if not invoice.line_items:
        confidence -= 0.20
        issues.append(
            ValidationIssue(
                code="EMPTY_LINE_ITEMS",
                severity="warning",
                field="line_items",
                message="No line items were extracted from the invoice.",
            )
        )

    # 2. Date format validation
    normalized_date: Optional[str] = None
    if invoice.date and invoice.date.strip():
        normalized_date, date_err = normalize_date(invoice.date)
        if date_err:
            confidence -= 0.10
            issues.append(
                ValidationIssue(
                    code="INVALID_DATE_FORMAT",
                    severity="warning",
                    field="date",
                    message=date_err,
                    expected="YYYY-MM-DD",
                    actual=invoice.date,
                )
            )
        elif normalized_date != invoice.date.strip():
            issues.append(
                ValidationIssue(
                    code="DATE_NORMALIZED",
                    severity="info",
                    field="date",
                    message=f"Date '{invoice.date}' normalized to '{normalized_date}'.",
                    expected=normalized_date,
                    actual=invoice.date,
                )
            )

    # 3. Line-item arithmetic checks (qty * unit_price == amount)
    items_sum = 0.0
    items_with_amounts = 0
    for idx, item in enumerate(invoice.line_items, start=1):
        if item.amount is None:
            confidence -= 0.08
            issues.append(
                ValidationIssue(
                    code="MISSING_LINE_ITEM_AMOUNT",
                    severity="warning",
                    field=f"line_items[{idx - 1}].amount",
                    message=f"Line item #{idx} ('{item.description}') is missing an amount.",
                )
            )
            continue

        items_with_amounts += 1
        items_sum += float(item.amount)

        if item.quantity is not None and item.unit_price is not None:
            expected_item_amt = _round2(float(item.quantity) * float(item.unit_price))
            diff = abs(expected_item_amt - float(item.amount))
            if diff > SUM_TOLERANCE:
                confidence -= 0.12
                issues.append(
                    ValidationIssue(
                        code="LINE_ITEM_MATH_MISMATCH",
                        severity="error",
                        field=f"line_items[{idx - 1}].amount",
                        message=(
                            f"Line item '{item.description}': "
                            f"{item.quantity:g} x {item.unit_price:.2f} = {expected_item_amt:.2f}, "
                            f"but line amount reads {item.amount:.2f}."
                        ),
                        expected=f"{expected_item_amt:.2f}",
                        actual=f"{item.amount:.2f}",
                    )
                )

    computed_items_sum = _round2(items_sum) if items_with_amounts > 0 else None
    tax_val = float(invoice.tax) if invoice.tax is not None else 0.0

    # 4. Subtotal check (if subtotal explicitly stated alongside line items)
    if invoice.subtotal is not None and computed_items_sum is not None:
        sub_diff = abs(computed_items_sum - float(invoice.subtotal))
        if sub_diff > SUM_TOLERANCE:
            confidence -= 0.12
            issues.append(
                ValidationIssue(
                    code="SUBTOTAL_MISMATCH",
                    severity="warning",
                    field="subtotal",
                    message=(
                        f"Line items sum to {computed_items_sum:.2f}, "
                        f"but printed subtotal reads {invoice.subtotal:.2f}."
                    ),
                    expected=f"{computed_items_sum:.2f}",
                    actual=f"{invoice.subtotal:.2f}",
                )
            )

    # 5. Grand total check: items_sum + tax == total
    computed_expected_total: Optional[float] = None
    total_discrepancy: Optional[float] = None
    summary_banner: Optional[str] = None

    if computed_items_sum is not None:
        computed_expected_total = _round2(computed_items_sum + tax_val)
    elif invoice.subtotal is not None:
        computed_expected_total = _round2(float(invoice.subtotal) + tax_val)

    if invoice.total is not None and computed_expected_total is not None:
        total_discrepancy = _round2(float(invoice.total) - computed_expected_total)
        if abs(total_discrepancy) > SUM_TOLERANCE:
            confidence -= 0.30
            banner_msg = (
                f"Mismatch: items plus tax = {computed_expected_total:.2f}, "
                f"total reads {float(invoice.total):.2f}"
            )
            summary_banner = banner_msg
            issues.append(
                ValidationIssue(
                    code="TOTAL_MISMATCH",
                    severity="error",
                    field="total",
                    message=banner_msg,
                    expected=f"{computed_expected_total:.2f}",
                    actual=f"{float(invoice.total):.2f}",
                )
            )

    # 6. Negative total sanity check
    if invoice.total is not None and invoice.total < 0:
        confidence -= 0.15
        issues.append(
            ValidationIssue(
                code="NEGATIVE_TOTAL",
                severity="warning",
                field="total",
                message=f"Total is negative ({invoice.total:.2f}); verify if credit memo.",
            )
        )

    # 7. Raw text sanity check (very short or sparse text reduces confidence)
    if raw_text is not None and len(raw_text.strip()) < 25:
        confidence -= 0.10
        issues.append(
            ValidationIssue(
                code="SPARSE_SOURCE_TEXT",
                severity="warning",
                field="raw_text",
                message="Source text is unusually short; verify extraction completeness.",
            )
        )

    confidence = round(max(0.05, min(1.0, confidence)), 2)
    if confidence >= 0.85:
        confidence_level = "high"
    elif confidence >= 0.60:
        confidence_level = "medium"
    else:
        confidence_level = "low"

    has_error = any(i.severity == "error" for i in issues)
    has_warning = any(i.severity == "warning" for i in issues)
    needs_human_review = has_error or has_warning or confidence_level != "high"

    if summary_banner is None and has_error:
        first_err = next(i for i in issues if i.severity == "error")
        summary_banner = first_err.message
    elif summary_banner is None and has_warning:
        first_warn = next(i for i in issues if i.severity == "warning")
        summary_banner = first_warn.message

    return ValidationResult(
        is_valid=not has_error,
        needs_human_review=needs_human_review,
        confidence_score=confidence,
        confidence_level=confidence_level,
        computed_items_sum=computed_items_sum,
        computed_expected_total=computed_expected_total,
        total_discrepancy=total_discrepancy,
        normalized_date=normalized_date,
        issues=issues,
        summary_banner=summary_banner,
    )
