# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Conformance vocabulary: the canonical observed-property registry.

This is the linchpin of v1.3. ``ObservedProperty`` is the controlled vocabulary
that maps every real-world measured thing (stream discharge, depth to
groundwater, reservoir storage, ...) to its USGS parameter code, EPA WQX
CharacteristicName, and UCUM unit. ``SourceParameter`` is the crosswalk that
records, for each data source, how that source's own native code
(``PARAMETER_MAP`` key) maps onto a canonical concept.

Promoted here from the runtime label helper in
``datasync/adapters/registry.py``, which only carried a
display name + unit and which nothing in the database referenced. Publishing layers (a
SensorThings API, Frictionless/WaDE exports) are to read measurement vocabulary
from this registry.
"""

from django.db import models


class ObservedProperty(models.Model):
    """One row per real-world measured concept (the canonical vocabulary)."""

    key = models.SlugField(
        unique=True,
        max_length=100,
        help_text="Stable machine key, for example groundwater_level_depth or "
        "discharge.",
    )
    name = models.CharField(
        max_length=200,
        help_text="The name people read for the measured property, for example Depth "
        "to Groundwater.",
    )
    usgs_pcode = models.CharField(
        "USGS parameter code",
        max_length=10,
        blank=True,
        help_text="5-digit USGS parameter code, for example 72019. Blank where no "
        "USGS code with the concept's unit exists (reservoir flows, ET).",
    )
    wqx_characteristic_name = models.CharField(
        "WQX characteristic name",
        max_length=255,
        blank=True,
        help_text="EPA WQX CharacteristicName.",
    )
    ucum_unit = models.CharField(
        "UCUM unit",
        max_length=50,
        blank=True,
        help_text="UCUM unit code (unitsofmeasure.org), for example [cft_i]/s, [ft_i] "
        "or Cel.",
    )
    description = models.TextField(blank=True)
    definition_url = models.URLField(
        blank=True,
        help_text="Optional canonical definition link.",
    )

    class Meta:
        ordering = ["key"]
        verbose_name = "Observed Property"
        verbose_name_plural = "Observed Properties"

    def __str__(self):
        return f"{self.name} ({self.key})"

    def is_publishable(self) -> bool:
        """
        True when the property carries both a USGS pcode and a UCUM unit.

        The full publish-readiness predicate: a publisher must refuse to
        serialize a property where this is False. Note the conformance audit
        (``check_conformance``) gates on UCUM for ALL properties but treats a
        blank pcode as a known, non-blocking exception, because several real
        concepts (reservoir flows, ET) legitimately have no USGS code.
        """
        return bool(self.usgs_pcode and self.ucum_unit)


class SourceParameter(models.Model):
    """Crosswalk: a data source's native code → a canonical ObservedProperty."""

    # Adapter code.
    source_code = models.CharField(
        max_length=50,
        help_text="The data source's code in OpenH2O, such as usgs, cdec or dwr_wdl.",
    )
    # The PARAMETER_MAP dict key.
    parameter_code = models.CharField(
        max_length=50,
        help_text="The data source's own code for the parameter.",
    )
    observed_property = models.ForeignKey(
        ObservedProperty,
        on_delete=models.PROTECT,
        related_name="source_parameters",
    )
    # From PARAMETER_MAP name.
    native_name = models.CharField(
        max_length=200,
        blank=True,
        help_text="The data source's own name for the parameter.",
    )
    # From PARAMETER_MAP unit.
    native_unit = models.CharField(
        max_length=50,
        blank=True,
        help_text="The data source's own unit for the parameter.",
    )

    class Meta:
        ordering = ["source_code", "parameter_code"]
        unique_together = [("source_code", "parameter_code")]
        verbose_name = "Source Parameter"
        verbose_name_plural = "Source Parameters"

    def __str__(self):
        return f"{self.source_code}:{self.parameter_code} → {self.observed_property.key}"


class Datastream(models.Model):
    """
    A SensorThings Datastream: the addressable series binding a Thing
    (a well or an external/surface station) + a Sensor + an ObservedProperty.

    This is the one OGC SensorThings entity the 48-table model didn't already
    have. In the SensorThings mapping, each Datastream carries Observations
    (a SensorMeasurement *is* the Observation in that mapping — no separate
    Observation table). The FeatureOfInterest is derived from the well's screen
    interval + vertical datum, so there is no FeatureOfInterest table either.
    Datastream is therefore the only new structural entity v1.3 adds.
    """

    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    observed_property = models.ForeignKey(
        ObservedProperty,
        on_delete=models.PROTECT,
        related_name="datastreams",
        help_text="What is measured (the canonical concept).",
    )
    # The SensorThings Sensor.
    sensor = models.ForeignKey(
        "measurements.Sensor",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="datastreams",
        help_text="The sensor (the instrument, with its serial number and model) that "
        "took this series' measurements.",
    )
    # The SensorThings Thing for a groundwater series.
    well = models.ForeignKey(
        "wells.Well",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="datastreams",
        help_text="Where a groundwater series is measured.",
    )
    # The SensorThings Thing for an external/surface telemetry series.
    monitored_station = models.ForeignKey(
        "datasync.MonitoredStation",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="datastreams",
        help_text="The station an outside or surface telemetry series comes from.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Datastream"
        verbose_name_plural = "Datastreams"
        # Soft guard against duplicate series. NOTE: Postgres treats NULLs as
        # distinct, so a row with a NULL sensor/well/monitored_station is not
        # blocked from repeating — this is a guard, not an airtight constraint
        # (adequate for the demo; tighten with partial unique indexes if needed).
        unique_together = [
            ("observed_property", "sensor", "well", "monitored_station")
        ]

    def __str__(self):
        return self.name

    @property
    def uom(self) -> str:
        """
        Unit of measurement, read live from the linked ObservedProperty's UCUM
        unit so it can never drift from the canonical vocabulary. A stored column would
        be added here only if a per-series override is ever needed.
        """
        return self.observed_property.ucum_unit
