#!/usr/bin/env python3
"""
Seed `app/data/architecture_doc.md` from the canonical template held in
`tools/__seed_template.md`. Re-run after editing the template.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = Path(__file__).resolve().parent / "__seed_template.md"
DOC_PATH = REPO / "app" / "data" / "architecture_doc.md"


def main() -> int:
    if not TEMPLATE.exists():
        print(f"[error] template missing: {TEMPLATE}", file=sys.stderr)
        return 2
    DOC_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOC_PATH.write_text(TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    size = DOC_PATH.stat().st_size
    print(f"[ok] seeded {DOC_PATH.relative_to(REPO)} ({size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
