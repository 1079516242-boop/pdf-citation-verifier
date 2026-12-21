import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from pdf_citation_verifier.cli import (
    EXIT_ERROR,
    EXIT_OK,
    EXIT_UNVERIFIED,
    main,
    parse_page_spec,
)

try:
    import pypdf  # noqa: F401

    HAS_PYPDF = True
except ImportError:  # pragma: no cover
    HAS_PYPDF = False

from pdf_factory import make_pdf_bytes

SAMPLE_TEXT = (
    "1.1 The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date.\f"
    "2.1 The Customer's obli-\ngations shall survive termination for five (5) years."
)
CLAIMS = [
    {"id": "ok", "page": 1, "quote": "The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date."},
    {"id": "hyphen", "page": 2, "quote": "The Customer's obligations shall survive termination for five (5) years."},
    {"id": "wrong", "page": 1, "quote": "obligations shall survive termination"},
    {"id": "fake", "page": 2, "quote": "The Customer shall pay a late fee of two percent per month."},
]


def run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.doc = self.root / "sample.txt"
        self.doc.write_text(SAMPLE_TEXT, encoding="utf-8")
        self.claims = self.root / "claims.json"
        self.claims.write_text(json.dumps({"claims": CLAIMS}), encoding="utf-8")

    def tearDown(self):
        self.tempdir.cleanup()

    def test_check_verified_returns_zero(self):
        code, out, err = run_cli(["check", str(self.doc), "--quote", "deliver the Deliverables"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("VERIFIED", out)
        self.assertIn("page 1", out)
        self.assertEqual(err, "")

    def test_check_json(self):
        code, out, _ = run_cli(
            ["check", str(self.doc), "--quote", "deliver the Deliverables", "--page", "1", "--json"]
        )
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(out)
        self.assertEqual(payload["results"][0]["status"], "verified")
        self.assertEqual(payload["results"][0]["expected_page"], 1)

    def test_check_not_found_and_wrong_page_return_one(self):
        code, out, _ = run_cli(["check", str(self.doc), "--quote", "apples and oranges"])
        self.assertEqual(code, EXIT_UNVERIFIED)
        self.assertIn("NOT FOUND", out)
        code, out, _ = run_cli(["check", str(self.doc), "--quote", "survive termination", "--page", "1"])
        self.assertEqual(code, EXIT_UNVERIFIED)
        self.assertIn("WRONG PAGE", out)
        self.assertIn("page 2", out)

    def test_check_case_sensitive_flag(self):
        code, _, _ = run_cli(["check", str(self.doc), "--quote", "the supplier shall deliver"])
        self.assertEqual(code, EXIT_OK)
        code, _, _ = run_cli(
            ["check", str(self.doc), "--quote", "the supplier shall deliver", "--case-sensitive"]
        )
        self.assertEqual(code, EXIT_UNVERIFIED)

    def test_batch_text_stdout_and_exit_codes(self):
        code, out, _ = run_cli(["batch", str(self.doc), str(self.claims)])
        self.assertEqual(code, EXIT_UNVERIFIED)
        self.assertIn("[OK] ok", out)
        self.assertIn("[OK] hyphen", out)
        self.assertIn("[PAGE?] wrong", out)
        self.assertIn("[MISS] fake", out)
        code, out, _ = run_cli(["batch", str(self.doc), str(self.claims), "--allow-unverified"])
        self.assertEqual(code, EXIT_OK)

    def test_batch_markdown_file(self):
        output = self.root / "reports" / "out.md"
        code, out, _ = run_cli(
            ["batch", str(self.doc), str(self.claims), "--output", str(output)]
        )
        self.assertEqual(code, EXIT_UNVERIFIED)
        self.assertTrue(output.exists())
        self.assertIn("Wrote md report", out)
        text = output.read_text(encoding="utf-8")
        self.assertIn("# Citation Verification Report", text)
        self.assertIn("`hyphen` - verified", text)

    def test_batch_json_and_html_formats(self):
        json_out = self.root / "report.json"
        code, _, _ = run_cli(
            ["batch", str(self.doc), str(self.claims), "-o", str(json_out), "--allow-unverified"]
        )
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(json_out.read_text(encoding="utf-8"))
        self.assertEqual(payload["summary"]["total"], 4)
        self.assertEqual(payload["summary"]["verified"], 2)

        html_out = self.root / "report.html"
        code, _, _ = run_cli(
            ["batch", str(self.doc), str(self.claims), "-o", str(html_out), "--report", "html", "--allow-unverified"]
        )
        self.assertEqual(code, EXIT_OK)
        self.assertTrue(html_out.read_text(encoding="utf-8").startswith("<!DOCTYPE html>"))

    def test_batch_all_verified_returns_zero_without_flag(self):
        verified = self.root / "verified.jsonl"
        verified.write_text(
            json.dumps({"id": "a", "quote": "deliver the Deliverables"}) + "\n",
            encoding="utf-8",
        )
        code, out, _ = run_cli(["batch", str(self.doc), str(verified), "--format", "auto"])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("1 claim(s): 1 verified", out)

    def test_batch_reports_bad_claims_file(self):
        bad = self.root / "bad.json"
        bad.write_text("[not json", encoding="utf-8")
        code, _, err = run_cli(["batch", str(self.doc), str(bad)])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("error:", err)

    def test_extract_pages(self):
        code, out, _ = run_cli(["extract", str(self.doc), "--pages", "2"])
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(out)
        self.assertEqual([page["page"] for page in payload["pages"]], [2])
        self.assertIn("survive termination", payload["pages"][0]["text"])

    def test_extract_all_pages_to_file(self):
        output = self.root / "pages.json"
        code, out, _ = run_cli(["extract", str(self.doc), "-o", str(output)])
        self.assertEqual(code, EXIT_OK)
        self.assertIn("Wrote extracted text for 2 page(s)", out)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["page_count"], 2)
        self.assertEqual(len(payload["pages"]), 2)

    def test_info(self):
        code, out, _ = run_cli(["info", str(self.doc)])
        self.assertEqual(code, EXIT_OK)
        payload = json.loads(out)
        self.assertEqual(payload["page_count"], 2)
        self.assertEqual(payload["pages"][0]["page"], 1)
        self.assertEqual(len(payload["sha256"]), 64)

    def test_errors_return_two(self):
        code, _, err = run_cli(["check", str(self.root / "missing.txt"), "--quote", "x"])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("file not found", err)

        unsupported = self.root / "data.csv"
        unsupported.write_text("a,b", encoding="utf-8")
        code, _, err = run_cli(["info", str(unsupported)])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("unsupported file type", err)

        code, _, err = run_cli(["check", str(self.doc), "--quote", "deliver", "--page", "9"])
        self.assertEqual(code, EXIT_ERROR)
        self.assertIn("out of range", err)

    def test_parse_page_spec(self):
        self.assertEqual(parse_page_spec("1,3-5", 5), [1, 3, 4, 5])
        self.assertEqual(parse_page_spec("3-4,1,3", 5), [1, 3, 4])
        self.assertEqual(parse_page_spec("2", 2), [2])
        for spec in ("", "0", "6", "5-3", "x", "1-", ","):
            with self.assertRaises(ValueError):
                parse_page_spec(spec, 5)

    @unittest.skipUnless(HAS_PYPDF, "pypdf is not installed")
    def test_pdf_check_end_to_end(self):
        pdf_path = self.root / "contract.pdf"
        pdf_path.write_bytes(make_pdf_bytes(["The Supplier shall deliver within thirty (30) days."]))
        code, out, _ = run_cli(
            ["check", str(pdf_path), "--quote", "deliver within thirty (30) days", "--page", "1"]
        )
        self.assertEqual(code, EXIT_OK)
        self.assertIn("VERIFIED", out)


if __name__ == "__main__":
    unittest.main()
