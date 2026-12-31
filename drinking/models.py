# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Drinking water models — the public-water-system (PWS) spine.

OpenH2O's second domain. Where ``wells``/``surface``/``accounting`` answer
*how much water*, this app answers *what is in it*: the system and its
facilities, the sampling points those facilities expose, the analytes measured
there, the regulatory limits those analytes are judged against, and the sample
events and results themselves.

Two rules shape every field below.

**Store the regulator's vocabulary, never invent one.** Every code list here is
transcribed from a published valid-value table — the DDW *Data Dictionary for
SDWIS.CSV Files* (rev 12/2021) for facility types, system status and system
classification, and EPA's SDWA/Envirofacts published code lists for owner type,
source type, PWS type, water type and availability. Codes are stored as the
regulator publishes them so imports and exports need no translation table.

**Prepare, never determine.** Nothing in this module calculates compliance.
``RegulatoryLimit`` records what the limit *is* and when it applied; comparing a
result against it is a later, rule-by-rule job. ``SampleResult`` also keeps the
MCL and DLR the laboratory's file carried on its row,
stored as reported and never compared with the finding.

The quality↔quantity join is ``SystemFacility.well`` → ``wells.Well``. A supply
well is ONE physical feature: the extraction ledger lives on the wells side, the
samples live here.
"""

from decimal import Decimal

from django.contrib.gis.db import models as gis_models
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse

from accounting.locks import finalized_period_lock
from core.corrections import CorrectableRecord
from core.history import track_changes

# -- Published code lists ----------------------------------------------------
# Source: DDW "Data Dictionary for SDWIS.CSV Files", rev 12/2021 (System Status).
ACTIVITY_STATUS_CHOICES = [
    ("A", "Active"),
    ("I", "Inactive"),
    ("P", "Proposed"),
]

# Source: EPA SDWA_PUB_WATER_SYSTEMS.PWS_TYPE_CODE.
PWS_TYPE_CHOICES = [
    ("CWS", "Community water system"),
    ("NTNCWS", "Non-transient non-community water system"),
    ("TNCWS", "Transient non-community water system"),
]

# Source: DDW SDWIS.CSV dictionary, "Water System Classification". CA adds NP.
STATE_CLASSIFICATION_CHOICES = [
    ("C", "Community"),
    ("NC", "Noncommunity (transient)"),
    ("NTNC", "Nontransient-noncommunity"),
    ("NP", "NonPublic"),
]

# Source: EPA SDWA_PUB_WATER_SYSTEMS.OWNER_TYPE_CODE.
OWNER_TYPE_CHOICES = [
    ("F", "Federal government"),
    ("L", "Local government"),
    ("M", "Public/Private"),
    ("N", "Native American"),
    ("P", "Private"),
    ("S", "State government"),
]

# Source: EPA SDWA_PUB_WATER_SYSTEMS.PRIMARY_SOURCE_CODE.
PRIMARY_SOURCE_CHOICES = [
    ("GW", "Ground water"),
    ("GWP", "Ground water purchased"),
    ("GU", "Ground water under the influence of surface water"),
    ("GUP", "Purchased ground water under the influence of surface water"),
    ("SW", "Surface water"),
    ("SWP", "Surface water purchased"),
]

# Source: DDW SDWIS.CSV dictionary "Facility Type" (21 codes), plus WH from
# EPA's federal SDWA_FACILITIES.FACILITY_TYPE_CODE list — a federal import that
# carried WH would otherwise fail validation against a CA-only vocabulary.
FACILITY_TYPE_CHOICES = [
    ("CC", "Consecutive Connection"),
    ("CH", "Common Headers"),
    ("CS", "Cistern"),
    ("CW", "Clear Well"),
    ("DS", "Distribution System"),
    ("IG", "Infiltration Gallery"),
    ("IN", "Intake"),
    ("NN", "Non-piped, Non-Purchased"),
    ("NP", "Non-piped, Purchased"),
    ("OT", "Other"),
    ("PC", "Pressure Control"),
    ("PF", "Pump Facility"),
    ("RC", "Roof Catchment"),
    ("RS", "Reservoir"),
    ("SI", "Surface Impoundment"),
    ("SP", "Spring"),
    ("SS", "Sampling Station"),
    ("ST", "Storage"),
    ("TM", "Transmission Main (Manifold)"),
    ("TP", "Treatment Plant"),
    ("WH", "Wellhead"),
    ("WL", "Well"),
]

# Source: EPA SDWA_FACILITIES.WATER_TYPE_CODE.
WATER_TYPE_CHOICES = [
    ("GW", "Ground water"),
    ("SW", "Surface water"),
    ("GU", "Ground water under the influence of surface water"),
]

# Source: EPA SDWA_FACILITIES.AVAILABILITY_CODE.
AVAILABILITY_CHOICES = [
    ("E", "Emergency"),
    ("I", "Interim"),
    ("P", "Permanent"),
    ("O", "Other"),
    ("S", "Seasonal"),
    ("U", "Unknown"),
]

POINT_TYPE_CHOICES = [
    ("source", "Source"),
    ("entry_point", "Entry Point"),
    ("distribution", "Distribution"),
    ("tap", "Tap"),
]

LIMIT_TYPE_MCL = "mcl"
LIMIT_TYPE_ACTION_LEVEL = "action_level"
LIMIT_TYPE_CHOICES = [
    (LIMIT_TYPE_MCL, "Maximum Contaminant Level"),
    ("secondary_mcl", "Secondary MCL"),
    ("mrdl", "Maximum Residual Disinfectant Level"),
    (LIMIT_TYPE_ACTION_LEVEL, "Action Level"),
    ("tt_trigger", "Treatment Technique Trigger"),
    ("dlr", "Detection Limit for Reporting"),
    ("notification_level", "Notification Level"),
]

SAMPLE_TYPE_CHOICES = [
    ("routine", "Routine"),
    ("repeat", "Repeat"),
    ("confirmation", "Confirmation"),
    ("special", "Special"),
    # A groundwater source sample required after a coliform-positive routine
    # sample. It carries its own regulatory meaning under the Ground Water Rule,
    # so it gets its own entry rather than being folded into routine/special
    # (EPA CMDP code `TG`).
    ("triggered", "Triggered"),
]

RESULT_KIND_NUMERIC = "numeric"
RESULT_KIND_PRESENCE_ABSENCE = "presence_absence"
RESULT_KIND_CHOICES = [
    (RESULT_KIND_NUMERIC, "Numeric"),
    (RESULT_KIND_PRESENCE_ABSENCE, "Presence / Absence"),
]


# -- 1.1 System identity -----------------------------------------------------


@track_changes()
class WaterSystem(models.Model):
    """A public water system. Usually one row per deployment, but a table so
    wholesalers and consecutive systems can be referenced by PWSID."""

    # Joins the Water Data Standard crosswalk.
    pwsid = models.CharField(
        max_length=20,
        verbose_name="PWSID",
        unique=True,
        help_text="The public water system ID, for example CA1910067.",
    )
    name = models.CharField(max_length=200)
    activity_status = models.CharField(
        max_length=1, choices=ACTIVITY_STATUS_CHOICES, default="A"
    )
    pws_type = models.CharField(
        max_length=10, choices=PWS_TYPE_CHOICES, blank=True,
        verbose_name="System type",
        help_text="Federal PWS type.",
    )
    state_classification = models.CharField(
        max_length=4, choices=STATE_CLASSIFICATION_CHOICES, blank=True,
        help_text="The system's class in the water system classification of "
        "California's Division of Drinking Water (DDW): Community (C), "
        "Noncommunity (transient) (NC), Nontransient-noncommunity (NTNC) or "
        "NonPublic (NP); entered by hand, because EPA's record does not carry "
        "it. A system outside California leaves it blank.",
    )
    owner_type = models.CharField(
        max_length=1, choices=OWNER_TYPE_CHOICES, blank=True
    )
    primary_source_code = models.CharField(
        max_length=3, choices=PRIMARY_SOURCE_CHOICES, blank=True
    )
    is_wholesaler = models.BooleanField(default=False)
    is_school_or_daycare = models.BooleanField(default=False)

    # EPA's published aggregates, carried ALONGSIDE the splits below and never
    # instead of them. The federal record sends one `population_served_count`
    # and one `service_connections_count`; the residential / non-transient /
    # transient and per-use-type splits beside them come from a different
    # source, the state's annual electronic report (eAR). A system may
    # legitimately have one shape without the other, which is the whole reason
    # both live on this model — do not "consolidate" them.
    # EPA WATER_SYSTEM.population_served_count, the published aggregate.
    population_served_total = models.IntegerField(
        null=True, blank=True,
        help_text="The population served, as EPA publishes it for the whole system. "
        "The residential, non-transient and transient split beside it comes from the "
        "state eAR, not from EPA; a system may have this total with no split, or a "
        "split with no total.",
    )
    # EPA WATER_SYSTEM.service_connections_count, the published aggregate.
    service_connections_total = models.IntegerField(
        null=True, blank=True,
        help_text="The service connections, as EPA publishes them for the whole "
        "system. The breakdown by use type beside it comes from the state eAR, not "
        "from EPA; a system may have this total with no breakdown, or a breakdown "
        "with no total.",
    )

    population_residential = models.IntegerField(null=True, blank=True)
    population_non_transient = models.IntegerField(null=True, blank=True)
    population_transient = models.IntegerField(null=True, blank=True)

    # Service connections by type. The DWW facilities export enumerates exactly
    # these five (AG/CB/CM/IN/RS); full-word names because `in` is a Python
    # keyword and half-abbreviated names would be worse than none.
    connections_agricultural = models.IntegerField(null=True, blank=True)
    connections_combined = models.IntegerField(null=True, blank=True)
    connections_commercial = models.IntegerField(null=True, blank=True)
    connections_industrial = models.IntegerField(null=True, blank=True)
    connections_residential = models.IntegerField(null=True, blank=True)

    # EPA's administrative contact block, address only. Phone, fax, email,
    # admin_name and org_name are deliberately NOT carried: they are a named
    # individual's contact details and carry a privacy/retention cost this
    # platform does not take on (scope call, 2026-07-19).
    mailing_address_line1 = models.CharField(verbose_name="Mailing address line 1", max_length=100, blank=True)
    mailing_address_line2 = models.CharField(verbose_name="Mailing address line 2", max_length=100, blank=True)
    mailing_city = models.CharField(max_length=100, blank=True)
    # EPA's WATER_SYSTEM.state_code is the address on file: PWSID 083090017 is a
    # Colorado system (primacy_agency_code 08) whose state_code is CA because its
    # administrator's address is in Anaheim. Never filter jurisdiction by this field:
    # use primacy agency.
    mailing_state = models.CharField(
        max_length=2, blank=True,
        help_text="The state of the administrator's mailing address, which can differ "
        "from the primacy state.",
    )
    mailing_zip = models.CharField(verbose_name="Mailing ZIP code", max_length=10, blank=True)

    regulating_agency = models.CharField(
        max_length=100, blank=True,
        help_text="The office that regulates the system: a DDW district office such as "
        "DISTRICT 11 - MERCED, a Local Primacy Agency, or another state's "
        "regulator, such as the New Mexico Environment Department Drinking "
        "Water Bureau (NMED DWB). A lab file's Regulating Agency column fills "
        "a blank field once, when every row that gives a value gives the same "
        "one; an entered value is kept.",
    )
    # Deliberately NOT an FK: the seller may be a system this deployment does
    # not carry a row for. A soft link that can dangle beats an FK that cannot
    # be populated.
    seller_pwsid = models.CharField(
        max_length=20, blank=True,
        verbose_name="Buys water from (PWSID)",
        help_text="Consecutive-system link: the PWSID this system buys from.",
    )

    class Meta:
        ordering = ["pwsid"]
        verbose_name = "water system"

    def __str__(self):
        return f"{self.name} ({self.pwsid})"

    def get_absolute_url(self):
        """The record's own page (the /id/ address 303s here).

        The overview is the system's page; it lists every system row.
        """
        return reverse("drinking:overview")


@track_changes()
class SystemFacility(models.Model):
    """Mirrors SDWIS WATER_SYSTEM_FACILITY."""

    system = models.ForeignKey(
        WaterSystem, on_delete=models.CASCADE, related_name="facilities"
    )
    # From EPA this is state_facility_id, never EPA's own facility_id. Not always
    # numeric: DST is real.
    facility_id = models.CharField(
        max_length=30,
        verbose_name="Facility ID",
        help_text="The ID the state assigns the facility; DDW's Primary Station Codes "
        "are built from it (CA1010001_010_010). It is not always a number.",
    )
    # EPA's internal key for the same facility, kept so a federal re-fetch can be
    # traced, but never used to compose a PS Code. For the facility above EPA
    # says 14042 while the state says 010; using 14042 would compose
    # CA1010001_14042_001 and match nothing in a real lab file.
    epa_facility_id = models.CharField(
        max_length=20, blank=True, db_index=True,
        verbose_name="EPA facility ID",
        help_text="EPA's own key for this facility in its Envirofacts record, such as "
        "14042; nothing matches on it, and a refresh from EPA overwrites an "
        "edit. The PS Code is built from Facility ID above, the state's ID, "
        "never from this key, which in a PS Code would match nothing in a lab "
        "file.",
    )
    name = models.CharField(max_length=200, blank=True)
    # The operator's own word for the facility. It is shown beside EPA's name
    # and never replaces it.
    local_name = models.CharField(
        max_length=200, blank=True,
        help_text="What the operator calls it: Cedar Well 02.",
    )
    # False for every row the federal record wrote (Envirofacts onboarding,
    # the demonstration's seed); True for a row typed in on this deployment's
    # facility form. It decides which publisher the facility page names, and
    # which fields the edit form offers: the state's fields on a federal row
    # stay the state's.
    added_by_hand = models.BooleanField(
        default=False,
        help_text="It sets which source the facility's pages name and which fields its Edit "
        "page on the site offers. Every field here is editable regardless.",
    )
    facility_type = models.CharField(
        max_length=2, choices=FACILITY_TYPE_CHOICES, blank=True
    )
    activity_status = models.CharField(
        max_length=1, choices=ACTIVITY_STATUS_CHOICES, default="A"
    )
    is_source = models.BooleanField(default=False)
    water_type = models.CharField(
        max_length=2, choices=WATER_TYPE_CHOICES, blank=True
    )
    availability = models.CharField(
        max_length=1, choices=AVAILABILITY_CHOICES, blank=True
    )
    # The quality↔quantity join. SET_NULL because deleting a well record must
    # not delete the sampling history taken at it.
    well = models.ForeignKey(
        "wells.Well",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drinking_facilities",
        help_text="The physical well this facility is, when it is a well.",
    )
    # The facility owns the coordinate, not the sampling point, because that is
    # what the published record actually describes: GAMA publishes the location
    # of the SOURCE WELL, which is the facility. A sampling point is a tap ON a
    # facility and inherits its position — which is also why one map can carry
    # both without drawing two sets of dots on the same spot.
    #
    # NOT copied from `well.location` on read: `wells` is schema-resident, so in
    # the drinking-water-utility flavor (parcels+accounting off takes wells with
    # it, core/modules.py) that table is empty by design and a facility reading
    # its position through the FK would be permanently unmapped.
    location = gis_models.PointField(
        srid=4326, null=True, blank=True,
        help_text="Where the facility is, as shown on the Facilities map. Its "
                  "sampling points are placed here too. EPA's record lacks "
                  "coordinates, so enter it by hand.",
    )

    class Meta:
        ordering = ["system", "facility_id"]
        unique_together = [("system", "facility_id")]
        verbose_name = "system facility"
        verbose_name_plural = "system facilities"

    def __str__(self):
        return f"{self.name or self.get_facility_type_display()} ({self.facility_id})"

    def get_absolute_url(self):
        """The record's own page (the /id/ address 303s here)."""
        return reverse("drinking:facility_detail", args=[self.pk])


# -- 1.2 Sampling & results --------------------------------------------------


class SamplingPoint(models.Model):
    """A DDW PS Code location: where a sample is physically drawn."""

    # {pwsid}_{facility_id}_{point_number}. Stored verbatim, never derived on read.
    ps_code = models.CharField(
        "PS Code",
        max_length=60,
        unique=True,
        help_text="Primary Station Code. Lab file imports match on this exact code; "
        "an unmatched row is not imported, and the import's preview lists it. This "
        "page saves the code as typed. It does not check or build the format, and "
        "OpenH2O never rewrites the code. So if the water system's PWSID begins with "
        "CA, type it in the Division of Drinking Water format: PWSID, this point's "
        "facility ID and point number, joined by underscores (CA1010001_010_010).",
    )
    name = models.CharField(
        max_length=200, blank=True,
        help_text="For example \"LCR Tap Sample\" or \"DBPR Sample\".",
    )
    facility = models.ForeignKey(
        SystemFacility, on_delete=models.CASCADE, related_name="sampling_points"
    )
    point_type = models.CharField(
        max_length=20, choices=POINT_TYPE_CHOICES, blank=True
    )

    class Meta:
        ordering = ["ps_code"]
        verbose_name = "sampling point"

    def __str__(self):
        return f"{self.ps_code}{f' ({self.name})' if self.name else ''}"

    def get_absolute_url(self):
        """The record's own page (the /id/ address 303s here)."""
        return reverse("drinking:sampling_point_detail", args=[self.pk])


class Analyte(models.Model):
    """A measured substance. Extends the ``standards`` vocabulary, does not
    replace it — the FK buys WQX CharacteristicName and UCUM units for free."""

    # Never fabricate one.
    ddw_code = models.CharField(
        "DDW code",
        max_length=4,
        unique=True,
        null=True,
        blank=True,
        help_text="DDW's four-digit code for the analyte. Blank when no verifiable "
        "code is known.",
    )
    name = models.CharField(max_length=200, unique=True)
    storet_code = models.CharField(
        "STORET code",
        max_length=10, blank=True, help_text="Legacy STORET code (historical files)."
    )
    observed_property = models.ForeignKey(
        "standards.ObservedProperty",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drinking_analytes",
    )

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name}{f' ({self.ddw_code})' if self.ddw_code else ''}"


class RegulatoryLimit(models.Model):
    """A versioned regulatory threshold for one analyte in one jurisdiction.

    Versioning is the whole point of this table — limits change (hexavalent
    chromium, the lead action level). ``clean()`` refuses overlapping date
    ranges for the same (analyte, limit_type, jurisdiction) so "the limit on
    date D" always has exactly one answer. Deliberately NOT enforced with a
    btree_gist exclusion constraint: that needs an extension the small-VPS
    stock Postgres this platform targets does not ship enabled.
    """

    analyte = models.ForeignKey(
        Analyte, on_delete=models.CASCADE, related_name="limits"
    )
    limit_type = models.CharField(max_length=20, choices=LIMIT_TYPE_CHOICES)
    value = models.DecimalField(max_digits=16, decimal_places=6)
    unit = models.CharField(max_length=20, help_text="For example mg/L, ug/L or "
        "pCi/L.")
    jurisdiction = models.CharField(
        max_length=20, help_text="For example \"federal\", \"CA\" or \"NM\"."
    )
    effective_start = models.DateField()
    effective_end = models.DateField(
        null=True, blank=True, help_text="The last day the limit is in force, that "
            "day included. Blank means it is still in force."
    )

    class Meta:
        ordering = ["analyte", "limit_type", "jurisdiction", "-effective_start"]
        verbose_name = "regulatory limit"

    def __str__(self):
        return (
            f"{self.analyte} {self.get_limit_type_display()} "
            f"{self.value} {self.unit} ({self.jurisdiction})"
        )

    def clean(self):
        super().clean()
        if self.effective_end and self.effective_start:
            if self.effective_end < self.effective_start:
                raise ValidationError(
                    {"effective_end": "effective_end cannot precede effective_start."}
                )
        if not (self.analyte_id and self.effective_start):
            return

        siblings = RegulatoryLimit.objects.filter(
            analyte_id=self.analyte_id,
            limit_type=self.limit_type,
            jurisdiction=self.jurisdiction,
        )
        if self.pk:
            siblings = siblings.exclude(pk=self.pk)

        for other in siblings:
            starts_before_other_ends = (
                other.effective_end is None or self.effective_start <= other.effective_end
            )
            ends_after_other_starts = (
                self.effective_end is None or self.effective_end >= other.effective_start
            )
            if starts_before_other_ends and ends_after_other_starts:
                raise ValidationError(
                    "Overlapping effective period for this analyte, limit type "
                    f"and jurisdiction: {other}."
                )


@track_changes()
class SampleEvent(models.Model):
    """One physical collection at one sampling point."""

    sampling_point = models.ForeignKey(
        SamplingPoint, on_delete=models.CASCADE, related_name="events"
    )
    sample_date = models.DateField()
    sample_time = models.TimeField(null=True, blank=True)
    sample_type = models.CharField(
        max_length=20, choices=SAMPLE_TYPE_CHOICES, default="routine"
    )
    collector = models.CharField(max_length=200, blank=True)
    chain_of_custody_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-sample_date", "sampling_point"]
        verbose_name = "sample event"

    def __str__(self):
        return f"{self.sampling_point.ps_code} @ {self.sample_date}"


@track_changes()
class SampleResult(CorrectableRecord):
    """One analyte's finding within a sample event.

    ``result_kind`` exists so a present/absent coliform result is
    *unrepresentable* as a number. Total coliform is reported present or
    absent, never as a concentration; folding it into the non-detect flag
    (``less_than_rl``) would silently turn "absent" into "below reporting
    level", which is a different claim. The rule is enforced twice — in
    ``clean()`` for forms and admin, and as DB CheckConstraints so a bulk
    import or a raw ``.save()`` cannot route around it.
    """

    event = models.ForeignKey(
        SampleEvent, on_delete=models.CASCADE, related_name="results"
    )
    # PROTECT, not CASCADE: results are evidence. Deleting a vocabulary row
    # must never take lab data with it.
    analyte = models.ForeignKey(
        Analyte, on_delete=models.PROTECT, related_name="results"
    )
    result_kind = models.CharField(
        max_length=20, choices=RESULT_KIND_CHOICES, default=RESULT_KIND_NUMERIC
    )
    result_value = models.DecimalField(
        max_digits=16, decimal_places=6, null=True, blank=True
    )
    presence = models.BooleanField(
        null=True, blank=True, help_text="For a presence or absence result only: Yes "
            "(present), No or Unknown."
    )
    unit = models.CharField(max_length=20, blank=True)
    less_than_rl = models.BooleanField(
        verbose_name="Less than reporting level",
        default=False, help_text="Ticked means the result is a non-detect. Importing "
            "a lab file sets it from the file. It can also be ticked or cleared here "
            "or by a correction, but never on a presence or absence result."
    )
    reporting_level = models.DecimalField(
        max_digits=16, decimal_places=6, null=True, blank=True
    )
    counting_error = models.DecimalField(
        max_digits=16,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="Statistical variability of the analysis; radionuclides.",
    )
    analysis_date = models.DateField(null=True, blank=True)
    method = models.CharField(max_length=100, blank=True)
    lab_name = models.CharField(max_length=200, blank=True)
    lab_cert_no = models.CharField(
        verbose_name="ELAP certification number",
        max_length=20, blank=True, help_text="ELAP certification number."
    )
    # The limits the laboratory's file carried on this row, stored exactly as
    # reported and shown BESIDE the finding. Never compared with it, never
    # coloured by it, never a verdict. They are provenance, not part of what
    # the lab measured, so they are not in the importer's duplicate identity
    # (`drinking/importer.py::_NOT_IDENTITY_FIELDS`). `RegulatoryLimit` is a
    # different thing (the versioned federal table) and is still shown nowhere.
    mcl_as_reported = models.DecimalField(
        verbose_name="MCL in the lab file",
        max_digits=16, decimal_places=6, null=True, blank=True,
        help_text="The MCL column of the laboratory's file for this row, as "
        "reported, in the row's own units.",
    )
    dlr_as_reported = models.DecimalField(
        verbose_name="DLR in the lab file",
        max_digits=16, decimal_places=6, null=True, blank=True,
        help_text="The DLR column of the laboratory's file for this row, as "
        "reported, in the row's own units.",
    )
    limits_source_file = models.CharField(
        max_length=255, blank=True,
        help_text="The file the two limits above arrived in.",
    )
    limits_file_date = models.DateField(
        null=True, blank=True,
        help_text="The date that file was imported.",
    )

    class Meta:
        ordering = ["-event__sample_date", "analyte"]
        verbose_name = "sample result"
        # A finalized water year is closed to change (accounting/locks.py): a
        # result has no date of its own, its event does.
        triggers = [
            finalized_period_lock(
                date_subquery=(
                    '(SELECT e."sample_date" FROM "drinking_sampleevent" e '
                    'WHERE e."id" = {row}."event_id")'
                )
            )
        ]
        constraints = [
            models.CheckConstraint(
                name="drinking_numeric_result_has_no_presence",
                condition=(
                    ~models.Q(result_kind=RESULT_KIND_NUMERIC)
                    | models.Q(presence__isnull=True)
                ),
            ),
            models.CheckConstraint(
                name="drinking_presence_result_has_no_value",
                condition=(
                    ~models.Q(result_kind=RESULT_KIND_PRESENCE_ABSENCE)
                    | (models.Q(result_value__isnull=True) & models.Q(less_than_rl=False))
                ),
            ),
        ]

    def __str__(self):
        if self.result_kind == RESULT_KIND_PRESENCE_ABSENCE:
            shown = {True: "present", False: "absent", None: "—"}[self.presence]
        else:
            shown = f"{self.result_value} {self.unit}".strip()
        return f"{self.analyte}: {shown}"

    def clean(self):
        super().clean()
        if self.result_kind == RESULT_KIND_NUMERIC and self.presence is not None:
            raise ValidationError(
                {"presence": "A numeric result cannot carry a presence/absence value."}
            )
        if self.result_kind == RESULT_KIND_PRESENCE_ABSENCE:
            errors = {}
            if self.result_value is not None:
                errors["result_value"] = (
                    "A presence/absence result cannot carry a numeric value."
                )
            if self.less_than_rl:
                errors["less_than_rl"] = (
                    "The non-detect flag does not apply to a presence/absence "
                    "result — 'absent' is not 'below reporting level'."
                )
            if errors:
                raise ValidationError(errors)


class EnvirofactsCache(models.Model):
    """A raw EPA Envirofacts response, kept on a row so it survives a demo reset.

    Why a real table and not ``django.core.cache``: the cache backend is
    ``DatabaseCache`` on the ``feedback_cache`` table
    (``config/settings/base.py``), and ``createcachetable`` drops and recreates
    it on every demo reset (``scripts/reset-demo.sh``). An onboarding cache has
    to outlive that. ``datasync.models.OpenETCache`` set this precedent for the
    same reason, and this model deliberately mirrors its shape.

    Why the payload is stored VERBATIM and never pre-mapped: caching a mapped
    result would freeze the mapping decisions into the cache, so a
    later mapping bug would survive the code fix until every row expired.
    Storing what EPA sent means a mapping change takes effect on the next read.

    TTL is 30 days by default, matching ``OPENET_CACHE_DAYS``, because SDWIS is
    a periodic federal extract rather than live telemetry. EPA's actual refresh
    cadence is NOT documented — ``epa.gov/enviro/sdwis-model`` 404s — so this is
    a deliberate, overridable choice (``ENVIROFACTS_CACHE_DAYS``) and not a
    claim about how often the federal data changes.
    """

    pwsid = models.CharField("PWSID", max_length=20, db_index=True)
    table_name = models.CharField(
        max_length=40,
        help_text="WATER_SYSTEM | WATER_SYSTEM_FACILITY | GEOGRAPHIC_AREA",
    )
    payload = models.JSONField(help_text="The raw Envirofacts response, verbatim")
    queried_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Envirofacts cache entry"
        verbose_name_plural = "Envirofacts cache entries"
        # One row per (system, table) so update_or_create can never duplicate:
        # a stale entry is refreshed in place, never shadowed by a second row.
        unique_together = [("pwsid", "table_name")]

    def __str__(self):
        return f"{self.pwsid} {self.table_name} @ {self.queried_at:%Y-%m-%d}"

    def is_stale(self, max_age_days=None):
        """Mirrors ``OpenETCache.is_stale``: older than the TTL, in whole days."""
        from django.conf import settings as django_settings
        from django.utils import timezone

        max_days = max_age_days or getattr(
            django_settings, "ENVIROFACTS_CACHE_DAYS", 30
        )
        return (timezone.now() - self.queried_at).days > max_days


# -- 1.3 Production by month and source --------------------------
#
# The record shape 2's operator never had: what the system produced or
# delivered, by month and by source. Two real-world layouts land here --
# the state's eAR export and the operator's own monthly log
# (``drinking/production_import.py``) -- so the type codes below are the
# eAR's own seven, and the units are the eAR's own four.

# Source: the eAR's own TypeCode column, all seven of its codes.
# NonPotableSold ("Non-potable water sold to another PWS") is its own type,
# never folded into NonPotable; any other code is a row error naming it.
PRODUCTION_TYPE_GW = "GW"
PRODUCTION_TYPE_SW = "SW"
PRODUCTION_TYPE_PU = "PU"
PRODUCTION_TYPE_SO = "SO"
PRODUCTION_TYPE_NP = "NP"
PRODUCTION_TYPE_RC = "RC"
PRODUCTION_TYPE_NS = "NS"
PRODUCTION_TYPE_CHOICES = [
    (PRODUCTION_TYPE_GW, "Groundwater"),
    (PRODUCTION_TYPE_SW, "Surface water"),
    (PRODUCTION_TYPE_PU, "Purchased"),
    (PRODUCTION_TYPE_SO, "Sold"),
    (PRODUCTION_TYPE_NP, "Non-potable"),
    (PRODUCTION_TYPE_RC, "Recycled"),
    (PRODUCTION_TYPE_NS, "Non-potable sold"),
]

# Source: the eAR's own "Units of Measure As Reported" column.
PRODUCTION_UNIT_GALLONS = "G"
PRODUCTION_UNIT_MG = "MG"
PRODUCTION_UNIT_AF = "AF"
PRODUCTION_UNIT_CCF = "CCF"
PRODUCTION_UNIT_CHOICES = [
    (PRODUCTION_UNIT_GALLONS, "Gallons"),
    (PRODUCTION_UNIT_MG, "Million gallons"),
    (PRODUCTION_UNIT_AF, "Acre-feet"),
    (PRODUCTION_UNIT_CCF, "Hundred cubic feet (CCF)"),
]

PRODUCTION_PROVENANCE_EAR = "ear_export"
PRODUCTION_PROVENANCE_OPERATOR_LOG = "operator_log"
PRODUCTION_PROVENANCE_TYPED = "typed"
PRODUCTION_PROVENANCE_CHOICES = [
    (PRODUCTION_PROVENANCE_EAR, "State eAR export"),
    (PRODUCTION_PROVENANCE_OPERATOR_LOG, "Operator's monthly log"),
    (PRODUCTION_PROVENANCE_TYPED, "Typed in"),
]

# Conversions to gallons, matching ``surface/diversion_import.py``'s own
# figures exactly. Repeated here rather than imported: ``drinking`` and
# ``surface`` are each independently droppable (core/modules.py's module
# composition rule), so neither module may import from the other, and a
# constant true in both places is worth restating rather than coupling two
# domains over three numbers.
PRODUCTION_GALLONS_PER_ACRE_FOOT = Decimal("325851")
PRODUCTION_GALLONS_PER_MG = Decimal("1000000")
PRODUCTION_GALLONS_PER_CCF = Decimal("748.05")

_TWO_PLACES = Decimal("0.01")


@track_changes()
class SystemProduction(CorrectableRecord):
    """One month's production or delivery, by source type, for a water system.

    D7: shape 2's own gap. The state's eAR export gives one row per
    (PWSID, Year, Month, TypeCode); the operator's own monthly log gives one
    column per source and no PWSID or unit at all. Both land on this one
    table (see ``drinking/production_import.py`` for how each is read).

    ``volume_gallons`` and ``volume_acre_feet`` are computed at save from
    ``volume_as_reported`` and ``unit_as_reported`` -- stored rather than
    derived on read so the year table (``/drinking/production/``) can sum
    and sort without recomputing a conversion per row on every page load.
    """

    system = models.ForeignKey(
        WaterSystem, on_delete=models.CASCADE, related_name="production_records"
    )
    year = models.PositiveSmallIntegerField()
    month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="1 to 12. Null means the year was reported as one figure. The eAR "
        "puts that in the January row, so the importer keeps it as month 1 and sets "
        "annual_in_january.",
    )
    type_code = models.CharField(max_length=2, choices=PRODUCTION_TYPE_CHOICES)
    facility = models.ForeignKey(
        SystemFacility,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="production_records",
        help_text="The source, when the operator's log names one.",
    )
    volume_as_reported = models.DecimalField(max_digits=14, decimal_places=2)
    unit_as_reported = models.CharField(
        max_length=3, choices=PRODUCTION_UNIT_CHOICES
    )
    volume_gallons = models.DecimalField(
        max_digits=18, decimal_places=2, editable=False
    )
    volume_acre_feet = models.DecimalField(
        max_digits=14, decimal_places=2, editable=False
    )
    provenance = models.CharField(
        max_length=20, choices=PRODUCTION_PROVENANCE_CHOICES
    )
    annual_in_january = models.BooleanField(
        verbose_name="January row holds the whole year",
        default=False,
        help_text="This January row stands for the whole year; no other "
        "month of this year and type appears in the file it came from.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["system", "-year", "month", "type_code"]
        # Postgres treats NULL as distinct from NULL in a unique constraint,
        # so this enforces nothing for the common case (facility blank --
        # neither import layout names one). It still stops a genuine
        # double-entry once a facility IS attached, and it documents the
        # key the importer's own dedup query uses
        # (``drinking/production_import.py::commit_rows``), which is the
        # real guard against a duplicate row with no facility.
        constraints = [
            models.UniqueConstraint(
                fields=["system", "year", "month", "type_code", "facility"],
                condition=models.Q(voided_at__isnull=True, replaced_at__isnull=True),
                name="systemproduction_one_current_per_key",
            ),
        ]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(year_month_columns=("year", "month"))]
        verbose_name = "system production"
        verbose_name_plural = "system production"

    def __str__(self):
        month_label = f"{self.month:02d}" if self.month else "year"
        return (
            f"{self.system.pwsid} {self.year}-{month_label} {self.type_code}: "
            f"{self.volume_as_reported} {self.unit_as_reported}"
        )

    def _gallons(self):
        if self.unit_as_reported == PRODUCTION_UNIT_GALLONS:
            return self.volume_as_reported
        if self.unit_as_reported == PRODUCTION_UNIT_MG:
            return self.volume_as_reported * PRODUCTION_GALLONS_PER_MG
        if self.unit_as_reported == PRODUCTION_UNIT_CCF:
            return self.volume_as_reported * PRODUCTION_GALLONS_PER_CCF
        if self.unit_as_reported == PRODUCTION_UNIT_AF:
            return self.volume_as_reported * PRODUCTION_GALLONS_PER_ACRE_FOOT
        raise ValueError(f"Unknown unit_as_reported: {self.unit_as_reported!r}")

    def computed_volumes(self):
        """``(gallons, acre-feet)`` of the reported figure, as ``save`` stores them."""
        gallons = self._gallons().quantize(_TWO_PLACES)
        return gallons, (gallons / PRODUCTION_GALLONS_PER_ACRE_FOOT).quantize(_TWO_PLACES)

    def save(self, *args, **kwargs):
        self.volume_gallons, self.volume_acre_feet = self.computed_volumes()
        super().save(*args, **kwargs)


# -- 1.4 The operator's sampling schedule ----------------------------

SCHEDULE_FREQUENCY_CHOICES = [
    ("daily", "Daily"),
    ("weekly", "Weekly"),
    ("monthly", "Monthly"),
    ("quarterly", "Quarterly"),
    ("annual", "Annual"),
    ("every_3_years", "Every 3 years"),
    ("every_6_years", "Every 6 years"),
    ("every_9_years", "Every 9 years"),
    ("every_10_years", "Every 10 years"),
    ("other", "Other"),
]


@track_changes()
class SamplingSchedule(models.Model):
    """One row of the operator's own sampling checklist.

    **Held, never computed.** ``next_due`` is the date the operator typed. The
    frequency is a label for the row, not an input to arithmetic: nothing here
    adds a month to ``last_done``, because the schedule is the one the state
    set for the system and the operator keeps, and a software-computed date
    that disagreed with it would be a second, wrong schedule. The product
    holds a schedule.

    A row names what is sampled either by ``analyte`` (the platform's own
    vocabulary) or by ``group_label`` (coliform, a siting plan, anything the
    operator's checklist groups), and the form requires one of the two.
    """

    system = models.ForeignKey(
        WaterSystem, on_delete=models.CASCADE, related_name="sampling_schedule"
    )
    sampling_point = models.ForeignKey(
        SamplingPoint, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="schedule_rows",
    )
    analyte = models.ForeignKey(
        Analyte, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="schedule_rows",
    )
    group_label = models.CharField(
        max_length=100, blank=True,
        help_text="What the row covers when it is not one analyte: coliform, "
        "nitrate, chlorine residual, siting plan.",
    )
    # The state's group for the row (INORGANIC, REGULATED VOC, SECONDARY/GP):
    # the analytes sampled together at one visit share it. The list page
    # puts rows with the same point, group, frequency and dates in one visit.
    sample_group = models.CharField(
        "Group", max_length=100, blank=True,
        help_text="The state's group for the row, such as Inorganic or Regulated VOC.",
    )
    frequency = models.CharField(max_length=20, choices=SCHEDULE_FREQUENCY_CHOICES)
    last_done = models.DateField(null=True, blank=True)
    next_due = models.DateField(
        null=True, blank=True,
        help_text="Entered by the operator; never computed from the frequency.",
    )
    # True when the state's file gave the due date as a month only; next_due
    # then holds that month's first day, so the list still sorts by date.
    next_due_is_month = models.BooleanField(
        verbose_name="Next due given as a month", default=False
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Earliest date first, rows with no date last; the list page reads in
        # this order and the overview's one line takes the first dated row.
        ordering = [models.F("next_due").asc(nulls_last=True), "pk"]
        verbose_name = "sampling schedule row"
        verbose_name_plural = "sampling schedule"

    @property
    def label(self):
        """What the row covers, in the operator's words first."""
        if self.group_label:
            return self.group_label
        if self.analyte_id:
            return self.analyte.name
        return "Sampling"

    def __str__(self):
        return f"{self.system.pwsid} {self.label} ({self.get_frequency_display()})"
