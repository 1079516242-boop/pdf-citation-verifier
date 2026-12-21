import unittest

from pdf_citation_verifier import (
    CitationVerifier,
    DiffKind,
    DocumentIndex,
    NormalizationConfig,
    Status,
    VerificationConfig,
)
from pdf_citation_verifier.tokens import diff_counts, format_diff, join_tokens, tokenize

PAGE1 = (
    'This Master Agreement is entered into as of 1 January 2026 between Northwind Components '
    'Ltd. ("Supplier") and Acme Robotics Inc. ("Customer").\n\n'
    "1.1 The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date."
)
PAGE2 = (
    "7.3 The Customer\u2019s obli-\ngations under clauses 6, 8 and 9 shall survive termination "
    "of this Agreement.\n\n"
    "8.2 The con\ufb01dentiality obligations shall continue for \ufb01ve (5) years."
)
PAGE3 = (
    "This Agreement shall be governed by and construed in accordance with the laws of England "
    "and Wales. Deliverables shall be delivered twice. Deliverables shall be delivered twice."
)
PAGES = [PAGE1, PAGE2, PAGE3]


def make_verifier(config=None):
    return CitationVerifier.from_pages(PAGES, config)


class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.verifier = make_verifier()

    def test_verified_without_page(self):
        result = self.verifier.verify(
            "The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date."
        )
        self.assertEqual(result.status, Status.VERIFIED)
        self.assertTrue(result.verified)
        self.assertEqual(result.pages_found, [1])
        self.assertIsNone(result.expected_page)
        self.assertEqual(len(result.matches), 1)
        span = result.matches[0].spans[0]
        self.assertEqual(PAGE1[span.start:span.end], "The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date.")

    def test_verified_with_claimed_page(self):
        result = self.verifier.verify("thirty (30) days", page=1, claim_id="c1")
        self.assertEqual(result.status, Status.VERIFIED)
        self.assertEqual(result.expected_page, 1)
        self.assertEqual(result.claim_id, "c1")

    def test_wrong_page(self):
        result = self.verifier.verify(
            "This Agreement shall be governed by and construed in accordance with the laws of England and Wales.",
            page=1,
            claim_id="c5",
        )
        self.assertEqual(result.status, Status.WRONG_PAGE)
        self.assertFalse(result.verified)
        self.assertEqual(result.pages_found, [3])
        self.assertIsNone(result.near_miss)
        self.assertTrue(any("page(s) 3" in note for note in result.notes))
        self.assertEqual(result.matches[0].spans[0].page, 3)

    def test_not_found_with_near_miss(self):
        result = self.verifier.verify(
            "The Supplier shall deliver the Deliverables within sixty (60) days of the Effective Date.",
            page=1,
        )
        self.assertEqual(result.status, Status.NOT_FOUND)
        self.assertFalse(result.verified)
        self.assertEqual(result.matches, [])
        self.assertIsNotNone(result.near_miss)
        near = result.near_miss
        self.assertEqual(near.page, 1)
        self.assertGreater(near.similarity, 0.8)
        self.assertLess(near.similarity, 1.0)
        self.assertIn("thirty", near.candidate_text)
        replaced = [op for op in near.diff if op.kind is DiffKind.REPLACE]
        self.assertTrue(replaced)
        self.assertTrue(any("sixty" in op.quote_text and "thirty" in op.source_text for op in replaced))
        self.assertTrue(any("NOT a verification" in note for note in result.notes))

    def test_no_near_miss_when_disabled(self):
        config = VerificationConfig(near_miss=False)
        verifier = make_verifier(config)
        result = verifier.verify("completely different words appear nowhere at all")
        self.assertEqual(result.status, Status.NOT_FOUND)
        self.assertIsNone(result.near_miss)

    def test_high_threshold_suppresses_near_miss(self):
        config = VerificationConfig(near_miss_threshold=0.9999)
        verifier = make_verifier(config)
        result = verifier.verify("The Supplier shall deliver the Deliverables within sixty (60) days.")
        self.assertIsNone(result.near_miss)

    def test_normalization_whitespace_and_case(self):
        result = self.verifier.verify("the   supplier shall \n deliver the deliverables")
        self.assertEqual(result.status, Status.VERIFIED)

    def test_normalization_curly_apostrophe_vs_straight(self):
        result = self.verifier.verify(
            "The Customer's obligations under clauses 6, 8 and 9 shall survive termination of this Agreement.",
            page=2,
        )
        self.assertEqual(result.status, Status.VERIFIED)
        span = result.matches[0].spans[0]
        self.assertTrue(PAGE2[span.start:span.end].startswith("The Customer\u2019s obli-"))

    def test_normalization_ligature_and_hyphenation(self):
        result = self.verifier.verify(
            "the confidentiality obligations shall continue for five (5) years",
            page=2,
        )
        self.assertEqual(result.status, Status.VERIFIED)

    def test_case_sensitive_configuration(self):
        config = VerificationConfig(normalization=NormalizationConfig(case_sensitive=True))
        verifier = make_verifier(config)
        self.assertEqual(verifier.verify("the supplier shall deliver").status, Status.NOT_FOUND)
        self.assertEqual(verifier.verify("The Supplier shall deliver").status, Status.VERIFIED)

    def test_duplicate_occurrences_are_all_reported(self):
        result = self.verifier.verify("Deliverables shall be delivered twice.")
        self.assertEqual(result.status, Status.VERIFIED)
        self.assertEqual(len(result.matches), 2)
        self.assertTrue(any("occurs 2 times" in note for note in result.notes))

    def test_cross_page_match(self):
        result = self.verifier.verify("Effective Date. 7.3 The Customer's obligations")
        self.assertEqual(result.status, Status.VERIFIED)
        match = result.matches[0]
        self.assertEqual((match.start_page, match.end_page), (1, 2))
        self.assertEqual([span.page for span in match.spans], [1, 2])
        self.assertEqual(result.pages_found, [1, 2])
        self.assertIn("Effective Date.", match.matched_text)

    def test_empty_quote_rejected(self):
        with self.assertRaises(ValueError):
            self.verifier.verify("")
        with self.assertRaises(ValueError):
            self.verifier.verify("   \n ")
        with self.assertRaises(TypeError):
            self.verifier.verify(123)  # type: ignore[arg-type]

    def test_invalid_page_rejected(self):
        with self.assertRaises(ValueError):
            self.verifier.verify("anything", page=0)
        with self.assertRaises(ValueError):
            self.verifier.verify("anything", page=4)
        with self.assertRaises(TypeError):
            self.verifier.verify("anything", page="1")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            self.verifier.verify("anything", page=True)  # type: ignore[arg-type]

    def test_verify_many_preserves_order_and_ids(self):
        results = self.verifier.verify_many(
            [
                ("a", None, "thirty (30) days"),
                ("b", 1, "laws of England and Wales"),
                ("c", 3, "not in the document at all"),
            ]
        )
        self.assertEqual([result.claim_id for result in results], ["a", "b", "c"])
        self.assertEqual(
            [result.status for result in results],
            [Status.VERIFIED, Status.WRONG_PAGE, Status.NOT_FOUND],
        )

    def test_verifier_realigns_index_to_its_own_config(self):
        config = VerificationConfig(normalization=NormalizationConfig(case_sensitive=True))
        index = DocumentIndex(PAGES)  # built with default case-insensitive config
        verifier = CitationVerifier(index, config)
        self.assertEqual(verifier.index.config, config.normalization)
        self.assertEqual(verifier.verify("The Supplier shall deliver").status, Status.VERIFIED)
        self.assertEqual(verifier.verify("THE SUPPLIER SHALL DELIVER").status, Status.NOT_FOUND)

    def test_quote_with_only_ignored_characters(self):
        result = self.verifier.verify("\u200b\u200b")
        self.assertEqual(result.status, Status.NOT_FOUND)
        self.assertIn("no searchable characters", result.notes[0])


class TokenAndDiffTests(unittest.TestCase):
    def test_tokenize_and_join(self):
        tokens = [token.text for token in tokenize("The Supplier's (final) offer.")]
        self.assertEqual(tokens, ["The", "Supplier's", "(", "final", ")", "offer", "."])
        self.assertEqual(join_tokens(tokens), "The Supplier's (final) offer.")
        self.assertEqual(join_tokens([]), "")

    def test_near_miss_diff_formatting(self):
        verifier = make_verifier(VerificationConfig(near_miss_threshold=0.3))
        result = verifier.verify("The Supplier shall deliver the widgets within sixty (60) days.")
        self.assertIsNotNone(result.near_miss)
        rendered = format_diff(result.near_miss.diff)
        self.assertIn("[-", rendered)
        self.assertIn("+", rendered)
        equal, quote_only, source_only = diff_counts(result.near_miss.diff)
        self.assertGreater(equal, 0)
        self.assertGreater(quote_only, 0)
        self.assertGreater(source_only, 0)


if __name__ == "__main__":
    unittest.main()
