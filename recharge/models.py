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
"""
from django.contrib.gis.db import models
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
