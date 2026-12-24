"""The forecast model's stored files, in the private state bucket (docs/forecast-model.md, "Where it runs" and "Decision
night"): the night's weather run fetched and stored once, the stored files downloaded for the build, how many nights in
a row the weather has failed, and once the test has started this version's verdicts, each with the marker that its email
was accepted.

A fault of the weather service never stops a night: what did not arrive is missing from the file, and reads unknown. A
stored file that cannot be read stops it, and so does a call the bucket refuses, before the site is touched. Every file
is written once, and nothing here deletes. What a file is called and holds is timeline.inputs'. The times here are
naive UTC, as the model's are.
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from itertools import takewhile
from pathlib import Path
from typing import NamedTuple

from nightly.bucket import Bucket, ConditionFailed
from publisher.open_meteo import FAULTS, Fetched
from timeline import counting, inputs, trial, weather
from timeline.chances import STAMP, InputError
from timeline.inputs import Folder
from timeline.load import load
from timeline.recipe import HALVES, TAG, Recipe
from timeline.trial import Verdict

log = logging.getLogger()

WORKERS = 8  # downloads at once
BAD_NIGHTS = 3  # failed weather nights in a row that fail the night's check
MARKER = 1  # the format of a verdict's marker

Fetch = Callable[[datetime, Sequence[tuple[str, tuple[float, float]]]], Fetched]  # open_meteo.fetch


class Item(NamedTuple):
    """A stored file the build was given."""
    key: str
    size: int
    sha256: str


class WeatherFailed(Exception):
    """The weather has failed BAD_NIGHTS nights in a row or more. Raised once the site is published and the state
    written, so that a broken fetch does not stay unseen."""


# --- tonight's weather ---------------------------------------------------------------------------------------------

def weather_step(state: Bucket, model_dir: Path, positions: Mapping[str, tuple[float, float]], fetch: Fetch,
                 publish: bool, over: bool = False) -> dict:
    """The run of the model's newest list, fetched and stored unless its file is there; without `publish`, as on a dry
    run, neither. Returns the summary's weather part. The airports asked for are those inputs.asked names, Ben Gurion
    first, less any with no position, which `no_position` names. Once the fetch is `over` (forecast.fetch_over), nothing
    is asked, read or stored.

    It loads the model with the frozen loader, so it runs with the work folder as the current folder, as the build does.
    InputError when the stored file cannot be read; ConditionFailed when S3 refuses the file though none is there."""
    if over:
        return {"run": None, "source": "ended", "asked": 0, "arrived": 0, "refused": None, "no_position": []}
    table, obs, snaps = load(model_dir)
    last = counting.last_sighting(snaps)
    run, codes = weather.tonights_run(last), inputs.asked(table, obs, last)
    key = inputs.weather_key(run)
    source, body = "stored", _stored(state, key)
    if body is None and publish:
        body = _fetched(run, [(code, positions[code]) for code in codes if code in positions], fetch)
        try:
            state.put_new(key, body)
            source = "fetched"
        except ConditionFailed:  # another run of the night stored its own meanwhile, and that one stands
            body = _stored(state, key)
            if body is None:
                raise
    told = {"run": run.strftime(STAMP), "source": "not stored", "asked": 0, "arrived": 0, "refused": None}
    if body is not None:
        try:
            found = inputs.read_weather(body)
        except InputError as err:
            raise InputError(f"{key}: {err}") from None
        told |= {"source": source, "asked": len(found.asked), "arrived": len(found.arrived), "refused": found.refused}
    return told | {"no_position": [code for code in codes if code not in positions]}


def _stored(state: Bucket, key: str) -> bytes | None:
    found = state.read(key)
    return None if found is None else found[0]


def _fetched(run: datetime, places: list[tuple[str, tuple[float, float]]], fetch: Fetch) -> bytes:
    """The weather file of `run`, asked for now: what arrived, even if that is nothing. Why a reply is missing goes to
    the log, in JSON's escapes, since the words can be the service's; the file does not keep it."""
    try:
        found = fetch(run, places)
    except FAULTS as err:  # the network's or the service's, not ours: a night without weather goes on
        found = Fetched({}, None, {code: f"{type(err).__name__}: {err}" for code, _ in places})
    if found.missing:
        log.warning("weather run %s: no reply for %s", run.strftime(STAMP), json.dumps(found.missing))
    return inputs.weather_body(run, [code for code, _ in places], found.replies, found.refused)


# --- the stored files, for the build -------------------------------------------------------------------------------

def fetch_inputs(state: Bucket, dest: Path, recipe: Recipe) -> list[Item]:
    """Every stored file a build by `recipe` needs (inputs.needed), downloaded to the path under `dest` its key gives,
    WORKERS at once; `dest` is made if missing, and stays empty when nothing is stored. Returns each file with its size
    and SHA-256, in key order for each prefix. InputError naming a key that no stored file has."""
    stored = [item.key for prefix in (inputs.WEATHER, inputs.CHANCES) for item in state.list(prefix)]
    dest.mkdir(parents=True, exist_ok=True)

    def download(key: str) -> Item:
        path = dest / key
        path.parent.mkdir(parents=True, exist_ok=True)
        state.download(key, path)
        body = path.read_bytes()
        return Item(key, len(body), hashlib.sha256(body).hexdigest())

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(download, inputs.needed(stored, recipe)))


# --- the verdicts, and who has been told ---------------------------------------------------------------------------

def told_key(half: str) -> str:
    """The marker that the email of this version's verdict on `half` was accepted."""
    return f"state/told-{TAG}-{half}.json"


def stored_verdicts(state: Bucket, recipe: Recipe) -> dict[str, Verdict]:
    """This version's stored verdicts, by half; no key is read while the recipe has no start. InputError for one that
    cannot be read (trial.stored_verdict), or does not say which model build and commit it was taken on: nothing is
    decided by them, but its email names them."""
    if recipe.start is None:
        return {}
    bodies = {half: _stored(state, inputs.verdict_key(half)) for half in HALVES}
    found = {half: trial.stored_verdict(half, body) for half, body in bodies.items() if body is not None}
    for half, verdict in found.items():
        if not (verdict.model_build and verdict.commit):
            raise InputError(f"the stored verdict of {TAG} on {half} does not say which model build and commit it was "
                             "taken on")
    return found


def untold(state: Bucket, verdicts: Mapping[str, Verdict]) -> list[Verdict]:
    """Of the stored `verdicts`, those with no marker: their email was never accepted, or its marker never written."""
    return [verdict for half, verdict in verdicts.items() if state.read(told_key(half)) is None]


def mark_told(state: Bucket, half: str) -> None:
    """The marker, written once, after the email was accepted. One that another run wrote meanwhile says the same, so
    there is nothing left to do."""
    try:
        state.put_new(told_key(half), json.dumps({"format": MARKER, "verdict": inputs.verdict_key(half)}).encode())
    except ConditionFailed:
        log.info("the marker that the email on the verdict on %s was accepted is there already", half)


# --- nights without weather ----------------------------------------------------------------------------------------

def failed_in_a_row(folder: Folder, run: datetime) -> int | None:
    """How many of the newest weather files, back from that of `run`, are of failed nights (inputs.Weather.failed). It
    reads back to the first good one and no further. None when the file of `run` is not there, as on a dry run before
    the night: nothing is known of it yet, and a 0 would read as a night with weather."""
    runs = _back_from(folder, run)
    return sum(1 for _ in takewhile(lambda stored: folder.weather(stored).failed, runs)) if run in runs else None


def alarm(folder: Folder, run: datetime, failed: int | None) -> WeatherFailed | None:
    """The error a night of `run` ends with when its weather is the BAD_NIGHTS-th `failed` in a row, or a later one."""
    if failed is None or failed < BAD_NIGHTS:
        return None
    newest = ", ".join(stored.strftime(STAMP) for stored in _back_from(folder, run)[:BAD_NIGHTS])
    return WeatherFailed(f"no weather for {failed} nights in a row, the newest runs {newest}: of each, Ben Gurion's "
                         "reply or more than half of the others' did not arrive. Tonight's site is published and the "
                         "state written; the log of each night that asked says why")


def _back_from(folder: Folder, run: datetime) -> list[datetime]:
    """The runs on file up to `run`, newest first."""
    return [stored for stored in reversed(folder.weather_runs()) if stored <= run]
