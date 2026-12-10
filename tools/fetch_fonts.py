#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Download the two site fonts and write assets/fonts.css.

The fonts are self hosted, so the site makes no request to a font company and
the look is the same on every PC. Run this once; the files are committed.
"""

from __future__ import annotations

import os
import re
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FONT_DIR = os.path.join(ROOT, "website", "assets", "fonts")
CSS_PATH = os.path.join(ROOT, "website", "assets", "fonts.css")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

# family, axis query, local name, weights we keep
FAMILIES = [
    ("Fraunces", "Fraunces:opsz,wght@9..144,400..600", "fraunces"),
    ("Public Sans", "Public+Sans:wght@400..600", "public-sans"),
]

BLOCK = re.compile(r"/\*\s*([\w\-\[\] ]+)\s*\*/\s*@font-face\s*\{(.*?)\}", re.S)


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=60) as answer:
        return answer.read()


def latin_block(css: str, family: str) -> str:
    for name, body in BLOCK.findall(css):
        if name.strip() != "latin":
            continue
        if family.lower() in body.lower():
            return body
    raise RuntimeError(f"No latin block for {family}")


def main() -> int:
    os.makedirs(FONT_DIR, exist_ok=True)
    rules = []
    for family, query, stem in FAMILIES:
        css = fetch(f"https://fonts.googleapis.com/css2?family={query}&display=swap").decode("utf-8")
        body = latin_block(css, family)
        url = re.search(r"url\((https://[^)]+\.woff2)\)", body)
        if not url:
            raise RuntimeError(f"No woff2 address for {family}")
        target = os.path.join(FONT_DIR, stem + "-latin.woff2")
        with open(target, "wb") as handle:
            handle.write(fetch(url.group(1)))
        ranges = re.search(r"unicode-range:\s*([^;]+);", body)
        rules.append(
            "@font-face {\n"
            f'  font-family: "{family}";\n'
            "  font-style: normal;\n"
            "  font-weight: 400 600;\n"
            "  font-display: swap;\n"
            f'  src: url("fonts/{stem}-latin.woff2") format("woff2");\n'
            + (f"  unicode-range: {ranges.group(1).strip()};\n" if ranges else "")
            + "}\n"
        )
        print(f"{family}: {os.path.getsize(target)} bytes")
    header = ("/* The two site fonts, self hosted so nothing is fetched from a font company.\n"
              "   Written by tools/fetch_fonts.py. */\n\n")
    with open(CSS_PATH, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(header + "\n".join(rules))
    print(CSS_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
