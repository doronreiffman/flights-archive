"""Learning the forecast model's two weights, once for each half, before the tag (docs/forecast-model.md, "What is
learned, and when"; "As it stood then", its last paragraph):

    PYTHONPATH=src .venv/bin/python -m timeline.learn --model data/model-<date> --half delays --out data/forecast/learn

and the same with `--half cancellations`, which says less ("What the cancellation half says", below).

Each night is rebuilt as the list stood at 01:30 UTC. Each past flight of the 24-hour row then gets the chance the
formula, without the level and the weather, would have given it on the last night before its 24-hour point, at every
pair of weights on the ladder; and the blend's own chance beside it, from the same night. The pair with the lowest
average squared gap between chance and what happened wins. The owner reads the result and the winning pair is written
into recipe.py by hand: nothing here changes a page.

Two things are read at the end and not as they stood: which numbers make one flight, and a result that changed late.
So a cancelled flight counts once it was cancelled for good (`ended_at`). One that was put back on the list and
cancelled again is in no record during its first cancelled stretch, though the blend counted it then. In return, no
flight's own result is ever in the records it is scored from: at its 24-hour point the list showed one of its numbers
as not cancelled, so its ending came after the list of its night.
A few flights are scored here that the public test never would score: those first listed after the 01:30 list of their
night, and those that list showed as cancelled and a later one put back. They stay in: to leave the first out would
mean reading when a flight was first listed, which is a sign's ground, and the second are too few for a rule.

What the cancellation half says: the pair, whether a weight at an end of the ladder won, whether the pair is ahead of
the blend, and where the file is. No score and no count of flights or nights, in an error neither, until the frozen
record's gate; they are in the file alone.
Part of the recipe. All times are naive UTC; no random numbers and no clock.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import traceback
from bisect import bisect_right
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from itertools import takewhile
from pathlib import Path
from typing import NamedTuple

from . import blend, counting, pooled, rates, weather
from .load import load
from .pooled import CANCELLATIONS, DELAYS, ROW, Key, Past
from .recipe import HALVES, Weights

LADDER = (5, 10, 20, 50, 100, 200, 500)
PAIRS = tuple(Weights(airline, number) for airline in LADDER for number in LADDER)
FLOWN = ("DEPARTED", "LANDED")  # what the list shows for a number that flew
PLACES = 12  # a score is rounded to these decimals, so that pairs equal but for the computer's rounding tie


class Refused(ValueError):
    """Why there is no result, in words the command prints. It holds no count and no score."""


class Learned(NamedTuple):
    weights: Weights  # the pair that wins
    score: float  # its average squared gap between chance and what happened: lower is better
    blend_score: float  # the blend's, on the same flights from the same nights
    flights: int  # the flights scored
    nights: int  # the nights they were read from
    scores: dict[Weights, float]  # every pair's

    @property
    def at_an_end(self) -> bool:
        """Whether either weight is the ladder's lowest or highest, so that one beyond it might have done better."""
        return any(weight in (LADDER[0], LADDER[-1]) for weight in self.weights)

    @property
    def ahead(self) -> bool:
        """Whether the pair scores better than the blend. Equal is not ahead."""
        return self.score < self.blend_score


# --- each flight's own facts -------------------------------------------------------------------------

def flown_at(table: list[dict], obs: list[dict], flights_: list[counting.Flight]) -> dict[tuple, datetime]:
    """When the list had shown that each flight flew, by the flight's key: the first list that showed one of its
    numbers DEPARTED or LANDED, or 48 hours after its time when none did."""
    st = counting.stretches(table, obs)
    return {f.key: min((s.from_at for fid in f.numbers for s in st[fid] if s.status in FLOWN),
                       default=f.key[2] + counting.CLOSED_AFTER) for f in flights_}


def ended_at(table: list[dict], obs: list[dict], snaps: list[dict],
             flights_: list[counting.Flight]) -> dict[tuple, datetime]:
    """When the list had shown how each flight ended, by the flight's key: `flown_at`, and for a cancelled flight when
    it was cancelled for good. That is the latest of its numbers' times: for a number that ended listed as cancelled,
    the start of its last stretch as such, whatever else about it changed in between; for any other, the first list
    that no longer showed it. datetime.max when there is none, the number being on the newest list: the flight has not
    ended (C10's rule 2)."""
    by_id, st = {r["flight_id"]: r for r in table}, counting.stretches(table, obs)
    lists = [s["fetched_at"] for s in snaps]

    def since(fid: str) -> datetime:
        number = by_id[fid]
        if number["outcome"] == "canceled":
            return min(s.from_at for s in takewhile(lambda s: s.status == "CANCELED", reversed(st[fid])))
        following = bisect_right(lists, number["last_seen_at"])
        return lists[following] if following < len(lists) else datetime.max

    return flown_at(table, obs, flights_) | {
        f.key: max(since(fid) for fid in f.numbers) for f in flights_ if f.result == "cancelled"}


class _Fact(NamedTuple):
    """A flight a half's records can hold, with what no night changes about it."""
    flight: counting.Flight
    at: datetime  # from this list on it is known how the flight ended
    y: int  # 1 when it was delayed (for the other half, cancelled), else 0
    numbers: tuple[Key, ...]
    rows: frozenset[int]  # the checkpoints whose time-left rows it is in


def _cells(table: list[dict], obs: list[dict], snaps: list[dict],
           flights_: list[counting.Flight]) -> list[counting.Cell]:
    return counting.cells(flights_, counting.passings(counting.stretches(table, obs), counting.holes(snaps)))


def _facts(half: str, table: list[dict], flights_: list[counting.Flight], ended: Mapping[tuple, datetime],
           cells: Iterable[counting.Cell]) -> dict[tuple, _Fact]:
    """The facts, by its key, of every flight that flew; for cancellations, of every flight with a known result."""
    by_id = {r["flight_id"]: r for r in table}
    if half == DELAYS:
        held = [(f, int(blend.delayed(f, by_id))) for f in flights_ if f.result == "operated"]
    elif half == CANCELLATIONS:
        held = [(f, counting.counted(f).k) for f in flights_ if f.result != "unknown"]
    else:
        raise ValueError(f"the model has no half named {half!r}")
    rows: dict[tuple, set[int]] = {}
    for c in cells:
        rows.setdefault(c.flight.key, set()).add(c.h)
    return {f.key: _Fact(f, ended[f.key], y, tuple(pooled._numbers(f, by_id)), frozenset(rows.get(f.key, ())))
            for f, y in held}


# --- one night's records -----------------------------------------------------------------------------

def _by_number(flights_: Iterable[_Fact]) -> list[tuple[Key, int]]:
    return [(key, p.y) for p in flights_ for key in p.numbers]


def _tallies(half: str, flights_: Iterable[tuple]) -> dict:
    """The blend's tally of each name, from one (name, y) a flight. For delays each of them flew; for cancellations
    none is counted as delayed, since no delay chance is read from them."""
    def tally(k: int, n: int) -> blend.Tally:
        cancelled, delayed = (0, k) if half == DELAYS else (k, 0)
        return blend.Tally(flights=n, cancelled=cancelled, flew=n - cancelled, delayed=delayed, cancelled_days=(),
                           last_cancelled=None)

    return {name: tally(c.k, c.n) for name, c in pooled._tally(flights_).items()}


def _rate(flights_: Iterable[_Fact]) -> rates.Rate:
    return rates.rate([rates.Counted(p.y, p.flight.airline, p.flight.day) for p in flights_])


def _night(half: str, night: date, facts: Iterable[_Fact]) -> tuple[pooled.Records, blend.Records]:
    """`stood`, from the facts."""
    board = datetime.combine(night, weather.BOARD)
    closed_until = board - counting.CLOSED_AFTER
    shown = [p for p in facts if p.at <= board]
    closed = [p for p in shown if p.flight.key[2] <= closed_until]
    total, rows, delay = _rate([]), dict.fromkeys(counting.CHECKPOINTS, _rate([])), dict.fromkeys("DA", _rate([]))
    if half == DELAYS:
        held, delay = shown, {d: _rate(p for p in closed if p.flight.key[0] == d) for d in delay}
        airlines = [((p.flight.airline, p.flight.key[0]), p.y) for p in held]
    else:
        held, total, rows = closed, _rate(closed), {h: _rate(p for p in closed if h in p.rows) for h in rows}
        airlines = [((p.flight.airline, ""), p.y) for p in held]
    airport = blend.Airport(total=total, rows=rows, delay=delay)
    ours = pooled.Records(numbers={half: pooled._tally(_by_number(held))}, airlines={half: pooled._tally(airlines)},
                          airport=airport, closed_until=closed_until)
    blended = blend.Records(numbers=_tallies(half, _by_number(shown)),
                            airlines=_tallies(half, ((p.flight.airline, p.y) for p in shown)),
                            airport=airport, published={})
    return ours, blended


def stood(half: str, night: date, table: list[dict], obs: list[dict], snaps: list[dict],
          flights_: list[counting.Flight], ended: Mapping[tuple, datetime]) -> tuple[pooled.Records, blend.Records]:
    """The model's records and the blend's as the list had shown them by 01:30 UTC of `night`. `flights_` are the
    table's as of the last sighting in `snaps`, no earlier than that list, and `ended` is `ended_at` of them. No flight
    whose ending the list had not shown by then is in any of the records, the airport's included.

    For delays: a number's and an airline's flights that flew, and of those, for the airport's share, the ones closed
    by then too. For cancellations: the blend's hold every flight whose ending was shown; the model's, the airport's
    total and the time-left rows, only those closed by then too. The rows are the frozen counting's (C5 to C7): what
    the list showed at a closed flight's checkpoints does not change later, so a night's row is the part of the whole
    record's that was closed by then.

    The other half's side stays empty and gives no chance, and a number or an airline with no flight is missing."""
    return _night(half, night, _facts(half, table, flights_, ended, _cells(table, obs, snaps, flights_)).values())


# --- the scores --------------------------------------------------------------------------------------

def _scored(table: list[dict], cells: Iterable[counting.Cell], facts: Mapping[tuple, _Fact]) -> dict[date, list[Past]]:
    """The flights of `facts` in the 24-hour row, each by its lead number (C8), under the night whose chances were the
    newest at its 24-hour point. No flag is read: these chances leave the weather out."""
    by_id = {r["flight_id"]: r for r in table}
    nights: dict[date, list[Past]] = {}
    for c in cells:
        if c.h == ROW and c.flight.key in facts:
            lead = blend.lead(c.flight, by_id)
            nights.setdefault(weather.night_of(c.t), []).append(
                Past((lead["airline"], lead["flight_no"], lead["direction"]), c.flight.airline, c.flight.day,
                     facts[c.flight.key].y, "unknown"))
    return dict(sorted(nights.items()))


def _blends(half: str, r: blend.Records, p: Past) -> float | None:
    """The blend's chance of the flight, on the 24-hour row."""
    number, airline = r.numbers.get(p.key, blend.EMPTY), r.airlines.get(p.airline, blend.EMPTY)
    if half == DELAYS:
        return blend.delay_chance(number, airline, r.airport, p.key[2])
    return blend.cancel_chance(number, airline, r.airport, ROW)


def _score(gaps: list[float]) -> float:
    return round(math.fsum(gaps) / len(gaps), PLACES)


def learn(half: str, table: list[dict], obs: list[dict], snaps: list[dict]) -> Learned:
    """The pair of the ladder with the lowest score on the model `load` returns; of pairs that tie, the one with the
    larger airline weight, then the larger number weight. A flight that any of the formulas gives no chance is left
    out of every score, the blend's too. Refused when that leaves none."""
    flights_ = counting.flights(table, counting.last_sighting(snaps))
    cells = _cells(table, obs, snaps, flights_)
    facts = _facts(half, table, flights_, ended_at(table, obs, snaps, flights_), cells)
    gaps: dict[Weights, list[float]] = {w: [] for w in PAIRS}
    blends: list[float] = []
    nights = set()  # those with a scored flight
    for night, past in _scored(table, cells, facts).items():
        ours, blended = _night(half, night, facts.values())
        for p in past:
            chances = [pooled.raw(half, ours, p.key, p.airline, ROW, w) for w in PAIRS]
            theirs = _blends(half, blended, p)
            if theirs is None or None in chances:
                continue
            for w, chance in zip(PAIRS, chances):
                gaps[w].append((chance - p.y) ** 2)
            blends.append((theirs - p.y) ** 2)
            nights.add(night)
    if not blends:
        raise Refused("There is no flight to score: none was on the list a day ahead with a chance from the night "
                      "before.")
    scores = {w: _score(own) for w, own in gaps.items()}
    best = min(scores.values())
    winner = max(w for w in PAIRS if scores[w] == best)  # pairs compare by airline, then by number
    return Learned(winner, best, _score(blends), len(blends), len(nights), scores)


# --- the command -------------------------------------------------------------------------------------

def text(half: str, found: Learned, last: datetime, path: Path) -> str:
    """What the command prints, one line each: `last` is the model's last sighting and `path` the file with every
    pair's score. For cancellations no number but the pair's two and those in the path."""
    def yes(on: bool) -> str:
        return "yes" if on else "no"

    pair = f"The pair that wins: {found.weights.airline} for the airline, {found.weights.number} for the flight number."
    ahead = f"The pair is ahead of the blend: {yes(found.ahead)}."
    file = f"Every pair's score is in {path}"
    if half == CANCELLATIONS:
        lines = [f"Learning the weights for {half}.",
                 pair,
                 f"Won by a weight at an end of the ladder, its lowest or its highest: {yes(found.at_an_end)}.",
                 ahead,
                 file,
                 "Tell the session the pair and the two answers, and nothing from that file."]
    else:
        lines = [f"Learning the weights for {half}, on the lists up to {last:%Y-%m-%d %H:%M} UTC.",
                 f"Flights scored: {found.flights:,}, from the records of {found.nights} nights.",
                 pair,
                 f"Its score: {found.score:.6f}. The blend's: {found.blend_score:.6f}. Lower is better.",
                 f"Won by a weight at an end of the ladder, {LADDER[0]} or {LADDER[-1]}: {yes(found.at_an_end)}.",
                 ahead,
                 file]
    return "\n".join(lines) + "\n"


def _run(model: Path, half: str, out: Path) -> str:
    """Learn from the model, write every pair's score, and give what to print."""
    if not (model / "flights.parquet").exists():
        raise Refused(f"no model under {model}; run model.build first")
    table, obs, snaps = load(model)
    found = learn(half, table, obs, snaps)
    last = counting.last_sighting(snaps)
    # A folder for each half, so that nobody sent to read the delays' scores comes upon the cancellations'. The file is
    # not named by the model's folder, which is often just `model`.
    path = out / half / f"{last:%Y%m%dT%H%M%SZ}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "half": half, "weights": found.weights._asdict(), "score": found.score, "blend_score": found.blend_score,
        "flights": found.flights, "nights": found.nights, "at_an_end": found.at_an_end, "ahead": found.ahead,
        "scores": [w._asdict() | {"score": score} for w, score in found.scores.items()]}, indent=1) + "\n",
        encoding="utf-8")
    return text(half, found, last, path)


def main(argv: list[str] | None = None) -> int:
    """Print the result and write it, with every pair's score, to <out>/<half>/<the model's last sighting>.json. Exit
    0, or 2 with no model or no flight to score. Any other error of the cancellation half is told by its kind and the
    function it came from, exit 1: its own words and its traceback could hold a count, as the frozen counting's do."""
    parser = argparse.ArgumentParser(prog="python -m timeline.learn", description="The forecast model's weights, "
                                     "learned from past nights (docs/forecast-model.md, \"What is learned, and "
                                     "when\").")
    parser.add_argument("--model", type=Path, required=True, help="the model folder (data/model-<date>)")
    parser.add_argument("--half", choices=HALVES, required=True, help="which chance's weights to learn")
    parser.add_argument("--out", type=Path, required=True, help="the folder that holds each half's scores")
    args = parser.parse_args(argv)
    try:
        said = _run(args.model, args.half, args.out)
    except Refused as reason:
        print(reason, file=sys.stderr)
        return 2
    except Exception as fault:
        if args.half != CANCELLATIONS:
            raise
        where = traceback.extract_tb(fault.__traceback__)[-1].name
        print(f"The learning stopped on a fault, {type(fault).__name__} in {where}. Nothing was learned. Tell the "
              "session this line; the fault's own words are left out, since they can hold a count.", file=sys.stderr)
        return 1
    print(said, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
