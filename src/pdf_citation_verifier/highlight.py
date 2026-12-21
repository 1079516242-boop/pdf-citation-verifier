"""Excerpts and highlighted fragments used by the report renderers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import List

from .models import DiffKind, DiffOp, Match, PageSpan
from .normalize import collapse_spaces, truncate

DEFAULT_CONTEXT = 90


@dataclass(frozen=True)
class Excerpt:
    """A matched span with a little surrounding context, whitespace collapsed."""

    prefix: str
    match: str
    suffix: str

    def to_dict(self) -> dict:
        return {"prefix": self.prefix, "match": self.match, "suffix": self.suffix}


def _clean(text: str) -> str:
    return collapse_spaces(text)


def excerpt_for_span(
    page_text: str,
    span: PageSpan,
    context: int = DEFAULT_CONTEXT,
) -> Excerpt:
    """Build a readable excerpt around ``span`` in ``page_text``."""
    start = max(0, span.start - context)
    end = min(len(page_text), span.end + context)
    prefix = _clean(page_text[start:span.start])
    match = _clean(page_text[span.start:span.end])
    suffix = _clean(page_text[span.end:end])
    if start > 0:
        prefix = "... " + prefix
    if end < len(page_text):
        suffix = suffix + " ..."
    return Excerpt(prefix=prefix.strip(), match=match, suffix=suffix.strip())


def match_excerpts(page_texts: Sequence[str], match: Match, context: int = DEFAULT_CONTEXT) -> List[Excerpt]:
    """One excerpt per page span of a match."""
    excerpts: List[Excerpt] = []
    for span in match.spans:
        page_text = page_texts[span.page - 1] if 0 < span.page <= len(page_texts) else ""
        excerpts.append(excerpt_for_span(page_text, span, context=context))
    return excerpts


@dataclass(frozen=True)
class DiffFragment:
    """A contiguous run of diff output with a single kind, ready to render."""

    kind: str
    text: str


def merge_diff_ops(diff: Sequence[DiffOp]) -> List[DiffFragment]:
    """Merge consecutive diff operations of the same kind for display."""
    fragments: List[DiffFragment] = []
    for op in diff:
        kind = op.kind.value
        if op.kind is DiffKind.EQUAL:
            text = op.quote_text
        elif op.kind is DiffKind.REPLACE:
            pieces = []
            if op.quote_text:
                pieces.append(f"-{op.quote_text}")
            if op.source_text:
                pieces.append(f"+{op.source_text}")
            text = " ".join(pieces)
            kind = "replace"
        elif op.kind is DiffKind.QUOTE_ONLY:
            text = op.quote_text
        else:
            text = op.source_text
        if fragments and fragments[-1].kind == kind:
            previous = fragments[-1]
            fragments[-1] = DiffFragment(kind, f"{previous.text} {text}".strip())
        elif text:
            fragments.append(DiffFragment(kind, text))
    return fragments


def shorten(text: str, limit: int = 140) -> str:
    """Collapse whitespace and truncate for one-line table cells."""
    return truncate(collapse_spaces(text), limit)


def page_label(pages: Sequence[int]) -> str:
    """Format a sorted page list compactly, e.g. ``[1, 2, 5] -> "1-2, 5"``."""
    if not pages:
        return "-"
    ordered = sorted(set(pages))
    ranges: List[str] = []
    start = previous = ordered[0]
    for page in ordered[1:]:
        if page == previous + 1:
            previous = page
            continue
        ranges.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = page
    ranges.append(str(start) if start == previous else f"{start}-{previous}")
    return ", ".join(ranges)
