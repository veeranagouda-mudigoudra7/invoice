from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from app.extractor import extract_invoice
from app.parser import parse_uploaded_file
from app.validator import validate_invoice

BASE_DIR = Path(__file__).resolve().parent
SAMPLES_DIR = BASE_DIR / "samples"
INVOICES_DIR = SAMPLES_DIR / "invoices"
GROUND_TRUTH_PATH = SAMPLES_DIR / "ground_truth.json"


def _norm_str(val: Any) -> str:
    if val is None:
        return ""
    return " ".join(str(val).strip().lower().split())


def _num_eq(a: Any, b: Any, tol: float = 0.01) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:
        return False
    return abs(float(a) - float(b)) <= tol


def _items_match(pred_items: List[Dict[str, Any]], gt_items: List[Dict[str, Any]]) -> bool:
    if len(pred_items) != len(gt_items):
        return False
    for p, g in zip(pred_items, gt_items):
        if _norm_str(p.get("description")) != _norm_str(g.get("description")):
            return False
        if not _num_eq(p.get("amount"), g.get("amount")):
            return False
    return True


def run_evaluation(mode: str = "auto") -> Dict[str, Any]:
    manifest = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    field_names = ["vendor", "invoice_number", "date", "currency", "tax", "total", "line_items"]
    field_hits = {k: 0 for k in field_names}
    total_fields = 0
    matched_fields = 0
    validation_hits = 0
    per_sample: List[Dict[str, Any]] = []

    for entry in manifest:
        file_path = INVOICES_DIR / entry["filename"]
        data = file_path.read_bytes()
        raw_text, source_type, _ = parse_uploaded_file(data, entry["filename"])
        extracted, method = extract_invoice(raw_text, mode=mode)
        validation = validate_invoice(extracted, raw_text)

        gt = entry["ground_truth"]
        pred_dict = extracted.model_dump()
        pred_date = validation.normalized_date or pred_dict.get("date")

        checks = {
            "vendor": _norm_str(pred_dict.get("vendor")) == _norm_str(gt.get("vendor")),
            "invoice_number": _norm_str(pred_dict.get("invoice_number")) == _norm_str(gt.get("invoice_number")),
            "date": _norm_str(pred_date) == _norm_str(gt.get("date")),
            "currency": _norm_str(pred_dict.get("currency")) == _norm_str(gt.get("currency")),
            "tax": _num_eq(pred_dict.get("tax"), gt.get("tax")),
            "total": _num_eq(pred_dict.get("total"), gt.get("total")),
            "line_items": _items_match(pred_dict.get("line_items", []), gt.get("line_items", [])),
        }

        for fname, ok in checks.items():
            total_fields += 1
            if ok:
                field_hits[fname] += 1
                matched_fields += 1

        detected_codes = {iss.code for iss in validation.issues}
        expected_codes = set(entry.get("expected_error_codes", []))
        val_ok = (
            validation.is_valid == entry["expected_valid"]
            and validation.needs_human_review == entry["expected_needs_review"]
            and expected_codes.issubset(detected_codes)
        )
        if val_ok:
            validation_hits += 1

        sample_acc = round(100.0 * sum(1 for v in checks.values() if v) / len(checks), 1)
        per_sample.append(
            {
                "id": entry["id"],
                "filename": entry["filename"],
                "format": entry["format"],
                "layout": entry["layout"],
                "method": method,
                "field_checks": checks,
                "field_accuracy_pct": sample_acc,
                "validation_ok": val_ok,
                "is_valid": validation.is_valid,
                "needs_human_review": validation.needs_human_review,
                "confidence_score": validation.confidence_score,
                "summary_banner": validation.summary_banner,
                "extracted": pred_dict,
                "raw_text": raw_text,
            }
        )

    n = len(manifest)
    overall_acc = round(100.0 * matched_fields / total_fields, 2) if total_fields else 0.0
    per_field_pct = {
        k: round(100.0 * v / n, 2) if n else 0.0 for k, v in field_hits.items()
    }
    validation_acc = round(100.0 * validation_hits / n, 2) if n else 0.0

    return {
        "total_invoices": n,
        "total_layouts": n,
        "total_fields_evaluated": total_fields,
        "matched_fields": matched_fields,
        "overall_field_accuracy_pct": overall_acc,
        "validation_accuracy_pct": validation_acc,
        "per_field_accuracy_pct": per_field_pct,
        "samples": per_sample,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate invoice extraction accuracy.")
    parser.add_argument("--mode", default="auto", choices=["auto", "local", "llm"])
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args()

    report = run_evaluation(mode=args.mode)
    if args.json:
        print(json.dumps(report, indent=2))
        return

    print(
        f"Evaluated {report['total_invoices']} invoices across {report['total_layouts']} layouts "
        f"({report['total_fields_evaluated']} fields)"
    )
    print(f"Overall Field-Level Accuracy : {report['overall_field_accuracy_pct']}%")
    print(f"Validation Flagging Accuracy : {report['validation_accuracy_pct']}%")
    print("Per-Field Accuracy:")
    for k, v in report["per_field_accuracy_pct"].items():
        print(f"  - {k:<16}: {v}%")
    print("\nSample Breakdown:")
    for s in report["samples"]:
        failed = [k for k, ok in s["field_checks"].items() if not ok]
        status = "PASS" if not failed and s["validation_ok"] else f"DIFF({','.join(failed)})"
        if not s["validation_ok"]:
            status += " [VAL_MISMATCH]"
        print(
            f"  [{s['format']:<5}] {s['id']:<32} acc={s['field_accuracy_pct']:>5}% "
            f"valid={str(s['is_valid']):<5} conf={s['confidence_score']:.2f} {status}"
        )


if __name__ == "__main__":
    main()
