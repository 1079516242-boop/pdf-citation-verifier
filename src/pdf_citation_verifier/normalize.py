"""Deterministic text normalization with an index map back to the source.

PDF extractors routinely break words across lines with hyphens, emit curly
quotes, ligatures (``fi``, ``fl``) and runs of whitespace.  Two strings that a
human reads identically must compare identically here, without ever guessing or
fuzzy-matching.  Every normalized character remembers which original character
it came from, so a match can be reported as exact page and character offsets in
the untouched document.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Tuple

# Characters that may be collapsed into a plain ASCII character *after* NFKC.
CHAR_MAP: Dict[str, str] = {
    # Single quotes and apostrophes.
    "\u2018": "'",  # left single quotation mark
    "\u2019": "'",  # right single quotation mark
    "\u201a": "'",  # single low-9 quotation mark
    "\u201b": "'",  # single high-reversed-9 quotation mark
    "\u2032": "'",  # prime
    "\u0060": "'",  # grave accent
    "\u00b4": "'",  # acute accent
    # Double quotes.
    "\u201c": '"',  # left double quotation mark
    "\u201d": '"',  # right double quotation mark
    "\u201e": '"',  # double low-9 quotation mark
    "\u201f": '"',  # double high-reversed-9 quotation mark
    "\u2033": '"',  # double prime
    "\u00ab": '"',  # left-pointing double angle quotation mark
    "\u00bb": '"',  # right-pointing double angle quotation mark
    # Hyphens and dashes.  All become ASCII hyphen-minus.
    "\u2010": "-",  # hyphen
    "\u2011": "-",  # non-breaking hyphen
    "\u2012": "-",  # figure dash
    "\u2013": "-",  # en dash
    "\u2014": "-",  # em dash
    "\u2015": "-",  # horizontal bar
    "\u2212": "-",  # minus sign
    "\u2043": "-",  # hyphen bullet
    # Slashes.
    "\u2044": "/",  # fraction slash
    "\u2215": "/",  # division slash
}

# Characters that carry no lexical meaning and are removed entirely.
DROP_CHARS = frozenset(
    {
        "\u00ad",  # soft hyphen
        "\u200b",  # zero width space
        "\u200c",  # zero width non-joiner
        "\u200d",  # zero width joiner
        "\u2060",  # word joiner
        "\ufeff",  # zero width no-break space / BOM
    }
)

# Hyphen characters that may be split across a line break in a PDF text layer.
_LINE_END_HYPHENS = frozenset({"-", "\u2010", "\u2011"})

_WHITESPACE_RE = re.compile(r"\s")


@dataclass(frozen=True)
class NormalizationConfig:
    """Options controlling how two texts are made comparable.

    The default is deliberately conservative and lossless in meaning: case is
    folded, typographic variants of quotes and dashes are unified, Unicode is
    NFKC-normalized, whitespace runs collapse to one space and words hyphenated
    at a line break are re-joined.  Nothing is re-worded and nothing is
    fuzzy-matched.
    """

    case_sensitive: bool = False
    collapse_whitespace: bool = True
    dehyphenate: bool = True
    normalize_unicode: bool = True


@dataclass(frozen=True)
class NormalizedText:
    """A normalized string plus the origin of every normalized character."""

    text: str
    origins: Tuple[int, ...]
    original_length: int

    def __len__(self) -> int:
        return len(self.text)

    def original_range(self, start: int, end: int) -> Tuple[int, int]:
        """Map a non-empty normalized ``[start, end)`` span back to the source."""
        if start < 0 or end > len(self.text) or end < start:
            raise IndexError("normalized span out of range")
        if end == start:
            return (0, 0)
        return (self.origins[start], self.origins[end - 1] + 1)


def _map_character(ch: str, config: NormalizationConfig) -> str:
    """Return the normalized replacement for one source character."""
    if ch in DROP_CHARS:
        return ""
    expanded = unicodedata.normalize("NFKC", ch) if config.normalize_unicode else ch
    out: List[str] = []
    for piece in expanded:
        if piece in DROP_CHARS:
            continue
        mapped = CHAR_MAP.get(piece, piece)
        if not config.case_sensitive:
            mapped = mapped.casefold()
        out.append(mapped)
    return "".join(out)


def normalize_text(text: str, config: NormalizationConfig | None = None) -> NormalizedText:
    """Normalize ``text`` and keep a per-character map back to the original."""
    if config is None:
        config = NormalizationConfig()
    if not isinstance(text, str):
        raise TypeError("text must be a str")

    chars: List[str] = []
    origins: List[int] = []
    pending_space = False
    pending_space_origin = -1
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]

        # Re-join a word split across a line break: "obli-\ngation" -> "obligation".
        # Only when the hyphen directly follows a word character and the next
        # non-blank character is alphanumeric, so dash bullets keep their dash.
        if (
            config.dehyphenate
            and ch in _LINE_END_HYPHENS
            and not pending_space
            and chars
            and (chars[-1].isalnum() or chars[-1] in "\"')]")
        ):
            j = i + 1
            while j < n and text[j] in " \t":
                j += 1
            if j < n and text[j] in "\r\n":
                if text[j] == "\r" and j + 1 < n and text[j + 1] == "\n":
                    j += 2
                else:
                    j += 1
                while j < n and text[j] in " \t":
                    j += 1
                if j < n and text[j].isalnum():
                    i = j
                    continue

        if ch.isspace():
            if config.collapse_whitespace:
                if chars and not pending_space:
                    pending_space = True
                    pending_space_origin = i
            else:
                chars.append(ch)
                origins.append(i)
            i += 1
            continue

        mapped = _map_character(ch, config)
        if not mapped:
            i += 1
            continue
        if _WHITESPACE_RE.match(mapped):
            # NFKC turned the character into whitespace (e.g. NBSP).
            if config.collapse_whitespace:
                if chars and not pending_space:
                    pending_space = True
                    pending_space_origin = i
            else:
                chars.append(mapped)
                origins.append(i)
            i += 1
            continue

        if pending_space and chars:
            chars.append(" ")
            origins.append(pending_space_origin)
        pending_space = False
        for piece in mapped:
            chars.append(piece)
            origins.append(i)
        i += 1

    return NormalizedText(text="".join(chars), origins=tuple(origins), original_length=n)


def normalize_quote(quote: str, config: NormalizationConfig | None = None) -> str:
    """Convenience wrapper returning only the normalized string of a quote."""
    return normalize_text(quote, config).text


def count_words(text: str) -> int:
    """Rough word count used for diagnostics (non-whitespace runs)."""
    return len([token for token in re.split(r"\s+", text.strip()) if token])


def collapse_spaces(text: str) -> str:
    """Collapse every whitespace run in ``text`` into a single space."""
    return " ".join(text.split())


def truncate(text: str, limit: int, ellipsis: str = "...") -> str:
    """Truncate ``text`` to at most ``limit`` characters."""
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit <= len(ellipsis):
        return text[:limit]
    return text[: limit - len(ellipsis)].rstrip() + ellipsis
