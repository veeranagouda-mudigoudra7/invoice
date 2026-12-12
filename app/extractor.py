from __future__ import annotations

import json
import os
import re
from typing import List, Optional, Tuple

import requests

from app.prompts import SYSTEM_PROMPT, build_extraction_prompt
from app.schemas import ExtractedInvoice, LineItem

CURRENCY_MAP = {
    "$": "USD",
    "USD": "USD",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
    "₹": "INR",
    "INR": "INR",
    "CAD": "CAD",
    "AUD": "AUD",
}

AMOUNT_TOKEN_RE = re.compile(
    r"(?:^|[\s|$€£₹=])([-+]?(?:[$€£₹]\s*)?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)(?=\s*$|\s*[A-Z]{3}\b|\s*\||\s{2,})"
)

SUMMARY_KEYWORDS = (
    "subtotal",
    "sub-total",
    "sub total",
    "tax",
    "vat",
    "gst",
    "hst",
    "sales tax",
    "total",
    "grand total",
    "amount due",
    "balance due",
    "total due",
    "invoice total",
    "net payable",
    "amount paid",
    "paid",
    "change",
)

HEADER_SKIP_WORDS = (
    "description",
    "item",
    "qty",
    "quantity",
    "unit price",
    "rate",
    "price",
    "amount",
    "line total",
)

NON_VENDOR_HEADERS = {
    "invoice",
    "tax invoice",
    "commercial invoice",
    "receipt",
    "sales receipt",
    "bill",
    "statement",
    "billing statement",
    "original invoice",
    "purchase order",
}


def _parse_number(token: str) -> Optional[float]:
    if token is None:
        return None
    cleaned = token.strip()
    cleaned = re.sub(r"[$€£₹,\s]", "", cleaned)
    cleaned = re.sub(r"^(USD|EUR|GBP|INR|CAD|AUD)", "", cleaned, flags=re.IGNORECASE).strip()
    if not cleaned:
        return None
    # Handle accounting parentheses ($12.00) -> -12.00
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    try:
        return float(cleaned)
    except ValueError:
        return None


def _detect_currency(text: str) -> str:
    for code in ("EUR", "GBP", "INR", "CAD", "AUD", "USD"):
        if re.search(rf"\b{code}\b", text, re.IGNORECASE):
            return code
    if "€" in text:
        return "EUR"
    if "£" in text:
        return "GBP"
    if "₹" in text:
        return "INR"
    return "USD"


def _extract_vendor(lines: List[str]) -> Optional[str]:
    for line in lines[:12]:
        m = re.match(
            r"^(?:vendor|merchant|supplier|seller|billed\s+by|from|company)\s*[:\-]\s*(.+)$",
            line,
            re.IGNORECASE,
        )
        if m:
            val = m.group(1).strip(" |-\t")
            if val:
                return val

    for line in lines[:8]:
        low = line.lower().strip(" :-|#*=")
        if not low:
            continue
        if low in NON_VENDOR_HEADERS:
            continue
        if re.match(r"^(invoice|receipt|bill\s+to|ship\s+to|date|issued|due\s+date|inv\b|tel|phone|email|www\.|http)", low):
            continue
        if re.fullmatch(r"[\d\s\-/.,:#]+", low):
            continue
        if re.search(r"@|\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b", low):
            continue
        # Strip trailing "| INVOICE" or "- Receipt"
        cleaned = re.sub(r"\s*[|\-–]\s*(tax\s+)?(invoice|receipt)$", "", line, flags=re.IGNORECASE).strip()
        if cleaned and cleaned.lower() not in NON_VENDOR_HEADERS:
            return cleaned
    return None


def _extract_invoice_number(text: str) -> Optional[str]:
    patterns = [
        r"(?:invoice\s*(?:no\.?|number|#)|inv\s*(?:no\.?|#)|receipt\s*(?:no\.?|#)|bill\s*(?:no\.?|#)|reference\s*(?:no\.?|#)|ref\s*#)\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-_/]{1,30})",
        r"\bInvoice\s+([A-Z]{1,6}-\d{2,10})\b",
        r"\bReceipt\s+#?\s*([A-Z0-9\-]{3,20})\b",
    ]
    for pat in patterns:
        for m in re.finditer(pat, text, re.IGNORECASE):
            cand = m.group(1).strip(" .,:;")
            low = cand.lower()
            if low in ("date", "total", "due", "to", "from", "number", "no", "amount", "tax"):
                continue
            if re.search(r"\d", cand):
                return cand
    return None


def _extract_date(text: str) -> Optional[str]:
    date_val_pat = (
        r"(\d{4}[-/\.]\d{1,2}[-/\.]\d{1,2}"
        r"|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}"
        r"|\d{1,2}(?:st|nd|rd|th)?[-\s]+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*[-\s,]+\d{2,4}"
        r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})"
    )
    labeled_patterns = [
        rf"(?:invoice\s+date|issue\s+date|issued(?:\s+on)?|bill\s+date|receipt\s+date|dated?)\s*[:\-]?\s*{date_val_pat}",
    ]
    for pat in labeled_patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return m.group(1).strip()

    # Fallback: capture raw labeled date even if format is invalid/partial (e.g. "Date: Nov 2026")
    raw_label_m = re.search(
        r"^(?:invoice\s+date|issue\s+date|issued(?:\s+on)?|bill\s+date|receipt\s+date|date)\s*[:\-]\s*(.+)$",
        text,
        re.IGNORECASE | re.MULTILINE,
    )
    if raw_label_m:
        cand = raw_label_m.group(1).strip()
        if cand:
            return cand

    # Fallback: skip lines starting with "Due" and pick first standalone date
    for line in text.splitlines()[:18]:
        if re.match(r"^\s*due\b", line, re.IGNORECASE):
            continue
        m = re.search(date_val_pat, line, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return None


def _rightmost_amount(line: str) -> Optional[float]:
    # Strip trailing currency code like "USD"
    s = re.sub(r"\s+(?:USD|EUR|GBP|INR|CAD|AUD)\s*$", "", line.strip(), flags=re.IGNORECASE)
    # Match money value at end of line (optional $, €, £, ₹, optional negative or parentheses)
    m = re.search(
        r"(\(?[-+]?\s*(?:[$€£₹]\s*)?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?\)?|\(?[-+]?\s*(?:[$€£₹]\s*)?\d+(?:\.\d{1,2})?\)?)\s*$",
        s,
    )
    if not m:
        return None
    return _parse_number(m.group(1))


def _is_summary_line(line: str) -> Optional[str]:
    low = line.strip().lower()
    # Match label before separator or rightmost amount
    if re.match(r"^(?:items?\s+)?sub[\s\-]?total\b", low):
        return "subtotal"
    if re.match(r"^(?:sales\s+tax|vat|gst|hst|tax)\b", low):
        return "tax"
    if re.match(
        r"^(?:grand\s+total|total\s+due|amount\s+due|balance\s+due|invoice\s+total|net\s+payable|total\s+amount|total)\b",
        low,
    ):
        return "total"
    if re.search(r"(?:^|\|\s*)(?:sub[\s\-]?total)\s*[:\-|]", low):
        return "subtotal"
    if re.search(r"(?:^|\|\s*)(?:sales\s+tax|vat|gst|hst|tax)\b[^a-z]*[:\-|]?", low) and not re.search(r"\btax\s+id\b", low):
        if _rightmost_amount(line) is not None and not re.search(r"\bx\s+\d", low):
            return "tax"
    if re.search(r"(?:^|\|\s*)(?:grand\s+total|total\s+due|amount\s+due|balance\s+due|invoice\s+total|total)\s*[:\-|]?", low):
        if _rightmost_amount(line) is not None:
            return "total"
    return None


def _is_table_header(line: str) -> bool:
    low = line.lower()
    hits = sum(1 for w in HEADER_SKIP_WORDS if re.search(rf"\b{re.escape(w)}\b", low))
    return hits >= 2


def _is_metadata_line(line: str) -> bool:
    low = line.strip().lower()
    if re.match(
        r"^(?:vendor|merchant|supplier|seller|billed\s+by|from|bill\s+to|ship\s+to|customer|client|"
        r"invoice\s*(?:no|number|#)|inv\s*(?:no|#)|receipt\s*(?:no|#)|po\s*(?:no|#)|order\s*(?:no|#)|"
        r"date|invoice\s+date|issued|due\s+date|payment\s+terms|terms|status|email|phone|tel|address|tax\s+id|"
        r"notes?|memo|thank\s+you|amount\s+paid|payment\s+method|card\s+ending|iban|swift|account)",
        low,
    ):
        return True
    if re.fullmatch(r"[-=_*.\s|]{3,}", low):
        return True
    return False


def _parse_line_item(line: str) -> Optional[LineItem]:
    raw = line.strip()
    if not raw or _is_table_header(raw) or _is_metadata_line(raw) or _is_summary_line(raw):
        return None

    # Pattern A: Pipe-separated or tab-separated or multi-space columns
    if "|" in raw:
        cols = [c.strip() for c in raw.split("|") if c.strip()]
    elif "\t" in raw:
        cols = [c.strip() for c in raw.split("\t") if c.strip()]
    else:
        cols = [c.strip() for c in re.split(r"\s{2,}", raw) if c.strip()]

    if len(cols) >= 3:
        # Check if last column is an amount
        amt = _parse_number(cols[-1])
        if amt is not None:
            if len(cols) >= 4:
                # Could be [Desc, Qty, UnitPrice, Amount] or [Qty, Desc, UnitPrice, Amount]
                q1 = _parse_number(cols[1])
                up = _parse_number(cols[2])
                q0 = _parse_number(cols[0])
                if q1 is not None and up is not None:
                    return LineItem(
                        description=cols[0],
                        quantity=q1,
                        unit_price=up,
                        amount=amt,
                    )
                if q0 is not None and up is not None:
                    return LineItem(
                        description=cols[1],
                        quantity=q0,
                        unit_price=up,
                        amount=amt,
                    )
            if len(cols) == 3:
                # [Desc, Qty, Amount] or [Qty, Desc, Amount]
                q1 = _parse_number(cols[1])
                q0 = _parse_number(cols[0])
                if q1 is not None and not re.search(r"[$€£₹]", cols[1]):
                    return LineItem(description=cols[0], quantity=q1, amount=amt)
                if q0 is not None and not re.search(r"[$€£₹]", cols[0]):
                    return LineItem(description=cols[1], quantity=q0, amount=amt)

    # Pattern B: "<qty> x <desc> @ <unit_price> [=] <amount>" (also tolerate OCR 'lx' for '1x')
    m = re.match(
        r"^(\d+(?:\.\d+)?|[lI])\s*[xX]\s+(.+?)\s+@\s*([$€£₹]?\s*\d[\d,]*(?:\.\d{1,2})?)(?:\s*=?\s*|\s+)([$€£₹]?\s*\d[\d,]*(?:\.\d{1,2})?)\s*$",
        raw,
    )
    if m:
        q_tok = "1" if m.group(1) in ("l", "I") else m.group(1)
        qty = _parse_number(q_tok)
        desc = m.group(2).strip()
        up = _parse_number(m.group(3))
        amt = _parse_number(m.group(4))
        if amt is not None:
            return LineItem(description=desc, quantity=qty, unit_price=up, amount=amt)

    # Pattern C: "<desc> (<qty> hrs/units @ $<rate>)  <amount>"
    m = re.match(
        r"^(.+?)\s*\(\s*(\d+(?:\.\d+)?)\s*(?:hrs?|hours?|units?|pcs?|days?)?\s*@\s*([$€£₹]?\s*\d[\d,]*(?:\.\d{1,2})?)(?:/\w+)?\s*\)\s+([$€£₹]?\s*-?\d[\d,]*(?:\.\d{1,2})?)\s*$",
        raw,
        re.IGNORECASE,
    )
    if m:
        desc = m.group(1).strip(" -:")
        qty = _parse_number(m.group(2))
        up = _parse_number(m.group(3))
        amt = _parse_number(m.group(4))
        if amt is not None:
            return LineItem(description=desc, quantity=qty, unit_price=up, amount=amt)

    # Pattern D: "<desc> x <qty>   <amount>" (wireframe style: "Widgets x 4   40.00")
    m = re.match(
        r"^(.+?)\s+[xX×]\s*(\d+(?:\.\d+)?)\s+([$€£₹]?\s*-?\d[\d,]*(?:\.\d{1,2})?)\s*$",
        raw,
    )
    if m:
        desc = f"{m.group(1).strip()} x {m.group(2)}"
        qty = _parse_number(m.group(2))
        amt = _parse_number(m.group(3))
        if amt is not None:
            return LineItem(description=desc, quantity=qty, amount=amt)

    # Pattern E: "<desc>   <qty>   <unit_price>   <amount>" separated by single spaces at tail
    m = re.match(
        r"^([A-Za-z][A-Za-z0-9\s\-/&(),.'\"]+?)\s+(\d+(?:\.\d+)?)\s+([$€£₹]?\d[\d,]*\.\d{2})\s+([$€£₹]?\d[\d,]*\.\d{2})\s*$",
        raw,
    )
    if m:
        desc = m.group(1).strip()
        qty = _parse_number(m.group(2))
        up = _parse_number(m.group(3))
        amt = _parse_number(m.group(4))
        if amt is not None:
            return LineItem(description=desc, quantity=qty, unit_price=up, amount=amt)

    # Pattern F: "<desc>   <amount>" (requires >= 2 spaces or currency/decimal at end)
    m = re.match(
        r"^([A-Za-z][A-Za-z0-9\s\-/&(),.'\"#%]+?)(?:\s{2,}|\s*[:\-]\s*|\s+(?=[$€£₹]?-?\d[\d,]*\.\d{2}\s*$))(\(?[-+]?\s*(?:[$€£₹]\s*)?\d{1,3}(?:,\d{3})*\.\d{2}\)?|\(?[-+]?\s*(?:[$€£₹]\s*)?\d+\.\d{2}\)?)\s*(?:USD|EUR|GBP|INR|CAD|AUD)?$",
        raw,
    )
    if m:
        desc = m.group(1).strip(" .:-")
        amt = _parse_number(m.group(2))
        # Avoid false positives on postal codes, phone numbers, dates
        if amt is not None and len(desc) >= 2 and not re.search(r"\b(?:zip|tel|fax|street|ave|blvd|road)\b", desc, re.IGNORECASE):
            return LineItem(description=desc, amount=amt)

    return None


def extract_local(raw_text: str) -> ExtractedInvoice:
    """Deterministic structured invoice extractor for offline/fallback operation."""
    # Gentle OCR cleanup for spaced decimal dots like "245 .00" -> "245.00"
    cleaned_text = re.sub(r"(\d)\s+\.(\d{2})\b", r"\1.\2", raw_text)
    lines = [ln.rstrip() for ln in cleaned_text.splitlines() if ln.strip()]
    currency = _detect_currency(cleaned_text)
    vendor = _extract_vendor(lines)
    invoice_number = _extract_invoice_number(cleaned_text)
    date_str = _extract_date(cleaned_text)

    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    line_items: List[LineItem] = []

    for line in lines:
        summary_kind = _is_summary_line(line)
        if summary_kind:
            amt = _rightmost_amount(line)
            if amt is not None:
                if summary_kind == "subtotal":
                    subtotal = amt
                elif summary_kind == "tax":
                    tax = amt
                elif summary_kind == "total":
                    total = amt
            continue

        item = _parse_line_item(line)
        if item is not None:
            line_items.append(item)

    return ExtractedInvoice(
        vendor=vendor,
        invoice_number=invoice_number,
        date=date_str,
        currency=currency,
        line_items=line_items,
        subtotal=subtotal,
        tax=tax,
        total=total,
    )


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _extract_with_gemini(raw_text: str, api_key: str) -> ExtractedInvoice:
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    prompt = build_extraction_prompt(raw_text)
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.0,
            "responseMimeType": "application/json",
        },
    }
    resp = requests.post(url, json=payload, timeout=45)
    resp.raise_for_status()
    data = resp.json()
    text_out = data["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(_strip_json_fences(text_out))
    return ExtractedInvoice.model_validate(parsed)


def _extract_with_openai(raw_text: str, api_key: str) -> ExtractedInvoice:
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    url = f"{base_url}/chat/completions"
    prompt = build_extraction_prompt(raw_text)
    payload = {
        "model": model,
        "temperature": 0.0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    resp = requests.post(url, json=payload, headers=headers, timeout=45)
    resp.raise_for_status()
    data = resp.json()
    text_out = data["choices"][0]["message"]["content"]
    parsed = json.loads(_strip_json_fences(text_out))
    return ExtractedInvoice.model_validate(parsed)


def extract_invoice(raw_text: str, mode: str = "auto") -> Tuple[ExtractedInvoice, str]:
    """Extract structured invoice JSON using configured LLM or local deterministic parser."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    if mode == "local":
        return extract_local(raw_text), "local-parser"

    if mode == "llm" and not gemini_key and not openai_key:
        raise ValueError(
            "LLM mode requested, but neither GEMINI_API_KEY nor OPENAI_API_KEY is configured."
        )

    if gemini_key:
        try:
            return _extract_with_gemini(raw_text, gemini_key), "gemini-llm"
        except Exception:
            if mode == "llm":
                raise

    if openai_key:
        try:
            return _extract_with_openai(raw_text, openai_key), "openai-llm"
        except Exception:
            if mode == "llm":
                raise

    return extract_local(raw_text), "local-parser"
