# SPDX-License-Identifier: AGPL-3.0-or-later
"""Count the explaining words on each screen (WRITING.md, copy rule 15).

Explaining words are the words of every sentence of eight words or more, ending
in a full stop, in a template's visible text. Error sentences count too. The
help pages, About, the error pages and the emails are written to be read, so
they are left out.

    python3 scripts/screen_text.py            # each screen's count, largest first
    python3 scripts/screen_text.py --write    # write tests/screen_text_baseline.tsv again
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "tests" / "screen_text_baseline.tsv"
#: Pages written to be read, not worked in.
READING = re.compile(r"^(help/|about|40\d|500|.*email|.*\.txt$)")
LONG = 8

_GONE = re.compile(
    r"(?s)<(script|style|svg)\b.*?</\1>|\{% comment.*?endcomment %\}|\{#.*?#\}|<!--.*?-->"
)
_INLINE = re.compile(r"</?(?:a|strong|em|b|i|code|abbr|time|br)\b[^>]*>")


def sentences(text):
    """The sentences of eight words or more in a template's visible text."""
    text = _GONE.sub(" ", text)
    text = re.sub(r"(?s)\{%.*?%\}", " ", text)
    text = re.sub(r"(?s)\{\{.*?\}\}", "X", text)
    text = _INLINE.sub("", text)
    found = []
    for block in re.split(r"<[^>]*>", text):
        for sentence in re.split(r"(?<=[.!?])\s+", " ".join(block.split())):
            if sentence.endswith((".", "!", "?")) and len(sentence.split()) >= LONG:
                found.append(sentence)
    return found


def counts(root=ROOT / "templates"):
    """``{template: explaining words}`` for every screen that has any."""
    out = {}
    for path in sorted(root.rglob("*.html")):
        name = path.relative_to(root).as_posix()
        if READING.match(name):
            continue
        words = sum(len(s.split()) for s in sentences(path.read_text(encoding="utf-8")))
        if words:
            out[name] = words
    return out


def baseline():
    rows = (line.split("\t") for line in BASELINE.read_text(encoding="utf-8").splitlines() if line)
    return {name: int(words) for name, words in rows}


def main(argv):
    now = counts()
    if "--write" in argv:
        BASELINE.write_text("".join(f"{n}\t{w}\n" for n, w in sorted(now.items())), encoding="utf-8")
    for name, words in sorted(now.items(), key=lambda item: -item[1]):
        print(words, name)
    print(sum(now.values()), "explaining words on", len(now), "screens")


if __name__ == "__main__":
    main(sys.argv[1:])
