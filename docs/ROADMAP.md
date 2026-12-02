<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Roadmap

This page lists the parts of OpenH2O that are finished, the work that is planned, and
ideas that have not been started. The [README](../README.md) describes everything
OpenH2O does today.

OpenH2O keeps an organization's water records and calculates its water accounts. A
feature that writes figures in California's reporting format is under development
and switched off by default. OpenH2O does not submit reports to the state.

## Finished

These parts of OpenH2O are built and tested. Each one ends with a link to its code.

- **The monthly calculation.** For each field and month, OpenH2O starts from OpenET's
  satellite estimate of crop water use, or 0 in a month the field is marked fallow,
  and subtracts the rain and the canal water the crop could use. On a field with a
  well and no meter volume for the month, what is left is the groundwater consumed
  that month. Where a well's meter volume for the month is on the ledger, OpenH2O uses
  that volume. The code is in [`accounting/steps.py`](../accounting/steps.py),
  [`accounting/calculation.py`](../accounting/calculation.py) and
  [`accounting/services.py`](../accounting/services.py).
- **Carry-over between water years.** At the end of a water year, OpenH2O carries each
  zone's unused groundwater allocation, and each water account's own remainder, into
  the next water year as a credit. An administrator can set unused allocation to
  expire on the Delivery Settings page or on a zone's own page, and a zone's own
  choice overrides Delivery Settings. OpenH2O always carries an overdrawn allocation
  into the next water year as a debt, whichever choice is set. The code is in
  [`accounting/models.py`](../accounting/models.py),
  [`accounting/carryover_math.py`](../accounting/carryover_math.py) and
  [`accounting/management/commands/rollover_allocations.py`](../accounting/management/commands/rollover_allocations.py).
- **Dividing a canal delivery among fields.** OpenH2O keeps each headgate's delivery as
  one monthly total. Each point of diversion records its conveyance: either into a canal
  or ditch, or straight to use with no canal. At a point into a canal or ditch, OpenH2O
  subtracts the canal's losses each month. At a point straight to use, it subtracts
  none. Every existing point starts as into a canal or ditch, so it keeps its canal
  losses, and its figures do not change until someone changes its conveyance. OpenH2O
  then subtracts any delivery recorded for a single field. It divides the rest among the
  other fields by the shares set on the point of diversion, or by acreage where no
  shares are set. A field fallow in that month does not take a share. A headgate can be set to
  divide by crop ET. There, OpenH2O divides in proportion to each field's ETAW
  (Evapotranspiration of Applied Water: crop ET minus effective precipitation for the
  month). It caps each field at its ETAW divided by its irrigation efficiency and
  records any water left over against the headgate. In a month when no field has ETAW,
  it uses the shares, and it also uses the shares while any field the point serves waits
  for OpenET's figures. Some points of diversion do not serve a field. For those,
  OpenH2O shows the water left after any canal losses as delivered to the recharge site
  the point feeds, or to no field, and does not credit it to any account. The code is in
  [`accounting/allocation_math.py`](../accounting/allocation_math.py) and
  [`surface/services.py`](../surface/services.py).
- **A web address for each record.** Each boundary, zone, use area, well,
  point of diversion, recharge site, monitoring station, water system, facility,
  sampling point and water right has a web address on its OpenH2O site ending in
  `/id/<kind>/<number>/`, such as `/id/well/12/`. A browser that opens the address shows the record's
  page. Another program that requests the same address receives the record's
  details as JSON-LD, a machine-readable format. Geoconnex, the Internet of Water's
  national index of water features, can list these addresses once an organization
  registers them, and [DATA-STANDARDS.md](DATA-STANDARDS.md) gives the steps. The
  code is in [`core/identifiers.py`](../core/identifiers.py).

## Planned: monthly volumes from meter readings

Meter readings arrive on irregular dates. OpenH2O stores each reading, and the code is
in [`measurements/models.py`](../measurements/models.py). Today a person either types
or imports each meter's monthly volume on the ledger, or enters meter readings on a
well's page. OpenH2O then divides the volume of the readings dated in each month among
the well's fields. The planned step would turn a meter's readings into monthly volumes
by spreading the water measured from one reading to the next over the days in between.

## Planned: publishing open data

OpenH2O maps every measurement it stores or receives to one shared vocabulary, which
[DATA-STANDARDS.md](DATA-STANDARDS.md) describes. The work still to do is publishing
the data in three open formats at web addresses where other systems can read it:

- **OGC SensorThings API**, the Open Geospatial Consortium's standard web interface
  for sensor data, which any compliant program can read.
- **Frictionless Data Package**, a set of data files together with a file that
  describes them.
- **WaDE 2.0**, the Western States Water Council's Water Data Exchange format.

## Ideas not yet started

- A form on which a landowner reports their own monthly water use.
- A statement for each account that shows its water use against its allocation.
- Project records for land fallowing and land repurposing.
- A warning when satellite imagery covers only part of a parcel.
