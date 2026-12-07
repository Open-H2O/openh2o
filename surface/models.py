# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Surface models.

The surface-water supply domain. WaterRight (and WaterRightType) carry the
diversion entitlement and its CalWATRS PIN; PointOfDiversion is where that water
is taken from a stream, with PointOfDiversionParcel linking a diversion to the
parcels it serves. DiversionRecord logs each diversion event, including the
returned_af that distinguishes diverted from actually consumed water.
MeasuringDevice is the
23 CCR 934(b)(3) device registry, linked to a point of
diversion through PointOfDiversionDevice the way wells.WellMeter links a meter
to a well. The irrigation-method table and each use area's method live in
``parcels``, so a deployment without canals
records them too.
"""
from datetime import date
from decimal import Decimal

from django.contrib.gis.db import models
from django.core.exceptions import ValidationError
from django.urls import reverse

from accounting.locks import finalized_period_lock
from core.corrections import CorrectableRecord
from core.history import track_changes


class WaterRightType(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


@track_changes()
class WaterRight(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("inactive", "Inactive"),
        ("revoked", "Revoked"),
    ]

    right_id = models.CharField(verbose_name="Right ID", max_length=50, unique=True)
    right_type = models.ForeignKey(WaterRightType, on_delete=models.PROTECT)
    holder_name = models.CharField(max_length=200)
    priority_date = models.DateField(null=True, blank=True)
    face_value_acre_feet = models.DecimalField(
        "face value", max_digits=12, decimal_places=4, null=True, blank=True
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    source_name = models.CharField(max_length=200, blank=True)
    calwatrs_pin = models.CharField(
        "CalWATRS PIN",
        max_length=50,
        blank=True,
        help_text="CalWATRS PIN mailed by SWRCB for this water right. The state "
        "issues one PIN per right.",
    )
    state_status = models.CharField(
        max_length=50,
        blank=True,
        help_text="The right's status in the state's records, apart from OpenH2O's own "
        "Status. Import water rights fills this from California's eWRIMS "
        "column WATER_RIGHT_STATUS.",
    )
    permit_number = models.CharField(
        max_length=50,
        blank=True,
        help_text="The right's permit number. Import water rights fills this from "
        "California's eWRIMS column PERMIT_ID.",
    )
    license_number = models.CharField(
        max_length=50,
        blank=True,
        help_text="The right's license number. Import water rights fills this from "
        "California's eWRIMS column LICENSE_ID.",
    )
    purpose_of_use = models.CharField(
        max_length=100,
        blank=True,
        help_text="The right's purpose of use. Import water rights fills this from "
        "California's eWRIMS column USE_CODE.",
    )
    net_acreage = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="The right's net acreage, in acres. Import water rights fills this "
        "from California's eWRIMS column USE_NET_ACREAGE.",
    )
    max_rate_cfs = models.DecimalField(
        "Max rate",
        max_digits=10,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="Maximum direct diversion rate, in cubic feet per second. Import "
        "water rights fills this from California's eWRIMS column MAX_DD_APPL.",
    )
    direct_season_start_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Month the direct diversion season starts. Import water rights fills "
        "this from California's eWRIMS list.",
    )
    direct_season_start_day = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Day the direct diversion season starts. Import water rights fills "
        "this from California's eWRIMS list.",
    )
    direct_season_end_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Month the direct diversion season ends. Import water rights fills "
        "this from California's eWRIMS list.",
    )
    direct_season_end_day = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Day the direct diversion season ends. Import water rights fills this "
        "from California's eWRIMS list.",
    )
    storage_season_start_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Month the storage season starts. Import water rights fills this from "
        "California's eWRIMS list.",
    )
    storage_season_start_day = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Day the storage season starts. Import water rights fills this from "
        "California's eWRIMS list.",
    )
    storage_season_end_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Month the storage season ends. Import water rights fills this from "
        "California's eWRIMS list.",
    )
    storage_season_end_day = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Day the storage season ends. Import water rights fills this from "
        "California's eWRIMS list.",
    )
    watershed = models.CharField(
        max_length=200,
        blank=True,
        help_text="The right's watershed. Import water rights fills this from "
        "California's eWRIMS column WATERSHED.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.right_id

    def get_absolute_url(self):
        """The record's own page (the /id/ address 303s here)."""
        return reverse("surface:detail", args=[self.pk])

    def direct_season_display(self):
        """'Mar 1 to Oct 31 (direct diversion)', or '' with any part missing."""
        return _season_display(
            self.direct_season_start_month, self.direct_season_start_day,
            self.direct_season_end_month, self.direct_season_end_day,
            "direct diversion",
        )

    def storage_season_display(self):
        """'Nov 1 to Feb 28 (storage)', or '' with any part missing."""
        return _season_display(
            self.storage_season_start_month, self.storage_season_start_day,
            self.storage_season_end_month, self.storage_season_end_day,
            "storage",
        )


_MONTH_ABBR = [
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def _season_display(start_month, start_day, end_month, end_day, label):
    if not (start_month and start_day and end_month and end_day):
        return ""
    return (
        f"{_MONTH_ABBR[start_month]} {start_day} to "
        f"{_MONTH_ABBR[end_month]} {end_day} ({label})"
    )


@track_changes()
class WaterRightParcel(models.Model):
    water_right = models.ForeignKey(
        WaterRight, on_delete=models.CASCADE, related_name="water_right_parcels"
    )
    parcel = models.ForeignKey(
        "parcels.Parcel", on_delete=models.CASCADE, related_name="water_right_parcels"
    )
    notes = models.TextField(blank=True)

    class Meta:
        unique_together = [("water_right", "parcel")]

    def __str__(self):
        return f"{self.water_right} → {self.parcel}"


# Default seepage share by the canal's lining (the lining choice rests on these
# three figures). Unlined 25
# percent: the middle of FAO Irrigation and Drainage Paper 61, Table 10 (from
# USBR 1978), unlined canals 20 to 30 percent of canal flow. Lined 5 percent:
# two irrigation districts whose canals are about 90 percent lined report
# channel seepage of 4.2 and 6.4 percent of supply in their published water
# management plans (FAO's 15 to 20 percent for lined canals is not used). Pipe
# 0: FAO Paper 61, Table 10, "Pipelines 0".
#
# Evaporation stays 1 percent for an open canal (published water management
# plans report 0.3 to 1 percent of the diversion) and is 0 for a pipe. Spill is not tied to
# lining by any source read, so the lining never sets it.
#
# The sources are listed in seed_merced_pod_lining.py. Screens and notes name
# no district.
UNLINED_DEFAULT_SEEPAGE = Decimal("0.2500")
LINED_DEFAULT_SEEPAGE = Decimal("0.0500")
PIPE_DEFAULT_SEEPAGE = Decimal("0")
OPEN_CANAL_DEFAULT_EVAPORATION = Decimal("0.0100")
PIPE_DEFAULT_EVAPORATION = Decimal("0")

_DEFAULT_SEEPAGE_BY_LINING = {
    "unlined": UNLINED_DEFAULT_SEEPAGE,
    "lined": LINED_DEFAULT_SEEPAGE,
    "pipe": PIPE_DEFAULT_SEEPAGE,
}


_DEFAULT_EVAPORATION_BY_LINING = {
    "unlined": OPEN_CANAL_DEFAULT_EVAPORATION,
    "lined": OPEN_CANAL_DEFAULT_EVAPORATION,
    "pipe": PIPE_DEFAULT_EVAPORATION,
}


def default_seepage_fraction(lining):
    """The platform's default seepage share for a lining; None when not stated."""
    return _DEFAULT_SEEPAGE_BY_LINING.get(lining)


def default_evaporation_fraction(lining):
    """The platform's default evaporation share for a lining; None when not stated."""
    return _DEFAULT_EVAPORATION_BY_LINING.get(lining)


@track_changes()
class PointOfDiversion(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("inactive", "Inactive"),
    ]

    water_right = models.ForeignKey(WaterRight, on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=200)
    location = models.PointField(srid=4326)
    # One hop.
    rediverted_from = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="rediversions",
        help_text="The upstream point whose return flow this point takes again.",
    )
    stream_name = models.CharField(max_length=200, blank=True)
    # For provenance; stream_name stays a separate, human-readable label.
    source_flowline = models.ForeignKey(
        "geography.Flowline",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="diversions",
        help_text="The waterway this point is on, from the USGS 3D Hydrography "
        "Program flowlines (natural channels and canals). It is kept apart from the "
        "Stream name beside it, so the two need not match.",
    )
    max_rate_cfs = models.DecimalField(
        "Max rate", max_digits=10, decimal_places=4, null=True, blank=True
    )
    # Where the water goes from the point. A canal point's month loses its
    # evaporation, seepage and spill shares before anything is divided; a point
    # that takes water straight to use (a pump or a pipe with no canal) has no
    # canal-loss step and no canal-losses card. Every point starts as a canal
    # point, so no figure moves until an operator changes a point.
    KIND_CHOICES = [
        ("canal", "Into a canal or ditch"),
        ("no_canal", "Straight to use, no canal"),
    ]
    kind = models.CharField(
        "Conveyance",
        max_length=10,
        choices=KIND_CHOICES,
        default="canal",
        help_text="Into a canal or ditch: each month, OpenH2O subtracts the canal "
        "losses below before dividing the water. Straight to use, no canal: "
        "OpenH2O does not subtract canal losses, and the shares below are not used.",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    notes = models.TextField(blank=True)

    # --- Canal losses: three shares of the water diverted
    # that never reach a field, each with the band the district states.
    # Defaults are the design-implications document's own (2026-09-18,
    # convention 4): 0.01 for evaporation (about 1 percent, near-universal),
    # 0 for seepage and spill (not stated, rather than guessing a district's
    # figure). Nothing here computes with them; the canal-loss step in
    # surface/services.py does.
    LOSS_BASIS_CHOICES = [
        ("measured", "Measured"),
        ("district_estimate", "Estimated"),
        ("default", "Platform default"),
    ]
    LINING_CHOICES = [
        ("unlined", "Unlined"),
        ("lined", "Lined"),
        ("pipe", "Pipe"),
    ]
    DIVISION_METHOD_CHOICES = [
        ("shares", "By the shares entered, or by acreage"),
        ("crop_need", "By crop ET"),
    ]

    evaporation_fraction = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal("0.0100"),
        help_text="Share of the net diversion for direct use lost to evaporation off the "
        "canal. The platform's default is 1 percent for an open canal and 0 "
        "for a pipe. A share marked as measured or estimated replaces this "
        "default.",
    )
    seepage_fraction = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal("0"),
        help_text="Share of the net diversion for direct use lost to canal seepage. When "
        "the basis is Platform default and the lining is stated, OpenH2O sets "
        "this share to the default for that lining when you save.",
    )
    spill_fraction = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal("0"),
        help_text="Share of the net diversion for direct use that spills out of the canal.",
    )
    evaporation_band_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="The uncertainty stated with this figure, left blank when "
        "none is stated. OpenH2O never calculates it.",
    )
    seepage_band_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="The uncertainty stated with this figure, left blank when "
        "none is stated. OpenH2O never calculates it.",
    )
    spill_band_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="The uncertainty stated with this figure, left blank when "
        "none is stated. OpenH2O never calculates it.",
    )
    loss_basis = models.CharField(
        max_length=20,
        choices=LOSS_BASIS_CHOICES,
        default="default",
        help_text="How the three shares below were set: measured on this "
        "canal, estimated for this canal, or the platform's default.",
    )
    # Blank means not stated, so a point nobody has described keeps
    # the seepage it holds. While loss_basis is "default", save() sets the
    # seepage share from this (default_seepage_fraction); a measured or
    # district figure is never overwritten.
    lining = models.CharField(
        max_length=10,
        choices=LINING_CHOICES,
        null=True,
        blank=True,
        help_text="Whether the canal is unlined, lined or pipe. While the "
        "shares are the platform's default, this sets the seepage share.",
    )
    spill_device = models.ForeignKey(
        "MeasuringDevice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="spill_points",
    )
    owner_account = models.ForeignKey(
        "accounting.WaterAccount",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="owned_points",
        help_text="When Delivery Settings credit seepage to the owner only, "
        "this water account is credited with it. Leave it blank if "
        "no account is credited.",
    )
    division_method = models.CharField(
        max_length=10,
        choices=DIVISION_METHOD_CHOICES,
        default="shares",
        help_text="By the shares entered, or by acreage: the water left after canal "
        "losses and the use areas' own delivery records are taken out is "
        "divided by each use area's share, or by its acreage where no share "
        "is entered, and a fallow use area takes none. By crop ET: the water "
        "is divided in proportion to each use area's ETAW for the month, up "
        "to its ETAW divided by its irrigation efficiency, and any water left "
        "is recorded against the point of diversion as not divided. By crop "
        "ET falls back to shares or acreage in a month when the use areas' "
        "ETAW totals zero, or while any use area waits for OpenET.",
    )

    # --- The crosswalk layer: a local alias,
    # so a bulk import can resolve a headgate by its local name rather than
    # only this platform's own name.
    local_name = models.CharField(
        max_length=200,
        blank=True,
        help_text="A local name for this point, such as Turnout 14.",
    )

    def clean(self):
        """Reject canal losses that claim the whole diverted or more.

        Model.save() never calls this (the form is the entry boundary and
        carries the same check as a readable field error), but a guard
        belongs on the model too -- any future caller that builds a POD
        outside the form gets the same protection. The check runs on the
        seepage the lining sets, since that is what save() will store.
        """
        super().clean()
        self.apply_lining_default()
        fractions = [
            f
            for f in (
                self.evaporation_fraction,
                self.seepage_fraction,
                self.spill_fraction,
            )
            if f is not None
        ]
        if fractions and sum(fractions) >= 1:
            raise ValidationError(
                "The evaporation, seepage and spill shares must add up to "
                "less than 1."
            )

    def apply_lining_default(self):
        """Set the seepage and evaporation shares from the lining while the

        basis is the default. A measured or district-estimate basis, or a
        lining not stated, leaves both shares as entered.
        """
        if self.loss_basis != "default" or not self.lining:
            return
        self.seepage_fraction = default_seepage_fraction(self.lining)
        self.evaporation_fraction = default_evaporation_fraction(self.lining)

    def save(self, *args, **kwargs):
        self.apply_lining_default()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and {"lining", "loss_basis"} & set(update_fields):
            kwargs["update_fields"] = set(update_fields) | {
                "seepage_fraction",
                "evaporation_fraction",
            }
        super().save(*args, **kwargs)

    # The notes under each loss on the point's page. Each names where a default figure
    # comes from, and is empty unless the basis is the platform's default.
    _SEEPAGE_DEFAULT_NOTES = {
        "unlined": "Default for an unlined canal. FAO Irrigation and Drainage "
        "Paper 61 gives unlined canals 20 to 30 percent seepage, and OpenH2O "
        "uses the middle of that range.",
        "lined": "Default for a lined canal. Two irrigation districts whose "
        "canals are about 90 percent lined report canal seepage of about 4 and "
        "6 percent in their published water management plans.",
        "pipe": "Default for a pipe. FAO Irrigation and Drainage Paper 61 puts "
        "pipeline seepage at zero.",
    }
    _SEEPAGE_NOTE_NO_LINING = (
        "Default with no lining stated. Set the lining to give this point a "
        "default seepage share."
    )
    _EVAPORATION_NOTE_OPEN_CANAL = (
        "Default for an open canal. Published water management plans report "
        "canal evaporation of 0.3 to 1 percent of the diversion, and OpenH2O "
        "uses 1 percent."
    )
    _EVAPORATION_NOTE_PIPE = (
        "Default for a pipe. A closed pipe has no open water surface to "
        "evaporate from."
    )
    _SPILL_NOTE = (
        "No default. Spill depends on how the canal is operated, so OpenH2O "
        "subtracts spill only after you enter a share for this canal."
    )

    def seepage_default_note(self):
        if self.loss_basis != "default":
            return ""
        return self._SEEPAGE_DEFAULT_NOTES.get(self.lining, self._SEEPAGE_NOTE_NO_LINING)

    def evaporation_default_note(self):
        if self.loss_basis != "default":
            return ""
        if self.lining == "pipe":
            return self._EVAPORATION_NOTE_PIPE
        return self._EVAPORATION_NOTE_OPEN_CANAL

    def spill_default_note(self):
        if self.loss_basis != "default" or self.spill_fraction:
            return ""
        return self._SPILL_NOTE

    def _loss_display(self, fraction, band_percent):
        """'12.00%' or '12.00% ±35%' -- convention 11: the band is the

        district's stated uncertainty, never a model spread, and is shown
        beside the figure only when one was actually given.
        """
        percent = (fraction or Decimal("0")) * 100
        text = f"{percent:.2f}%"
        if band_percent is not None:
            text += f" ±{band_percent:.2f}%"
        return text

    def evaporation_display(self):
        return self._loss_display(self.evaporation_fraction, self.evaporation_band_percent)

    def seepage_display(self):
        return self._loss_display(self.seepage_fraction, self.seepage_band_percent)

    def spill_display(self):
        return self._loss_display(self.spill_fraction, self.spill_band_percent)

    @property
    def has_canal(self):
        """True for a point into a canal or ditch, the only kind that loses water in a canal."""
        return self.kind != "no_canal"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        """The record's own page (the /id/ address 303s here)."""
        return reverse("surface:pod_detail", args=[self.pk])

    class Meta:
        verbose_name = "point of diversion"
        verbose_name_plural = "points of diversion"


@track_changes()
class PointOfDiversionParcel(models.Model):
    point_of_diversion = models.ForeignKey(
        PointOfDiversion, on_delete=models.CASCADE, related_name="pod_parcels"
    )
    parcel = models.ForeignKey(
        "parcels.Parcel", on_delete=models.CASCADE, related_name="pod_parcels"
    )
    fraction = models.DecimalField(max_digits=5, decimal_places=4, default=1.0)
    notes = models.TextField(blank=True)

    class Meta:
        unique_together = [("point_of_diversion", "parcel")]

    def __str__(self):
        return f"{self.point_of_diversion} → {self.parcel} ({self.fraction})"


@track_changes()
class WaterAccountDeliveryPoint(models.Model):
    """Which point of diversion delivers to an account.

    A ``surface`` row rather than a ``delivery_pod`` column on
    ``accounting.WaterAccount``, for the reason ``ParcelIrrigationMethod``
    is its own row rather than a `Parcel` column:
    ``accounting`` is schema-resident and ``surface`` is truly removable, so a
    column on ``WaterAccount`` pointing into ``surface`` would dangle on every
    deployment without `surface` (rule 1, `core/modules.py`) and
    `SCHEMA_EXCEPTIONS` cannot excuse it -- `test_record_target_keeps_its_schema`
    requires an excepted target to keep its schema, and `surface`'s tables
    actually go. Pointing this way, the row leaves with `surface`, and the
    arrow (`surface` -> `accounting`) is one `surface.requires` already
    declares.

    One row per account (``OneToOneField``); no row means the account is not
    delivered through a point of diversion. It may still carry
    ``WaterAccount.delivery_well`` -- ``wells`` is schema-resident, so that
    arrow is safe and lives as a ``SCHEMA_EXCEPTIONS`` record instead, the same
    shape as ``drinking.SystemFacility.well``. ``WaterAccountForm`` refuses
    setting both; ``WaterAccount.clean()`` carries the same check for callers
    outside the form.
    """

    account = models.OneToOneField(
        "accounting.WaterAccount",
        on_delete=models.CASCADE,
        related_name="surface_delivery_point",
    )
    point_of_diversion = models.ForeignKey(
        PointOfDiversion, on_delete=models.PROTECT, related_name="delivery_accounts"
    )

    def __str__(self):
        return f"{self.account} → {self.point_of_diversion}"


@track_changes()
class MeasuringDevice(models.Model):
    """A measuring or recording device under 23 CCR 934(b)(3).

    Current section 934(b)(3) governs Water Year 2027 onward (October 1,
    2026); the 2016 rule (now 23 CCR 939.2 to 939.6) is not modelled on this table. Never
    a subclass of ``measurements.Meter``: that table is the well's meter
    registry, and a diversion device is a different regulatory object with
    different fields; merging them would put 934(b) columns on every well
    meter. Which point of diversion carries this device, and when, is
    ``PointOfDiversionDevice`` below (mirroring ``wells.WellMeter``), because a
    device can be replaced and the history has to stay.
    """

    DEVICE_TYPE_CHOICES = [
        ("inline_flow_meter", "Inline flow meter"),
        ("submerged_orifice_gate", "Submerged orifice gate"),
        ("rectangular_weir", "Rectangular weir"),
        ("v_notch_weir", "V-notch weir"),
        ("broad_crested_weir", "Broad-crested weir"),
        ("rated_gate", "Rated gate"),
        ("staff_gage_rating", "Staff gage rating"),
        ("other", "Other"),
    ]
    MEASURED_PARAMETER_CHOICES = [
        ("flow_rate", "Flow rate"),
        ("volume", "Volume"),
        ("stage", "Stage"),
        ("other", "Other"),
    ]
    STATUS_CHOICES = [
        ("active", "Active"),
        ("removed", "Removed"),
    ]

    nickname = models.CharField(
        max_length=100,
        blank=True,
        help_text="A local name for the device, which OpenH2O shows in place "
        "of its make and model. Section 934(b) does not require one.",
    )
    device_type = models.CharField(
        max_length=30,
        choices=DEVICE_TYPE_CHOICES,
        help_text="934(b)(3)(C): type of measuring device. The regulation "
        "names inline flow meters, submerged orifice gates, rectangular "
        "weirs, V-notch weirs and broad-crested weirs. OpenH2O adds rated "
        "gates, staff gage ratings and a choice of Other for any other device.",
    )
    make = models.CharField(
        max_length=100,
        blank=True,
        help_text="934(b)(3)(B): make and model number of the measuring device.",
    )
    model_number = models.CharField(
        max_length=100,
        blank=True,
        help_text="934(b)(3)(B): make and model number of the measuring device.",
    )
    recording_make = models.CharField(
        max_length=100,
        blank=True,
        help_text="934(b)(3)(E): make, model number and type of the recording "
        "device, if different from the measuring device.",
    )
    recording_model = models.CharField(
        max_length=100,
        blank=True,
        help_text="934(b)(3)(E): make, model number and type of the recording "
        "device, if different from the measuring device.",
    )
    recording_type = models.CharField(
        max_length=100,
        blank=True,
        help_text="934(b)(3)(E): make, model number and type of the recording "
        "device, if different from the measuring device.",
    )
    measured_parameter = models.CharField(
        max_length=20,
        choices=MEASURED_PARAMETER_CHOICES,
        blank=True,
        help_text="934(b)(3)(F): measured parameter and associated units of "
        "the raw device output.",
    )
    raw_units = models.CharField(
        max_length=30,
        blank=True,
        help_text="934(b)(3)(F): measured parameter and associated units of "
        "the raw device output.",
    )
    accuracy_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="934(b)(3)(G): accuracy of the measurement data, as a percentage.",
    )
    installed_on = models.DateField(
        null=True,
        blank=True,
        help_text="934(b)(3)(H): date of installation.",
    )
    installer_contact = models.CharField(
        max_length=200,
        blank=True,
        help_text="934(b)(3)(I): contact information for the qualified "
        "individual who installed and verified the accuracy of the measuring "
        "device.",
    )
    last_evidence_on = models.DateField(
        null=True,
        blank=True,
        help_text="934(d): date of the calibration report, certification or "
        "field test that is this device's evidence of proper functioning. "
        "One is due by the first annual report after installation, "
        "and a new one at least every five years after that.",
    )
    state_device_id = models.CharField(
        verbose_name="State device ID",
        max_length=50,
        blank=True,
        help_text="The number the state's device registry gives this device. "
        "Section 934(b) does not require it.",
    )
    location = models.PointField(
        srid=4326,
        null=True,
        blank=True,
        help_text="934(b)(3)(D): location of the measuring device, when it "
        "sits apart from the point of diversion it is linked to below.",
    )
    water_rights = models.ManyToManyField(
        WaterRight,
        blank=True,
        related_name="measuring_devices",
        help_text="934(b)(3)(A): identification number of each claimed water "
        "right that uses the measuring device or recording device.",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        if self.nickname:
            return self.nickname
        parts = [p for p in (self.make, self.model_number) if p]
        return " ".join(parts) if parts else f"Measuring device {self.pk}"

    def accuracy_display(self):
        """'±5.00% by the device's stated accuracy' (934(b)(3)(G)), or
        the plain statement that none was given."""
        if self.accuracy_percent is None:
            return "no accuracy stated"
        return f"Stated as ±{self.accuracy_percent:.2f}%"

    def needs_evidence(self):
        """True when 934(d)'s five-year evidence window is blank or has passed."""
        if self.last_evidence_on is None:
            return True
        try:
            due = self.last_evidence_on.replace(
                year=self.last_evidence_on.year + 5
            )
        except ValueError:
            # Feb 29 with no Feb 29 five years later.
            due = self.last_evidence_on.replace(
                month=2, day=28, year=self.last_evidence_on.year + 5
            )
        return date.today() >= due


@track_changes()
class PointOfDiversionDevice(models.Model):
    """Which measuring device sits on a point of diversion, and when.

    Mirrors ``wells.WellMeter``'s shape: the point-device relationship is its
    own table rather than a FK on ``PointOfDiversion`` because a device gets
    replaced: the history stays, and ``is_current`` says which link the POD
    page's device panel reads.
    """

    point_of_diversion = models.ForeignKey(PointOfDiversion, on_delete=models.CASCADE)
    device = models.ForeignKey(MeasuringDevice, on_delete=models.CASCADE)
    installed_on = models.DateField(null=True, blank=True)
    removed_on = models.DateField(null=True, blank=True)
    is_current = models.BooleanField(default=True)

    class Meta:
        unique_together = [("point_of_diversion", "device")]

    def __str__(self):
        return f"{self.point_of_diversion} - {self.device}"


@track_changes()
class DiversionRecord(CorrectableRecord):
    DIVERSION_TYPE_CHOICES = [
        ("direct_use", "Direct Use"),
        ("to_storage", "To Storage"),
    ]
    #: How this record's number is known, in the state's own vocabulary
    #: Blank means "not stated" -- most existing rows, and
    #: any newly-entered one where the operator hasn't said, land here rather
    #: than guessing a method the operator never named.
    METHOD_CHOICES = [
        ("device", "A measuring device"),
        ("methodology", "A measurement methodology on file"),
        ("alternative_compliance", "An alternative compliance plan (for example remote sensing)"),
        ("apportioned", "Apportioned from a shared total (23 CCR 934(a)(8))"),
        ("below_threshold", "Under 10 acre-feet a year: no standard applies"),
        ("outage_estimate", "Estimated while the device was out (23 CCR 937(e)(4))"),
    ]
    #: 931(s) and 931(j)(3): raw device output, provisional (not yet quality
    #: assured or apportioned), and non-provisional. Only non-provisional data
    #: may go in an annual report.
    DATA_STATE_CHOICES = [
        ("raw", "Raw"),
        ("provisional", "Provisional"),
        ("non_provisional", "Non-provisional"),
    ]

    point_of_diversion = models.ForeignKey(PointOfDiversion, on_delete=models.CASCADE)
    reporting_period = models.ForeignKey(
        "accounting.ReportingPeriod", on_delete=models.SET_NULL, null=True, blank=True
    )
    month = models.DateField()
    volume_acre_feet = models.DecimalField(max_digits=12, decimal_places=4)
    returned_af = models.DecimalField(
        verbose_name="Returned to stream (AF)",
        max_digits=12,
        decimal_places=4,
        default=Decimal("0"),
        help_text="Acre-feet of this diversion that went back to the stream.",
    )
    max_flow_rate_cfs = models.DecimalField(
        verbose_name="Max flow rate (CFS)",
        max_digits=10, decimal_places=4, null=True, blank=True
    )
    diversion_type = models.CharField(
        max_length=50, choices=DIVERSION_TYPE_CHOICES, default="direct_use"
    )
    method = models.CharField(
        max_length=30,
        choices=METHOD_CHOICES,
        blank=True,
        help_text="How this number is known. Blank means not stated.",
    )
    device = models.ForeignKey(
        MeasuringDevice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="The measuring device behind this record's number, when "
        "method is 'a measuring device'.",
    )
    data_state = models.CharField(
        "data status",
        max_length=20,
        choices=DATA_STATE_CHOICES,
        default="provisional",
        help_text="The data status does not change any figure OpenH2O calculates.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-month"]
        # One record per point, month and kind among the records that count:
        # a voided record does not block entering the right one.
        constraints = [
            models.UniqueConstraint(
                fields=["point_of_diversion", "month", "diversion_type"],
                condition=models.Q(voided_at__isnull=True, replaced_at__isnull=True),
                name="diversionrecord_one_current_per_point_month_kind",
            ),
        ]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [
            finalized_period_lock(date_column="month", period_column="reporting_period_id")
        ]

    #: The first month the 2026 rewrite (23 CCR 931 to 939) governs -- Water Year
    #: 2027 opens October 1, 2026. Every earlier month is still Water Year
    #: 2026 or before, governed by the 2016 rule (now 23 CCR 939.2 to 939.6; in Water Year
    #: 2026 a diverter may follow 931 to 939 instead, 939.1(b)).
    _REWRITE_STARTS = date(2026, 10, 1)

    @property
    def rule_version(self):
        """Which measurement rule governs this record's month.

        Derived from ``month`` on every read, never stored: a platform
        carrying multi-year history needs the rule version attached to the
        record so an old compliance state is never re-evaluated under the
        wrong test (research file 05, section on accuracy semantics). The
        2016 rule (now 23 CCR 939.2 to 939.6) governs Water Year 2026 and earlier; the 2026
        rewrite (23 CCR 931 to 939) governs from Water Year 2027, October 1, 2026.
        """
        if self.month is None:
            return ""
        if self.month >= self._REWRITE_STARTS:
            return "2026 rewrite (23 CCR 931 to 939)"
        return "2016 rule (now 23 CCR 939.2 to 939.6)"

    def consumed_acre_feet(self):
        """The consumed magnitude of this diversion: abs(volume) − returned.

        Single source of truth for every ledger writer. Returned water (hydro
        passthrough, return flow) is withheld here so only the consumed portion
        ever reaches ``net_consumptive_use_af``. ``abs`` because surface
        diversions are stored negative by production convention.
        """
        return abs(self.volume_acre_feet) - self.returned_af

    def is_non_consumptive(self):
        """True when the full diverted volume is returned to the stream.

        A hydropower / run-of-river passthrough returns everything it takes, so
        its consumed magnitude is zero — the detail page labels it
        "Non-consumptive (returned to stream)" to distinguish it from an ordinary
        irrigation diversion that consumes what it diverts.
        """
        return self.returned_af > 0 and self.consumed_acre_feet() == 0

    def is_partial_return(self):
        """True when SOME but not all of the diverted volume is returned."""
        return Decimal("0") < self.returned_af < abs(self.volume_acre_feet)

    def clean(self):
        """Reject a return flow larger than the diverted volume.

        A typo where returned > diverted would make ``consumed`` negative and
        flip the consumptive spine the wrong way, so guard it at the model.
        """
        super().clean()
        if (
            self.returned_af is not None
            and self.volume_acre_feet is not None
            and self.returned_af > abs(self.volume_acre_feet)
        ):
            raise ValidationError(
                {"returned_af": "Return flow cannot exceed the diverted volume."}
            )

    def method_display(self):
        """The "How known" column's method label, "Not stated" when blank.

        ``get_method_display()`` returns "" for a blank CharField (the seven
        choices are the state's own vocabulary, not an "operator didn't say"
        entry) -- this is the one place that turns that blank into the word
        a reader sees.
        """
        return self.get_method_display() if self.method else "Not stated"

    def __str__(self):
        return f"{self.point_of_diversion} {self.month}: {self.volume_acre_feet} AF"


@track_changes()
class UnallocatedDelivery(models.Model):
    """Delivered surface water that no served parcel's crop demand can explain.

    T4 (math eval 2026-07-18). When a POD's delivery for a month exceeds what the
    served parcels could beneficially use (each capped at demand / irrigation
    efficiency), the allocator hands out the caps and the remainder used to go
    nowhere: no ledger row, no pool, no log. The internal ledger then disagreed
    with the DiversionRecord that CalWATRS files from, and district conservation
    silently failed to balance.

    The surplus is recorded HERE rather than on a parcel because that is the
    honest statement: the water was delivered, and crop demand does not account
    for it. Attributing it to parcels would claim consumption the ET data
    contradicts; crediting it to the basin pool would assume percolation nobody
    measured. In practice a non-zero value is usually a data-quality signal — an
    overstated diversion, understated ET, or real non-crop use (spill, stock,
    a recharge basin) that should be recorded as such.

    ``ParcelLedger`` cannot hold this: its ``parcel`` FK is not nullable, and
    making it nullable to fit one parcel-less case would weaken every ledger
    query. A surplus belongs to the point of diversion, not to a parcel.
    """

    point_of_diversion = models.ForeignKey(
        "surface.PointOfDiversion", on_delete=models.CASCADE
    )
    reporting_period = models.ForeignKey(
        "accounting.ReportingPeriod",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    month = models.DateField(help_text="First of the month this surplus arose in.")
    amount_acre_feet = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        help_text="Positive magnitude of delivered water not explained by demand.",
    )
    delivery_acre_feet = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        help_text="The month's total consumed delivery, for context.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-month", "point_of_diversion_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["point_of_diversion", "month"],
                name="unallocated_delivery_one_per_pod_month",
            ),
            models.CheckConstraint(
                check=models.Q(amount_acre_feet__gt=0),
                name="unallocated_delivery_amount_positive",
            ),
        ]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [
            finalized_period_lock(date_column="month", period_column="reporting_period_id")
        ]
        verbose_name_plural = "unallocated deliveries"

    def __str__(self):
        return (
            f"{self.point_of_diversion} {self.month:%Y-%m}: "
            f"{self.amount_acre_feet} AF unallocated"
        )


@track_changes()
class CanalMonthLoss(models.Model):
    """What one point of diversion's canal lost in one month, and where it went.

    Engine output, like ``UnallocatedDelivery``: ``allocate_district_delivery``
    writes one row per point and calendar month that holds a direct-use diversion
    record, and clears it when the month no longer does. It stores the figures the
    split started from so the canal's own page can read them back, and so the
    seepage pool deposit can be a signed change against what the last run put in
    (a re-run never deposits twice).

    ``diverted_af`` is the month's consumed total (volume less what was returned
    to the stream). The three losses come off the top, each the point's own
    fraction of that figure to four places, and ``available_af`` is what is left:
    it takes the rounding residual, so the four parts add back to the diverted
    figure exactly (the check constraint below says so). Evaporation and spill are
    written off, credited to no one. Seepage is deposited to the district's pool in
    ``seepage_zone`` for ``seepage_water_year``; both stay blank when no zone could
    take it.

    A point that does not serve a field has nobody to divide ``available_af`` among, so
    the whole of it is ``unserved_af`` (the canal page names the recharge site the
    point feeds, or "no field", as the page words it). The month closes as ``diverted_af`` less returned
    = fields + own + evaporation + seepage + spill + undivided + ``unserved_af``.
    """

    point_of_diversion = models.ForeignKey(
        "surface.PointOfDiversion", on_delete=models.CASCADE
    )
    month = models.DateField(help_text="First of the calendar month.")
    diverted_af = models.DecimalField(
        verbose_name="Taken at the headgate (AF)",
        max_digits=12,
        decimal_places=4,
        help_text="The month's direct-use total the split started from: volume "
        "less returned to the stream.",
    )
    evaporation_af = models.DecimalField(verbose_name="Evaporation (AF)", max_digits=12, decimal_places=4)
    seepage_af = models.DecimalField(verbose_name="Seepage (AF)", max_digits=12, decimal_places=4)
    spill_af = models.DecimalField(verbose_name="Spill (AF)", max_digits=12, decimal_places=4)
    available_af = models.DecimalField(
        verbose_name="Left after canal losses (AF)",
        max_digits=12,
        decimal_places=4,
        help_text="What is left for the use areas after the three losses.",
    )
    own_af = models.DecimalField(
        verbose_name="Use areas' own records (AF)",
        max_digits=12,
        decimal_places=4,
        default=Decimal("0"),
        help_text="The served use areas' own recorded deliveries for the month, "
        "taken from what was left before the rest was divided up.",
    )
    unserved_af = models.DecimalField(
        verbose_name="Not delivered to a use area (AF)",
        max_digits=12,
        decimal_places=4,
        default=Decimal("0"),
        help_text="For a point that does not serve a use area: what was left after the "
        "three losses. It is not credited to anyone. Zero for a point that serves use areas.",
    )
    seepage_zone = models.ForeignKey(
        "geography.Zone",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The zone whose seepage pool took this month's seepage; blank "
        "when no zone could.",
    )
    seepage_water_year = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Which water year's seepage pool took it.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-month", "point_of_diversion_id"]
        unique_together = [("point_of_diversion", "month")]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(date_column="month")]
        constraints = [
            models.CheckConstraint(
                check=models.Q(
                    diverted_af=models.F("evaporation_af")
                    + models.F("seepage_af")
                    + models.F("spill_af")
                    + models.F("available_af")
                ),
                name="canal_month_loss_parts_add_up",
            ),
        ]

    def __str__(self):
        return (
            f"{self.point_of_diversion} {self.month:%Y-%m}: "
            f"{self.available_af} AF of {self.diverted_af} AF reached the use areas"
        )
