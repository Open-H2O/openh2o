# SPDX-License-Identifier: AGPL-3.0-or-later
"""Forms for the wells pages."""
import datetime as dt

from django import forms
from django.db import transaction
from django.db.models import BooleanField, ExpressionWrapper, F, Q
from django.utils import timezone

from accounting.locks import PeriodFinalized, refuse_if_finalized
from measurements import readings
from measurements.models import (
    NO_MEASUREMENT_REASONS,
    WATER_LEVEL_METHODS,
    MeterReading,
    Meter,
    WaterMeasurement,
)
from standards.models import ObservedProperty

#: The observed property every hand-entered depth to water carries (the seed
#: and the imported levels use it too).
DEPTH_PROPERTY_KEY = "groundwater_level_depth"


def off_well_sentence(link, day):
    """Why a reading of ``day`` would count for no well: the meter was not on it then."""
    dates = [
        f"{word} {when.isoformat()}"
        for word, when in (("installed", link.installed_date), ("removed", link.removed_date))
        if when
    ]
    return (
        f"{readings.not_on_well_sentence(link.meter.serial_number, day)} "
        f"It was {' and '.join(dates)}."
    )


class MeterReadingForm(forms.Form):
    """One reading of a well's current meter.

    The reading is saved on the meter's own table with the previous reading's
    value beside it, and its volume (the change from the previous reading for
    a totalizer, the reading itself for any other meter) stored with it, so
    the month's calculation reads the volume rather than working it out again.
    ``measurements.readings`` says what is refused and what is asked about: an
    odd reading is saved only when ``accept_odd`` carries the date and figure
    the question was about.
    """

    reading_date = forms.DateField(
        label="Date read",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    current_value = forms.DecimalField(
        label="Meter reading",
        max_digits=14,
        decimal_places=4,
        widget=forms.NumberInput(attrs={"class": "form-input", "step": "0.0001"}),
    )
    quality = forms.ChoiceField(
        label="Meter or estimate",
        required=False,
        initial="provisional",
        choices=[("provisional", "Read from the meter"), ("estimated", "Estimated")],
        widget=forms.RadioSelect,
    )
    notes = forms.CharField(
        label="Notes",
        required=False,
        widget=forms.Textarea(attrs={"class": "form-textarea", "rows": 2}),
    )
    accept_odd = forms.CharField(required=False)

    def __init__(self, *args, well=None, meter=None, exclude_pk=None, **kwargs):
        """``meter`` and ``exclude_pk`` are for a correction: it keeps the record's own meter,
        and the reading it replaces is not the previous one."""
        super().__init__(*args, **kwargs)
        self.well = well
        self.exclude_pk = exclude_pk
        #: Set when the reading is odd and not yet accepted: what the box carries.
        self.odd_key = ""
        self.odd_reason = ""
        if meter is not None:
            self.meter = meter
            return
        # A meter with a removed date may still be marked current: it comes last,
        # and of the others the newest installed comes first.
        link = (
            well.wellmeter_set.filter(is_current=True)
            .select_related("meter")
            .order_by(
                ExpressionWrapper(Q(removed_date__isnull=False), output_field=BooleanField()),
                F("installed_date").desc(nulls_last=True),
                "-pk",
            )
            .first()
            if well is not None
            else None
        )
        self.meter = link.meter if link else None

    def last_reading(self):
        """The meter's latest reading that counts, or None."""
        if self.meter is None:
            return None
        return MeterReading.objects.current().filter(meter=self.meter).order_by("-reading_date").first()

    def clean_quality(self):
        """A form that does not send the choice reads from the meter."""
        return self.cleaned_data.get("quality") or "provisional"

    def clean(self):
        cleaned = super().clean()
        if self.meter is None:
            raise forms.ValidationError("This well does not have an active meter.")
        # Held until the save, so a second click cannot read the file as it was.
        if not self.exclude_pk and transaction.get_connection().in_atomic_block:
            Meter.objects.select_for_update(no_key=True).filter(pk=self.meter.pk).first()
        when = cleaned.get("reading_date")
        value = cleaned.get("current_value")
        if when is None or value is None:
            return cleaned
        # A reading dated inside a finalized water year is refused beside the
        # date; a correction by an administrator is the way into one.
        try:
            refuse_if_finalized(when)
        except PeriodFinalized as exc:
            self.add_error("reading_date", str(exc))
            return cleaned
        if not self.exclude_pk:
            link = self.meter.wellmeter_set.filter(well=self.well).select_related("meter").first()
            if link and not link.counts_on(when):
                self.add_error("reading_date", off_well_sentence(link, when))
                return cleaned
        moment = timezone.make_aware(dt.datetime(when.year, when.month, when.day, 12, 0))
        earlier = MeterReading.objects.current().filter(meter=self.meter, reading_date__lt=moment)
        if self.exclude_pk:
            earlier = earlier.exclude(pk=self.exclude_pk)
        history = readings.History(self.meter.meter_type)
        previous_value = None
        for taken, current in earlier.order_by("reading_date").values_list("reading_date", "current_value"):
            history.add(timezone.localtime(taken).date(), current)
            previous_value = current
        self.moment = moment
        self.following = None
        if not self.exclude_pk and not self._fits_the_later_reading(when, value):
            return cleaned
        self.previous_value = previous_value
        # A correction is neither asked about nor refused for its date.
        judged = readings.judge(
            self.meter.unit, when, value, history,
            next_value=self.following.current_value if self.following else None,
            capacity_gpm=None if self.exclude_pk else self.well.capacity_gpm,
            today=when if self.exclude_pk else None,
            correcting=bool(self.exclude_pk),
        )
        if judged.refusal:
            field, sentence = judged.refusal
            self.add_error("reading_date" if field == "date" else "current_value", sentence)
            return cleaned
        self.volume = judged.volume
        if judged.odd and not self.exclude_pk:
            key = readings.box_key(when, value, judged.odd)
            if cleaned.get("accept_odd") != key:
                self.odd_key, self.odd_reason = key, judged.odd
                self.add_error("current_value", judged.odd)
        return cleaned

    def _fits_the_later_reading(self, when, value):
        """Whether a new reading can stand before the meter's next one; adds the error if not.

        A slip entered late takes its place between two readings, and the later
        one is figured again from it on save. A correction
        (``core/corrections.py``) does its own refiguring and skips this.
        """
        current = MeterReading.objects.current().filter(meter=self.meter)
        if current.filter(reading_date__date=when).exists():
            self.add_error(
                "reading_date", readings.ON_FILE_SENTENCE
            )
            return False
        self.following = current.filter(reading_date__gt=self.moment).order_by("reading_date").first()
        if self.following is None:
            return True
        next_day = timezone.localtime(self.following.reading_date).date()
        try:
            refuse_if_finalized(next_day)
        except PeriodFinalized as exc:
            self.add_error(
                "reading_date", readings.before_finalized_sentence(exc.period.name, next_day)
            )
            return False
        if self.meter.meter_type == "totalizer" and value > self.following.current_value:
            self.add_error(
                "current_value", readings.above_sentence(self.following.current_value)
            )
            return False
        return True

    @transaction.atomic
    def save(self, user=None):
        from core.corrections import refigure_next_reading

        data = self.cleaned_data
        reading = MeterReading.objects.create(
            meter=self.meter,
            reading_date=self.moment,
            previous_value=self.previous_value,
            current_value=data["current_value"],
            calculated_volume=self.volume,
            quality=data.get("quality") or "provisional",
            notes=data.get("notes", ""),
            read_by=user if getattr(user, "is_authenticated", False) else None,
        )
        refigure_next_reading(reading)
        return reading


class MeterReadingRowForm(forms.Form):
    """One meter's row on the Meter readings page. A blank reading is a row left out."""

    current_value = forms.DecimalField(required=False, max_digits=14, decimal_places=4)
    reading_date = forms.DateField(required=False)
    estimated = forms.BooleanField(required=False)
    accept_odd = forms.CharField(required=False)


def level_name(well):
    """The name a well's depth-to-water record carries: its registration ID, else its name."""
    return f"{well.well_registration_id or well.name} depth to water"


def level_moment(day):
    """Noon, in the site's time zone, on ``day``: when a level has a date and no time."""
    return timezone.make_aware(dt.datetime(day.year, day.month, day.day, 12, 0))


class WaterLevelForm(forms.Form):
    """One depth to water read by hand, or a visit where none could be read.

    A person gives a depth or ticks No measurement and picks the reason, never
    both and never neither. The script on the page hides the unused field; with
    scripts off both show, and this form refuses the pair.
    """

    level_date = forms.DateField(
        label="Date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-input"}),
    )
    method = forms.ChoiceField(
        label="Method",
        required=False,
        choices=[("", "Not stated")] + WATER_LEVEL_METHODS,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    depth_ft = forms.DecimalField(
        label="Depth to water (ft below land surface)",
        required=False,
        max_digits=14,
        decimal_places=4,
        widget=forms.NumberInput(attrs={"class": "form-input", "step": "0.01"}),
    )
    no_measurement = forms.BooleanField(label="No measurement", required=False)
    reason = forms.ChoiceField(
        label="Reason",
        required=False,
        choices=[("", "")] + NO_MEASUREMENT_REASONS,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    notes = forms.CharField(
        label="Notes",
        required=False,
        widget=forms.Textarea(
            attrs={"class": "form-textarea", "rows": 2, "id": "id_level_notes"}
        ),
    )

    def clean(self):
        cleaned = super().clean()
        if "depth_ft" in self.errors or "reason" in self.errors:
            return cleaned
        depth = cleaned.get("depth_ft")
        unmeasured = cleaned.get("no_measurement")
        if depth is None and not unmeasured:
            raise forms.ValidationError("Enter a depth to water or check No measurement.")
        if depth is not None and unmeasured:
            raise forms.ValidationError(
                "Enter a depth to water or check No measurement, not both."
            )
        if unmeasured and not cleaned.get("reason"):
            raise forms.ValidationError("Choose a reason, or uncheck No measurement.")
        # A level dated inside a finalized water year is refused beside the date.
        try:
            refuse_if_finalized(cleaned.get("level_date"))
        except PeriodFinalized as exc:
            self.add_error("level_date", str(exc))
        return cleaned

    def save(self, well, user=None):
        data = self.cleaned_data
        unmeasured = data["no_measurement"]
        return WaterMeasurement.objects.create(
            name=level_name(well),
            measurement_type="groundwater_level",
            observed_property=ObservedProperty.objects.filter(key=DEPTH_PROPERTY_KEY).first(),
            value=None if unmeasured else data["depth_ft"],
            unit="ft",
            measurement_date=level_moment(data["level_date"]),
            well=well,
            source="manual",
            recorded_by=user if getattr(user, "is_authenticated", False) else None,
            notes=data.get("notes", ""),
            method=data.get("method", ""),
            no_measurement_reason=data["reason"] if unmeasured else "",
        )
