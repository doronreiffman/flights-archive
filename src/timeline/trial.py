"""The trial (docs/forecast-model.md, "The test" and "The public accuracy record"): which flights a half of the forecast
model is scored on and from which stored chance file, when its test closes, the verdict (the weather's own test, the
three parts of the bar and the luck) with the file that keeps it, the accuracy table, and a night's whole reading of a
half (`decide`), which is all the build asks for.

Part of the recipe, and the part that cannot be mended once the public test has started: a change here is a new
version. A scored flight's chances come from the stored chance files and nowhere else; only what happened comes from a
later model. Flights, results, airlines and the 24-hour row are the frozen counting's, read and not changed, and a
delay is the blend's reading. No sign is read, and when a flight was first listed is read for one thing, the start.

Each figure of a verdict is cut to 12 significant digits before anything is decided by it. The stored answers are
then the ones the stored figures give, and two figures that print alike never count as different. A flight's chances
are compared as they were stored. Pure functions; all times are naive UTC; no clock and no random numbers. No error
raised here holds a count or a score, since a failed night's reason leaves AWS.
"""
from __future__ import annotations

import json
import math
from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta
from fractions import Fraction
from typing import NamedTuple, Protocol

from . import blend, counting, rates
from .chances import A_DAY_AHEAD, NO_CHANCE, InputError, Moment, Stored, Three
from .pooled import CANCELLATIONS, DELAYS, ROW
from .recipe import TAG

NEED = {DELAYS: (42, 1000), CANCELLATIONS: (60, 200)}  # by half: days from the start, and flights delayed (cancelled)
EDGES = (0.01, 0.02, 0.05, 0.10, 0.20, 0.50)  # where one band of the table ends and the next begins
SHARE_FLOOR = 10  # a band's share is printed from this many delayed (cancelled) flights
ERRORS = 2  # the standard errors a range reaches either side
TENTH = 10  # the riskiest one flight in this many
DIGITS = 12  # the significant digits a verdict's figure keeps
NAMED = "%Y%m%dT%H%M%SZ"  # a time as a chance file's name has it


class Scored(NamedTuple):
    """A flight the test reads, with the chances stored for it a day ahead."""
    key: tuple  # its Flight.key
    airline: str  # its Flight.airline: the grouping airline (C8)
    day: date  # its Flight.day: the Israel day, as the frozen record groups
    at: datetime  # the scheduled time shown at its 24-hour point
    y: int  # 1 when it was delayed (for the other half, cancelled), else 0
    blend: float
    model: float
    plain: float  # the model without its weather number


class ChanceFiles(Protocol):
    """Where the chance files are read from: the night's folder, or anything else that gives these two."""

    def chance_times(self) -> list[datetime]: ...  # when each was written, by its name

    def chance_file(self, written: datetime) -> Stored: ...


class NightFiles(ChanceFiles, Protocol):
    """The same, with the verdicts stored so far."""

    def verdict(self, half: str) -> bytes | None: ...  # this version's of the half; None while none is stored


def _need(half: str) -> tuple[int, int]:
    if half not in NEED:
        raise ValueError(f"the model has no half named {half!r}")
    return NEED[half]


def _passings(table: list[dict], obs: list[dict], snaps: list[dict]) -> dict:
    return counting.passings(counting.stretches(table, obs), counting.holes(snaps))


# --- which flights are scored ------------------------------------------------------------------------

def _figures(half: str, row: dict) -> Three:
    """The half's chance in a chance file's row: a delay's, or a cancellation's at the 24-hour checkpoint."""
    return row["delay"] if half == DELAYS else row["cancel"].get(ROW, NO_CHANCE)


def _one(half: str, c: counting.Cell, rows: dict[str, dict] | None, by_id: dict[str, dict]) -> Scored | None:
    """The flight of the cell `c` with the chances that `rows`, the rows of the file that decides it, hold for its
    lead number (C8). None when there is no such file, no row under that number's flight_id, or not all three
    chances."""
    lead = blend.lead(c.flight, by_id)["flight_id"]
    three = _figures(half, rows[lead]) if rows is not None and lead in rows else NO_CHANCE
    if None in three:
        return None
    y = int(blend.delayed(c.flight, by_id)) if half == DELAYS else c.k
    return Scored(c.flight.key, c.flight.airline, c.flight.day, c.t + A_DAY_AHEAD, y, *three)


def scored(half: str, table: list[dict], obs: list[dict], snaps: list[dict], flights_: list[counting.Flight],
           folder: ChanceFiles, start: datetime) -> list[Scored]:
    """The half's scored flights, in the order of the time each showed at its 24-hour point, then of its key.
    `flights_` are the table's as of the last sighting in `snaps`.

    A flight is scored when each of its numbers was first listed at or after `start`; it is in the frozen counting's
    24-hour row (C6), which holds closed flights with a known result; for delays, it flew; and the newest chance file
    of this version written at or before its 24-hour point gave its lead number a chance from the blend and from the
    model, with the weather number and without. That file decides alone: when it holds no row for the lead number's
    flight_id, or no chance, the flight is not scored and no older file is tried. A rehearsal's file and another
    version's are passed over as if they were not there.

    Every file is read once, oldest first, in whatever order the folder names them. Only the newest one's rows are
    kept while the next is read, and of those only the chances of the flights it decides stay. InputError for a file
    of this version that cannot be read, or that says another time than its name."""
    _need(half)
    by_id = {r["flight_id"]: r for r in table}
    row = sorted((c for c in counting.cells(flights_, _passings(table, obs, snaps))
                  if c.h == ROW and c.flight.first_seen >= start
                  and (half != DELAYS or c.flight.result == "operated")), key=lambda c: (c.t, c.flight.key))
    found: list[Scored | None] = []
    newest: dict[str, dict] | None = None  # the rows of the newest file of this version read so far
    for written in sorted(folder.chance_times()):
        while len(found) < len(row) and row[len(found)].t < written:  # a file written at the point itself counts
            found.append(_one(half, row[len(found)], newest, by_id))
        stored = folder.chance_file(written)
        if stored.version != TAG:
            continue
        if stored.written != written:  # it would decide for flights whose point came before it was written
            raise InputError(f"the chance file named {written.strftime(NAMED)} says it was written at another time")
        newest = stored.rows
    found += [_one(half, c, newest, by_id) for c in row[len(found):]]
    return [s for s in found if s is not None]


# --- when the test closes ----------------------------------------------------------------------------

def waiting(table: list[dict], obs: list[dict], snaps: list[dict], flights_: list[counting.Flight],
            start: datetime) -> list[datetime]:
    """For each flight first listed at or after `start` and not yet closed, the scheduled time it showed at its
    24-hour point, in time order: the earliest moment one of its numbers passed that point listed with a status
    other than CANCELED, as the frozen counting reads a row's moment, and 24 hours on. Such a flight enters the row
    at that time once it closes with a known result."""
    of = counting.flight_of(flights_)
    moment: dict[tuple, datetime] = {}
    for (fid, h), (t, status) in _passings(table, obs, snaps).items():
        f = of[fid]
        if h == ROW and status not in (None, "CANCELED") and not f.closed and f.first_seen >= start:
            moment[f.key] = min(t, moment.get(f.key, t))
    return sorted(t + A_DAY_AHEAD for t in moment.values())


def closes_at(half: str, scored_: Sequence[Scored], waiting: Sequence[datetime], start: datetime) -> datetime | None:
    """When the half's test closes: in the order of the scheduled time each scored flight showed at its 24-hour point,
    the first such time that is at least the half's days after `start` and by which its count of scored flights were
    delayed (cancelled). None until then, and while a flight of `waiting` has its time at or before that one, since it
    could still be scored before the close. `waiting` is the function of that name's, of the same model."""
    days, count = _need(half)
    so_far = 0
    for s in sorted(scored_, key=lambda s: (s.at, s.key)):
        so_far += s.y
        if so_far >= count and s.at >= start + timedelta(days=days):
            return None if any(at <= s.at for at in waiting) else s.at
    return None


# --- the verdict -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Verdict:
    """A half's result, taken on the first night its test has closed and stored once. "The model" is the model with
    its weather number when `weather_kept`, else without; each pair gives the model's figure, then the blend's."""
    version: str
    half: str
    start: datetime
    close: datetime
    board_time: datetime  # the last sighting of the model it was taken from
    flights: int  # the scored flights read: those scheduled, as shown at the 24-hour point, up to the close
    happened: int  # how many of them were delayed (cancelled)
    weather: tuple[float, float]  # the model's average error with its weather number, and without
    weather_kept: bool  # lower with it; equal drops it
    total: str  # part 1: "fits" within two standard errors, else "nearer" than the blend's, else "neither"
    gaps: tuple[float, float]  # happened minus expected
    se: float | None  # the standard error of the model's gap; None when a grouping has one group
    errors: tuple[float, float]  # part 2: the average error
    error_lower: bool
    tenth: tuple[Fraction, Fraction]  # part 3: the delayed (cancelled) flights in the riskiest tenth
    tenth_holds: bool  # the model's holds at least as many
    passed: bool  # all three parts
    tenth_size: int
    lead: tuple[float, float | None, float | None]  # the blend's error less the model's, a flight, and its range
    ahead: str  # on average error: "model", "blend" or "level"
    luck: bool  # the range takes in zero, or there is none to give
    # The model build and the commit it was taken on, for whoever traces it later. Nothing is decided by them and no
    # page may read them, since the same lists and files must give the same pages on any build: `take` leaves them out,
    # and the night that stores the verdict puts its own in.
    model_build: str | None = None
    commit: str | None = None


def _cut(figure: float) -> float:
    return float(f"{figure:.{DIGITS}g}")


def _models(flights: Sequence[Scored], weather_kept: bool) -> list[float]:
    """The model's chance of each flight: with its weather number when the weather was kept, else without."""
    return [s.model if weather_kept else s.plain for s in flights]


def _error(flights: Sequence[Scored], chances: Sequence[float]) -> float:
    """The average error: the squared gap between a chance and what happened, over the flights."""
    return _cut(math.fsum((s.y - p) * (s.y - p) for s, p in zip(flights, chances)) / len(flights))


def _se(flights: Sequence[Scored], values: Sequence[float]) -> float | None:
    """The frozen record's standard error of the mean of `values`, one a flight: with the flights grouped by airline
    and week, and again by Israel day; the larger. None when either grouping has one group, as for the frozen
    record's own ranges."""
    found = [rates._se_of_mean([((s.airline, rates.week(s.day)), v) for s, v in zip(flights, values)]),
             rates._se_of_mean([(s.day, v) for s, v in zip(flights, values)])]
    return None if None in found else max(found)


def _riskiest(flights: Sequence[Scored], chances: Sequence[float], size: int) -> Fraction:
    """How many of the `size` flights with the highest chances were delayed (cancelled). Flights tied at the cut share
    the places left, each counting as that part of a flight."""
    cut = sorted(chances, reverse=True)[size - 1]
    above = [s.y for s, p in zip(flights, chances) if p > cut]
    tied = [s.y for s, p in zip(flights, chances) if p == cut]
    return sum(above) + Fraction((size - len(above)) * sum(tied), len(tied))


def take(half: str, scored_: Sequence[Scored], close: datetime, start: datetime, board_time: datetime) -> Verdict:
    """The half's verdict on the scored flights scheduled, as shown at the 24-hour point, up to `close`; none after
    it is read, so the night it is taken does not change it. `board_time` is the last sighting of the model the
    flights were scored on.

    The weather goes first: the model keeps its weather number only when its average error is lower with it. The
    three parts are then the kept model's. The total fits when the gaps, what happened less the chance, add up to
    within two standard errors of zero, and else passes when they are nearer to zero than the blend's, on whichever
    side each is; the average error must be lower than the blend's; and the riskiest tenth, rounded up, must hold at
    least as many delayed (cancelled) flights as the blend's. Equal never counts as nearer or as lower. The lead is
    the blend's error less the model's, a flight, with two standard errors either side: luck while that range takes
    in zero. The two standard errors are cut as one figure, the range's reach, and the range's ends are the stored
    mean less it and plus it. So a range that touches zero touches it as stored, and the ends give the same answer.

    The order of the flights changes nothing: every sum is of whole numbers, or rounded once from the exact sum
    (math.fsum)."""
    _need(half)
    read = [s for s in scored_ if s.at <= close]
    if not read:
        raise ValueError("no flight was scored by the close, so there is no verdict to take")
    n = len(read)
    weather = (_error(read, _models(read, True)), _error(read, _models(read, False)))
    kept = weather[0] < weather[1]
    ours, theirs = _models(read, kept), [s.blend for s in read]

    # part 1: the total
    off = [s.y - p for s, p in zip(read, ours)]
    gaps = (_cut(math.fsum(off)), _cut(math.fsum(s.y - p for s, p in zip(read, theirs))))
    of_mean = _se(read, off)
    se = None if of_mean is None else _cut(of_mean * n)
    if se is not None and abs(gaps[0]) <= ERRORS * se:
        total = "fits"
    else:
        total = "nearer" if abs(gaps[0]) < abs(gaps[1]) else "neither"

    # part 2: the average error
    errors = (_error(read, ours), _error(read, theirs))
    lower = errors[0] < errors[1]

    # part 3: the riskiest tenth
    size = -(-n // TENTH)  # rounded up
    tenth = (_riskiest(read, ours, size), _riskiest(read, theirs, size))
    holds = tenth[0] >= tenth[1]

    # the luck: by the stored mean and the range's reach, cut as one figure; the stored ends give the same answer
    gains = [(s.y - b) * (s.y - b) - (s.y - p) * (s.y - p) for s, p, b in zip(read, ours, theirs)]
    mean, wander = math.fsum(gains) / n, _se(read, gains)
    middle = _cut(mean)
    reach = None if wander is None else _cut(ERRORS * wander)
    lead = (middle, None, None) if reach is None else (middle, _cut(middle - reach), _cut(middle + reach))

    return Verdict(
        version=TAG, half=half, start=start, close=close, board_time=board_time, flights=n,
        happened=sum(s.y for s in read), weather=weather, weather_kept=kept, total=total, gaps=gaps, se=se,
        errors=errors, error_lower=lower, tenth=tenth, tenth_holds=holds,
        passed=total != "neither" and lower and holds, tenth_size=size, lead=lead,
        ahead="model" if lower else "blend" if errors[0] > errors[1] else "level",
        luck=reach is None or abs(middle) <= reach)


# --- the verdict's file ------------------------------------------------------------------------------

def _stored(value: object) -> object:
    """A verdict's value as its file holds it."""
    if isinstance(value, float):
        return _cut(value)
    if isinstance(value, Fraction):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            raise ValueError("a verdict's times are naive UTC")
        return f"{value.isoformat()}Z"
    if isinstance(value, tuple):
        return [_stored(part) for part in value]
    return value  # a text, a whole number, yes or no, or None


def body(v: Verdict) -> bytes:
    """The verdict's file: JSON with its keys sorted, times in UTC ending in Z, figures cut to 12 significant digits
    and parts of a flight as text ("5/2"). What a page shows is read back from these bytes, so that the night a
    verdict is taken and every later night show the same."""
    doc = {f.name: _stored(getattr(v, f.name)) for f in fields(v)}
    return (json.dumps(doc, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def _text(value: object) -> str:
    if type(value) is not str:
        raise ValueError("not a text")
    return value


def _among(*known: str) -> Callable[[object], str]:
    def read(value: object) -> str:
        if _text(value) not in known:
            raise ValueError("not a known word")
        return value
    return read


def _time(value: object) -> datetime:
    moment = datetime.fromisoformat(_text(value)[:-1])
    if moment.tzinfo is not None or f"{moment.isoformat()}Z" != value:
        raise ValueError("not a time as a verdict writes it")
    return moment


def _whole(value: object) -> int:
    if type(value) is not int or value < 0:  # true is no number here
        raise ValueError("not a count")
    return value


def _figure(value: object) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("not a figure")
    return float(value)


def _yes_or_no(value: object) -> bool:
    if type(value) is not bool:
        raise ValueError("not yes or no")
    return value


def _part(value: object) -> Fraction:
    part = Fraction(_text(value))
    if str(part) != value:
        raise ValueError("not a count as a verdict writes it")
    return part


def _or_none(read: Callable) -> Callable:
    return lambda value: None if value is None else read(value)


def _each(*readers: Callable) -> Callable[[object], tuple]:
    def read(value: object) -> tuple:
        if type(value) is not list or len(value) != len(readers):
            raise ValueError("not as many as there should be")
        return tuple(reader(part) for reader, part in zip(readers, value))
    return read


_READ: dict[str, Callable] = {
    "version": _text, "half": _among(*NEED), "start": _time, "close": _time, "board_time": _time,
    "flights": _whole, "happened": _whole, "weather": _each(_figure, _figure), "weather_kept": _yes_or_no,
    "total": _among("fits", "nearer", "neither"), "gaps": _each(_figure, _figure), "se": _or_none(_figure),
    "errors": _each(_figure, _figure), "error_lower": _yes_or_no, "tenth": _each(_part, _part),
    "tenth_holds": _yes_or_no, "passed": _yes_or_no, "tenth_size": _whole,
    "lead": _each(_figure, _or_none(_figure), _or_none(_figure)), "ahead": _among("model", "blend", "level"),
    "luck": _yes_or_no, "model_build": _or_none(_text), "commit": _or_none(_text)}


def read_verdict(body: bytes) -> Verdict:
    """A stored verdict, in the types `take` gives. InputError for anything but a file in the form `body` writes; the
    error holds none of what the file says."""
    try:
        doc = json.loads(body)
        if type(doc) is not dict or set(doc) != set(_READ):
            raise ValueError("not a verdict's fields")
        return Verdict(**{name: read(doc[name]) for name, read in _READ.items()})
    except (ValueError, TypeError, ZeroDivisionError, OverflowError, RecursionError):
        raise InputError("a verdict that is not in the form it was stored in") from None


def stored_verdict(half: str, stored: bytes) -> Verdict:
    """The verdict stored under this version's key for `half`. InputError, naming the two, when it cannot be read; when
    it says it is another version's or another half's, since followed it would move the wrong chance; and when it does
    not say which model build and commit it was taken on, as every stored one does."""
    where = f"the stored verdict of {TAG} on {half}"
    try:
        found = read_verdict(stored)
    except InputError as err:
        raise InputError(f"{where}: {err}") from None
    if (found.version, found.half) != (TAG, half):
        raise InputError(f"{where} says it is of another version or another half")
    if not (found.model_build and found.commit):
        raise InputError(f"{where} does not say which model build and commit it was taken on")
    return found


# --- the accuracy table ------------------------------------------------------------------------------

@dataclass(frozen=True)
class Table:
    """The accuracy table of a decided half, over its scored flights."""
    # for each band of chance, lowest first: the flights the blend put in it and how many of them were delayed
    # (cancelled), then the same for the model
    rows: tuple[tuple[int, int, int, int], ...]
    flights: int  # the scored flights, each once in the blend's columns and once in the model's


def table(scored_: Sequence[Scored], weather_kept: bool) -> Table:
    """The table over every scored flight, those after the close too. A chance on an edge is in the band above. The
    model is the one its verdict kept."""
    bands = [[0, 0, 0, 0] for _ in range(len(EDGES) + 1)]
    for s, ours in zip(scored_, _models(scored_, weather_kept)):
        for first, chance in ((0, s.blend), (2, ours)):
            band = bands[bisect_right(EDGES, chance)]
            band[first] += 1
            band[first + 1] += s.y
    return Table(tuple((a, b, c, d) for a, b, c, d in bands), len(scored_))


# --- a half's test on one night's model --------------------------------------------------------------

@dataclass(frozen=True)
class Decided:
    """A half whose test has closed, on one night."""
    verdict: Verdict  # tonight's own names no build
    taken: bool  # tonight's own, not stored yet
    table: Table  # over every flight scored by now, by the model the verdict kept


def decide(half: str, now: Moment, folder: NightFiles, start: datetime) -> Decided | None:
    """All that the night of the model `now` may say of the half's test. None while it is undecided, and then nothing
    more: not how many flights are scored nor how near the close is, to anyone.

    A stored verdict stands: it is followed as it is, whatever this model or the chance files would give. Without one,
    the test's close and the flights that still wait for it are read from the same model as the scored flights, and the
    verdict is the one its own file gives back, so that this night and every later one follow the same."""
    found = scored(half, now.table, now.obs, now.snaps, now.flights, folder, start)
    stored = folder.verdict(half)
    if stored is not None:
        verdict = stored_verdict(half, stored)
    else:
        close = closes_at(half, found, waiting(now.table, now.obs, now.snaps, now.flights, start), start)
        if close is None:
            return None
        verdict = read_verdict(body(take(half, found, close, start, now.last)))
    return Decided(verdict, taken=stored is None, table=table(found, verdict.weather_kept))
