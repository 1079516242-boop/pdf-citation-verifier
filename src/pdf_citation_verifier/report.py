"""Report builders: JSON, Markdown, standalone HTML and terminal output."""

from __future__ import annotations

import html
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ._version import __version__
from .highlight import (
    Excerpt,
    match_excerpts,
    merge_diff_ops,
    page_label,
    shorten,
)
from .models import (
    SCHEMA_VERSION,
    Status,
    Summary,
    VerificationResult,
)

TOOL_NAME = "pdf-citation-verifier"

STATUS_LABELS = {
    Status.VERIFIED: "verified",
    Status.WRONG_PAGE: "wrong page",
    Status.NOT_FOUND: "not found",
}

STATUS_MARKS = {
    Status.VERIFIED: "[OK]",
    Status.WRONG_PAGE: "[PAGE?]",
    Status.NOT_FOUND: "[MISS]",
}


def utc_now_iso() -> str:
    """Current UTC time as an ISO-8601 string with a trailing ``Z``."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def summarize_results(results: Sequence[VerificationResult]) -> Summary:
    """Count results by status."""
    verified = sum(1 for result in results if result.status is Status.VERIFIED)
    wrong_page = sum(1 for result in results if result.status is Status.WRONG_PAGE)
    not_found = sum(1 for result in results if result.status is Status.NOT_FOUND)
    return Summary(
        total=len(results),
        verified=verified,
        wrong_page=wrong_page,
        not_found=not_found,
    )


@dataclass
class ReportData:
    """Everything a renderer needs: document metadata, page texts and results."""

    source: Dict[str, Any]
    page_texts: Sequence[str]
    results: Sequence[VerificationResult]
    generated_at: str
    tool_version: str = __version__

    @property
    def summary(self) -> Summary:
        return summarize_results(self.results)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "generated_at": self.generated_at,
            "tool": {"name": TOOL_NAME, "version": self.tool_version},
            "source": dict(self.source),
            "summary": self.summary.to_dict(),
            "results": [result.to_dict() for result in self.results],
        }


# ----------------------------------------------------------------------
# JSON
# ----------------------------------------------------------------------
def render_json(report: ReportData) -> str:
    """Pretty-printed, UTF-8 friendly JSON report."""
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n"


# ----------------------------------------------------------------------
# Markdown
# ----------------------------------------------------------------------
def _md_inline(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("`", "\\`")
    escaped = escaped.replace("*", "\\*").replace("_", "\\_")
    return escaped


def _md_cell(text: str) -> str:
    return shorten(text, 90).replace("|", "\\|")


def _md_blockquote(text: str) -> List[str]:
    lines = text.replace("\r\n", "\n").split("\n")
    return ["> " + line for line in lines if line.strip()] or [">"]


def _excerpt_line(excerpt: Excerpt) -> str:
    return f"{excerpt.prefix} **{excerpt.match}** {excerpt.suffix}".strip()


def render_markdown(report: ReportData) -> str:
    """Human-readable Markdown report."""
    source = report.source
    summary = report.summary
    lines: List[str] = []
    lines.append("# Citation Verification Report")
    lines.append("")
    lines.append(f"- **Source:** `{source.get('file', '(unknown)')}` ({source.get('kind', '?')})")
    lines.append(f"- **Pages:** {source.get('page_count', '?')}")
    lines.append(f"- **SHA-256:** `{source.get('sha256', '?')}`")
    lines.append(f"- **Generated:** {report.generated_at}")
    lines.append(f"- **Tool:** {TOOL_NAME} {report.tool_version}")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append("| Total | Verified | Wrong page | Not found | Pass rate |")
    lines.append("| ---: | ---: | ---: | ---: | ---: |")
    lines.append(
        f"| {summary.total} | {summary.verified} | {summary.wrong_page} | "
        f"{summary.not_found} | {summary.pass_rate * 100:.1f}% |"
    )
    lines.append("")
    lines.append("## Results")
    lines.append("")
    if not report.results:
        lines.append("_No claims were checked._")
        lines.append("")
        return "\n".join(lines)

    lines.append("| # | Claim | Status | Claimed page | Found on | Quote |")
    lines.append("| --- | --- | --- | ---: | --- | --- |")
    for position, result in enumerate(report.results, start=1):
        lines.append(
            "| {pos} | `{cid}` | {status} | {claimed} | {found} | {quote} |".format(
                pos=position,
                cid=_md_cell(result.claim_id),
                status=STATUS_LABELS[result.status],
                claimed=result.expected_page if result.expected_page is not None else "-",
                found=page_label(result.pages_found),
                quote=_md_cell(result.quote),
            )
        )
    lines.append("")
    lines.append("## Details")
    lines.append("")

    for result in report.results:
        lines.append(f"### `{result.claim_id}` - {STATUS_LABELS[result.status]}")
        lines.append("")
        lines.extend(_md_blockquote(result.quote))
        lines.append("")
        if result.expected_page is not None:
            lines.append(f"- **Claimed page:** {result.expected_page}")
        else:
            lines.append("- **Claimed page:** not specified")

        if result.matches:
            lines.append(f"- **Found on page(s):** {page_label(result.pages_found)}")
            for match in result.matches:
                excerpts = match_excerpts(report.page_texts, match)
                for span, excerpt in zip(match.spans, excerpts):
                    lines.append(
                        f"  - Page {span.page}, characters {span.start}-{span.end}: "
                        f"{_excerpt_line(excerpt)}"
                    )
        if result.near_miss is not None:
            near = result.near_miss
            lines.append(
                f"- **Closest passage (NOT a verification):** page {near.page}, "
                f"similarity {near.similarity:.2f}"
            )
            lines.append("")
            lines.extend(_md_blockquote(near.candidate_text))
            lines.append("")
            diff_fragments = merge_diff_ops(near.diff)
            if diff_fragments:
                rendered = " ".join(
                    f"**{fragment.text}**" if fragment.kind != "equal" else fragment.text
                    for fragment in diff_fragments
                )
                lines.append(f"- **Token diff (bold = differs):** {rendered}")
        for note in result.notes:
            lines.append(f"- **Note:** {note}")
        lines.append("")
    return "\n".join(lines)


# ----------------------------------------------------------------------
# HTML
# ----------------------------------------------------------------------
_HTML_STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0; padding: 32px 20px 64px;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  color: #1f2933; background: #f5f7fa; line-height: 1.55;
}
main { max-width: 920px; margin: 0 auto; }
h1 { font-size: 1.6rem; margin: 0 0 4px; }
h2 { font-size: 1.15rem; margin: 32px 0 12px; }
.meta { color: #52606d; font-size: 0.85rem; margin-bottom: 20px; word-break: break-all; }
.cards { display: flex; flex-wrap: wrap; gap: 12px; margin: 16px 0 8px; }
.card {
  background: #fff; border: 1px solid #d9e2ec; border-radius: 10px;
  padding: 12px 16px; min-width: 120px;
}
.card .num { font-size: 1.5rem; font-weight: 700; }
.card .label { font-size: 0.78rem; color: #52606d; text-transform: uppercase; letter-spacing: .04em; }
.card.ok .num { color: #1b7f4b; }
.card.warn .num { color: #a15c07; }
.card.bad .num { color: #b42318; }
.claim {
  background: #fff; border: 1px solid #d9e2ec; border-left: 4px solid #9aa5b1;
  border-radius: 8px; padding: 16px 18px; margin: 14px 0;
}
.claim.verified { border-left-color: #1b7f4b; }
.claim.wrong_page { border-left-color: #c87f0a; }
.claim.not_found { border-left-color: #b42318; }
.claim h3 { margin: 0 0 10px; font-size: 1rem; display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.badge { font-size: 0.75rem; font-weight: 600; padding: 2px 9px; border-radius: 999px; }
.badge.verified { background: #e3f5ea; color: #1b7f4b; }
.badge.wrong_page { background: #fdf1d6; color: #8a5300; }
.badge.not_found { background: #fde8e6; color: #b42318; }
blockquote {
  margin: 8px 0; padding: 8px 12px; background: #f5f7fa;
  border-left: 3px solid #cbd2d9; font-family: Georgia, "Times New Roman", serif;
  white-space: pre-wrap;
}
.excerpt { font-family: Georgia, "Times New Roman", serif; background: #f8fafc; padding: 8px 10px; border-radius: 6px; }
mark { background: #ffe58f; padding: 0 2px; }
ul.notes { margin: 8px 0 0; padding-left: 20px; color: #52606d; font-size: 0.88rem; }
.diff del { background: #fde8e6; text-decoration: line-through; }
.diff ins { background: #e3f5ea; text-decoration: none; }
.neverse { color: #b42318; font-weight: 600; font-size: 0.82rem; }
.small { color: #52606d; font-size: 0.85rem; }
footer { margin-top: 36px; color: #7b8794; font-size: 0.78rem; }
@media print { body { background: #fff; padding: 0; } .claim { break-inside: avoid; } }
"""


def _html_excerpt(excerpt: Excerpt) -> str:
    parts = []
    if excerpt.prefix:
        parts.append(html.escape(excerpt.prefix) + " ")
    parts.append("<mark>" + html.escape(excerpt.match) + "</mark>")
    if excerpt.suffix:
        parts.append(" " + html.escape(excerpt.suffix))
    return "".join(parts)


def _html_diff(diff_ops) -> str:
    pieces: List[str] = []
    for fragment in merge_diff_ops(diff_ops):
        escaped = html.escape(fragment.text)
        if fragment.kind in ("quote_only", "replace"):
            pieces.append(f"<del>{escaped}</del>")
        elif fragment.kind == "source_only":
            pieces.append(f"<ins>{escaped}</ins>")
        else:
            pieces.append(f"<span>{escaped}</span>")
    return " ".join(pieces)


def render_html(report: ReportData) -> str:
    """Standalone, dependency-free HTML report (safe to open or print)."""
    source = report.source
    summary = report.summary
    out: List[str] = []
    out.append("<!DOCTYPE html>")
    out.append('<html lang="en">')
    out.append("<head>")
    out.append('<meta charset="utf-8">')
    out.append('<meta name="viewport" content="width=device-width, initial-scale=1">')
    out.append("<title>Citation Verification Report</title>")
    out.append(f"<style>{_HTML_STYLE}</style>")
    out.append("</head>")
    out.append("<body>")
    out.append("<main>")
    out.append("<h1>Citation Verification Report</h1>")
    out.append(
        '<div class="meta">'
        f"Source: <strong>{html.escape(str(source.get('file', '(unknown)')))}</strong> "
        f"&middot; {html.escape(str(source.get('kind', '?')))} "
        f"&middot; {html.escape(str(source.get('page_count', '?')))} page(s) &middot; "
        f"SHA-256 <code>{html.escape(str(source.get('sha256', '?')))}</code><br>"
        f"Generated {html.escape(report.generated_at)} &middot; "
        f"{html.escape(TOOL_NAME)} {html.escape(report.tool_version)}"
        "</div>"
    )
    out.append('<div class="cards">')
    out.append(f'<div class="card"><div class="num">{summary.total}</div><div class="label">Total</div></div>')
    out.append(f'<div class="card ok"><div class="num">{summary.verified}</div><div class="label">Verified</div></div>')
    out.append(f'<div class="card warn"><div class="num">{summary.wrong_page}</div><div class="label">Wrong page</div></div>')
    out.append(f'<div class="card bad"><div class="num">{summary.not_found}</div><div class="label">Not found</div></div>')
    out.append(f'<div class="card"><div class="num">{summary.pass_rate * 100:.1f}%</div><div class="label">Pass rate</div></div>')
    out.append("</div>")

    out.append("<h2>Results</h2>")
    if not report.results:
        out.append('<p class="small">No claims were checked.</p>')
    for result in report.results:
        status_value = result.status.value
        out.append(f'<section class="claim {status_value}">')
        out.append(
            "<h3>"
            f"<code>{html.escape(result.claim_id)}</code> "
            f'<span class="badge {status_value}">{html.escape(STATUS_LABELS[result.status])}</span>'
            + (
                f'<span class="small">claimed page {result.expected_page}</span>'
                if result.expected_page is not None
                else ""
            )
            + "</h3>"
        )
        out.append("<blockquote>" + html.escape(result.quote) + "</blockquote>")

        if result.matches:
            out.append('<p class="small">Found verbatim on page ' + html.escape(page_label(result.pages_found)) + ":</p>")
            for match in result.matches:
                excerpts = match_excerpts(report.page_texts, match)
                for span, excerpt in zip(match.spans, excerpts):
                    out.append(
                        f'<div class="excerpt"><span class="small">p.{span.page} '
                        f'[{span.start}:{span.end}]</span> {_html_excerpt(excerpt)}</div>'
                    )

        if result.near_miss is not None:
            near = result.near_miss
            out.append(
                f'<p class="neverse">Closest passage, NOT a verification &mdash; '
                f"page {near.page}, similarity {near.similarity:.2f}</p>"
            )
            out.append("<blockquote>" + html.escape(near.candidate_text) + "</blockquote>")
            if near.diff:
                out.append('<div class="excerpt diff"><span class="small">token diff &mdash; '
                           '<del>in quote only</del> <ins>in source only</ins></span><br>'
                           + _html_diff(near.diff) + "</div>")

        if result.notes:
            out.append('<ul class="notes">')
            for note in result.notes:
                out.append("<li>" + html.escape(note) + "</li>")
            out.append("</ul>")
        out.append("</section>")

    out.append(
        "<footer>Every verified claim was matched as a normalized exact substring of the source text. "
        "Near misses are diagnostics only and never count as verified.</footer>"
    )
    out.append("</main>")
    out.append("</body>")
    out.append("</html>")
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------
# Terminal
# ----------------------------------------------------------------------
_ANSI = {
    "reset": "\x1b[0m",
    "bold": "\x1b[1m",
    "dim": "\x1b[2m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "red": "\x1b[31m",
    "cyan": "\x1b[36m",
}

_STATUS_COLORS = {
    Status.VERIFIED: "green",
    Status.WRONG_PAGE: "yellow",
    Status.NOT_FOUND: "red",
}


def _paint(text: str, color: Optional[str], use_color: bool) -> str:
    if not use_color or not color:
        return text
    return f"{_ANSI[color]}{text}{_ANSI['reset']}"


def render_terminal(report: ReportData, use_color: bool = False) -> str:
    """Compact terminal summary of a verification run."""
    summary = report.summary
    lines: List[str] = []
    for result in report.results:
        mark = STATUS_MARKS[result.status]
        color = _STATUS_COLORS[result.status]
        quoted = shorten(result.quote, 72)
        detail = ""
        if result.status is Status.VERIFIED:
            detail = f"p.{page_label(result.pages_found)}"
        elif result.status is Status.WRONG_PAGE:
            detail = f"claimed p.{result.expected_page}, found p.{page_label(result.pages_found)}"
        elif result.near_miss is not None:
            detail = f"closest p.{result.near_miss.page} (sim {result.near_miss.similarity:.2f})"
        lines.append(
            f"{_paint(mark, color, use_color)} {result.claim_id}  "
            f"{_paint(STATUS_LABELS[result.status], color, use_color)}  "
            f"{_paint(detail, 'dim', use_color)}  \"{quoted}\""
        )
    lines.append("")
    summary_text = (
        f"{summary.total} claim(s): {summary.verified} verified, "
        f"{summary.wrong_page} wrong page, {summary.not_found} not found "
        f"({summary.pass_rate * 100:.1f}% pass rate)"
    )
    color = "green" if summary.all_verified else "red"
    lines.append(_paint(summary_text, color, use_color))
    return "\n".join(lines) + "\n"


def render_single_terminal(result: VerificationResult, use_color: bool = False) -> str:
    """Detailed terminal output for one ``check`` invocation."""
    lines: List[str] = []
    color = _STATUS_COLORS[result.status]
    lines.append(
        f"{_paint(STATUS_MARKS[result.status], color, use_color)} "
        f"{_paint(STATUS_LABELS[result.status].upper(), color, use_color)} "
        f"({result.claim_id})"
    )
    for match in result.matches:
        for span in match.spans:
            lines.append(
                f"  page {span.page}, characters {span.start}-{span.end}: "
                f"\"{shorten(match.matched_text, 160)}\""
            )
    if result.near_miss is not None:
        near = result.near_miss
        lines.append(
            f"  closest passage (NOT a verification): page {near.page}, "
            f"similarity {near.similarity:.2f}"
        )
        lines.append(f"    \"{shorten(near.candidate_text, 160)}\"")
    for note in result.notes:
        lines.append("  note: " + note)
    lines.append(f"  result: {1 if result.verified else 0}/1 verified")
    return "\n".join(lines) + "\n"
