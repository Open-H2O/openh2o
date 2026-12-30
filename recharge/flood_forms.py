# SPDX-License-Identifier: AGPL-3.0-or-later
"""Forms of the flood recharge record and its rows."""
from django import forms
from django.utils import timezone

from core.reasons import ReasonField
from parcels.models import Parcel
from recharge.models import (
    FloodRechargeDiversion,
    FloodRechargeEstimate,
    FloodRechargeFile,
    FloodRechargeParcel,
    FloodRechargePoint,
)
from surface.models import PointOfDiversion

#: The words beside the Reason box of an edit.
REASON_LABEL = "Reason for change"
REASON_HELP = "Change history keeps this reason with the edit."

#: Django's own words for a box left empty, as every other form prints them.
_REQUIRED = forms.Field.default_error_messages["required"]

#: An APN is named once on a record.
APN_TAKEN = "This APN is already on this record."


def _reason():
    return ReasonField(label=REASON_LABEL, help_text=REASON_HELP)


def _moment():
    return forms.DateTimeInput(
        attrs={"class": "form-input", "type": "datetime-local"}, format="%Y-%m-%dT%H:%M"
    )


def _text():
    return forms.TextInput(attrs={"class": "form-input"})


class FloodRecordForm(forms.ModelForm):
    class Meta:
        model = FloodRechargeDiversion
        fields = [
            "diverter_name", "facility_name", "waterbody", "county",
            "started_at", "ended_at",
            "notice_agency", "flood_threshold", "notice_method", "notice_link",
            "max_inundated_acres", "no_applicable_gsa", "gsas", "recharge_site", "notes",
        ]
        widgets = {
            "diverter_name": _text(),
            "facility_name": _text(),
            "waterbody": _text(),
            "county": _text(),
            "started_at": _moment(),
            "ended_at": _moment(),
            "notice_agency": _text(),
            "flood_threshold": _text(),
            "notice_method": _text(),
            "notice_link": forms.URLInput(attrs={"class": "form-input"}),
            "max_inundated_acres": forms.NumberInput(attrs={"class": "form-input", "step": "0.01"}),
            "gsas": forms.Textarea(attrs={"class": "form-textarea", "rows": 2}),
            "recharge_site": forms.Select(attrs={"class": "form-select"}),
            "notes": forms.Textarea(attrs={"class": "form-textarea", "rows": 3}),
        }

    def clean(self):
        cleaned = super().clean()
        # A record that says no GSA applies names none.
        if cleaned.get("no_applicable_gsa"):
            cleaned["gsas"] = ""
        return cleaned


class FloodRecordEditForm(FloodRecordForm):
    reason = _reason()


class SentForm(forms.Form):
    """The date and time one report was sent to one recipient.

    Setting it the first time asks nothing. Changing or clearing a time already
    set asks why.
    """

    sent_at = forms.DateTimeField(label="Date and time sent", required=False, widget=_moment())
    reason = forms.CharField(required=False)

    def __init__(self, *args, stored=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.stored = stored

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("sent_at") and cleaned["sent_at"] > timezone.now():
            self.add_error("sent_at", "This time is later than now.")
        if self.errors:
            return cleaned
        if self.stored is None:
            if cleaned.get("sent_at") is None:
                self.add_error("sent_at", "Enter the date and time sent.")
            cleaned["reason"] = ""
        else:
            try:
                cleaned["reason"] = _reason().clean(cleaned.get("reason", "").strip())
            except forms.ValidationError as error:
                self.add_error("reason", error)
        return cleaned


class FloodPointForm(forms.ModelForm):
    """A point by its coordinates; a point of diversion on file fills the blank ones."""

    latitude = forms.FloatField(
        label="Latitude", required=False, min_value=-90, max_value=90,
        widget=forms.TextInput(attrs={"class": "form-input", "inputmode": "decimal"}),
    )
    longitude = forms.FloatField(
        label="Longitude", required=False, min_value=-180, max_value=180,
        widget=forms.TextInput(attrs={"class": "form-input", "inputmode": "decimal"}),
    )
    name = forms.CharField(label="Name", max_length=200, required=False, widget=_text())

    class Meta:
        model = FloodRechargePoint
        fields = ["point_of_diversion", "name"]
        widgets = {"point_of_diversion": forms.Select(attrs={"class": "form-select"})}

    field_order = ["point_of_diversion", "name", "latitude", "longitude"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["point_of_diversion"].queryset = PointOfDiversion.objects.order_by("name")
        location = self.instance.location
        if location:
            self.initial.setdefault("latitude", location.y)
            self.initial.setdefault("longitude", location.x)

    def clean(self):
        cleaned = super().clean()
        pod = cleaned.get("point_of_diversion")
        latitude, longitude = cleaned.get("latitude"), cleaned.get("longitude")
        if pod is not None:
            cleaned["name"] = cleaned.get("name") or pod.name
            if latitude is None and longitude is None and not self.has_error("latitude") \
                    and not self.has_error("longitude"):
                latitude, longitude = pod.location.y, pod.location.x
        if not cleaned.get("name"):
            self.add_error("name", _REQUIRED)
        for field, value in (("latitude", latitude), ("longitude", longitude)):
            if value is None and not self.has_error(field):
                self.add_error(field, _REQUIRED)
        if latitude is not None and longitude is not None:
            from django.contrib.gis.geos import Point

            self.instance.location = Point(longitude, latitude, srid=4326)
        return cleaned

    def _get_validation_exclusions(self):
        # A location the coordinates could not make is already said beside them.
        exclude = super()._get_validation_exclusions()
        if self.errors:
            exclude.add("location")
        return exclude


class FloodPointEditForm(FloodPointForm):
    reason = _reason()


class _ParcelChoice(forms.ModelChoiceField):
    def label_from_instance(self, parcel):
        if parcel.area_acres is None:
            return parcel.parcel_number
        return f"{parcel.parcel_number} ({parcel.area_acres:,.2f} acres)"


class FloodParcelForm(forms.ModelForm):
    """An APN as written; choosing a parcel on file fills a blank one."""

    apn = forms.CharField(
        label="APN", max_length=50, required=False, widget=_text(),
        help_text=FloodRechargeParcel._meta.get_field("apn").help_text,
    )
    parcel = _ParcelChoice(
        label=FloodRechargeParcel._meta.get_field("parcel").verbose_name,
        help_text=FloodRechargeParcel._meta.get_field("parcel").help_text,
        queryset=Parcel.objects.none(), required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )

    class Meta:
        model = FloodRechargeParcel
        fields = ["apn", "parcel"]

    def __init__(self, *args, record, **kwargs):
        super().__init__(*args, **kwargs)
        self.record = record
        self.fields["parcel"].queryset = Parcel.objects.current().order_by("parcel_number")

    def clean(self):
        cleaned = super().clean()
        parcel = cleaned.get("parcel")
        apn = (cleaned.get("apn") or "").strip() or (parcel.parcel_number if parcel else "")
        cleaned["apn"] = apn
        if not apn:
            self.add_error("apn", _REQUIRED)
        elif self.record.parcels.filter(apn=apn).exclude(pk=self.instance.pk).exists():
            self.add_error("apn", APN_TAKEN)
        return cleaned


class FloodParcelEditForm(FloodParcelForm):
    reason = _reason()


class FloodEstimateForm(forms.ModelForm):
    class Meta:
        model = FloodRechargeEstimate
        fields = ["as_of", "acre_feet", "note"]
        widgets = {
            "as_of": forms.DateInput(attrs={"class": "form-input", "type": "date"}),
            "acre_feet": forms.NumberInput(attrs={"class": "form-input", "step": "0.0001"}),
            "note": _text(),
        }


#: The largest file taken, and the two refusals.
FILE_LIMIT = 10 * 1024 * 1024
WRONG_TYPE = (
    "OpenH2O takes PDF, JPEG and PNG files only. Save this file as one of those types and try again."
)
TOO_LARGE = "This file is larger than 10 MB. OpenH2O takes files up to 10 MB."

#: The first bytes of each type taken. The name and the browser's type are not read.
_SIGNATURES = (
    (b"%PDF-", "application/pdf"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
)


class FloodFileForm(forms.Form):
    """One map or notice. A good file leaves its type, decided by its bytes, in ``content_type``."""

    kind = forms.ChoiceField(choices=FloodRechargeFile.KIND_CHOICES)
    file = forms.FileField(
        label="File", allow_empty_file=True, error_messages={"required": "Choose a file."}
    )

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > FILE_LIMIT:
            raise forms.ValidationError(TOO_LARGE)
        upload.seek(0)
        head = upload.read(8)
        upload.seek(0)
        found = next((kind for start, kind in _SIGNATURES if head.startswith(start)), None)
        if found is None:
            raise forms.ValidationError(WRONG_TYPE)
        self.content_type = found
        return upload


class ReasonForm(forms.Form):
    reason = _reason()
