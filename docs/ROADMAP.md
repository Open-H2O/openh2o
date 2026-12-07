<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# Roadmap

This page lists the parts of OpenH2O that are finished, the work that is planned, and
ideas that have not been started. The [README](../README.md) describes everything
OpenH2O does today.

OpenH2O keeps an organization's water records and calculates its water accounts. A
feature that writes figures in California's reporting format is under development
and switched off by default. OpenH2O does not submit reports to the state.

## Finished

These parts are built and tested, and each item ends with links to its code.

- **Monthly water balance.** OpenH2O takes the crop ET (0 in a fallow month) for each use
  area and month, subtracts effective rain and the surface water delivered times the
  irrigation efficiency, and stops at a floor, 0 unless changed. What is left is
  OpenH2O's estimate of the ETAW (evapotranspiration of applied water) met by groundwater
  on a use area with a well and no meter reading. The meter reading counts where there is
  one. Code:
  [`accounting/steps.py`](../accounting/steps.py),
  [`accounting/calculation.py`](../accounting/calculation.py),
  [`accounting/services.py`](../accounting/services.py).
- **Carry-over.** Unused allocation carries into the next water year as a credit. The
  credit can be set to expire on Delivery Settings or on a zone's page. An overdraft
  always carries as a debt. Code: [`accounting/models.py`](../accounting/models.py),
  [`accounting/carryover_math.py`](../accounting/carryover_math.py),
  [`accounting/management/commands/rollover_allocations.py`](../accounting/management/commands/rollover_allocations.py).
- **Dividing an unmetered district's deliveries.** Each point of diversion has one monthly
  delivery total. Canal losses come off first, then the use areas' own recorded
  deliveries. The rest is divided among the other use areas by the shares entered, by
  acreage where none are entered, or, under the setting "By crop ET", in proportion to
  each use area's ETAW, with each use area capped at its ETAW divided by its irrigation
  efficiency. A fallow use area is left out of that month's division, and "By crop ET"
  uses the shares in a month with no ETAW. Water left over after the caps is recorded
  against the point of diversion, in its own column on its page. What is left after canal
  losses at a point of diversion that does not serve any use area is recorded on its page
  and shown as delivered to the recharge site it feeds or as undelivered; that water is
  not credited to any account or written to the ledger. Code:
  [`accounting/allocation_math.py`](../accounting/allocation_math.py),
  [`surface/services.py`](../surface/services.py).
- **Record addresses.** Eleven kinds of record each have an address ending
  `/id/<kind>/<number>/`, such as `/id/well/12/`. A browser gets the record's page after
  sign-in, or the map for a boundary, and a program gets JSON-LD. A site on the public
  internet can register with Geoconnex, the Internet of Water's index, which then lists
  the addresses of its records that have a location. DATA-STANDARDS.md gives the steps.
  Code: [`core/identifiers.py`](../core/identifiers.py).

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
