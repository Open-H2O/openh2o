# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a use area file compares each use area with the one on file.

The owner is saved when accepted. An outline of another size is listed and never
saved, because the water figures use the acres. Figures, counts and exit codes are
asserted, not sentences.
"""
import io
import json
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from parcels.models import Parcel, ParcelEvent
from tests.import_flow import import_and_read, token_of
from core import pending_imports
from parcels import use_area_import
from django.db import connection
from django.test.utils import CaptureQueriesContext
from surface.models import PointOfDiversionParcel
from tests.factories import PointOfDiversionFactory
from django.contrib.gis.geos import MultiPolygon, Polygon
from django.contrib.auth import get_user_model

pytestmark = pytest.mark.django_db


def _feature(number, owner=None, x=-120.5, width=0.004):
    properties = {"APN": number}
    if owner is not None:
        properties["OWNER"] = owner
    ring = [[x, 37.3], [x + width, 37.3], [x + width, 37.304], [x, 37.304], [x, 37.3]]
    return {
        "type": "Feature", "properties": properties,
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


def _text(*features):
    return json.dumps({"type": "FeatureCollection", "features": list(features)})


def _run(tmp_path, text, *args):
    path = tmp_path / "areas.geojson"
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command("import_parcels", str(path), *args, stdout=out)
        code = 0
    except CommandError as exc:
        code = exc.returncode
    return code, out.getvalue()


def _json(tmp_path, text, *args):
    code, out = _run(tmp_path, text, "--json", *args)
    return code, json.loads(out)


def _owner():
    return Parcel.objects.get(parcel_number="UA-1").owner_name


def test_the_same_file_twice_writes_nothing(tmp_path):
    text = _text(_feature("UA-1", "Ann"))
    assert _run(tmp_path, text)[0] == 0
    written = ParcelEvent.objects.count()

    code, out = _json(tmp_path, text, "--accept-changes")

    assert code == 0
    assert out["counts"]["unchanged"] == 1 and out["counts"]["new"] == 0
    assert ParcelEvent.objects.count() == written


def test_a_changed_owner_is_listed_and_saved_only_when_accepted(tmp_path):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))
    text = _text(_feature("UA-1", "Bea"))

    code, out = _json(tmp_path, text)
    assert code == 3 and _owner() == "Ann"
    assert out["changed"][0]["old"] == {"owner_name": "Ann"}
    assert out["changed"][0]["new"] == {"owner_name": "Bea"}

    code, out = _json(tmp_path, text, "--accept-changes")
    assert code == 0 and out["counts"]["changes_saved"] == 1
    assert _owner() == "Bea"
    after = ParcelEvent.objects.filter(parcel_number="UA-1").order_by("pgh_id").last()
    assert after.pgh_context.metadata["note"] == (
        "From the file areas.geojson: owner Ann became Bea."
    )


def test_an_outline_of_another_size_is_listed_and_never_saved(tmp_path):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))
    before = Parcel.objects.get(parcel_number="UA-1")

    code, out = _json(tmp_path, _text(_feature("UA-1", "Bea", width=0.005)), "--accept-changes")

    after = Parcel.objects.get(parcel_number="UA-1")
    assert code == 0
    assert out["counts"]["changes_saved"] == 1 and out["counts"]["kept"] == 1
    assert after.owner_name == "Bea"
    assert after.area_acres == before.area_acres == Decimal("38.90")
    assert after.geometry.equals_exact(before.geometry)


def test_a_file_with_no_owner_column_leaves_the_owner(tmp_path):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))

    code, out = _json(tmp_path, _text(_feature("UA-1")), "--accept-changes")

    assert code == 0 and out["counts"]["unchanged"] == 1 and _owner() == "Ann"


def test_a_voided_use_area_is_kept(tmp_path):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))
    Parcel.objects.filter(parcel_number="UA-1").update(
        voided_at=timezone.now(), void_reason="Entered twice"
    )

    code, out = _json(tmp_path, _text(_feature("UA-1", "Bea")), "--accept-changes")

    assert code == 0 and out["counts"]["kept"] == 1 and _owner() == "Ann"


def test_one_unreadable_outline_still_stops_the_whole_file(tmp_path):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))
    bad = {"type": "Feature", "properties": {"APN": "UA-9"}, "geometry": None}
    text = _text(_feature("UA-1", "Bea"), _feature("UA-2", "Cy", x=-120.4), bad)

    for args in (("--dry-run", "--accept-changes"), ("--accept-changes",)):
        code, out = _json(tmp_path, text, *args)
        assert code == 1
        assert out["counts"]["refused"] == 1 and out["counts"]["new"] == 0
        assert out["counts"]["changes_saved"] == 0
    assert _owner() == "Ann"
    assert not Parcel.objects.filter(parcel_number="UA-2").exists()


def test_a_feature_without_a_number_exits_1_and_the_others_are_saved(tmp_path):
    code, out = _json(tmp_path, _text(_feature("", "Ann"), _feature("UA-1", "Ann", x=-120.4)))

    assert code == 1 and out["counts"]["new"] == 1
    assert Parcel.objects.filter(parcel_number="UA-1").exists()


# -- the Import use areas page ----------------------------------------------------------------


@pytest.fixture
def client_in(db):
    user = get_user_model().objects.create_user(
        username="areas", email="areas@example.com", password="x-testpass-1"
    )
    client = Client()
    client.force_login(user)
    return client


def _preview(client, text):
    upload = SimpleUploadedFile("areas.geojson", text.encode())
    return client.post(reverse("parcels:use_area_import_preview"), {"file": upload})


def _press(client, preview, **data):
    return import_and_read(
        client, reverse("parcels:use_area_import_commit"), token_of(preview),
        {"map:parcel_number": "APN", "map:owner_name": "OWNER", **data},
    )


def test_the_page_lists_a_changed_owner_and_saves_it_only_when_ticked(client_in, tmp_path):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))
    preview = _preview(client_in, _text(_feature("UA-1", "Bea")))
    preview = client_in.post(
        reverse("parcels:use_area_import_preview"),
        {"token": token_of(preview), "map:parcel_number": "APN", "map:owner_name": "OWNER"},
    )
    compared = preview.context["compared"]

    assert compared["changed"]["count"] == 1
    assert f'value="{compared["token"]}"' in preview.content.decode()
    _press(client_in, preview)
    assert _owner() == "Ann"

    preview = _preview(client_in, _text(_feature("UA-1", "Bea")))
    preview = client_in.post(
        reverse("parcels:use_area_import_preview"),
        {"token": token_of(preview), "map:parcel_number": "APN", "map:owner_name": "OWNER"},
    )
    result = _press(client_in, preview, accept_changes=preview.context["compared"]["token"])

    assert result.context["changes_saved"] == 1
    assert _owner() == "Bea"


# -- blank first owner, long owner, voided, removed links, queries ----------------------------


def test_the_first_owner_that_is_not_blank_is_the_new_use_areas_owner(tmp_path):
    text = _text(_feature("UA-1"), _feature("UA-1", "Bea", x=-120.4))

    code, _ = _run(tmp_path, text)
    again, body = _json(tmp_path, text)

    assert (code, again, _owner()) == (0, 0, "Bea")
    assert body["counts"]["unchanged"] == 1


def test_an_owner_too_long_is_cut_with_a_note_in_a_dry_run_and_a_real_run(tmp_path):
    text = _text(_feature("UA-1", "x" * 250))

    dry, dry_body = _json(tmp_path, text, "--dry-run")
    real, body = _json(tmp_path, text)

    width = Parcel._meta.get_field("owner_name").max_length
    assert (dry, real, len(_owner())) == (0, 0, width)
    assert dry_body["notes"] == body["notes"]
    assert [note["rows"] for note in body["notes"]] == [[1]]


def test_on_the_screen_too_an_owner_too_long_is_noted():
    plan = use_area_import.plan_features(
        [_feature("UA-1", "x" * 250)], {"parcel_number": "APN", "owner_name": "OWNER"}
    )

    assert len(plan["new"][0]["owner"]) == Parcel._meta.get_field("owner_name").max_length
    notes = pending_imports.comparison_for_screen(plan["comparison"])["notes"]["rows"]
    assert [note["file_rows"] for note in notes] == [[1]]


def test_a_blank_word_is_no_owner(tmp_path):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))

    code, body = _json(tmp_path, _text(_feature("UA-1", "N/A")), "--accept-changes")

    assert (code, body["changed"], _owner()) == (0, [], "Ann")


def _with_headgate(number="UA-1"):
    feature = _feature(number, "Ann")
    feature["properties"]["HEADGATE"] = "North Headgate"
    return _text(feature)


@pytest.fixture
def headgate(db):
    return PointOfDiversionFactory(name="X000001_01", local_name="North Headgate")


def test_a_voided_use_area_gets_no_headgate_link(tmp_path, headgate):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))
    Parcel.objects.filter(parcel_number="UA-1").update(voided_at=timezone.now(), void_reason="test")

    code, body = _json(tmp_path, _with_headgate())

    assert (code, PointOfDiversionParcel.objects.count()) == (0, 0)
    assert [line["record"] for line in body["kept"]] == ["Use area UA-1"]


def test_a_link_made_is_noted_and_a_link_a_person_removed_is_not_made_again(tmp_path, headgate):
    code, body = _json(tmp_path, _with_headgate())
    assert code == 0 and ["North Headgate" in n["reason"] for n in body["notes"]] == [True]
    PointOfDiversionParcel.objects.get().delete()

    code, body = _json(tmp_path, _with_headgate())

    assert (code, PointOfDiversionParcel.objects.count()) == (0, 0)
    assert [line["record"] for line in body["kept"]] == ["Use area UA-1"]
    assert body["notes"] == []


def test_the_queries_do_not_grow_with_the_use_areas_on_file(tmp_path):
    def queries(count, start):
        text = _text(*[
            _feature(f"Q-{n}", "Ann", x=-120.5 + n * 0.01) for n in range(start, start + count)
        ])
        _run(tmp_path, text)
        with CaptureQueriesContext(connection) as seen:
            _run(tmp_path, text)
        return len(seen)

    assert queries(25, 100) <= queries(5, 0) + 1


def test_the_queries_for_a_headgate_column_do_not_grow_with_the_use_areas(tmp_path, headgate):
    def queries(count, start):
        def text(headgates):
            features = [
                _feature(f"H-{n}", "Ann", x=-120.5 + n * 0.01) for n in range(start, start + count)
            ]
            if headgates:
                for feature in features:
                    feature["properties"]["HEADGATE"] = "North Headgate"
            return _text(*features)

        _run(tmp_path, text(False))
        seen = []
        for _ in ("the links are made", "the links are on file"):
            with CaptureQueriesContext(connection) as captured:
                assert _run(tmp_path, text(True))[0] == 0
            seen.append(len(captured))
        return seen

    few, many = queries(5, 0), queries(25, 100)

    assert PointOfDiversionParcel.objects.count() == 30
    assert many[0] <= few[0] + 1 and many[1] <= few[1] + 1


def test_the_result_page_counts_a_change_not_saved(client):
    client.force_login(get_user_model().objects.create_superuser(
        username="clerk", email="clerk@example.com", password="x-testpass-1",
    ))
    Parcel.objects.create(
        parcel_number="UA-1", owner_name="Ann",
        geometry=MultiPolygon(Polygon(
            ((-120.5, 37.3), (-120.496, 37.3), (-120.496, 37.304), (-120.5, 37.304), (-120.5, 37.3))
        ), srid=4326),
    )
    upload = SimpleUploadedFile(
        "areas.geojson",
        _text(_feature("UA-1", "Bea"), _feature("UA-2", "Cal", x=-120.4)).encode(),
    )
    preview = client.post(reverse("parcels:use_area_import_preview"), {"file": upload})

    done = import_and_read(
        client, reverse("parcels:use_area_import_commit"), token_of(preview),
        {"map:parcel_number": "APN", "map:owner_name": "OWNER"},
    )

    assert _owner() == "Ann"
    assert "1 changed record not saved" in " ".join(done.content.decode().split())


def test_the_acres_on_record_settle_an_outline_that_stays_on_file(tmp_path):
    _run(tmp_path, _text(_feature("UA-1", "Ann")))
    bigger = _text(_feature("UA-1", "Ann", width=0.005))
    code, body = _json(tmp_path, bigger)
    assert (code, [line["record"] for line in body["kept"]]) == (0, ["Use area UA-1"])

    parcel = Parcel.objects.get(parcel_number="UA-1")
    parcel.area_acres = Decimal(str(round(use_area_import.acres_of(
        use_area_import.outline_of(_feature("UA-1", width=0.005)["geometry"])
    ), 2)))
    parcel.save()

    code, body = _json(tmp_path, bigger)

    assert (code, body["kept"], body["counts"]["unchanged"]) == (0, [], 1)
