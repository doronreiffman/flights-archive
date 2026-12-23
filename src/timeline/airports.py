"""Where the airports are (docs/forecast-model.md, "Bad weather"): what the distance to one, and so the hour a plane is
due there, is worked out from. Part of the recipe: an airport missing here reads unknown until the next version.
"""
from __future__ import annotations

POSITIONS: dict[str, tuple[float, float]] = {}  # airport code -> latitude, longitude in degrees; not filled yet
