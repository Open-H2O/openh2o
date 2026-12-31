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
import struct
from django.db import DatabaseError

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


# -- blank words, bad values and the path a dry run takes --------------------------------------

FULL = "WELL_NAME,LATITUDE,LONGITUDE,WELL_REG_ID,wcr_number,depth_ft\n"


@pytest.mark.parametrize("word", ["NA", "N/A", "None", "-"])
def test_a_blank_word_in_an_id_column_does_not_join_two_wells(tmp_path, word):
    text = FULL + f"North,37.3,-120.5,{word},{word},100\nSouth,37.4,-120.6,{word},{word},200\n"

    code, _ = _run(tmp_path, text, "--accept-changes")
    again, _ = _run(tmp_path, text, "--accept-changes")

    assert (code, again, Well.objects.count()) == (0, 0, 2)
    north = Well.objects.get(name="North")
    assert (north.depth_ft, north.wcr_number or "") == (Decimal("100"), "")


@pytest.mark.parametrize("lat,lon", [("nan1", "-120.5"), ("inf", "-120.5"), ("37.3", "-inf"),
                                     ("95", "-120.5"), ("37.3", "200")])
def test_a_coordinate_that_is_no_place_is_a_row_error(tmp_path, lat, lon):
    code, body = _json(tmp_path, HEAD + f"Probe,{lat},{lon},100\nGood,37.3,-120.5,100\n")

    assert code == 1
    assert [line["rows"] for line in body["refused"]] == [[2]]
    assert list(Well.objects.values_list("name", flat=True)) == ["Good"]


@pytest.mark.parametrize("bad", [(float("nan"), float("nan")), (float("inf"), 37.0)])
def test_a_bad_location_on_file_does_not_stop_an_import(tmp_path, bad):
    _on_file(name="Broken", location=Point(*bad, srid=4326))
    _on_file(name="Probe", depth_ft=Decimal("100"))

    code, body = _json(tmp_path, HEAD + "Probe,37.3,-120.5,100\n,37.9,-120.9,5\n")

    assert code == 0
    assert (body["counts"]["unchanged"], body["counts"]["new"]) == (1, 1)


def test_two_rows_that_give_one_registration_id_end_the_same_in_a_dry_run(tmp_path):
    _on_file(name="North", wcr_number="W1")
    _on_file(name="South", wcr_number="W2")
    text = FULL + "North,37.3,-120.5,REG-1,W1,\nSouth,37.3,-120.5,REG-1,W2,\n"

    dry, dry_body = _json(tmp_path, text, "--accept-changes", "--dry-run")
    real, real_body = _json(tmp_path, text, "--accept-changes")

    assert (dry, real) == (1, 1)
    assert dry_body["counts"] == real_body["counts"]
    assert [line["rows"] for line in real_body["unclear"]] == [[2], [3]]


def test_a_dry_run_ends_as_the_real_run_does_when_the_database_refuses(tmp_path, monkeypatch):
    _on_file(depth_ft=Decimal("100"))

    def refuse(self, *args, **kwargs):
        raise DatabaseError("refused for the test")

    monkeypatch.setattr(Well, "save", refuse)
    text = HEAD + "Probe,37.3,-120.5,140\n"

    dry, dry_body = _json(tmp_path, text, "--accept-changes", "--dry-run")
    real, printed = _run(tmp_path, text, "--accept-changes")

    assert (dry, real) == (1, 1)
    assert [line["record"] for line in dry_body["refused"]] == ["Probe"]
    assert "Probe" in printed and "refused for the test" in printed


def test_a_dry_run_writes_nothing(tmp_path):
    _on_file(depth_ft=Decimal("100"))
    before = _writes()

    code, body = _json(
        tmp_path, HEAD + "Probe,37.3,-120.5,140\nNew,37.4,-120.6,1\n",
        "--accept-changes", "--dry-run",
    )

    assert code == 0
    assert (body["dry_run"], body["counts"]["new"], body["counts"]["changes_saved"]) == (True, 1, 1)
    assert (Well.objects.count(), _writes()) == (1, before)


def test_two_nameless_rows_under_a_metre_apart_are_one_well_or_unclear(tmp_path):
    same = HEAD + ",37.300000,-120.5,100\n,37.300004,-120.5,100\n"
    code, body = _json(tmp_path, same)
    again, again_body = _json(tmp_path, same)

    assert (code, again, Well.objects.count()) == (0, 0, 1)
    assert (body["counts"]["repeated"], again_body["counts"]["new"]) == (1, 0)

    differing = HEAD + ",37.400000,-120.5,100\n,37.400004,-120.5,200\n"
    code, body = _json(tmp_path, differing)

    assert (code, Well.objects.count()) == (1, 1)
    assert [line["rows"] for line in body["unclear"]] == [[2], [3]]


def test_a_name_read_from_the_wcr_number_column_is_not_compared(tmp_path):
    _on_file(name="Renamed by hand", wcr_number="W1")

    code, body = _json(
        tmp_path, "wcr_number,LATITUDE,LONGITUDE\nW1,37.3,-120.5\n", "--name-field", "wcr_number"
    )

    assert (code, body["counts"]["unchanged"], body["changed"]) == (0, 1, [])


def test_a_short_row_is_read_and_not_a_crash(tmp_path):
    code, body = _json(tmp_path, FULL + "Probe,37.3\nGood,37.3,-120.5,,,\n")

    assert code == 1
    assert [line["rows"] for line in body["refused"]] == [[2]]
    assert body["counts"]["new"] == 1


def test_a_note_about_another_well_of_the_name_is_printed(tmp_path):
    _on_file(name="Probe", wcr_number="W1")

    code, printed = _run(tmp_path, FULL + "Probe,37.3,-120.5,,W2,\n")

    assert code == 0 and "WCR number W1" in printed


def _shapefile(tmp_path, records, points):
    """A point shapefile with text columns, written by hand: .shp, .shx and .dbf."""
    fields = list(records[0])
    bodies = [
        struct.pack("<i", 0) if p is None else struct.pack("<idd", 1, *p) for p in points
    ]

    def header(words):
        xs, ys = zip(*[p for p in points if p is not None])
        return (
            struct.pack(">i5ii", 9994, 0, 0, 0, 0, 0, words)
            + struct.pack("<ii8d", 1000, 1, min(xs), min(ys), max(xs), max(ys), 0, 0, 0, 0)
        )

    shp, shx, offset = b"", b"", 50
    for number, body in enumerate(bodies, start=1):
        shp += struct.pack(">ii", number, len(body) // 2) + body
        shx += struct.pack(">ii", offset, len(body) // 2)
        offset += 4 + len(body) // 2
    (tmp_path / "wells.shp").write_bytes(header(50 + len(shp) // 2) + shp)
    (tmp_path / "wells.shx").write_bytes(header(50 + len(shx) // 2) + shx)

    dbf = struct.pack(
        "<BBBBIHH20x", 3, 126, 1, 1, len(records), 33 + 32 * len(fields), 1 + 20 * len(fields)
    )
    for name in fields:
        dbf += struct.pack("<11sc4xBB14x", name.encode(), b"C", 20, 0)
    dbf += b"\r"
    for record in records:
        dbf += b" " + b"".join(record[name].encode().ljust(20) for name in fields)
    (tmp_path / "wells.dbf").write_bytes(dbf + b"\x1a")
    return tmp_path / "wells.shp"


def test_a_shapefile_reads_its_points_and_leaves_a_blank_cell_blank(tmp_path):
    path = _shapefile(
        tmp_path,
        [{"WELL_NAME": "Probe", "owner_name": "", "wcr_number": ""}],
        [(-120.5, 37.3)],
    )
    out = io.StringIO()

    call_command("import_wells", str(path), stdout=out)

    well = Well.objects.get()
    assert (well.name, well.owner_name, well.wcr_number or "") == ("Probe", "", "")
    assert (round(well.location.x, 4), round(well.location.y, 4)) == (-120.5, 37.3)

    well.owner_name, well.wcr_number = "Ann", "W1"
    well.save()
    call_command("import_wells", str(path), "--accept-changes", stdout=out)

    well.refresh_from_db()
    assert (Well.objects.count(), well.owner_name, well.wcr_number) == (1, "Ann", "W1")


@pytest.mark.parametrize("nameless_first", [False, True])
def test_a_nameless_row_at_a_named_rows_place_is_unclear_each_time(tmp_path, nameless_first):
    rows = ["North,37.300000,-120.5,100\n", ",37.300004,-120.5,200\n"]
    text = HEAD + "".join(reversed(rows) if nameless_first else rows)

    code, body = _json(tmp_path, text)
    again, again_body = _json(tmp_path, text)

    assert (code, again, Well.objects.count()) == (1, 1, 1)
    nameless = [2] if nameless_first else [3]
    assert [line["rows"] for line in body["unclear"]] == [nameless]
    assert [line["rows"] for line in again_body["unclear"]] == [nameless]
    assert (again_body["counts"]["unchanged"], again_body["counts"]["new"]) == (1, 0)


def test_a_shapefile_feature_with_no_geometry_is_a_blank_location(tmp_path):
    well = _on_file(name="Probe")
    path = _shapefile(
        tmp_path,
        [{"WELL_NAME": "Probe"}, {"WELL_NAME": "New"}, {"WELL_NAME": "Placed"}],
        [None, None, (-120.6, 37.4)],
    )
    out = io.StringIO()

    with pytest.raises(CommandError):
        call_command("import_wells", str(path), "--json", stdout=out)

    body = json.loads(out.getvalue())
    assert body["counts"]["unchanged"] == 1
    # The row for a new well needs a location, so it alone is refused.
    assert [line["rows"] for line in body["refused"]] == [[2]]
    assert sorted(Well.objects.values_list("name", flat=True)) == ["Placed", well.name]
