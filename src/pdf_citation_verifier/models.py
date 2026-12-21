"""Data models shared by the verifier, the loaders and the report renderers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = "1.0"


class Status(str, Enum):
    """Outcome of checking one quote against a document."""

    VERIFIED = "verified"
    WRONG_PAGE = "wrong_page"
    NOT_FOUND = "not_found"


class DiffKind(str, Enum):
    """How a run of tokens differs between a quote and a candidate passage."""

    EQUAL = "equal"
    REPLACE = "replace"
    QUOTE_ONLY = "quote_only"
    SOURCE_ONLY = "source_only"


@dataclass(frozen=True)
class PageSpan:
    """A half-open character range ``[start, end)`` in one original page text."""

    page: int
    start: int
    end: int

    def __post_init__(self) -> None:
        if self.page < 1:
            raise ValueError("page numbers are 1-based")
        if self.start < 0 or self.end < self.start:
            raise ValueError("invalid span offsets")

    @property
    def length(self) -> int:
        return self.end - self.start

    def to_dict(self) -> Dict[str, int]:
        return {"page": self.page, "start": self.start, "end": self.end}


@dataclass(frozen=True)
class Match:
    """An exact occurrence of a normalized quote in the document."""

    start_page: int
    end_page: int
    spans: Tuple[PageSpan, ...]
    matched_text: str

    @property
    def pages(self) -> List[int]:
        return sorted({span.page for span in self.spans})

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pages": self.pages,
            "start_page": self.start_page,
            "end_page": self.end_page,
            "spans": [span.to_dict() for span in self.spans],
            "matched_text": self.matched_text,
        }


@dataclass(frozen=True)
class DiffOp:
    """One token-level edit between the claimed quote and a source passage."""

    kind: DiffKind
    quote_text: str
    source_text: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "kind": self.kind.value,
            "quote_text": self.quote_text,
            "source_text": self.source_text,
        }


@dataclass(frozen=True)
class NearMiss:
    """The closest passage found for a quote that could NOT be verified.

    A near miss is a diagnostic aid only. It never changes the status of a
    claim: a claim with a near miss is still ``not_found``.
    """

    page: int
    similarity: float
    candidate_text: str
    diff: Tuple[DiffOp, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page": self.page,
            "similarity": self.similarity,
            "candidate_text": self.candidate_text,
            "diff": [op.to_dict() for op in self.diff],
        }


@dataclass
class VerificationResult:
    """Result of verifying a single claimed quote."""

    claim_id: str
    quote: str
    status: Status
    expected_page: Optional[int] = None
    matches: List[Match] = field(default_factory=list)
    near_miss: Optional[NearMiss] = None
    notes: List[str] = field(default_factory=list)

    @property
    def verified(self) -> bool:
        return self.status is Status.VERIFIED

    @property
    def pages_found(self) -> List[int]:
        pages = {span.page for match in self.matches for span in match.spans}
        return sorted(pages)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "quote": self.quote,
            "status": self.status.value,
            "verified": self.verified,
            "expected_page": self.expected_page,
            "pages_found": self.pages_found,
            "matches": [match.to_dict() for match in self.matches],
            "near_miss": self.near_miss.to_dict() if self.near_miss else None,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class Summary:
    """Aggregate counts for a batch of verification results."""

    total: int
    verified: int
    wrong_page: int
    not_found: int

    @property
    def pass_rate(self) -> float:
        if self.total == 0:
            return 1.0
        return round(self.verified / self.total, 4)

    @property
    def all_verified(self) -> bool:
        return self.total == self.verified

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total": self.total,
            "verified": self.verified,
            "wrong_page": self.wrong_page,
            "not_found": self.not_found,
            "pass_rate": self.pass_rate,
            "all_verified": self.all_verified,
        }
