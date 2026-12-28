# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Accounting models.

The ledger-and-calculation core of the platform. ReportingPeriod, WaterAccount,
WaterType and WaterAccountParcel define who is accounted and over what span;
AllocationPlan and AllocationCarryover hold the per-zone allocation and the
signed remainder rolled forward between water years. CalculationPlan/CalculationStep
describe the configurable engine that reconciles estimated consumptive use (ET)
against the available supplies, and CalculationRun records each execution of it.
"""
from decimal import Decimal

from django.conf import settings
from django.contrib.gis.db import models
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField
from django.contrib.postgres.fields.ranges import RangeOperators
from django.core.exceptions import ValidationError
from django.db.models import Func
from django.utils import timezone
import pgtrigger

from accounting.locks import finalized_period_lock
from core.history import track_changes
from core.models import SiteConfig


class WaterType(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, unique=True)
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


@track_changes()
class ReportingPeriod(models.Model):
    name = models.CharField(max_length=100)
    start_date = models.DateField()
    end_date = models.DateField()
    is_finalized = models.BooleanField(default=False)
    finalized_at = models.DateTimeField(null=True, blank=True)
    finalized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    notes = models.TextField(blank=True)
    # The year's fingerprint (core/fingerprint.py): the whole-year digest in full,
    # when it was taken, and what it was computed from. Kept when the year is reopened.
    fingerprint = models.CharField("Code", max_length=64, blank=True, default="")
    fingerprint_at = models.DateTimeField("Code issued", null=True, blank=True)
    fingerprint_parts = models.JSONField("Code parts", default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "water year"
        verbose_name_plural = "water years"
        ordering = ["-start_date"]
        constraints = [
            models.CheckConstraint(
                check=models.Q(start_date__lt=models.F("end_date")),
                name="reporting_period_start_before_end",
            ),
            # Reporting periods must not
            # overlap. A ledger row belongs to exactly one period, and the
            # date-containment lookups that resolve "which period is this in"
            # take .first() — with overlapping periods that answer is arbitrary,
            # so a volume could be reported in one period and closed in another.
            # Bounds are INCLUSIVE ("[]"): a period ending 2024-09-30 and the next
            # starting 2024-10-01 are adjacent, not overlapping.
            ExclusionConstraint(
                name="reporting_period_no_overlap",
                expressions=[
                    (
                        Func(
                            models.F("start_date"),
                            models.F("end_date"),
                            models.Value("[]"),
                            function="daterange",
                            output_field=DateRangeField(),
                        ),
                        RangeOperators.OVERLAPS,
                    ),
                ],
            ),
        ]

    def __str__(self):
        return self.name


#: Which real thing an account stands for. Plain labels for
#: the form's select; UNIT_KIND_SENTENCES below builds the identity-card's
#: full sentence ("A farm unit"), which is a different, article-carrying
#: reading of the same value and is not derivable from the option label alone
#: ("Other" takes no article, "water right" needs "A" not "An").
UNIT_KIND_CHOICES = [
    ("farm_unit", "Farm unit"),
    ("place_of_use", "Place of use"),
    ("water_right", "Water right"),
    ("other", "Other"),
]

UNIT_KIND_SENTENCES = {
    "farm_unit": "A farm unit",
    "place_of_use": "A place of use",
    "water_right": "A water right",
    "other": "Other",
}


# The verification key is a credential-shaped value that moves no figure;
# history is readable by everyone signed in, so it is never copied there.
@track_changes(exclude=("verification_key",))
class WaterAccount(models.Model):
    STATUS_CHOICES = [
        ("active", "Active"),
        ("inactive", "Inactive"),
        ("suspended", "Suspended"),
    ]

    name = models.CharField(max_length=200)
    account_number = models.CharField(max_length=50, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="active")
    contact_name = models.CharField(max_length=200, blank=True)
    contact_email = models.EmailField(blank=True)
    verification_key = models.CharField(max_length=100, blank=True)
    # Which real thing this account stands for, and how it
    # is delivered. `unit_kind` is nullable at the model (accounts predating
    # this field, and any future bulk-import path that does not set it) but
    # REQUIRED on the create/edit forms (WaterAccountForm.__init__).
    unit_kind = models.CharField(
        "account type",
        max_length=20,
        choices=UNIT_KIND_CHOICES,
        null=True,
        blank=True,
        help_text="Choose what this account represents: a farm unit that "
        "holds use areas, a place of use under a water right, the water right "
        "itself, or Other.",
    )
    # `delivery_pod` (a point of diversion) is NOT a field here. `accounting`
    # is schema-resident and `surface` is truly removable, so a column here
    # pointing into `surface` would dangle on every deployment without it and
    # `migrate` would die building the graph (rule 1, `core/modules.py`) --
    # the same fault Task 1 hit with `Parcel.irrigation_method`, and
    # `SCHEMA_EXCEPTIONS` cannot excuse it because `surface`'s tables actually
    # go. The link lives instead on `surface.WaterAccountDeliveryPoint`, one
    # row per account, pointing `surface` -> `accounting`, a direction
    # `surface.requires` already declares.
    #
    # `delivery_well` CAN live here: `wells` is schema-resident, so its tables
    # exist in every configuration and the reference cannot dangle. Declaring
    # `wells` in `accounting.requires` would force every accounting deployment
    # to carry the Wells module (shape 1 has `accounting` and `surface` with
    # no `wells` at all), which is exactly the single-agency-type
    # assumption the platform is built to avoid -- so this arrow is a SCHEMA_EXCEPTIONS record instead,
    # the same shape as `drinking.SystemFacility.well`.
    delivery_well = models.ForeignKey(
        "wells.Well",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="delivery_accounts",
        help_text="Choose the well that delivers water to this account, if it "
        "has one. An account takes its water from a point of diversion or a "
        "well, never both.",
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        """Extra guard against both delivery paths at once.

        The form is the entry boundary and carries this same check against
        the submitted data (`WaterAccountForm.clean`) -- a DB check
        constraint can't span the two tables `delivery_well` (here) and
        `WaterAccountDeliveryPoint` (`surface`) live in, so this is the
        model-level half for any caller that saves outside the form (the
        admin site, among others). Guarded, function-scope import: `surface`
        is optional and truly removable, so this must not run at
        module scope.
        """
        super().clean()
        if self.delivery_well_id and self.pk:
            from core.modules import is_enabled

            if is_enabled("surface"):
                from surface.models import WaterAccountDeliveryPoint

                if WaterAccountDeliveryPoint.objects.filter(account_id=self.pk).exists():
                    raise ValidationError(
                        {
                            "delivery_well": "An account can take its water "
                            "from a point of diversion or a well, not both."
                        }
                    )

    def unit_kind_sentence(self):
        """'A farm unit', 'A place of use', 'A water right', 'Other', or
        'Not stated' -- the identity card's leading clause."""
        if not self.unit_kind:
            return "Not stated"
        return UNIT_KIND_SENTENCES.get(self.unit_kind, self.get_unit_kind_display())

    def __str__(self):
        return f"{self.account_number} - {self.name}"


@track_changes()
class WaterAccountParcel(models.Model):
    water_account = models.ForeignKey(WaterAccount, on_delete=models.CASCADE)
    parcel = models.ForeignKey("parcels.Parcel", on_delete=models.CASCADE)
    reporting_period = models.ForeignKey(
        ReportingPeriod, on_delete=models.SET_NULL, null=True, blank=True
    )
    added_date = models.DateField(auto_now_add=True)
    removed_date = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "account use area"
        verbose_name_plural = "account use areas"
        unique_together = [("water_account", "parcel", "reporting_period")]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(period_column="reporting_period_id")]

    def __str__(self):
        return f"{self.water_account} - {self.parcel}"

    def other_account_link(self):
        """Another account's link to this field that is still in force when this one begins.

        A field that left another account on the day this link begins is a hand-over,
        not an overlap.

        A link has no start date of its own: it begins the day it was typed.
        """
        if not self.parcel_id:
            return None
        from django.utils import timezone

        begins = self.added_date or timezone.localdate()
        others = (
            WaterAccountParcel.objects.filter(parcel_id=self.parcel_id)
            .exclude(water_account_id=self.water_account_id)
            .exclude(pk=self.pk)
            .select_related("water_account")
        )
        for other in others:
            if other.removed_date is None or other.removed_date > begins:
                return other
        return None

    def clean(self):
        super().clean()
        other = self.other_account_link()
        if other is not None:
            raise ValidationError(
                f"{self.parcel} is already in water account {other.water_account.account_number}."
            )


@track_changes()
class AllocationPlan(models.Model):
    # Left blank on the New allocation form; ``save`` fills it from the zone,
    # water type and water year, so the admin and ``__str__`` still read.
    name = models.CharField(max_length=200, blank=True)
    zone = models.ForeignKey("geography.Zone", on_delete=models.CASCADE)
    water_type = models.ForeignKey(WaterType, on_delete=models.CASCADE)
    reporting_period = models.ForeignKey(ReportingPeriod, on_delete=models.CASCADE)
    allocation_acre_feet = models.DecimalField(
        max_digits=12, decimal_places=4, verbose_name="Allocation (AF)"
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "allocation"
        verbose_name_plural = "allocations"
        unique_together = [("zone", "water_type", "reporting_period")]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(period_column="reporting_period_id")]

    def default_name(self):
        """"<zone> <water type>, <water year>", cut to the column's length."""
        return f"{self.zone.name} {self.water_type.name.lower()}, {self.reporting_period.name}"[:200]

    def save(self, *args, **kwargs):
        if not self.name:
            self.name = self.default_name()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


@track_changes()
class CalculationPlan(models.Model):
    """A named, config-as-data recipe for deriving net consumptive use.

    Mirrors the standards.ObservedProperty controlled-vocabulary pattern: the
    methodology lives in rows an agency can tune from a screen
    rather than in code. Single-tenant, so exactly one plan is active at a time.
    The ordered, enabled CalculationStep rows are walked by
    accounting.calculation.evaluate_chain.
    """

    name = models.CharField(max_length=200)
    # Reserved for future per-water-type scoping.
    water_type = models.ForeignKey(
        WaterType,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="OpenH2O reads it only for this administration site's list of "
        "calculation plans, so changing it does not affect any calculation.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    @classmethod
    def active(cls):
        """Return the active plan (single-tenant: the first is_active), or None."""
        return cls.objects.filter(is_active=True).order_by("id").first()


@track_changes()
class CalculationStep(models.Model):
    """One ordered operation in a CalculationPlan's chain.

    step_type names a primitive in accounting.steps.STEP_REGISTRY. config holds
    that primitive's per-step knobs (model/variable, floor, bank, ...). Disabled
    steps are skipped by the evaluator, so a contested step can be seeded
    but left off until an agency turns it on.
    """

    STEP_TYPE_CHOICES = [
        ("et_gross", "Gross ET"),
        ("subtract_effective_precip", "Subtract effective precipitation"),
        ("subtract_surface_water", "Subtract delivery × irrigation efficiency"),
        ("clamp_floor", "Lowest remainder"),
    ]

    plan = models.ForeignKey(
        CalculationPlan, on_delete=models.CASCADE, related_name="steps"
    )
    order = models.PositiveIntegerField()
    step_type = models.CharField(max_length=40, choices=STEP_TYPE_CHOICES)
    config = models.JSONField(default=dict, blank=True)
    enabled = models.BooleanField(default=True)
    # Human-readable name for the audit trail.
    label = models.CharField(
        max_length=200,
        help_text="The step's name, shown and edited on Methodology Settings as "
            "\"Step name\". The code after \"settings\" on the calculation "
            "page's Methodology line is built from the switched-on steps and "
            "their settings but not their names, so a rename leaves it "
            "unchanged and months calculated before and after can carry the "
            "same code.",
    )

    class Meta:
        ordering = ["plan", "order"]
        unique_together = [("plan", "order")]

    def __str__(self):
        return f"{self.order}. {self.label}"


@track_changes()
class AllocationCarryover(models.Model):
    """A closed water year's leftover (or over-drawn) budget, rolled forward.

    At the end of a water year an agency's zone budget is rarely hit exactly: a
    surplus (allocation > usage) should carry FORWARD into the next year, and an
    overdraw (usage > allocation) becomes a DEBT borrowed against it. This row is
    that signed remainder, stored at the grain budgets actually live at —
    ``(zone, water_type, water_year)`` — so it needs no synthetic per-parcel
    split. ``amount_af`` is SIGNED: positive is surplus, negative is debt. One
    number, never a surplus and a debt at once (carryover_math.net_carryover).

    ``water_year`` is the year this carry-over applies TO (the opening balance it
    contributes to), labelled by the calendar year that year ENDS in — so a
    rollover of the closed WY ending 2025 writes rows with ``water_year=2026``.
    ``source_water_year`` records the closed year it was derived from (provenance
    for the audit trail). ``depreciation_rate`` / ``expires_period``
    let a carried-forward surplus age or lapse on the same
    levers — the decay itself is never re-derived here, it delegates to
    carryover_math.available_with_carryover (which delegates to banking_math).

    Idempotent like the rest of the engine: rollover_allocations does
    delete-then-insert per ``(zone, water_type, water_year, origin)`` so
    re-running never double-banks. The unique_together makes a stray duplicate
    impossible.

    ``origin`` marks what KIND of row this is. The
    historic rollover rows are ``allocation_carryover`` (the default, so existing
    rows keep their meaning). The GSA-level *basin recharge pool* — recharge that
    physically infiltrates the shared aquifer but belongs to no single parcel —
    lands here too, split by source so each contributor can reset its own slice
    idempotently without clobbering the other's:

    * ``basin_recharge_pool`` — managed recharge from a spreading basin (the
      seeder owns it: it deletes-then-redeposits its rows each run).
    * ``conveyance_seepage_pool`` — water a canal loses to seepage on its way to
      the fields (the canal split owns it: a per point-and-month delta
      against ``surface.CanalMonthLoss`` so a re-run never double-deposits).

    The pool origins are summed for display/recovery (``zone_carryover`` adds
    every origin of a zone-year); keeping them as separate rows is purely so
    re-seeding managed recharge can't wipe the engine's incidental total, or
    either of them the canal's seepage (and vice-versa).
    """

    ORIGIN_CHOICES = [
        ("allocation_carryover", "Allocation carryover"),
        ("basin_recharge_pool", "Basin recharge pool (managed)"),
        ("conveyance_seepage_pool", "Seepage pool (canal)"),
    ]

    zone = models.ForeignKey("geography.Zone", on_delete=models.CASCADE)
    water_type = models.ForeignKey(WaterType, on_delete=models.CASCADE)
    water_year = models.PositiveIntegerField(
        help_text="On a year-end allocation carryover row, the water year it is "
        "brought into as its opening balance; on a basin recharge pool or canal "
        "seepage pool row, the water year the recharge or seepage happened in. Named "
        "by the calendar year it ends in.",
    )
    # Provenance for the audit trail: normally water_year - 1.
    source_water_year = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="On a carryover row, the closed water year it came from, normally "
        "the year before the Water year. Blank on a pool row.",
    )
    amount_af = models.DecimalField(
        verbose_name="Amount (AF)",
        max_digits=12,
        decimal_places=4,
        help_text="In acre-feet. On a carryover row, positive is a surplus carried "
        "forward and negative is a debt borrowed against the Water year; on a pool "
        "row, it is the water deposited to the basin's pool.",
    )
    depreciation_rate = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal("0"),
        help_text="Per-period geometric decay of a carried-forward surplus; 0 means "
        "no decay. A debt is never depreciated.",
    )
    expires_period = models.CharField(
        max_length=7,
        null=True,
        blank=True,
        help_text="Month at or after which the carried surplus expires, as YYYY-MM. "
        "Blank means it never expires.",
    )
    origin = models.CharField(
        max_length=24,
        choices=ORIGIN_CHOICES,
        default="allocation_carryover",
        help_text="What kind of row this is: a year-end allocation carryover, or "
        "a GSA basin recharge pool or a canal seepage pool.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-water_year", "zone", "water_type"]
        # ``origin`` is part of the key so a zone-year can hold BOTH a rollover
        # carryover AND its basin-pool rows without colliding.
        unique_together = [("zone", "water_type", "water_year", "origin")]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(water_year_column="water_year")]
        verbose_name = "Allocation carryover"
        verbose_name_plural = "Allocation carryovers"

    def __str__(self):
        return (
            f"{self.zone} {self.water_type.code} WY{self.water_year}: "
            f"{self.amount_af} AF"
        )


@track_changes()
class AccountCredit(models.Model):
    """Water added to, or owed by, one water account for one water year.

    ``water_year`` is the year the row applies to, labelled by the year it ends
    in (as ``AllocationCarryover``). ``amount_af`` is signed. A row is written by
    one source, named in ``source_key``, so that source can clear and rewrite its
    own rows without touching another's. The account page lists ``description``
    as a line under the allocation.
    """

    ORIGIN_CHOICES = [
        ("carried_forward", "Carried forward"),
        ("managed_recharge", "Managed recharge"),
        ("canal_seepage", "Canal seepage"),
    ]

    water_account = models.ForeignKey(WaterAccount, on_delete=models.CASCADE, related_name="credits")
    water_type = models.ForeignKey(WaterType, on_delete=models.CASCADE)
    water_year = models.PositiveIntegerField(
        help_text="The year this applies to, named by the year it ends in."
    )
    origin = models.CharField(max_length=24, choices=ORIGIN_CHOICES)
    amount_af = models.DecimalField(
        verbose_name="Amount (AF)",
        max_digits=12,
        decimal_places=4,
        help_text="Signed amount in acre-feet. Positive adds water, negative is water owed.",
    )
    source_key = models.CharField(
        max_length=120,
        help_text="Names what wrote this row, so it can replace its own rows.",
    )
    description = models.CharField(max_length=300, help_text="The line the account page shows.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["water_year", "water_account", "origin", "source_key"]
        indexes = [models.Index(fields=["water_account", "water_year"])]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [finalized_period_lock(water_year_column="water_year")]

    def __str__(self):
        return f"{self.water_account} {self.water_type.code} WY{self.water_year}: {self.amount_af} AF"


@track_changes()
class CalculationRun(models.Model):
    """The reconstructable audit record for one `calculated` ledger row.

    Persisted once per (parcel, period) by run_calculations for every ET-bearing
    parcel. It is NOT 1:1 with a calculated ledger row: a parcel
    WITH a well still gets both (run + a calculated groundwater row), but a no-well
    parcel gets a run with NO calculated row — its residual is recorded as
    ``unmet_demand_af`` with ``residual_disposition="unmet_demand"`` instead of a
    phantom groundwater extraction. A parcel skipped for no ET still gets neither.
    The run captures net consumptive use (the source-agnostic spine), the gross-ET
    starting magnitude, what each
    subtraction step removed (effective precip, surface water),  the final billable
    magnitude, and ``breakdown`` — the evaluate_chain per-step list stored VERBATIM
    so "How was this calculated?" can replay the gross->net waterfall without
    re-deriving anything. Decimal(4dp) throughout to match the ledger's quantize;
    a float column would reintroduce the drift the engine was built to avoid.

    One run for each (parcel, period), held by the database (``one_run_per_use_area_month``).
    The runner already keeps one by comparing with the stored run in a transaction, but
    ``run_calculations`` started by hand takes no lock, so two at once could each save one,
    and the ledger's charged groundwater would then read whichever is newer.

    Three provenance fields (methodology_plan_id, methodology_plan_name,
    config_hash) — an immutable snapshot of the CalculationPlan in force at run
    time, so the filed number can name the recipe that made it even after the live
    plan is edited or deleted. They are copied values, deliberately NOT a FK, for
    exactly that durability.
    """

    parcel = models.ForeignKey("parcels.Parcel", on_delete=models.CASCADE)
    period = models.CharField(max_length=7, help_text="Month, as YYYY-MM.")
    # P1-5 (math eval 2026-07-18 item 6): the real date behind the "YYYY-MM"
    # string, so period selection is DATE membership instead of a lexical string
    # range. `period` stays the stable display/URL key (the audit drill-down is
    # keyed on (parcel_id, period)); this is the queryable form. Derived in
    # save() — never set it by hand.
    # Derived from period; do not set directly.
    period_start = models.DateField(
        null=True,
        blank=True,
        editable=False,
        db_index=True,
        help_text="The first day of the period's month.",
    )
    # The chain's starting gross ET magnitude.
    gross_et_af = models.DecimalField(
        verbose_name="Crop ET (AF)",
        max_digits=12,
        decimal_places=4,
        help_text="The use area's gross ET for the month, in acre-feet, as a positive "
        "number; the month's calculation starts from it. The calculation records 0 "
        "for a month the use area is fallow.",
    )
    effective_precip_af = models.DecimalField(
        verbose_name="Effective precipitation (AF)",
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="Effective precipitation subtracted (AF); blank if no precipitation "
        "step ran.",
    )
    surface_water_af = models.DecimalField(
        verbose_name="Surface water counted against ETAW (AF)",
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="Surface water subtracted (AF); blank if no surface-water step ran. "
        "It is the part of the canal delivery the crop could use: the delivery times "
        "the use area's irrigation efficiency.",
    )
    surface_delivered_af = models.DecimalField(
        verbose_name="Delivered (AF)",
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="Recorded delivery for the month (AF), before the use area's "
        "efficiency is applied. Blank when no surface-water step ran.",
    )
    surface_efficiency = models.DecimalField(
        max_digits=4,
        decimal_places=3,
        null=True,
        blank=True,
        help_text="The use-area efficiency factor applied to this run's surface "
        "delivery. Blank when no surface-water step ran or the month had no delivery.",
    )
    over_delivery_af = models.DecimalField(
        verbose_name="Surface water in excess of ETAW (AF)",
        max_digits=12,
        decimal_places=4,
        default=Decimal("0"),
        help_text="The month's canal water the crop could use beyond what it needed "
        "after rain, whichever steps the calculation plan has switched on. "
        "The engine writes no ledger row for it, so the amount is recorded here only. "
        "0 on a run with no over-delivery.",
    )
    # SiteConfig.over_delivery_treatment, read once at compute time and not re-read (the
    # same rule that protects gw_extracted_af).
    over_delivery_treatment = models.CharField(
        max_length=20,
        choices=SiteConfig.OVER_DELIVERY_TREATMENT_CHOICES,
        default="not_credited",
        help_text="The Delivery Settings choice in force when this run was written "
        "for surface water in excess of ETAW (Not credited to anyone, or Shown on the "
        "use area's page as its own line). A later change does not affect this run "
        "until the month is calculated again.",
    )
    # A source-agnostic quantity: the two 'net consumptive use' senses are not the same
    # number.
    net_consumptive_use_af = models.DecimalField(
        verbose_name="ETAW (AF)",
        max_digits=12,
        decimal_places=4,
        default=Decimal("0"),
        help_text="Gross ET minus effective precipitation for the month, in acre-feet "
        "(net consumptive use); it can be negative, as in a fallow month with rain. "
        "Unlike ETAW met by groundwater, it does not subtract surface water, and it "
        "is recorded whatever the use area's supply.",
    )
    # The ET - precip - surface residual. A metered use area carries an authoritative
    # meter reading that owns its groundwater.
    residual_disposition = models.CharField(
        max_length=20,
        choices=[
            # The calculated row this disposition writes carries the CONSUMED
            # amount (final_af), never the extracted one; gw_extracted_af below
            # is a separate, derived figure. "(estimated)" names what the two
            # groundwater fields on this run both are: an ET-based estimate,
            # not a meter.
            ("groundwater", "ETAW met by groundwater (estimated)"),
            ("unmet_demand", "Unmet demand / unallocated"),
            ("metered", "Metered extraction (authoritative)"),
        ],
        default="groundwater",
        help_text="What OpenH2O did with the ET left after precipitation and surface "
        "water. ETAW met by groundwater (estimated): entered on the Use Ledger, as "
        "there is a well; Unmet demand / unallocated: not entered, as there is no "
        "well; Metered extraction (authoritative): not entered, as the meter reading "
        "is the groundwater record.",
    )
    # final_af / groundwater_application_efficiency at compute time, never re-derived
    # from a setting that may have moved since. Never a phantom extraction on a no-well
    # run.
    gw_extracted_af = models.DecimalField(
        verbose_name="Groundwater extraction, estimated (AF)",
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="What the use area is estimated to have pumped, worked out as ETAW "
        "met by groundwater divided by the groundwater application efficiency; its "
        "account's budget is charged this figure. Blank on a metered run or a run "
        "with no well; 0 when ETAW met by groundwater is 0.",
    )
    groundwater_application_efficiency = models.DecimalField(
        max_digits=4,
        decimal_places=3,
        null=True,
        blank=True,
        help_text="The irrigation efficiency used for the estimated extraction, as it "
        "stood when the run was calculated: the use area's irrigation method that "
        "month, or the Delivery Settings default if there is none. Blank on a metered "
        "run or a run with no well.",
    )
    # Stores the same 'method' / 'agency' values the surface step records as its
    # efficiency_source.
    groundwater_efficiency_source = models.CharField(
        max_length=10,
        blank=True,
        default="",
        choices=[
            ("method", "The use area's irrigation method"),
            ("agency", "Delivery Settings default"),
        ],
        help_text="Where the groundwater application efficiency came from: The use "
        "area's irrigation method, or Delivery Settings default. Blank when that "
        "efficiency is blank.",
    )
    # gw_extracted_af minus final_af. Feeds parcel_mass_balance's own output term of the
    # same name so an estimated use-area year still closes.
    deep_percolation_gw_af = models.DecimalField(
        verbose_name="Infiltration of applied groundwater (AF)",
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="This field is the pumped part of Infiltration of applied water for a use "
        "area with a well and no meter reading: the run's estimated extraction less "
        "ETAW met by groundwater, in acre-feet. It is blank on a metered run and on a"
        " run with no well. The account's groundwater budget is charged the full "
        "estimated extraction.",
    )
    unmet_demand_af = models.DecimalField(
        verbose_name="Water use recorded, no supply reported (AF)",
        max_digits=12,
        decimal_places=4,
        default=Decimal("0"),
        help_text="Positive shortfall (ET − precip − surface) on a use area with no "
        "well: under-irrigation or a surface-allocation error. Recorded explicitly, "
        "never written as a calculated groundwater row.",
    )
    # Equals -ledger.amount_acre_feet on an estimated run.
    final_af = models.DecimalField(
        verbose_name="ETAW met by groundwater (AF)",
        max_digits=12,
        decimal_places=4,
        help_text="The ET left after effective precipitation and the part of the "
        "canal delivery the crop could use, as the calculation plan worked it out. "
        "Residual disposition says whether this amount reached the Use Ledger. If it "
        "is ETAW met by groundwater (estimated), the month's calculated entry holds "
        "it with the opposite sign; otherwise the run did not write one.",
    )
    # The evaluate_chain per-step list, stored verbatim.
    breakdown = models.JSONField(
        default=list,
        help_text="One record for each calculation plan step that ran, in order: the "
        "step's name and type, the amount in and out, and its details, stored as the "
        "calculation produced them.",
    )
    # Snapshot of the CalculationPlan id.
    methodology_plan_id = models.PositiveIntegerField(
        verbose_name="Methodology plan number",
        null=True,
        blank=True,
        help_text="The number of the calculation plan that was active when this run "
        "was calculated; the methodology plan is the calculation plan.",
    )
    methodology_plan_name = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="The name of the calculation plan that was active when this run was "
        "calculated; the run's own page shows it after \"Methodology\".",
    )
    # sha256[:12] of the ordered enabled steps + config: the methodology fingerprint.
    config_hash = models.CharField(
        max_length=12,
        blank=True,
        default="",
        help_text="A 12-character code made from the plan's enabled steps, in order, "
        "with their settings but not their names; runs with the same code used the "
        "same steps and settings. The run's own page shows it after \"settings\" in the "
        "Methodology line.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["parcel", "period"], name="one_run_per_use_area_month"
            ),
        ]
        # A finalized water year is closed to change (accounting/locks.py).
        triggers = [
            finalized_period_lock(
                date_column="period_start", fallback_month_text_column="period"
            )
        ]

    @staticmethod
    def period_to_date(period):
        """"YYYY-MM" → the first day of that month, or None if unparseable."""
        import datetime as dt

        try:
            year, month = str(period).split("-")
            return dt.date(int(year), int(month), 1)
        except (ValueError, AttributeError):
            return None

    def save(self, *args, **kwargs):
        # Keep period_start in lockstep with period. Derived here rather than
        # left to callers so no write path can produce a run that the date-based
        # period queries cannot see (a silently invisible parcel-month).
        self.period_start = self.period_to_date(self.period)
        if "update_fields" in kwargs and kwargs["update_fields"] is not None:
            fields = set(kwargs["update_fields"])
            if "period" in fields:
                fields.add("period_start")
                kwargs["update_fields"] = fields
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.parcel} {self.period} → {self.final_af} AF"


class CalculationRequest(models.Model):
    """One request to calculate some months, and what came of it.

    The record the calculation leaves behind: who asked (a person pressing the
    button, the nightly schedule, a saved diversion record, or a technician at
    the command line), which months, and in plain words how it went. The period
    page and Site Health read it; ``accounting.engine_run`` writes it.

    Deliberately NOT tracked by the change history: it is itself the log of
    what ran, and it is never part of a figure. ``error_detail`` is for an
    administrator only and is never shown to a viewer.
    """

    TRIGGER_CHOICES = [
        ("screen", "A person pressed the button"),
        ("schedule", "The nightly schedule"),
        ("diversion_saved", "A diversion record was saved"),
        ("ledger_saved", "A delivery record was saved"),
        ("record_voided", "A record was voided"),
        ("record_corrected", "A record was corrected"),
        ("command", "The command line"),
    ]
    STATUS_CHOICES = [
        ("queued", "Waiting to start"),
        ("running", "Running"),
        ("succeeded", "Finished"),
        ("finished_with_notes", "Finished, with notes"),
        ("failed", "Stopped"),
    ]

    requested_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    trigger = models.CharField(max_length=20, choices=TRIGGER_CHOICES, default="command")
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    reporting_period = models.ForeignKey(
        ReportingPeriod,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="calculation_requests",
    )
    months = models.JSONField(
        default=list,
        blank=True,
        help_text='The months to calculate, oldest first, each as "YYYY-MM". '
        "Rewritten to the months calculated when the request runs.",
    )
    months_done = models.PositiveIntegerField(
        default=0,
        help_text="How many of the months have been calculated and saved so far.",
    )
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default="queued")
    outcome = models.TextField(
        blank=True,
        help_text="One or two plain sentences for a person: what happened.",
    )
    notes = models.JSONField(
        default=list,
        blank=True,
        help_text="Plain sentences for a person reading the outcome, one per "
        "thing worth knowing: months left out until their data arrives, own "
        "delivery records that add up to more than the headgate, canal water "
        "left over.",
    )
    error_detail = models.TextField(
        blank=True,
        help_text="Exception, month and the end of the traceback. For an "
        "administrator only; never shown to a viewer.",
    )
    override_reason = models.CharField(
        max_length=500,
        blank=True,
        help_text="Set only when an administrator's correction or void in a "
        "finalized year started this run: the reason they typed. The run then "
        "recalculates the finalized month through the recorded override, and "
        "every change it writes carries this reason in Change history.",
    )

    class Meta:
        ordering = ["-requested_at", "-pk"]
        indexes = [models.Index(fields=["status", "requested_at"])]

    def __str__(self):
        return f"Calculation request {self.pk}: {self.status}"


#: Why an update to a filed-figures record or one of its rows is refused, in the
#: database: a record of the figures as they stood is never edited.
STATEMENT_NEVER_UPDATED = "never_updated"


@track_changes()
class PeriodStatement(models.Model):
    """The figures of one water year as they stood on one day (``accounting.statements``).

    Finalizing a year writes one (``filed``, or ``restated`` when the year was
    filed before). Its rows are the figures
    the pages print, read off the same functions the pages call. A record is
    never changed after it is written, and reopening the year keeps it.
    """

    KIND_CHOICES = [
        ("filed", "Filed"),
        ("restated", "Restated"),
    ]

    period = models.ForeignKey(
        ReportingPeriod,
        on_delete=models.PROTECT,
        related_name="statements",
        verbose_name="water year",
    )
    kind = models.CharField("kind of record", max_length=24, choices=KIND_CHOICES)
    taken_at = models.DateTimeField("recorded", default=timezone.now)
    # PROTECT: the record is never edited, so the person cannot be blanked out of it. Deleting
    # their login is refused with the records that keep it; Deactivate retires a login.
    taken_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
        verbose_name="recorded by",
    )
    note = models.TextField("words with the record", blank=True)

    class Meta:
        ordering = ["taken_at", "pk"]
        verbose_name = "filed figures record"
        verbose_name_plural = "filed figures records"
        triggers = [
            # A finalized water year is closed to change (accounting/locks.py).
            finalized_period_lock(period_column="period_id"),
            # A record of the figures as they stood is never edited, not even
            # through the recorded door (``override`` switches off the lock
            # trigger above and no other).
            pgtrigger.Protect(name=STATEMENT_NEVER_UPDATED, operation=pgtrigger.Update),
        ]

    def __str__(self):
        return f"{self.period.name}, {self.get_kind_display().lower()} {self.taken_at:%Y-%m-%d}"


#: Every figure a statement keeps: ``(key, the words a screen prints)``. One fixed tuple; a
#: row's ``figure`` is one of these keys. A credit's words are its own description, kept on
#: the row (``detail``).
STATEMENT_FIGURES = (
    ("crop_et", "Crop ET"),
    ("surface_delivered", "Surface water delivered"),
    ("groundwater_extraction", "Groundwater extraction"),
    ("effective_precipitation", "Effective precipitation"),
    ("supplies", "Supplies"),
    ("uses", "Uses"),
    ("water_not_consumed", "Infiltration of applied water"),
    ("balance", "Balance"),
    ("allocation", "Allocation"),
    ("carryover", "Carry-over"),
    ("available", "Available"),
    ("credit", "Credit"),
    ("used", "Groundwater budget used"),
    ("remaining", "Groundwater budget remaining"),
    ("delivered", "Delivered"),
)


@track_changes()
class PeriodStatementRow(models.Model):
    """One figure of a :class:`PeriodStatement`: a place, a month or the year, a figure and its value.

    ``period`` repeats the record's own water year so the lock trigger can read
    the row's own column. ``value`` is empty for a figure the page prints as a
    dash. ``method`` names the calculation method and settings code of the run a
    run-derived figure came from, where one method applies; ``detail`` holds what
    the figure key does not say (an account credit's own description).
    """

    SCOPE_CHOICES = [
        ("site", "District"),
        ("account", "Account"),
        ("use_area", "Use area"),
        ("zone", "Zone"),
    ]

    statement = models.ForeignKey(
        PeriodStatement,
        on_delete=models.PROTECT,
        related_name="rows",
        verbose_name="filed figures record",
    )
    period = models.ForeignKey(
        ReportingPeriod,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="water year",
    )
    scope = models.CharField("kind of place", max_length=12, choices=SCOPE_CHOICES)
    scope_id = models.PositiveBigIntegerField("place number", null=True, blank=True)
    scope_name = models.CharField("place name", max_length=300, blank=True)
    month = models.DateField("month it covers", null=True, blank=True)
    figure = models.CharField("kind of figure", max_length=40, choices=STATEMENT_FIGURES)
    value = models.DecimalField(
        "amount (AF)", max_digits=12, decimal_places=4, null=True, blank=True
    )
    method = models.CharField("calculation plan used", max_length=260, blank=True)
    detail = models.CharField("description", max_length=300, blank=True)

    class Meta:
        ordering = ["pk"]
        indexes = [models.Index(fields=["statement", "scope", "scope_id"])]
        verbose_name = "filed figure"
        verbose_name_plural = "filed figures"
        triggers = [
            finalized_period_lock(period_column="period_id"),
            pgtrigger.Protect(name=STATEMENT_NEVER_UPDATED, operation=pgtrigger.Update),
        ]

    def __str__(self):
        return f"{self.scope_name or self.get_scope_display()}: {self.get_figure_display()}"
