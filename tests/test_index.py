import unittest

from pdf_citation_verifier.index import DocumentIndex
from pdf_citation_verifier.normalize import NormalizationConfig


class DocumentIndexTests(unittest.TestCase):
    def test_rejects_empty_and_non_string_input(self):
        with self.assertRaises(ValueError):
            DocumentIndex([])
        with self.assertRaises(TypeError):
            DocumentIndex("single string")
        with self.assertRaises(TypeError):
            DocumentIndex(["ok", 42])  # type: ignore[list-item]

    def test_find_all_returns_every_occurrence(self):
        index = DocumentIndex(["alpha beta alpha beta alpha"])
        hits = index.find_all("alpha")
        self.assertEqual(len(hits), 3)
        self.assertEqual(index.count_occurrences("alpha"), 3)
        self.assertEqual(index.find_all("alpha", max_matches=2), hits[:2])
        self.assertEqual(index.find_all("missing"), [])

    def test_overlapping_occurrences_are_found(self):
        index = DocumentIndex(["aaaa"])
        self.assertEqual(len(index.find_all("aa")), 3)

    def test_page_restricted_search_excludes_other_pages(self):
        index = DocumentIndex(["page one has a needle", "page two has a needle"])
        hits = index.find_all("needle", page=2)
        self.assertEqual(len(hits), 1)
        low, high = index.page_norm_range(2)
        self.assertGreaterEqual(hits[0][0], low)
        self.assertLessEqual(hits[0][1], high)

    def test_cross_page_quote_is_found_and_reported_as_two_spans(self):
        index = DocumentIndex(["first page ends mid clause", "and continues on the next page"])
        hits = index.find_all("clause and continues")
        self.assertEqual(len(hits), 1)
        start, end = hits[0]
        spans = index.spans_for(start, end)
        self.assertEqual([(span.page, span.start, span.end) for span in spans], [(1, 20, 26), (2, 0, 13)])
        self.assertEqual(index.original_text_for(start, end), "clause\nand continues")

    def test_page_restricted_search_does_not_cross_page_boundary(self):
        index = DocumentIndex(["ends with clause", "and continues here"])
        self.assertEqual(index.find_all("clause and continues", page=1), [])

    def test_mapping_normalized_position_to_page(self):
        index = DocumentIndex(["abc", "def"])
        self.assertEqual(index.page_of_norm_index(0), 1)
        self.assertEqual(index.page_of_norm_index(2), 1)
        self.assertEqual(index.page_of_norm_index(4), 2)
        with self.assertRaises(IndexError):
            index.page_of_norm_index(999)

    def test_page_bounds_validation(self):
        index = DocumentIndex(["one"])
        with self.assertRaises(ValueError):
            index.find_all("x", page=0)
        with self.assertRaises(ValueError):
            index.find_all("x", page=2)
        with self.assertRaises(TypeError):
            index.find_all("x", page=True)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            index.find_all("x", page="1")  # type: ignore[arg-type]

    def test_empty_query_returns_no_hits(self):
        index = DocumentIndex(["something"])
        self.assertEqual(index.find_all(""), [])
        self.assertEqual(index.count_occurrences(""), 0)

    def test_custom_normalization_is_honored(self):
        config = NormalizationConfig(case_sensitive=True)
        index = DocumentIndex(["Case Sensitive TEXT"], config)
        self.assertEqual(index.find_all("text"), [])
        self.assertEqual(len(index.find_all("TEXT")), 1)

    def test_original_offsets_account_for_ligatures(self):
        index = DocumentIndex(["The Con\ufb01dential clause"])
        hits = index.find_all("confidential clause")
        self.assertEqual(len(hits), 1)
        spans = index.spans_for(*hits[0])
        self.assertEqual(spans[0].page, 1)
        self.assertEqual(index.page_text(1)[spans[0].start:spans[0].end], "Con\ufb01dential clause")

    def test_page_original_range(self):
        index = DocumentIndex(["obli-\ngation"])
        start, end = index.find_all("obligation")[0]
        page_low, _page_high = index.page_norm_range(1)
        self.assertEqual(index.page_original_range(1, start - page_low, end - page_low), (0, 12))

    def test_accessors(self):
        index = DocumentIndex(["one", "two"])
        self.assertEqual(index.page_count, 2)
        self.assertEqual(len(index), 2)
        self.assertEqual(index.pages, ("one", "two"))
        self.assertEqual(index.page_text(2), "two")
        self.assertEqual(index.page_normalized(1).text, "one")
        self.assertEqual(index.normalized_text, "one two")


if __name__ == "__main__":
    unittest.main()
