import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pdf_citation_verifier.batch import (
    Claim,
    ClaimInputError,
    claims_to_tuples,
    load_claims,
    parse_claims_text,
)


class ParseClaimsTests(unittest.TestCase):
    def test_json_list_with_ids_pages_notes(self):
        text = json.dumps(
            [
                {"id": "c1", "quote": "first quote", "page": 2, "note": "clause 4.1"},
                {"quote": "second quote"},
            ]
        )
        claims = parse_claims_text(text, fmt="json", source_label="test.json")
        self.assertEqual(claims[0], Claim("c1", "first quote", 2, "clause 4.1"))
        self.assertEqual(claims[1].claim_id, "claim-2")
        self.assertIsNone(claims[1].page)
        self.assertEqual(claims_to_tuples(claims), [("c1", 2, "first quote"), ("claim-2", None, "second quote")])

    def test_json_object_with_claims_key(self):
        text = json.dumps({"claims": [{"id": 7, "quote": "numeric id"}]})
        claims = parse_claims_text(text)
        self.assertEqual(claims[0].claim_id, "7")

    def test_json_object_without_claims_key_is_rejected(self):
        with self.assertRaises(ClaimInputError):
            parse_claims_text('{"foo": "x"}', fmt="json")

    def test_single_json_object_claim(self):
        claims = parse_claims_text('{"id": "solo", "quote": "just one"}', fmt="auto")
        self.assertEqual(claims, [Claim("solo", "just one")])

    def test_jsonl_auto_detected(self):
        text = "\n".join(
            json.dumps(item) for item in [{"quote": "one"}, {"quote": "two", "page": 3}]
        )
        claims = parse_claims_text(text, fmt="auto", source_label="claims.jsonl")
        self.assertEqual([claim.quote for claim in claims], ["one", "two"])
        self.assertEqual(claims[1].page, 3)

    def test_plain_lines_with_comments_and_blank_lines(self):
        text = "# comment\nfirst quote\n\n# another\nsecond quote\n"
        claims = parse_claims_text(text, fmt="auto", source_label="claims.txt")
        self.assertEqual([claim.claim_id for claim in claims], ["line-2", "line-5"])
        self.assertEqual([claim.quote for claim in claims], ["first quote", "second quote"])

    def test_string_items_in_json(self):
        claims = parse_claims_text('["alpha", "beta"]', fmt="json")
        self.assertEqual([claim.claim_id for claim in claims], ["claim-1", "claim-2"])

    def test_missing_quote_raises(self):
        with self.assertRaises(ClaimInputError):
            parse_claims_text('[{"id": "x"}]', fmt="json")
        with self.assertRaises(ClaimInputError):
            parse_claims_text('[{"quote": "   "}]', fmt="json")

    def test_invalid_page_raises(self):
        for page in (0, -1, "2", 1.5, True):
            with self.assertRaises(ClaimInputError):
                parse_claims_text(json.dumps([{"quote": "x", "page": page}]), fmt="json")

    def test_duplicate_id_raises(self):
        text = json.dumps([{"id": "dup", "quote": "a"}, {"id": "dup", "quote": "b"}])
        with self.assertRaises(ClaimInputError):
            parse_claims_text(text, fmt="json")

    def test_empty_input_raises(self):
        with self.assertRaises(ClaimInputError):
            parse_claims_text("   ")
        with self.assertRaises(ClaimInputError):
            parse_claims_text("[]", fmt="json")
        with self.assertRaises(ClaimInputError):
            parse_claims_text("# only comments", fmt="lines")

    def test_invalid_json_raises(self):
        with self.assertRaises(ClaimInputError):
            parse_claims_text("[{bad]", fmt="json")
        with self.assertRaises(ClaimInputError):
            parse_claims_text('{"quote": "x"}\nnot json', fmt="jsonl")

    def test_invalid_format_raises(self):
        with self.assertRaises(ClaimInputError):
            parse_claims_text("x", fmt="xml")

    def test_non_string_note_raises(self):
        with self.assertRaises(ClaimInputError):
            parse_claims_text(json.dumps([{"quote": "x", "note": 5}]), fmt="json")

    def test_blank_id_raises(self):
        with self.assertRaises(ClaimInputError):
            parse_claims_text(json.dumps([{"id": "  ", "quote": "x"}]), fmt="json")


class LoadClaimsTests(unittest.TestCase):
    def test_load_from_file_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "claims.json"
            path.write_text(json.dumps([{"id": "a", "quote": "hello"}]), encoding="utf-8")
            claims = load_claims(str(path))
            self.assertEqual(claims[0].quote, "hello")
            with self.assertRaises(ClaimInputError):
                load_claims(str(Path(tmp) / "missing.json"))

    def test_load_from_stdin(self):
        import io

        fake = io.StringIO('{"claims": [{"id": "s", "quote": "from stdin"}]}')
        with patch("sys.stdin", fake):
            claims = load_claims("-")
        self.assertEqual(claims[0].claim_id, "s")
        self.assertEqual(claims[0].quote, "from stdin")

    def test_non_utf8_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "claims.json"
            path.write_bytes(b"\xff\xfe\x00\x00")
            with self.assertRaises(ClaimInputError):
                load_claims(str(path))


if __name__ == "__main__":
    unittest.main()
