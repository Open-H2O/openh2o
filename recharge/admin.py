# SPDX-License-Identifier: AGPL-3.0-or-later
"""Django admin registrations for the recharge app models."""
from django.contrib import admin

from .models import (
    FloodRechargeDiversion,
    FloodRechargeEstimate,
    FloodRechargeParcel,
    FloodRechargePoint,
    RechargeEvent,
    RechargeMeasurement,
    RechargeSite,
)


@admin.register(RechargeSite)
class RechargeSiteAdmin(admin.ModelAdmin):
    list_display = ["name", "site_type", "capacity_acre_feet", "status", "operator"]
    list_filter = ["site_type", "status"]
    search_fields = ["name", "operator"]

    def save_model(self, request, obj, form, change):
        """Save the site; its recorded recharge follows a changed zone, as on the site's page."""
        from django.db import transaction

        from accounting.services import move_site_recharge

        with transaction.atomic():
            super().save_model(request, obj, form, change)
            if change:
                move_site_recharge(obj)


@admin.register(RechargeEvent)
class RechargeEventAdmin(admin.ModelAdmin):
    list_display = ["recharge_site", "start_date", "end_date", "volume_acre_feet", "water_type"]
    list_filter = ["water_type"]
    raw_id_fields = ["recharge_site"]
    date_hierarchy = "start_date"


@admin.register(RechargeMeasurement)
class RechargeMeasurementAdmin(admin.ModelAdmin):
    list_display = ["recharge_site", "measurement_date", "measurement_type", "value", "unit"]
    list_filter = ["measurement_type"]
    raw_id_fields = ["recharge_site"]


class _NoDelete:
    """A flood record and its rows are voided or removed on the pages, never here."""

    def has_delete_permission(self, request, obj=None):
        return False


class FloodRechargePointInline(_NoDelete, admin.TabularInline):
    model = FloodRechargePoint
    extra = 0
    raw_id_fields = ["point_of_diversion"]


class FloodRechargeParcelInline(_NoDelete, admin.TabularInline):
    model = FloodRechargeParcel
    extra = 0
    raw_id_fields = ["parcel"]


class FloodRechargeEstimateInline(_NoDelete, admin.TabularInline):
    """Read only: an estimate is added and corrected on the record's page."""

    model = FloodRechargeEstimate
    extra = 0
    fields = ["as_of", "acre_feet", "note"]

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(FloodRechargeDiversion)
class FloodRechargeDiversionAdmin(_NoDelete, admin.ModelAdmin):
    list_display = ["diverter_name", "waterbody", "county", "started_at", "ended_at"]
    search_fields = ["diverter_name", "facility_name", "waterbody"]
    raw_id_fields = ["recharge_site"]
    exclude = ["voided_at", "voided_by", "void_reason", "replaces", "change_reason", "replaced_at"]
    inlines = [FloodRechargePointInline, FloodRechargeParcelInline, FloodRechargeEstimateInline]
