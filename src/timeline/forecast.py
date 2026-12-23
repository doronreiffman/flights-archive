"""One night's chances, worked out once in the site build (docs/forecast-model.md, "As it stood then", rule 1): the
pages and the stored chance file both read the Result made here, so the two cannot differ.

Not part of the recipe, so it stays free to change, and it holds no rule: what a chance is, which flights count and what
a flag says are chances.py's and the files it calls. This file opens the stored files through inputs.Folder, hands them
on, and keeps what comes back. All times are naive UTC; no clock.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import NamedTuple

from . import airports, blend, chances, counting, pooled, weather
from .inputs import Folder
from .recipe import HALVES, Recipe
from .weather import Hours


@dataclass(frozen=True)
class Result:
    """A night's chances and all that its chance file says of them."""
    days: dict[str, chances.Day]  # each day ahead by its flight_id, in the order given
    figures: dict[str, pooled.Figures]  # by half; empty while the recipe is off
    run: datetime | None  # the run of the weather the days' flags were read from; None when its file is not there
    no_position: tuple[str, ...]  # of Ben Gurion and the days' airports, those airports.py does not place
    last: datetime  # the last sighting, the moment of every record here
    blended: blend.Records
    pooled_: pooled.Records | None  # None while the recipe is off
    recipe: Recipe
    # empty until a half's decision night is built
    verdicts: dict[str, object] = field(default_factory=dict)  # by half
    taken: tuple[str, ...] = ()  # the halves whose verdict is tonight's
    tables: dict[str, object] = field(default_factory=dict)  # by half

    def body(self, written: datetime, build_id: str, commit: str) -> bytes:
        """The night's chance file, for a night with the recipe on (chances.body)."""
        return chances.body(tuple(self.days.values()), written=written, build_id=build_id, board_time=self.last,
                            commit=commit, run=self.run, blended=self.blended, pooled_=self.pooled_,
                            figures=self.figures, recipe=self.recipe)


def work_out(table: list[dict], obs: list[dict], snaps: list[dict], flights_: list[counting.Flight],
             blended: blend.Records, ahead: Sequence[chances.DayAhead], folder: Folder, recipe: Recipe) -> Result:
    """The chances of every day in `ahead`, on the model `load` returns. `flights_` and `blended` are the model's as of
    its last sighting, and so is everything worked out from them here."""
    last = counting.last_sighting(snaps)

    def hours(run: datetime) -> Mapping[str, Hours] | None:
        stored = folder.weather(run)
        return None if stored is None else stored.hours

    pooled_, figures = None, {}
    if recipe.on:
        pooled_ = pooled.records(table, flights_, blended, last)
        past = chances.past_flights(table, obs, snaps, flights_, hours, recipe)
        figures = {half: pooled.figures(half, pooled_, past[half], recipe.weights[half]) for half in HALVES}
    days = chances.work_out(ahead, last, blended, pooled_, figures, hours, recipe)
    tonight = weather.tonights_run(last)
    return Result(days={day.ahead.flight_id: day for day in days}, figures=figures,
                  run=tonight if tonight in folder.weather_runs() else None,
                  no_position=tuple(sorted({weather.HOME, *(a.airport for a in ahead)} - airports.POSITIONS.keys())),
                  last=last, blended=blended, pooled_=pooled_, recipe=recipe)


# --- what a page is given --------------------------------------------------------------------------

class PageChances(NamedTuple):
    """The chances a flight page prints (views.flight_page). It works out none of its own."""
    days: Mapping[str, chances.Day]  # by flight_id; at least the page's days ahead
    next: Mapping[str, chances.Three]  # by half: its next flight's, for when no day is ahead (chances.next_chance)
    slots: Mapping[str, str]  # by half: which of a Three's chances is shown


def slot(result: Result, half: str) -> str:
    """Which of a Three's chances the pages show for `half`: the blend's, until its decision night is built."""
    return "blend"


def page(result: Result, key: blend.Key, airline: str) -> PageChances:
    """What the page of the number `key` is given; `airline` is the page's (views.page_flight)."""
    coming = {half: chances.next_chance(half, result.blended, result.pooled_, result.figures, key, airline,
                                        result.recipe) for half in HALVES}
    return PageChances(result.days, coming, {half: slot(result, half) for half in HALVES})
