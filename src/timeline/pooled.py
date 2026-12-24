"""The forecast model's formula (docs/forecast-model.md, "The formula"; "What is learned, and when"; "A calm winter"):
for each half, delays of an hour or more and cancellations, the records a chance is worked out from, its three steps,
the time-left curve, the level, the weather numbers and the chance.

Part of the recipe. Flights, results and airlines are the frozen counting's (C1, C2, C8), a delay is the blend's
reading, and the curve is the blend's. Every flight in a record weighs the same, however recent: a weight for the
latest would be a sign (the design's "The flight's own record and S2"). Pure functions; all times are naive UTC; no
clock. No error raised here holds a count, since a failed night's reason leaves AWS.
"""
from __future__ import annotations

import math
from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import NamedTuple

from . import blend, counting, rates
from .recipe import HALVES, Weights

DELAYS, CANCELLATIONS = HALVES
CAP = 0.95                  # no chance is above it
ROW = 24                    # the level and the weather numbers are read from the flights of the 24-hour row
ADDED = 10                  # on each side of a weather number, so that a thin record stays near 1
LOWEST, HIGHEST = 0.5, 2.0  # a weather number stays between them

Key = blend.Key


class Count(NamedTuple):
    k: int  # of the n flights, the delayed or the cancelled ones
    n: int


NONE = Count(0, 0)


class Cancelled(NamedTuple):
    """The cancelled flights of a cancellation record: what a page's words say of them beside its count. No chance is
    worked out from it, and the chance file does not hold it. The first field has the name of the blend's own, so that
    blend.bad_week reads it."""
    cancelled_days: tuple[date, ...]  # their Israel days (Flight.day), sorted
    last_cancelled: datetime | None  # the latest one's scheduled time


NONE_CANCELLED = Cancelled((), None)


# --- the records -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Records:
    """What each half's chances are worked out from ("Which flights a record holds"). A delay record holds a flight
    once the list has shown it departed or landed; a cancellation record, once it is closed with a known result (C4).
    A number or an airline with no such flight may be missing: read them through `counts`."""
    numbers: dict[str, dict[Key, Count]]  # by half
    airlines: dict[str, dict[tuple[str, str], Count]]  # by half; (airline, direction), for cancellations (airline, "")
    airport: blend.Airport  # closed flights alone, for delays too
    closed_until: datetime  # a flight scheduled by then is closed
    # the cancelled flights of each cancellation record that has any, by the record's name above: read them through
    # `cancelled`. The rebuilt nights of learn.py, which make no page, leave it empty
    gone: dict[tuple, Cancelled] = field(default_factory=dict)


def _tally(flights_: Iterable[tuple[Hashable, int]]) -> dict:
    """The count of each name, from one (name, k) a flight."""
    found: dict[Hashable, Count] = {}
    for name, k in flights_:
        had = found.get(name, NONE)
        found[name] = Count(had.k + k, had.n + 1)
    return dict(sorted(found.items()))


def _gone(flights_: Iterable[tuple[Hashable, counting.Flight, int]]) -> dict:
    """The cancelled flights of each name, from one (name, flight, k) a flight."""
    found: dict[Hashable, list[counting.Flight]] = {}
    for name, f, k in flights_:
        if k:
            found.setdefault(name, []).append(f)
    return {name: Cancelled(tuple(sorted(f.day for f in fs)), max(f.key[2] for f in fs)) for name, fs in found.items()}


def _numbers(f: counting.Flight, by_id: dict[str, dict]) -> set[Key]:
    """The flight's numbers. One listed twice is one, so that the flight counts once for it."""
    return {(by_id[fid]["airline"], by_id[fid]["flight_no"], by_id[fid]["direction"]) for fid in f.numbers}


def records(table: list[dict], flights_: list[counting.Flight], blended: blend.Records, last: datetime) -> Records:
    """Both halves' records. `flights_` are the table's as of the last sighting `last`, and `blended` the blend's
    records of the same table, whose own delay counts of each number these are."""
    by_id = {r["flight_id"]: r for r in table}
    flew = [(f, int(blend.delayed(f, by_id))) for f in flights_ if f.result == "operated"]
    ended = [(f, counting.counted(f).k) for f in flights_ if f.closed and f.result != "unknown"]
    of_numbers = [(key, f, k) for f, k in ended for key in _numbers(f, by_id)]
    of_airlines = [((f.airline, ""), f, k) for f, k in ended]
    return Records(
        numbers={DELAYS: {key: Count(t.delayed, t.flew) for key, t in blended.numbers.items()},
                 CANCELLATIONS: _tally((key, k) for key, _, k in of_numbers)},
        airlines={DELAYS: _tally(((f.airline, f.key[0]), k) for f, k in flew),
                  CANCELLATIONS: _tally((name, k) for name, _, k in of_airlines)},
        airport=blended.airport,
        closed_until=last - counting.CLOSED_AFTER,
        gone=_gone([*of_numbers, *of_airlines]))


def counts(half: str, r: Records, key: Key, airline: str) -> tuple[Count, Count, Count]:
    """What the three steps read for the number `key` under `airline`: its own record, the airline's (for delays, in
    the number's direction) and the airport's (for delays, the direction's)."""
    direction = key[2]
    if half == DELAYS:
        side, everyone = direction, r.airport.delay[direction]
    elif half == CANCELLATIONS:
        side, everyone = "", r.airport.total
    else:
        raise ValueError(f"the model has no half named {half!r}")
    return (r.numbers[half].get(key, NONE), r.airlines[half].get((airline, side), NONE),
            Count(everyone.cancelled, everyone.flights))


def cancelled(r: Records, key: Key, airline: str) -> tuple[Cancelled, Cancelled]:
    """The cancelled flights behind the first two counts that `counts` gives for cancellations."""
    return r.gone.get(key, NONE_CANCELLED), r.gone.get((airline, ""), NONE_CANCELLED)


# --- the formula -------------------------------------------------------------------------------------

def pooled(number: Count, airline: Count, start: Count, w: Weights) -> float | None:
    """Steps 1 to 3: the share of all flights in `start`; the airline's own, pulled towards it; the number's own,
    pulled towards the airline's. None with no flight to start from."""
    if not start.n:
        return None
    airlines_share = blend.pull(airline.k, airline.n, start.k / start.n, w.airline)
    return blend.pull(number.k, number.n, airlines_share, w.number)


def raw(half: str, r: Records, key: Key, airline: str, h: int, w: Weights) -> float | None:
    """The chance before the level and the weather. A cancellation's is scaled by the time-left curve at checkpoint
    `h`, as the blend scales it, and is None when the airport has no cancelled flight; a delay's is the same at every
    checkpoint."""
    number, own, start = counts(half, r, key, airline)
    share = pooled(number, own, start, w)
    if half == DELAYS:
        return share
    if not start.k:
        return None
    factor = blend.scaling(r.airport, h)
    return share if factor is None else share * factor


# --- the level and the weather numbers ---------------------------------------------------------------

class Past(NamedTuple):
    """A closed flight of the 24-hour row by its lead number (C8); for delays, one that flew."""
    key: Key
    airline: str
    day: date  # its Flight.day
    y: int  # 1 when it was delayed (or cancelled), else 0
    flag: str  # "yes", "no" or "unknown": bad weather, by the run of the last night before its 24-hour point


class Figures(NamedTuple):
    """A half's numbers of one night, each "happened over expected"."""
    level: float
    yes: float  # for a flight with bad weather expected
    no: float  # for one with none expected
    on: bool  # whether the flights flagged yes clear C8's floor; until they do, yes and no are 1


def _weather_number(happened: int, expected: float) -> float:
    return min(HIGHEST, max(LOWEST, (happened + ADDED) / (expected + ADDED)))


def figures(half: str, r: Records, past: Sequence[Past], w: Weights) -> Figures:
    """The level and the weather numbers over the `past` flights, what is expected read from the records `r` that
    tonight's chances use. A flight with no chance is in neither side of any of them. No cap here: the 95% is a limit
    on what is shown."""
    given = [(p, x) for p in past if (x := raw(half, r, p.key, p.airline, ROW, w)) is not None]
    happened, expected = sum(p.y for p, _ in given), math.fsum(x for _, x in given)
    level = happened / expected if happened and expected else 1.0  # never 0, which would end every chance
    flagged = {flag: [(p, x) for p, x in given if p.flag == flag] for flag in ("yes", "no")}
    if not rates.rate([rates.Counted(p.y, p.airline, p.day) for p, _ in flagged["yes"]]).clears_floor:
        return Figures(level, 1.0, 1.0, False)
    yes, no = (_weather_number(sum(p.y for p, _ in side), level * math.fsum(x for _, x in side))
               for side in flagged.values())
    return Figures(level, yes, no, True)


def chance(raw_: float | None, f: Figures, flag: str, weather: bool) -> float | None:
    """The chance with the level and, when `weather`, the weather number of the flight's flag; an unknown flag takes
    1. None stays None."""
    if raw_ is None:
        return None
    number = {"yes": f.yes, "no": f.no, "unknown": 1.0}[flag] if weather else 1.0
    return min(CAP, raw_ * f.level * number)
