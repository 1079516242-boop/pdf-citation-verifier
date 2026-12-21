import unittest

from pdf_citation_verifier.normalize import (
    NormalizationConfig,
    collapse_spaces,
    count_words,
    normalize_quote,
    normalize_text,
    truncate,
)


class NormalizationTests(unittest.TestCase):
    def test_collapses_whitespace_and_case_folds(self):
        result = normalize_text("The   Supplier\n\nSHALL\tdeliver ")
        self.assertEqual(result.text, "the supplier shall deliver")

    def test_maps_curly_quotes_and_dashes(self):
        result = normalize_text("\u201cConfidential\u201d \u2014 party\u2019s non\u2011disclosure \u2013 end")
        self.assertEqual(result.text, '"confidential" - party\'s non-disclosure - end')

    def test_nfkc_expands_ligature_and_keeps_origin(self):
        result = normalize_text("Con\ufb01dential \ufb01ve")
        self.assertEqual(result.text, "confidential five")
        # Both characters of the expanded "fi" point at the original ligature.
        self.assertEqual(result.origins[3], 3)
        self.assertEqual(result.origins[4], 3)
        self.assertEqual(result.origins[5], 4)
        self.assertEqual(result.original_range(0, 5), (0, 4))
        self.assertEqual(result.original_range(0, 12), (0, 11))
        self.assertEqual(result.original_range(0, 17), (0, 15))

    def test_fullwidth_characters_fold_to_ascii(self):
        self.assertEqual(normalize_quote("ＡＢＣ１２３"), "abc123")

    def test_dehyphenates_word_split_across_lines(self):
        result = normalize_text("obli-\ngation survives")
        self.assertEqual(result.text, "obligation survives")
        self.assertEqual(result.original_range(0, 10), (0, 12))

    def test_dehyphenates_across_crlf_and_indent(self):
        self.assertEqual(normalize_quote("obli-  \r\n   gations"), "obligations")

    def test_dash_bullet_is_preserved(self):
        self.assertEqual(normalize_quote("-\nfirst item"), "- first item")

    def test_hyphen_preceded_by_space_is_preserved(self):
        self.assertEqual(normalize_quote("word -\nnext"), "word - next")

    def test_hyphen_before_punctuation_is_preserved(self):
        self.assertEqual(normalize_quote("num-\n(erator)"), "num- (erator)")

    def test_no_dehyphenate_option_keeps_hyphen(self):
        config = NormalizationConfig(dehyphenate=False)
        self.assertEqual(normalize_text("obli-\ngation", config).text, "obli- gation")

    def test_case_sensitive_option(self):
        config = NormalizationConfig(case_sensitive=True)
        self.assertEqual(normalize_text("The Supplier", config).text, "The Supplier")

    def test_nbsp_zero_width_and_soft_hyphen(self):
        self.assertEqual(normalize_quote("a\u00a0b\u200bc\u00add"), "a bcd")

    def test_leading_and_trailing_whitespace_removed(self):
        self.assertEqual(normalize_quote("  \n\t hello \n "), "hello")
        self.assertEqual(normalize_quote(" \n\t "), "")

    def test_empty_string(self):
        result = normalize_text("")
        self.assertEqual(result.text, "")
        self.assertEqual(result.origins, ())
        self.assertEqual(result.original_length, 0)

    def test_original_range_rejects_bad_bounds(self):
        result = normalize_text("hello")
        with self.assertRaises(IndexError):
            result.original_range(0, 99)
        with self.assertRaises(IndexError):
            result.original_range(3, 2)

    def test_empty_original_range_is_zero(self):
        result = normalize_text("hello")
        self.assertEqual(result.original_range(2, 2), (0, 0))

    def test_type_error_for_non_string(self):
        with self.assertRaises(TypeError):
            normalize_text(None)  # type: ignore[arg-type]

    def test_utf8_bytes(self):
        result = normalize_text("Caf\u00e9 \u00df")
        self.assertEqual(result.text, "caf\u00e9 ss")
        self.assertEqual(len(result.origins), len(result.text))

    def test_helpers(self):
        self.assertEqual(count_words(" one two   three "), 3)
        self.assertEqual(collapse_spaces("a\n  b\tc"), "a b c")
        self.assertEqual(truncate("abcdefghij", 7), "abcd...")
        self.assertEqual(truncate("abc", 10), "abc")
        self.assertEqual(truncate("abc", 0), "")


if __name__ == "__main__":
    unittest.main()
