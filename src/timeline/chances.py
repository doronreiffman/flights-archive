"""A night's chances and the file that keeps them (docs/forecast-model.md, "As it stood then"): the chances of each day
ahead, the past flights the level and the weather numbers are read from, the two put together for the night, the chance
of a page with no flight ahead, and the chance file, written and read back.

Part of the recipe: what decides a stored chance is here or in the files this one calls, never in the free files that
feed it. A test is scored from the chance files alone, and each is the only copy of what its night said, so a figure
reads back exactly. All times are naive UTC; no clock. No error raised here holds a file's content or a count, since a
failed night's reason leaves AWS.
"""
from __future__ import annotations

import gzip
import json
import math
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import NamedTuple

from . import blend, counting, pooled, rates, weather
from .pooled import CANCELLATIONS, DELAYS, Figures, Key, Past
from .recipe import HALVES, TAG, Recipe
from .weather import Flag, Hours

FORMAT = 1
OWN = (TAG, "rehearsal")  # Recipe.version: the versions whose files this code wrote, and so can read
STAMP = "%Y-%m-%dT%H:%M:%SZ"  # a time in a stored file, to the second
A_DAY_AHEAD = timedelta(hours=pooled.ROW)
CHECKPOINTS = {str(h): h for _, _, h in blend.STRETCHES}  # by the text a JSON file has for each

Readings = Callable[[datetime], Mapping[str, Hours] | None]  # one stored run's hours by airport; None: no such file


class InputError(Exception):
    """A stored file that cannot be read, or has a name no such file has."""


@dataclass(frozen=True)
class DayAhead:
    """One flight number's day ahead, as its page has it."""
    flight_id: str
    key: Key
    airline: str  # the page's (views.page_flight), one for all its days
    airport: str
    sched_utc: datetime
    upcoming: bool  # labelled UPCOMING: any other day carries no chance
    delayed: bool  # already showing DELAYED: it carries no delay chance


class Three(NamedTuple):
    """One chance three ways; None where there is none to give."""
    blend: float | None
    model: float | None
    plain: float | None  # the model without its weather number


NO_CHANCE = Three(None, None, None)


@dataclass(frozen=True)
class Day:
    ahead: DayAhead
    cancel: dict[int, Three]  # by the checkpoint of each stretch still ahead (blend.STRETCHES)
    delay: Three
    flag: Flag


# --- the chances -------------------------------------------------------------------------------------

def _three(half: str, h: int, flag: str, blended: blend.Records, pooled_: pooled.Records | None,
           figures: Mapping[str, Figures], key: Key, airline: str, recipe: Recipe) -> Three:
    """The half's chance for the number `key` on the page of `airline`, at checkpoint `h` (a delay's is the same at
    each) with bad weather as `flag` says. The blend's alone while the recipe is off."""
    number, theirs = blended.numbers[key], blended.airlines[airline]
    if half == DELAYS:
        old = blend.delay_chance(number, theirs, blended.airport, key[2])
    else:
        old = blend.cancel_chance(number, theirs, blended.airport, h)
    if not recipe.on:
        return Three(old, None, None)
    raw = pooled.raw(half, pooled_, key, airline, h, recipe.weights[half])
    return Three(old, model=pooled.chance(raw, figures[half], flag, weather=True),
                 plain=pooled.chance(raw, figures[half], flag, weather=False))


def work_out(days: Sequence[DayAhead], last: datetime, blended: blend.Records, pooled_: pooled.Records | None,
             figures: Mapping[str, Figures], hours: Readings, recipe: Recipe) -> tuple[Day, ...]:
    """Tonight's chances of each day ahead, in the order given. `last` is the last sighting, and the days and the
    records are of the same moment. The flags are read from tonight's run, at the time the list shows now."""
    tonight = hours(weather.tonights_run(last))

    def day(a: DayAhead) -> Day:
        flag = weather.flag(a.key[2], a.airport, a.sched_utc, tonight, recipe.limits)
        if not a.upcoming:
            return Day(a, {}, NO_CHANCE, flag)

        def three(half: str, h: int) -> Three:
            return _three(half, h, flag.value, blended, pooled_, figures, a.key, a.airline, recipe)

        left = (a.sched_utc - last) / timedelta(hours=1)
        return Day(a, cancel={h: three(CANCELLATIONS, h) for after, _, h in blend.STRETCHES if left > after},
                   delay=NO_CHANCE if a.delayed else three(DELAYS, pooled.ROW), flag=flag)

    return tuple(day(a) for a in days)


def next_chance(half: str, blended: blend.Records, pooled_: pooled.Records | None, figures: Mapping[str, Figures],
                key: Key, airline: str, recipe: Recipe) -> Three:
    """The chance of a page with no flight ahead: on the row of the most time left, its weather unknown."""
    return _three(half, blend.row_for(None), "unknown", blended, pooled_, figures, key, airline, recipe)


def past_flights(table: list[dict], obs: list[dict], snaps: list[dict], flights_: list[counting.Flight],
                 hours: Readings, recipe: Recipe) -> dict[str, list[Past]]:
    """By half, the flights the level and the weather numbers are read from: the closed flights of the 24-hour row with
    a known result, each once, by its lead number (C8); for delays, those that flew. `flights_` are the table's as of
    the last sighting in `snaps`, the moment of the records they are later set against (pooled.figures).

    A flight's flag is what the night whose chances were its newest at its 24-hour point knew: that night's run, at the
    scheduled time shown at that point. `hours` is called once for each run, oldest first, since a file takes far
    longer to read than a flag, and no run's readings are kept once its flights are done."""
    by_id = {r["flight_id"]: r for r in table}
    by_run: dict[datetime, list[counting.Cell]] = {}
    passed = counting.passings(counting.stretches(table, obs), counting.holes(snaps))
    for c in counting.cells(flights_, passed):
        if c.h == pooled.ROW:
            by_run.setdefault(weather.run_of(weather.night_of(c.t)), []).append(c)
    past: dict[str, list[Past]] = {half: [] for half in HALVES}
    for run in sorted(by_run):
        readings = hours(run)
        for c in by_run[run]:
            f, lead = c.flight, blend.lead(c.flight, by_id)
            direction, airport = f.key[:2]
            flag = weather.flag(direction, airport, c.t + A_DAY_AHEAD, readings, recipe.limits)
            flight = Past((lead["airline"], lead["flight_no"], direction), f.airline, f.day, c.k, flag.value)
            past[CANCELLATIONS].append(flight)
            if f.result == "operated":
                past[DELAYS].append(flight._replace(y=int(blend.delayed(f, by_id))))
    return past


class Moment(NamedTuple):
    """The model `load` returns, its last sighting, and its flights and the blend's records as of then. Made by `moment`
    and handed on whole, so that nobody sets the records of one moment against the flights or the days of another."""
    table: list[dict]
    obs: list[dict]
    snaps: list[dict]
    last: datetime
    flights: list[counting.Flight]  # C1's
    blended: blend.Records


def moment(table: list[dict], obs: list[dict], snaps: list[dict]) -> Moment:
    """The one place a night's moment is chosen: the last time the list was seen, not when it was first stored."""
    last = counting.last_sighting(snaps)
    return Moment(table, obs, snaps, last, counting.flights(table, last), blend.records(table, obs, snaps))


class Night(NamedTuple):
    """A night's chances and what they were worked out from."""
    days: tuple[Day, ...]  # in the order given
    figures: dict[str, Figures]  # by half; empty while the recipe is off
    pooled_: pooled.Records | None  # None while the recipe is off


def night(now: Moment, ahead: Sequence[DayAhead], hours: Readings, recipe: Recipe) -> Night:
    """The chances of every day in `ahead`. Each half's level and weather numbers come from its own past flights, by its
    own weights. While the recipe is off no past flight is read. ValueError naming a day that is not after the moment's
    last sighting: a chance is for a day still to come."""
    for a in ahead:
        if a.sched_utc <= now.last:
            raise ValueError(f"{a.flight_id} is not ahead of the last sighting, so it can have no chance")
    pooled_, figures = None, {}
    if recipe.on:
        pooled_ = pooled.records(now.table, now.flights, now.blended, now.last)
        past = past_flights(now.table, now.obs, now.snaps, now.flights, hours, recipe)
        figures = {half: pooled.figures(half, pooled_, past[half], recipe.weights[half]) for half in HALVES}
    return Night(work_out(ahead, now.last, now.blended, pooled_, figures, hours, recipe), figures, pooled_)


# --- the chance file ---------------------------------------------------------------------------------

def _utc(moment: datetime) -> str:
    return f"{moment.isoformat()}Z"


def _rate(r: rates.Rate) -> tuple[int, int, bool]:
    """k of n flights, and whether they clear C8's floor, which decides the row a chance is scaled by."""
    return r.cancelled, r.flights, r.clears_floor


def _tally(t: blend.Tally) -> tuple[int, int, int, int]:
    return t.cancelled, t.flights, t.delayed, t.flew


def _given(three: Three) -> Three | None:
    return None if three == NO_CHANCE else three


def body(days: Sequence[Day], *, written: datetime, build_id: str, board_time: datetime, commit: str,
         run: datetime | None, blended: blend.Records, pooled_: pooled.Records, figures: Mapping[str, Figures],
         recipe: Recipe) -> bytes:
    """The night's chance file, for a night with the recipe on: every chance and what it was worked out from. `written`
    is cut to the second, as in the file's name. A day's counts are the number's and then its airline's: for the blend
    cancelled, flights, delayed and flew, for each half of the model k and n."""
    def row(day: Day) -> dict:
        a = day.ahead
        counts = {"blend": (_tally(blended.numbers[a.key]), _tally(blended.airlines[a.airline]))}
        for half in HALVES:
            counts[half] = pooled.counts(half, pooled_, a.key, a.airline)[:2]
        return {"number": a.key, "airline": a.airline, "airport": a.airport, "sched_utc": _utc(a.sched_utc),
                "flag": day.flag, "counts": counts,
                "cancel": {h: _given(three) for h, three in day.cancel.items()}, "delay": _given(day.delay)}

    airport = pooled_.airport
    doc = {"format": FORMAT, "version": recipe.version, "written": written.strftime(STAMP), "model_build": build_id,
           "board_time": _utc(board_time), "commit": commit, "weather_run": None if run is None else _utc(run),
           "weights": {half: w._asdict() for half, w in recipe.weights.items()}, "limits": recipe.limits._asdict(),
           "airport": {"cancelled": _rate(airport.total), "rows": {h: _rate(r) for h, r in airport.rows.items()},
                       "delayed": {direction: _rate(r) for direction, r in airport.delay.items()}},
           "figures": {half: f._asdict() for half, f in figures.items()},
           "rows": {day.ahead.flight_id: row(day) for day in days}}
    # a figure that is no number is refused here: `read` would refuse the file on every later night
    return gzip.compress(json.dumps(doc, separators=(",", ":"), allow_nan=False).encode(), mtime=0)


class Stored(NamedTuple):
    """A chance file read back. `rows` holds one dict for each day ahead, by its flight_id, in the types `body` was
    given: "number" (the DayAhead's key), "airline", "airport", "sched_utc", "flag" (a Flag), "cancel" (a Three by
    checkpoint, 24 and not "24"; {} for a day with no chance) and "delay" (a Three, NO_CHANCE where there was none).
    "counts" stays as the file has it, in lists: "blend", "delays" and "cancellations", each the number's and then its
    airline's."""
    version: str
    written: datetime
    rows: dict[str, dict]


def _listed(value: object, n: int) -> list:
    if type(value) is not list or len(value) != n:
        raise ValueError(f"not a list of {n}")
    return value


def _read_three(value: object) -> Three:
    if value is None:
        return NO_CHANCE
    for figure in _listed(value, 3):
        if figure is not None and (type(figure) not in (float, int) or not math.isfinite(figure)):
            raise ValueError("not a figure")
    return Three._make(value)


def _read_row(row: dict) -> dict:
    """One row as `body` was given it. One of the errors `read` catches when a field is missing, when the number, the
    flag or a chance has another length than `body` gives it, when the time or a checkpoint is none, or when a chance
    holds anything but figures and nulls. The texts and the counts are taken as the file has them."""
    flag, at = _listed(row["flag"], 2)
    return {"number": tuple(_listed(row["number"], 3)), "airline": row["airline"], "airport": row["airport"],
            "sched_utc": datetime.fromisoformat(row["sched_utc"][:-1]),  # without its Z, so that it stays naive
            "flag": Flag(flag, tuple(at)), "counts": row["counts"],
            "cancel": {CHECKPOINTS[h]: _read_three(three) for h, three in row["cancel"].items()},
            "delay": _read_three(row["delay"])}


def opened(stored: bytes, what: str) -> dict:
    """The JSON object in a stored gzip file. `what` names the kind of file in an error."""
    try:
        doc = json.loads(gzip.decompress(stored))
    except (OSError, EOFError, zlib.error, ValueError, RecursionError):
        doc = None
    if not isinstance(doc, dict):
        raise InputError(f"{what} that is not a gzipped JSON object")
    return doc


def read(body: bytes) -> Stored:
    """A chance file's version, time and rows. Another version's file comes back with no rows, whatever its format, so
    that it can be passed over; one of this version, or of a rehearsal, must be in this format."""
    doc = opened(body, "a chance file")
    version = doc.get("version")
    try:
        written = datetime.strptime(doc.get("written"), STAMP)
    except (TypeError, ValueError):
        written = None
    if not isinstance(version, str) or written is None:
        raise InputError("a chance file that does not say its version and its time")
    if version not in OWN:
        return Stored(version, written, {})
    if doc.get("format") != FORMAT:
        raise InputError(f"a chance file of this version that is not in format {FORMAT}")
    try:
        return Stored(version, written, {flight_id: _read_row(row) for flight_id, row in doc["rows"].items()})
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise InputError(f"a chance file whose rows are not in the shape of format {FORMAT}") from None
