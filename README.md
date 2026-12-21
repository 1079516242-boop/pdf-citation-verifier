# pdf-citation-verifier

**Deterministic verbatim verification and page location of quoted text in PDF and text documents.**

Large language models are very good at writing sentences that *sound* like contract clauses.
They are less good at making sure those sentences actually exist in the document you gave them.
`pdf-citation-verifier` is a small, dependency-light Python library and command-line tool that
answers one question with zero ambiguity:

> Does this quote appear **word for word** in the document — and if so, on which page and at which character offset?

It never paraphrases, never "improves", and never accepts a fuzzy match as verified. If a quote is
not an exact substring after conservative normalization, the claim is reported as **not found**.
As a diagnostic aid, the tool can point at the closest passage and show a word-level diff so you
can see exactly what was changed, added, or invented — but a near miss is explicitly **not**
a verification.

## The problem

Pipelines that extract obligations, citations, or key clauses from contracts, policies, filings and
technical specs usually ask an LLM to return quotes alongside its answers. Those quotes are what
reviewers trust. They are also the part most likely to be subtly wrong:

- a number changed (`thirty (30) days` → `sixty (60) days`);
- a negation dropped or added;
- two real clauses stitched together into one sentence that appears nowhere;
- a real quote attributed to the wrong page or section.

`pdf-citation-verifier` is the deterministic gate that runs after generation and before anyone
relies on the quote. It is deliberately boring: normalization rules are fixed, substring matching
is exact, and every hit is reported with page numbers and character offsets into the original
document text.

## What it does

- **Exact substring verification** over PDF, plain text, Markdown and HTML documents.
- **Page + character offsets** for every match, including quotes that span a page break.
- **Expected-page checking**: if you claim a quote is on page 4 and it is on page 7, the result is
  `wrong_page`, not a pass.
- **Conservative normalization**: Unicode NFKC (ligatures like `ﬁ` → `fi`), curly quotes and dashes
  unified, case folding, whitespace collapsing, and re-joining words hyphenated at a line break
  (`obli-\ngations` → `obligations`). No synonyms, no stemming, no reordering.
- **Near-miss diagnostics**: for failed quotes, the closest passage, a similarity score, and a
  token-level diff (`-sixty +thirty`) that shows what differs. Clearly labelled as *not verified*.
- **Batch mode** with JSON / JSONL / plain-line claim files and **JSON, Markdown, standalone HTML
  or terminal** reports.
- **CI-friendly exit codes**: `0` all verified, `1` at least one claim unverified, `2` input or
  document error.
- **Runs fully offline**: no network calls, no telemetry, no uploads. Your documents stay on your
  machine.

## What it does **not** do

- It does **not** decide whether a quote *supports* a claim. Verifying that words exist on a page
  is not the same as verifying that they mean what an answer says they mean. Read the excerpt.
- It does **not** accept fuzzy matches. Similarity scores are diagnostics only.
- It does **not** OCR scanned PDFs. If a PDF has no text layer, extract text with OCR first (for
  example `ocrmypdf`), then verify against the OCR'd PDF or text.
- It does **not** fix PDF text-extraction order. Multi-column layouts may extract in an order that
  breaks a phrase into pieces; `extract` lets you inspect exactly what text the tool saw.

## Installation

Python 3.9 or newer.

```bash
# From PyPI — core tool (plain text, Markdown and HTML; standard library only)
pip install pdf-citation-verifier

# From PyPI — with PDF support (adds pypdf)
pip install "pdf-citation-verifier[pdf]"
```

Or from a clone of this repository:

```bash
git clone https://github.com/1079516242-boop/pdf-citation-verifier.git
cd pdf-citation-verifier

# Core tool (plain text, Markdown and HTML; standard library only)
pip install .

# With PDF support (adds pypdf)
pip install ".[pdf]"

# Development (tests)
pip install ".[pdf,dev]"
```

Two console commands are installed: `pdf-citation-verifier` and its short alias `pcv`.
You can also run it without installing the scripts: `python -m pdf_citation_verifier ...`.

## Quick start

The repository ships a three-page sample contract in `examples/sample-contract.txt`
(pages are separated by form-feed characters).

### Verify one quote

```bash
pcv check examples/sample-contract.txt \
  --quote "The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date." \
  --page 2
```

```text
[OK] VERIFIED (claim-1)
  page 2, characters 32-122: "The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date."
  result: 1/1 verified
```

A quote that was altered from `thirty` to `sixty`:

```bash
pcv check examples/sample-contract.txt \
  --quote "The Supplier shall deliver the Deliverables within sixty (60) days of the Effective Date."
```

```text
[MISS] NOT FOUND (claim-1)
  closest passage (NOT a verification): page 2, similarity 0.88
    "The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date."
  note: Quote does not appear verbatim anywhere in the document.
  note: Closest passage is on page 2 (similarity 0.88); it is NOT a verification.
  result: 0/1 verified
```

Add `--json` for machine-readable output.

### Batch verification with a report

`examples/claims.sample.json` contains six claims: three verbatim quotes, one quote attributed to
the wrong page, and two fabricated ones.

```bash
pcv batch examples/sample-contract.txt examples/claims.sample.json
```

```text
[OK] c1  verified  p.1  "This Master Supply Agreement (the \"Agreement\") is entered into as of..."
[OK] c2  verified  p.2  "The Supplier shall deliver the Deliverables within thirty (30) days o..."
[OK] c3  verified  p.3  "The Customer’s obligations under clauses 6, 8 and 9 shall survive ter..."
[MISS] c4  not found  closest p.2 (sim 0.88)  "The Supplier shall deliver the Deliverables within sixty (60) days of..."
[PAGE?] c5  wrong page  claimed p.2, found p.3  "This Agreement shall be governed by and construed in accordance with..."
[MISS] c6  not found  closest p.3 (sim 0.67)  "Each party shall keep the other party's Confidential Information stri..."

6 claim(s): 3 verified, 1 wrong page, 2 not found (50.0% pass rate)
```

The command exits with code `1` because not every claim was verified (use
`--allow-unverified` to always exit `0`).

Write a report instead of printing to the terminal:

```bash
pcv batch examples/sample-contract.txt examples/claims.sample.json --output report.html
pcv batch examples/sample-contract.txt examples/claims.sample.json --output report.md --allow-unverified
pcv batch examples/sample-contract.txt examples/claims.sample.json --output report.json --allow-unverified
```

The report format is inferred from the output extension (`.html`, `.md`, `.json`) or set
explicitly with `--report text|json|md|html`. The HTML report is a single self-contained file
with highlighted excerpts and colour-coded diff fragments; it can be opened offline or printed.

### Inspect what was extracted

```bash
pcv extract examples/sample-contract.txt --pages 2
pcv info examples/sample-contract.txt
```

`extract` prints the text of selected pages as JSON; `info` shows page count, SHA-256, per-page
character and word counts.

## Claim files

`batch` accepts three formats (chosen automatically, or forced with `--format json|jsonl|lines`):

**JSON** — a list, a `{"claims": [...]}` object, or a single claim object:

```json
{
  "claims": [
    {"id": "c1", "page": 2, "quote": "The Supplier shall deliver ...", "note": "clause 4.1"},
    {"id": "c2", "quote": "Either party may terminate ... for convenience"}
  ]
}
```

- `quote` (required): the text to verify verbatim.
- `id` (optional): string or integer identifier; defaults to `claim-1`, `claim-2`, ... Duplicate
  explicit ids are rejected.
- `page` (optional): the 1-based page the quote is claimed to be on.
- `note` (optional): free text stored alongside the claim for your own reference.

**JSON Lines** — one claim object per line (`.jsonl` / `.ndjson`-style).

**Plain lines** — one quote per line; blank lines and lines starting with `#` are ignored.

Claims can also be read from stdin with `-`:

```bash
cat claims.json | pcv batch contract.pdf - --report json
```

## Exit codes

| Code | Meaning |
| ---: | --- |
| `0` | Every claim was verified (or `--allow-unverified` was passed to `batch`). |
| `1` | At least one claim was `wrong_page` or `not_found`. |
| `2` | Usage error, missing file, unsupported format, malformed claims file, bad page number. |

## Python API

```python
from pdf_citation_verifier import CitationVerifier, Status, load_document

document = load_document("contract.pdf")          # needs the [pdf] extra for PDFs
verifier = CitationVerifier.from_pages(document.pages)

result = verifier.verify(
    "The Supplier shall deliver the Deliverables within thirty (30) days of the Effective Date.",
    page=2,
)
if result.status is Status.VERIFIED:
    for match in result.matches:
        for span in match.spans:
            print(span.page, span.start, span.end, document.pages[span.page - 1][span.start:span.end])
else:
    print(result.status.value, result.notes)
    if result.near_miss:
        print(result.near_miss.page, result.near_miss.similarity, result.near_miss.candidate_text)
```

Batch API:

```python
verifier = CitationVerifier.from_pages(["page one text", "page two text"])
results = verifier.verify_many([
    ("c1", 1, "page one text"),
    ("c2", 2, "something that is not there"),
])
```

Raw text input does not need a file:

```python
from pdf_citation_verifier import document_from_text

document = document_from_text("first page\fsecond page")   # form feed separates pages
```

Rendering reports from results:

```python
from pdf_citation_verifier import ReportData, render_html, render_json, render_markdown

report = ReportData(
    source={"file": document.source, "kind": document.kind,
            "page_count": document.page_count, "sha256": document.sha256},
    page_texts=document.pages,
    results=results,
    generated_at="2026-01-01T00:00:00Z",
)
html_text = render_html(report)
```

## How matching works

For both the document and the quote, in this order:

1. **Drop invisible characters** (soft hyphen, zero-width space/joiners, BOM).
2. **Unicode NFKC** — expands ligatures (`ﬁ` → `fi`), full-width forms (`Ａ` → `A`), compatibility
   characters.
3. **Unify punctuation** — curly single/double quotes → `'` / `"`; en/em dashes, minus signs and
   non-breaking hyphens → `-`.
4. **Case fold** (unless `--case-sensitive`).
5. **Collapse whitespace runs** to a single space and trim leading/trailing whitespace.
6. **Re-join line-break hyphenation** (`obli-\ngation` → `obligation`) unless `--no-dehyphenate`.
   Only when the hyphen directly follows a word character and the next non-blank character is
   alphanumeric, so dash bullets and ranges are left intact.

Every normalized character keeps a pointer to its original index, page and offset, so a match is
reported against the **untouched** page text. Matching is then a literal substring search over the
normalized document, with pages joined by a single space so a quote can straddle a page break.

### Result statuses

| Status | Meaning |
| --- | --- |
| `verified` | The normalized quote is an exact substring; if a page was claimed, it occurs on that page. |
| `wrong_page` | The quote is an exact substring of the document, but not on the claimed page. `pages_found` and `matches` say where it is. |
| `not_found` | The quote is not an exact substring anywhere. `near_miss` (optional) suggests the closest passage. |

### JSON report schema (v1.0)

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-01-01T00:00:00Z",
  "tool": {"name": "pdf-citation-verifier", "version": "0.1.0"},
  "source": {"file": "contract.pdf", "kind": "pdf", "page_count": 3, "sha256": "..."},
  "summary": {"total": 6, "verified": 3, "wrong_page": 1, "not_found": 2,
              "pass_rate": 0.5, "all_verified": false},
  "results": [
    {
      "claim_id": "c2",
      "quote": "...",
      "status": "verified",
      "verified": true,
      "expected_page": 2,
      "pages_found": [2],
      "matches": [
        {"pages": [2], "start_page": 2, "end_page": 2,
         "spans": [{"page": 2, "start": 32, "end": 122}],
         "matched_text": "..."}
      ],
      "near_miss": null,
      "notes": []
    }
  ]
}
```

## Document support and limitations

| Format | Loader | Notes |
| --- | --- | --- |
| `.pdf` | `pypdf` (optional extra) | Text-layer PDFs only; scanned images need OCR first. Encrypted PDFs: `--password` or `PCV_PDF_PASSWORD`. |
| `.txt`, `.text` | built in | Form-feed (`\f`) separates pages; otherwise one page. UTF-8/UTF-16 BOM/Latin-1 decoded. |
| `.md`, `.markdown` | built in | One page unless form feeds are present. |
| `.html`, `.htm` | built in (stdlib parser) | Script/style/head dropped; block tags become line breaks; one page. |

Known limits, stated plainly:

- **PDF text extraction quality varies by producer.** Ligatures, hyphenation and reading order are
  handled as described above, but a broken text layer can prevent an exact match even when a human
  sees the words. Use `pcv extract` to see what the extractor produced.
- **Near-miss similarity is token-level** (`difflib.SequenceMatcher` over normalized tokens). It is
  a hint for a human reviewer, not a score for automated acceptance.
- **No semantic entailment.** A verified quote may still be quoted out of context or misused as
  support for an unrelated claim.

## Development

```bash
pip install -e ".[pdf,dev]"
pytest -q                 # or: python -m unittest discover -s tests
python -m compileall -q src tests
```

The test suite covers normalization edge cases (ligatures, hyphenation, curly quotes, zero-width
characters), page/offset mapping, cross-page matches, near-miss behaviour, claim-file parsing,
all report renderers, CLI exit codes, and PDF loading via tiny generated PDF fixtures.

Project layout:

```text
src/pdf_citation_verifier/
  normalize.py   NFKC, punctuation, whitespace, de-hyphenation, origin map
  index.py       page-aware normalized index, exact substring search, span mapping
  tokens.py      tokenizer, near-miss search, word-level diffs
  verifier.py    CitationVerifier: single and batch verification
  sources.py     PDF / text / Markdown / HTML loaders
  batch.py       JSON / JSONL / plain-line claim file parsing
  highlight.py   excerpts and diff fragments for reports
  report.py      JSON, Markdown, HTML and terminal renderers
  cli.py         argparse command-line interface
  models.py      dataclasses and enums
tests/           unittest-compatible pytest suite (106 tests)
examples/        three-page sample contract and claim files
docs/            architecture notes
```

See [`docs/ARCHITECTURE.md`](https://github.com/1079516242-boop/pdf-citation-verifier/blob/main/docs/ARCHITECTURE.md) for the data flow and design decisions.

## Contributing

Issues and pull requests are welcome. Please keep the core guarantee intact: **an unverified quote
must never become `verified` through fuzzy matching**. New normalization rules should be
conservative (same meaning for a human reader) and covered by tests.

## License

MIT — see [`LICENSE`](https://github.com/1079516242-boop/pdf-citation-verifier/blob/main/LICENSE).
