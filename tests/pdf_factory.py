"""Helpers to build tiny, valid, uncompressed PDFs for the test suite."""

from __future__ import annotations

from collections.abc import Sequence


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf_bytes(pages: Sequence[str]) -> bytes:
    """Return a minimal PDF 1.4 document with one Helvetica text page per entry."""
    if not pages:
        raise ValueError("at least one page is required")
    page_count = len(pages)
    page_ids = [3 + 2 * index for index in range(page_count)]
    content_ids = [4 + 2 * index for index in range(page_count)]
    font_id = 3 + 2 * page_count

    objects = {}
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode("ascii")

    for index, text in enumerate(pages):
        operations = ["BT", "/F1 11 Tf", "72 760 Td", "14 TL"]
        for line in text.split("\n"):
            operations.append(f"({_escape_pdf_text(line)}) Tj")
            operations.append("T*")
        operations.append("ET")
        stream = "\n".join(operations).encode("latin-1", "replace")
        objects[content_ids[index]] = (
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream"
        )
        objects[page_ids[index]] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> "
            f"/Contents {content_ids[index]} 0 R >>"
        ).encode("ascii")

    objects[font_id] = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    for object_id in range(1, font_id + 1):
        offsets[object_id] = len(output)
        output += f"{object_id} 0 obj\n".encode("ascii")
        output += objects[object_id]
        output += b"\nendobj\n"

    xref_position = len(output)
    output += f"xref\n0 {font_id + 1}\n".encode("ascii")
    output += b"0000000000 65535 f \n"
    for object_id in range(1, font_id + 1):
        output += f"{offsets[object_id]:010d} 00000 n \n".encode("ascii")
    output += (
        f"trailer\n<< /Size {font_id + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_position}\n%%EOF\n"
    ).encode("ascii")
    return bytes(output)
