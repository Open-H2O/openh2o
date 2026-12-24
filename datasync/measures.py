# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a monitoring station measures, read from its own parameter codes.

The map draws a station by what it measures, the way a hydrologic map does: a
triangle for surface water (a stream gage, a river stage, a reservoir), the
downward triangle hydrogeologists use for a water level for groundwater, and a
cross for weather. The codes are each source's own: USGS parameter codes, CDEC
sensor numbers (datasync/adapters/cdec.py PARAMETER_MAP) and the groundwater
sources' ``gw_level``.

A station whose codes this table does not know keeps the plain triangle, the
mark every station had before stations were told apart.
"""

from __future__ import annotations

from collections.abc import Iterable

SURFACE = "surface"
GROUNDWATER = "groundwater"
WEATHER = "weather"

#: Codes that measure groundwater: the groundwater sources' own key, and USGS's
#: depth to water (72019), water level above a vertical datum (72020, 62610, 62611).
GROUNDWATER_CODES = frozenset({"gw_level", "72019", "72020", "62610", "62611"})

#: Codes that measure surface water: USGS discharge (00060) and gage height
#: (00065); CDEC river stage (1), reservoir elevation (6), storage (15),
#: flow (20), reservoir outflow (23) and inflow (76).
SURFACE_CODES = frozenset({"00060", "00065", "1", "6", "15", "20", "23", "76"})

#: The map mark for each (static/js/map-core.js OH2O.marks).
MARKS = {SURFACE: "station", GROUNDWATER: "stationGroundwater", WEATHER: "stationWeather"}

#: Sources that measure only the weather.
WEATHER_SOURCES = frozenset({"noaa", "cimis"})


def station_measures(source_code: str, parameters: Iterable[str] | None) -> str:
    """``surface``, ``groundwater`` or ``weather`` for one station.

    Surface water wins over the rest, so a river gage that also records rain
    stays a stream gage. A station with no code the table knows is ``surface``,
    the plain triangle (module docstring).
    """
    codes = {str(code) for code in (parameters or [])}
    if codes & SURFACE_CODES:
        return SURFACE
    if codes & GROUNDWATER_CODES:
        return GROUNDWATER
    if source_code in WEATHER_SOURCES or codes == {"2"}:
        return WEATHER
    return SURFACE
