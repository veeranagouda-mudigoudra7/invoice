from __future__ import annotations

import csv
import io
from app.schemas import ExtractedInvoice, ValidationResult


def export_invoice_to_csv(
    invoice: ExtractedInvoice, validation: ValidationResult
) -> str:
    """Export an extracted & validated invoice into a clean AP-ready CSV string."""
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")

    writer.writerow(
        [
            "vendor",
            "invoice_number",
            "date",
            "currency",
            "item_index",
            "item_description",
            "quantity",
            "unit_price",
            "line_amount",
            "subtotal",
            "tax",
            "total",
            "validation_status",
            "needs_human_review",
            "confidence_score",
            "validation_notes",
        ]
    )

    status = "VALID" if validation.is_valid else "FLAGGED_MISMATCH"
    notes = "; ".join(
        issue.message for issue in validation.issues if issue.severity in ("error", "warning")
    )
    export_date = validation.normalized_date or invoice.date or ""

    items = invoice.line_items or []
    if not items:
        writer.writerow(
            [
                invoice.vendor or "",
                invoice.invoice_number or "",
                export_date,
                invoice.currency,
                "",
                "",
                "",
                "",
                "",
                f"{invoice.subtotal:.2f}" if invoice.subtotal is not None else "",
                f"{invoice.tax:.2f}" if invoice.tax is not None else "",
                f"{invoice.total:.2f}" if invoice.total is not None else "",
                status,
                str(validation.needs_human_review).lower(),
                f"{validation.confidence_score:.2f}",
                notes,
            ]
        )
    else:
        for idx, item in enumerate(items, start=1):
            writer.writerow(
                [
                    invoice.vendor or "",
                    invoice.invoice_number or "",
                    export_date,
                    invoice.currency,
                    idx,
                    item.description,
                    f"{item.quantity:g}" if item.quantity is not None else "",
                    f"{item.unit_price:.2f}" if item.unit_price is not None else "",
                    f"{item.amount:.2f}" if item.amount is not None else "",
                    f"{invoice.subtotal:.2f}" if invoice.subtotal is not None else "",
                    f"{invoice.tax:.2f}" if invoice.tax is not None else "",
                    f"{invoice.total:.2f}" if invoice.total is not None else "",
                    status,
                    str(validation.needs_human_review).lower(),
                    f"{validation.confidence_score:.2f}",
                    notes,
                ]
            )

    return output.getvalue()
