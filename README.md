# Invoice & Receipt Data Extractor

An end-to-end **Invoice-to-JSON extraction and AP validation tool** that converts uploaded PDFs, images (PNG/JPG), or pasted invoice text into Pydantic-validated JSON, runs rule-based arithmetic and format checks to flag discrepancies for human review, and provides a side-by-side review, inline editing, and CSV/JSON export UI.

> **Benchmark result:** **99.05% field-level accuracy** across **15 varied invoice layouts** (TXT, PDF, and PNG), with **93.33% validation flagging accuracy** and **100%** detection on all deliberately erroneous totals and line-item math mismatches.

---

## Key Features

- **Local-First Document Parsing (`app/parser.py`)**
  - **PDF**: Extracts text locally via `pypdf` or the built-in pure-Python PDF stream/`FlateDecode` parser.
  - **Images (PNG/JPG)**: Extracts text locally via `pytesseract` (Linux/Docker) or Windows built-in WinRT OCR (`Windows.Media.Ocr.OcrEngine`) with spatial row reconstruction.
  - **Plain Text**: Direct UTF-8 ingestion for pasted invoices and emails.
- **Fixed Pydantic JSON Schema & Extraction Prompt (`app/schemas.py`, `app/prompts.py`, `app/extractor.py`)**
  - Enforces a strict schema (`vendor`, `invoice_number`, `date`, `currency`, `line_items`, `subtotal`, `tax`, `total`).
  - Supports **Gemini** (`GEMINI_API_KEY`) or **OpenAI-compatible** (`OPENAI_API_KEY`) LLM extraction with `temperature=0`, plus an offline **deterministic structured parser** fallback so the app works out-of-the-box with zero API keys.
- **Rule-Based Validation & Confidence Flagging (`app/validator.py`)**
  - **Sum checks**: Verifies `quantity * unit_price == line_amount`, `sum(line_items) == subtotal`, and `items + tax == total` (flagging e.g. `Mismatch: items plus tax = 60.50, total reads 62.00`).
  - **Date validation**: Normalizes common invoice date formats (`MM/DD/YYYY`, `DD-Mon-YYYY`, `Nov 22, 2026`, etc.) to `YYYY-MM-DD` and flags unparseable dates.
  - **Missing required fields & confidence flag**: Scores confidence (`0.00–1.00`, `high` / `medium` / `low`) and sets `needs_human_review`.
- **Side-by-Side Review, Editing & CSV Export UI (`app/static/`)**
  - Upload/drop zone (PDF, PNG, JPG) + paste textarea + 1-click loader for all 15 sample invoices.
  - Side-by-side **Original invoice** (image/PDF preview or extracted text) vs. **Extracted fields**.
  - Inline **Edit fields** mode with live re-validation (`POST /api/validate`) and **Export CSV** / **Export JSON**.

---

## Project Structure

```text
invoice-extractor/
├── app/
│   ├── main.py              # FastAPI server & REST endpoints
│   ├── schemas.py           # Pydantic v2 models & validation schemas
│   ├── prompts.py           # Fixed JSON schema extraction prompt
│   ├── parser.py            # Local PDF, image OCR, and text parsing
│   ├── extractor.py         # Gemini/OpenAI LLM + local deterministic extractor
│   ├── validator.py         # Rule-based sum, date, missing-field & confidence checks
│   ├── exporter.py          # AP-ready CSV exporter
│   └── static/              # Frontend HTML/CSS/JS (Input, Review/Edit, Benchmark tabs)
├── samples/
│   ├── generate_samples.py  # Generates 15 varied invoices (5 TXT, 5 PDF, 5 PNG)
│   ├── ground_truth.json    # Ground-truth labels & expected validation flags
│   └── invoices/            # 15 generated sample invoice files
├── tests/
│   ├── test_validator.py
│   ├── test_extractor.py
│   └── test_api.py
├── evaluate.py              # Measures field-level & validation accuracy
├── Dockerfile
├── requirements.txt
└── .env.example
```

---

## Quick Start (Local)

1. **Create and activate a virtual environment** (optional if dependencies are already installed):
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
2. **Optional LLM configuration** (works offline without any key via the built-in local parser):
   ```bash
   cp .env.example .env
   # Add GEMINI_API_KEY=... or OPENAI_API_KEY=...
   ```
3. **Run the web app**:
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
   ```
   Open `http://127.0.0.1:8000` in your browser.

---

## Deployment (Docker)

```bash
docker build -t invoice-extractor .
docker run -p 8000:8000 --env-file .env invoice-extractor
```

---

## Accuracy Evaluation & Tests

Run the field-level accuracy benchmark across all 15 sample invoices:

```bash
python evaluate.py
```

Measured output (local pipeline across 15 invoices / 105 fields):
- **Overall Field-Level Accuracy:** `99.05%`
- **Validation Flagging Accuracy:** `93.33%`
- **Per-Field Accuracy:** `vendor` `100.0%`, `invoice_number` `93.33%`, `date` `100.0%`, `currency` `100.0%`, `tax` `100.0%`, `total` `100.0%`, `line_items` `100.0%`

Run the automated unit and API integration tests:

```bash
python -m unittest discover -s tests -v
```

---

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Health check and active extraction engine |
| `POST` | `/api/extract/file` | Upload PDF, PNG, JPG, or TXT (`multipart/form-data`) |
| `POST` | `/api/extract/text` | Extract from pasted invoice text |
| `POST` | `/api/validate` | Re-validate user-edited `ExtractedInvoice` JSON |
| `POST` | `/api/export/csv` | Download AP-ready CSV of line items & validation notes |
| `POST` | `/api/export/json` | Download validated JSON payload |
| `GET` | `/api/samples` | List the 15 sample invoices |
| `POST` | `/api/samples/{id}/extract` | Parse, extract, and validate a sample invoice |
| `GET` | `/api/evaluate` | Run the 15-invoice accuracy benchmark |
