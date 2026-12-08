# SPDX-License-Identifier: AGPL-3.0-or-later
"""A "Never called" entry may name several phrases and several folders at once.

``core/water_vocabulary.py`` reads WRITING.md copy rule 12's table. A cell used to
spell each phrase and folder pair out on its own, up to 30 entries in one cell. An
entry may now name the phrases once and the folders once. These tests prove the
short form and the long form give the gate the same rules, so writing a cell the
short way never widens or narrows what it forbids.
"""

from core.water_vocabulary import BEGIN_MARKER, END_MARKER, parse_rules

# not wording: table scaffolding the parser reads; no person reads these strings.
_HEAD = "| Term | Means | Never called |\n|---|---|---|\n"


def _table(cell):
    return f"{BEGIN_MARKER}\n{_HEAD}| **Thing** | means | {cell} |\n{END_MARKER}\n"


def _rules(cell):
    return sorted((r.term, r.phrase, r.scope) for r in parse_rules(_table(cell)))


def test_short_form_gives_the_same_rules_as_the_long_form():
    # not wording: Never called entries in the parser's grammar.
    long_form = (
        "`a b` in `templates/help/`, `a b` in `templates/parcels/`, "
        "`C d` in `templates/help/`, `C d` in `templates/parcels/`"
    )
    short_form = "`a b` and `C d` in `templates/help/` and `templates/parcels/`"
    assert _rules(short_form) == _rules(long_form)
    assert len(_rules(short_form)) == 4


def test_commas_and_a_final_and_join_three_folders():
    # not wording: one Never called entry in the parser's grammar.
    cell = "`x y` in `templates/help/`, `templates/accounting/`, and `templates/parcels/`"
    assert [scope for _, _, scope in _rules(cell)] == [
        "templates/accounting/", "templates/help/", "templates/parcels/",
    ]


def test_several_phrases_anywhere():
    # not wording: one Never called entry in the parser's grammar.
    cell = "`p q`, `R s` and `t u` anywhere"
    assert _rules(cell) == [("Thing", "R s", None), ("Thing", "p q", None), ("Thing", "t u", None)]


def test_short_and_long_entries_mix_in_one_cell():
    # not wording: Never called entries in the parser's grammar.
    cell = "`a b` and `c d` in `templates/help/`; `e f` anywhere; `g h` in `templates/surface/`"
    assert _rules(cell) == [
        ("Thing", "a b", "templates/help/"),
        ("Thing", "c d", "templates/help/"),
        ("Thing", "e f", None),
        ("Thing", "g h", "templates/surface/"),
    ]


def test_the_table_in_writing_md_parses():
    rules = parse_rules(open("WRITING.md", encoding="utf-8").read())
    assert rules
    assert all(r.scope is None or (r.scope.startswith("templates/") and r.scope.endswith("/")) for r in rules)
