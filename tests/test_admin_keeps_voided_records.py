# SPDX-License-Identifier: AGPL-3.0-or-later
"""The administration site never deletes a record the pages only void.

A record a person entered or imported (any CorrectableRecord) is voided or
corrected on the site's pages and stays, struck through. The administration
site at /admin/ keeps the same promise: it refuses to delete such a record,
and it refuses to delete any other object whose delete would take one with
it through an on_delete=CASCADE foreign key. Django's own delete page checks
permission only for related objects whose model has an admin, so without the
refusal a meter's delete would remove its readings silently.

The model lists come from the live admin registry and each model's _meta, so
a new correctable model or a new admin is covered without editing this file.
"""
from datetime import date
from decimal import Decimal

import pytest
from django.apps import apps
from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import models
from django.db.models.deletion import Collector
from django.test import Client, RequestFactory
from django.urls import reverse

from core import modules as mod
from core.corrections import CorrectableRecord

User = get_user_model()


def _correctable(model):
    return issubclass(model, CorrectableRecord)


def _cascade_reaches(model, seen=()):
    """The correctable models a delete of ``model`` removes rows of, read from
    _meta: every reverse relation whose foreign key says on_delete=CASCADE,
    followed until it meets a correctable model."""
    found = set()
    for rel in model._meta.related_objects:
        if rel.many_to_many or rel.on_delete is not models.CASCADE:
            continue
        child = rel.related_model
        if _correctable(child):
            found.add(child)
        elif child not in seen:
            found |= _cascade_reaches(child, seen + (model,))
    return found


def _superuser():
    return User.objects.create_superuser(
        username="host-keeps@example.com", email="host-keeps@example.com", password="x"
    )


def _request(user):
    request = RequestFactory().get("/admin/")
    request.user = user
    return request


# -- Every admin is covered ------------------------------------------------------


def test_every_registered_admin_carries_the_refusal():
    """One rule for the whole administration site: each registered admin is
    built with it, so a new admin.register cannot leave it out."""
    from core.admin_keeps_records import KeepsRecordsAdmin

    missing = sorted(
        model._meta.label
        for model, model_admin in admin.site._registry.items()
        if not isinstance(model_admin, KeepsRecordsAdmin)
    )
    assert missing == []


@pytest.mark.django_db
def test_a_correctable_record_cannot_be_deleted_through_its_own_admin():
    request = _request(_superuser())
    registered = [m for m in admin.site._registry if _correctable(m)]
    # not wording: the registry must hold correctable admins for the check to mean anything.
    assert registered, "no correctable model has an admin"
    allowed = sorted(
        model._meta.label
        for model in registered
        if admin.site._registry[model].has_delete_permission(request, model())
    )
    assert allowed == []


def test_every_parent_whose_delete_reaches_a_correctable_record_is_known_to_the_rule():
    """For every registered model whose delete would cascade into correctable
    rows, the rule names the same correctable models this file finds in _meta."""
    from core.admin_keeps_records import correctable_models_reached

    differ = {}
    for model in admin.site._registry:
        if _correctable(model):
            continue
        expected = _cascade_reaches(model)
        got = set(correctable_models_reached(model))
        if expected != got:
            differ[model._meta.label] = (
                sorted(m._meta.label for m in expected),
                sorted(m._meta.label for m in got),
            )
    assert differ == {}


# -- A parent with correctable rows, deleted through the real admin pages --------


def _meter_with_reading():
    from measurements.models import Meter, MeterReading

    meter = Meter.objects.create(serial_number="KEEP-1")
    MeterReading.objects.create(meter=meter, reading_date=date(2024, 3, 1), current_value=Decimal("12.5"))
    return meter, MeterReading


def _water_system_with_production():
    from drinking.models import SystemProduction
    from tests.factories import WaterSystemFactory

    system = WaterSystemFactory()
    SystemProduction.objects.create(
        system=system,
        year=2024,
        type_code="P",
        volume_as_reported=Decimal("1"),
        unit_as_reported="MG",
        volume_gallons=Decimal("1000000"),
        volume_acre_feet=Decimal("3.0689"),
        provenance="entered",
    )
    return system, SystemProduction


def _point_of_diversion_with_record():
    from surface.models import DiversionRecord
    from tests.factories import DiversionRecordFactory

    return DiversionRecordFactory().point_of_diversion, DiversionRecord


def _sample_event_with_result():
    from drinking.models import SampleResult
    from tests.factories import SampleResultFactory

    return SampleResultFactory().event, SampleResult


def _recharge_site_with_event():
    from recharge.models import RechargeEvent
    from tests.factories import RechargeEventFactory

    return RechargeEventFactory().recharge_site, RechargeEvent


def _station_with_typed_reading():
    from datasync.models import TypedReading
    from tests.factories import MonitoredStationFactory

    station = MonitoredStationFactory()
    TypedReading.objects.create(
        station=station, parameter_code="20", observation_date=date(2024, 3, 1), value=Decimal("4.2")
    )
    return station, TypedReading


def _data_source_with_typed_reading():
    station, kind = _station_with_typed_reading()
    return station.data_source, kind


def _parcel_with_fallow_period():
    from parcels.models import FallowPeriod
    from tests.factories import ParcelFactory

    parcel = ParcelFactory()
    FallowPeriod.objects.create(parcel=parcel)
    return parcel, FallowPeriod


PARENTS = [
    pytest.param(_meter_with_reading, "measurements", id="meter-reading"),
    pytest.param(_water_system_with_production, "drinking", id="water-system-production"),
    pytest.param(_point_of_diversion_with_record, "surface", id="point-of-diversion-record"),
    pytest.param(_sample_event_with_result, "drinking", id="sample-event-result"),
    pytest.param(_recharge_site_with_event, "recharge", id="recharge-site-event"),
    pytest.param(_station_with_typed_reading, "datasync", id="station-typed-reading"),
    pytest.param(_data_source_with_typed_reading, "datasync", id="data-source-typed-reading"),
    pytest.param(_parcel_with_fallow_period, "parcels", id="parcel-fallow-period"),
]


def _admin_url(obj, view, *args):
    meta = obj._meta
    return reverse(f"admin:{meta.app_label}_{meta.model_name}_{view}", args=args)


def _rows_the_delete_would_take(parent):
    collector = Collector(using="default")
    collector.collect([parent])
    taken = {model for model, rows in collector.data.items() if rows}
    taken |= {qs.model for qs in collector.fast_deletes if qs.exists()}
    return taken


@pytest.mark.django_db
@pytest.mark.parametrize("build, module", PARENTS)
def test_the_delete_page_refuses_a_parent_whose_delete_takes_a_record(build, module):
    if not mod.is_enabled(module):
        pytest.skip(f"{module} is not on")
    parent, kind = build()
    # The cascade really reaches the record, read by Django's own collector.
    assert kind in _rows_the_delete_would_take(parent)
    client = Client()
    client.force_login(_superuser())

    client.post(_admin_url(parent, "delete", parent.pk), {"post": "yes"})
    assert type(parent).objects.filter(pk=parent.pk).exists()
    assert kind.objects.count() == 1


@pytest.mark.django_db
@pytest.mark.parametrize("build, module", PARENTS)
def test_delete_selected_refuses_a_parent_whose_delete_takes_a_record(build, module):
    if not mod.is_enabled(module):
        pytest.skip(f"{module} is not on")
    parent, kind = build()
    client = Client()
    client.force_login(_superuser())

    client.post(
        _admin_url(parent, "changelist"),
        {"action": "delete_selected", "_selected_action": [parent.pk], "post": "yes"},
    )
    assert type(parent).objects.filter(pk=parent.pk).exists()
    assert kind.objects.count() == 1


@pytest.mark.django_db
def test_delete_selected_refuses_the_records_themselves():
    if not mod.is_enabled("measurements"):
        pytest.skip("measurements is not on")
    meter, kind = _meter_with_reading()
    reading = kind.objects.get()
    client = Client()
    client.force_login(_superuser())

    client.post(
        _admin_url(reading, "changelist"),
        {"action": "delete_selected", "_selected_action": [reading.pk], "post": "yes"},
    )
    client.post(_admin_url(reading, "delete", reading.pk), {"post": "yes"})
    assert kind.objects.filter(pk=reading.pk).exists()


@pytest.mark.django_db
def test_a_meter_with_no_readings_still_deletes():
    from measurements.models import Meter

    meter = Meter.objects.create(serial_number="EMPTY-1")
    client = Client()
    client.force_login(_superuser())

    response = client.post(_admin_url(meter, "delete", meter.pk), {"post": "yes"})
    assert response.status_code == 302
    assert not Meter.objects.filter(pk=meter.pk).exists()


@pytest.mark.django_db
def test_an_inline_never_offers_to_delete_a_record():
    """An inline formset deletes its rows without asking each row, so an inline
    whose rows are correctable, or whose delete reaches one, has no delete box."""
    from core.admin_keeps_records import correctable_models_reached

    request = _request(_superuser())
    offered = []
    for model, model_admin in admin.site._registry.items():
        for inline in model_admin.get_inline_instances(request, None):
            if (_correctable(inline.model) or correctable_models_reached(inline.model)) and inline.can_delete:
                offered.append(f"{model._meta.label}: {inline.model._meta.label}")
    assert offered == []


def test_every_correctable_model_is_seen():
    """The rule reads CorrectableRecord from the app registry, so a model added
    later is in it; this names the ones there today so a lost import shows."""
    labels = {m._meta.label for m in apps.get_models() if _correctable(m)}
    # not wording: model labels, read by no person.
    assert {"measurements.MeterReading", "parcels.Parcel"} <= labels
