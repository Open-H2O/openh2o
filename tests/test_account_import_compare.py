# SPDX-License-Identifier: AGPL-3.0-or-later
"""A second import of an accounts file compares each account with the one on file.

Name, contact and email are saved when accepted. A use area in another account
is kept there. Figures, counts and exit codes are asserted, not sentences.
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

from accounting.models import WaterAccount, WaterAccountEvent, WaterAccountParcel
from tests.factories import ParcelFactory
from tests.import_flow import import_and_read, token_of
import datetime
from django.db import DatabaseError
from accounting import account_import
from accounting.models import WaterAccountParcel
from core import pending_imports

pytestmark = pytest.mark.django_db

HEAD = "parcel number,account number,account name,contact name,contact email\n"


@pytest.fixture(autouse=True)
def parcels(db):
    return [ParcelFactory(parcel_number=f"UA-{n}") for n in (1, 2, 3)]


def _run(tmp_path, text, *args):
    path = tmp_path / "accounts.csv"
    path.write_text(text)
    out = io.StringIO()
    try:
        call_command(
            "import_accounts", str(path), "--account-type", "farm_unit", *args, stdout=out
        )
        code = 0
    except CommandError as exc:
        code = exc.returncode
    return code, out.getvalue()


def _json(tmp_path, text, *args):
    code, out = _run(tmp_path, text, "--json", *args)
    return code, json.loads(out)


def _account():
    return WaterAccount.objects.get(account_number="PA-1")


def test_the_same_file_twice_writes_nothing(tmp_path):
    text = HEAD + "UA-1,PA-1,Farm,Ann,ann@example.com\n"
    code, out = _json(tmp_path, text)
    assert code == 0 and out["counts"]["new"] == 2  # the account and its use area
    written = (WaterAccountEvent.objects.count(), WaterAccountParcel.objects.count())

    code, out = _json(tmp_path, text, "--accept-changes")

    assert code == 0
    assert out["counts"]["new"] == 0 and out["counts"]["unchanged"] == 1
    assert (WaterAccountEvent.objects.count(), WaterAccountParcel.objects.count()) == written


def test_a_changed_name_and_contact_are_saved_only_when_accepted(tmp_path):
    _run(tmp_path, HEAD + "UA-1,PA-1,Farm,Ann,ann@example.com\n")
    text = HEAD + "UA-1,PA-1,Ranch,Bea,ann@example.com\n"

    code, out = _json(tmp_path, text)
    assert code == 3 and _account().name == "Farm"
    assert out["changed"][0]["new"] == {"name": "Ranch", "contact_name": "Bea"}

    code, out = _json(tmp_path, text, "--accept-changes")
    assert code == 0 and out["counts"]["changes_saved"] == 1
    account = _account()
    assert (account.name, account.contact_name, account.contact_email) == (
        "Ranch", "Bea", "ann@example.com"
    )
    after = WaterAccountEvent.objects.filter(pgh_obj_id=account.pk).order_by("pgh_id").last()
    assert after.pgh_context.metadata["note"] == (
        "From the file accounts.csv: name Farm became Ranch, contact Ann became Bea."
    )


def test_a_blank_cell_and_a_bad_email_change_nothing(tmp_path):
    _run(tmp_path, HEAD + "UA-1,PA-1,Farm,Ann,ann@example.com\n")

    code, out = _json(tmp_path, HEAD + "UA-1,PA-1,,,not-an-address\n", "--accept-changes")

    assert code == 0
    assert out["counts"]["changed"] == 0 and out["notes"]
    account = _account()
    assert (account.name, account.contact_email) == ("Farm", "ann@example.com")


@pytest.mark.parametrize("on_file", [False, True])
def test_two_names_for_one_account_are_unclear(tmp_path, on_file):
    if on_file:
        _run(tmp_path, HEAD + "UA-1,PA-1,Farm,,\n")

    code, out = _json(
        tmp_path, HEAD + "UA-1,PA-1,Ranch,,\nUA-2,PA-1,Acres,,\n", "--accept-changes"
    )

    assert code == 1 and out["counts"]["unclear"] == 1
    assert out["unclear"][0]["rows"] == [2, 3]
    assert list(WaterAccount.objects.values_list("name", flat=True)) == (
        ["Farm"] if on_file else []
    )


def test_a_use_area_in_another_account_is_kept_and_not_moved(tmp_path):
    _run(tmp_path, HEAD + "UA-1,PA-1,Farm,,\n")

    code, out = _json(tmp_path, HEAD + "UA-1,PA-2,Ranch,,\n", "--accept-changes")

    assert code == 0 and out["counts"]["kept"] == 1
    assert list(
        WaterAccountParcel.objects.values_list("water_account__account_number", flat=True)
    ) == ["PA-1"]


def test_a_parcel_number_not_on_file_exits_1_and_the_rest_is_saved(tmp_path):
    code, out = _json(tmp_path, HEAD + "UA-9,PA-1,Farm,,\nUA-1,PA-1,Farm,,\n")

    assert code == 1 and out["counts"]["refused"] == 1
    assert out["refused"][0]["rows"] == [2]
    assert WaterAccountParcel.objects.count() == 1


def test_a_dry_run_counts_as_the_real_run_and_writes_nothing(tmp_path):
    _run(tmp_path, HEAD + "UA-1,PA-1,Farm,,\n")
    text = HEAD + "UA-1,PA-1,Ranch,,\nUA-2,PA-1,Ranch,,\n"

    code, out = _json(tmp_path, text, "--dry-run", "--accept-changes")

    assert code == 0 and out["counts"]["new"] == 1 and out["counts"]["changes_saved"] == 1
    assert _account().name == "Farm" and WaterAccountParcel.objects.count() == 1


# -- the Import accounts page -----------------------------------------------------------------

MAPPING = {
    "map:parcel_number": "parcel number", "map:account_number": "account number",
    "map:account_name": "account name", "map:contact_name": "contact name",
    "map:contact_email": "contact email", "unit_kind": "farm_unit",
}


@pytest.fixture
def client_in(db):
    user = get_user_model().objects.create_user(
        username="accounts", email="accounts@example.com", password="x-testpass-1"
    )
    client = Client()
    client.force_login(user)
    return client


def _preview(client, text):
    upload = SimpleUploadedFile("accounts.csv", text.encode())
    return client.post(reverse("accounting:account_import_preview"), {"file": upload})


def _press(client, preview, **data):
    return import_and_read(
        client, reverse("accounting:account_import_commit"), token_of(preview),
        {**MAPPING, **data},
    )


def test_the_page_saves_a_changed_name_only_when_ticked(client_in, tmp_path):
    _run(tmp_path, HEAD + "UA-1,PA-1,Farm,,\n")
    preview = _preview(client_in, HEAD + "UA-1,PA-1,Ranch,,\n")
    compared = preview.context["compared"]

    assert compared["changed"]["count"] == 1
    assert f'value="{compared["token"]}"' in preview.content.decode()
    _press(client_in, preview)
    assert _account().name == "Farm"

    preview = _preview(client_in, HEAD + "UA-1,PA-1,Ranch,,\n")
    result = _press(client_in, preview, accept_changes=preview.context["compared"]["token"])

    assert result.context["changes_saved"] == 1
    assert _account().name == "Ranch"


def test_a_link_a_person_removed_is_not_made_again(tmp_path):
    text = HEAD + "UA-1,PA-1,North Farm,,\n"
    _run(tmp_path, text)
    WaterAccountParcel.objects.filter(water_account__account_number="PA-1").update(
        removed_date=datetime.date(2031, 1, 1)
    )

    code, body = _json(tmp_path, text)

    assert code == 0 and body["counts"]["new"] == 0
    assert [line["record"] for line in body["kept"]] == ["Use area UA-1"]
    assert WaterAccountParcel.objects.count() == 1


def test_an_account_the_database_refuses_is_named(tmp_path, monkeypatch):
    def refuse(self, *args, **kwargs):
        raise DatabaseError("refused for the test")

    monkeypatch.setattr(WaterAccount, "save", refuse)
    text = HEAD + "UA-1,PA-1,North Farm,,\n"

    dry, _ = _run(tmp_path, text, "--dry-run")
    real, printed = _run(tmp_path, text)

    assert (dry, real) == (1, 1)
    assert "Account PA-1" in printed and "refused for the test" in printed


def test_notes_about_an_account_on_file_are_printed_and_on_the_screen(tmp_path):
    _run(tmp_path, HEAD + "UA-1,PA-1,North Farm,,\n")
    text = HEAD + f"UA-1,PA-1,{'n' * 300},,not-an-address\n"

    code, printed = _run(tmp_path, text)

    assert code == 0
    assert "not a valid address" in printed and "characters" in printed
    plan = account_import.plan_accounts(
        [{"parcel": "UA-1", "account": "PA-1", "email": "not-an-address", "__line__": 2}],
        {"parcel_number": "parcel", "account_number": "account", "contact_email": "email"},
    )
    assert pending_imports.comparison_for_screen(plan["comparison"])["notes"]["count"] == 1


def test_a_contact_name_too_long_is_cut_with_a_note(tmp_path):
    code, body = _json(tmp_path, HEAD + f"UA-1,PA-1,North Farm,{'c' * 300},\n")

    width = WaterAccount._meta.get_field("contact_name").max_length
    assert (code, len(_account().contact_name)) == (0, width)
    assert [note["rows"] for note in body["notes"]] == [[2]]


def test_a_blank_word_is_no_contact(tmp_path):
    _run(tmp_path, HEAD + "UA-1,PA-1,North Farm,Ann,\n")

    code, body = _json(tmp_path, HEAD + "UA-1,PA-1,North Farm,N/A,None\n", "--accept-changes")

    assert (code, body["changed"], _account().contact_name) == (0, [], "Ann")
