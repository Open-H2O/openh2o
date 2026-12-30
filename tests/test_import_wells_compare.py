# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a well file compares each row with the well on file.

The well is found by Local registration ID, else WCR number, else name. A file
loaded twice makes one well and writes nothing the second time. A changed value
is listed, and saved only with ``--accept-changes``. Figures, counts and exit
codes are asserted, not sentences.
"""
import io
import json
from decimal import Decimal

import pytest
from django.contrib.gis.geos import Point
from django.core.management import call_command
from django.core.management.base import CommandError

from tests.factories import WellFactory
from wells.models import Well, WellEvent

pytestmark = pytest.mark.django_db

HEAD = "WELL_NAME,LATITUDE,LONGITUDE,depth_ft\n"


def _run(tmp_path, text, *args, name="wells.csv"):
    """The exit code and what the command printed."""
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    out = io.StringIO()
    try:
        call_command("import_wells", str(path), *args, stdout=out)
        code = 0
    except CommandError as exc:
        code = exc.returncode
    return code, out.getvalue()


def _json(tmp_path, text, *args):
    code, out = _run(tmp_path, text, "--json", *args)
    return code, json.loads(out)


def _writes():
    """How many times any well row has been written."""
    return WellEvent.objects.count()


def _on_file(**kwargs):
    kwargs.setdefault("name", "Probe")
    kwargs.setdefault("location", Point(-120.5, 37.3, srid=4326))
    kwargs.setdefault("well_registration_id", None)
    return WellFactory(**kwargs)


def test_the_same_file_twice_gives_one_well_and_writes_nothing(tmp_path):
    text = HEAD + "Probe,37.3,-120.5,120\n"
    assert _run(tmp_path, text)[0] == 0
    written = _writes()

    code, out = _json(tmp_path, text)

    assert code == 0
    assert out["counts"]["unchanged"] == 1
    assert out["counts"]["new"] == 0 and out["counts"]["changed"] == 0
    assert Well.objects.filter(name="Probe").count() == 1
    assert _writes() == written


def test_a_changed_depth_is_listed_and_saved_only_when_accepted(tmp_path):
    well = _on_file(depth_ft=Decimal("120"))
    text = HEAD + "probe,37.3,-120.5,140\n"

    code, out = _json(tmp_path, text)
    well.refresh_from_db()
    assert code == 3
    assert well.depth_ft == Decimal("120")
    assert out["changed"][0]["old"] == {"depth_ft": "120"}
    assert out["changed"][0]["new"] == {"depth_ft": "140"}

    code, out = _json(tmp_path, text, "--accept-changes")
    well.refresh_from_db()
    assert code == 0
    assert out["counts"]["changes_saved"] == 1
    assert well.depth_ft == Decimal("140")
    assert well.name == "Probe"  # capitals alone are no change
    after = WellEvent.objects.filter(pgh_obj_id=well.pk).order_by("pgh_id").last()
    assert after.pgh_context.metadata["note"] == (
        "From the file wells.csv: depth 120 ft became 140 ft."
    )


def test_a_dry_run_ends_as_the_real_run_would_and_writes_nothing(tmp_path):
    well = _on_file(depth_ft=Decimal("120"))
    written = _writes()
    text = HEAD + "Probe,37.3,-120.5,140\nOther,37.4,-120.5,5\n"

    assert _run(tmp_path, text, "--dry-run")[0] == 3
    assert _run(tmp_path, text, "--dry-run", "--accept-changes")[0] == 0

    well.refresh_from_db()
    assert well.depth_ft == Decimal("120")
    assert Well.objects.count() == 1
    assert _writes() == written


def test_a_figure_is_compared_at_the_precision_the_column_stores(tmp_path):
    head = "WELL_NAME,LATITUDE,LONGITUDE,casing_diameter_in\n"
    text = head + "Probe,37.3,-120.5,8.625\n"
    assert _run(tmp_path, text)[0] == 0

    code, out = _json(tmp_path, text)

    assert code == 0 and out["counts"]["unchanged"] == 1


def test_the_registration_id_finds_the_well_and_a_new_name_is_a_change(tmp_path):
    well = _on_file(name="Old name", well_registration_id="R1")
    head = "WELL_NAME,LATITUDE,LONGITUDE,WELL_REG_ID\n"

    code, out = _json(tmp_path, head + "New name,37.3,-120.5,R1\n", "--accept-changes")

    well.refresh_from_db()
    assert code == 0
    assert well.name == "New name"
    assert Well.objects.count() == 1


def test_the_wcr_number_finds_the_well_before_the_name(tmp_path):
    well = _on_file(name="Probe", wcr_number="WCR-1")
    head = "WELL_NAME,LATITUDE,LONGITUDE,wcr_number\n"

    code, _out = _run(tmp_path, head + "Renamed,37.3,-120.5,WCR-1\n", "--accept-changes")

    well.refresh_from_db()
    assert code == 0 and well.name == "Renamed" and Well.objects.count() == 1


def test_a_wcr_number_under_another_registration_id_is_unclear(tmp_path):
    _on_file(wcr_number="WCR-1", well_registration_id="R1")
    head = "WELL_NAME,LATITUDE,LONGITUDE,wcr_number,WELL_REG_ID\n"

    code, out = _json(tmp_path, head + "Probe,37.3,-120.5,WCR-1,R2\n", "--accept-changes")

    assert code == 1
    assert out["counts"]["unclear"] == 1
    assert Well.objects.count() == 1


def test_a_name_held_by_a_well_with_another_registration_id_is_another_well(tmp_path):
    _on_file(well_registration_id="R1")
    head = "WELL_NAME,LATITUDE,LONGITUDE,WELL_REG_ID\n"

    code, out = _json(tmp_path, head + "Probe,37.31,-120.5,R2\n")

    assert code == 0
    assert out["counts"]["new"] == 1
    assert "R1" in out["notes"][0]["reason"]
    assert Well.objects.filter(name="Probe").count() == 2


def test_two_wells_of_one_name_leave_the_row_unclear(tmp_path):
    _on_file()
    _on_file()

    code, out = _json(tmp_path, HEAD + "Probe,37.3,-120.5,9\n", "--accept-changes")

    assert code == 1 and out["counts"]["unclear"] == 1
    assert [w.depth_ft for w in Well.objects.all()] != [Decimal("9")]
    assert Well.objects.count() == 2


@pytest.mark.parametrize("on_file", [False, True])
def test_two_rows_that_differ_for_one_name_are_both_unclear(tmp_path, on_file):
    if on_file:
        _on_file(depth_ft=Decimal("1"))

    code, out = _json(
        tmp_path, HEAD + "Probe,37.3,-120.5,9\nProbe,37.3,-120.5,10\n", "--accept-changes"
    )

    assert code == 1
    assert [e["rows"] for e in out["unclear"]] == [[2], [3]]
    assert Well.objects.count() == (1 if on_file else 0)


def test_identical_rows_are_one_well(tmp_path):
    code, out = _json(tmp_path, HEAD + "Probe,37.3,-120.5,9\nProbe,37.3,-120.5,9\n")

    assert code == 0
    assert out["counts"]["new"] == 1 and out["counts"]["repeated"] == 1
    assert Well.objects.count() == 1


def test_a_row_with_no_name_or_number_is_the_well_at_its_location(tmp_path):
    head = "WELL_NAME,LATITUDE,LONGITUDE\n"
    text = head + ",37.3,-120.5\n"
    assert _run(tmp_path, text)[0] == 0

    code, out = _json(tmp_path, text)

    assert code == 0 and out["counts"]["unchanged"] == 1
    assert Well.objects.count() == 1


def test_a_location_moved_over_a_metre_is_a_change_and_less_is_not(tmp_path):
    well = _on_file()
    head = "WELL_NAME,LATITUDE,LONGITUDE\n"

    assert _run(tmp_path, head + "Probe,37.300005,-120.5\n")[0] == 0  # about 0.6 m
    code, out = _json(tmp_path, head + "Probe,37.3001,-120.5\n", "--accept-changes")

    well.refresh_from_db()
    assert code == 0 and out["counts"]["changes_saved"] == 1
    assert well.location.y == pytest.approx(37.3001)


def test_a_blank_cell_does_not_clear_and_a_blank_location_does_not_fail(tmp_path):
    well = _on_file(depth_ft=Decimal("120"), owner_name="Ann")
    head = "WELL_NAME,LATITUDE,LONGITUDE,depth_ft,owner_name\n"

    code, out = _json(tmp_path, head + "Probe,,,,\n", "--accept-changes")

    well.refresh_from_db()
    assert code == 0 and out["counts"]["unchanged"] == 1
    assert (well.depth_ft, well.owner_name) == (Decimal("120"), "Ann")


def test_a_new_row_with_no_location_is_refused_and_the_good_rows_are_saved(tmp_path):
    code, out = _json(tmp_path, HEAD + "A,,,1\nB,37.3,-120.5,2\n")

    assert code == 1
    assert [e["rows"] for e in out["refused"]] == [[2]]
    assert list(Well.objects.values_list("name", flat=True)) == ["B"]


def test_a_depth_that_is_not_a_number_is_noted_in_the_json(tmp_path):
    code, out = _json(tmp_path, HEAD + "A,37.3,-120.5,deep\n")

    assert code == 0
    assert out["notes"][0]["rows"] == [2]
    assert Well.objects.get().depth_ft is None


@pytest.mark.parametrize("args", [(), ("--dry-run",)])
def test_a_depth_the_column_cannot_hold_is_refused_in_a_dry_run_too(tmp_path, args):
    code, out = _json(tmp_path, HEAD + "A,37.3,-120.5,99999999\n", *args)

    assert code == 1 and out["counts"]["refused"] == 1 and out["counts"]["new"] == 0


def test_unknown_headings_stop_the_command_and_are_listed(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("Name,Lat,Long\nX,37.3,-120.5\n")

    with pytest.raises(CommandError, match="Name, Lat, Long") as raised:
        call_command("import_wells", str(path), stdout=io.StringIO())

    assert raised.value.returncode == 1
    assert Well.objects.count() == 0
