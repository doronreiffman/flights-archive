"""The nightly site publish (docs/nightly-site.md, "What one night does", steps 1 to 13; "Freshness"; "The wording
check"; section 7, the alerts, the summary and the drill; section 8, the email; section 10, the work folder and the
extension check; "The dated note"): run() on in-memory buckets, its pings, its summary, the configuration, and the
guards that keep src/publisher/ off the collector's code and the frozen record, and off the network but for the one
module that calls the weather service."""
from __future__ import annotations

import ast
import dataclasses
import importlib.metadata
import inspect
import json
import logging
import platform
import re
import shutil
import sys
import zoneinfo
from datetime import timedelta
from pathlib import Path

import duckdb
import pytest

import publisher
import timeline.build
import timeline.sentences
from model.build import TABLES
from model.stage import fingerprint
from nightly.bucket import ConditionFailed, MemoryBucket
from nightly.handler import ExtensionError
from publisher import notes, open_meteo
from publisher.bucket import MemorySiteBucket
from publisher.handler import (MAX_AGE, WORK_DIR, Config, DrillError, TooOld, WordingError, parse_event, run)
from publisher.site import CACHE_CONTROL, SITE_CODE_SHA256, TYPES, SiteError, list_sha256, site_files
from publisher.source import ModelError
from publisher.upload import GuardError, ListingMismatch
from publisher_helpers import (ADDRESS, BUILD, COMMIT, FACTS, MODEL_BUCKET, NOW, OFF, RUNTIME, SITE_BUCKET,
                               STATE_BUCKET, TOPIC_ARN, add_build, config, fake_build, model_bucket, quiet_build,
                               small_model)
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline.build import MARKER

THREE = ("flights", "observations", "snapshots")  # the tables timeline.load.load() reads, written out here
STATE = "state/published.json"
NOTE = "published/20261211T020015Z.json"  # a note written at NOW
DRY_RUN = "dry-run/20261211T020015Z.json"
SECOND = "20261212T014015Z-1a2b3c4d"  # the next night's model build
SUMMARY_KEYS = ["action", "model_build_id", "board_time", "board_age_hours", "files", "bytes", "pages", "story",
                "names_waiting", "names_fallback", "sentences", "email", "note", "dry_run", "forecast", "seconds",
                "seconds_left", "memory_mb", "tmp_mb", "model_fingerprint", "site_code_sha256", "commit", "duckdb",
                "python", "tzdata", "tzpath"]
AC = ("AC", "AIR CANADA", 12, "a grouping airline")
FZ = ("FZ", "FLYDUBAI", 42, "a grouping airline")
PUBLISHER = Path(publisher.__file__).parent


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory) -> Path:
    return small_model(tmp_path_factory.mktemp("small"))


@pytest.fixture(scope="module")
def pages(model_dir, tmp_path_factory) -> dict[str, bytes]:
    """Every file of a real build of the small model but the marker: pages that pass the wording check."""
    out = tmp_path_factory.mktemp("pages") / "site"
    quiet_build(model_dir, out)
    return {p.relative_to(out).as_posix(): p.read_bytes() for p in sorted(out.rglob("*"))
            if p.is_file() and p.name != MARKER}


def no_weather(run, places):
    raise AssertionError("a night with the forecast's recipe off asked for the weather")


@dataclasses.dataclass
class World:
    """One night's buckets, settings and what it sent; `night` runs it, with the forecast's recipe off unless told
    (tests/test_publisher_forecast.py turns it on)."""
    cfg: Config
    models: MemoryBucket
    site: MemorySiteBucket
    state: MemoryBucket
    pings: list = dataclasses.field(default_factory=list)
    mails: list = dataclasses.field(default_factory=list)

    def night(self, build, *, clock=lambda: NOW, mode="publish", extensions=lambda: [], mailer=None,
              fetch=no_weather, recipe=OFF) -> dict:
        return run(self.cfg, self.models, self.site, self.state, RUNTIME, clock,
                   lambda url, message: self.pings.append((url, message)),
                   mailer or (lambda subject, body: self.mails.append((subject, body))),
                   mode=mode, build=build, extensions=extensions, fetch=fetch, recipe=recipe)

    @property
    def work(self) -> Path:
        return self.cfg.work_dir


@pytest.fixture
def world(tmp_path, model_dir) -> World:
    return World(config(tmp_path), model_bucket(model_dir), MemorySiteBucket(), MemoryBucket(STATE_BUCKET))


def days(n: int):
    """A clock n days after NOW."""
    return lambda: NOW + timedelta(days=n)


def facts(*, hours: float = 18, day: int = 0, waiting=(), fallback=()) -> timeline.build.Facts:
    """FACTS with the board `hours` before NOW + `day` days, and the airlines waiting for a name."""
    board = (NOW + timedelta(days=day) - timedelta(hours=hours)).replace(tzinfo=None)
    return dataclasses.replace(FACTS, board_time=board, names_waiting=tuple(waiting), names_fallback=tuple(fallback))


def prime_state(state: MemoryBucket, build_id: str = BUILD, *, code: str = SITE_CODE_SHA256, hours: float = 18,
                waiting=(), emailed=()) -> None:
    """A state as a good night writes it, naming `build_id` and `code`, its board `hours` before NOW."""
    board = NOW - timedelta(hours=hours)
    state.force(STATE, notes.state_body(build_id, code, board, 17, list(waiting), list(emailed)))


def site_writes(site: MemorySiteBucket) -> list[tuple[str, str]]:
    return [(op, key) for op, key in site.ops if op in ("put", "delete")]


def state_doc(state: MemoryBucket) -> dict:
    return json.loads(state.objects[STATE])


def failed_with(world: World, err: BaseException) -> None:
    """The night sent a start ping, then one /fail ping carrying the error's type and message."""
    assert world.pings == [(f"{ADDRESS}/start", ""), (f"{ADDRESS}/fail", f"{type(err).__name__}: {err}")]


# --- configuration and events --------------------------------------------------------------------------------------

ENV = {"MODEL_BUCKET": MODEL_BUCKET, "SITE_BUCKET": SITE_BUCKET, "STATE_BUCKET": STATE_BUCKET, "TOPIC_ARN": TOPIC_ARN,
       "COMMIT": COMMIT}


def test_config_refuses_missing_shared_or_malformed_settings():
    assert WORK_DIR == Path("/tmp/publish")
    assert MAX_AGE == timedelta(hours=26)
    want = Config(model_bucket=MODEL_BUCKET, site_bucket=SITE_BUCKET, state_bucket=STATE_BUCKET, topic_arn=TOPIC_ARN,
                  commit=COMMIT, healthcheck_url="", work_dir=WORK_DIR)
    assert Config.from_env(ENV) == want
    assert Config.from_env(ENV | {"HEALTHCHECK_URL": f"{ADDRESS}/"}) == dataclasses.replace(want,
                                                                                         healthcheck_url=ADDRESS)
    for key in ENV:
        for value in (None, "", "  "):
            env = {k: v for k, v in ENV.items() if k != key} | ({} if value is None else {key: value})
            with pytest.raises(ValueError, match=key):
                Config.from_env(env)
    with pytest.raises(ValueError) as every:
        Config.from_env({})
    assert all(key in str(every.value) for key in ENV)
    for one, two in (("MODEL_BUCKET", "SITE_BUCKET"), ("SITE_BUCKET", "STATE_BUCKET"),
                     ("MODEL_BUCKET", "STATE_BUCKET")):
        with pytest.raises(ValueError, match=f"{one} and {two} both name shared-bucket"):
            Config.from_env(ENV | {one: "shared-bucket", two: "shared-bucket"})
    for commit in (COMMIT.upper(), COMMIT[:-1], COMMIT + "0", "g" + COMMIT[1:], "HEAD"):
        with pytest.raises(ValueError, match="COMMIT"):
            Config.from_env(ENV | {"COMMIT": commit})


@pytest.mark.parametrize("event, mode", [
    ({"drill": True}, "drill"),
    ({"dry_run": True}, "dry_run"),
    ({"drill": True, "dry_run": True}, "drill"),
    ({"drill": "true"}, "publish"),
    ({"dry_run": 1}, "publish"),
    ({}, "publish"),
    (None, "publish"),
    ({"version": "0", "source": "aws.scheduler", "detail-type": "Scheduled Event"}, "publish"),
])
def test_parse_event(event, mode):
    assert parse_event(event) == mode


# --- the whole path ------------------------------------------------------------------------------------------------

def test_a_night_publishes_the_model_it_reads(world, model_dir, tmp_path):
    summary = world.night(quiet_build)

    # the site bucket holds exactly a direct build of the same three tables, byte for byte, each file typed
    tables = tmp_path / "direct-model"
    tables.mkdir()
    for table in THREE:
        shutil.copyfile(model_dir / f"{table}.parquet", tables / f"{table}.parquet")
    direct = quiet_build(tables, tmp_path / "direct")
    built = {p.relative_to(tmp_path / "direct").as_posix(): p.read_bytes()
             for p in (tmp_path / "direct").rglob("*") if p.is_file() and p.name != MARKER}
    assert world.site.objects == built
    assert world.site.headers == {key: (TYPES[Path(key).suffix], "max-age=300") for key in built}
    assert CACHE_CONTROL == "max-age=300"

    # one note and the state
    assert sorted(world.state.objects) == [NOTE, STATE]
    assert summary["action"] == "published" and summary["model_build_id"] == BUILD
    assert summary["files"] == {"total": len(built), "new": len(built), "replaced": 0, "deleted": 0}
    assert summary["bytes"] == sum(len(body) for body in built.values())
    assert summary["pages"] == {"day": direct.counts["days"], "flight": direct.counts["flight_pages"]}
    assert summary["story"] == direct.facts.story == "IZ 991 · Tel Aviv to Athens, 11 December"
    assert summary["board_time"] == "2026-12-10T08:00:00Z" and summary["board_age_hours"] == 18.0
    assert summary["sentences"] is None  # the checks were off, so the night measured none
    assert summary["note"] == NOTE and summary["dry_run"] == "" and summary["email"] == "none"
    assert not world.work.exists()  # removed after a good night


def test_the_build_gets_the_three_tables_and_runs_in_the_work_folder(world, pages):
    calls, seen = [], []
    fake = fake_build(pages, FACTS, calls)

    def build(model_dir: Path, out_dir: Path, inputs_dir: Path | None = None):
        seen.append({p.name: p.read_bytes() for p in model_dir.iterdir()})
        return fake(model_dir, out_dir, inputs_dir)

    world.night(build)
    work = world.work
    assert calls == [(work / "model", work / "site", work.resolve())]
    manifest = json.loads(world.models.objects["latest.json"])
    assert seen == [{f"{table}.parquet": world.models.objects[manifest["tables"][table]["key"]] for table in THREE}]
    assert world.models.ops == [("read", "latest.json")] + [("download", manifest["tables"][t]["key"]) for t in THREE]


def test_the_state_the_night_writes_reads_back(world, pages):
    world.night(fake_build(pages, facts(waiting=[AC, FZ], fallback=["FZ"]), []))
    doc, _etag = notes.read_state(world.state)
    assert doc == {"format": 1, "model_build_id": BUILD, "site_code_sha256": SITE_CODE_SHA256,
                   "board_time": "2026-12-10T08:00:15Z", "files": len(pages), "names_waiting": ["AC", "FZ"],
                   "names_emailed": ["AC", "FZ"]}


# --- nothing new ---------------------------------------------------------------------------------------------------

def test_same_build_and_same_code_uploads_nothing(world, pages):
    world.night(fake_build(pages, FACTS, []))
    before = dict(world.state.objects)
    world.site.ops.clear()
    world.models.ops.clear()
    world.state.ops.clear()
    world.mails.clear()
    calls = []

    summary = world.night(fake_build(pages, facts(hours=19), calls), clock=iter([NOW + timedelta(hours=1)]).__next__)
    assert summary["action"] == "unchanged" and summary["model_build_id"] == BUILD
    assert summary["board_time"] == "2026-12-10T08:00:15Z" and summary["board_age_hours"] == 19.0  # the state's
    assert world.site.ops == []
    assert world.models.ops == [("read", "latest.json")]  # no download
    assert calls == []
    # no note, and the state untouched byte for byte: a state rewritten with tonight's time as its board time would
    # keep the 26-hour stop from ever firing on the nights after (docs/nightly-site.md, "Freshness")
    assert world.state.objects == before
    assert world.state.ops == [("read", STATE)]
    assert world.mails == []
    assert summary["note"] == "" and summary["email"] == "none"


def test_same_build_with_new_code_uploads(world, pages):
    prime_state(world.state, code="0" * 64)
    summary = world.night(fake_build(pages, FACTS, []))
    assert summary["action"] == "published"
    assert sorted(key for op, key in world.site.ops if op == "put") == sorted(pages)
    assert state_doc(world.state)["site_code_sha256"] == SITE_CODE_SHA256


# --- freshness -----------------------------------------------------------------------------------------------------

def check_age(world: World, pages: dict, path: str) -> None:
    """A board 25 hours old at NOW passes and one 27 hours old fails, built (publishing) or read from the state
    (unchanged); each night on buckets of its own."""
    for hours in (25, 27):
        night = World(dataclasses.replace(world.cfg, work_dir=world.work.parent / f"work-{hours}"), world.models,
                      MemorySiteBucket(), MemoryBucket(STATE_BUCKET))
        if path == "unchanged":
            prime_state(night.state, hours=hours)
        build, clock = fake_build(pages, facts(hours=hours), []), iter([NOW, NOW, NOW]).__next__
        if hours == 25:
            summary = night.night(build, clock=clock)
            assert summary["action"] == ("published" if path == "publishing" else "unchanged")
            assert summary["board_age_hours"] == 25.0 and summary["board_time"] == "2026-12-10T01:00:15Z"
            continue
        with pytest.raises(TooOld) as info:
            night.night(build, clock=clock)
        assert "2026-12-09T23:00:15Z" in str(info.value) and "27.0 hours" in str(info.value)
        # both causes named: no new model, or a new model whose newest board is this old
        assert "no new model has been built for two nights or more" in str(info.value)
        assert "a new one was built from boards this old, as when the collector has stopped" in str(info.value)
        assert night.site.ops == []  # nothing listed, put or deleted
        assert sorted(night.state.objects) == ([STATE] if path == "unchanged" else [])
        failed_with(night, info.value)


@pytest.mark.parametrize("path", ["publishing", "unchanged"])
def test_a_board_25_hours_old_passes_and_27_fails(world, pages, path):
    check_age(world, pages, path)


@pytest.mark.parametrize("path", ["publishing", "unchanged"])
def test_the_age_limit_on_an_israeli_machine(world, pages, path, israeli_machine):  # noqa: F811
    check_age(world, pages, path)


# --- the checks before the upload ----------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["took off", "no source line"])
def test_a_banned_phrase_or_a_missing_line_uploads_nothing(world, pages, how):
    if how == "took off":
        changed = {"index.html": pages["index.html"].replace(b"</main>", b"<p>The flight took off.</p></main>", 1)}
        assert changed["index.html"] != pages["index.html"]
    else:
        changed = {"day/extra.html": b"<html><body><p>A page without its lines.</p></body></html>"}
    with pytest.raises(WordingError) as info:
        world.night(fake_build(pages | changed, FACTS, []))
    named = "index.html: took off" if how == "took off" else "day/extra.html: missing the source line"
    assert named in str(info.value)
    assert world.site.ops == []  # no listing, no put and no delete
    assert world.state.objects == {}
    failed_with(world, info.value)


def test_the_wording_error_names_ten(world, pages):
    extra = {f"day/extra-{n:02d}.html": b"<html><body><p>No lines.</p></body></html>" for n in range(4)}
    with pytest.raises(WordingError) as info:
        world.night(fake_build(pages | extra, FACTS, []))
    reason = str(info.value)
    assert "12 problems" in reason and reason.endswith(" and 2 more")  # three lines missing on each of four pages
    assert reason.count("day/extra-") == 10


@pytest.mark.parametrize("how", ["favicon.ico", "not the site bucket", "26 deletions"])
def test_an_unknown_type_or_a_guard_uploads_nothing(world, pages, how):
    files, expected = pages, GuardError
    if how == "favicon.ico":
        files, expected = pages | {"favicon.ico": b"\x00\x00\x01\x00"}, SiteError
    elif how == "not the site bucket":
        world.site = MemorySiteBucket("flights-archive-archivebucket-x")
    else:
        world.site = MemorySiteBucket(objects={f"old/page-{n:02d}.html": b"<p>old</p>" for n in range(26)})
    with pytest.raises(expected) as info:
        world.night(fake_build(files, FACTS, []))
    assert ("favicon.ico" if how == "favicon.ico" else "site bucket" if how == "not the site bucket"
            else "delete 26 files") in str(info.value)
    assert site_writes(world.site) == []
    assert world.state.objects == {}
    failed_with(world, info.value)


# --- the dry run ---------------------------------------------------------------------------------------------------

def test_a_dry_run_writes_only_its_file_list(world, pages, tmp_path):
    summary = world.night(fake_build(pages, FACTS, []), mode="dry_run")
    assert world.site.ops == [("list", "")]
    assert list(world.state.objects) == [DRY_RUN]
    assert world.mails == []
    expected = tmp_path / "expected"
    timeline.build.write_site(pages, expected)
    files = site_files(expected)
    doc = json.loads(world.state.objects[DRY_RUN])
    assert doc["files"] == [file._asdict() for file in files]
    assert doc["file_list_sha256"] == list_sha256(files)
    assert doc["model_build_id"] == BUILD and doc["commit"] == COMMIT and doc["ran_at"] == "2026-12-11T02:00:15Z"
    assert summary["action"] == "dry_run" and summary["dry_run"] == DRY_RUN and summary["note"] == ""
    assert summary["files"] == {"total": len(pages), "new": len(pages), "replaced": 0, "deleted": 0}


def test_a_dry_run_builds_even_when_nothing_is_new(world, pages):
    prime_state(world.state)
    calls = []
    summary = world.night(fake_build(pages, FACTS, calls), mode="dry_run", clock=iter([NOW]).__next__)
    assert summary["action"] == "dry_run" and len(calls) == 1
    assert sorted(world.state.objects) == [DRY_RUN, STATE]


# --- the email -----------------------------------------------------------------------------------------------------

def test_a_new_code_emails_once_and_is_recorded(world, pages):
    summary = world.night(fake_build(pages, facts(waiting=[AC]), []))
    assert world.mails == [notes.email([AC], [AC], NOW - timedelta(hours=18), BUILD)]
    assert summary["email"] == "sent: AC" and summary["names_waiting"] == ["AC"]
    assert state_doc(world.state)["names_emailed"] == ["AC"]


def test_only_the_new_codes_are_emailed(world, pages):
    prime_state(world.state, "20261210T014015Z-1a2b3c4d", waiting=["AC"], emailed=["AC"])
    summary = world.night(fake_build(pages, facts(waiting=[AC, FZ]), []))
    assert world.mails == [notes.email([FZ], [AC, FZ], NOW - timedelta(hours=18), BUILD)]
    assert summary["email"] == "sent: FZ"
    assert state_doc(world.state)["names_emailed"] == ["AC", "FZ"]


def test_the_same_list_the_next_night_sends_nothing(world, pages):
    world.night(fake_build(pages, facts(waiting=[AC]), []))
    next_build(world.models)
    summary = world.night(fake_build(pages, facts(waiting=[AC], day=1), []), clock=days(1))
    assert summary["action"] == "published" and summary["model_build_id"] == SECOND
    assert len(world.mails) == 1 and summary["email"] == "none"
    assert state_doc(world.state)["names_emailed"] == ["AC"]


def test_a_failed_send_leaves_the_night_good_and_the_code_unrecorded(world, pages, caplog):
    def refused(subject, body):
        raise RuntimeError("SNS refused the message")

    summary = world.night(fake_build(pages, facts(waiting=[AC]), []), mailer=refused)
    assert summary["action"] == "published"
    assert summary["email"] == "failed: RuntimeError: SNS refused the message"
    assert "name email failed: SNS refused the message" in caplog.text
    doc = state_doc(world.state)
    assert doc["names_waiting"] == ["AC"] and doc["names_emailed"] == []
    assert world.pings[-1][0] == ADDRESS  # the success ping

    # tried again on the next night that publishes
    next_build(world.models)
    summary = world.night(fake_build(pages, facts(waiting=[AC], day=1), []), clock=days(1))
    assert summary["email"] == "sent: AC" and len(world.mails) == 1
    assert state_doc(world.state)["names_emailed"] == ["AC"]


def test_a_code_that_returns_emails_again(world, pages):
    world.night(fake_build(pages, facts(waiting=[AC]), []))
    next_build(world.models)
    summary = world.night(fake_build(pages, facts(day=1), []), clock=days(1))
    assert summary["email"] == "none" and state_doc(world.state)["names_emailed"] == []
    next_build(world.models, "20261213T014015Z-1a2b3c4d")
    summary = world.night(fake_build(pages, facts(waiting=[AC], day=2), []), clock=days(2))
    assert summary["email"] == "sent: AC" and len(world.mails) == 2


@pytest.mark.parametrize("mode", ["publish", "dry_run"])
def test_an_email_that_cannot_be_written_fails_the_night_before_the_site_is_touched(world, pages, mode):
    """Only the send may fail without failing the night (docs/nightly-site.md, section 8). The email's words are
    written before the site is listed: a fault in them (here a published name of None, which the fallback cannot
    title-case) fails the night while the site is still last night's, so the owner hears of it. A dry run does
    everything up to the upload, so it writes the words too, and fails on the fault the real night would."""
    broken = ("ZZ", None, 3, "a grouping airline")
    with pytest.raises(AttributeError):  # the email's words alone raise on it
        notes.email([broken], [broken], NOW, BUILD)
    with pytest.raises(AttributeError) as info:
        world.night(fake_build(pages, facts(waiting=[broken]), []), mode=mode)
    assert world.site.ops == []  # no listing, no put and no delete
    assert world.mails == []
    assert world.state.objects == {}  # no note, no state and no dry-run file
    failed_with(world, info.value)


def test_no_email_on_an_unchanged_or_dry_night(world, pages):
    prime_state(world.state, waiting=["AC"])  # as after a failed send: AC waits, unrecorded
    summary = world.night(fake_build(pages, facts(waiting=[AC]), []))
    assert summary["action"] == "unchanged" and summary["names_waiting"] == ["AC"] and summary["email"] == "none"
    summary = world.night(fake_build(pages, facts(waiting=[AC]), []), mode="dry_run")
    assert summary["action"] == "dry_run" and summary["names_waiting"] == ["AC"] and summary["email"] == "none"
    assert world.mails == []
    assert state_doc(world.state)["names_emailed"] == []


def next_build(models: MemoryBucket, build_id: str = SECOND) -> None:
    """Another model night: the same tables under a new build, the pointer on it."""
    manifest = json.loads(models.objects["latest.json"])
    add_build(models, {table: models.objects[manifest["tables"][table]["key"]] for table in TABLES}, build_id)


# --- the order of the writes ---------------------------------------------------------------------------------------

def test_the_state_is_written_last(world, pages):
    seen = {}
    for op, key in (("put_new", NOTE), ("put_new", STATE)):
        world.state.hooks[(op, key)] = lambda key=key: seen.setdefault(key, len(world.site.ops))
    world.night(fake_build(pages, FACTS, []))
    writes = [key for op, key in world.state.ops if op in ("put_new", "replace")]
    assert writes == [NOTE, STATE]
    assert seen == {NOTE: len(world.site.ops), STATE: len(world.site.ops)}  # after every site op


def test_a_failed_upload_writes_no_state_and_no_note(world, pages):
    world.site.fail[("put", "style.css")] = [RuntimeError("S3 refused style.css")]
    with pytest.raises(RuntimeError) as info:
        world.night(fake_build(pages, FACTS, []))
    assert world.state.objects == {}
    assert ("put", "index.html") not in world.site.ops  # the front page waits for the files before it
    failed_with(world, info.value)


def test_a_failed_upload_sends_no_email(world, pages):
    """The email goes only once the site is published (docs/nightly-site.md, "What one night does", steps 9 to 12):
    a night whose waiting list gains a code and whose upload fails sends nothing, and records nothing as emailed."""
    world.site.fail[("put", "style.css")] = [RuntimeError("S3 refused style.css")]
    with pytest.raises(RuntimeError) as info:
        world.night(fake_build(pages, facts(waiting=[AC]), []))
    assert world.mails == []
    assert world.state.objects == {}
    failed_with(world, info.value)


@pytest.mark.parametrize("case", ["matched", "a file lost before the front page"])
def test_the_note_is_written_once_after_the_listing_matched(world, pages, tmp_path, case):
    clock = iter([NOW, NOW + timedelta(seconds=5), NOW + timedelta(seconds=9)]).__next__
    if case != "matched":
        # as if another hand deleted a file already uploaded: the hook runs just before the front page's put
        world.site.hooks[("put", "index.html")] = lambda: world.site.objects.pop("style.css")
        with pytest.raises(ListingMismatch) as info:
            world.night(fake_build(pages, FACTS, []), clock=clock)
        assert "style.css missing" in str(info.value)
        assert world.state.objects == {}  # no note and no state
        failed_with(world, info.value)
        return
    summary = world.night(fake_build(pages, FACTS, []), clock=clock)
    key = "published/20261211T020024Z.json"
    assert summary["note"] == key and sorted(world.state.objects) == [key, STATE]
    note = json.loads(world.state.objects[key])
    timeline.build.write_site(pages, tmp_path / "expected")
    assert note == {"format": 1, "published_at": "2026-12-11T02:00:24Z", "upload_began_at": "2026-12-11T02:00:20Z",
                    "model_build_id": BUILD, "board_time": "2026-12-10T08:00:15Z", "model_fingerprint": fingerprint(),
                    "site_code_sha256": SITE_CODE_SHA256, "commit": COMMIT, "files": len(pages),
                    "bytes": sum(len(body) for body in pages.values()),
                    "file_list_sha256": list_sha256(site_files(tmp_path / "expected"))}
    assert world.state.ops.count(("put_new", key)) == 1


def test_a_note_that_cannot_be_written_fails_the_night_and_writes_no_state(world, pages):
    """The dated note comes before the email (docs/nightly-site.md, "What one night does", steps 11 then 12): a night
    whose waiting list gains a code and whose note fails sends nothing."""
    world.state.force(NOTE, b"{}")
    with pytest.raises(ConditionFailed) as info:
        world.night(fake_build(pages, facts(waiting=[AC]), []))
    assert sorted(world.state.objects) == [NOTE] and world.state.objects[NOTE] == b"{}"
    assert sorted(world.site.objects) == sorted(pages)  # the site is already published
    assert world.mails == []
    failed_with(world, info.value)


def test_no_note_on_an_unchanged_night_a_dry_run_a_drill_or_a_failed_night(world, pages):
    prime_state(world.state)
    world.night(fake_build(pages, FACTS, []))  # unchanged
    world.night(fake_build(pages, FACTS, []), mode="dry_run")
    with pytest.raises(DrillError):
        world.night(fake_build(pages, FACTS, []), mode="drill")
    world.state.objects.pop(STATE)
    with pytest.raises(TooOld):
        world.night(fake_build(pages, facts(hours=27), []))
    assert sorted(world.state.objects) == [DRY_RUN]


# --- pings and failures --------------------------------------------------------------------------------------------

def test_pings_start_then_success_with_the_summary(world, pages, caplog):
    caplog.set_level(logging.INFO)
    summary = world.night(fake_build(pages, FACTS, []))
    assert world.pings == [(f"{ADDRESS}/start", ""), (ADDRESS, json.dumps(summary))]
    assert json.loads(world.pings[1][1]) == summary
    assert json.dumps(summary) in caplog.messages


def other_code(world: World) -> None:
    manifest = json.loads(world.models.objects["latest.json"])
    manifest["code"]["model_fingerprint"] = "0123456789ab" + "d" * 52
    world.models.force("latest.json", json.dumps(manifest).encode())


def bad_table(world: World) -> None:
    key = json.loads(world.models.objects["latest.json"])["tables"]["observations"]["key"]
    body = world.models.objects[key]
    world.models.force(key, body[:-1] + bytes([body[-1] ^ 1]))  # the same size, another SHA-256


def not_the_site_bucket(world: World) -> None:
    world.site = MemorySiteBucket("flights-archive-archivebucket-x")


def failed_put(world: World) -> None:
    world.site.fail[("put", "index.html")] = [RuntimeError("S3 refused index.html")]


def lost_file(world: World) -> None:
    world.site.hooks[("put", "index.html")] = lambda: world.site.objects.pop("style.css")


@pytest.mark.parametrize("setup, kind, words", [
    (other_code, ModelError, "built by other model code"),
    (bad_table, ModelError, "observations: "),
    (None, TooOld, "hours old"),
    ("took off", WordingError, "took off"),
    (not_the_site_bucket, GuardError, "is not a site bucket"),
    (failed_put, RuntimeError, "S3 refused index.html"),
    (lost_file, ListingMismatch, "style.css missing"),
], ids=["other model code", "table hash", "too old", "wording", "guard", "failed upload", "listing after"])
def test_each_failure_pings_fail_with_its_reason(world, pages, setup, kind, words):
    files, board = pages, facts()
    if setup is None:
        board = facts(hours=27)
    elif setup == "took off":
        files = pages | {"index.html": pages["index.html"].replace(b"</main>", b"<p>It took off.</p></main>", 1)}
    else:
        setup(world)
    with pytest.raises(kind) as info:
        world.night(fake_build(files, board, []), clock=lambda: NOW)
    assert words in str(info.value)
    failed_with(world, info.value)
    assert NOTE not in world.state.objects and STATE not in world.state.objects


def test_no_healthcheck_url_means_empty_ping_urls(world, pages):
    world.cfg = dataclasses.replace(world.cfg, healthcheck_url="")
    summary = world.night(fake_build(pages, FACTS, []))
    assert world.pings == [("", ""), ("", json.dumps(summary))]
    with pytest.raises(DrillError) as info:
        world.night(fake_build(pages, FACTS, []), mode="drill")
    assert world.pings[2:] == [("", ""), ("", f"DrillError: {info.value}")]


# --- the drill -----------------------------------------------------------------------------------------------------

def test_the_drill_fails_before_reading_anything_and_sends_the_test_email(world, pages):
    calls = []
    with pytest.raises(DrillError) as info:
        world.night(fake_build(pages, FACTS, calls), mode="drill", clock=iter([NOW]).__next__)
    assert str(info.value) == ("alert drill of the nightly site publish: nothing was read or written; "
                               "test email sent")
    assert world.models.ops == [] and world.site.ops == [] and world.state.ops == []
    assert calls == [] and not world.work.exists()
    assert world.mails == [notes.drill_email(NOW)]
    assert world.mails[0][0] == "Will It Fly?: test email from the nightly site publish"
    failed_with(world, info.value)
    assert "nightly site publish" in world.pings[1][1] and "test email sent" in world.pings[1][1]


def test_a_drill_whose_email_fails_says_so(world, pages, caplog):
    def refused(subject, body):
        raise RuntimeError("SNS refused the message")

    with pytest.raises(DrillError) as info:
        world.night(fake_build(pages, FACTS, []), mode="drill", mailer=refused)
    assert str(info.value) == ("alert drill of the nightly site publish: nothing was read or written; test email not "
                               "sent: RuntimeError: SNS refused the message")
    assert "test email failed: SNS refused the message" in caplog.text
    failed_with(world, info.value)


# --- the work folder -----------------------------------------------------------------------------------------------

def leftovers(work: Path) -> None:
    """What a night killed mid-build leaves in a reused /tmp: its tables, a site, a half-built site and a stray file."""
    for rel, body in {"model/flights.parquet": b"PAR1 last night", "model/receipts.parquet": b"PAR1 stray",
                      "site/index.html": b"<p>last night</p>", f"site/{MARKER}": b"",
                      f"site.building/{MARKER}": b"", "site.building/index.html": b"<p>half</p>",
                      "stray.txt": b"x"}.items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_bytes(body)


def test_a_warm_start_empties_the_work_folder_and_restores_the_current_folder(world, pages, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    before = Path.cwd()
    fake, seen = fake_build(pages, FACTS, []), []

    def build(model_dir: Path, out_dir: Path, inputs_dir: Path | None = None):
        seen.append(sorted(p.relative_to(world.work).as_posix() for p in world.work.rglob("*")))
        return fake(model_dir, out_dir, inputs_dir)

    leftovers(world.work)
    world.night(build)
    assert seen == [["model", *(f"model/{table}.parquet" for table in sorted(THREE))]]
    assert Path.cwd() == before

    def broken(model_dir: Path, out_dir: Path, inputs_dir: Path | None = None):
        assert Path.cwd() == world.work.resolve()
        raise ValueError("the build stopped")

    leftovers(world.work)
    world.state.objects.clear()
    with pytest.raises(ValueError, match="the build stopped"):
        world.night(broken)
    assert Path.cwd() == before

    # a process that outlived a night killed in the build sits in a folder this night removes: the night still runs,
    # and leaves the process in the work folder's parent
    shutil.rmtree(world.work)
    leftovers(world.work)
    monkeypatch.chdir(world.work / "site")
    world.state.objects.clear()
    world.night(build)
    assert Path.cwd() == world.work.parent.resolve()


def test_the_pointer_moving_mid_night_changes_nothing(world, pages):
    first = json.loads(world.models.objects["latest.json"])
    other = json.loads(world.models.objects["latest.json"]) | {"build_id": SECOND}
    world.models.hooks[("download", first["tables"]["flights"]["key"])] = (
        lambda: world.models.force("latest.json", json.dumps(other).encode()))
    summary = world.night(fake_build(pages, FACTS, []))
    assert json.loads(world.models.objects["latest.json"])["build_id"] == SECOND  # the hook ran
    assert summary["model_build_id"] == BUILD
    assert json.loads(world.state.objects[NOTE])["model_build_id"] == BUILD
    assert state_doc(world.state)["model_build_id"] == BUILD


def test_an_unreadable_state_fails_before_any_upload(world, pages):
    world.state.force(STATE, b"not json")
    with pytest.raises(notes.StateError) as info:
        world.night(fake_build(pages, FACTS, []))
    assert world.site.ops == []
    assert world.models.ops == [("read", "latest.json")]
    assert list(world.state.objects) == [STATE]
    failed_with(world, info.value)


@pytest.mark.parametrize("when", ["before", "after"])
def test_an_installed_extension_fails_the_night(world, pages, when):
    found = iter([["httpfs"], []] if when == "before" else [[], ["httpfs"]])
    calls = []
    with pytest.raises(ExtensionError) as info:
        world.night(fake_build(pages, FACTS, calls), extensions=found.__next__)
    assert f"{when} the build: httpfs" in str(info.value)
    assert len(calls) == (0 if when == "before" else 1)
    assert world.site.ops == [] and world.state.objects == {}
    failed_with(world, info.value)


# --- the summary ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("action", ["published", "unchanged", "dry_run"])
def test_the_summary_has_every_figure(world, pages, action, monkeypatch):
    def absent(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", absent)
    if action == "unchanged":
        prime_state(world.state, waiting=["FZ"])
    summary = world.night(fake_build(pages, facts(waiting=[FZ], fallback=["FZ"]), []),
                          mode="dry_run" if action == "dry_run" else "publish")
    assert list(summary) == SUMMARY_KEYS
    assert summary["action"] == action and summary["model_build_id"] == BUILD
    assert summary["board_time"] == "2026-12-10T08:00:15Z" and summary["board_age_hours"] == 18.0
    assert summary["names_waiting"] == ["FZ"]
    assert summary["memory_mb"]["size"] == 3008 and summary["memory_mb"]["peak"] > 0
    assert summary["seconds_left"] == 800.0
    assert summary["commit"] == COMMIT
    assert summary["model_fingerprint"] == fingerprint() and summary["site_code_sha256"] == SITE_CODE_SHA256
    assert summary["duckdb"] == duckdb.__version__ and summary["python"] == platform.python_version()
    assert summary["tzdata"] is None and summary["tzpath"] == list(zoneinfo.TZPATH)
    assert summary["tmp_mb"]["size"] == round(shutil.disk_usage(world.work.parent).total / 2**20, 1)
    phases = {"published": ["read", "build", "check", "upload", "total"], "unchanged": ["read", "total"],
              "dry_run": ["read", "build", "check", "total"]}[action]
    assert sorted(summary["seconds"]) == sorted(phases)
    assert all(isinstance(value, float) for value in summary["seconds"].values())
    if action == "unchanged":
        for key in ("files", "bytes", "pages", "story", "names_fallback", "sentences"):
            assert summary[key] is None, key
        assert summary["tmp_mb"]["peak"] is None
        return
    assert summary["files"] == {"total": len(pages), "new": len(pages), "replaced": 0, "deleted": 0}
    assert summary["bytes"] == sum(len(body) for body in pages.values())
    assert summary["pages"] == {"day": 1, "flight": 4}
    assert summary["story"] == "IZ 991 · Tel Aviv to Athens, 11 December"
    assert summary["names_fallback"] == ["FZ"]
    assert summary["sentences"] == {"2": [16, 13754], "3": [631, 1261], "4": [4490, 6769],
                                    "5": [[39, 12784], [87, 12481], [111, 12061]]}
    assert summary["tmp_mb"]["peak"] > 0
    assert summary["email"] == ("sent: FZ" if action == "published" else "none")


def test_the_summary_names_the_tzdata_version_when_installed(world, pages, monkeypatch):
    real = importlib.metadata.version
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "2026.5" if name == "tzdata" else real(name))
    assert world.night(fake_build(pages, FACTS, []))["tzdata"] == "2026.5"


def test_the_clock_must_be_utc(world, pages):
    with pytest.raises(ValueError, match="not a timezone-aware UTC time"):
        world.night(fake_build(pages, FACTS, []), clock=lambda: NOW.replace(tzinfo=None))
    assert world.models.ops == []


# --- what src/publisher/ may import, and do --------------------------------------------------------------------------

ALLOWED = {"boto3", "botocore", "duckdb", "model", "nightly", "timeline", "publisher"}  # beside the standard library
BANNED = ("collector", "timeline.record", "urllib", "http", "requests")
HTTP_MODULE = PUBLISHER / "open_meteo.py"  # the one module that may call out: the weather service's
HTTP = ("urllib", "http")  # what it may import that no other may
WALKED = sorted(PUBLISHER.glob("*.py")) + [Path(timeline.sentences.__file__)]


def imported(path: Path, source: str | None = None) -> list[str]:
    """Every module an import in the file names, made absolute: `from x import a` names x and x.a, and a relative
    import is read from the file's own package (its folder's name)."""
    names = []
    for node in ast.walk(ast.parse(source if source is not None else path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = [path.parent.name] if node.level == 1 else []
            module = ".".join(base + ([node.module] if node.module else []))
            names += ([module] if module else []) + [".".join(filter(None, [module, a.name])) for a in node.names]
    return names


def misdeeds(path: Path, source: str | None = None) -> list[str]:
    """Each import that src/publisher/ may not make, each setattr call, and each assignment to an attribute of any
    name but self, in the file."""
    tree = ast.parse(source if source is not None else path.read_text(encoding="utf-8"))
    refused = [banned for banned in BANNED if path != HTTP_MODULE or banned not in HTTP]
    bad = [f"imports {name}" for name in imported(path, source)
           if any(name == banned or name.startswith(banned + ".") for banned in refused)
           or name.split(".")[0] not in ALLOWED | sys.stdlib_module_names]
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and (
                (isinstance(node.func, ast.Name) and node.func.id == "setattr")
                or (isinstance(node.func, ast.Attribute) and node.func.attr in ("setattr", "__setattr__"))):
            bad.append(f"line {node.lineno}: {ast.unparse(node)}")
        targets = []
        if isinstance(node, (ast.Assign, ast.Delete)):
            targets = node.targets
        elif isinstance(node, (ast.AugAssign, ast.AnnAssign, ast.For, ast.AsyncFor)):
            targets = [node.target]
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            targets = [item.optional_vars for item in node.items if item.optional_vars is not None]
        while targets:
            target = targets.pop()
            if isinstance(target, (ast.Tuple, ast.List)):
                targets += target.elts
            elif isinstance(target, ast.Starred):
                targets.append(target.value)
            elif isinstance(target, ast.Attribute) and not (isinstance(target.value, ast.Name)
                                                            and target.value.id == "self"):
                bad.append(f"line {node.lineno}: assigns {ast.unparse(target)}")
    return bad


def test_publisher_imports_and_patches_nothing_it_should_not():
    assert len(WALKED) >= 8 and PUBLISHER / "handler.py" in WALKED
    assert {path.name: misdeeds(path) for path in WALKED} == {path.name: [] for path in WALKED}
    for path in PUBLISHER.glob("*.py"):  # it never names the source's hosts: data.gov.il is the collector's alone
        assert "data.gov.il" not in path.read_text(encoding="utf-8")
        assert "iaa.gov.il" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("source", [
    "import collector", "from collector import core", "import collector.core", "from timeline import record",
    "from timeline.record import TAG", "import timeline.record", "from . import record", "import urllib.request",
    "from urllib import request", "import http.client", "import requests", "import yaml", "setattr(x, 'a', 1)",
    "object.__setattr__(x, 'a', 1)", "counting.flights = None", "x.y, z = 1, 2", "del words.ISRAEL",
    "timeline.build.STATIC += 'x'", "for module.x in []: pass", "with open('f') as module.handle: pass",
    "def f():\n    import requests",
])
def test_the_guard_refuses_what_publisher_may_not_do(source):
    assert misdeeds(WALKED[-1], source) != []  # read as src/timeline/sentences.py: "from . import record" too


@pytest.mark.parametrize("source", [
    "from __future__ import annotations", "import boto3", "from botocore.exceptions import ClientError",
    "import duckdb", "from model.stage import fingerprint", "from nightly.handler import ping", "import timeline.build",
    "from timeline import check", "from . import notes", "from publisher.site import site_files", "import json",
    "self.name = name", "self.objects[key] = body", "x = 1", "with open('f') as handle: pass",
])
def test_the_guard_allows_the_rest(source):
    assert misdeeds(PUBLISHER / "x.py", source) == []


def test_only_the_weather_module_may_call_out():
    assert HTTP_MODULE in WALKED
    for source in ("import urllib.request", "from urllib import parse", "import http.client"):
        assert misdeeds(PUBLISHER / "handler.py", source) != []
        assert misdeeds(HTTP_MODULE, source) == []
    for source in ("import collector", "from timeline.record import TAG", "import requests", "x.y = 1"):
        assert misdeeds(HTTP_MODULE, source) != []
    text = HTTP_MODULE.read_text(encoding="utf-8")
    assert re.findall(r"[\w.-]+\.(?:com|org|net|io|gov|il)\b", text) == [open_meteo.HOST]  # no other host's name in it
    assert set(re.findall(r"\w+://[^/\"]*", text)) == {"https://{HOST}"}


def test_nothing_but_tests_turns_the_sentence_checks_off():
    assert inspect.signature(run).parameters["build"].default is timeline.build.build
    files = [p for p in PUBLISHER.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    assert PUBLISHER / "handler.py" in files
    assert [p.name for p in files if b"check_sentences" in p.read_bytes()] == []
    assert "check_sentences" not in inspect.getsource(timeline.build.main)
