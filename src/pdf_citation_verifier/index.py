"""A searchable, page-aware index over a document's text pages."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from typing import List, Optional, Tuple

from .models import PageSpan
from .normalize import NormalizationConfig, NormalizedText, normalize_text


class DocumentIndex:
    """Normalized concatenation of all pages with full offset provenance.

    Pages are numbered from 1.  A single synthetic space separates neighboring
    pages in the normalized text so that a quote which runs across a page break
    can still be verified, and still be reported as two page spans.
    """

    def __init__(
        self,
        pages: Sequence[str],
        config: Optional[NormalizationConfig] = None,
    ) -> None:
        if isinstance(pages, (str, bytes)):
            raise TypeError("pages must be a sequence of page texts, not a single string")
        page_tuple = tuple(pages)
        if not page_tuple:
            raise ValueError("a document must contain at least one page")
        for page_no, page_text in enumerate(page_tuple, start=1):
            if not isinstance(page_text, str):
                raise TypeError(f"page {page_no} is not a string")

        self.config = config or NormalizationConfig()
        self._pages: Tuple[str, ...] = page_tuple
        self._page_norm: Tuple[NormalizedText, ...] = tuple(
            normalize_text(page_text, self.config) for page_text in self._pages
        )

        norm_chars: List[str] = []
        char_pages: List[int] = []
        char_offsets: List[int] = []
        page_starts: List[int] = []
        page_ranges: List[Tuple[int, int]] = []

        for page_no, normalized in enumerate(self._page_norm, start=1):
            if page_no > 1:
                # Synthetic separator between two pages; offset -1 marks it.
                norm_chars.append(" ")
                char_pages.append(page_no)
                char_offsets.append(-1)
            start = len(norm_chars)
            page_starts.append(start)
            for piece, origin in zip(normalized.text, normalized.origins):
                norm_chars.append(piece)
                char_pages.append(page_no)
                char_offsets.append(origin)
            page_ranges.append((start, len(norm_chars)))

        self._norm_text: str = "".join(norm_chars)
        self._char_pages: Tuple[int, ...] = tuple(char_pages)
        self._char_offsets: Tuple[int, ...] = tuple(char_offsets)
        self._page_starts: Tuple[int, ...] = tuple(page_starts)
        self._page_ranges: Tuple[Tuple[int, int], ...] = tuple(page_ranges)

    # ------------------------------------------------------------------
    # Basic properties
    # ------------------------------------------------------------------
    @property
    def page_count(self) -> int:
        return len(self._pages)

    @property
    def pages(self) -> Tuple[str, ...]:
        return self._pages

    @property
    def normalized_text(self) -> str:
        return self._norm_text

    @property
    def normalized_length(self) -> int:
        return len(self._norm_text)

    def __len__(self) -> int:
        return self.page_count

    def _check_page(self, page: int) -> None:
        if not isinstance(page, int) or isinstance(page, bool):
            raise TypeError("page must be an integer")
        if page < 1 or page > self.page_count:
            raise ValueError(f"page {page} is out of range (1..{self.page_count})")

    # ------------------------------------------------------------------
    # Access to original and normalized pages
    # ------------------------------------------------------------------
    def page_text(self, page: int) -> str:
        """Original text of a 1-based page."""
        self._check_page(page)
        return self._pages[page - 1]

    def page_normalized(self, page: int) -> NormalizedText:
        """Normalized text (and origin map) of a 1-based page."""
        self._check_page(page)
        return self._page_norm[page - 1]

    def page_norm_range(self, page: int) -> Tuple[int, int]:
        """``[start, end)`` range of one page inside the combined normalized text."""
        self._check_page(page)
        return self._page_ranges[page - 1]

    def page_of_norm_index(self, norm_index: int) -> int:
        """Return the 1-based page that owns a normalized character index."""
        if norm_index < 0 or norm_index >= len(self._norm_text):
            raise IndexError("normalized index out of range")
        return bisect_right(self._page_starts, norm_index)

    # ------------------------------------------------------------------
    # Mapping normalized spans back to the original document
    # ------------------------------------------------------------------
    def spans_for(self, norm_start: int, norm_end: int) -> Tuple[PageSpan, ...]:
        """Convert a normalized ``[start, end)`` span into original page spans."""
        if norm_start < 0 or norm_end > len(self._norm_text) or norm_end < norm_start:
            raise IndexError("normalized span out of range")
        spans: List[PageSpan] = []
        current_page = -1
        current_start = 0
        current_end = 0
        for k in range(norm_start, norm_end):
            origin = self._char_offsets[k]
            if origin < 0:
                continue
            page = self._char_pages[k]
            if page != current_page:
                if current_page != -1:
                    spans.append(PageSpan(current_page, current_start, current_end))
                current_page = page
                current_start = origin
                current_end = origin + 1
            elif origin + 1 > current_end:
                current_end = origin + 1
        if current_page != -1:
            spans.append(PageSpan(current_page, current_start, current_end))
        return tuple(spans)

    def original_text_for(self, norm_start: int, norm_end: int) -> str:
        """Original text covered by a normalized span, pages joined by newlines."""
        pieces = [
            self._pages[span.page - 1][span.start:span.end]
            for span in self.spans_for(norm_start, norm_end)
        ]
        return "\n".join(pieces)

    def page_original_range(self, page: int, norm_start: int, norm_end: int) -> Tuple[int, int]:
        """Map a normalized span inside one page to an original page offset range."""
        self._check_page(page)
        return self._page_norm[page - 1].original_range(norm_start, norm_end)

    # ------------------------------------------------------------------
    # Exact substring search
    # ------------------------------------------------------------------
    def find_all(
        self,
        norm_query: str,
        page: Optional[int] = None,
        max_matches: Optional[int] = None,
    ) -> List[Tuple[int, int]]:
        """Find every occurrence of ``norm_query`` as an exact substring.

        When ``page`` is given the search is confined to that page's own text
        (matches crossing a page boundary are not returned).  Overlapping
        occurrences are included.  Results are ordered by position.
        """
        if not norm_query:
            return []
        if max_matches is not None and max_matches <= 0:
            return []

        if page is not None:
            self._check_page(page)
            low, high = self._page_ranges[page - 1]
        else:
            low, high = 0, len(self._norm_text)

        found: List[Tuple[int, int]] = []
        cursor = low
        needle_len = len(norm_query)
        while cursor <= high - needle_len:
            index = self._norm_text.find(norm_query, cursor, high)
            if index == -1:
                break
            found.append((index, index + needle_len))
            if max_matches is not None and len(found) >= max_matches:
                break
            cursor = index + 1
        return found

    def count_occurrences(self, norm_query: str, page: Optional[int] = None) -> int:
        """Count exact occurrences without materializing the match list."""
        if not norm_query:
            return 0
        if page is not None:
            self._check_page(page)
            low, high = self._page_ranges[page - 1]
        else:
            low, high = 0, len(self._norm_text)
        count = 0
        cursor = low
        needle_len = len(norm_query)
        while cursor <= high - needle_len:
            index = self._norm_text.find(norm_query, cursor, high)
            if index == -1:
                break
            count += 1
            cursor = index + 1
        return count

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"DocumentIndex(pages={self.page_count}, "
            f"normalized_length={self.normalized_length})"
        )
