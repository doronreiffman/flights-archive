"""One night's chances, worked out once in the site build (docs/forecast-model.md, "As it stood then", rule 1): the
pages and the stored chance file both read the Result made here, so the two cannot differ.

Not part of the recipe, so it stays free to change, and it holds no rule: what a chance is, which flights count, as of
which moment, what a flag says and how the night is put together are chances.py's and the files it calls; which flights
are scored, whether a half's test has closed and its verdict are trial.py's. This file opens the stored files through
inputs.Folder, hands them on, and keeps what comes back. Two rules are here all the same, held by what they return
(tests/test_forecast_free_rules.py): which chance a page shows after a verdict (`slot`), and when the weather is asked
for no more (`fetch_over`). All times are naive UTC; no clock.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import NamedTuple

from . import airports, blend, chances, pooled, trial, weather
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
    # of the halves decided by now alone, by half; nothing is kept of one that is not
    verdicts: dict[str, trial.Verdict] = field(default_factory=dict)  # the stored one, or tonight's
    taken: tuple[str, ...] = ()  # the halves whose verdict is tonight's, for the night to store
    tables: dict[str, trial.Table] = field(default_factory=dict)

    def body(self, written: datetime, build_id: str, commit: str) -> bytes:
        """The night's chance file, for a night with the recipe on (chances.body)."""
        return chances.body(tuple(self.days.values()), written=written, build_id=build_id, board_time=self.last,
                            commit=commit, run=self.run, blended=self.blended, pooled_=self.pooled_,
                            figures=self.figures, recipe=self.recipe)


def work_out(now: chances.Moment, ahead: Sequence[chances.DayAhead], folder: Folder, recipe: Recipe) -> Result:
    """The night's chances of every day in `ahead` (chances.night), with the stored weather in `folder`; and once the
    recipe has a start, what the stored chances and verdicts there say of each half's test (trial.decide)."""
    def hours(run: datetime) -> Mapping[str, Hours] | None:
        stored = folder.weather(run)
        return None if stored is None else stored.hours

    night = chances.night(now, ahead, hours, recipe)
    tonight = weather.tonights_run(now.last)
    tests = {} if recipe.start is None else {half: trial.decide(half, now, folder, recipe.start) for half in HALVES}
    decided = {half: test for half, test in tests.items() if test is not None}
    return Result(days={day.ahead.flight_id: day for day in night.days}, figures=night.figures,
                  run=tonight if tonight in folder.weather_runs() else None,
                  no_position=tuple(sorted({weather.HOME, *(a.airport for a in ahead)} - airports.POSITIONS.keys())),
                  last=now.last, blended=now.blended, pooled_=night.pooled_, recipe=recipe,
                  verdicts={half: test.verdict for half, test in decided.items()},
                  taken=tuple(half for half, test in decided.items() if test.taken),
                  tables={half: test.table for half, test in decided.items()})


def fetch_over(verdicts: Mapping[str, trial.Verdict]) -> bool:
    """Whether the weather is asked for no more: both halves are decided, and both verdicts left it out."""
    return all(half in verdicts and not verdicts[half].weather_kept for half in HALVES)


# --- what a page is given --------------------------------------------------------------------------

class PageChances(NamedTuple):
    """The chances a flight page prints (views.flight_page). It works out none of its own."""
    days: Mapping[str, chances.Day]  # by flight_id; at least the page's days ahead
    next: Mapping[str, chances.Three]  # by half: its next flight's, for when no day is ahead (chances.next_chance)
    slots: Mapping[str, str]  # by half: which of a Three's chances is shown


def slot(result: Result, half: str) -> str:
    """Which of a Three's chances the pages show for `half`: the blend's until its test is decided and after a fail;
    after a pass the model's, or the model without its weather number when the verdict left the weather out."""
    verdict = result.verdicts.get(half)
    if verdict is None or not verdict.passed:
        return "blend"
    return "model" if verdict.weather_kept else "plain"


def page(result: Result, key: blend.Key, airline: str) -> PageChances:
    """What the page of the number `key` is given; `airline` is the page's (views.page_flight)."""
    coming = {half: chances.next_chance(half, result.blended, result.pooled_, result.figures, key, airline,
                                        result.recipe) for half in HALVES}
    return PageChances(result.days, coming, {half: slot(result, half) for half in HALVES})
