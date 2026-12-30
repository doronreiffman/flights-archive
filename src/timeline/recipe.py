"""The forecast model's recipe: the values its rules read, the switch that turns it on and the start of its test
(docs/forecast-model.md, "The freeze").

While a half has no weights the recipe is off and the blend's chances stand alone. With both pairs and no start it is
a rehearsal: the chances are worked out and stored, and never scored. With a start it is the version TAG names, and
this file is held to that tag, as every file of the recipe is (tests/test_forecast_recipe.py).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

TAG = "forecast-v1"
# The first Israel midnight after the tag's push, naive UTC. While there is none the line keeps this exact form, so
# that a script can tell by the text alone.
START: datetime | None = datetime(2026, 12, 30, 22)  # 31 December 2026, 00:00 in Israel
HALVES = ("delays", "cancellations")


class Weights(NamedTuple):
    """A record is pulled towards the step before it as if it had this many more flights at that step's rate ("The
    formula", steps 2 and 3)."""
    airline: int  # the design's A
    number: int  # the design's N


class Limits(NamedTuple):
    """Bad weather at an airport ("Bad weather"): gusts or snow at or above their limit, or visibility under its own."""
    gust_kmh: int
    visibility_m: int
    snow_cm: int  # over the three hours together


LIMITS = Limits(60, 400, 1)  # by the count of scripts/weather_limits.py, 2026-12-24, before any result was set beside them
# By half; learned once, before the tag, on the lists up to 24 December 2026, 01:32 UTC (timeline.learn).
WEIGHTS: dict[str, Weights] = {"delays": Weights(airline=20, number=10),
                               "cancellations": Weights(airline=500, number=200)}


@dataclass(frozen=True)
class Recipe:
    weights: Mapping[str, Weights]  # by half
    limits: Limits
    start: datetime | None  # naive UTC

    def __post_init__(self) -> None:
        if self.start is not None and not self.on:
            raise ValueError("a recipe with a start needs the weights of both halves")

    @property
    def on(self) -> bool:
        """Whether both halves have their weights."""
        return all(half in self.weights for half in HALVES)

    @property
    def version(self) -> str:
        """What a stored chance file calls the recipe that wrote it."""
        return "rehearsal" if self.start is None else TAG


LIVE = Recipe(WEIGHTS, LIMITS, START)
