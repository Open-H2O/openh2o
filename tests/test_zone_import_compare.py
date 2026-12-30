# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a zones file makes no second zone and lists an outline that differs.

Nothing on a zone on file is changed from a file. Counts and exit codes are
asserted, not sentences.
"""
import io
import json

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.urls import reverse

from geography.models import Zone
from tests.factories import BoundaryFactory
from django.db import DatabaseError

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def boundary(db):
    return BoundaryFactory()


def _text(*zones):
    """A map file of squares: ``(name, x, width)`` for each."""
    return json.dumps({"type": "FeatureCollection", "features": [
        {
            "type": "Feature", "properties": {"name": name},
            "geometry": {"type": "Polygon", "coordinates": [
                [[x, 36.49], [x + width, 36.49], [x + width, 36.5], [x, 36.5], [x, 36.49]]
            ]},
        }
        for name, x, width in zones
    ]})


def _run(tmp_path, text, *args):
    path = tmp_path / "zones.geojson"
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command(
            "import_zones", str(path), "--zone-type", "management_area", *args, stdout=out
        )
        code = 0
    except CommandError as exc:
        code = exc.returncode
    return code, out.getvalue()


def _json(tmp_path, text, *args):
    code, out = _run(tmp_path, text, "--json", *args)
    return code, json.loads(out)


def test_the_same_file_twice_writes_nothing(tmp_path):
    text = _text(("East", -119.52, 0.01))
    assert _run(tmp_path, text)[0] == 0

    code, out = _json(tmp_path, text)

    assert code == 0
    assert out["counts"]["unchanged"] == 1 and out["counts"]["new"] == 0
    assert Zone.objects.count() == 1


def test_an_outline_that_differs_is_listed_and_never_saved(tmp_path):
    _run(tmp_path, _text(("East", -119.52, 0.01)))
    before = Zone.objects.get().geometry

    code, out = _json(tmp_path, _text(("east", -119.52, 0.02)))

    assert code == 0
    assert out["counts"]["kept"] == 1 and out["kept"][0]["rows"] == [1]
    assert Zone.objects.get().geometry.equals_exact(before)


def test_an_outline_without_a_name_exits_1_and_the_others_are_saved(tmp_path):
    text = _text(("", -119.52, 0.01), ("East", -119.50, 0.01))

    for args, zones in ((("--dry-run",), 0), ((), 1)):
        code, out = _json(tmp_path, text, *args)
        assert code == 1 and out["counts"]["refused"] == 1 and out["counts"]["new"] == 1
        assert Zone.objects.count() == zones


def test_the_command_takes_no_accept_changes(tmp_path):
    with pytest.raises(CommandError, match="accept-changes"):
        call_command("import_zones", "x.geojson", "--zone-type", "management_area",
                     "--accept-changes")


def test_the_page_lists_an_outline_that_differs_with_no_box(tmp_path):
    _run(tmp_path, _text(("East", -119.52, 0.01)))
    user = get_user_model().objects.create_user(
        username="zones", email="zones@example.com", password="x-testpass-1"
    )
    client = Client()
    client.force_login(user)
    upload = SimpleUploadedFile("zones.geojson", _text(("East", -119.52, 0.02)).encode())

    shown = client.post(reverse("geography:zone_import_preview"), {"file": upload})

    assert shown.context["compared"]["kept"]["count"] == 1
    assert "accept_changes" not in shown.content.decode()


def test_names_that_differ_only_in_capitals_are_one_zone(tmp_path):
    text = _text(("Zz East", -119.5, 0.01), ("zz east", -119.3, 0.01))

    code, _ = _run(tmp_path, text)
    again, body = _json(tmp_path, text)

    assert (code, again) == (0, 0)
    assert list(Zone.objects.values_list("name", flat=True)) == ["Zz East"]
    assert (body["counts"]["new"], body["kept"]) == (0, [])


def test_a_blank_word_is_no_zone_name(tmp_path):
    code, body = _json(tmp_path, _text(("N/A", -119.5, 0.01)))

    assert code == 1 and [line["rows"] for line in body["refused"]] == [[1]]
    assert not Zone.objects.exists()


def test_a_zone_the_database_refuses_is_named_in_a_dry_run_and_a_real_run(tmp_path, monkeypatch):
    def refuse(self, *args, **kwargs):
        raise DatabaseError("refused for the test")

    monkeypatch.setattr(Zone, "save", refuse)
    text = _text(("East", -119.5, 0.01))

    dry, _ = _run(tmp_path, text, "--dry-run")
    real, printed = _run(tmp_path, text)

    assert (dry, real) == (1, 1)
    assert "Zone East" in printed and "refused for the test" in printed
