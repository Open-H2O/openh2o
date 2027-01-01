# SPDX-License-Identifier: AGPL-3.0-or-later
"""A screen may lose explaining text and may not gain it (WRITING.md, copy rule 15).

The screens' text grew from about 7,200 words to 14,300 between August and
December 2026, one reasonable sentence at a time. Nothing in the tests said no:
406 assertions required a sentence and 22 forbade one. This test says no.

To add a sentence because a person using the page got stuck without it, run
``python3 scripts/screen_text.py --write`` and say in the commit who got stuck
and where.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import screen_text  # noqa: E402


def test_no_screen_gains_explaining_text():
    allowed = screen_text.baseline()
    gained = [
        f"{name}: {words} explaining words, {allowed.get(name, 0)} allowed"
        for name, words in screen_text.counts().items() if words > allowed.get(name, 0)
    ]
    assert not gained, (
        "A label, a format or a count does the work of most sentences (WRITING.md, copy rule 15):\n"
        + "\n".join(gained)
    )


@pytest.mark.parametrize("text, words", [
    ("<p>OpenH2O saves nothing until you press Import on the preview.</p>", 10),
    ("<td>Required unless the well has exactly one current working meter</td>", 0),
    ("<p>CSV, up to 25 MB</p>", 0),
    ("{# OpenH2O saves nothing until you press Import on the preview. #}<p>New</p>", 0),
    ('<p>Enter the figures in <a href="/x/">the form</a> and then send it yourself.</p>', 11),
])
def test_the_count_reads_sentences_and_not_labels(text, words):
    assert sum(len(s.split()) for s in screen_text.sentences(text)) == words
