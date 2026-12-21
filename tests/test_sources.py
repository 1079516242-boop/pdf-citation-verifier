import tempfile
import unittest
from pathlib import Path

from pdf_citation_verifier.sources import (
    DocumentError,
    EmptyDocumentError,
    UnsupportedFormatError,
    decode_text_bytes,
    document_from_text,
    load_document,
    split_text_pages,
)

try:
    import pypdf  # noqa: F401

    HAS_PYPDF = True
except ImportError:  # pragma: no cover
    HAS_PYPDF = False

from pdf_factory import make_pdf_bytes


class TextLoaderTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)

    def tearDown(self):
        self.tempdir.cleanup()

    def write(self, name, data):
        path = self.root / name
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, encoding="utf-8")
        return path

    def test_txt_with_form_feed_pages(self):
        path = self.write("contract.txt", "page one text\fpage two text\f")
        document = load_document(str(path))
        self.assertEqual(document.kind, "text")
        self.assertEqual(document.page_count, 2)
        self.assertEqual(document.pages, ("page one text", "page two text"))
        self.assertEqual(document.source, "contract.txt")
        self.assertEqual(len(document.sha256), 64)
        self.assertEqual(document.to_metadata_dict()["page_count"], 2)

    def test_txt_without_form_feed_is_one_page(self):
        path = self.write("notes.txt", "line one\r\nline two")
        document = load_document(str(path))
        self.assertEqual(document.page_count, 1)
        self.assertEqual(document.pages[0], "line one\nline two")

    def test_markdown_kind(self):
        path = self.write("README.md", "# Title\n\nSome text.")
        document = load_document(str(path))
        self.assertEqual(document.kind, "markdown")
        self.assertEqual(document.page_count, 1)

    def test_utf16_bom_is_decoded(self):
        path = self.write("wide.txt", "hello wide world".encode("utf-16"))
        document = load_document(str(path))
        self.assertEqual(document.pages, ("hello wide world",))

    def test_latin1_fallback(self):
        self.assertEqual(decode_text_bytes(b"caf\xe9"), "caf\u00e9")
        self.assertEqual(decode_text_bytes(b"\xef\xbb\xbfhello"), "hello")

    def test_html_text_extraction_drops_scripts_and_keeps_blocks(self):
        html = (
            "<html><head><title>Hidden</title><style>p{color:red}</style></head>"
            "<body><h1>Agreement</h1><p>The Supplier shall deliver.</p>"
            "<script>var secret = 1;</script><div>Second clause.</div></body></html>"
        )
        path = self.write("doc.html", html)
        document = load_document(str(path))
        self.assertEqual(document.kind, "html")
        text = document.pages[0]
        self.assertIn("Agreement", text)
        self.assertIn("The Supplier shall deliver.", text)
        self.assertIn("Second clause.", text)
        self.assertNotIn("secret", text)
        self.assertNotIn("color:red", text)
        self.assertNotIn("Hidden", text)

    def test_unsupported_format(self):
        path = self.write("data.csv", "a,b\n1,2\n")
        with self.assertRaises(UnsupportedFormatError):
            load_document(str(path))

    def test_missing_file(self):
        with self.assertRaises(DocumentError):
            load_document(str(self.root / "nope.txt"))

    def test_directory_is_rejected(self):
        with self.assertRaises(DocumentError):
            load_document(str(self.root))

    def test_split_text_pages_helper(self):
        self.assertEqual(split_text_pages("a\fb\f"), ["a", "b"])
        self.assertEqual(split_text_pages("\f\f"), [""])
        self.assertEqual(split_text_pages("plain"), ["plain"])

    def test_document_from_text(self):
        document = document_from_text("alpha\fbeta", source="<memory>")
        self.assertEqual(document.pages, ("alpha", "beta"))
        self.assertEqual(document.kind, "text")
        with self.assertRaises(EmptyDocumentError):
            document_from_text("", source="<memory>")


@unittest.skipUnless(HAS_PYPDF, "pypdf is not installed")
class PdfLoaderTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.pdf_path = self.root / "contract.pdf"
        self.pdf_path.write_bytes(
            make_pdf_bytes(
                [
                    "The Supplier shall deliver within thirty (30) days.",
                    "The Customer shall pay each invoice within 45 days.",
                ]
            )
        )

    def tearDown(self):
        self.tempdir.cleanup()

    def test_pdf_pages_are_extracted(self):
        document = load_document(str(self.pdf_path))
        self.assertEqual(document.kind, "pdf")
        self.assertEqual(document.page_count, 2)
        self.assertIn("thirty (30) days", document.pages[0])
        self.assertIn("45 days", document.pages[1])

    def test_pdf_verification_end_to_end(self):
        from pdf_citation_verifier import CitationVerifier, Status

        document = load_document(str(self.pdf_path))
        verifier = CitationVerifier.from_pages(document.pages)
        result = verifier.verify(
            "The Customer shall pay each invoice within 45 days.", page=2
        )
        self.assertEqual(result.status, Status.VERIFIED)
        self.assertEqual(result.pages_found, [2])

    def test_empty_pdf_path_missing(self):
        with self.assertRaises(DocumentError):
            load_document(str(self.root / "missing.pdf"))


if __name__ == "__main__":
    unittest.main()
