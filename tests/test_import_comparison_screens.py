# SPDX-License-Identifier: AGPL-3.0-or-later
"""The diversion import page and the ledger upload list changed figures and save
them only when the box is ticked.

Figures, counts and saved records are asserted, not sentences.
"""
import re
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from accounting.models import CalculationRequest, ReportingPeriod
from core import corrections
from core.import_compare import IMPORT_REASON_PREFIX
from parcels.models import ParcelLedger
from surface.models import DiversionRecord
from tests.factories import ParcelFactory, PointOfDiversionFactory
from tests.import_flow import import_and_read, token_of

pytestmark = pytest.mark.django_db

OCT = date(2031, 10, 1)
MID_MONTH = "date,acre_feet\n2031-10-05,10\n2031-10-12,10\n"  # 20 AF
WHOLE_MONTH = (  # 40 AF
    "date,acre_feet\n2031-10-05,10\n2031-10-12,10\n2031-10-20,10\n2031-10-28,10\n"
)


@pytest.fixture
def client_in(db):
    user = get_user_model().objects.create_user(
        username="compare-screens", email="compare-screens@example.com", password="x-testpass-1",
    )
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def point(db):
    return PointOfDiversionFactory(name="Head 1", status="active")


@pytest.fixture
def parcel(db):
    return ParcelFactory(parcel_number="UA-1")


def _accept_boxes(html):
    return [
        tag for tag in re.findall(r"<input[^>]*>", html)
        if 'name="accept_changes"' in tag and 'type="checkbox"' in tag
    ]


def _cells(html):
    """Every table cell's text, tags stripped."""
    return [
        " ".join(re.sub(r"<[^>]+>", " ", cell).split())
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", html, re.S)
    ]


# -- diversions -------------------------------------------------------------------------------


def _preview(client, point, text, **data):
    upload = SimpleUploadedFile("oct.csv", text.encode(), content_type="text/csv")
    return client.post(
        reverse("surface:diversion_import_preview"), {"file": upload, "point": point.pk, **data}
    )


def _press_import(client, point, preview, **data):
    return import_and_read(
        client, reverse("surface:diversion_import_commit"), token_of(preview),
        {"point": point.pk, **data},
    )


def _current(point):
    return list(
        DiversionRecord.objects.current().filter(point_of_diversion=point, month=OCT)
        .values_list("volume_acre_feet", flat=True)
    )


def _first_month(client, point):
    _press_import(client, point, _preview(client, point, MID_MONTH))
    CalculationRequest.objects.all().delete()


def test_the_preview_shows_both_figures_and_an_unticked_box(client_in, point):
    _first_month(client_in, point)

    html = _preview(client_in, point, WHOLE_MONTH).content.decode()

    cells = _cells(html)
    assert "20 AF" in cells and "40 AF" in cells
    [box] = _accept_boxes(html)
    assert "checked" not in box


def _value_of(response):
    """The token the tick box carries."""
    [box] = _accept_boxes(response.content.decode())
    return re.search(r'value="([^"]+)"', box).group(1)


def test_update_preview_keeps_the_tick_only_for_the_same_list(client_in, point):
    _first_month(client_in, point)
    first = _preview(client_in, point, WHOLE_MONTH)
    data = {"token": token_of(first), "accept_changes": _value_of(first)}

    same = client_in.post(
        reverse("surface:diversion_import_preview"), {**data, "point": point.pk}
    )
    other = PointOfDiversionFactory(name="Head 2", status="active")
    DiversionRecord.objects.create(
        point_of_diversion=other, month=OCT, diversion_type="direct_use",
        volume_acre_feet=Decimal("100"),
    )
    changed = client_in.post(
        reverse("surface:diversion_import_preview"), {**data, "point": other.pk}
    )

    assert "checked" in _accept_boxes(same.content.decode())[0]
    assert "checked" not in _accept_boxes(changed.content.decode())[0]


def test_a_file_with_no_changes_shows_no_box(client_in, point):
    _first_month(client_in, point)
    html = _preview(client_in, point, MID_MONTH).content.decode()
    assert _accept_boxes(html) == []


def test_import_without_the_tick_saves_no_change(client_in, point):
    _first_month(client_in, point)

    done = _press_import(client_in, point, _preview(client_in, point, WHOLE_MONTH))

    assert done.context["changes_saved"] == 0
    assert _current(point) == [Decimal("20")]
    cells = _cells(done.content.decode())
    assert "20 AF" in cells and "40 AF" in cells
    assert CalculationRequest.objects.count() == 0


def test_import_with_the_tick_saves_and_asks_for_one_calculation(client_in, point):
    _first_month(client_in, point)

    preview = _preview(client_in, point, WHOLE_MONTH)
    done = _press_import(client_in, point, preview, accept_changes=_value_of(preview))

    assert done.context["changes_saved"] == 1
    assert _current(point) == [Decimal("40")]
    assert DiversionRecord.objects.current().get(point_of_diversion=point).change_reason == (
        "From the file oct.csv: 20 AF became 40 AF."
    )
    [request] = CalculationRequest.objects.all()
    assert request.months == ["2031-10"]


def test_the_preview_lists_kept_finalized_and_missing_figures(client_in, point):
    for month, volume in ((10, "20"), (11, "11")):
        DiversionRecord.objects.create(
            point_of_diversion=point, month=date(2031, month, 1), diversion_type="direct_use",
            volume_acre_feet=Decimal(volume),
        )
    row = DiversionRecord.objects.current().get(point_of_diversion=point, month=OCT)
    corrections.correct(
        row, user=None, reason="The gauge was misread.", changes={"volume_acre_feet": Decimal("35")},
    )
    ReportingPeriod.objects.create(
        name="WY 2031", start_date=date(2030, 10, 1), end_date=date(2031, 9, 30),
        is_finalized=True,
    )
    text = "date,acre_feet\n2031-09-05,3\n2031-10-05,40\n2031-12-05,8\n"

    html = _preview(client_in, point, text).content.decode()

    cells = _cells(html)
    assert {"35 AF", "40 AF", "3 AF", "11 AF"} <= set(cells)


def _nothing_saved(done, point, volume):
    assert done.context["changes_saved"] == 0
    assert done.context["tick_stale"] is True
    assert _current(point) == [Decimal(volume)]
    assert reverse("surface:diversion_import") in done.content.decode()


def test_a_tick_made_for_another_point_saves_no_change(client_in, point):
    _first_month(client_in, point)
    other = PointOfDiversionFactory(name="Head 2", status="active")
    DiversionRecord.objects.create(
        point_of_diversion=other, month=OCT, diversion_type="direct_use",
        volume_acre_feet=Decimal("100"),
    )
    preview = _preview(client_in, point, WHOLE_MONTH)

    done = import_and_read(
        client_in, reverse("surface:diversion_import_commit"), token_of(preview),
        {"point": other.pk, "accept_changes": _value_of(preview)},
    )

    _nothing_saved(done, other, "100")
    assert _current(point) == [Decimal("20")]
    cells = _cells(done.content.decode())
    assert "100 AF" in cells and "40 AF" in cells


def test_a_tick_made_under_another_use_rule_saves_no_change(client_in, point):
    DiversionRecord.objects.create(
        point_of_diversion=point, month=OCT, diversion_type="direct_use",
        volume_acre_feet=Decimal("8"),
    )
    text = (
        "APPL_ID,YEAR,MONTH,DIVERSION_TYPE,AMOUNT,calendar_month\n"
        "A1,2032,10,DIRECT,10,2031-10\n"
        "A1,2032,10,USE,14,2031-10\n"
    )
    preview = _preview(client_in, point, text, use_rule="drop")

    done = _press_import(
        client_in, point, preview, use_rule="returned", accept_changes=_value_of(preview),
    )

    _nothing_saved(done, point, "8")


def test_a_record_changed_on_the_site_after_the_preview_is_not_overwritten(client_in, point):
    _first_month(client_in, point)
    preview = _preview(client_in, point, WHOLE_MONTH + "2031-11-05,6\n")
    row = DiversionRecord.objects.current().get(point_of_diversion=point)
    corrections.correct(
        row, user=None, reason=f"{IMPORT_REASON_PREFIX}other.csv: 20 AF became 30 AF.",
        changes={"volume_acre_feet": Decimal("30")},
    )

    done = _press_import(client_in, point, preview, accept_changes=_value_of(preview))

    _nothing_saved(done, point, "30")
    assert done.context["created"] == 1  # the new month is still saved


# -- ledger --------------------------------------------------------------------------------------


def _ledger_text(amount, source="surface_diversion"):
    return (
        "parcel_number,effective_date,amount_acre_feet,source_type\n"
        f"UA-1,2031-10-31,{amount},{source}\n"
    )


def _upload(client, text, **data):
    upload = SimpleUploadedFile("book.csv", text.encode(), content_type="text/csv")
    return client.post(
        reverse("accounting:csv_upload"), {"file": upload, **data}, HTTP_HX_REQUEST="true"
    )


def _ledger_current(parcel):
    return list(
        ParcelLedger.objects.current().filter(parcel=parcel)
        .values_list("amount_acre_feet", flat=True)
    )


def _box_value(html):
    [box] = _accept_boxes(html)
    assert 'form="csv-upload-form"' in box
    assert "checked" not in box
    return re.search(r'value="([^"]+)"', box).group(1)


def test_the_first_ledger_upload_lists_a_change_and_saves_none(client_in, parcel):
    _upload(client_in, _ledger_text("-5"))
    CalculationRequest.objects.all().delete()

    response = _upload(client_in, _ledger_text("-7"), accept_changes="1")

    cells = _cells(response.content.decode())
    assert "-5 AF" in cells and "-7 AF" in cells
    _box_value(response.content.decode())
    assert _ledger_current(parcel) == [Decimal("-5")]
    assert CalculationRequest.objects.count() == 0


def test_the_ticked_box_saves_the_listed_change_and_asks_for_one_calculation(client_in, parcel):
    _upload(client_in, _ledger_text("-5"))
    CalculationRequest.objects.all().delete()
    value = _box_value(_upload(client_in, _ledger_text("-7")).content.decode())

    done = _upload(client_in, _ledger_text("-7"), accept_changes=value)

    assert _ledger_current(parcel) == [Decimal("-7")]
    assert done.context["results"]["comparison"].changes_saved == 1
    assert _accept_boxes(done.content.decode()) == []
    [request] = CalculationRequest.objects.all()
    assert request.months == ["2031-10"]


def test_a_tick_made_for_another_file_saves_nothing(client_in, parcel):
    _upload(client_in, _ledger_text("-5"))
    value = _box_value(_upload(client_in, _ledger_text("-7")).content.decode())

    _upload(client_in, _ledger_text("-9"), accept_changes=value)

    assert _ledger_current(parcel) == [Decimal("-5")]


def test_an_entry_changed_on_the_site_after_the_listing_is_not_overwritten(client_in, parcel):
    _upload(client_in, _ledger_text("-5"))
    value = _box_value(_upload(client_in, _ledger_text("-7")).content.decode())
    row = ParcelLedger.objects.current().get(parcel=parcel)
    corrections.correct(
        row, user=None, reason=f"{IMPORT_REASON_PREFIX}other.csv: -5 AF became -6 AF.",
        changes={"amount_acre_feet": Decimal("-6")},
    )

    done = _upload(client_in, _ledger_text("-7"), accept_changes=value)

    assert _ledger_current(parcel) == [Decimal("-6")]
    assert done.context["results"]["comparison"].tick_stale is True
    _box_value(done.content.decode())  # the new list, with a box to go on


def test_a_correction_that_is_not_a_delivery_asks_for_its_month_too(client_in, parcel):
    _upload(client_in, _ledger_text("-5", "csv_import"))
    value = _box_value(_upload(client_in, _ledger_text("-7", "csv_import")).content.decode())
    CalculationRequest.objects.all().delete()

    _upload(client_in, _ledger_text("-7", "csv_import"), accept_changes=value)

    [request] = CalculationRequest.objects.all()
    assert (request.trigger, request.months) == ("record_corrected", ["2031-10"])


def test_a_dry_run_offers_no_box(client_in, parcel):
    _upload(client_in, _ledger_text("-5"))
    html = _upload(client_in, _ledger_text("-7"), dry_run="on").content.decode()
    assert "-7 AF" in _cells(html)
    assert _accept_boxes(html) == []
    assert _ledger_current(parcel) == [Decimal("-5")]


def test_a_ledger_file_with_no_changes_shows_no_box(client_in, parcel):
    _upload(client_in, _ledger_text("-5"))
    html = _upload(client_in, _ledger_text("-5")).content.decode()
    assert _accept_boxes(html) == []


def test_the_ledger_page_lists_kept_finalized_unclear_and_missing(client_in, parcel):
    def on_file(day, amount):
        return ParcelLedger.objects.create(
            parcel=parcel, effective_date=day, transaction_date=day,
            amount_acre_feet=Decimal(amount), source_type="csv_import",
        )

    on_file(date(2031, 9, 30), "-2")
    voided = on_file(date(2031, 10, 31), "-3")
    corrections.void(voided, user=None, reason="Entered for the wrong use area")
    on_file(date(2031, 11, 30), "-4")
    on_file(date(2031, 12, 31), "-6")
    ReportingPeriod.objects.create(
        name="WY 2031", start_date=date(2030, 10, 1), end_date=date(2031, 9, 30),
        is_finalized=True,
    )
    text = (
        "parcel_number,effective_date,amount_acre_feet,source_type\n"
        "UA-1,2031-09-30,-12,csv_import\n"
        "UA-1,2031-10-31,-3,csv_import\n"
        "UA-1,2031-11-30,-8,csv_import\n"
        "UA-1,2031-11-30,-9,csv_import\n"
        "UA-1,2032-01-31,-1,csv_import\n"
    )

    cells = set(_cells(_upload(client_in, text).content.decode()))

    # finalized, kept, unclear (two rows), missing
    assert {"-2 AF", "-12 AF", "-3 AF", "-4 AF", "-8 AF", "-9 AF", "-6 AF"} <= cells
