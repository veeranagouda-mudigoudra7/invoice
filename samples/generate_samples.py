from __future__ import annotations

import json
import os
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any, Dict, List

SAMPLES_DIR = Path(__file__).resolve().parent
INVOICES_DIR = SAMPLES_DIR / "invoices"


def _pdf_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("(", "\\(")
        .replace(")", "\\)")
        .encode("latin-1", errors="replace")
        .decode("latin-1")
    )


def write_simple_pdf(path: Path, lines: List[str], compress: bool = True) -> None:
    """Create a valid single-page PDF with Helvetica/Courier lines (zero external deps)."""
    content_ops = ["BT", "/F1 11 Tf", "50 750 Td", "15 TL"]
    for idx, line in enumerate(lines):
        escaped = _pdf_escape(line)
        if idx == 0:
            content_ops.append(f"({escaped}) Tj")
        else:
            content_ops.append(f"T* ({escaped}) Tj")
    content_ops.append("ET")
    stream_raw = "\n".join(content_ops).encode("latin-1")

    if compress:
        stream_data = zlib.compress(stream_raw)
        stream_dict = f"<< /Length {len(stream_data)} /Filter /FlateDecode >>"
    else:
        stream_data = stream_raw
        stream_dict = f"<< /Length {len(stream_data)} >>"

    objects: List[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
        (
            f"5 0 obj\n{stream_dict}\nstream\n".encode("latin-1")
            + stream_data
            + b"\nendstream\nendobj\n"
        ),
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))

    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    path.write_bytes(bytes(pdf))


def write_png_invoices_batch(specs: List[Dict[str, Any]]) -> None:
    """Render crisp high-DPI PNG invoice images using Pillow or Windows .NET System.Drawing."""
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore

        for spec in specs:
            lines = spec["lines"]
            width, height = 960, max(540, 120 + len(lines) * 34)
            img = Image.new("RGB", (width, height), color=(252, 252, 253))
            draw = ImageDraw.Draw(img)
            font = ImageFont.load_default()
            y = 48
            for line in lines:
                draw.text((48, y), line, fill=(20, 24, 31), font=font)
                y += 32
            img.save(spec["path"])
        return
    except ImportError:
        pass

    if sys.platform != "win32":
        raise RuntimeError("Pillow is required to generate PNG sample invoices on non-Windows OS.")

    payload_json = json.dumps(
        [{"path": str(s["path"]), "lines": s["lines"], "style": s.get("style", "clean")} for s in specs]
    )
    ps_script = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$items = $env:INVOICE_PNG_SPECS | ConvertFrom-Json
foreach ($item in $items) {
    $lines = $item.lines
    $w = 1200
    $h = [Math]::Max(680, 160 + ($lines.Count * 44))
    $bmp = New-Object System.Drawing.Bitmap($w, $h)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = [System.Drawing.Drawing2D.SmoothingMode]::AntiAlias
    $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    $bgColor = if ($item.style -eq 'receipt') { [System.Drawing.Color]::FromArgb(250, 249, 245) } else { [System.Drawing.Color]::White }
    $g.Clear($bgColor)

    $borderPen = New-Object System.Drawing.Pen([System.Drawing.Color]::FromArgb(215, 220, 228), 2)
    $g.DrawRectangle($borderPen, 24, 24, $w - 48, $h - 48)

    $fontTitle = New-Object System.Drawing.Font("Segoe UI", 24, [System.Drawing.FontStyle]::Bold)
    $fontBody = New-Object System.Drawing.Font("Segoe UI", 19, [System.Drawing.FontStyle]::Regular)
    $brushDark = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(18, 24, 32))
    $brushMuted = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(100, 110, 125))

    $y = 58
    for ($i = 0; $i -lt $lines.Count; $i++) {
        $line = [string]$lines[$i]
        $font = if ($i -eq 0) { $fontTitle } else { $fontBody }
        if ($line -match '\s{3,}') {
            $cols = [regex]::Split($line.Trim(), '\s{2,}')
            if ($cols.Count -eq 2) {
                $g.DrawString($cols[0], $font, $brushDark, 60, $y)
                $g.DrawString($cols[1], $font, $brushDark, 780, $y)
            } elseif ($cols.Count -eq 4) {
                $g.DrawString($cols[0], $font, $brushDark, 60, $y)
                $g.DrawString($cols[1], $font, $brushDark, 500, $y)
                $g.DrawString($cols[2], $font, $brushDark, 660, $y)
                $g.DrawString($cols[3], $font, $brushDark, 860, $y)
            } else {
                $g.DrawString($line, $font, $brushDark, 60, $y)
            }
        } else {
            $g.DrawString($line, $font, $brushDark, 60, $y)
        }
        $y += 46
    }

    $bmp.Save($item.path, [System.Drawing.Imaging.ImageFormat]::Png)
    $fontTitle.Dispose()
    $fontBody.Dispose()
    $brushDark.Dispose()
    $brushMuted.Dispose()
    $borderPen.Dispose()
    $g.Dispose()
    $bmp.Dispose()
}
"""
    env = os.environ.copy()
    env["INVOICE_PNG_SPECS"] = payload_json
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Failed generating PNG invoices: {proc.stderr}")


SAMPLES: List[Dict[str, Any]] = [
    {
        "id": "01_acme_supplies_mismatch",
        "filename": "01_acme_supplies_mismatch.txt",
        "format": "text",
        "layout": "Minimalist Plain Memo (Deliberate Total Mismatch)",
        "lines": [
            "ACME Supplies",
            "Invoice INV-2041",
            "Date 2026-11-18",
            "",
            "Widgets x 4          40.00",
            "Cables x 2           15.00",
            "Tax                   5.50",
            "",
            "Total                62.00",
        ],
        "ground_truth": {
            "vendor": "ACME Supplies",
            "invoice_number": "INV-2041",
            "date": "2026-11-18",
            "currency": "USD",
            "line_items": [
                {"description": "Widgets x 4", "quantity": 4.0, "unit_price": None, "amount": 40.00},
                {"description": "Cables x 2", "quantity": 2.0, "unit_price": None, "amount": 15.00},
            ],
            "subtotal": None,
            "tax": 5.50,
            "total": 62.00,
        },
        "expected_valid": False,
        "expected_error_codes": ["TOTAL_MISMATCH"],
    },
    {
        "id": "02_northstar_cloud_saas",
        "filename": "02_northstar_cloud_saas.pdf",
        "format": "pdf",
        "layout": "Pipe-Delimited SaaS Billing PDF",
        "lines": [
            "NorthStar Cloud Inc.",
            "TAX INVOICE",
            "Invoice No: NSC-88412",
            "Invoice Date: 2026-11-01",
            "Bill To: Meridian Analytics LLC",
            "",
            "Description | Qty | Unit Price | Amount",
            "Compute Cluster Pro | 3 | $120.00 | $360.00",
            "Managed Postgres 50GB | 1 | $85.00 | $85.00",
            "Object Storage 2TB | 2 | $22.50 | $45.00",
            "",
            "Subtotal: $490.00",
            "Sales Tax: $39.20",
            "Total Due: $529.20",
        ],
        "ground_truth": {
            "vendor": "NorthStar Cloud Inc.",
            "invoice_number": "NSC-88412",
            "date": "2026-11-01",
            "currency": "USD",
            "line_items": [
                {"description": "Compute Cluster Pro", "quantity": 3.0, "unit_price": 120.00, "amount": 360.00},
                {"description": "Managed Postgres 50GB", "quantity": 1.0, "unit_price": 85.00, "amount": 85.00},
                {"description": "Object Storage 2TB", "quantity": 2.0, "unit_price": 22.50, "amount": 45.00},
            ],
            "subtotal": 490.00,
            "tax": 39.20,
            "total": 529.20,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "03_bistro_pos_receipt",
        "filename": "03_bistro_pos_receipt.png",
        "format": "image",
        "style": "receipt",
        "layout": "Thermal POS Retail Receipt PNG",
        "lines": [
            "Copper Kettle Bistro",
            "Receipt # R-45091",
            "Date: 2026-11-12",
            "----------------------------------------",
            "2x Espresso Latte @ 4.50            9.00",
            "1x Almond Croissant @ 4.25          4.25",
            "3x Sparkling Water @ 2.50           7.50",
            "----------------------------------------",
            "Subtotal                           20.75",
            "Sales Tax                           1.66",
            "Total                              22.41",
        ],
        "ground_truth": {
            "vendor": "Copper Kettle Bistro",
            "invoice_number": "R-45091",
            "date": "2026-11-12",
            "currency": "USD",
            "line_items": [
                {"description": "Espresso Latte", "quantity": 2.0, "unit_price": 4.50, "amount": 9.00},
                {"description": "Almond Croissant", "quantity": 1.0, "unit_price": 4.25, "amount": 4.25},
                {"description": "Sparkling Water", "quantity": 3.0, "unit_price": 2.50, "amount": 7.50},
            ],
            "subtotal": 20.75,
            "tax": 1.66,
            "total": 22.41,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "04_apex_consulting_hours",
        "filename": "04_apex_consulting_hours.pdf",
        "format": "pdf",
        "layout": "Consulting Timesheet PDF (MM/DD/YYYY)",
        "lines": [
            "Apex Advisory Partners",
            "Invoice Number: APX-2026-09",
            "Issue Date: 11/04/2026",
            "Payment Terms: Net 30",
            "",
            "Frontend Architecture (12 hrs @ $125.00/hr)   1500.00",
            "API Security Audit (6 hrs @ $150.00/hr)        900.00",
            "Documentation Handoff (4 hrs @ $90.00/hr)      360.00",
            "",
            "Subtotal                                      2760.00",
            "Tax                                              0.00",
            "Amount Due                                    2760.00",
        ],
        "ground_truth": {
            "vendor": "Apex Advisory Partners",
            "invoice_number": "APX-2026-09",
            "date": "2026-11-04",
            "currency": "USD",
            "line_items": [
                {"description": "Frontend Architecture", "quantity": 12.0, "unit_price": 125.00, "amount": 1500.00},
                {"description": "API Security Audit", "quantity": 6.0, "unit_price": 150.00, "amount": 900.00},
                {"description": "Documentation Handoff", "quantity": 4.0, "unit_price": 90.00, "amount": 360.00},
            ],
            "subtotal": 2760.00,
            "tax": 0.00,
            "total": 2760.00,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "05_eurotech_vat_mismatch",
        "filename": "05_eurotech_vat_mismatch.txt",
        "format": "text",
        "layout": "European EUR VAT Invoice (Deliberate Total Mismatch)",
        "lines": [
            "Billed By: EuroTech GmbH",
            "Invoice #: EU-77401",
            "Dated: 03-Dec-2026",
            "Currency: EUR",
            "",
            "Item                        Qty    Unit Price    Amount",
            "Industrial Sensor Pack       4        EUR 180.00  720.00",
            "DIN Rail Controller          2        EUR 240.00  480.00",
            "",
            "Subtotal                                         1200.00",
            "VAT                                               240.00",
            "Grand Total                                      1490.00",
        ],
        "ground_truth": {
            "vendor": "EuroTech GmbH",
            "invoice_number": "EU-77401",
            "date": "2026-12-03",
            "currency": "EUR",
            "line_items": [
                {"description": "Industrial Sensor Pack", "quantity": 4.0, "unit_price": 180.00, "amount": 720.00},
                {"description": "DIN Rail Controller", "quantity": 2.0, "unit_price": 240.00, "amount": 480.00},
            ],
            "subtotal": 1200.00,
            "tax": 240.00,
            "total": 1490.00,
        },
        "expected_valid": False,
        "expected_error_codes": ["TOTAL_MISMATCH"],
    },
    {
        "id": "06_metro_office_supply",
        "filename": "06_metro_office_supply.png",
        "format": "image",
        "layout": "Corporate Multi-Column Supply Invoice PNG",
        "lines": [
            "Metro Office Depot",
            "Invoice No: MOD-3190",
            "Invoice Date: 2026-10-28",
            "",
            "Description                Qty   Unit Price    Amount",
            "Ergonomic Desk Chair        2        245.00    490.00",
            "A4 Copy Paper Case          5         32.00    160.00",
            "USB-C Docking Station       3         95.00    285.00",
            "",
            "Subtotal                                       935.00",
            "Sales Tax                                       74.80",
            "Total                                         1009.80",
        ],
        "ground_truth": {
            "vendor": "Metro Office Depot",
            "invoice_number": "MOD-3190",
            "date": "2026-10-28",
            "currency": "USD",
            "line_items": [
                {"description": "Ergonomic Desk Chair", "quantity": 2.0, "unit_price": 245.00, "amount": 490.00},
                {"description": "A4 Copy Paper Case", "quantity": 5.0, "unit_price": 32.00, "amount": 160.00},
                {"description": "USB-C Docking Station", "quantity": 3.0, "unit_price": 95.00, "amount": 285.00},
            ],
            "subtotal": 935.00,
            "tax": 74.80,
            "total": 1009.80,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "07_quickship_logistics_line_err",
        "filename": "07_quickship_logistics.pdf",
        "format": "pdf",
        "layout": "Freight & Logistics PDF (Deliberate Line-Item Math Error)",
        "lines": [
            "QuickShip Freight Solutions",
            "Inv #: QSF-5021",
            "Issued: 2026-11-19",
            "",
            "Pallet Freight Zone 4        3     85.00      245.00",
            "Fuel Surcharge               1     42.00       42.00",
            "Liftgate Delivery            1     65.00       65.00",
            "",
            "Subtotal                                      352.00",
            "Tax                                            28.16",
            "Balance Due                                   380.16",
        ],
        "ground_truth": {
            "vendor": "QuickShip Freight Solutions",
            "invoice_number": "QSF-5021",
            "date": "2026-11-19",
            "currency": "USD",
            "line_items": [
                {"description": "Pallet Freight Zone 4", "quantity": 3.0, "unit_price": 85.00, "amount": 245.00},
                {"description": "Fuel Surcharge", "quantity": 1.0, "unit_price": 42.00, "amount": 42.00},
                {"description": "Liftgate Delivery", "quantity": 1.0, "unit_price": 65.00, "amount": 65.00},
            ],
            "subtotal": 352.00,
            "tax": 28.16,
            "total": 380.16,
        },
        "expected_valid": False,
        "expected_error_codes": ["LINE_ITEM_MATH_MISMATCH"],
    },
    {
        "id": "08_greenleaf_hardware",
        "filename": "08_greenleaf_hardware.txt",
        "format": "text",
        "layout": "Inline @ Multiplication Memo",
        "lines": [
            "Vendor: Greenleaf Hardware Co.",
            "Inv # GH-9902",
            "Date: Nov 22, 2026",
            "",
            "2x Steel Mounting Bracket @ 14.50 = 29.00",
            "4x Heavy Duty Caster @ 18.00 = 72.00",
            "1x Torque Wrench Kit @ 64.00 = 64.00",
            "",
            "Tax: 13.20",
            "Total: 178.20",
        ],
        "ground_truth": {
            "vendor": "Greenleaf Hardware Co.",
            "invoice_number": "GH-9902",
            "date": "2026-11-22",
            "currency": "USD",
            "line_items": [
                {"description": "Steel Mounting Bracket", "quantity": 2.0, "unit_price": 14.50, "amount": 29.00},
                {"description": "Heavy Duty Caster", "quantity": 4.0, "unit_price": 18.00, "amount": 72.00},
                {"description": "Torque Wrench Kit", "quantity": 1.0, "unit_price": 64.00, "amount": 64.00},
            ],
            "subtotal": None,
            "tax": 13.20,
            "total": 178.20,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "09_london_design_studio",
        "filename": "09_london_design_studio.pdf",
        "format": "pdf",
        "layout": "UK Agency GBP Invoice PDF",
        "lines": [
            "Thames Design Studio Ltd",
            "Invoice No: TDS-1044",
            "Invoice Date: 15-10-2026",
            "Currency: GBP",
            "",
            "Brand Identity Refresh | 1 | £1200.00 | £1200.00",
            "Iconography Package | 1 | £350.00 | £350.00",
            "",
            "Subtotal: £1550.00",
            "VAT: £310.00",
            "Net Payable: £1860.00",
        ],
        "ground_truth": {
            "vendor": "Thames Design Studio Ltd",
            "invoice_number": "TDS-1044",
            "date": "2026-10-15",
            "currency": "GBP",
            "line_items": [
                {"description": "Brand Identity Refresh", "quantity": 1.0, "unit_price": 1200.00, "amount": 1200.00},
                {"description": "Iconography Package", "quantity": 1.0, "unit_price": 350.00, "amount": 350.00},
            ],
            "subtotal": 1550.00,
            "tax": 310.00,
            "total": 1860.00,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "10_civic_utilities_bill",
        "filename": "10_civic_utilities_bill.png",
        "format": "image",
        "layout": "Municipal Utility Statement PNG",
        "lines": [
            "Civic Water & Power Authority",
            "Bill No: CWP-66208",
            "Bill Date: 2026-11-30",
            "",
            "Base Service Connection             28.00",
            "Water Usage (14 units @ $3.20)      44.80",
            "Stormwater Maintenance              12.50",
            "",
            "Subtotal                            85.30",
            "Tax                                  4.27",
            "Amount Due                          89.57",
        ],
        "ground_truth": {
            "vendor": "Civic Water & Power Authority",
            "invoice_number": "CWP-66208",
            "date": "2026-11-30",
            "currency": "USD",
            "line_items": [
                {"description": "Base Service Connection", "quantity": None, "unit_price": None, "amount": 28.00},
                {"description": "Water Usage", "quantity": 14.0, "unit_price": 3.20, "amount": 44.80},
                {"description": "Stormwater Maintenance", "quantity": None, "unit_price": None, "amount": 12.50},
            ],
            "subtotal": 85.30,
            "tax": 4.27,
            "total": 89.57,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "11_summit_catering_mismatch",
        "filename": "11_summit_catering_mismatch.png",
        "format": "image",
        "layout": "Event Catering PNG (Deliberate Total Mismatch)",
        "lines": [
            "Summit Event Catering",
            "Invoice #: SEC-218",
            "Date: 2026-12-01",
            "",
            "Executive Lunch Boxes x 20         320.00",
            "Artisan Beverage Service           100.00",
            "",
            "Tax                                 33.60",
            "Total                              463.60",
        ],
        "ground_truth": {
            "vendor": "Summit Event Catering",
            "invoice_number": "SEC-218",
            "date": "2026-12-01",
            "currency": "USD",
            "line_items": [
                {"description": "Executive Lunch Boxes x 20", "quantity": 20.0, "unit_price": None, "amount": 320.00},
                {"description": "Artisan Beverage Service", "quantity": None, "unit_price": None, "amount": 100.00},
            ],
            "subtotal": None,
            "tax": 33.60,
            "total": 463.60,
        },
        "expected_valid": False,
        "expected_error_codes": ["TOTAL_MISMATCH"],
    },
    {
        "id": "12_indotech_software_inr",
        "filename": "12_indotech_software_inr.txt",
        "format": "text",
        "layout": "Indian GST Software Services INR Invoice",
        "lines": [
            "From: IndoTech Systems Pvt Ltd",
            "Invoice Number: IND-2026-411",
            "Date: 2026-11-25",
            "Currency: INR",
            "",
            "API Integration Sprint        1    15000.00   15000.00",
            "QA Automation Suite           1     5000.00    5000.00",
            "",
            "Subtotal                                      20000.00",
            "GST                                            3600.00",
            "Invoice Total                                 23600.00",
        ],
        "ground_truth": {
            "vendor": "IndoTech Systems Pvt Ltd",
            "invoice_number": "IND-2026-411",
            "date": "2026-11-25",
            "currency": "INR",
            "line_items": [
                {"description": "API Integration Sprint", "quantity": 1.0, "unit_price": 15000.00, "amount": 15000.00},
                {"description": "QA Automation Suite", "quantity": 1.0, "unit_price": 5000.00, "amount": 5000.00},
            ],
            "subtotal": 20000.00,
            "tax": 3600.00,
            "total": 23600.00,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "13_artisan_print_missing_fields",
        "filename": "13_artisan_print_missing_fields.txt",
        "format": "text",
        "layout": "Unstructured Email Paste (Missing Invoice # & Invalid Date)",
        "lines": [
            "Artisan Print Works",
            "Date: Nov 2026",
            "",
            "Vinyl Banner Printing x 3          135.00",
            "Foam Board Mounting x 5             75.00",
            "Sales Tax                           16.80",
            "Total                              226.80",
        ],
        "ground_truth": {
            "vendor": "Artisan Print Works",
            "invoice_number": None,
            "date": "Nov 2026",
            "currency": "USD",
            "line_items": [
                {"description": "Vinyl Banner Printing x 3", "quantity": 3.0, "unit_price": None, "amount": 135.00},
                {"description": "Foam Board Mounting x 5", "quantity": 5.0, "unit_price": None, "amount": 75.00},
            ],
            "subtotal": None,
            "tax": 16.80,
            "total": 226.80,
        },
        "expected_valid": True,
        "expected_needs_review": True,
        "expected_error_codes": ["MISSING_REQUIRED_FIELD", "INVALID_DATE_FORMAT"],
    },
    {
        "id": "14_velox_auto_repair",
        "filename": "14_velox_auto_repair.pdf",
        "format": "pdf",
        "layout": "Automotive Service & Parts PDF",
        "lines": [
            "Velox Fleet Maintenance",
            "Invoice No: VLX-772",
            "Invoice Date: 2026-11-15",
            "",
            "Diagnostic Labor (3 hrs @ $110.00/hr)   330.00",
            "Ceramic Brake Pad Set x 2              140.00",
            "Shop Supplies                           18.00",
            "",
            "Subtotal                               488.00",
            "Sales Tax                               39.04",
            "Total                                  527.04",
        ],
        "ground_truth": {
            "vendor": "Velox Fleet Maintenance",
            "invoice_number": "VLX-772",
            "date": "2026-11-15",
            "currency": "USD",
            "line_items": [
                {"description": "Diagnostic Labor", "quantity": 3.0, "unit_price": 110.00, "amount": 330.00},
                {"description": "Ceramic Brake Pad Set x 2", "quantity": 2.0, "unit_price": None, "amount": 140.00},
                {"description": "Shop Supplies", "quantity": None, "unit_price": None, "amount": 18.00},
            ],
            "subtotal": 488.00,
            "tax": 39.04,
            "total": 527.04,
        },
        "expected_valid": True,
        "expected_error_codes": [],
    },
    {
        "id": "15_coastal_medical_mismatch",
        "filename": "15_coastal_medical_mismatch.png",
        "format": "image",
        "layout": "Medical Lab Supply PNG (Deliberate Overcharge Mismatch)",
        "lines": [
            "Coastal Diagnostics Lab",
            "Invoice No: CDL-9045",
            "Date: 2026-12-05",
            "",
            "Sterile Swab Box           4     45.00     180.00",
            "Reagent Vial Pack          2     65.00     130.00",
            "",
            "Tax                                          0.00",
            "Total Due                                  325.00",
        ],
        "ground_truth": {
            "vendor": "Coastal Diagnostics Lab",
            "invoice_number": "CDL-9045",
            "date": "2026-12-05",
            "currency": "USD",
            "line_items": [
                {"description": "Sterile Swab Box", "quantity": 4.0, "unit_price": 45.00, "amount": 180.00},
                {"description": "Reagent Vial Pack", "quantity": 2.0, "unit_price": 65.00, "amount": 130.00},
            ],
            "subtotal": None,
            "tax": 0.00,
            "total": 325.00,
        },
        "expected_valid": False,
        "expected_error_codes": ["TOTAL_MISMATCH"],
    },
]


def generate_all() -> None:
    INVOICES_DIR.mkdir(parents=True, exist_ok=True)
    png_batch: List[Dict[str, Any]] = []
    manifest: List[Dict[str, Any]] = []

    for idx, sample in enumerate(SAMPLES):
        out_path = INVOICES_DIR / sample["filename"]
        fmt = sample["format"]
        if fmt == "text":
            out_path.write_text("\n".join(sample["lines"]) + "\n", encoding="utf-8")
        elif fmt == "pdf":
            write_simple_pdf(out_path, sample["lines"], compress=(idx % 2 == 1))
        elif fmt == "image":
            png_batch.append(
                {
                    "path": out_path,
                    "lines": sample["lines"],
                    "style": sample.get("style", "clean"),
                }
            )

        manifest.append(
            {
                "id": sample["id"],
                "filename": sample["filename"],
                "format": sample["format"],
                "layout": sample["layout"],
                "expected_valid": sample["expected_valid"],
                "expected_needs_review": sample.get(
                    "expected_needs_review", not sample["expected_valid"]
                ),
                "expected_error_codes": sample["expected_error_codes"],
                "ground_truth": sample["ground_truth"],
            }
        )

    if png_batch:
        write_png_invoices_batch(png_batch)

    gt_path = SAMPLES_DIR / "ground_truth.json"
    gt_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Generated {len(SAMPLES)} sample invoices in {INVOICES_DIR}")
    print(f"Wrote ground truth manifest to {gt_path}")


if __name__ == "__main__":
    generate_all()
