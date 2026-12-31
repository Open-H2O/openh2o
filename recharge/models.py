# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Managed aquifer recharge models.

Owns the recharge facilities (RechargeSite: spreading basins, injection/ASR
wells, ponds), the link tying a basin to the point(s) of diversion that fill it
(RechargeSitePOD), the recorded recharge deposits (RechargeEvent, in acre-feet),
and on-site monitoring (RechargeMeasurement). A recharge event credits
groundwater: it routes to the GSA basin pool for the site's zone (the basin's
record of the water, outside Available), and credits the water account named on
the site, or that of a single has-well parcel on the conjunctive path, with the
volume less the share left in the basin.

A flood recharge diversion (FloodRechargeDiversion, Water Code 1242.1) stands
apart from all of that. It credits no account, adds nothing to a basin pool and
is not in the Recharge totals, so none of its tables has a finalized-year lock.
Its due dates and report states are in ``recharge/flood.py``.
"""
import uuid

from django.contrib.gis.db import models
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.urls import reverse

from accounting.locks import finalized_period_lock
from core.corrections import CorrectableRecord
from core.history import track_changes


@track_changes()
class RechargeSite(models.Model):
    SITE_TYPE_CHOICES = [
        ("spreading_basin", "Spreading basin"),
        ("injection_well", "Injection well"),
        ("streambed", "Streambed"),
        ("asr_well", "ASR well"),
        ("storage_pond", "Storage pond"),
        ("storage_tank", "Storage tank"),
    ]
    STATUS_CHOICES = [
        ("active", "Active"),
        ("inactive", "Inactive"),
        ("proposed", "Proposed"),
    ]

    name = models.CharField(max_length=200)
    site_type = models.CharField(
        max_length=50, choices=SITE_TYPE_CHOICES, default="spreading_basin"
    )
    location = models.PointField(srid=4326)
    geometry = models.MultiPolygonField(srid=4326, null=True, blank=True)
    capacity_acre_feet = models.DecimalField(
        "Capacity per fill (AF)",
        max_digits=12, decimal_places=4, null=True, blank=True,
        help_text="The volume the site holds per fill, in acre-feet, as entered. The "
        "month's water calculation for each use area does not use it.",
    )
    zone = models.ForeignKey(
        "geography.Zone", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="recharge_sites",
    )
    water_account = models.ForeignKey(
        "accounting.WaterAccount", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="recharge_sites",
        help_text="Each event logged at this site is credited to this water "
        "account, less the share left in the basin. Leave it blank if "
        "no account is credited.",
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    operator = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        """The record's own page (the /id/ address 303s here)."""
        return reverse("recharge:detail", args=[self.pk])


class RechargeSitePOD(models.Model):
    """Links a recharge basin to the point of diversion that fills it.

    A link table (not a single FK on RechargeSite) mirroring
    ``surface.PointOfDiversionParcel`` so a basin can name multiple PODs if it
    is ever fed from more than one diversion. The basin↔POD relationship is a
    data link surfaced on detail pages, not a flow line drawn on the map.
    """

    recharge_site = models.ForeignKey(
        RechargeSite, on_delete=models.CASCADE, related_name="pod_links"
    )
    point_of_diversion = models.ForeignKey(
        "surface.PointOfDiversion",
        on_delete=models.CASCADE,
        related_name="basin_links",
    )
    notes = models.TextField(blank=True)

    class Meta:
        unique_together = [("recharge_site", "point_of_diversion")]

    def __str__(self):
        return f"{self.recharge_site} ← {self.point_of_diversion}"


# The pool's own rows keep the change history of the water; the event's link to
# them is bookkeeping, so its Change history leaves it out.
@track_changes(exclude=("pool_zone",))
class RechargeEvent(CorrectableRecord):
    recharge_site = models.ForeignKey(RechargeSite, on_delete=models.CASCADE)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    volume_acre_feet = models.DecimalField(max_digits=12, decimal_places=4)
    water_type = models.ForeignKey(
        "accounting.WaterType", on_delete=models.SET_NULL, null=True, blank=True
    )
    source_description = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    # The zone whose basin recharge pool holds this event's water, written when
    # the water goes in and read when it is taken back; empty when no pool holds it.
    pool_zone = models.ForeignKey(
        "geography.Zone", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+", editable=False,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date"]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(date_column="start_date")]

    def __str__(self):
        return f"{self.recharge_site} {self.start_date}: {self.volume_acre_feet} AF"


@track_changes()
class RechargeMeasurement(CorrectableRecord):
    MEASUREMENT_TYPE_CHOICES = [
        ("water_level", "Water level"),
        ("flow_rate", "Flow rate"),
        ("water_quality", "Water quality"),
        ("infiltration_rate", "Infiltration rate"),
    ]

    recharge_site = models.ForeignKey(RechargeSite, on_delete=models.CASCADE)
    measurement_date = models.DateTimeField()
    measurement_type = models.CharField(
        max_length=50, choices=MEASUREMENT_TYPE_CHOICES
    )
    value = models.DecimalField(max_digits=14, decimal_places=4)
    unit = models.CharField(max_length=20)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-measurement_date"]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(datetime_column="measurement_date")]

    def __str__(self):
        return f"{self.recharge_site} {self.measurement_type}: {self.value} {self.unit}"


def _on_the_globe(point):
    """Refuse a latitude outside -90..90 or a longitude outside -180..180."""
    if not (-90 <= point.y <= 90 and -180 <= point.x <= 180):
        raise ValidationError(
            "Latitude is between -90 and 90, and longitude between -180 and 180."
        )


@track_changes()
class FloodRechargeDiversion(CorrectableRecord):
    """One diversion of flood water for recharge, as the Board's form sees it.

    One diverter, one waterbody, one county and any number of points. Each of the
    three reports goes to the Board and to any applicable GSA, so each has two
    sent times. A record is edited in place, with a reason, and voided, never
    deleted.
    """

    diverter_name = models.CharField("Diverter name", max_length=200)
    facility_name = models.CharField("Facility name", max_length=200, blank=True)
    waterbody = models.CharField("Waterbody", max_length=200)
    county = models.CharField("County", max_length=100, blank=True)
    started_at = models.DateTimeField(
        "Diversion began",
        help_text="OpenH2O sets the due dates of the notice and the preliminary "
        "report from this time.",
    )
    ended_at = models.DateTimeField(
        "Diversion ended", null=True, blank=True,
        help_text="Leave this blank until diversion ends. OpenH2O sets the final "
        "report's due date from this time.",
    )

    notice_agency = models.CharField(
        "Local or regional agency identifying risk of flooding downstream",
        max_length=200, blank=True,
    )
    flood_threshold = models.CharField(
        "Flood threshold or indicator", max_length=300, blank=True
    )
    notice_method = models.CharField(
        "How and where the flood notice was given", max_length=500, blank=True
    )
    notice_link = models.URLField("Link to the flood notice", max_length=500, blank=True)

    max_inundated_acres = models.DecimalField(
        "Maximum area under water (acres)",
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(0)],
    )
    gsas = models.TextField("GSAs", blank=True)
    no_applicable_gsa = models.BooleanField(
        "No GSA applies", default=False,
        help_text="When this box is checked, the page shows each filing for the "
        "State Water Board only and does not show GSA filings as due.",
    )

    notice_sent_board_at = models.DateTimeField(
        "Notice sent to the State Water Board", null=True, blank=True
    )
    notice_sent_gsa_at = models.DateTimeField(
        "Notice sent to the GSA", null=True, blank=True
    )
    preliminary_sent_board_at = models.DateTimeField(
        "Preliminary report sent to the State Water Board", null=True, blank=True
    )
    preliminary_sent_gsa_at = models.DateTimeField(
        "Preliminary report sent to the GSA", null=True, blank=True
    )
    final_sent_board_at = models.DateTimeField(
        "Final report sent to the State Water Board", null=True, blank=True
    )
    final_sent_gsa_at = models.DateTimeField(
        "Final report sent to the GSA", null=True, blank=True
    )

    recharge_site = models.ForeignKey(
        RechargeSite, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="flood_diversions",
        verbose_name="Recharge site that took the water (optional)",
        help_text="The recharge site's page lists this record. Naming a site does "
        "not log a recharge event there.",
    )
    notes = models.TextField("Notes", blank=True)
    created_at = models.DateTimeField("created", auto_now_add=True)
    updated_at = models.DateTimeField("updated", auto_now=True)

    class Meta:
        ordering = ["-started_at"]
        verbose_name = "flood recharge record"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ended_at__isnull=True)
                | models.Q(ended_at__gte=models.F("started_at")),
                name="flood_diversion_ends_after_it_begins",
                violation_error_message="The end cannot be before the start.",
            )
        ]

    def __str__(self):
        return f"{self.diverter_name}, {self.waterbody}"

    def get_absolute_url(self):
        return reverse("recharge:flood_detail", args=[self.pk])

    def clean(self):
        if self.started_at and self.ended_at and self.ended_at < self.started_at:
            raise ValidationError({"ended_at": "The end cannot be before the start."})

    def validate_constraints(self, exclude=None):
        # clean() already says it beside the field.
        exclude = set(exclude or ()) | {"ended_at"}
        super().validate_constraints(exclude=exclude)


@track_changes()
class FloodRechargePoint(models.Model):
    """A point of diversion of a flood record; a temporary pump need not be on file."""

    diversion = models.ForeignKey(
        FloodRechargeDiversion, on_delete=models.CASCADE, related_name="points",
        verbose_name="flood recharge record",
    )
    name = models.CharField("Name", max_length=200)
    location = models.PointField("Location", srid=4326, validators=[_on_the_globe])
    # The database works these out of ``location`` however the point is written;
    # change history keeps them, because it keeps no shape.
    latitude = models.GeneratedField(
        expression=models.Func(models.F("location"), function="ST_Y"),
        output_field=models.FloatField(), db_persist=True, verbose_name="Latitude",
    )
    longitude = models.GeneratedField(
        expression=models.Func(models.F("location"), function="ST_X"),
        output_field=models.FloatField(), db_persist=True, verbose_name="Longitude",
    )
    point_of_diversion = models.ForeignKey(
        "surface.PointOfDiversion", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="flood_points", verbose_name="Point of diversion in OpenH2O",
        help_text="Picking a point of diversion fills in its latitude and longitude.",
    )

    class Meta:
        ordering = ["pk"]
        verbose_name = "flood recharge point"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("recharge:flood_detail", args=[self.diversion_id])


@track_changes()
class FloodRechargeParcel(models.Model):
    """An assessor parcel number that was or could be under water, as written."""

    diversion = models.ForeignKey(
        FloodRechargeDiversion, on_delete=models.CASCADE, related_name="parcels",
        verbose_name="flood recharge record",
    )
    apn = models.CharField(
        "APN", max_length=50,
        help_text="Enter one assessor parcel number (APN) for each parcel that "
        "could be or was under water.",
    )
    parcel = models.ForeignKey(
        "parcels.Parcel", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="flood_parcels", verbose_name="Parcel in OpenH2O",
        help_text="Picking a parcel shows its acres.",
    )

    class Meta:
        ordering = ["pk"]
        verbose_name = "flood recharge parcel"
        constraints = [
            models.UniqueConstraint(
                fields=["diversion", "apn"], name="flood_parcel_apn_once_per_record"
            )
        ]

    def __str__(self):
        return self.apn

    def get_absolute_url(self):
        return reverse("recharge:flood_detail", args=[self.diversion_id])


@track_changes()
class FloodRechargeEstimate(CorrectableRecord):
    """The amount diverted to date, as estimated on a day.

    A revised figure is a correction, so the old one stays. No finalized-year
    lock: nothing here reaches the accounting.
    """

    current_through = ("diversion",)

    diversion = models.ForeignKey(
        FloodRechargeDiversion, on_delete=models.CASCADE, related_name="estimates",
        verbose_name="flood recharge record",
    )
    as_of = models.DateField("As of")
    acre_feet = models.DecimalField("Acre-feet", max_digits=12, decimal_places=4)
    note = models.CharField("Note", max_length=300, blank=True)
    created_at = models.DateTimeField("created", auto_now_add=True)

    class Meta:
        ordering = ["as_of", "pk"]
        verbose_name = "flood recharge estimate"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(acre_feet__gt=0),
                name="flood_estimate_more_than_zero",
                violation_error_message="The amount is more than zero.",
            )
        ]

    def __str__(self):
        return f"{self.acre_feet} AF as of {self.as_of}"

    def get_absolute_url(self):
        return reverse("recharge:flood_detail", args=[self.diversion_id])

    def clean(self):
        if self.acre_feet is not None and self.acre_feet <= 0:
            raise ValidationError({"acre_feet": "The amount is more than zero."})

    def validate_constraints(self, exclude=None):
        # clean() already says it beside the field.
        exclude = set(exclude or ()) | {"acre_feet"}
        super().validate_constraints(exclude=exclude)


#: The file types a flood record takes, with the extension each is stored under.
FLOOD_FILE_EXTENSIONS = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}


def flood_file_path(instance, filename):
    """``recharge/flood/<record>/<uuid>.<ext>``.

    The extension comes from what the bytes are (``content_type``), never from
    the uploaded name, which is kept only as a label on the row.
    """
    extension = FLOOD_FILE_EXTENSIONS[instance.content_type]
    return f"recharge/flood/{instance.diversion_id}/{uuid.uuid4().hex}.{extension}"


@track_changes()
class FloodRechargeFile(CorrectableRecord):
    """The map of the area under water, or the agency's notice. Voided, never deleted."""

    KIND_CHOICES = [
        ("map", "Map of area under water"),
        ("notice", "Agency's notice"),
    ]

    current_through = ("diversion",)

    diversion = models.ForeignKey(
        FloodRechargeDiversion, on_delete=models.CASCADE, related_name="files",
        verbose_name="flood recharge record",
    )
    kind = models.CharField("Kind", max_length=10, choices=KIND_CHOICES)
    file = models.FileField("File", upload_to=flood_file_path, max_length=200)
    original_name = models.CharField("File name", max_length=255, blank=True)
    content_type = models.CharField("File type", max_length=50)
    size = models.PositiveIntegerField("Size (bytes)")
    uploaded_at = models.DateTimeField("Uploaded", auto_now_add=True)

    class Meta:
        ordering = ["uploaded_at", "pk"]
        verbose_name = "flood recharge file"

    def __str__(self):
        return self.original_name or self.file.name

    def get_absolute_url(self):
        return reverse("recharge:flood_detail", args=[self.diversion_id])
