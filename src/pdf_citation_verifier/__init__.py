"""pdf-citation-verifier: deterministic verbatim quote verification for PDFs.

Typical use::

    from pdf_citation_verifier import CitationVerifier, load_document

    document = load_document("contract.pdf")
    verifier = CitationVerifier.from_pages(document.pages)
    result = verifier.verify("The Supplier shall deliver the Deliverables ...", page=2)
    if result.verified:
        print(result.pages_found, result.matches[0].spans)
"""

from ._version import __version__
from .batch import Claim, ClaimInputError, load_claims, parse_claims_text
from .index import DocumentIndex
from .models import (
    DiffKind,
    DiffOp,
    Match,
    NearMiss,
    PageSpan,
    Status,
    Summary,
    VerificationResult,
)
from .normalize import (
    NormalizationConfig,
    NormalizedText,
    normalize_quote,
    normalize_text,
)
from .report import (
    ReportData,
    render_html,
    render_json,
    render_markdown,
    render_terminal,
    summarize_results,
)
from .sources import (
    Document,
    DocumentError,
    EmptyDocumentError,
    EncryptedDocumentError,
    PdfDependencyError,
    UnsupportedFormatError,
    document_from_text,
    load_document,
)
from .verifier import CitationVerifier, VerificationConfig

__all__ = [
    "CitationVerifier",
    "Claim",
    "ClaimInputError",
    "DiffKind",
    "DiffOp",
    "Document",
    "DocumentError",
    "DocumentIndex",
    "EmptyDocumentError",
    "EncryptedDocumentError",
    "Match",
    "NearMiss",
    "NormalizationConfig",
    "NormalizedText",
    "PageSpan",
    "PdfDependencyError",
    "ReportData",
    "Status",
    "Summary",
    "UnsupportedFormatError",
    "VerificationConfig",
    "VerificationResult",
    "__version__",
    "document_from_text",
    "load_claims",
    "load_document",
    "normalize_quote",
    "normalize_text",
    "parse_claims_text",
    "render_html",
    "render_json",
    "render_markdown",
    "render_terminal",
    "summarize_results",
]
