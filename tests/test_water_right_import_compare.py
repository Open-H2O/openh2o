# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of a water rights file compares each right with the one on file.

A right is found by its application number. A changed value is listed and saved
when accepted. Figures, counts and exit codes are asserted, not sentences.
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

from surface.models import WaterRight, WaterRightEvent, WaterRightType
from tests.import_flow import import_and_read, token_of

pytestmark = pytest.mark.django_db

HEAD = "APPLICATION_NUMBER,WATER_RIGHT_TYPE,PRIMARY_OWNER_NAME,FACE_VALUE_AMOUNT,PRIORITY_DATE\n"


def _run(tmp_path, text, *args):
    path = tmp_path / "rights.csv"
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command("import_water_rights", str(path), *args, stdout=out)
        code = 0
    except CommandError as exc:
        code = exc.returncode
    return code, out.getvalue()


def _json(tmp_path, text, *args):
    code, out = _run(tmp_path, text, "--json", *args)
    return code, json.loads(out)


def _right(right_id="A1"):
    return WaterRight.objects.get(right_id=right_id)


def test_the_same_file_twice_writes_nothing(tmp_path):
    text = HEAD + "A1,Riparian,Ann,12.34567,1900-01-02\n"
    assert _run(tmp_path, text)[0] == 0
    written = WaterRightEvent.objects.count()

    code, out = _json(tmp_path, text, "--accept-changes")

    assert code == 0
    assert out["counts"]["unchanged"] == 1 and out["counts"]["new"] == 0
    assert WaterRightEvent.objects.count() == written
    assert _right().face_value_acre_feet == Decimal("12.3457")


def test_a_changed_holder_and_face_value_are_saved_only_when_accepted(tmp_path):
    _run(tmp_path, HEAD + "A1,Riparian,Ann,12,1900-01-02\n")
    text = HEAD + "A1,Riparian,Bea,15,1900-01-02\n"

    code, out = _json(tmp_path, text)
    assert code == 3 and _right().holder_name == "Ann"
    assert out["changed"][0]["old"] == {"holder_name": "Ann", "face_value_acre_feet": "12"}
    assert out["changed"][0]["new"] == {"holder_name": "Bea", "face_value_acre_feet": "15"}

    code, out = _json(tmp_path, text, "--accept-changes")
    assert code == 0 and out["counts"]["changes_saved"] == 1
    right = _right()
    assert (right.holder_name, right.face_value_acre_feet) == ("Bea", Decimal("15"))
    after = WaterRightEvent.objects.filter(pgh_obj_id=right.pk).order_by("pgh_id").last()
    assert after.pgh_context.metadata["note"] == (
        "From the file rights.csv: holder Ann became Bea, "
        "face value 12 AF became 15 AF."
    )


def test_blank_cells_clear_nothing_and_fail_nothing(tmp_path):
    _run(tmp_path, HEAD + "A1,Riparian,Ann,12,1900-01-02\n")

    code, out = _json(tmp_path, HEAD + "A1,,,,\n", "--accept-changes")

    assert code == 0 and out["counts"]["unchanged"] == 1
    assert _right().holder_name == "Ann"


def test_a_type_not_on_file_is_added_only_when_the_change_is_saved(tmp_path):
    _run(tmp_path, HEAD + "A1,Riparian,Ann,12,1900-01-02\n")
    text = HEAD + "A1,Invented Kind,Ann,12,1900-01-02\n"

    for args in ((), ("--dry-run", "--accept-changes")):
        _run(tmp_path, text, *args)
        assert not WaterRightType.objects.filter(name="Invented Kind").exists()

    assert _run(tmp_path, text, "--accept-changes")[0] == 0
    assert _right().right_type.name == "Invented Kind"
    assert _json(tmp_path, text)[1]["counts"]["unchanged"] == 1


def test_identical_rows_are_one_right_and_different_ones_are_unclear(tmp_path):
    same = "A1,Riparian,Ann,12,\n"
    text = HEAD + same + same + "A2,Riparian,Ann,1,\nA2,Riparian,Bea,1,\n"

    code, out = _json(tmp_path, text)

    assert code == 1
    assert out["counts"]["new"] == 1 and out["counts"]["repeated"] == 1
    assert [e["rows"] for e in out["unclear"]] == [[4], [5]]
    assert list(WaterRight.objects.values_list("right_id", flat=True)) == ["A1"]


@pytest.mark.parametrize("args", [(), ("--dry-run",)])
def test_a_holder_over_the_column_is_refused_and_the_others_are_saved(tmp_path, args):
    text = HEAD + f"A1,Riparian,{'x' * 201},1,\nA2,Riparian,Ann,1,\n"

    code, out = _json(tmp_path, text, *args)

    assert code == 1 and out["counts"]["refused"] == 1 and out["counts"]["new"] == 1


def test_an_unreadable_figure_on_a_right_on_file_is_refused(tmp_path):
    _run(tmp_path, HEAD + "A1,Riparian,Ann,12,\n")

    code, out = _json(tmp_path, HEAD + "A1,Riparian,Bea,lots,\n", "--accept-changes")

    assert code == 1 and out["counts"]["refused"] == 1 and _right().holder_name == "Ann"


# -- the Water Rights Import screen -----------------------------------------------------------


@pytest.fixture
def client_in(db):
    user = get_user_model().objects.create_user(
        username="rights", email="rights@example.com", password="x-testpass-1"
    )
    client = Client()
    client.force_login(user)
    return client


MAPPING = {
    "map:right_id": "APPLICATION_NUMBER", "map:right_type_name": "WATER_RIGHT_TYPE",
    "map:holder_name": "PRIMARY_OWNER_NAME", "map:face_value_acre_feet": "FACE_VALUE_AMOUNT",
    "map:priority_date": "PRIORITY_DATE",
}


def _preview(client, text):
    upload = SimpleUploadedFile("rights.csv", text.encode())
    return client.post(reverse("surface:water_right_import_preview"), {"file": upload})


def _press(client, preview, **data):
    return import_and_read(
        client, reverse("surface:water_right_import_commit"), token_of(preview),
        {**MAPPING, **data},
    )


def test_the_page_saves_a_changed_holder_only_when_ticked(client_in, tmp_path):
    _run(tmp_path, HEAD + "A1,Riparian,Ann,12,\n")
    text = HEAD + "A1,Riparian,Bea,12,\n"
    preview = _preview(client_in, text)
    compared = preview.context["compared"]

    assert compared["changed"]["count"] == 1
    assert f'value="{compared["token"]}"' in preview.content.decode()
    _press(client_in, preview)
    assert _right().holder_name == "Ann"

    preview = _preview(client_in, text)
    again = client_in.post(
        reverse("surface:water_right_import_preview"), {"token": token_of(preview), **MAPPING}
    )
    result = _press(client_in, again, accept_changes=again.context["compared"]["token"])

    assert result.context["changes_saved"] == 1
    assert _right().holder_name == "Bea"
