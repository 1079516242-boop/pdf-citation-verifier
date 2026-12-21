"""Command-line interface for pdf-citation-verifier."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import List, Optional

from ._version import __version__
from .batch import SUPPORTED_FORMATS, ClaimInputError, claims_to_tuples, load_claims
from .index import DocumentIndex
from .normalize import NormalizationConfig
from .report import (
    ReportData,
    render_html,
    render_json,
    render_markdown,
    render_single_terminal,
    render_terminal,
    utc_now_iso,
)
from .sources import (
    Document,
    DocumentError,
    load_document,
    resolve_password,
)
from .verifier import CitationVerifier, VerificationConfig

EXIT_OK = 0
EXIT_UNVERIFIED = 1
EXIT_ERROR = 2


def _add_matching_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("matching options")
    group.add_argument(
        "--case-sensitive",
        action="store_true",
        help="do not fold letter case while matching (default: case-insensitive)",
    )
    group.add_argument(
        "--no-dehyphenate",
        action="store_true",
        help="keep hyphens at line breaks instead of re-joining split words",
    )
    group.add_argument(
        "--no-near-miss",
        action="store_true",
        help="skip the closest-passage diagnostic for quotes that are not found",
    )
    group.add_argument(
        "--near-miss-threshold",
        type=float,
        default=0.45,
        metavar="FLOAT",
        help="minimum token similarity (0-1) to report a near miss (default: 0.45)",
    )
    group.add_argument(
        "--password",
        default=None,
        help="password for encrypted PDFs (or set PCV_PDF_PASSWORD)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pdf-citation-verifier",
        description=(
            "Verify that quoted text appears verbatim in a PDF or text document "
            "and report exact page and character offsets."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    check = subparsers.add_parser(
        "check",
        help="verify a single quote",
        description="Verify one quote against a document.",
    )
    check.add_argument("target", help="PDF, text, Markdown or HTML file to search")
    check.add_argument("-q", "--quote", required=True, help="quote to verify verbatim")
    check.add_argument("-p", "--page", type=int, default=None, help="page the quote is claimed to be on")
    check.add_argument("--id", dest="claim_id", default="claim-1", help="identifier for this claim")
    check.add_argument("--json", action="store_true", help="print the result as JSON")
    _add_matching_options(check)
    check.set_defaults(handler=cmd_check)

    batch = subparsers.add_parser(
        "batch",
        help="verify a file of claims and write a report",
        description="Verify many claimed quotes from a JSON, JSONL or plain-line file.",
    )
    batch.add_argument("target", help="PDF, text, Markdown or HTML file to search")
    batch.add_argument("claims", help="claims file (JSON, JSONL or one quote per line), '-' for stdin")
    batch.add_argument("--format", choices=list(SUPPORTED_FORMATS), default="auto", help="claims file format")
    batch.add_argument("-o", "--output", default=None, help="report output file ('-' for stdout)")
    batch.add_argument(
        "--report",
        choices=["auto", "text", "json", "md", "html"],
        default="auto",
        help="report format (auto: infer from output extension, else text)",
    )
    batch.add_argument(
        "--allow-unverified",
        action="store_true",
        help="exit 0 even when some claims are not verified",
    )
    _add_matching_options(batch)
    batch.set_defaults(handler=cmd_batch)

    extract = subparsers.add_parser(
        "extract",
        help="dump extracted page texts as JSON",
        description="Print the text of selected pages as JSON.",
    )
    extract.add_argument("target", help="PDF, text, Markdown or HTML file")
    extract.add_argument("--pages", default=None, help="pages to print, e.g. '1,3-5' (default: all)")
    extract.add_argument("-o", "--output", default=None, help="output file ('-' for stdout)")
    extract.add_argument("--password", default=None, help="password for encrypted PDFs")
    extract.set_defaults(handler=cmd_extract)

    info = subparsers.add_parser(
        "info",
        help="show document metadata and page statistics",
        description="Show metadata, checksum and per-page statistics for a document.",
    )
    info.add_argument("target", help="PDF, text, Markdown or HTML file")
    info.add_argument("--password", default=None, help="password for encrypted PDFs")
    info.set_defaults(handler=cmd_info)

    return parser


def _verification_config(args: argparse.Namespace) -> VerificationConfig:
    normalization = NormalizationConfig(
        case_sensitive=bool(getattr(args, "case_sensitive", False)),
        dehyphenate=not bool(getattr(args, "no_dehyphenate", False)),
    )
    return VerificationConfig(
        normalization=normalization,
        near_miss=not bool(getattr(args, "no_near_miss", False)),
        near_miss_threshold=float(getattr(args, "near_miss_threshold", 0.45)),
    )


def _build_verifier(document: Document, args: argparse.Namespace) -> CitationVerifier:
    config = _verification_config(args)
    index = DocumentIndex(document.pages, config.normalization)
    return CitationVerifier(index, config)


def _write_output(text: str, output: Optional[str]) -> Optional[Path]:
    if output is None or output == "-":
        sys.stdout.write(text)
        return None
    path = Path(output)
    if path.parent and not path.parent.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _use_color(output: Optional[str]) -> bool:
    if output not in (None, "-"):
        return False
    if os.environ.get("NO_COLOR"):
        return False
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _report_data(document: Document, verifier: CitationVerifier, results) -> ReportData:
    source = {
        "file": document.source,
        "kind": document.kind,
        "page_count": document.page_count,
        "sha256": document.sha256,
    }
    return ReportData(
        source=source,
        page_texts=verifier.index.pages,
        results=results,
        generated_at=utc_now_iso(),
    )


def cmd_check(args: argparse.Namespace) -> int:
    password = resolve_password(args.password)
    document = load_document(args.target, password=password)
    verifier = _build_verifier(document, args)
    result = verifier.verify(args.quote, page=args.page, claim_id=args.claim_id)
    if args.json:
        report = _report_data(document, verifier, [result])
        sys.stdout.write(render_json(report))
    else:
        sys.stdout.write(render_single_terminal(result, use_color=_use_color(None)))
    return EXIT_OK if result.verified else EXIT_UNVERIFIED


def cmd_batch(args: argparse.Namespace) -> int:
    password = resolve_password(args.password)
    document = load_document(args.target, password=password)
    claims = load_claims(args.claims, fmt=args.format)
    verifier = _build_verifier(document, args)
    results = verifier.verify_many(claims_to_tuples(claims))
    report = _report_data(document, verifier, results)

    report_format = args.report
    if report_format == "auto":
        report_format = _infer_report_format(args.output)

    if report_format == "json":
        rendered = render_json(report)
    elif report_format == "md":
        rendered = render_markdown(report)
    elif report_format == "html":
        rendered = render_html(report)
    else:
        rendered = render_terminal(report, use_color=_use_color(args.output))

    written = _write_output(rendered, args.output)
    if written is not None:
        summary = report.summary
        sys.stdout.write(
            f"Wrote {report_format} report to {written} "
            f"({summary.total} claim(s): {summary.verified} verified, "
            f"{summary.wrong_page} wrong page, {summary.not_found} not found)\n"
        )
    if args.allow_unverified or report.summary.all_verified:
        return EXIT_OK
    return EXIT_UNVERIFIED


def cmd_extract(args: argparse.Namespace) -> int:
    password = resolve_password(args.password)
    document = load_document(args.target, password=password)
    if args.pages:
        selected = parse_page_spec(args.pages, document.page_count)
    else:
        selected = list(range(1, document.page_count + 1))
    payload = {
        "source": document.source,
        "kind": document.kind,
        "page_count": document.page_count,
        "sha256": document.sha256,
        "pages": [
            {"page": page, "characters": len(document.pages[page - 1]), "text": document.pages[page - 1]}
            for page in selected
        ],
    }
    written = _write_output(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", args.output)
    if written is not None:
        sys.stdout.write(f"Wrote extracted text for {len(selected)} page(s) to {written}\n")
    return EXIT_OK


def cmd_info(args: argparse.Namespace) -> int:
    password = resolve_password(args.password)
    document = load_document(args.target, password=password)
    index = DocumentIndex(document.pages)
    payload = {
        "source": document.source,
        "kind": document.kind,
        "page_count": document.page_count,
        "sha256": document.sha256,
        "normalized_characters": index.normalized_length,
        "pages": [
            {
                "page": page_no,
                "characters": len(page_text),
                "normalized_characters": len(index.page_normalized(page_no).text),
                "words": len(page_text.split()),
            }
            for page_no, page_text in enumerate(document.pages, start=1)
        ],
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return EXIT_OK


def _infer_report_format(output: Optional[str]) -> str:
    if not output or output == "-":
        return "text"
    suffix = Path(output).suffix.lower()
    if suffix == ".json":
        return "json"
    if suffix in (".md", ".markdown"):
        return "md"
    if suffix in (".html", ".htm"):
        return "html"
    return "text"


def parse_page_spec(spec: str, page_count: int) -> List[int]:
    """Parse a page selection such as ``"1,3-5"`` into a sorted page list."""
    pages: List[int] = []
    seen = set()
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            bounds = chunk.split("-", 1)
            try:
                first, last = int(bounds[0]), int(bounds[1])
            except ValueError as exc:
                raise ValueError(f"invalid page range '{chunk}'") from exc
            if first > last:
                raise ValueError(f"invalid page range '{chunk}' (start after end)")
            candidates = range(first, last + 1)
        else:
            try:
                candidates = [int(chunk)]
            except ValueError as exc:
                raise ValueError(f"invalid page number '{chunk}'") from exc
        for page in candidates:
            if page < 1 or page > page_count:
                raise ValueError(f"page {page} is out of range (1..{page_count})")
            if page not in seen:
                seen.add(page)
                pages.append(page)
    if not pages:
        raise ValueError("no pages selected")
    return sorted(pages)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return EXIT_ERROR
    try:
        return int(handler(args))
    except (DocumentError, ClaimInputError, ValueError, OSError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return EXIT_ERROR
    except BrokenPipeError:  # pragma: no cover - shell pipeline closed early
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
