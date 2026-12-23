"""The forecast model's stored files (docs/forecast-model.md, "Where it runs", "The files"): their names, the airports a
night asks the weather for, the weather file, written and read back, what a night downloads, and the folder it is
downloaded to.

Not part of the recipe, so it stays free to change, and nothing here decides a chance or which flights are scored: that
is chances.py's and the files it calls. How a reply is read is weather.hours_of's. All times are naive UTC; no clock. An
error names a file or a format, never what a file holds.
"""
from __future__ import annotations

import gzip
import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TypeVar

from . import chances
from .chances import STAMP, InputError
from .recipe import HALVES, TAG, Recipe
from .weather import HOME, Hours, hours_of

WEATHER, CHANCES, VERDICTS = "weather/", "chances/", "chances/verdicts/"
NAMES = {WEATHER: f"{WEATHER}%Y%m%dT%H%MZ.json.gz", CHANCES: f"{CHANCES}%Y%m%dT%H%M%SZ.json.gz"}
VERDICT = re.compile(rf"{VERDICTS}([\w.-]+-(?:{'|'.join(HALVES)}))\.json")
FORMAT = 1  # the weather file's

T = TypeVar("T")


# --- the names ---------------------------------------------------------------------------------------

def weather_key(run: datetime) -> str:
    """A weather file is named by the start of its run."""
    return run.strftime(NAMES[WEATHER])


def chances_key(written: datetime) -> str:
    """A chance file is named by the second it was written."""
    return written.strftime(NAMES[CHANCES])


def verdict_key(half: str, tag: str = TAG) -> str:
    return f"{VERDICTS}{tag}-{half}.json"


def parse_key(key: str) -> tuple[str, datetime | str]:
    """The prefix a stored file is under, and the time in its name, or for a verdict its version and half as the name
    has them ("forecast-v1-delays"). InputError naming a key in none of the three forms."""
    for prefix, form in NAMES.items():
        try:
            moment = datetime.strptime(key, form)
        except ValueError:
            continue
        if moment.strftime(form) == key:  # strptime also takes a missing zero, and any case
            return prefix, moment
    verdict = VERDICT.fullmatch(key)
    if verdict:
        return VERDICTS, verdict[1]
    raise InputError(f"{key} is not the name of a weather file, a chance file or a verdict")


# --- the weather file --------------------------------------------------------------------------------

def asked(table: list[dict], obs: list[dict], at: datetime) -> list[str]:
    """The airports to ask the weather for: Ben Gurion, then in code order each one that a flight was ahead for on the
    list as it stood at `at`, by the newest scheduled time each number had shown by then."""
    newest: dict[str, dict] = {}
    for o in obs:
        had = newest.get(o["flight_id"])
        if o["observed_at"] <= at and (had is None or o["snap_rn"] > had["snap_rn"]):
            newest[o["flight_id"]] = o
    ahead = {r["airport"] for r in table if r["flight_id"] in newest and newest[r["flight_id"]]["sched_utc"] > at}
    return [HOME, *sorted(ahead - {HOME})]


def weather_body(run: datetime, asked: Sequence[str], replies: Mapping[str, str], refused: str | None) -> bytes:
    """The weather file of `run`: the airports asked for, each reply as the text that arrived, and why the service
    refused, when it did. A night in which nothing arrived has one too."""
    doc = {"format": FORMAT, "run": run.strftime(STAMP), "asked": list(asked), "refused": refused,
           "replies": dict(sorted(replies.items()))}
    return gzip.compress(json.dumps(doc).encode(), mtime=0)


@dataclass(frozen=True)
class Weather:
    """A weather file read back."""
    run: datetime
    asked: tuple[str, ...]
    hours: dict[str, Hours]  # of each airport whose reply could be read, nulls and all: what the flags read
    refused: str | None

    @property
    def arrived(self) -> tuple[str, ...]:
        """The airports whose reply counts, in the order asked: it could be read, and at least one of its hours holds
        all three values. A service that answers with nulls alone has not told the weather."""
        return tuple(code for code in self.asked
                     if any(None not in reading for reading in self.hours.get(code, {}).values()))

    @property
    def failed(self) -> bool:
        """Whether the night failed for weather: Ben Gurion's reply did not arrive, or more than half of the others'
        did not."""
        others = [code for code in self.asked if code != HOME]
        missing = set(others).difference(self.arrived)
        return HOME not in self.arrived or 2 * len(missing) > len(others)


def read_weather(body: bytes) -> Weather:
    doc = chances.opened(body, "a weather file")
    if doc.get("format") != FORMAT:
        raise InputError(f"a weather file that is not in format {FORMAT}")
    try:
        read = {code: hours_of(text) for code, text in doc["replies"].items()}
        return Weather(run=datetime.strptime(doc["run"], STAMP), asked=tuple(doc["asked"]),
                       hours={code: hours for code, hours in read.items() if hours is not None},
                       refused=doc["refused"])
    except (AttributeError, KeyError, TypeError, ValueError):
        raise InputError(f"a weather file without all that format {FORMAT} holds") from None


# --- what a night downloads, and where to ------------------------------------------------------------

def needed(keys: Iterable[str], recipe: Recipe) -> list[str]:
    """Of the stored files' keys, those a night downloads: every weather file and, once there is a start, the chance
    files written since then and this version's verdicts. InputError naming a key in no known form. A free rule that
    decides what the test can see, held by what it returns (tests/test_forecast_free_rules.py)."""
    verdicts = {verdict_key(half, recipe.version) for half in HALVES}

    def wanted(key: str) -> bool:
        prefix, named = parse_key(key)
        if prefix == WEATHER:
            return True
        if recipe.start is None:
            return False
        return key in verdicts if prefix == VERDICTS else named >= recipe.start

    return [key for key in keys if wanted(key)]


@dataclass(frozen=True)
class Folder:
    """The downloaded files, each at the path its key gives. None is a folder with no file."""
    path: Path | None

    def _has(self, key: str) -> bool:
        return self.path is not None and (self.path / key).is_file()

    def _times(self, prefix: str) -> list[datetime]:
        """The times in the names of the files under `prefix`, oldest first. A name that starts with a dot is not a
        stored file's: the Mac leaves a .DS_Store in a folder it has shown."""
        if self.path is None or not (self.path / prefix).is_dir():
            return []
        return sorted(parse_key(prefix + p.name)[1] for p in (self.path / prefix).iterdir()
                      if p.is_file() and not p.name.startswith("."))

    def _read(self, key: str, read: Callable[[bytes], T]) -> T:
        try:
            return read((self.path / key).read_bytes())
        except InputError as err:
            raise InputError(f"{key}: {err}") from None

    def _weather(self, run: datetime) -> Weather:
        found = self._read(weather_key(run), read_weather)
        if found.run != run:  # its hours would be taken for another night's
            raise InputError(f"{weather_key(run)}: a weather file of another run than its name's")
        return found

    def weather_runs(self) -> list[datetime]:
        """The runs on file by their names alone, oldest first."""
        return self._times(WEATHER)

    def weathers(self) -> Iterator[Weather]:
        """Every weather file, oldest first, each read when it is asked for."""
        return (self._weather(run) for run in self.weather_runs())

    def weather(self, run: datetime) -> Weather | None:
        return self._weather(run) if self._has(weather_key(run)) else None

    def chance_times(self) -> list[datetime]:
        """When each chance file was written, by their names, oldest first."""
        return self._times(CHANCES)

    def chance_file(self, written: datetime) -> chances.Stored:
        return self._read(chances_key(written), chances.read)

    def verdict(self, half: str) -> bytes | None:
        key = verdict_key(half)
        return (self.path / key).read_bytes() if self._has(key) else None
