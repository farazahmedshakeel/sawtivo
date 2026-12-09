#!/usr/bin/env python3
"""Write the shipped legal documents from the single source of truth in sawtivo.py."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import sawtivo  # noqa: E402


def write(name: str, text: str) -> None:
    path = os.path.join(ROOT, name)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text.rstrip() + "\n")
    print("wrote", name)


def main() -> int:
    write("PRIVACY_POLICY.txt", sawtivo.PRIVACY_POLICY)
    write("TERMS_OF_SERVICE.txt", sawtivo.TERMS_OF_SERVICE)
    write("LEGAL_NOTICES.txt", sawtivo.LEGAL_NOTICES)
    write("LICENSE.txt", sawtivo.LICENSE_TEXT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
