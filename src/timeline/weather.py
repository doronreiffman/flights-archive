"""Bad weather (docs/forecast-model.md, "Bad weather: the one new factor"): which run of the weather model a night
reads, a stored reply turned into hours, when a plane is due at each airport, and whether the weather there is bad.

Part of the recipe. How a stored reply is read is part of it too, because every stored reply is read again each night:
one that is not in the known form counts as not arrived. Pure functions; all times are naive UTC; no clock.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import NamedTuple

from .airports import POSITIONS
from .recipe import Limits

HOME = "TLV"
WRITTEN = time(2, 5)  # a night's chances are taken as written at this time
BOARD = time(1, 30)   # and as made from the list of this time
KMH = 800
EARTH_KM = 6371.0
UNITS = {"wind_gusts_10m": "km/h", "visibility": "m", "snowfall": "cm"}  # in the order of a reading
MOST = 1_000_000  # no weather has a value above this, or below 0, in any of the three units

Reading = tuple[float | None, float | None, float | None]  # gusts, visibility, snowfall; None where the reply has none
Hours = dict[datetime, Reading]


class Flag(NamedTuple):
    value: str  # "yes", "no" or "unknown"
    at: tuple[str, ...]  # the airports with bad weather, Ben Gurion first


# --- the night and its run ---------------------------------------------------------------------------

def night_of(moment: datetime) -> date:
    """The night whose chances were the newest at `moment`: the latest date whose 02:05 is not after it."""
    return moment.date() if moment.time() >= WRITTEN else moment.date() - timedelta(days=1)


def run_of(night: date) -> datetime:
    """The start of the run that night reads: 12:00 of the day before."""
    return datetime.combine(night, time(12)) - timedelta(days=1)


def tonights_run(last: datetime) -> datetime:
    """The run read by a night whose newest list is from `last`. By that list's date, not night_of: the list is from
    about 01:30, before the night's own 02:05."""
    return run_of(last.date())


# --- a stored reply ----------------------------------------------------------------------------------

def hours_of(text: str) -> Hours | None:
    """The reply's readings by the hour, or None when it is not the service's reply in the form and the units asked
    for. A null stays None, and a value no weather has reads as one."""
    try:
        reply = json.loads(text)
        if reply["utc_offset_seconds"] != 0:
            return None
        if any(reply["hourly_units"][name] != unit for name, unit in UNITS.items()):
            return None
        times = [_hour(stamp) for stamp in reply["hourly"]["time"]]
        if len(set(times)) < len(times):  # of two readings for one hour, one would be lost
            return None
        columns = [map(_figure, reply["hourly"][name]) for name in UNITS]
        return {hour: (gusts, visibility, snow) for hour, gusts, visibility, snow
                in zip(times, *columns, strict=True)} or None
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        return None


def _hour(stamp: str) -> datetime:
    hour = datetime.fromisoformat(stamp)
    if hour.tzinfo is not None or hour.replace(minute=0, second=0, microsecond=0) != hour:
        raise ValueError("a time with an offset of its own, or not on the hour")
    return hour


def _figure(value: object) -> float | None:
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value):  # true is no number here, nor is NaN
        raise ValueError("not a number")
    return float(value) if 0 <= value <= MOST else None


# --- when a plane is due -----------------------------------------------------------------------------

def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """The great-circle distance between two positions in degrees (the haversine formula)."""
    lat_a, lon_a, lat_b, lon_b = map(math.radians, (*a, *b))
    part = (math.sin((lat_b - lat_a) / 2) ** 2
            + math.cos(lat_a) * math.cos(lat_b) * math.sin((lon_b - lon_a) / 2) ** 2)
    return 2 * EARTH_KM * math.asin(math.sqrt(part))


def flight_time(km: float) -> timedelta:
    return timedelta(hours=km / KMH, minutes=30)


def due(direction: str, airport: str, sched_utc: datetime,
        positions: Mapping[str, tuple[float, float]] = POSITIONS) -> datetime | None:
    """When a plane scheduled at Ben Gurion at `sched_utc` is due at its other airport: a flight time later for a
    departure ("D"), earlier for an arrival ("A"). None when either position is missing."""
    if airport == HOME:
        return sched_utc
    if HOME not in positions or airport not in positions:
        return None
    flown = flight_time(distance_km(positions[HOME], positions[airport]))
    return sched_utc + flown if direction == "D" else sched_utc - flown


# --- bad weather -------------------------------------------------------------------------------------

def _three(hours: Hours, when: datetime) -> list[Reading]:
    """The readings of the hour that holds `when`, the one before and the one after; an hour not in the reply reads
    as nulls."""
    hour = when.replace(minute=0, second=0, microsecond=0)
    return [hours.get(hour + timedelta(hours=n), (None, None, None)) for n in (-1, 0, 1)]


def tripped(hours: Hours, due: datetime, limits: Limits) -> tuple[str, ...]:
    """The limits passed in the three hours around `due`, by the values that are known: "gusts", "visibility" and
    "snow", in that order."""
    gusts, visibility, snow = ([value for value in column if value is not None]
                               for column in zip(*_three(hours, due)))
    passed = {"gusts": any(value >= limits.gust_kmh for value in gusts),
              "visibility": any(value < limits.visibility_m for value in visibility),
              # rounded: 0.01, 0.29 and 0.70 add up to a hair under 1
              "snow": round(math.fsum(snow), 6) >= limits.snow_cm}
    return tuple(name for name, bad in passed.items() if bad)


def reads(hours: Hours, due: datetime, limits: Limits) -> bool | None:
    """Whether the weather around `due` is bad. One known bad value is enough for True; False needs all nine values;
    otherwise None."""
    if tripped(hours, due, limits):
        return True
    return None if any(None in reading for reading in _three(hours, due)) else False


def flag(direction: str, airport: str, sched_utc: datetime, run: Mapping[str, Hours] | None, limits: Limits,
         positions: Mapping[str, tuple[float, float]] = POSITIONS) -> Flag:
    """The flight's flag by one run's readings (by airport; None when there is no run): yes when the weather is bad at
    Ben Gurion or at the other airport, no when both were read and neither is, unknown otherwise."""
    readings: dict[str, bool | None] = {}
    for code, when in ((HOME, sched_utc), (airport, due(direction, airport, sched_utc, positions))):
        hours = None if run is None else run.get(code)
        readings[code] = None if hours is None or when is None else reads(hours, when, limits)
    bad = tuple(code for code, reading in readings.items() if reading)
    if bad:
        return Flag("yes", bad)
    return Flag("unknown" if None in readings.values() else "no", ())
