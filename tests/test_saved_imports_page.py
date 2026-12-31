# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Saved imports page: read only, signed in only, everything printed as text."""
import datetime as dt
import re

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from core.models import SavedImport

pytestmark = pytest.mark.django_db

PAGE = "/saved-imports/"


def _user(username, **flags):
    return get_user_model().objects.create_user(
        username=username, email=f"{username}@example.org", password="a-good-passw0rd", **flags
    )


@pytest.fixture
def viewer(client):
    client.force_login(_user("saved-viewer", read_only=True))
    return client


def _main(client):
    response = client.get(PAGE)
    assert response.status_code == 200
    html = response.content.decode()
    return html[html.index("<main"):html.index("</main>")]


def _two():
    SavedImport.objects.create(
        name="District meters", command="import_meter_readings", location="Shared drive, Meters",
        how_to_get="Export the month.\nSave it as CSV.", columns={"reading": "Dial"},
        last_loaded_at=timezone.make_aware(dt.datetime(2031, 7, 2, 9, 30)), last_file="june.csv",
        last_result={"exit_code": 3, "counts": {"new": 12, "changed": 2, "changes_saved": 0}},
    )
    SavedImport.objects.create(name="Lab", command="import_lab_results")


def test_two_saved_imports_show_their_matches_and_last_load(viewer):
    _two()
    main = _main(viewer)
    for fact in (
        "District meters", "Meter readings", "Shared drive, Meters", "Export the month.",
        "Dial", "reading", "june.csv", "2031", "12", "Lab", "Lab results",
    ):
        assert fact in main, fact
    assert re.search(r"<form|<button|<input", main) is None


def test_with_none_the_page_says_so(viewer):
    main = _main(viewer)
    assert "settings-row" not in main
    assert main.count("card-raised") == 1


def test_a_signed_out_visitor_is_sent_to_sign_in(client, settings):
    settings.ACCESS_CONTROL_ENFORCED = True
    response = client.get(PAGE)
    assert response.status_code == 302
    assert "/accounts/login/" in response["Location"]


def test_what_was_typed_is_printed_as_text(viewer):
    SavedImport.objects.create(
        name="<script>alert(1)</script>", command="import_wells",
        location="javascript:alert(2)", how_to_get="<img src=x onerror=alert(3)>",
        columns={"<b>a</b>": "<i>b</i>"},
    )
    main = _main(viewer)
    for markup in ("<script", "<img", "<b>a", "<i>b"):
        assert markup not in main
    assert "javascript:alert(2)" in main
    assert 'href="javascript' not in main


def test_a_command_the_site_no_longer_runs_still_lists(viewer, settings):
    SavedImport.objects.create(name="Old", command="import_gone")
    assert "import_gone" in _main(viewer)


def test_the_settings_page_and_an_import_screen_link_to_it(client):
    client.force_login(_user("saved-admin", is_staff=True))
    for path in ("/settings/", "/wells/meter-readings/import/"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert f'href="{PAGE}"' in response.content.decode(), path
