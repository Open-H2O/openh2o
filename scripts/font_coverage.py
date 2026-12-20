#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""font_coverage.py: say which served Inter file holds each non-ASCII character the code uses.

Reads every non-ASCII character that can reach a screen from templates/ (comments
removed), static/js/ (comments removed) and the string constants of the Python
files outside tests/ and migrations/ (docstrings removed), then looks each one up in
the two font files under static/fonts/: the latin file, fetched for every page, and
the full file, fetched only when a page holds a character outside the latin file's
unicode-range. It exits 1 when a character is in neither file.

This is a host-side developer tool, like scripts/walk.py and scripts/table_check.py:
it needs `fonttools` and `brotli` in the HOST Python (the woff2 reader needs brotli),
and they must never be added to pyproject.toml. Without them: `python3 -m venv v &&
v/bin/pip install fonttools brotli`, then run this with v/bin/python.

Usage:
  scripts/font_coverage.py               # the table, then the verdict
  scripts/font_coverage.py --range       # the latin file's unicode-range, for the @font-face rule
  scripts/font_coverage.py --range-rest  # every other code point, the full file's unicode-range
"""
import argparse
import ast
import html
import re
import sys
import unicodedata
from collections import defaultdict
from pathlib import Path

from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
LATIN = ROOT / "static" / "fonts" / "Inter-latin-variable.woff2"
FULL = ROOT / "static" / "fonts" / "InterVariable.woff2"
SKIP_PARTS = {"tests", "migrations", "node_modules", ".git", "__pycache__"}
# Not the site's code: planning notes, demonstration data files, docs, host tools, and
# folders a running site writes into.
SKIP_TOP = {".planning", "data", "docs", "scripts", "staticfiles", "media", "backups", "logs", "secrets"}


def cmap(path):
    return set(TTFont(str(path)).getBestCmap())


def ranges(codepoints):
    """Collapse a set of code points into the CSS unicode-range syntax."""
    out, run = [], []
    for cp in sorted(codepoints):
        if run and cp == run[-1] + 1:
            run.append(cp)
        else:
            if run:
                out.append(run)
            run = [cp]
    if run:
        out.append(run)
    return ", ".join(f"U+{r[0]:04X}" if len(r) == 1 else f"U+{r[0]:04X}-{r[-1]:04X}" for r in out)


def strip_html(text):
    text = re.sub(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}", "", text, flags=re.S)
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    # A <script> body is code, not text, but a string in it can reach a screen: keep it,
    # minus its comments. &#9660; and &darr; are the same character as the glyph itself.
    return html.unescape(unescape_js(strip_js_comments(text)))


def unescape_js(text):
    text = re.sub(r"\\u\{([0-9a-fA-F]+)\}", lambda m: chr(int(m.group(1), 16)), text)
    return re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)


def strip_js_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)(^|[^:\"'\\])//[^\n]*", r"\1", text)


def python_strings(text):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return ""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
                docstrings.add(id(body[0].value))
    parts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            parts.append(node.value)
    return "\n".join(parts)


def sources():
    for folder, suffixes, reader in (
        (ROOT / "templates", {".html", ".txt"}, strip_html),
        (ROOT / "static" / "js", {".js"}, lambda t: unescape_js(strip_js_comments(t))),
        (ROOT, {".py"}, python_strings),
    ):
        for path in sorted(folder.rglob("*")):
            rel = path.relative_to(ROOT)
            if path.suffix not in suffixes or not path.is_file() or SKIP_PARTS & set(rel.parts):
                continue
            if folder == ROOT and (rel.parts[0] in ("static", "templates") or rel.parts[0] in SKIP_TOP):
                continue
            if path.name.endswith(".min.js") or "vendor" in rel.parts:
                continue
            try:
                yield rel, reader(path.read_text(encoding="utf-8"))
            except UnicodeDecodeError:
                continue


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--range", action="store_true", help="print the latin file's unicode-range and stop")
    ap.add_argument("--range-rest", action="store_true", help="print the complement of that range (the full file's) and stop")
    args = ap.parse_args()
    latin, full = cmap(LATIN), cmap(FULL)
    if args.range:
        print(ranges(latin))
        return
    if args.range_rest:
        print(ranges(set(range(0x110000)) - latin))
        return
    found = defaultdict(lambda: defaultdict(int))
    for rel, text in sources():
        for ch in text:
            if ord(ch) > 127 and not unicodedata.category(ch).startswith(("C", "Z")):
                found[ch][str(rel)] += 1
    rows = []
    for ch in sorted(found, key=ord):
        cp = ord(ch)
        where = "latin" if cp in latin else "full" if cp in full else "NEITHER"
        files = sorted(found[ch].items(), key=lambda kv: -kv[1])
        rows.append((cp, ch, where, files))
    print(f"font_coverage: {len(rows)} distinct non-ASCII characters; latin file holds {len(latin)}, full file {len(full)}")
    for cp, ch, where, files in rows:
        if where != "latin":
            print(f"  U+{cp:04X} {ch}  {unicodedata.name(ch, '?'):<40} {where:<8} {files[0][0]} (+{len(files) - 1} more files)")
    by = defaultdict(int)
    for _, _, where, _ in rows:
        by[where] += 1
    print(f"font_coverage: {by['latin']} in latin, {by['full']} only in full, {by['NEITHER']} in neither")
    if by["NEITHER"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
