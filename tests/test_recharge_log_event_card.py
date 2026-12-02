# SPDX-License-Identifier: AGPL-3.0-or-later
"""The recharge site page: Water recharged and Event history share the right column beside
Site information, and the Log recharge event form is its own card below them.

Before this, Water recharged was stretched to the information card's height and its three
figures sat centred in a band of blank fill (about 630px of it at 1,730), because Event history
carried the log form and could not sit beside the information card without towering over it.
The form now answers in its own card: a refusal comes back to the form alone, a saved event
brings the table and the panel along out of band.
"""
import re
from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from recharge.models import RechargeEvent
from tests.factories import (
    RechargeEventFactory,
    RechargeSiteFactory,
    ReportingPeriodFactory,
    ZoneFactory,
)
from tests.test_recharge_screens_04 import viewer, writer  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db


def _site_with_an_event():
    ReportingPeriodFactory(name="Rc WY", start_date=date(2025, 10, 1), end_date=date(2026, 9, 30))
    site = RechargeSiteFactory(zone=ZoneFactory())
    RechargeEventFactory(
        recharge_site=site, start_date=date(2025, 11, 1), volume_acre_feet=Decimal("30.0000")
    )
    return site


def _block(html, element_id):
    """The opening tag of the element with this id, and everything up to the next card."""
    start = html.index(f'id="{element_id}"')
    return html[start:]


def test_the_panel_and_the_history_share_the_right_column(writer):  # noqa: F811
    site = _site_with_an_event()
    page = writer.get(reverse("recharge:detail", args=[site.pk])).content.decode()
    side = re.search(r'<div class="page-grid-account-stack">(.*?)<!-- /page-grid-account-stack -->', page, re.S)
    assert side, "the right column's stack is on the page"
    assert 'id="water-recharged"' in side.group(1)
    assert 'id="event-history"' in side.group(1)
    assert 'id="log-event"' not in side.group(1)


def test_the_log_form_is_its_own_card_after_the_history(writer):  # noqa: F811
    site = _site_with_an_event()
    page = writer.get(reverse("recharge:detail", args=[site.pk])).content.decode()
    history = page.index('id="event-history"')
    card = page.index('id="log-event"')
    assert history < card
    form = _block(page, "log-event")
    assert f'hx-post="{reverse("recharge:event_create", args=[site.pk])}"' in form
    assert 'hx-target="#log-event"' in form
    # The history no longer holds a form of its own.
    history_html = page[history:card]
    assert reverse("recharge:event_create", args=[site.pk]) not in history_html


def test_a_viewer_gets_no_log_card(viewer):  # noqa: F811
    site = _site_with_an_event()
    page = viewer.get(reverse("recharge:detail", args=[site.pk])).content.decode()
    assert 'id="log-event"' not in page


def test_a_refused_event_comes_back_to_the_form_alone(writer):  # noqa: F811
    site = _site_with_an_event()
    body = writer.post(
        reverse("recharge:event_create", args=[site.pk]), {"start_date": "", "volume_acre_feet": ""}
    ).content.decode()
    assert RechargeEvent.objects.filter(recharge_site=site).count() == 1
    assert "form-help text-furnace" in body
    assert 'hx-target="#log-event"' in body
    assert 'id="event-history"' not in body
    assert 'hx-swap-oob' not in body


def test_a_saved_event_clears_the_form_and_brings_the_table_and_the_panel(writer):  # noqa: F811
    site = _site_with_an_event()
    body = writer.post(
        reverse("recharge:event_create", args=[site.pk]),
        {"start_date": "2025-12-01", "volume_acre_feet": "12.5"},
    ).content.decode()
    assert RechargeEvent.objects.filter(recharge_site=site).count() == 2
    # The form, empty again, is the main swap.
    assert "<form" in body.split("hx-swap-oob")[0]
    assert 'value="12.5"' not in body
    # The table rides along into #event-history, with the sentence about what was saved.
    table = re.search(r'<div[^>]*hx-swap-oob="innerHTML:#event-history"[^>]*>', body)
    assert table
    assert "Event saved." in body
    assert "2 events" in body
    # And the panel, as before.
    panel = re.search(r'<div[^>]*id="water-recharged"[^>]*>', body)
    assert panel and 'hx-swap-oob="true"' in panel.group(0)
    assert re.search(r"budget-seg-value[^>]*>\s*42\.50", body)
