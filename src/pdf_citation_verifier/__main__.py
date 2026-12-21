"""Allow ``python -m pdf_citation_verifier``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
