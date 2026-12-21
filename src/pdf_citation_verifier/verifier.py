"""The verification engine: exact substring lookup plus honest diagnostics."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .index import DocumentIndex
from .models import Match, NearMiss, Status, VerificationResult
from .normalize import NormalizationConfig, normalize_text
from .tokens import find_near_miss


@dataclass
class VerificationConfig:
    """Tuning knobs for quote verification.

    ``near_miss`` controls only whether a failed lookup collects diagnostic
    information.  It never relaxes the exact-match requirement.
    """

    normalization: NormalizationConfig = field(default_factory=NormalizationConfig)
    max_matches: int = 20
    near_miss: bool = True
    near_miss_threshold: float = 0.45
    near_miss_max_ops: int = 40


class CitationVerifier:
    """Verify that claimed quotes appear verbatim in a document."""

    def __init__(
        self,
        index: DocumentIndex,
        config: Optional[VerificationConfig] = None,
    ) -> None:
        self.config = config or VerificationConfig()
        # The index must normalize with the same settings used for quotes.
        if index.config != self.config.normalization:
            index = DocumentIndex(index.pages, self.config.normalization)
        self.index = index

    @classmethod
    def from_pages(
        cls,
        pages: Sequence[str],
        config: Optional[VerificationConfig] = None,
    ) -> CitationVerifier:
        effective = config or VerificationConfig()
        return cls(DocumentIndex(pages, effective.normalization), effective)

    # ------------------------------------------------------------------
    # Single quote
    # ------------------------------------------------------------------
    def verify(
        self,
        quote: str,
        page: Optional[int] = None,
        claim_id: str = "claim-1",
    ) -> VerificationResult:
        """Verify one quote, optionally asserting the page it is claimed to be on."""
        if not isinstance(quote, str):
            raise TypeError("quote must be a string")
        if not quote.strip():
            raise ValueError("quote must not be empty")
        if page is not None:
            if isinstance(page, bool) or not isinstance(page, int):
                raise TypeError("page must be an integer")
            if page < 1 or page > self.index.page_count:
                raise ValueError(
                    f"page {page} is out of range (1..{self.index.page_count})"
                )

        norm_quote = normalize_text(quote, self.config.normalization).text
        if not norm_quote:
            return VerificationResult(
                claim_id=claim_id,
                quote=quote,
                status=Status.NOT_FOUND,
                expected_page=page,
                notes=["Quote contains no searchable characters after normalization."],
            )

        if page is not None:
            page_hits = self.index.find_all(norm_quote, page=page, max_matches=self.config.max_matches)
            if page_hits:
                matches = self._build_matches(page_hits)
                notes = self._duplicate_note(matches)
                return VerificationResult(
                    claim_id=claim_id,
                    quote=quote,
                    status=Status.VERIFIED,
                    expected_page=page,
                    matches=matches,
                    notes=notes,
                )
            other_hits = self.index.find_all(norm_quote, max_matches=self.config.max_matches)
            if other_hits:
                matches = self._build_matches(other_hits)
                pages = _pages_of(matches)
                notes = [
                    (
                        "Quote does not appear on the claimed page "
                        f"{page}, but was found verbatim on page(s) {', '.join(map(str, pages))}."
                    )
                ]
                return VerificationResult(
                    claim_id=claim_id,
                    quote=quote,
                    status=Status.WRONG_PAGE,
                    expected_page=page,
                    matches=matches,
                    notes=notes,
                )
            return self._not_found(claim_id, quote, page, norm_quote)

        hits = self.index.find_all(norm_quote, max_matches=self.config.max_matches)
        if hits:
            matches = self._build_matches(hits)
            return VerificationResult(
                claim_id=claim_id,
                quote=quote,
                status=Status.VERIFIED,
                expected_page=None,
                matches=matches,
                notes=self._duplicate_note(matches),
            )
        return self._not_found(claim_id, quote, None, norm_quote)

    # ------------------------------------------------------------------
    # Batch of quotes
    # ------------------------------------------------------------------
    def verify_many(
        self,
        items: Iterable[Tuple[str, Optional[int], str]],
    ) -> List[VerificationResult]:
        """Verify ``(claim_id, page, quote)`` triples in order."""
        results: List[VerificationResult] = []
        for claim_id, page, quote in items:
            results.append(self.verify(quote, page=page, claim_id=claim_id))
        return results

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _build_matches(self, hits: Sequence[Tuple[int, int]]) -> List[Match]:
        matches: List[Match] = []
        for start, end in hits:
            spans = self.index.spans_for(start, end)
            if not spans:
                continue
            matches.append(
                Match(
                    start_page=spans[0].page,
                    end_page=spans[-1].page,
                    spans=spans,
                    matched_text=self.index.original_text_for(start, end),
                )
            )
        return matches

    def _duplicate_note(self, matches: Sequence[Match]) -> List[str]:
        if len(matches) > 1:
            pages = _pages_of(matches)
            return [
                (
                    f"Quote occurs {len(matches)} times (page(s) {', '.join(map(str, pages))}); "
                    "all occurrences are listed."
                )
            ]
        return []

    def _not_found(
        self,
        claim_id: str,
        quote: str,
        page: Optional[int],
        norm_quote: str,
    ) -> VerificationResult:
        near_miss: Optional[NearMiss] = None
        notes = ["Quote does not appear verbatim anywhere in the document."]
        if self.config.near_miss:
            near_miss = find_near_miss(
                self.index,
                norm_quote,
                threshold=self.config.near_miss_threshold,
                max_ops=self.config.near_miss_max_ops,
            )
            if near_miss is not None:
                notes.append(
                    f"Closest passage is on page {near_miss.page} "
                    f"(similarity {near_miss.similarity:.2f}); it is NOT a verification."
                )
        return VerificationResult(
            claim_id=claim_id,
            quote=quote,
            status=Status.NOT_FOUND,
            expected_page=page,
            matches=[],
            near_miss=near_miss,
            notes=notes,
        )


def _pages_of(matches: Sequence[Match]) -> List[int]:
    pages = {span.page for match in matches for span in match.spans}
    return sorted(pages)
