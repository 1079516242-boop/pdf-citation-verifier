"""Tokenization, near-miss search and word-level diffs.

Nothing in this module ever turns an unverified quote into a verified one.
Its only job is to explain *why* a quote was not found by pointing at the most
similar passage and the words that differ.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import List, Optional, Tuple

from .index import DocumentIndex
from .models import DiffKind, DiffOp, NearMiss
from .normalize import truncate

# Words (including internal apostrophes) or single non-word, non-space symbols.
TOKEN_RE = re.compile(r"\w+(?:'\w+)*|[^\w\s]", re.UNICODE)
_PUNCTUATION_RE = re.compile(r"^[^\w\s]$")
_OPENERS = set("([{\"'")


@dataclass(frozen=True)
class Token:
    """A token together with its character offsets in the tokenized string."""

    text: str
    start: int
    end: int


def tokenize(text: str) -> List[Token]:
    """Split normalized text into word and punctuation tokens."""
    return [Token(match.group(0), match.start(), match.end()) for match in TOKEN_RE.finditer(text)]


def join_tokens(tokens: Sequence[str]) -> str:
    """Join tokens back into readable text with sensible spacing around punctuation."""
    result = ""
    previous_was_opener = False
    for token in tokens:
        if not token:
            continue
        is_opener = token in _OPENERS
        if not result:
            result = token
        elif is_opener:
            result += token if previous_was_opener else " " + token
        elif _PUNCTUATION_RE.match(token) or previous_was_opener:
            result += token
        else:
            result += " " + token
        previous_was_opener = is_opener
    return result


def _window_start(anchor_in_quote: int, anchor_in_page: int, page_len: int, quote_len: int) -> int:
    """Pick a page window start that centers the longest shared token run."""
    start = anchor_in_page - anchor_in_quote
    if page_len <= quote_len:
        return 0
    return max(0, min(start, page_len - quote_len))


def _diff_ops(
    quote_tokens: Sequence[str],
    source_tokens: Sequence[str],
    opcodes: Sequence[Tuple[str, int, int, int, int]],
    max_ops: int,
) -> Tuple[DiffOp, ...]:
    ops: List[DiffOp] = []
    for tag, q_start, q_end, s_start, s_end in opcodes:
        if len(ops) >= max_ops:
            break
        quote_piece = " ".join(quote_tokens[q_start:q_end])
        source_piece = " ".join(source_tokens[s_start:s_end])
        if tag == "equal":
            kind = DiffKind.EQUAL
        elif tag == "replace":
            kind = DiffKind.REPLACE
        elif tag == "delete":
            kind = DiffKind.QUOTE_ONLY
        else:
            kind = DiffKind.SOURCE_ONLY
        ops.append(DiffOp(kind, quote_piece, source_piece))
    return tuple(ops)


def find_near_miss(
    index: DocumentIndex,
    norm_quote: str,
    threshold: float = 0.45,
    max_ops: int = 40,
    max_chars: int = 320,
) -> Optional[NearMiss]:
    """Locate the most similar passage to ``norm_quote`` across all pages.

    Returns ``None`` when the best token-level similarity is below
    ``threshold``.  The returned object is purely informational.
    """
    quote_tokens = [token.text for token in tokenize(norm_quote)]
    if not quote_tokens:
        return None
    quote_len = len(quote_tokens)

    best_score = -1.0
    best_page = -1
    best_start = 0
    best_end = 0
    best_opcodes: Optional[List[Tuple[str, int, int, int, int]]] = None
    best_source_tokens: Optional[List[str]] = None

    for page_no in range(1, index.page_count + 1):
        page_norm = index.page_normalized(page_no)
        page_tokens = tokenize(page_norm.text)
        if not page_tokens:
            continue
        page_strings = [token.text for token in page_tokens]

        anchor = SequenceMatcher(None, quote_tokens, page_strings, autojunk=False)
        block = anchor.find_longest_match(0, quote_len, 0, len(page_strings))
        window_start = _window_start(block.a, block.b, len(page_strings), quote_len)
        window_end = min(len(page_strings), window_start + max(quote_len, 1))
        if window_end <= window_start:
            continue
        window = page_strings[window_start:window_end]

        matcher = SequenceMatcher(None, quote_tokens, window, autojunk=False)
        score = matcher.ratio()
        if score > best_score:
            best_score = score
            best_page = page_no
            best_start = window_start
            best_end = window_end
            best_opcodes = matcher.get_opcodes()
            best_source_tokens = window

    if best_page == -1 or best_score < threshold or best_opcodes is None:
        return None

    page_norm = index.page_normalized(best_page)
    page_tokens = tokenize(page_norm.text)
    original_page = index.page_text(best_page)
    start_token = page_tokens[best_start]
    end_token = page_tokens[best_end - 1]
    orig_start = page_norm.origins[start_token.start]
    orig_end = page_norm.origins[end_token.end - 1] + 1
    candidate = truncate(original_page[orig_start:orig_end], max_chars)

    ops = _diff_ops(
        quote_tokens,
        best_source_tokens or [],
        best_opcodes,
        max_ops=max_ops,
    )
    return NearMiss(
        page=best_page,
        similarity=round(best_score, 4),
        candidate_text=candidate,
        diff=ops,
    )


def format_diff(diff: Sequence[DiffOp]) -> str:
    """Render diff operations with ``[-quote only-]`` / ``{+source only+}`` markers."""
    pieces: List[str] = []
    for op in diff:
        if op.kind is DiffKind.EQUAL:
            pieces.append(op.quote_text)
        elif op.kind is DiffKind.REPLACE:
            pieces.append(f"[-{op.quote_text}-]{{+{op.source_text}+}}")
        elif op.kind is DiffKind.QUOTE_ONLY:
            pieces.append(f"[-{op.quote_text}-]")
        else:
            pieces.append(f"{{+{op.source_text}+}}")
    return " ".join(piece for piece in pieces if piece)


def diff_counts(diff: Sequence[DiffOp]) -> Tuple[int, int, int]:
    """Return (equal, quote_only, source_only) token counts for a quick summary."""
    equal = quote_only = source_only = 0
    for op in diff:
        if op.kind is DiffKind.EQUAL:
            equal += len(op.quote_text.split())
        elif op.kind is DiffKind.REPLACE:
            quote_only += len(op.quote_text.split())
            source_only += len(op.source_text.split())
        elif op.kind is DiffKind.QUOTE_ONLY:
            quote_only += len(op.quote_text.split())
        else:
            source_only += len(op.source_text.split())
    return equal, quote_only, source_only
