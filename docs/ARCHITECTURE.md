# Architecture

`pdf-citation-verifier` is split into small, single-purpose modules with one rule above all:
**only an exact normalized substring match can produce `verified`**.

## Data flow

```text
  PDF / TXT / MD / HTML
           │
           ▼
  sources.load_document()          ──► Document(kind, pages[], sha256)
           │
           ▼
  index.DocumentIndex(pages)       ──► normalized text + origin map
           │                             (page_of[], offset_of[] per char)
           ├── index.find_all(query)  ──► exact substring hits (norm offsets)
           │        │
           │        ▼
           │   index.spans_for()      ──► PageSpan(page, start, end) in original text
           │
           ├── tokens.find_near_miss() ─► closest passage + token diff (diagnostic only)
           │
           ▼
  verifier.CitationVerifier.verify() / verify_many()
           │
           ▼
  VerificationResult(status, matches[], near_miss, notes[])
           │
           ▼
  report.ReportData ──► render_json / render_markdown / render_html / render_terminal
```

## Modules

| Module | Responsibility |
| --- | --- |
| `models.py` | Frozen dataclasses (`PageSpan`, `Match`, `DiffOp`, `NearMiss`, `VerificationResult`, `Summary`) and `Status` / `DiffKind` enums. |
| `normalize.py` | `normalize_text()` returns a `NormalizedText` with the normalized string and a tuple of original character indices. Handles invisible characters, NFKC, quote/dash unification, case folding, whitespace collapsing and line-break de-hyphenation. |
| `index.py` | `DocumentIndex` concatenates normalized pages with a synthetic separator and keeps parallel arrays mapping each normalized character to `(page, original offset)`. Provides exact `find_all`, `count_occurrences`, `spans_for` and `original_text_for`. |
| `tokens.py` | Tokenizer (`\w+` words with internal apostrophes, or single symbols), `join_tokens`, near-miss search built on `difflib.SequenceMatcher`, and diff formatting helpers. |
| `verifier.py` | `CitationVerifier` and `VerificationConfig`. Checks claimed pages, produces `verified` / `wrong_page` / `not_found`, attaches duplicate notes and near-miss diagnostics. |
| `sources.py` | Loaders for PDF (optional `pypdf`), text, Markdown and HTML; text decoding; form-feed page splitting; `Document` dataclass. |
| `batch.py` | `Claim` dataclass and parsers for JSON, JSON Lines and plain-line claim files, with validation and helpful error messages. |
| `highlight.py` | Excerpt construction around a `PageSpan`, diff fragment merging, page-label formatting and text shortening for tables. |
| `report.py` | JSON schema v1.0, Markdown tables and detail sections, a self-contained HTML page with CSS, and ANSI-coloured terminal output. |
| `cli.py` | `argparse` interface with subcommands `check`, `batch`, `extract`, `info`; exit codes `0` / `1` / `2`; output-format inference. |

## Design decisions

### 1. Normalize, then require an exact substring

Fuzzy matching hides the exact failure mode this tool exists to catch. Instead, both sides pass
through the same conservative normalization pipeline and the search is a plain substring `find` loop
(including overlapping occurrences). Normalization never adds, removes or reorders words — it only
bridges presentation differences introduced by PDF extraction or typography.

### 2. Character-level provenance

The normalizer emits one origin index per normalized character. Expanding a ligature (`ﬁ` → `fi`)
maps both output characters back to the same source character; whitespace collapsing maps the
single space back to the first whitespace character in the run; line-break de-hyphenation simply
drops the hyphen and the line break from the normalized stream while origins of the surrounding
letters remain contiguous. As a result, a normalized match maps back to exact offsets in the
unmodified page text.

### 3. Pages are joined by a synthetic space

A quote can legitimately run from the bottom of one page to the top of the next. Joining normalized
pages with a synthetic space (origin offset `-1`) lets such a quote match globally and still produce
two `PageSpan`s. Page-restricted searches (`--page`) search only that page's own range, so a quote
that only exists by crossing a boundary is not considered to be "on" either page.

### 4. Near misses are diagnostics, never verdicts

When no exact match exists, `find_near_miss` finds the longest shared token run between the quote
and each page, aligns a same-length window around it, and scores the window with
`SequenceMatcher.ratio()`. Only the best candidate above a threshold is returned, with a token diff.
The result status remains `not_found`, the report labels the passage "NOT a verification", and the
JSON schema keeps `near_miss` separate from `matches`.

### 5. Zero runtime dependencies for the core

Text, Markdown, HTML loading, normalization, indexing, verification, reports and the CLI use only
the Python standard library. `pypdf` is an optional extra (`pip install ".[pdf]"`) and importing the
package never requires it. Missing PDF support produces an explanatory error instead of a traceback.

### 6. Safe report rendering

All report renderers escape or neutralize document content. The HTML report builds every dynamic
string with `html.escape` and includes no external scripts, styles or fonts, so it can be opened
offline and does not execute document text as markup.

## Extending

- **New document loader**: add a loader in `sources.py` returning a list of page strings and a
  `Document` with a `kind`. No other module needs to change.
- **New report format**: write a `render_<format>(report: ReportData) -> str` function and add the
  choice in `cli.py`.
- **New normalization rule**: add it to `normalize.py` with an origin-mapping test in
  `tests/test_normalize.py`. Rules must be deterministic and meaning-preserving.
