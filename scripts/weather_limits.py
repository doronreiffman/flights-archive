"""The count that sets the bad-weather limits, run once by hand before the recipe is fixed (docs/forecast-model.md,
"Bad weather: the one new factor", "The limits must mean bad, not cold"). Run from the repository root, once
scripts/past_weather.py has fetched the past nights:

    PYTHONPATH=src .venv/bin/python scripts/weather_limits.py --model DIR --inputs DIR

It counts, for each airport, the share of its flights whose weather there was bad by the limits, and steps the limits
until no airport is above 1 in 5 or a limit would move a fourth time. It prints the count and each step, and writes
nothing: the three limits go into src/timeline/recipe.py by hand.

A flight is counted when it was on the list 24 hours before the time shown then, and not as cancelled. It is read by
the run its own night had, at the time shown then, as the model will read it (timeline.chances.past_flights). No
result is set beside the weather here, and none is printed: the limits are chosen before anyone has looked. (Which
numbers make one flight is the counting rule's, C1, and that rule alone looks at how a number ended.)

It also says how many of the readings on file are missing and the highest of each kind, because a service may write a
filler such as 9999 where it has no value, and one read as weather would raise flags in silence.

Exit 0 with the three limits; 1 when a limit would move a fourth time: the owner decides; 2 when it cannot count.
"""
from __future__ import annotations

import argparse
import sys
import textwrap
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

from timeline import counting, weather
from timeline.chances import A_DAY_AHEAD
from timeline.inputs import Folder, InputError, Weather
from timeline.load import load
from timeline.pooled import ROW
from timeline.recipe import Limits
from timeline.weather import Hours

# scripts/past_weather.py reads the files it wrote. That reading is imported from there, the script's own folder put on
# the path, so that a file that cannot be read is named in the same words by both.
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.append(str(SCRIPTS))
from past_weather import Refused, night_files  # noqa: E402

FIRST = Limits(60, 1000, 1)  # the design's, before any step. Not recipe.LIMITS: that will hold what this ends with
LEAST = 20  # an airport with fewer flights is not counted
MOST_STEPS = 3  # of one limit
# Each limit by weather.tripped's name for it, in the order a tie goes: its field, its step, its unit, and what a flight
# past it had
STEPS = {"gusts": ("gust_kmh", 10, "km/h", "strong gusts"), "visibility": ("visibility_m", -200, "m", "low visibility"),
         "snow": ("snow_cm", 1, "cm", "snow")}
# The readings, in the order of weather.Reading, with their unit and a value far past any storm: a highest reading
# there is called a filler. A visibility has none: a high one is good weather
READINGS = (("Gusts", "km/h", 500), ("Visibility", "m", None), ("Snow in one hour", "cm", 100))


class Plane(NamedTuple):
    """A flight at one of its two airports."""
    hours: Hours  # the weather there, by the run its night had
    due: datetime  # when it is due there


class Share(NamedTuple):
    flagged: int  # the flights with bad weather at the airport
    flights: int  # those whose weather there is known

    @property
    def above(self) -> bool:
        return 5 * self.flagged > self.flights


class Step(NamedTuple):
    airport: str  # the one with the highest share
    share: Share  # its share before the step
    limit: str
    behind: int  # how many of its flagged flights passed that limit
    limits: Limits  # after the step
    shares: dict[str, Share]  # every airport's, after it


class Result(NamedTuple):
    limits: Limits
    first: dict[str, Share]  # every airport's share by the first limits
    steps: list[Step]
    shares: dict[str, Share]  # by the last ones
    stuck: str | None  # the limit that would have moved a fourth time


class Gathered(NamedTuple):
    planes: dict[str, list[Plane]]  # by airport
    flights: int  # those with a file for their night
    left_out: int  # those without one
    unplaced: list[str]  # the airports with no position, whose own weather is not known


# --- the flights -------------------------------------------------------------------------------------

def gather(table: list[dict], obs: list[dict], snaps: list[dict], weathers: Mapping[datetime, Weather]) -> Gathered:
    """Every flight of the 24-hour row, at each of its airports, with the weather its night had."""
    # counting.cells takes closed flights with a known result. Each stands in as one here, so that the rule places
    # those still ahead too, and no result is read
    alike = [replace(f, closed=True, result="operated")
             for f in counting.flights(table, counting.last_sighting(snaps))]
    passed = counting.passings(counting.stretches(table, obs), counting.holes(snaps))
    planes: dict[str, list[Plane]] = {}
    flights = left_out = 0
    unplaced = set()
    for c in counting.cells(alike, passed):
        if c.h != ROW:
            continue
        night = weathers.get(weather.run_of(weather.night_of(c.t)))
        if night is None:
            left_out += 1
            continue
        flights += 1
        direction, airport = c.flight.key[:2]
        for code in {weather.HOME, airport}:
            due = weather.due(direction, code, c.t + A_DAY_AHEAD)
            if due is None:
                unplaced.add(code)
            elif code in night.hours:
                planes.setdefault(code, []).append(Plane(night.hours[code], due))
    return Gathered(planes, flights, left_out, sorted(unplaced))


# --- the count and the steps -------------------------------------------------------------------------

def count(planes: Mapping[str, list[Plane]], limits: Limits) -> dict[str, Share]:
    """Each airport's share by these limits, of the flights whose weather there is known, in code order."""
    shares = {}
    for code, own in sorted(planes.items()):
        known = [bad for plane in own if (bad := weather.reads(plane.hours, plane.due, limits)) is not None]
        if len(known) >= LEAST:
            shares[code] = Share(sum(known), len(known))
    return shares


def above(shares: Mapping[str, Share]) -> list[str]:
    """The airports above 1 in 5: the highest share first, then the one with more flights, then by code."""
    return sorted((code for code, share in shares.items() if share.above),
                  key=lambda code: (-Fraction(*shares[code]), -shares[code].flights, code))


def work_out(planes: Mapping[str, list[Plane]]) -> Result:
    limits, steps = FIRST, []
    first = shares = count(planes, limits)
    while high := above(shares):
        airport = high[0]
        passed = Counter(name for plane in planes[airport] for name in weather.tripped(*plane, limits))
        limit = max(STEPS, key=lambda name: passed[name])  # the first of STEPS when they tie
        if sum(step.limit == limit for step in steps) == MOST_STEPS:
            return Result(limits, first, steps, shares, limit)
        field, by, *_ = STEPS[limit]
        limits = limits._replace(**{field: getattr(limits, field) + by})
        before, shares = shares[airport], count(planes, limits)
        steps.append(Step(airport, before, limit, passed[limit], limits, shares))
    return Result(limits, first, steps, shares, None)


# --- what it prints ----------------------------------------------------------------------------------

def on_file(weathers: Iterable[Weather]) -> list[str]:
    """A line for each kind of reading: the share that is missing and the highest value on file."""
    readings = [reading for night in weathers for hours in night.hours.values() for reading in hours.values()]
    lines = []
    for (name, unit, filler), column in zip(READINGS, zip(*readings)):
        known = [value for value in column if value is not None]
        line = f"{name}: {1 - len(known) / len(column):.1%} of readings missing."
        if known:
            line += f" The highest is {max(known):,.10g} {unit}."
            if filler is not None and max(known) > filler:
                line += " That looks like a filler, not weather: tell the session before anything goes on."
        lines.append(line)
    return lines


def _table(shares: Mapping[str, Share]) -> list[str]:
    flagged = sorted((code for code in shares if shares[code].flagged),
                     key=lambda code: (-Fraction(*shares[code]), code))
    lines = [f"  {code}: {shares[code].flagged:,} of {shares[code].flights:,} "
             f"({shares[code].flagged / shares[code].flights:.1%}){', above 1 in 5' if shares[code].above else ''}"
             for code in flagged]
    none = [code for code in shares if not shares[code].flagged]
    if none:
        lines += textwrap.wrap(f"None at: {', '.join(none)}", 100, initial_indent="  ", subsequent_indent="    ")
    return lines


def _above(shares: Mapping[str, Share]) -> str:
    return ", ".join(f"{code} {shares[code].flagged:,} of {shares[code].flights:,}" for code in above(shares)) or "none"


def _limits(limits: Limits) -> str:
    return ", ".join(f"{name} {getattr(limits, field):,} {unit}" for name, (field, _, unit, _) in STEPS.items())


def text(found: Gathered, result: Result, weathers: Collection[Weather]) -> str:
    lines = [f"Flights counted: {found.flights:,}, each by the forecast of its own night."
             + (f" No file for their night: {found.left_out:,} more." if found.left_out else ""),
             "No flight's result was set beside the weather."]
    if found.unplaced:
        lines.append(f"No position, so their own weather is not known: {', '.join(found.unplaced)}.")
    lines += ["", f"The weather on file, from {len(weathers)} nights:", *on_file(weathers), "",
              f"Bad weather is gusts of {FIRST.gust_kmh} km/h or more, visibility under {FIRST.visibility_m:,} m, or "
              f"{FIRST.snow_cm} cm of snow or more in three hours.",
              f"Flights with bad weather at each airport, where at least {LEAST} have a forecast:",
              *_table(result.first), ""]
    limits = FIRST
    for n, step in enumerate(result.steps, 1):
        field, _, unit, had = STEPS[step.limit]
        lines += [f"Step {n}. {step.airport} has the highest share. Of its {step.share.flagged} flights with bad "
                  f"weather, {step.behind} had {had}.",
                  f"The limit for {step.limit} goes from {getattr(limits, field):,} {unit} to "
                  f"{getattr(step.limits, field):,} {unit}, at every airport.",
                  f"Above 1 in 5 now: {_above(step.shares)}.", ""]
        limits = step.limits
    if result.steps:
        lines += ["Flights with bad weather at each airport, by the new limits:", *_table(result.shares), ""]
    if result.stuck is None:
        lines.append(f"No airport is above 1 in 5. The limits: {_limits(result.limits)}.")
    else:
        lines += [f"The limit for {result.stuck} has moved three times and does not move again. Still above 1 in 5: "
                  f"{_above(result.shares)}.",
                  f"The limits stand at {_limits(result.limits)}. You decide before anything goes on."]
    return "\n".join(lines) + "\n"


# --- the command -------------------------------------------------------------------------------------

def report(table: list[dict], obs: list[dict], snaps: list[dict], folder: Folder) -> tuple[str, int]:
    """What the command prints, and its exit code. Refused when no airport has flights enough."""
    weathers = {night.run: night for night in night_files(folder)}
    found = gather(table, obs, snaps, weathers)
    result = work_out(found.planes)
    if not result.first:
        raise Refused(f"No airport has {LEAST} flights with a forecast on file, so there is nothing to count.")
    return text(found, result, weathers.values()), 0 if result.stuck is None else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", type=Path, required=True, help="the model folder")
    parser.add_argument("--inputs", type=Path, required=True, help="the folder that holds weather/")
    args = parser.parse_args(argv)
    try:
        folder = Folder(args.inputs)
        if not folder.weather_runs():
            raise Refused(f"No weather file in {args.inputs}.")
        if not (args.model / "flights.parquet").exists():
            raise Refused(f"No model in {args.model}.")
        said, code = report(*load(args.model), folder)
    except (Refused, InputError) as why:
        print(why, file=sys.stderr)
        return 2
    print(said, end="")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
