from __future__ import annotations

import subprocess
import sys
import time
import unittest
from pathlib import Path

import requests

ROOT_DIR = Path(__file__).resolve().parent.parent
SAMPLES_DIR = ROOT_DIR / "samples" / "invoices"


class ApiIntegrationTests(unittest.TestCase):
    proc: subprocess.Popen[str]
    base_url = "http://127.0.0.1:18923"

    @classmethod
    def setUpClass(cls) -> None:
        cls.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "18923",
                "--log-level",
                "warning",
            ],
            cwd=str(ROOT_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(40):
            try:
                r = requests.get(f"{cls.base_url}/api/health", timeout=1)
                if r.status_code == 200:
                    return
            except requests.RequestException:
                pass
            time.sleep(0.2)
        raise RuntimeError("Uvicorn test server failed to start within timeout")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.proc.terminate()
        try:
            cls.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cls.proc.kill()

    def test_health_and_frontend_served(self) -> None:
        r_ui = requests.get(f"{self.base_url}/", timeout=5)
        self.assertEqual(r_ui.status_code, 200)
        self.assertIn("Invoice Data Extractor", r_ui.text)

        r_health = requests.get(f"{self.base_url}/api/health", timeout=5)
        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_health.json()["status"], "ok")

    def test_extract_text_validate_edit_and_export_csv(self) -> None:
        raw_text = (
            "ACME Supplies\nInvoice INV-2041\nDate 2026-11-18\n"
            "Widgets x 4  40.00\nCables x 2  15.00\nTax  5.50\nTotal  62.00\n"
        )
        resp = requests.post(
            f"{self.base_url}/api/extract/text",
            json={"text": raw_text, "mode": "local"},
            timeout=10,
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertFalse(payload["validation"]["is_valid"])
        self.assertIn("60.50", payload["validation"]["summary_banner"])

        # Human edits total to 60.50 and re-validates
        edited = payload["extracted"]
        edited["total"] = 60.50
        val_resp = requests.post(
            f"{self.base_url}/api/validate",
            json={"extracted": edited, "raw_text": raw_text},
            timeout=10,
        )
        self.assertEqual(val_resp.status_code, 200)
        self.assertTrue(val_resp.json()["is_valid"])

        csv_resp = requests.post(
            f"{self.base_url}/api/export/csv",
            json={"extracted": edited, "raw_text": raw_text},
            timeout=10,
        )
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("text/csv", csv_resp.headers["content-type"])
        self.assertIn("ACME Supplies,INV-2041,2026-11-18,USD,1,Widgets x 4", csv_resp.text)

    def test_upload_pdf_and_png_files(self) -> None:
        pdf_path = SAMPLES_DIR / "02_northstar_cloud_saas.pdf"
        with pdf_path.open("rb") as f:
            r_pdf = requests.post(
                f"{self.base_url}/api/extract/file",
                files={"file": (pdf_path.name, f, "application/pdf")},
                data={"mode": "local"},
                timeout=15,
            )
        self.assertEqual(r_pdf.status_code, 200)
        d_pdf = r_pdf.json()
        self.assertEqual(d_pdf["source_type"], "pdf")
        self.assertEqual(d_pdf["extracted"]["invoice_number"], "NSC-88412")
        self.assertTrue(d_pdf["validation"]["is_valid"])

        png_path = SAMPLES_DIR / "11_summit_catering_mismatch.png"
        with png_path.open("rb") as f:
            r_png = requests.post(
                f"{self.base_url}/api/extract/file",
                files={"file": (png_path.name, f, "image/png")},
                data={"mode": "local"},
                timeout=20,
            )
        self.assertEqual(r_png.status_code, 200)
        d_png = r_png.json()
        self.assertEqual(d_png["source_type"], "image")
        self.assertFalse(d_png["validation"]["is_valid"])
        self.assertIn("453.60", d_png["validation"]["summary_banner"])

    def test_samples_and_evaluate_endpoints(self) -> None:
        r_list = requests.get(f"{self.base_url}/api/samples", timeout=5)
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(len(r_list.json()), 15)

        r_eval = requests.get(f"{self.base_url}/api/evaluate", timeout=30)
        self.assertEqual(r_eval.status_code, 200)
        bm = r_eval.json()
        self.assertEqual(bm["total_invoices"], 15)
        self.assertGreaterEqual(bm["overall_field_accuracy_pct"], 95.0)


if __name__ == "__main__":
    unittest.main()
