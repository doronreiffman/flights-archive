"""Learning the forecast model's two weights, once for each half, before the tag (docs/forecast-model.md, "What is
learned, and when"; "As it stood then", its last paragraph):

    PYTHONPATH=src .venv/bin/python -m timeline.learn --model data/model-<date> --half delays --out data/forecast/learn

Each night is rebuilt as the list stood at 01:30 UTC. Each past flight of the 24-hour row then gets the chance the
formula, without the level and the weather, would have given it on the last night before its 24-hour point, at every
pair of weights on the ladder; and the blend's own chance beside it, from the same night. The pair with the lowest
average squared gap between chance and what happened wins. The owner reads the result and the winning pair is written
into recipe.py by hand: nothing here changes a page.

Two things are read at the end and not as they stood: which numbers make one flight, and a result that changed late.
A few flights are scored here that the public test never would score, those first listed after the 01:30 list of their
night. They stay in: leaving them out would mean reading when a flight was first listed, which is a sign's ground.
Part of the recipe. Only the delay half is built. All times are naive UTC; no random numbers and no clock.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from pathlib import Path
from typing import NamedTuple

from . import blend, counting, pooled, rates, weather
from .load import load
from .pooled import DELAYS, ROW, Count, Key, Past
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


class _Fact(NamedTuple):
    """A flight a half's records can hold, with what no night changes about it."""
    flight: counting.Flight
    at: datetime  # from this list on it is known how the flight ended
    y: int  # 1 when it was delayed, else 0
    numbers: tuple[Key, ...]


def _built(half: str) -> None:
    """Refuses the half whose learning is not written yet."""
    if half != DELAYS:
        raise Refused(f"Learning the weights for {half} is not built yet; only {DELAYS} is.")


def _facts(half: str, table: list[dict], flights_: list[counting.Flight],
           ended: Mapping[tuple, datetime]) -> dict[tuple, _Fact]:
    """The facts of every flight that flew, by its key."""
    _built(half)
    by_id = {r["flight_id"]: r for r in table}
    return {f.key: _Fact(f, ended[f.key], int(blend.delayed(f, by_id)), tuple(pooled._numbers(f, by_id)))
            for f in flights_ if f.result == "operated"}


# --- one night's records -----------------------------------------------------------------------------

def _tallies(flights_: Iterable[tuple]) -> dict:
    """The blend's tally of each name, from one (name, delayed) a flight, each of which flew."""
    return {name: blend.Tally(flights=c.n, cancelled=0, flew=c.n, delayed=c.k, cancelled_days=(), last_cancelled=None)
            for name, c in pooled._tally(flights_).items()}


def _night(night: date, facts: Iterable[_Fact]) -> tuple[pooled.Records, blend.Records]:
    """`stood`, from the facts."""
    board = datetime.combine(night, weather.BOARD)
    closed_until = board - counting.CLOSED_AFTER
    shown = [p for p in facts if p.at <= board]
    nothing = rates.rate([])
    airport = blend.Airport(
        total=nothing, rows=dict.fromkeys(counting.CHECKPOINTS, nothing),
        delay={d: rates.rate([rates.Counted(p.y, p.flight.airline, p.flight.day) for p in shown
                              if p.flight.key[0] == d and p.flight.key[2] <= closed_until]) for d in ("D", "A")})
    numbers = [(key, p.y) for p in shown for key in p.numbers]
    ours = pooled.Records(
        numbers={DELAYS: pooled._tally(numbers)},
        airlines={DELAYS: pooled._tally(((p.flight.airline, p.flight.key[0]), p.y) for p in shown)},
        airport=airport, closed_until=closed_until)
    blended = blend.Records(numbers=_tallies(numbers), airlines=_tallies((p.flight.airline, p.y) for p in shown),
                            airport=airport, published={})
    return ours, blended


def stood(half: str, night: date, table: list[dict], obs: list[dict], snaps: list[dict],
          flights_: list[counting.Flight], ended: Mapping[tuple, datetime]) -> tuple[pooled.Records, blend.Records]:
    """The model's records and the blend's as the list had shown them by 01:30 UTC of `night`, `ended` being
    `flown_at` of the same flights. For delays: a number's and an airline's flights that the list had shown flown by
    then, and of those, for the airport's share, the ones closed by then too. The other half's side stays empty and
    gives no chance, and a number or an airline with no flight is missing. `obs` and `snaps` are not read for
    delays: they are for the cancellation half's time-left curve."""
    return _night(night, _facts(half, table, flights_, ended).values())


# --- the scores --------------------------------------------------------------------------------------

def _scored(table: list[dict], obs: list[dict], snaps: list[dict], flights_: list[counting.Flight],
            facts: Mapping[tuple, _Fact]) -> dict[date, list[Past]]:
    """The flights of `facts` in the 24-hour row, each by its lead number (C8), under the night whose chances were the
    newest at its 24-hour point. No flag is read: these chances leave the weather out."""
    by_id = {r["flight_id"]: r for r in table}
    nights: dict[date, list[Past]] = {}
    for c in counting.cells(flights_, counting.passings(counting.stretches(table, obs), counting.holes(snaps))):
        if c.h == ROW and c.flight.key in facts:
            lead = blend.lead(c.flight, by_id)
            nights.setdefault(weather.night_of(c.t), []).append(
                Past((lead["airline"], lead["flight_no"], lead["direction"]), c.flight.airline, c.flight.day,
                     facts[c.flight.key].y, "unknown"))
    return dict(sorted(nights.items()))


def _score(gaps: list[float]) -> float:
    return round(math.fsum(gaps) / len(gaps), PLACES)


def learn(half: str, table: list[dict], obs: list[dict], snaps: list[dict]) -> Learned:
    """The pair of the ladder with the lowest score on the model `load` returns; of pairs that tie, the one with the
    larger airline weight, then the larger number weight. A flight that any of the formulas gives no chance is left
    out of every score, the blend's too. Refused when that leaves none."""
    flights_ = counting.flights(table, counting.last_sighting(snaps))
    facts = _facts(half, table, flights_, flown_at(table, obs, flights_))
    gaps: dict[Weights, list[float]] = {w: [] for w in PAIRS}
    blends: list[float] = []
    nights = set()  # those with a scored flight
    for night, past in _scored(table, obs, snaps, flights_, facts).items():
        ours, blended = _night(night, facts.values())
        for p in past:
            chances = [pooled.raw(half, ours, p.key, p.airline, ROW, w) for w in PAIRS]
            theirs = blend.delay_chance(blended.numbers.get(p.key, blend.EMPTY),
                                        blended.airlines.get(p.airline, blend.EMPTY), blended.airport, p.key[2])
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
    """What the command prints for delays, one line each: `last` is the model's last sighting and `path` the file with
    every pair's score."""
    def yes(on: bool) -> str:
        return "yes" if on else "no"

    return "\n".join([
        f"Learning the weights for {half}, on the lists up to {last:%Y-%m-%d %H:%M} UTC.",
        f"Flights scored: {found.flights:,}, from the records of {found.nights} nights.",
        f"The pair that wins: {found.weights.airline} for the airline, {found.weights.number} for the flight number.",
        f"Its score: {found.score:.6f}. The blend's: {found.blend_score:.6f}. Lower is better.",
        f"Won by a weight at an end of the ladder, {LADDER[0]} or {LADDER[-1]}: {yes(found.at_an_end)}.",
        f"The pair is ahead of the blend: {yes(found.ahead)}.",
        f"Every pair's score is in {path}",
    ]) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Print the result and write it, with every pair's score, to <out>/<the model's last sighting>/<half>.json. Exit
    0, or 2 with no model, no flight to score or a half that is not built."""
    parser = argparse.ArgumentParser(prog="python -m timeline.learn", description="The forecast model's weights, "
                                     "learned from past nights (docs/forecast-model.md, \"What is learned, and "
                                     "when\").")
    parser.add_argument("--model", type=Path, required=True, help="the model folder (data/model-<date>)")
    parser.add_argument("--half", choices=HALVES, required=True, help="which chance's weights to learn")
    parser.add_argument("--out", type=Path, required=True, help="the folder that holds each model's scores")
    args = parser.parse_args(argv)
    try:
        _built(args.half)  # before the model is read
        if not (args.model / "flights.parquet").exists():
            raise Refused(f"no model under {args.model}; run model.build first")
        table, obs, snaps = load(args.model)
        found = learn(args.half, table, obs, snaps)
    except Refused as reason:
        print(reason, file=sys.stderr)
        return 2
    last = counting.last_sighting(snaps)
    path = args.out / f"{last:%Y%m%dT%H%M%SZ}" / f"{args.half}.json"  # not the model folder's name, often just `model`
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "half": args.half, "weights": found.weights._asdict(), "score": found.score, "blend_score": found.blend_score,
        "flights": found.flights, "nights": found.nights, "at_an_end": found.at_an_end, "ahead": found.ahead,
        "scores": [w._asdict() | {"score": score} for w, score in found.scores.items()]}, indent=1) + "\n",
        encoding="utf-8")
    print(text(args.half, found, last, path), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
