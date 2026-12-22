# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Use Ledger's From and Basis cells read the sentences the calculation writes.

Each sentence is made by the writer itself (accounting/ledger_words.py), so a
change to the writer's words that the reader no longer recognises fails here
instead of quietly showing the whole sentence again on the page.
"""
from decimal import Decimal
from types import SimpleNamespace

from accounting.ledger_words import (
    NO_PUMPING_DERIVED_WORDS,
    PUMPING_ESTIMATE_WORDS,
    delivery_share_words,
    ledger_from_and_basis,
    well_share_words,
)


def _record(consumed, *, returned="0", volume=None, kind="direct_use"):
    volume = Decimal(volume if volume is not None else consumed)
    return SimpleNamespace(
        consumed_acre_feet=lambda: Decimal(consumed),
        diversion_type=kind,
        returned_af=Decimal(returned),
        volume_acre_feet=volume,
    )


def test_canal_share_on_file_with_losses():
    text = delivery_share_words(
        _record("239.10"), SimpleNamespace(name="Stevinson Diversion Canal Headgate"),
        fixed_share=Decimal("0.1500"), loss_fraction=Decimal("0.26"),
    )
    source, basis = ledger_from_and_basis("surface_diversion", text)
    assert source == "Stevinson Diversion Canal Headgate"
    assert basis.split(", ") == ["15% of 239.10 AF", "after 26% canal losses"]  # not wording: figures in order


def test_canal_share_by_etaw_with_return_flow():
    text = delivery_share_words(
        _record("1200.00", returned="50.00", volume="1250.00"),
        SimpleNamespace(name="Le Grand Canal Headgate"),
    )
    source, basis = ledger_from_and_basis("surface_diversion", text)
    assert source == "Le Grand Canal Headgate"
    assert "1,200.00" in basis and "50.00" in basis and "1,250.00" in basis
    assert "%" not in basis


def test_storage_is_named_in_from():
    text = delivery_share_words(
        _record("10.00", kind="to_storage"), SimpleNamespace(name="Bottomlands Riparian Take"),
        fixed_share=Decimal("0.5000"),
    )
    source, basis = ledger_from_and_basis("surface_diversion", text)
    assert source.startswith("Bottomlands Riparian Take")
    assert source != "Bottomlands Riparian Take"
    assert basis.startswith("50% of 10.00 AF")  # not wording: share and total


def test_well_meter_share():
    text = well_share_words("Shared ag well (TI-W-1)", Decimal("94.4543"), "25%")
    source, basis = ledger_from_and_basis("meter_reading", text)
    assert source.endswith("Shared ag well (TI-W-1)")
    assert "25%" in basis and "94.45 AF" in basis


def test_calculation_rows():
    assert ledger_from_and_basis("calculated", PUMPING_ESTIMATE_WORDS)[0] == "Calculation"  # not wording: kind label
    assert PUMPING_ESTIMATE_WORDS not in ledger_from_and_basis("calculated", PUMPING_ESTIMATE_WORDS)[1]
    assert ledger_from_and_basis("calculated", NO_PUMPING_DERIVED_WORDS)[1] == NO_PUMPING_DERIVED_WORDS


def test_any_other_description_shows_whole():
    typed = "Annual groundwater allocation for WY 2025-2026"
    source, basis = ledger_from_and_basis("allocation", typed)
    assert basis == typed
    assert source == "Allocation"  # not wording: the entry kind's label
    assert ledger_from_and_basis("manual_entry", "") == ("Entered by hand", "")  # not wording: kind label, empty note
