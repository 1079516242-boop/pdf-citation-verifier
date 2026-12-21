"""Loading and validating batches of claimed quotes."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional

SUPPORTED_FORMATS = ("auto", "json", "jsonl", "lines")


class ClaimInputError(ValueError):
    """The claims file is missing, malformed or contains invalid fields."""


@dataclass(frozen=True)
class Claim:
    """One claimed quote from a document, optionally with a claimed page."""

    claim_id: str
    quote: str
    page: Optional[int] = None
    note: Optional[str] = None


def _as_page(value: Any, where: str) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ClaimInputError(f"{where}: 'page' must be a positive integer")
    if value < 1:
        raise ClaimInputError(f"{where}: 'page' must be >= 1")
    return value


def _as_claim(item: Any, fallback_id: str, where: str) -> Claim:
    if isinstance(item, str):
        if not item.strip():
            raise ClaimInputError(f"{where}: empty quote")
        return Claim(claim_id=fallback_id, quote=item)
    if not isinstance(item, dict):
        raise ClaimInputError(f"{where}: expected an object or a string quote")
    quote = item.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        raise ClaimInputError(f"{where}: 'quote' must be a non-empty string")
    raw_id = item.get("id", fallback_id)
    if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)):
        raise ClaimInputError(f"{where}: 'id' must be a string or integer")
    claim_id = str(raw_id).strip()
    if not claim_id:
        raise ClaimInputError(f"{where}: 'id' must not be blank")
    page = _as_page(item.get("page"), where)
    note_value = item.get("note")
    if note_value is not None and not isinstance(note_value, str):
        raise ClaimInputError(f"{where}: 'note' must be a string")
    return Claim(claim_id=claim_id, quote=quote, page=page, note=note_value)


def _unique_id(candidate: str, used: set) -> str:
    if candidate not in used:
        return candidate
    suffix = 2
    while f"{candidate}-{suffix}" in used:
        suffix += 1
    return f"{candidate}-{suffix}"


def _validate_claims(items: Sequence[Any], source_label: str) -> List[Claim]:
    claims: List[Claim] = []
    used_ids = set()
    for index, item in enumerate(items, start=1):
        where = f"{source_label} item {index}"
        claim = _as_claim(item, f"claim-{index}", where)
        if claim.claim_id in used_ids:
            raise ClaimInputError(f"{where}: duplicate claim id '{claim.claim_id}'")
        used_ids.add(claim.claim_id)
        claims.append(claim)
    if not claims:
        raise ClaimInputError(f"{source_label}: no claims found")
    return claims


def parse_claims_text(text: str, fmt: str = "auto", source_label: str = "claims") -> List[Claim]:
    """Parse claim definitions from JSON, JSON Lines or plain lines."""
    if fmt not in SUPPORTED_FORMATS:
        raise ClaimInputError(
            f"unsupported claims format '{fmt}'; expected one of {', '.join(SUPPORTED_FORMATS)}"
        )
    stripped = text.lstrip("\ufeff \t\r\n")
    if not stripped:
        raise ClaimInputError(f"{source_label}: file is empty")

    detected = fmt
    if fmt == "auto":
        if stripped.startswith("["):
            detected = "json"
        elif stripped.startswith("{"):
            try:
                json.loads(text)
                detected = "json"
            except json.JSONDecodeError:
                lines = [line for line in text.splitlines() if line.strip()]
                if lines and all(_looks_like_json_object(line) for line in lines):
                    detected = "jsonl"
                else:
                    detected = "json"
        else:
            lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
            if lines and all(_looks_like_json_object(line) for line in lines):
                detected = "jsonl"
            else:
                detected = "lines"

    if detected == "json":
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ClaimInputError(f"{source_label}: invalid JSON ({exc.msg} at line {exc.lineno})") from exc
        if isinstance(payload, dict):
            if "claims" in payload:
                payload = payload["claims"]
            elif "quote" in payload:
                payload = [payload]
            else:
                raise ClaimInputError(
                    f"{source_label}: JSON object must contain a 'claims' list or a single 'quote'"
                )
        if not isinstance(payload, list):
            raise ClaimInputError(f"{source_label}: JSON must be a list of claims or {{'claims': [...]}}")
        return _validate_claims(payload, source_label)

    if detected == "jsonl":
        items: List[Any] = []
        for line_no, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ClaimInputError(f"{source_label} line {line_no}: invalid JSON ({exc.msg})") from exc
        return _validate_claims(items, source_label)

    claims: List[Claim] = []
    used_ids = set()
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        quote = line.strip()
        claim_id = _unique_id(f"line-{line_no}", used_ids)
        used_ids.add(claim_id)
        claims.append(Claim(claim_id=claim_id, quote=quote))
    if not claims:
        raise ClaimInputError(f"{source_label}: no claims found")
    return claims


def _looks_like_json_object(line: str) -> bool:
    stripped = line.strip()
    if not (stripped.startswith("{") and stripped.endswith("}")):
        return False
    try:
        return isinstance(json.loads(stripped), dict)
    except json.JSONDecodeError:
        return False


def load_claims(path: str, fmt: str = "auto") -> List[Claim]:
    """Read claims from a file path, or from stdin when ``path == "-"``."""
    if path == "-":
        text = sys.stdin.read()
        label = "stdin"
    else:
        file_path = Path(path)
        if not file_path.exists():
            raise ClaimInputError(f"claims file not found: {path}")
        try:
            text = file_path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ClaimInputError(f"claims file is not valid UTF-8: {path}") from exc
        label = file_path.name
    return parse_claims_text(text, fmt=fmt, source_label=label)


def claims_to_tuples(claims: Sequence[Claim]):
    """Convert Claim objects into the (claim_id, page, quote) triples used by the verifier."""
    return [(claim.claim_id, claim.page, claim.quote) for claim in claims]
