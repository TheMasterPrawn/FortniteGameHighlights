#!/usr/bin/env python3
"""Regenerates the tray's translation files from its source.

Extracts every translatable string directly from the `_("...")` call sites
in highlights_tray.py (via the `ast` module, so it can't drift out of sync
with the real call sites, and handles implicit string concatenation and
embedded newlines without any regex edge cases), then:

  - writes template.json, a starting point for anyone adding a new
    language: every key is the English source string, and the value starts
    out as the same English text for you to translate in place.
  - regenerates en_PS.json, a pseudolocale: a QA tool (not a real language)
    that brackets, pads, and accents every string to surface UI-layout bugs
    (truncation, unexpected wrapping, encoding issues) that plain English
    text wouldn't expose.

Each language file is just a flat JSON object of {"English string":
"translated string"} -- no compiler, no special format, so translating
doesn't require knowing anything about this tool beyond editing JSON.
English (en_GB) itself needs no file here: it's the literal source text in
the code, and a missing/unmatched key just falls back to it.

Run this after changing any `_("...")`-wrapped string in highlights_tray.py.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

TRAY_DIR = Path(__file__).resolve().parent.parent
SOURCE_FILE = TRAY_DIR / "highlights_tray.py"
LOCALE_DIR = Path(__file__).resolve().parent


def extract_strings(source_path: Path) -> list[str]:
    tree = ast.parse(source_path.read_text(), filename=str(source_path))
    found: list[str] = []
    seen: set[str] = set()

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_"):
            continue
        if len(node.args) != 1 or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
            continue
        s = node.args[0].value
        if s not in seen:
            seen.add(s)
            found.append(s)

    return found


PSEUDO_ACCENTS = str.maketrans(
    "aeiouAEIOUcCnNsSyYtTdDgGlLrRzZ",
    "àèìòùÀÈÌÒÙçÇñÑšŠýÝţŢđĐĝĜĺĹřŘžŽ",
)


def pseudolocalize(s: str) -> str:
    """Accents letters (to catch non-ASCII/encoding bugs) and pads with a
    bracket + filler on each end (to catch truncation/wrapping bugs),
    scaling the padding with string length like a real translation's
    length tends to vary from the English source.
    """
    accented = s.translate(PSEUDO_ACCENTS)
    pad = "~" * max(2, len(s) // 4)
    return f"[{pad}{accented}{pad}]"


def write_json(strings: list[str], path: Path, transform) -> None:
    data = {s: transform(s) for s in strings}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n")


def main() -> int:
    strings = extract_strings(SOURCE_FILE)
    print(f"Extracted {len(strings)} translatable strings from {SOURCE_FILE.name}")

    template_path = LOCALE_DIR / "template.json"
    write_json(strings, template_path, lambda s: s)
    print(f"Wrote {template_path}")

    pseudo_path = LOCALE_DIR / "en_PS.json"
    write_json(strings, pseudo_path, pseudolocalize)
    print(f"Wrote {pseudo_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
