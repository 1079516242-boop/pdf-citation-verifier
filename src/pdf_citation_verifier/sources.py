"""Document loaders: PDF (via optional pypdf), plain text, Markdown and HTML."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SUPPORTED_EXTENSIONS = (".pdf", ".txt", ".text", ".md", ".markdown", ".html", ".htm")

_PDF_MISSING_HELP = (
    "PDF support needs the optional dependency 'pypdf'. "
    "Install it with: pip install \"pdf-citation-verifier[pdf]\""
)


class DocumentError(Exception):
    """Base class for loader failures."""


class UnsupportedFormatError(DocumentError):
    """The file extension is not a supported document type."""


class PdfDependencyError(DocumentError):
    """A PDF was requested but pypdf is not installed."""


class EncryptedDocumentError(DocumentError):
    """The PDF is encrypted and no usable password was supplied."""


class EmptyDocumentError(DocumentError):
    """The document contains no pages."""


@dataclass(frozen=True)
class Document:
    """Loaded text pages plus provenance metadata."""

    source: str
    kind: str
    pages: Tuple[str, ...]
    sha256: str
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def to_metadata_dict(self) -> Dict[str, Any]:
        return {
            "file": self.source,
            "kind": self.kind,
            "page_count": self.page_count,
            "sha256": self.sha256,
        }


class _HTMLTextExtractor(HTMLParser):
    """Very small HTML-to-text converter based on the standard library."""

    BLOCK_TAGS = frozenset(
        {
            "address", "article", "aside", "blockquote", "br", "dd", "div", "dl",
            "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2",
            "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p",
            "pre", "section", "table", "td", "th", "tr", "ul",
        }
    )
    SKIP_TAGS = frozenset({"script", "style", "noscript", "template", "head"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: List[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
        elif tag in self.BLOCK_TAGS and not self._skip_depth:
            self._parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag in self.BLOCK_TAGS and not self._skip_depth:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
        elif tag in self.BLOCK_TAGS and not self._skip_depth:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self._parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self._parts).replace("\r\n", "\n").replace("\r", "\n")
        lines = [" ".join(line.split()) for line in raw.split("\n")]
        cleaned: List[str] = []
        previous_blank = False
        for line in lines:
            if line:
                cleaned.append(line)
                previous_blank = False
            elif not previous_blank:
                cleaned.append("")
                previous_blank = True
        return "\n".join(cleaned).strip()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def decode_text_bytes(data: bytes) -> str:
    """Decode text with UTF-8 (BOM aware), UTF-16 with a BOM, and Latin-1 fallback."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def split_text_pages(text: str) -> List[str]:
    """Split text on form-feed characters (the usual page separator)."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if "\x0c" in normalized:
        pages = normalized.split("\x0c")
        while pages and not pages[-1].strip():
            pages.pop()
        if not pages:
            pages = [""]
        return pages
    return [normalized]


def document_from_text(
    text: str,
    source: str = "<text>",
    kind: str = "text",
    metadata: Optional[Dict[str, Any]] = None,
) -> Document:
    """Build a Document from an in-memory string using form-feed page breaks."""
    if not text or not text.strip():
        raise EmptyDocumentError("document text is empty")
    pages = tuple(split_text_pages(text))
    if not pages:
        raise EmptyDocumentError("document contains no pages")
    return Document(
        source=source,
        kind=kind,
        pages=pages,
        sha256=_sha256_bytes(text.encode("utf-8")),
        metadata=dict(metadata or {}),
    )


def load_document(path: str, password: Optional[str] = None) -> Document:
    """Load a PDF, text, Markdown or HTML file into a :class:`Document`."""
    file_path = Path(path)
    if not file_path.exists():
        raise DocumentError(f"file not found: {path}")
    if not file_path.is_file():
        raise DocumentError(f"not a regular file: {path}")
    suffix = file_path.suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(SUPPORTED_EXTENSIONS)
        raise UnsupportedFormatError(
            f"unsupported file type '{suffix or '(none)'}'; supported: {supported}"
        )
    data = file_path.read_bytes()
    digest = _sha256_bytes(data)

    if suffix == ".pdf":
        pages = _load_pdf_pages(data, password=password)
        return Document(
            source=file_path.name,
            kind="pdf",
            pages=tuple(pages),
            sha256=digest,
            metadata={"bytes": len(data)},
        )
    if suffix in (".html", ".htm"):
        parser = _HTMLTextExtractor()
        parser.feed(decode_text_bytes(data))
        parser.close()
        text = parser.get_text()
        pages = tuple(split_text_pages(text)) or ("",)
        return Document(
            source=file_path.name,
            kind="html",
            pages=pages,
            sha256=digest,
            metadata={"bytes": len(data)},
        )
    text = decode_text_bytes(data)
    pages = tuple(split_text_pages(text)) or ("",)
    kind = "markdown" if suffix in (".md", ".markdown") else "text"
    return Document(
        source=file_path.name,
        kind=kind,
        pages=pages,
        sha256=digest,
        metadata={"bytes": len(data)},
    )


def _load_pdf_pages(data: bytes, password: Optional[str] = None) -> List[str]:
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError as exc:  # pragma: no cover - exercised only without pypdf
        raise PdfDependencyError(_PDF_MISSING_HELP) from exc

    import io

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        if not password:
            raise EncryptedDocumentError(
                "PDF is encrypted; supply a password (CLI: --password or PCV_PDF_PASSWORD)"
            )
        try:
            decrypted = reader.decrypt(password)
        except Exception as exc:  # pragma: no cover - depends on pypdf internals
            raise EncryptedDocumentError(f"could not decrypt PDF: {exc}") from exc
        if not decrypted:
            raise EncryptedDocumentError("PDF password was not accepted")

    pages: List[str] = []
    for page in reader.pages:
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001  # pragma: no cover - malformed page text layer
            text = ""
        pages.append(text.replace("\r\n", "\n").replace("\r", "\n"))
    if not pages:
        raise EmptyDocumentError("PDF contains no pages")
    return pages


def resolve_password(cli_password: Optional[str], env: Optional[Dict[str, str]] = None) -> Optional[str]:
    """CLI password flag, then the ``PCV_PDF_PASSWORD`` environment variable."""
    import os

    if cli_password:
        return cli_password
    source = env if env is not None else os.environ
    return source.get("PCV_PDF_PASSWORD") or None
