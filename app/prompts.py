from __future__ import annotations

import json
from app.schemas import ExtractedInvoice

SYSTEM_PROMPT = """You are a precision Accounts Payable (AP) data extraction engine.
Your job is to convert messy, unstructured invoice or receipt text into a single strictly valid JSON object matching the fixed schema below.

Rules:
1. Output ONLY valid JSON — no markdown code fences, no commentary, no trailing text.
2. Preserve numbers accurately as printed on the document; NEVER silently fix math errors or recalculate a printed total to match line items. The validation layer handles arithmetic checks separately.
3. Normalize `date` to `YYYY-MM-DD` when unambiguous; if ambiguous or unparseable, return the raw date string as printed (or null if missing).
4. Use `null` for missing scalar fields (`vendor`, `invoice_number`, `date`, `subtotal`, `tax`, `total`). Do not fabricate values.
5. Extract every line item in reading order. For each item, include `description`, `quantity` (if present, else null), `unit_price` (if present, else null), and `amount`.
6. Ignore shipping/handling or discount lines only if they are already reflected, OR include explicit fee/shipping/discount items as line items (discounts as negative amounts) so line items reconcile cleanly.
7. Detect currency (`USD`, `EUR`, `GBP`, `INR`, etc.; default `USD` if `$` or unspecified).
"""


def build_extraction_prompt(raw_text: str) -> str:
    schema_json = json.dumps(ExtractedInvoice.model_json_schema(), indent=2)
    return (
        f"{SYSTEM_PROMPT}\n"
        f"JSON Schema:\n{schema_json}\n\n"
        f"Raw Invoice / Receipt Text:\n"
        f"\"\"\"\n{raw_text.strip()}\n\"\"\"\n\n"
        f"Return the extracted JSON object:"
    )
