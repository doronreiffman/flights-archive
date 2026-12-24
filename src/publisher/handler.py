"""AWS Lambda entry point of the nightly site publish. EventBridge Scheduler calls handler() once a night.

One night (docs/nightly-site.md, "What one night does", steps 1 to 13): ping healthchecks.io's /start and empty the
work folder; check that DuckDB has nothing installed beyond its built-in extensions; read latest.json once, refuse a
model of other model code, and read the state; when the pointer names the build already published by the same site
code, check the board's age and stop there, uploading nothing; otherwise fetch the three tables the pointer names,
each checked by size and SHA-256, and build the site with the work folder as the current folder; check the
extensions again; stop on a board more than 26 hours old; write the first of the owner's two kinds of email, the one
when an airline has started to need a spoken name (the other is on a verdict, below), so a fault in its words stops the
night before the site is touched; run the wording check, type every file, list the site bucket and check the guards;
upload (new files, replaced ones with the front page last, then deletions); list the bucket again and match it to the
build; write the dated note of this publish, once; send the email, whose failure alone leaves the night good; write the
state, last but for a verdict's email and its marker; log one summary line and send it as the success ping.

With the forecast's recipe on (docs/forecast-model.md, "Where it runs") a night does three things more. Before the
build it fetches the night's weather run and stores it, once, unless it is stored already, and downloads the stored
weather, chance and verdict files, which the build reads. After the checks and before the first page goes up it stores
every chance the pages show, once: a chance is stored before it is shown, so a file that cannot be stored stops the
night. And a night whose weather is the third failed one in a row, or a later one, raises WeatherFailed at its end, once
the site is published, the state written and the summary logged. Weather that does not arrive stops nothing before that.
With the recipe off none of this happens and no call is made for it.

Before the wording check a night also compares how far the forecast's test has come, by its recipe and its verdicts (a
start, a half passed), with what the built site shows, and stops when the two differ, as on any fault in a page. It
stops too when the build did not follow a verdict that was stored before it.

Once the recipe has a start, the test of its two halves runs too ("Decision night"), each half by itself. Right after
the state the night reads this version's two verdicts, if they are stored, and for each whether its email was accepted.
On the first night a half's test has closed the build takes its verdict and its pages follow it; the night writes the
second kind of email, one on that verdict, before the wording check, stores the verdict, once, after the chance file and
before the first page, and sends the email after the state is written, then a marker that it was accepted. A verdict
whose marker is missing is emailed by the next night, one with nothing new to publish among them. A send that fails
fails no night; a marker that cannot be written fails it, once the other half's email has had its turn. Nothing is said
of a half before its verdict, and of the cancellation half never more than how it ended. When both verdicts have left
the weather out, it is asked for no more.

Anything that raises after the start ping is logged, sent to /fail with its reason, and raised. An error before the
upload leaves the public site exactly as it was.

Manual events:
  {"drill": true}    fail on purpose before reading anything, to prove the alert, and send one test email
  {"dry_run": true}  read, build and check as a night does, even when nothing is new, then write the build's file
                     list to dry-run/<UTC time>.json in the state bucket instead of uploading (for
                     scripts/publish_check.py); it fetches no weather, reads the run's file if there is one, stores
                     no chance and no verdict, sends nothing, and its list names the stored files it read
"""
from __future__ import annotations

import importlib.metadata
import json
import logging
import os
import platform
import re
import shutil
import time
import zoneinfo
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path

import duckdb

import timeline.build
from model.stage import fingerprint
from nightly.bucket import Bucket
from nightly.handler import ExtensionError, Runtime, installed_extensions, ping
from nightly.measure import Sampler, peak_memory_mb
from publisher import forecast_files, notes, open_meteo, source, upload
from publisher.bucket import SiteBucket
from publisher.site import SITE_CODE_SHA256, SiteFile, list_sha256, site_files
from timeline import airports, check, forecast, inputs, trial, weather
from timeline.build import Built
from timeline.recipe import HALVES, LIVE, Recipe
from timeline.sentences import Reading
from timeline.trial import Verdict

log = logging.getLogger()
log.setLevel(logging.INFO)

WORK_DIR = Path("/tmp/publish")  # under /tmp, the one folder a Lambda function can write
MAX_AGE = timedelta(hours=26)  # the board's age that stops a night (docs/nightly-site.md, "Freshness")
MB = 2**20
NAMED = 10  # problems a wording error names
COMMIT = re.compile(r"[0-9a-f]{40}")  # `git rev-parse HEAD`, as the deploy script passes it
BUCKETS = ("MODEL_BUCKET", "SITE_BUCKET", "STATE_BUCKET")
SETTINGS = (*BUCKETS, "TOPIC_ARN", "COMMIT")


@dataclass(frozen=True)
class Config:
    model_bucket: str
    site_bucket: str
    state_bucket: str
    topic_arn: str
    commit: str
    healthcheck_url: str = ""
    work_dir: Path = WORK_DIR

    @classmethod
    def from_env(cls, env: dict[str, str]) -> Config:
        """ValueError naming each of MODEL_BUCKET, SITE_BUCKET, STATE_BUCKET, TOPIC_ARN and COMMIT that is missing or
        blank; when two of the buckets are one (the night deletes in the site bucket, and CloudFront serves every key
        there); and when COMMIT is not 40 lower-case hexadecimal characters. HEALTHCHECK_URL is optional."""
        values = {key: env.get(key, "").strip() for key in SETTINGS}
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise ValueError(f"missing environment variables: {missing}")
        for one, two in combinations(BUCKETS, 2):
            if values[one] == values[two]:
                raise ValueError(f"{one} and {two} both name {values[one]}: each needs a bucket of its own, since the "
                                 "night deletes in the site bucket and CloudFront serves every key there")
        if not COMMIT.fullmatch(values["COMMIT"]):
            raise ValueError(f"COMMIT is {values['COMMIT']!r}, not a commit: 40 lower-case hexadecimal characters, "
                             "as git rev-parse HEAD prints them")
        return cls(model_bucket=values["MODEL_BUCKET"], site_bucket=values["SITE_BUCKET"],
                   state_bucket=values["STATE_BUCKET"], topic_arn=values["TOPIC_ARN"], commit=values["COMMIT"],
                   healthcheck_url=env.get("HEALTHCHECK_URL", "").rstrip("/"))


class DrillError(Exception):
    """Raised on purpose by a {"drill": true} event, to prove the alert fires."""


class TooOld(Exception):
    """The board the site would show is more than MAX_AGE old. Either no new model has been built for two nights or
    more, or a new one was built from boards that old, as when the collector has stopped."""


class WordingError(Exception):
    """The built site holds wording timeline.check refuses, or lacks a line it requires."""


class StageError(Exception):
    """The built site shows another stage of the forecast model's test (a start, a half passed) than the one the night's
    recipe and verdicts give, or was built without a verdict stored before it."""


def parse_event(event) -> str:
    """"drill" for {"drill": true}, "dry_run" for {"dry_run": true}, each only for an exact true, the drill first;
    "publish" for anything else, the schedule's event among them."""
    if isinstance(event, dict) and event.get("drill") is True:
        return "drill"
    if isinstance(event, dict) and event.get("dry_run") is True:
        return "dry_run"
    return "publish"


def _no_extensions(extensions: Callable[[], list[str]], when: str) -> None:
    found = extensions()
    if found:
        raise ExtensionError(f"DuckDB lists extensions installed that are not built in, {when}: {', '.join(found)}")


@contextmanager
def _timed(seconds: dict[str, float], name: str) -> Iterator[None]:
    """The block's duration added to seconds[name], on the monotonic clock, never the injected one."""
    start = time.monotonic()
    yield
    seconds[name] = seconds.get(name, 0.0) + time.monotonic() - start


def _current_folder(work: Path) -> str:
    """The current folder, to go back to after the build; the work folder's parent when the current folder no longer
    exists. That happens only to a process that outlived a night killed in the build (whether Lambda reuses one is
    not known): it still sits in the work folder this night has emptied (docs/nightly-site-plan.md, Review Focus 1)."""
    try:
        return os.getcwd()
    except FileNotFoundError:
        return str(work.parent)


@contextmanager
def _inside(work: Path) -> Iterator[None]:
    """The block run with the work folder as the current folder, and the process back in its own after. The frozen
    loader opens DuckDB with its defaults, and the code's folder is read-only on Lambda (docs/nightly-site.md,
    section 10)."""
    here = _current_folder(work)
    os.chdir(work)
    try:
        yield
    finally:
        os.chdir(here)


def _utc_now(clock: Callable[[], datetime]) -> datetime:
    """One reading of the clock; ValueError unless it is timezone-aware UTC."""
    now = clock()
    if now.utcoffset() != timedelta(0):
        raise ValueError(f"the clock gave {now!r}, not a timezone-aware UTC time")
    return now


def _check_age(board_time: datetime, now: datetime) -> None:
    """TooOld when the board is more than MAX_AGE older than `now`; both timezone-aware UTC."""
    age = now - board_time
    if age > MAX_AGE:
        raise TooOld(f"the board time {notes.utc_z(board_time)} is {age / timedelta(hours=1):.1f} hours old, more "
                     f"than the {MAX_AGE / timedelta(hours=1):.0f} allowed: either no new model has been built for "
                     "two nights or more, or a new one was built from boards this old, as when the collector has "
                     "stopped; the site stays as it was")


def _check_followed(built: Mapping[str, Verdict], stored: Mapping[str, Verdict]) -> None:
    """StageError unless the `built` verdicts hold every one the night read at its start, as it was `stored`: a stored
    verdict stands. The reason leaves AWS, so it names no half."""
    if any(built.get(half) != verdict for half, verdict in stored.items()):
        raise StageError("the build left out a verdict stored before it, or holds another in its place; the public "
                         "site stays as it was")


def _check_stage(folder: Path, recipe: Recipe, verdicts: Mapping[str, Verdict]) -> None:
    """StageError when the built site shows another stage of the test than `recipe` and tonight's `verdicts` give. The
    wording check cannot see it: it reads the stage from the site."""
    wrong = check.wrong_stage(folder, recipe, verdicts)
    if wrong:
        raise StageError(f"{wrong}; the public site stays as it was")


def _check_wording(folder: Path) -> None:
    """WordingError naming up to NAMED of the wording check's hits: banned wording, and required lines missing."""
    found = check.scan(folder) + [(name, check.lacks(which)) for name, which in check.missing_notices(folder)]
    if found:
        more = len(found) - NAMED
        raise WordingError(f"the wording check found {len(found)} problems in the built site: "
                           + "; ".join(f"{name}: {what}" for name, what in found[:NAMED])
                           + (f" and {more} more" if more > 0 else ""))


def _compose(waiting: Sequence[tuple[str, str, int, str]], emailed: list[str], board_time: datetime,
             build_id: str) -> tuple[list[str], tuple[str, str] | None]:
    """The codes the waiting list has gained since the last email, and the email's subject and body, or None when it
    has gained none (docs/nightly-site.md, section 8). Written before the site is listed: a fault in the words raises,
    and fails the night while the public site is still last night's. Only the send waits for the upload."""
    new = notes.new_codes([row[0] for row in waiting], emailed)
    if not new:
        return [], None
    return new, notes.email([row for row in waiting if row[0] in new], waiting, board_time, build_id)


def _send(mailer: Callable[[str, str], None], new: list[str], message: tuple[str, str] | None) -> tuple[list[str], str]:
    """The email `_compose` wrote, sent once the site is published. Returns the codes whose email was accepted and the
    summary's word on it. A failed send is logged, never raised, and its codes are not returned, so the next night
    that publishes sends it again."""
    if message is None:
        return [], "none"
    try:
        mailer(*message)
    except Exception as err:  # noqa: BLE001 - a failed send never fails a night whose site is already published
        log.error("name email failed: %s", err)
        return [], f"failed: {type(err).__name__}: {err}"
    return new, "sent: " + ", ".join(new)


def _letters(halves: Collection[str], verdicts: Mapping[str, Verdict]) -> list[tuple[str, tuple[str, str]]]:
    """The email on the verdict of each of `halves`, as (half, (subject, body)), in the order of HALVES. `verdicts` are
    all that stand tonight, since an email says how the other half is doing. Written before anything is sent or the site
    is touched, as `_compose`'s is: a fault in the words stops the night there."""
    def other(half: str) -> Verdict | None:
        return next((verdicts[h] for h in HALVES if h != half and h in verdicts), None)

    return [(half, notes.verdict_email(verdicts[half], other(half), inputs.verdict_key(half)))
            for half in HALVES if half in halves]


def _tell(state: Bucket, mailer: Callable[[str, str], None],
          letters: Sequence[tuple[str, tuple[str, str]]]) -> tuple[str, Exception | None]:
    """The emails `_letters` wrote, sent once the state is written, and after each one accepted its marker. Returns the
    summary's word on each, in the same order, and the error the night then ends with, if any. Each half has its turn
    whatever happens to the other. A failed send is logged, never raised, and leaves no marker, so the next night sends
    it again. A marker that cannot be written is the bucket's fault, which a night never passes over: unseen, it would
    send the same email every night."""
    said, fault = [], None
    for half, message in letters:
        try:
            mailer(*message)
        except Exception as err:  # noqa: BLE001 - a failed send never fails a night whose site is already published
            log.error("the email on the verdict on %s failed: %s", half, err)
            said.append(f"failed: {type(err).__name__}")
            continue
        said.append(f"sent: {half}")
        try:
            forecast_files.mark_told(state, half)
        except Exception as err:  # noqa: BLE001 - raised at the night's end, once the other half has had its turn
            log.error("the email on the verdict on %s was sent, and its marker not written: %s", half, err)
            fault = fault or err
    return "; ".join(said) or "none", fault


def _sentences(readings: Sequence[Reading]) -> dict | None:
    """Each sentence check's counts by sentence: [upper, lower] for sentences 2 to 4, sentence 5's three rows as
    [cancelled, flights]; None when the build ran no check."""
    if not readings:
        return None
    return {str(r.sentence): list(r.counts[0]) if len(r.counts) == 1 else [list(pair) for pair in r.counts]
            for r in readings}


def _forecast(recipe: Recipe, verdicts: Mapping[str, Verdict], told: dict | None = None, failed: int | None = None,
              chances: str | None = None, email: str = "none") -> dict | None:
    """The summary's word on the forecast; None with its recipe off. The weather step's part, how many nights in a row
    the weather has failed, and the chance file's key: None for what the night did not do, or does not know. Then how
    each half's test ended, and what became of its email. No count or score of either half goes in, nor how near an
    undecided one is: the summary leaves AWS."""
    if not recipe.on:
        return None

    def ended(half: str) -> str:
        if half not in verdicts:
            return "not decided"
        return "passed" if verdicts[half].passed else "failed"

    return {"weather": told, "weather_failed_in_a_row": failed, "chances": chances,
            **{half: ended(half) for half in HALVES}, "verdict_email": email}


def _tzdata() -> str | None:
    """The tzdata package's version; None when it is not installed, and the zone data comes from TZPATH alone."""
    try:
        return importlib.metadata.version("tzdata")
    except importlib.metadata.PackageNotFoundError:
        return None


def _summary(action: str, build_id: str, board_time: datetime, now: datetime, names_waiting: list[str], *,
             built: Built | None = None, the_plan: upload.Plan | None = None,
             files: list[SiteFile] | None = None, email: str = "none", note: str = "", dry_run: str = "",
             forecast: dict | None = None) -> dict:
    """The summary's first half: what the night published, or would have; None for what it did not measure."""
    facts = None if built is None else built.facts
    return {
        "action": action, "model_build_id": build_id, "board_time": notes.utc_z(board_time),
        "board_age_hours": round((now - board_time) / timedelta(hours=1), 1),
        "files": None if the_plan is None else the_plan.counts(),
        "bytes": None if files is None else sum(file.size for file in files),
        "pages": None if built is None else {"day": built.counts["days"], "flight": built.counts["flight_pages"]},
        "story": None if facts is None else facts.story,
        "names_waiting": list(names_waiting),
        "names_fallback": None if facts is None else list(facts.names_fallback),
        "sentences": None if facts is None else _sentences(facts.readings),
        "email": email, "note": note, "dry_run": dry_run, "forecast": forecast,
    }


def _measured(seconds: dict[str, float], started: float, runtime: Runtime, work: Path, tmp_peak: int | None,
              model_fingerprint: str, commit: str) -> dict:
    """The summary's second half: the night's seconds by step, its limits and peaks, and what code ran."""
    seconds["total"] = time.monotonic() - started
    return {
        "seconds": {name: round(value, 1) for name, value in seconds.items()},
        "seconds_left": round(runtime.seconds_left(), 1),
        "memory_mb": {"peak": round(peak_memory_mb(), 1), "size": runtime.memory_mb},
        "tmp_mb": {"peak": None if tmp_peak is None else round(tmp_peak / MB, 1),
                   "size": round(shutil.disk_usage(work).total / MB, 1)},
        "model_fingerprint": model_fingerprint, "site_code_sha256": SITE_CODE_SHA256, "commit": commit,
        "duckdb": duckdb.__version__, "python": platform.python_version(), "tzdata": _tzdata(),
        "tzpath": list(zoneinfo.TZPATH),
    }


def run(cfg: Config, models: Bucket, site: SiteBucket, state: Bucket, runtime: Runtime,
        clock: Callable[[], datetime], pinger: Callable[[str, str], None], mailer: Callable[[str, str], None],
        mode: str = "publish", build: Callable[[Path, Path, Path | None], Built] = timeline.build.build,
        extensions: Callable[[], list[str]] = installed_extensions, fetch: forecast_files.Fetch = open_meteo.fetch,
        recipe: Recipe = LIVE) -> dict:
    """One night; returns its summary. `clock` gives tonight's time, and on a publishing night the chance file's when
    `recipe` is on, the upload's start and the moment the listing after it matched (timezone-aware UTC, or ValueError);
    every duration is read off the monotonic clock. `build` must build by the same `recipe`."""
    started = time.monotonic()
    url = cfg.healthcheck_url
    pinger(f"{url}/start" if url else "", "")
    try:
        summary, alarm = _night(cfg, models, site, state, runtime, clock, mailer, mode, build, extensions, fetch,
                                recipe, started)
        line = json.dumps(summary)
        log.info(line)
        if alarm is not None:  # after the line above, so that the log has the night's figures all the same
            raise alarm
        pinger(url, line)
        shutil.rmtree(cfg.work_dir, ignore_errors=True)
    except Exception as err:
        log.error("nightly site publish failed: %s: %s", type(err).__name__, err)
        pinger(f"{url}/fail" if url else "", f"{type(err).__name__}: {err}")
        raise
    return summary


def _night(cfg: Config, models: Bucket, site: SiteBucket, state: Bucket, runtime: Runtime,
           clock: Callable[[], datetime], mailer: Callable[[str, str], None], mode: str,
           build: Callable[[Path, Path, Path | None], Built], extensions: Callable[[], list[str]],
           fetch: forecast_files.Fetch, recipe: Recipe,
           started: float) -> tuple[dict, Exception | None]:
    """The night's summary, and the error it ends with all the same: when its weather is the third failed one in a row,
    or a later one, and when the marker of a verdict's email could not be written."""
    if mode == "drill":
        try:
            mailer(*notes.drill_email(clock()))
            told = "test email sent"
        except Exception as err:  # noqa: BLE001 - the drill's own reason says the email failed
            log.error("test email failed: %s", err)
            told = f"test email not sent: {type(err).__name__}: {err}"
        raise DrillError(f"alert drill of the nightly site publish: nothing was read or written; {told}")
    # A reused Lambda environment keeps /tmp, even after a failure: a leftover table or page must never be read or
    # sent as tonight's.
    work = cfg.work_dir
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    _no_extensions(extensions, "before the build")
    now = _utc_now(clock)

    seconds: dict[str, float] = {}
    own = fingerprint()
    with _timed(seconds, "read"):
        manifest = source.read_pointer(models)  # once: a pointer that moves later tonight changes nothing
        source.check_code(manifest, own)
        previous, previous_etag = notes.read_state(state) or (None, None)
        verdicts = forecast_files.stored_verdicts(state, recipe)  # with no start, none is read
        untold = [verdict.half for verdict in forecast_files.untold(state, verdicts)]
    build_id = manifest["build_id"]

    nothing_new = (mode == "publish" and previous is not None and previous["model_build_id"] == build_id
                   and previous["site_code_sha256"] == SITE_CODE_SHA256)
    if nothing_new:  # the published board's age is checked all the same
        board_time = notes.parse_z(previous["board_time"])
        _check_age(board_time, now)
        verdict_email, fault = _tell(state, mailer, _letters(untold, verdicts))
        return _summary("unchanged", build_id, board_time, now, previous["names_waiting"],
                        forecast=_forecast(recipe, verdicts, email=verdict_email)) | _measured(
            seconds, started, runtime, work, None, own, cfg.commit), fault

    with _timed(seconds, "read"):
        source.fetch_tables(models, manifest, work / "model")

    told = failed = alarm = inputs_dir = items = None
    over = forecast.fetch_over(verdicts)
    if recipe.on:
        with _timed(seconds, "weather"), _inside(work):
            told = forecast_files.weather_step(state, work / "model", airports.POSITIONS, fetch, mode == "publish",
                                               over)
        inputs_dir = work / "inputs"
        with _timed(seconds, "inputs"):
            items = forecast_files.fetch_inputs(state, inputs_dir, recipe)

    out = work / "site"
    with _timed(seconds, "build"):
        with Sampler(lambda: shutil.disk_usage(work).used) as disk, _inside(work):
            built = build(work / "model", out, inputs_dir)
    _no_extensions(extensions, "after the build")
    board_time = built.facts.board_time.replace(tzinfo=timezone.utc)  # the model's naive UTC, marked, not converted
    _check_age(board_time, now)
    if recipe.on:  # counted here, not at the end: a file that cannot be read stops the night with the site untouched
        folder, tonight = inputs.Folder(inputs_dir), weather.tonights_run(built.facts.board_time)
        failed = 0 if over else forecast_files.failed_in_a_row(folder, tonight)  # a fetch that has ended cannot fail
        alarm = forecast_files.alarm(folder, tonight, failed)
    # Step 12's email is written here, from the inputs its send uses, before the site is listed or written: a fault in
    # its words fails the night with the site untouched. A dry run writes it too, as it does everything up to the
    # upload, and fails on the fault the real night would; it then sends nothing and stores nothing.
    emailed = previous["names_emailed"] if previous else []
    new, message = _compose(built.facts.names_waiting, emailed, board_time, build_id)
    _check_followed(built.forecast.verdicts, verdicts)  # so the build's, below, are all there are
    # Tonight's verdicts say from here on which model build and commit they were taken on, which the site build does not
    # know, and are stored and emailed as these same objects. The emails are written here too, for the same reason as
    # the one above: on the verdicts the owner was never told of, and on tonight's.
    taken = {half: replace(built.forecast.verdicts[half], model_build=build_id, commit=cfg.commit)
             for half in built.forecast.taken}
    verdicts = built.forecast.verdicts | taken
    letters = _letters([*untold, *taken], verdicts)

    with _timed(seconds, "check"):
        _check_stage(out, recipe, verdicts)  # first: at a wrong stage the wording check names pages, not the cause
        _check_wording(out)
        files = site_files(out)
        the_plan = upload.plan(files, site.list())
        upload.guard(site.name, the_plan)
    waiting = [row[0] for row in built.facts.names_waiting]  # codes: the state and the summary keep no more
    digest = list_sha256(files)

    if mode == "dry_run":
        dry_run = notes.dry_run_key(now)
        state.put_new(dry_run, notes.dry_run_body(now, build_id, own, SITE_CODE_SHA256, cfg.commit, board_time,
                                                  files, digest, items))
        return _summary("dry_run", build_id, board_time, now, waiting, built=built, the_plan=the_plan, files=files,
                        dry_run=dry_run, forecast=_forecast(recipe, verdicts, told, failed)) | _measured(
            seconds, started, runtime, work, disk.peak, own, cfg.commit), None

    chances = None
    if recipe.on:  # before the first page: a chance is stored before it is shown, and scored from the file alone
        written = _utc_now(clock).replace(tzinfo=None, microsecond=0)  # one reading, for its name and what it says
        chances = inputs.chances_key(written)
        state.put_new(chances, built.forecast.body(written, build_id, cfg.commit))
    for half, verdict in taken.items():  # before the first page too: from here on every night follows it
        state.put_new(inputs.verdict_key(half), trial.body(verdict))
    with _timed(seconds, "upload"):
        began = clock()
        upload.upload(site, out, the_plan)
        upload.verify(site, files)  # the listing after the last file: name for name, size for size
        published = clock()
    note = notes.note_key(published)
    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,
                                                  cfg.commit, len(files), sum(file.size for file in files), digest))
    sent, email = _send(mailer, new, message)
    notes.write_state(state, notes.state_body(build_id, SITE_CODE_SHA256, board_time, len(files), waiting,
                                              names_emailed=notes.emailed_after(waiting, emailed, sent)),
                      previous_etag)
    verdict_email, fault = _tell(state, mailer, letters)  # after the state, so that any later night can mend it
    return _summary("published", build_id, board_time, now, waiting, built=built, the_plan=the_plan, files=files,
                    email=email, note=note,
                    forecast=_forecast(recipe, verdicts, told, failed, chances, verdict_email)) | _measured(
        seconds, started, runtime, work, disk.peak, own, cfg.commit), fault or alarm


def handler(event, context):  # pragma: no cover - thin AWS wiring, covered by run() and parse_event()
    import boto3
    import botocore.config

    from nightly.bucket import S3Bucket
    from publisher.bucket import S3SiteBucket

    cfg = Config.from_env(dict(os.environ))
    # One S3 client, made here before any thread pool and shared by the threads of the downloads and of the upload, as
    # many of the one (forecast_files.WORKERS) as of the other: boto3's clients are generally thread-safe, but
    # boto3.client() is not to be called inside a concurrent context (boto3's guide, "Low-level clients",
    # "Multithreading or multiprocessing with clients").
    client = boto3.client("s3", config=botocore.config.Config(max_pool_connections=upload.UPLOAD_WORKERS))
    sns = boto3.client("sns")

    def mailer(subject: str, body: str) -> None:
        sns.publish(TopicArn=cfg.topic_arn, Subject=subject, Message=body)

    runtime = Runtime(context.aws_request_id, int(context.memory_limit_in_mb),
                      lambda: context.get_remaining_time_in_millis() / 1000)
    return run(cfg, S3Bucket(client, cfg.model_bucket), S3SiteBucket(client, cfg.site_bucket),
               S3Bucket(client, cfg.state_bucket), runtime, clock=lambda: datetime.now(timezone.utc), pinger=ping,
               mailer=mailer, mode=parse_event(event))
