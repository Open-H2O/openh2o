# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Tests for the ``import_boundary`` management command (ISS-122).

Before this command existed, the Setup Wizard's upload view was the ONLY code
able to turn an operator's own GeoJSON into a ``Boundary`` row — a headless
operator (no browser, SSH only) had no equivalent, even though
``docs/AI-OPERATOR-GUIDE.md`` told them the command-line path "reaches the
same end state" as the wizard. This command closes that gap by sharing the
wizard's own parser (``setup/boundaries.py``), including its plain-language
error wording and its new validity-repair step.

Follows the fixture/assertion style of ``tests/test_setup_polish.py`` (the
wizard's own upload tests) and ``tests/test_auto_populate.py`` (the
management-command idiom: ``call_command`` + ``StringIO`` + ``CommandError``).
"""
import json
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from geography.models import Boundary


def _write_geojson(tmp_path, payload, filename="boundary.geojson"):
    path = tmp_path / filename
    path.write_text(json.dumps(payload))
    return str(path)


def _feature(properties, name="Uploaded Watershed"):
    """A one-feature FeatureCollection with a valid polygon and given properties.

    Mirrors ``tests/test_setup_polish.py::_feature`` so the same file shape
    proves the wizard and this command agree.
    """
    props = {"name": name}
    props.update(properties)
    return {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": props,
            "geometry": {
                "type": "Polygon",
                "coordinates": [[
                    [-123.0, 38.5], [-122.5, 38.5],
                    [-122.5, 39.0], [-123.0, 39.0], [-123.0, 38.5],
                ]],
            },
        }],
    }


# ---------------------------------------------------------------------------
# Creation + idempotency
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_creates_boundary_from_featurecollection(tmp_path):
    path = _write_geojson(tmp_path, _feature({"areasqmi": 1484.9, "huc8": "18010110"}))

    out = StringIO()
    call_command("import_boundary", file_path=path, stdout=out)

    boundary = Boundary.objects.get()
    assert boundary.name == "Uploaded Watershed"
    assert boundary.area_sq_miles == pytest.approx(1484.9)
    assert boundary.huc == "18010110"
    assert boundary.geometry.valid
    output = out.getvalue()
    assert "Created" in output
    assert "auto_populate --boundary" in output
    assert '"Uploaded Watershed"' in output


@pytest.mark.django_db
def test_rerun_of_the_same_file_writes_nothing_and_no_duplicate(tmp_path):
    path = _write_geojson(tmp_path, _feature({"areasqmi": 1484.9}))

    call_command("import_boundary", file_path=path, stdout=StringIO())
    assert Boundary.objects.count() == 1

    # Re-run against the same file — a real operator re-running the same
    # command after an interruption, or refreshing a boundary from an updated
    # export.
    out = StringIO()
    call_command("import_boundary", file_path=path, stdout=out)

    assert Boundary.objects.count() == 1
    assert "unchanged" in out.getvalue() and "Updated" not in out.getvalue()


@pytest.mark.django_db
def test_a_changed_fact_is_saved_at_once_and_reported_in_the_json(tmp_path):
    call_command("import_boundary", file_path=_write_geojson(tmp_path, _feature({"areasqmi": 10})),
                 name="Site", stdout=StringIO())

    out = StringIO()
    call_command("import_boundary", file_path=_write_geojson(tmp_path, _feature({"areasqmi": 12})),
                 name="Site", json=True, stdout=out)

    found = json.loads(out.getvalue())
    assert (found["accept_changes"], found["counts"]["changes_saved"]) == (True, 1)
    assert float(found["changed"][0]["new"]["area_sq_miles"]) == 12
    assert Boundary.objects.get().area_sq_miles == 12


# ---------------------------------------------------------------------------
# --name override
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_name_override(tmp_path):
    path = _write_geojson(tmp_path, _feature({}, name="File's Own Name"))

    call_command("import_boundary", file_path=path, name="Operator Chosen Name", stdout=StringIO())

    boundary = Boundary.objects.get()
    assert boundary.name == "Operator Chosen Name"
    assert not Boundary.objects.filter(name="File's Own Name").exists()


# ---------------------------------------------------------------------------
# --dry-run
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_dry_run_writes_nothing(tmp_path):
    path = _write_geojson(tmp_path, _feature({"areasqmi": 1484.9}))

    out = StringIO()
    call_command("import_boundary", file_path=path, dry_run=True, stdout=out)

    assert Boundary.objects.count() == 0
    assert "DRY RUN" in out.getvalue()


# ---------------------------------------------------------------------------
# Error paths — reusing the wizard's own operator-facing wording verbatim
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_point_geometry_fails_with_wizard_polygon_message(tmp_path):
    point_feature = {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [-119.0, 36.0]},
        "properties": {},
    }
    path = _write_geojson(tmp_path, point_feature)

    with pytest.raises(CommandError, match="This file has only points or lines. The boundary must be a polygon."):
        call_command("import_boundary", file_path=path, stdout=StringIO())

    assert not Boundary.objects.exists()


@pytest.mark.django_db
def test_malformed_json_fails_with_wizard_json_message(tmp_path):
    path = tmp_path / "bad.geojson"
    path.write_text("this is not json at all")

    with pytest.raises(CommandError, match="valid JSON"):
        call_command("import_boundary", file_path=str(path), stdout=StringIO())

    assert not Boundary.objects.exists()


@pytest.mark.django_db
def test_missing_file_raises_command_error(tmp_path):
    missing = str(tmp_path / "does-not-exist.geojson")

    with pytest.raises(CommandError, match="does-not-exist.geojson"):
        call_command("import_boundary", file_path=missing, stdout=StringIO())

    assert not Boundary.objects.exists()


# ---------------------------------------------------------------------------
# Area behavior — BLOCKING rule: never compute an area from the geometry
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_area_property_is_read_from_the_file(tmp_path):
    path = _write_geojson(tmp_path, _feature({"areasqmi": 1484.9}))

    call_command("import_boundary", file_path=path, stdout=StringIO())

    boundary = Boundary.objects.get()
    assert boundary.area_sq_miles == pytest.approx(1484.9)


@pytest.mark.django_db
def test_file_without_area_property_leaves_area_empty(tmp_path):
    """A file that carries no area property must leave the field empty — on
    purpose, never filled in with a number derived from the polygon itself
    (BLOCKING project rule, 2026-08-05)."""
    path = _write_geojson(tmp_path, _feature({}))

    out = StringIO()
    call_command("import_boundary", file_path=path, stdout=out)

    boundary = Boundary.objects.get()
    assert boundary.area_sq_miles is None
    # The geometry itself has a real, computable extent — a passing test here
    # is proof the command never reached for it, not just an absence of a
    # crash.
    assert boundary.geometry.area > 0
    assert "not specified in the file" in out.getvalue()


# ---------------------------------------------------------------------------
# Validity repair (ISS-122's one deliberate behavior change)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_invalid_self_intersecting_polygon_is_repaired_to_valid(tmp_path):
    # A bowtie: the ring crosses itself at its midpoint, which GEOS reports
    # invalid. core/management/commands/seed_merced_base.py has always
    # repaired this shape for its own fixture with buffer(0); until ISS-122
    # the wizard's upload path stored it invalid and silent.
    bowtie = {
        "type": "Feature",
        "properties": {"name": "Bowtie Boundary"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[
                [-120.0, 36.0], [-119.0, 37.0],
                [-120.0, 37.0], [-119.0, 36.0], [-120.0, 36.0],
            ]],
        },
    }
    path = _write_geojson(tmp_path, bowtie)

    call_command("import_boundary", file_path=path, stdout=StringIO())

    boundary = Boundary.objects.get()
    assert boundary.geometry.valid


# ---------------------------------------------------------------------------
# One name keeps one boundary, as in the Setup Wizard
# ---------------------------------------------------------------------------


def _load(tmp_path, name, properties=None):
    out = StringIO()
    path = _write_geojson(tmp_path, _feature(properties or {}))
    call_command("import_boundary", file_path=path, name=name, json=True, stdout=out)
    return json.loads(out.getvalue())


@pytest.mark.django_db
def test_capitals_and_end_spaces_do_not_make_a_second_boundary(tmp_path):
    _load(tmp_path, "Feather District", {"areasqmi": 10})

    found = _load(tmp_path, " feather district ", {"areasqmi": 12})

    boundary = Boundary.objects.get()
    assert (boundary.name, boundary.area_sq_miles) == ("Feather District", 12)
    assert found["counts"]["changes_saved"] == 1


@pytest.mark.django_db
def test_an_exact_name_wins_over_one_in_other_capitals(tmp_path):
    _load(tmp_path, "Feather", {"areasqmi": 10})
    square = Boundary.objects.get().geometry
    Boundary.objects.create(name="FEATHER", geometry=square, area_sq_miles=10)

    _load(tmp_path, "FEATHER", {"areasqmi": 12})

    assert sorted(Boundary.objects.values_list("name", "area_sq_miles")) == [
        ("FEATHER", 12), ("Feather", 10),
    ]


@pytest.mark.django_db
def test_two_boundaries_of_one_name_are_refused_and_both_left(tmp_path):
    _load(tmp_path, "Feather", {"areasqmi": 10})
    square = Boundary.objects.get().geometry
    Boundary.objects.create(name="Feather", geometry=square, area_sq_miles=10)
    out = StringIO()
    path = _write_geojson(tmp_path, _feature({"areasqmi": 12}))

    with pytest.raises(CommandError) as ended:
        call_command("import_boundary", file_path=path, name="Feather", json=True, stdout=out)

    found = json.loads(out.getvalue())
    assert (ended.value.returncode, found["counts"]["refused"]) == (1, 1)
    assert "Feather" in found["refused"][0]["reason"]
    assert list(Boundary.objects.values_list("area_sq_miles", flat=True)) == [10, 10]


@pytest.mark.django_db
def test_a_new_outline_with_no_area_drops_the_old_area_and_lists_it(tmp_path):
    _load(tmp_path, "Feather", {"areasqmi": 10})
    moved = _feature({})
    moved["features"][0]["geometry"]["coordinates"][0][1] = [-122.4, 38.5]
    out = StringIO()

    call_command("import_boundary", file_path=_write_geojson(tmp_path, moved), name="Feather",
                 json=True, stdout=out)

    changed = json.loads(out.getvalue())["changed"][0]
    assert (changed["old"]["area_sq_miles"], changed["new"]["area_sq_miles"]) == ("10.0", "")
    assert Boundary.objects.get().area_sq_miles is None


@pytest.mark.django_db
def test_the_same_ring_started_elsewhere_is_unchanged(tmp_path):
    _load(tmp_path, "Feather", {"areasqmi": 10})
    turned = _feature({"areasqmi": 10})
    ring = turned["features"][0]["geometry"]["coordinates"][0]
    turned["features"][0]["geometry"]["coordinates"][0] = [ring[2], ring[1], ring[0], ring[3], ring[2]]
    out = StringIO()

    call_command("import_boundary", file_path=_write_geojson(tmp_path, turned), name="Feather",
                 json=True, stdout=out)

    found = json.loads(out.getvalue())
    assert (found["counts"]["unchanged"], found["counts"]["changed"]) == (1, 0)


@pytest.mark.django_db
@pytest.mark.parametrize("dry_run", [True, False])
def test_the_printed_report_says_the_saved_area_is_removed(tmp_path, dry_run):
    _load(tmp_path, "Feather", {"areasqmi": 38})
    moved = _feature({})
    moved["features"][0]["geometry"]["coordinates"][0][1] = [-122.4, 38.5]
    out = StringIO()

    call_command("import_boundary", file_path=_write_geojson(tmp_path, moved), name="Feather",
                 dry_run=dry_run, stdout=out)

    lines = out.getvalue().splitlines()
    assert "  Area: not specified in the file, so the saved 38.0 sq mi is removed" in lines
    assert "  Area: not specified in the file" not in lines
    assert Boundary.objects.get().area_sq_miles == (38 if dry_run else None)
