# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a use area file compares each use area with the one on file.

The owner is saved when accepted. An outline of another size is listed and never
saved, because the acres move the accounting. Figures, counts and exit codes are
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
