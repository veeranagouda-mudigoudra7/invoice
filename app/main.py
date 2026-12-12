from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.exporter import export_invoice_to_csv
from app.extractor import extract_invoice
from app.parser import parse_uploaded_file
from app.prompts import build_extraction_prompt
from app.schemas import (
    ExtractionResponse,
    TextExtractRequest,
    ValidateEditRequest,
    ValidationResult,
)
from app.validator import validate_invoice

load_dotenv()

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
STATIC_DIR = APP_DIR / "static"
SAMPLES_DIR = ROOT_DIR / "samples"
INVOICES_DIR = SAMPLES_DIR / "invoices"
GROUND_TRUTH_PATH = SAMPLES_DIR / "ground_truth.json"

app = FastAPI(
    title="Invoice & Receipt Data Extractor",
    description="Parse PDF/image/text invoices into validated JSON with rule-based mismatch detection and CSV export.",
    version="1.0.0",
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
def health() -> Dict[str, Any]:
    gemini_key = bool(os.getenv("GEMINI_API_KEY", "").strip())
    openai_key = bool(os.getenv("OPENAI_API_KEY", "").strip())
    provider = "gemini" if gemini_key else ("openai" if openai_key else "local-parser")
    return {
        "status": "ok",
        "llm_configured": gemini_key or openai_key,
        "active_provider": provider,
    }


@app.post("/api/extract/file", response_model=ExtractionResponse)
async def extract_from_file(
    file: UploadFile = File(...),
    mode: str = Form("auto"),
) -> ExtractionResponse:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    filename = file.filename or "invoice.txt"
    try:
        raw_text, source_type, preview_data_url = parse_uploaded_file(data, filename)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Failed to parse file locally: {exc}") from exc

    if not raw_text.strip():
        raise HTTPException(
            status_code=422,
            detail="No readable text could be extracted from the uploaded file.",
        )

    try:
        extracted, method = extract_invoice(raw_text, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Extraction failed: {exc}") from exc

    validation = validate_invoice(extracted, raw_text)
    return ExtractionResponse(
        extraction_id=str(uuid.uuid4())[:8],
        source_type=source_type,
        filename=filename,
        raw_text=raw_text,
        extraction_method=method,
        extracted=extracted,
        validation=validation,
        preview_data_url=preview_data_url,
    )


@app.post("/api/extract/text", response_model=ExtractionResponse)
def extract_from_text(req: TextExtractRequest) -> ExtractionResponse:
    raw_text = req.text.strip()
    if not raw_text:
        raise HTTPException(status_code=400, detail="Invoice text cannot be empty.")

    try:
        extracted, method = extract_invoice(raw_text, mode=req.mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Extraction failed: {exc}") from exc

    validation = validate_invoice(extracted, raw_text)
    return ExtractionResponse(
        extraction_id=str(uuid.uuid4())[:8],
        source_type="text",
        filename=None,
        raw_text=raw_text,
        extraction_method=method,
        extracted=extracted,
        validation=validation,
        preview_data_url=None,
    )


@app.post("/api/validate", response_model=ValidationResult)
def revalidate_edited_fields(req: ValidateEditRequest) -> ValidationResult:
    return validate_invoice(req.extracted, req.raw_text)


@app.post("/api/export/csv")
def export_csv(req: ValidateEditRequest) -> Response:
    validation = validate_invoice(req.extracted, req.raw_text)
    csv_body = export_invoice_to_csv(req.extracted, validation)
    inv_no = (req.extracted.invoice_number or "invoice").replace("/", "-")
    filename = f"{inv_no}_extracted.csv"
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/export/json")
def export_json(req: ValidateEditRequest) -> Response:
    validation = validate_invoice(req.extracted, req.raw_text)
    payload = {
        "extracted": req.extracted.model_dump(),
        "validation": validation.model_dump(),
    }
    inv_no = (req.extracted.invoice_number or "invoice").replace("/", "-")
    filename = f"{inv_no}_extracted.json"
    return Response(
        content=json.dumps(payload, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/prompt-preview")
def prompt_preview(text: str = "") -> Dict[str, str]:
    sample_text = text.strip() or (
        "ACME Supplies\nInvoice INV-2041\nDate 2026-11-18\n"
        "Widgets x 4  40.00\nCables x 2  15.00\nTax  5.50\nTotal  62.00"
    )
    return {"prompt": build_extraction_prompt(sample_text)}


@app.get("/api/samples")
def list_samples() -> List[Dict[str, Any]]:
    if not GROUND_TRUTH_PATH.exists():
        return []
    manifest = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    return [
        {
            "id": m["id"],
            "filename": m["filename"],
            "format": m["format"],
            "layout": m["layout"],
            "expected_valid": m["expected_valid"],
            "expected_needs_review": m["expected_needs_review"],
        }
        for m in manifest
    ]


@app.post("/api/samples/{sample_id}/extract", response_model=ExtractionResponse)
def extract_sample(sample_id: str, mode: str = "auto") -> ExtractionResponse:
    if not GROUND_TRUTH_PATH.exists():
        raise HTTPException(status_code=404, detail="Sample manifest not found.")
    manifest = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    entry = next((m for m in manifest if m["id"] == sample_id), None)
    if not entry:
        raise HTTPException(status_code=404, detail=f"Sample '{sample_id}' not found.")

    file_path = INVOICES_DIR / entry["filename"]
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Sample file missing on disk.")

    data = file_path.read_bytes()
    raw_text, source_type, preview_data_url = parse_uploaded_file(data, entry["filename"])
    extracted, method = extract_invoice(raw_text, mode=mode)
    validation = validate_invoice(extracted, raw_text)
    return ExtractionResponse(
        extraction_id=f"sample-{sample_id[:8]}",
        source_type=source_type,
        filename=entry["filename"],
        raw_text=raw_text,
        extraction_method=method,
        extracted=extracted,
        validation=validation,
        preview_data_url=preview_data_url,
    )


@app.get("/api/evaluate")
def run_benchmark(mode: str = "auto") -> Dict[str, Any]:
    from evaluate import run_evaluation

    return run_evaluation(mode=mode)
