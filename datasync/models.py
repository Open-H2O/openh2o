# SPDX-License-Identifier: AGPL-3.0-or-later
"""
External monitoring-data sync models.

Defines the partner feeds (DataSource: USGS, CDEC, CIMIS, NOAA) and the stations
they publish (MonitoredStation, with USGS/WQX cross-walk IDs), plus the staging
pipeline that lands raw readings (DataRecordStaging), records each pull
(DataSyncLog), and caches satellite ET draws against the monthly budget
(OpenETCache). These supply the observed inputs the accounting layer reconciles;
OpenET evapotranspiration is the consumptive-use spine, not a supply.
"""
import datetime

from django.conf import settings
from django.contrib.gis.db import models
from django.urls import reverse
from django.utils import timezone

from accounting.locks import finalized_period_lock
from core.corrections import CorrectableRecord
from core.history import track_changes

# The data source whose stations never sync: a person types each reading on the
# station's page. Its code is how every list of "sources OpenH2O fetches from"
# leaves it out (datasync/fetch_now.py, sync_all, the health checks).
MANUAL_SOURCE_CODE = "manual"


class DataSource(models.Model):
    AUTH_TYPE_CHOICES = [
        ("none", "None"),
        ("api_key", "API Key"),
        ("oauth", "OAuth"),
        ("token", "Token"),
    ]

    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)
    url = models.CharField("URL", max_length=500, blank=True)
    auth_type = models.CharField(
        max_length=50, choices=AUTH_TYPE_CHOICES, default="none"
    )
    sync_interval_hours = models.IntegerField(default=24)
    is_active = models.BooleanField(default=True)
    description = models.TextField(blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    @property
    def is_manual(self):
        """True for the source whose readings are typed by hand and never fetched."""
        return self.code == MANUAL_SOURCE_CODE


class MonitoredStation(models.Model):
    data_source = models.ForeignKey(DataSource, on_delete=models.CASCADE)
    external_station_id = models.CharField(max_length=100)
    station_name = models.CharField(max_length=200)
    location = models.PointField(srid=4326)
    # Partner cross-walk identifiers — the same station seen in the federal/
    # state systems, so a self-published series can line up with theirs.
    usgs_site_id = models.CharField(
        "USGS site ID",
        max_length=50,
        blank=True,
        help_text="USGS NWIS site number (waterdata.usgs.gov), if this station "
        "is also a USGS site.",
    )
    wqx_monitoring_location_id = models.CharField(
        "WQX monitoring location ID",
        max_length=50,
        blank=True,
        help_text="EPA WQX MonitoringLocationIdentifier (Water Quality Portal).",
    )
    parameters = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    last_data_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("data_source", "external_station_id")]

    def __str__(self):
        return f"{self.data_source.code}:{self.external_station_id} - {self.station_name}"

    def get_absolute_url(self):
        """The record's own page (the /id/ address 303s here)."""
        return reverse("datasync:station_detail", args=[self.pk])


class DataSyncLog(models.Model):
    STATUS_CHOICES = [
        ("running", "Running"),
        ("success", "Success"),
        ("partial", "Partial"),
        ("failed", "Failed"),
    ]

    data_source = models.ForeignKey(DataSource, on_delete=models.CASCADE)
    # Set when the run fetched one station only (the station page's Fetch
    # readings now button); empty for a run over the whole source. A whole-source
    # view (source health, the failure streak) reads the empty ones.
    station = models.ForeignKey(
        "MonitoredStation",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sync_logs",
    )
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="running")
    records_fetched = models.IntegerField(default=0)
    records_staged = models.IntegerField(default=0)
    records_published = models.IntegerField(default=0)
    # Of the readings staged: how many were new to OpenH2O, and how many were a
    # source's revision of a reading OpenH2O already held.
    records_new = models.IntegerField("new readings", default=0)
    records_revised = models.IntegerField("revised readings", default=0)
    error_message = models.TextField(blank=True)
    duration_seconds = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.data_source} {self.started_at}: {self.status}"


class DataRecordStaging(CorrectableRecord):
    """One reading a source sent, or a person typed on a hand station's page.

    A source that revises a reading it published is recorded the way a person's
    correction is: the revised reading is a NEW row that ``replaces`` the first,
    and the first gets ``replaced_at`` and nothing else. ``.current()`` is the
    rule for "which readings count". This table has no change history and no
    Void or Correct control: a source's reading is the source's, and the replaced
    row IS the history.
    """

    # The mixin's PROTECT would make deleting a station, a source or a pruned
    # chain raise on any replaced row. RESTRICT lets a delete that takes both rows
    # of a chain (a cascade from the station, or prune removing the pair) pass.
    replaces = models.OneToOneField(
        "self",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="replaced_by",
        verbose_name="replaces",
    )

    STATUS_CHOICES = [
        ("staged", "Staged"),
        ("published", "Published"),
        ("rejected", "Rejected"),
        ("duplicate", "Duplicate"),
    ]

    data_source = models.ForeignKey(DataSource, on_delete=models.CASCADE)
    station = models.ForeignKey(MonitoredStation, on_delete=models.CASCADE)
    raw_data = models.JSONField()
    observation_date = models.DateTimeField()
    parameter_code = models.CharField(max_length=50)
    # Which daily statistic the value is (USGS 00001 high, 00002 low, 00003
    # average); blank for a source that publishes none.
    statistic = models.CharField(max_length=10, blank=True, default="")
    value = models.DecimalField(
        max_digits=14, decimal_places=4, null=True, blank=True
    )
    unit = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="staged")
    published_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-observation_date"]
        constraints = [
            # One CURRENT observation per station+parameter+statistic+timestamp.
            # Lets repeated syncs (hourly for live gauges) re-pull the same
            # readings as a no-op instead of piling up duplicate rows that put
            # multiple points per date on charts. A replaced row (a source's
            # revision wrote a newer one) is out of the index, so the chain's
            # rows share one key.
            models.UniqueConstraint(
                fields=["station", "parameter_code", "statistic", "observation_date"],
                condition=models.Q(replaced_at__isnull=True),
                name="uniq_staging_station_param_stat_obsdate",
            ),
        ]

    def __str__(self):
        return f"{self.station} {self.observation_date}: {self.parameter_code}={self.value}"


@track_changes()
class TypedReading(CorrectableRecord):
    """The record of one reading a person typed on a hand station's page.

    The reading itself is an ordinary published row in ``DataRecordStaging``,
    so the chart and the readings table need no special case. That table cannot
    be change-tracked: every sync writes thousands of rows into it. This small
    table carries the history instead: who typed the reading, when, and what
    they typed, with a trigger-written event for every later change.
    """

    station = models.ForeignKey(
        MonitoredStation,
        on_delete=models.CASCADE,
        related_name="typed_readings",
        verbose_name="monitoring station",
    )
    reading = models.OneToOneField(
        DataRecordStaging,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="typed_record",
        verbose_name="station reading",
    )
    typed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        verbose_name="entered by",
    )
    typed_by_email = models.CharField(max_length=254, blank=True, verbose_name="entered by (email)")
    typed_at = models.DateTimeField(default=timezone.now, verbose_name="entered at")
    parameter_code = models.CharField(max_length=50, verbose_name="parameter")
    observation_date = models.DateField(verbose_name="reading date")
    value = models.DecimalField(max_digits=14, decimal_places=4, verbose_name="value")
    notes = models.TextField(blank=True, verbose_name="notes")

    class Meta:
        verbose_name = "reading entered by hand"
        verbose_name_plural = "readings entered by hand"
        ordering = ["-typed_at"]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(date_column="observation_date")]

    def __str__(self):
        return f"{self.station} {self.observation_date}: {self.parameter_code}={self.value}"


# Module scope, not just a class attribute: OpenETCache.Meta's uniqueness
# condition needs it, and a nested class body cannot see the enclosing class's
# namespace. OpenETCache.PENDING_MARKER stays the name the rest of the code uses.
PENDING_MARKER = "__PENDING__"


class OpenETCache(models.Model):
    # A reservation row carries this marker in model_name until its fetch lands.
    # It counts toward the monthly budget the moment it is created (see
    # reserve_query_slot) but is EXCLUDED from cache reads, so an in-flight
    # reservation is never served as an empty cache hit.
    PENDING_MARKER = PENDING_MARKER  # noqa: F821 — resolves to the module constant
    # Stable key for the transaction-scoped advisory lock that serializes budget
    # reservations so the count-then-create can't race.
    _BUDGET_LOCK_KEY = 0x0E7B0001

    parcel = models.ForeignKey(
        "parcels.Parcel", null=True, blank=True, on_delete=models.CASCADE
    )
    geometry = models.MultiPolygonField(srid=4326, help_text="Queried geometry")
    start_date = models.DateField()
    end_date = models.DateField()
    variable = models.CharField(max_length=20, default="ET")
    model_name = models.CharField(max_length=50, default="Ensemble")
    et_data = models.JSONField(help_text="Monthly ET values from API response")
    queried_at = models.DateTimeField(auto_now_add=True)
    # How this row came to exist. The allowance counts OpenETRequest rows, not
    # these, so the origin is a record of where the figures came from: a real
    # API call charged through reserve_query_slot, a bulk load from the
    # committed fixture, or the Earth Engine tier (OpenET's ensemble and gridMET
    # rainfall). Recorded at the moment it is known rather than inferred later.
    origin = models.CharField(
        max_length=10,
        choices=[
            ("api", "OpenET API call"),
            ("gee", "Received through Google Earth Engine"),
            ("fixture", "Loaded from a committed fixture"),
            ("unknown", "Origin not recorded"),
        ],
        default="unknown",
        help_text="Where this row came from",
    )

    class Meta:
        indexes = [
            models.Index(fields=["parcel", "start_date", "end_date"]),
            models.Index(fields=["queried_at"]),
        ]
        constraints = [
            # At most ONE real cache row per
            # parcel-window-variable-model. The GEE re-fetch path used to create a
            # second row over the same span and the engine summed both, doubling
            # gross ET and effective precip. Writers upsert on exactly this tuple.
            #
            # PENDING reservation rows are EXCLUDED: reserve_query_slot
            # materializes a placeholder to charge the OpenET budget the moment a
            # fetch is in flight, and two in-flight reservations for one window
            # must not raise IntegrityError — the budget lock, not this
            # constraint, is what governs them.
            #
            # Rows with parcel=NULL (ad-hoc geometry queries) are not covered:
            # Postgres treats NULLs as distinct. That is fine — every engine read
            # filters on a concrete parcel.
            models.UniqueConstraint(
                fields=["parcel", "start_date", "end_date", "variable", "model_name"],
                condition=~models.Q(model_name=PENDING_MARKER),
                name="openetcache_one_row_per_parcel_window",
            ),
        ]

    def __str__(self):
        label = self.parcel or "no-parcel"
        return f"OpenET {label} {self.start_date}–{self.end_date}"

    def is_stale(self, max_age_days=None):
        from django.conf import settings as django_settings
        from django.utils import timezone

        max_days = max_age_days or getattr(django_settings, "OPENET_CACHE_DAYS", 30)
        return (timezone.now() - self.queried_at).days > max_days

    @classmethod
    def monthly_query_count(cls):
        """Requests sent to OpenET and answered since 00:00 UTC on the 1st of this month.

        The allowance counts requests, as OpenET counts them, and OpenET's month
        turns over at 00:00 UTC on the 1st. Nothing else counts: a stored row of
        any origin (Earth Engine, a committed file, an older record) spent no
        request, and a request OpenET refused spent none either. Every request
        the site sends is written down as an ``OpenETRequest``.
        """
        from django.utils import timezone

        now = timezone.now().astimezone(datetime.timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return OpenETRequest.objects.filter(answered=True, sent_at__gte=month_start).count()

    @classmethod
    def check_budget(cls, budget=None):
        from django.conf import settings as django_settings

        # 100 is Tier 1, what a new OpenET account gets, and it must match
        # config/settings/base.py's default. A guard's fallback errs toward the
        # SMALLER allowance — erring high is not a bigger budget, it is a
        # disabled guard. The live figure comes from
        # OpenETAdapter.account_status(); it is deliberately not read here,
        # because this method runs under an advisory lock inside
        # reserve_query_slot's transaction and must not make an HTTP call.
        limit = budget or getattr(django_settings, "OPENET_MONTHLY_BUDGET", 100)
        used = cls.monthly_query_count()
        return used < limit, used, limit

    @classmethod
    def reserve_query_slot(
        cls, parcel, geometry, start_date, end_date, budget=None, variable="ET"
    ):
        """Atomically reserve one OpenET query slot against the monthly budget.

        check_budget() + create-row was check-then-act: two concurrent syncs near
        the ceiling both passed and both spent, defeating the only guard against
        an unbounded external-API bill. Serialize the check-and-reserve with a
        transaction-scoped Postgres advisory lock and materialize the reservation
        as a PENDING row so it counts immediately. Returns the pending row, or
        None if the budget is exhausted.

        The caller MUST then either finalize the row (fill et_data + real
        model_name) or delete it, releasing the slot, once the fetch resolves.
        The lock is held only across the count + insert, never across the fetch.
        """
        from django.db import connection, transaction

        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", [cls._BUDGET_LOCK_KEY])
            can_query, _used, _limit = cls.check_budget(budget=budget)
            if not can_query:
                return None
            reservation = cls.objects.create(
                parcel=parcel,
                geometry=geometry,
                start_date=start_date,
                end_date=end_date,
                variable=variable,
                model_name=cls.PENDING_MARKER,
                et_data=[],
                # The single point where an OpenET request is charged, so the
                # single place origin="api" is set.
                origin="api",
            )
            # The request is written down in the same locked transaction, so an
            # in-flight request counts at once.
            reservation.request_row = OpenETRequest.objects.create(
                kind="point_or_polygon", ids_count=1, answered=True
            )
            return reservation

    def release(self):
        """Give the slot back after a failed call: delete the pending row and its request."""
        request_row = getattr(self, "request_row", None)
        if request_row is not None:
            request_row.delete()
        self.delete()

    def mark_answered(self):
        """Note on the request row that OpenET answered (HTTP 200)."""
        request_row = getattr(self, "request_row", None)
        if request_row is not None:
            request_row.http_status = 200
            request_row.save(update_fields=["http_status"])


class OpenETField(models.Model):
    """One of OpenET's own fields, the outline and number OpenET keeps for a piece of land.

    A site keeps the outline OpenET sent; the demonstration loads the outlines held in
    ``data/merced/openet_fields.json`` (``load_openet_fields_fixture``).
    """

    field_id = models.BigIntegerField("OpenET field number", unique=True,
                                      help_text="OpenET's 11-digit number for the field.")
    geometry = models.MultiPolygonField("outline", srid=4326, null=True, blank=True)
    area_acres = models.DecimalField("area (acres)", max_digits=12, decimal_places=2,
                                     null=True, blank=True)
    received_on = models.DateField("date received")
    whole_area_only = models.BooleanField(
        "listed only by a whole-area lookup", default=False,
        help_text="Set when only a lookup over the site's boundary (--whole-area) listed it; "
                  "a run without --whole-area does not ask for its outline.")
    created_at = models.DateTimeField("recorded", auto_now_add=True)

    class Meta:
        verbose_name = "OpenET field"
        verbose_name_plural = "OpenET fields"
        ordering = ["field_id"]

    def __str__(self):
        return str(self.field_id)


class OpenETFieldShare(models.Model):
    """How much of one OpenET field lies inside one use area, in acres."""

    parcel = models.ForeignKey("parcels.Parcel", on_delete=models.CASCADE,
                               related_name="+", verbose_name="use area")
    field = models.ForeignKey(OpenETField, on_delete=models.CASCADE, related_name="shares",
                              verbose_name="OpenET field")
    overlap_acres = models.DecimalField("overlap (acres)", max_digits=12, decimal_places=2)
    computed_at = models.DateTimeField("worked out", auto_now=True)

    class Meta:
        verbose_name = "OpenET field overlap"
        verbose_name_plural = "OpenET field overlaps"
        constraints = [
            models.UniqueConstraint(fields=["parcel", "field"],
                                    name="openetfieldshare_one_per_parcel_field"),
        ]

    def __str__(self):
        return f"{self.parcel_id} / {self.field_id}: {self.overlap_acres} acres"


@track_changes()
class OpenETFieldMonth(models.Model):
    """OpenET's crop ET and rain for one OpenET field and month, in millimeters.

    A month OpenET later revises is written down, so the earlier figure is kept.
    """

    field = models.ForeignKey(OpenETField, on_delete=models.CASCADE, related_name="months",
                              verbose_name="OpenET field")
    month = models.DateField("month of the figures", help_text="The first day of the month.")
    et_mm = models.DecimalField("crop ET (mm)", max_digits=40, decimal_places=20,
                                null=True, blank=True)
    pr_mm = models.DecimalField("rain (mm)", max_digits=40, decimal_places=20,
                                null=True, blank=True)
    received_on = models.DateField("date received")

    class Meta:
        verbose_name = "OpenET field month"
        verbose_name_plural = "OpenET field months"
        ordering = ["field_id", "month"]
        constraints = [
            models.UniqueConstraint(fields=["field", "month"],
                                    name="openetfieldmonth_one_per_field_month"),
        ]

    def __str__(self):
        return f"{self.field_id} {self.month:%Y-%m}"


class OpenETRequest(models.Model):
    """One request the site sent to OpenET, written down when it was sent.

    The monthly allowance counts the answered ones. This record is kept as it is
    and is not part of any demonstration.
    """

    KIND_CHOICES = [
        ("lookup", "Field lookup"),
        ("outlines", "Field outlines"),
        ("figures", "Monthly figures"),
        ("point_or_polygon", "One use area"),
    ]

    sent_at = models.DateTimeField("sent", auto_now_add=True)
    kind = models.CharField("kind of request", max_length=20, choices=KIND_CHOICES)
    ids_count = models.PositiveIntegerField("field numbers sent", default=0)
    answered = models.BooleanField("answered by OpenET", default=False)
    http_status = models.PositiveSmallIntegerField("HTTP status", null=True, blank=True)
    provider_used = models.PositiveIntegerField(
        "OpenET's own count after the call", null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        verbose_name = "OpenET request"
        verbose_name_plural = "OpenET requests"
        indexes = [models.Index(fields=["sent_at"])]

    def __str__(self):
        return f"{self.get_kind_display()} {self.sent_at:%Y-%m-%d %H:%M}"


@track_changes()
class CropETFigure(CorrectableRecord):
    """OpenET's crop ET for one use area and month, recorded the first time it is fetched.

    The calculation, the GEARS by-ET report and the OpenET pre-fill read this record
    and nothing else for crop ET (``datasync/crop_et.py`` holds every reader and
    writer). A later fetch with a
    different figure writes no record: the month's page shows the newer figure beside
    this one, and a person may accept it with a reason, which replaces this record as a
    correction (``replaces``, ``change_reason``, ``replaced_at``). No form, import or
    administration screen writes it.

    Rain is recorded the same way. On a use area with OpenET fields, ``fields`` holds each
    field's acres inside the use area, crop ET and rain from the same answer as the figure,
    and the month's effective rain is worked out from them alone; accepting a newer figure
    takes the newer answer's fields. On a use area with none, the month's rain is a record
    of its own (``variable`` "precip", ``model_name`` "GRIDMET", ``depth_mm`` the rain).

    The depth is in millimeters, exactly as fetched. ``fetched_on`` is the site's date
    on the day it was fetched; it is empty when that is not known (loaded from a
    file that carries no fetch dates). Inside a finalized
    water year a month may gain its first record; any other change there goes through
    the recorded override (``accounting.locks.FIRST_ROW_OPEN_MODELS``).
    """

    parcel = models.ForeignKey(
        "parcels.Parcel", on_delete=models.CASCADE, related_name="+", verbose_name="use area"
    )
    month = models.DateField(
        "month of the figure", help_text="The first day of the month the figure is for."
    )
    variable = models.CharField("OpenET variable", max_length=20, default="ET")
    model_name = models.CharField("OpenET model", max_length=50, default="Ensemble")
    depth_mm = models.DecimalField("crop ET (mm)", max_digits=40, decimal_places=20)
    # Each OpenET field's acres inside the use area, crop ET and rain (mm) from the same
    # answer as the figure (datasync/crop_et.py, fields_received).
    fields = models.JSONField("OpenET fields", default=list, blank=True)
    fetched_on = models.DateField("date received", null=True, blank=True)
    note = models.TextField("how it was recorded", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+", verbose_name="accepted by",
    )
    created_at = models.DateTimeField("recorded", auto_now_add=True)

    class Meta:
        verbose_name = "recorded crop ET figure"
        verbose_name_plural = "recorded crop ET figures"
        ordering = ["parcel_id", "month", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["parcel", "month", "variable", "model_name"],
                condition=models.Q(voided_at__isnull=True, replaced_at__isnull=True),
                name="cropetfigure_one_current_per_month",
            ),
        ]
        triggers = [finalized_period_lock(date_column="month", first_row_open=True)]

    def __str__(self):
        return f"{self.parcel_id} {self.month:%Y-%m}: {self.depth_mm} mm"
