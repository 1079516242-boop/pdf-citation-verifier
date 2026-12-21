import json
import unittest

from pdf_citation_verifier import (
    CitationVerifier,
    ReportData,
    render_html,
    render_json,
    render_markdown,
    render_terminal,
    summarize_results,
)
from pdf_citation_verifier.highlight import merge_diff_ops, page_label, shorten
from pdf_citation_verifier.report import render_single_terminal

PAGES = [
    "1. The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date.",
    "2. The Customer's obligations survive termination. <script>alert(1)</script>",
]

QUOTES = [
    ("c1", 1, "The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date."),
    ("c2", 1, "The Customer's obligations survive termination."),
    ("c3", 1, "The Supplier shall deliver the Deliverables within sixty (60) days of the Effective Date."),
    ("c4", 1, "Totally unrelated sentence about bananas and spacecraft."),
]


def build_report():
    verifier = CitationVerifier.from_pages(PAGES)
    results = verifier.verify_many(QUOTES)
    report = ReportData(
        source={"file": "sample.txt", "kind": "text", "page_count": 2, "sha256": "abc123"},
        page_texts=PAGES,
        results=results,
        generated_at="2026-01-01T00:00:00Z",
    )
    return report, results


class ReportTests(unittest.TestCase):
    def test_summary_counts(self):
        _, results = build_report()
        summary = summarize_results(results)
        self.assertEqual((summary.total, summary.verified, summary.wrong_page, summary.not_found), (4, 1, 1, 2))
        self.assertEqual(summary.pass_rate, 0.25)
        self.assertFalse(summary.all_verified)
        self.assertEqual(summarize_results([]).pass_rate, 1.0)

    def test_json_report_structure_and_round_trip(self):
        report, _ = build_report()
        payload = json.loads(render_json(report))
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertEqual(payload["tool"]["name"], "pdf-citation-verifier")
        self.assertEqual(payload["source"]["sha256"], "abc123")
        self.assertEqual(payload["summary"]["total"], 4)
        statuses = [item["status"] for item in payload["results"]]
        self.assertEqual(statuses, ["verified", "wrong_page", "not_found", "not_found"])
        self.assertEqual(payload["results"][0]["matches"][0]["pages"], [1])
        self.assertIsNotNone(payload["results"][2]["near_miss"])
        self.assertIsNone(payload["results"][3]["near_miss"])

    def test_markdown_report_contents(self):
        report, _ = build_report()
        text = render_markdown(report)
        self.assertIn("# Citation Verification Report", text)
        self.assertIn("| 4 | 1 | 1 | 2 | 25.0% |", text)
        self.assertIn("### `c1` - verified", text)
        self.assertIn("### `c2` - wrong page", text)
        self.assertIn("### `c3` - not found", text)
        self.assertIn("**Found on page(s):** 1", text)
        self.assertIn("Closest passage (NOT a verification)", text)
        self.assertIn("**Token diff", text)
        self.assertIn("> ", text)

    def test_html_report_escapes_and_highlights(self):
        report, _ = build_report()
        text = render_html(report)
        self.assertTrue(text.startswith("<!DOCTYPE html>"))
        self.assertIn("<mark>The Supplier shall deliver", text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", text)
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertIn('class="badge not_found"', text)
        self.assertIn("NOT a verification", text)
        self.assertIn("<del>", text)
        self.assertIn("<ins>", text)

    def test_html_with_no_results(self):
        report, _ = build_report()
        empty = ReportData(source=report.source, page_texts=PAGES, results=[], generated_at=report.generated_at)
        text = render_html(empty)
        self.assertIn("No claims were checked.", text)

    def test_terminal_report_and_colors(self):
        report, _ = build_report()
        plain = render_terminal(report)
        self.assertIn("[OK] c1  verified", plain)
        self.assertIn("[PAGE?] c2  wrong page", plain)
        self.assertIn("[MISS] c3  not found", plain)
        self.assertIn("4 claim(s): 1 verified, 1 wrong page, 2 not found (25.0% pass rate)", plain)
        colored = render_terminal(report, use_color=True)
        self.assertIn("\x1b[32m", colored)
        self.assertIn("\x1b[31m", colored)

    def test_single_terminal(self):
        _, results = build_report()
        text = render_single_terminal(results[0])
        self.assertIn("VERIFIED (c1)", text)
        self.assertIn("page 1, characters", text)
        self.assertIn("result: 1/1 verified", text)
        missing = render_single_terminal(results[2])
        self.assertIn("closest passage (NOT a verification)", missing)
        self.assertIn("result: 0/1 verified", missing)

    def test_highlight_helpers(self):
        self.assertEqual(page_label([1, 2, 3, 5, 7, 8]), "1-3, 5, 7-8")
        self.assertEqual(page_label([]), "-")
        self.assertEqual(page_label([4]), "4")
        self.assertEqual(shorten("a   b\nc", 5), "a b c")
        fragments = merge_diff_ops(results_of_four()[2].near_miss.diff)
        kinds = [fragment.kind for fragment in fragments]
        self.assertIn("replace", kinds)
        for left, right in zip(kinds, kinds[1:]):
            self.assertNotEqual(left, right)


def results_of_four():
    _, results = build_report()
    return results


if __name__ == "__main__":
    unittest.main()
