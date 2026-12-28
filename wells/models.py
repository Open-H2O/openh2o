# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Wells models.

The well domain — the groundwater extraction points. Well carries location,
construction (DWR Well Completion Report fields), and state-reporting identity;
WellType classifies it and WellMeter ties it to a measurement device.
WellIrrigatedParcel is the well-to-parcel link (with the irrigation fraction)
that distributes pumping onto the parcels a well serves. MonitoringWell flags
wells used for water-level monitoring rather than extraction.
"""
from django.contrib.gis.db import models
from django.urls import reverse

from core.history import track_changes


MEASUREMENT_METHOD_CHOICES = [
    ("certified_meter", "Certified Meter"),
    ("unmetered_estimate", "Unmetered Estimate"),
    ("power_conversion", "Power Conversion"),
    ("et_method", "ET Method"),
]

# DWR's SGMA Portal implements 23 CCR 356.2(b)(2) as a fixed five-row table on
# every GSP annual report (research file 05, lines 301-309: Meters, Electrical
# Records, Land Use, Groundwater Model, Other). `measurement_method` above is
# this platform's own four-value vocabulary and stays (the seeds, seven test
# files and the Merced audit trail read it); this is DWR's own row, derived
# from it once by a data migration and editable independently after that.
DWR_EXTRACTION_METHOD_CHOICES = [
    ("meters", "Meters"),
    ("electrical_records", "Electrical Records"),
    ("land_use", "Land Use"),
    ("groundwater_model", "Groundwater Model"),
    ("other", "Other"),
]

# 23 CCR 356.2(b)(2): "identifies the method of measurement (direct or
# estimate)". Paired with DWR_EXTRACTION_METHOD_CHOICES above, never alone.
DWR_DIRECT_OR_ESTIMATE_CHOICES = [
    ("direct", "Direct"),
    ("estimate", "Estimate"),
]

# The band DWR's annual report table takes for "accuracy of measurements"
# (research file 05, line 309: "0-5 %", "5-10 %", "20-30 %" observed on 20
# records). Blank means no band is stated -- never a model-spread substitute
# for one (the platform already withdrew OpenET member-model spread from a
# billable figure for exactly this reason).
ACCURACY_BAND_CHOICES = [
    ("0-5", "0-5%"),
    ("5-10", "5-10%"),
    ("10-20", "10-20%"),
    ("20-30", "20-30%"),
    ("over_30", "Over 30%"),
]

PUMP_TYPE_CHOICES = [
    ("submersible", "Submersible"),
    ("turbine", "Turbine"),
    ("centrifugal", "Centrifugal"),
    ("other", "Other"),
]

# Vertical datum a depth/elevation is referenced to. A water-level "elevation"
# is meaningless without it. NAVD88 is the modern North American standard;
# NGVD29 is the legacy datum many older well records still use. Defined once
# here and reused by both Well and MonitoringWell.
VERTICAL_DATUM_CHOICES = [
    ("NAVD88", "NAVD88"),
    ("NGVD29", "NGVD29"),
]


class WellType(models.Model):
    name = models.CharField(max_length=50, unique=True)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


@track_changes()
class Well(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("inactive", "Inactive"),
        ("destroyed", "Destroyed"),
        ("proposed", "Proposed"),
    ]

    well_registration_id = models.CharField(
        verbose_name="Local registration ID",
        max_length=50, unique=True, blank=True, null=True
    )
    name = models.CharField(max_length=200)
    well_type = models.ForeignKey(
        WellType, on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Chosen from the well types on record. Blank means no "
        "well type was entered.",
    )
    location = models.PointField(srid=4326)
    depth_ft = models.DecimalField(
        verbose_name="Depth (ft)",
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    capacity_gpm = models.DecimalField(
        verbose_name="Capacity (gpm)",
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    owner_name = models.CharField(max_length=200, blank=True)

    # State reporting (SGMA / GEARS backstop)
    year_pumping_began = models.IntegerField(null=True, blank=True)
    measurement_method = models.CharField(
        max_length=30, blank=True, choices=MEASUREMENT_METHOD_CHOICES
    )

    # DWR's own annual-report row: the method, whether it is
    # direct or an estimate, and the accuracy band -- 23 CCR 356.2(b)(2).
    # `default=""` so the schema migration can add these to a table that
    # already carries rows (staging, production) without a prompt.
    dwr_extraction_method = models.CharField(
        verbose_name="Extraction method (DWR)",
        max_length=30, blank=True, default="", choices=DWR_EXTRACTION_METHOD_CHOICES,
        help_text="Which of DWR's five annual-report method rows this well's "
        "extraction is measured under (23 CCR 356.2(b)(2)).",
    )
    dwr_direct_or_estimate = models.CharField(
        verbose_name="Direct or estimate",
        max_length=10, blank=True, default="", choices=DWR_DIRECT_OR_ESTIMATE_CHOICES,
        help_text="Whether the extraction method above is a direct "
        "measurement or an estimate.",
    )
    accuracy_band = models.CharField(
        max_length=10, blank=True, default="", choices=ACCURACY_BAND_CHOICES,
        help_text="The accuracy band DWR's annual report table takes for "
        "this method; blank when none is stated.",
    )

    # Who published this well's record, when somebody did. Written by a loader of
    # published records and by nothing a person fills in: the well's page then
    # names the publisher where it would otherwise call the record sample data.
    record_source = models.CharField(
        max_length=100, blank=True, default="",
        help_text="This field names the published record the well was loaded from, and "
        "the well's page prints it after \"Source:\". This field is blank for a well "
        "entered on this site.",
    )

    # Registry identifiers
    wcr_number = models.CharField(
        verbose_name="WCR number (DWR)",
        max_length=50, blank=True
    )  # DWR Well Completion Report #
    state_well_number = models.CharField(
        max_length=50, blank=True
    )  # State Well Number (Township/Range/Section)

    # Partner cross-walk identifiers — let a self-published feature line up with
    # the federal/state monitoring systems it also appears in.
    usgs_site_id = models.CharField(
        verbose_name="USGS site ID",
        max_length=50,
        blank=True,
        help_text="USGS NWIS site number (waterdata.usgs.gov), if this well is "
        "also a USGS monitoring site.",
    )
    wqx_monitoring_location_id = models.CharField(
        verbose_name="WQX monitoring location ID",
        max_length=50,
        blank=True,
        help_text="EPA WQX MonitoringLocationIdentifier (Water Quality Portal).",
    )

    # Vertical datum for screen-interval depths, so they can be expressed as
    # elevations for the SensorThings FeatureOfInterest.
    vertical_datum = models.CharField(
        max_length=10,
        blank=True,
        choices=VERTICAL_DATUM_CHOICES,
        help_text="Vertical datum (NAVD88 / NGVD29) the screen-interval depths "
        "reference. Required to express depths as elevations.",
    )

    # Construction (DWR Well Completion Report, Form 188)
    casing_diameter_in = models.DecimalField(
        verbose_name="Casing diameter (in)",
        max_digits=6, decimal_places=2, null=True, blank=True
    )
    casing_material = models.CharField(max_length=50, blank=True)
    screen_top_ft = models.DecimalField(
        verbose_name="Screen top (ft)",
        max_digits=8, decimal_places=2, null=True, blank=True
    )  # depth to top of perforation/screen
    screen_bottom_ft = models.DecimalField(
        verbose_name="Screen bottom (ft)",
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    tested_yield_gpm = models.DecimalField(
        verbose_name="Tested yield (gpm)",
        max_digits=8, decimal_places=2, null=True, blank=True
    )  # WCR pump-test yield (distinct from rated capacity_gpm)
    pump_type = models.CharField(max_length=30, blank=True, choices=PUMP_TYPE_CHOICES)

    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name or self.well_registration_id or f"Well {self.pk}"

    def get_absolute_url(self):
        """The record's own page (the /id/ address 303s here)."""
        return reverse("wells:detail", args=[self.pk])


@track_changes()
class WellMeter(models.Model):
    well = models.ForeignKey(Well, on_delete=models.CASCADE)
    meter = models.ForeignKey("measurements.Meter", on_delete=models.CASCADE)
    installed_date = models.DateField(null=True, blank=True)
    removed_date = models.DateField(null=True, blank=True)
    calibration_date = models.DateField(
        null=True, blank=True
    )  # GEARS rejects certified-meter dates >5yr
    is_current = models.BooleanField(default=True)

    class Meta:
        unique_together = [("well", "meter")]

    def __str__(self):
        return f"{self.well} - {self.meter}"

    def counts_on(self, day):
        """Whether a reading the meter took on ``day`` counts under this link's well.

        A link counts from its installed date (any day when none is set) up to
        the day before its removed date (every day after, when none is set), so
        a meter moved from one well to another on a day counts under the new
        well from that day on. Every place that turns a meter's reading into a
        well's water asks this, never ``is_current``.
        """
        return (self.installed_date is None or self.installed_date <= day) and (
            self.removed_date is None or day < self.removed_date
        )


@track_changes()
class WellIrrigatedParcel(models.Model):
    well = models.ForeignKey(Well, on_delete=models.CASCADE)
    parcel = models.ForeignKey("parcels.Parcel", on_delete=models.CASCADE)
    fraction = models.DecimalField(max_digits=5, decimal_places=4, default=1.0)
    notes = models.TextField(blank=True)

    class Meta:
        unique_together = [("well", "parcel")]

    def __str__(self):
        return f"{self.well} → {self.parcel} ({self.fraction})"


class MonitoringWell(models.Model):
    well = models.OneToOneField(Well, on_delete=models.CASCADE)
    monitoring_agency = models.CharField(max_length=200, blank=True)
    measurement_frequency = models.CharField(max_length=50, blank=True)
    reference_elevation_ft = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True
    )
    # The datum reference_elevation_ft is measured against. Without it the
    # elevation is ambiguous, so the datum belongs right here beside it.
    vertical_datum = models.CharField(
        max_length=10,
        blank=True,
        choices=VERTICAL_DATUM_CHOICES,
        help_text="Vertical datum (NAVD88 / NGVD29) for the reference elevation.",
    )
    notes = models.TextField(blank=True)

    def __str__(self):
        return f"Monitoring: {self.well}"
