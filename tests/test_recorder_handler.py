"""The nightly record's night (docs/nightly-record.md, "What one night does", steps 1 to 11; sections 2, 5, 6 and 9;
"Deploy and prove", step 5, the dry run; "The frozen record"): run() on in-memory buckets, its pings, emails and
summary, the configuration, the topic's count, and the guard that keeps src/recorder/ to two names of the frozen
record, off the collector's code and off the network.

The real `timeline.record.main` runs here unpatched, with its own counting start and gate, which no test model
reaches; the gate's path runs on stand-ins for `main`, passed in as run()'s `record`. Every text is made up.
"""
from __future__ import annotations

import ast
import dataclasses
import hashlib
import importlib.metadata
import inspect
import json
import logging
import platform
import re
import shutil
import sys
import zoneinfo
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest
from botocore.exceptions import ClientError

import recorder
import timeline.record
from model.stage import fingerprint
from nightly.bucket import ConditionFailed, MemoryBucket
from nightly.handler import ExtensionError
from publisher.source import ModelError
from recorder import notes
from recorder.bucket import LOCK_MODE, MemoryRecordBucket, Version, retain_until
from recorder.frozen import RecordError, StoredResultError
from recorder.handler import WORK_DIR, Config, DrillError, NotTold, confirmed, parse_event, run
from recorder.notes import GATE_MARKER, RESULT_KEY
from recorder_helpers import (ADDRESS, BUILD, COMMIT, GATE_AT, MODEL_BUCKET, NOW, RECORD_BUCKET, RUNTIME,  # noqa: F401
                              TOPIC_ARN, config, fake_record, model_bucket, model_dir, result_text)
from test_publisher_handler import imported
from test_publisher_handler import misdeeds as publisher_misdeeds
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline.record import TAG, main

THREE = ("flights", "observations", "snapshots")  # the tables timeline.load.load() reads, written out here
NOTE = "record-v1/nights/20261217T022031Z.json"  # a note written at NOW
DRY_RUN = "dry-run/20261217T022031Z.json"
TEN_YEARS = (LOCK_MODE, NOW + timedelta(days=3650))  # the lock a put at NOW carries
TEXT = b'{\n  "made_up": true\n}\n'  # tonight's progress.json in the stand-ins, with no result
OTHER = b'{\n  "made_up": "another"\n}\n'  # another night's differing text
GATE = result_text(GATE_AT, {"S1": True, "S4": True})  # a gate night's text, holding "row_cancelled": 217 and 61.5 days
LATER = result_text(GATE_AT, {"S2": True})  # a later text that differs from it
BARE_217 = re.compile(r"(?<![A-Za-z0-9])217(?![A-Za-z0-9])")
SUMMARY_KEYS = ["action", "model_build_id", "exit_code", "gate", "note", "dry_run", "result", "email",
                "subscriptions_confirmed", "seconds", "seconds_left", "memory_mb", "tmp_mb", "model_fingerprint",
                "recorder_sha256", "frozen_sha256", "commit", "duckdb", "python", "tzdata", "tzpath"]
MEASURED = ("seconds", "seconds_left", "memory_mb", "tmp_mb")  # a figure here could hold 217 by chance
RECORDER = Path(recorder.__file__).parent


@pytest.fixture(scope="module")
def direct(model_dir, tmp_path_factory) -> bytes:
    """The progress.json bytes of a direct run of the real frozen code on the small model's three tables."""
    root = tmp_path_factory.mktemp("direct")
    for table in THREE:
        shutil.copyfile(model_dir / f"{table}.parquet", root / f"{table}.parquet")
    assert main(["--model", str(root), "--out", str(root / "out")]) == 0
    assert not (root / "out" / TAG / "result.json").exists()  # no test model reaches the gate
    return (root / "out" / TAG / "progress.json").read_bytes()


@dataclasses.dataclass
class World:
    """One night's buckets, settings and what it sent; `night` runs it."""
    cfg: Config
    models: MemoryBucket
    records: MemoryRecordBucket
    pings: list = dataclasses.field(default_factory=list)
    mails: list = dataclasses.field(default_factory=list)

    def night(self, record, *, clock=lambda: NOW, mode="night", extensions=lambda: [], mailer=None,
              subscriptions=lambda: 1) -> dict:
        return run(self.cfg, self.models, self.records, RUNTIME, clock,
                   lambda url, message: self.pings.append((url, message)),
                   mailer or (lambda subject, body: self.mails.append((subject, body))), subscriptions, mode=mode,
                   record=record, extensions=extensions)

    @property
    def work(self) -> Path:
        return self.cfg.work_dir


@pytest.fixture
def world(tmp_path, model_dir) -> World:
    return World(config(tmp_path), model_bucket(model_dir), MemoryRecordBucket())


def days(n: int):
    """A clock n days after NOW."""
    return lambda: NOW + timedelta(days=n)


def note_at(n: int) -> str:
    """The note's key of the night n days after NOW."""
    return notes.note_key(NOW + timedelta(days=n))


def store(records: MemoryRecordBucket, text: bytes, *, told: bool = True) -> str:
    """A stored first result as a night a day before NOW stores it: that night's note first, then the result, both
    locked, the result's metadata naming the note; with `told`, its gate marker too. The calls are cleared; returns the
    result's version id."""
    earlier = NOW - timedelta(days=1)
    note = notes.note_key(earlier)
    records.put_locked(note, b'{"made_up": "an earlier note"}', retain_until(earlier))
    version = records.put_locked(RESULT_KEY, text, retain_until(earlier),
                                 {"note": note, "model-build-id": BUILD, "commit": COMMIT})
    if told:
        records.put_new(GATE_MARKER, notes.marker_body(earlier, note))
    records.ops.clear()
    return version


def note_doc(records: MemoryRecordBucket, key: str = NOTE) -> dict:
    [version] = records.history[key]
    return json.loads(version.body)


def puts(records: MemoryRecordBucket) -> list[tuple[str, str]]:
    return [(op, key) for op, key in records.ops if op.startswith("put")]


def logged_summaries(caplog) -> list[dict]:
    return [json.loads(message) for message in caplog.messages if message.startswith("{")]


def failed_with(world: World, err: BaseException) -> None:
    """The night sent a start ping, then one /fail ping carrying the error's type and message."""
    assert world.pings == [(f"{ADDRESS}/start", ""), (f"{ADDRESS}/fail", f"{type(err).__name__}: {err}")]


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


# --- configuration, events and the topic's count -------------------------------------------------------------------

ENV = {"MODEL_BUCKET": MODEL_BUCKET, "RECORD_BUCKET": RECORD_BUCKET, "TOPIC_ARN": TOPIC_ARN, "COMMIT": COMMIT}


def test_config_refuses_missing_shared_or_malformed_settings():
    assert WORK_DIR == Path("/tmp/record")
    want = Config(model_bucket=MODEL_BUCKET, record_bucket=RECORD_BUCKET, topic_arn=TOPIC_ARN, commit=COMMIT,
                  healthcheck_url="", work_dir=WORK_DIR)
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
    with pytest.raises(ValueError, match="MODEL_BUCKET and RECORD_BUCKET both name shared-bucket"):
        Config.from_env(ENV | {"MODEL_BUCKET": "shared-bucket", "RECORD_BUCKET": "shared-bucket"})
    for commit in (COMMIT.upper(), COMMIT[:-1], COMMIT + "0", "g" + COMMIT[1:], "HEAD"):
        with pytest.raises(ValueError, match="COMMIT"):
            Config.from_env(ENV | {"COMMIT": commit})


@pytest.mark.parametrize("event, mode", [
    ({"drill": True}, "drill"),
    ({"dry_run": True}, "dry_run"),
    ({"drill": True, "dry_run": True}, "drill"),
    ({"drill": "true"}, "night"),
    ({"dry_run": 1}, "night"),
    ({}, "night"),
    (None, "night"),
    ({"version": "0", "source": "aws.scheduler", "detail-type": "Scheduled Event"}, "night"),
])
def test_parse_event(event, mode):
    assert parse_event(event) == mode


def test_the_topics_count_is_read_from_its_text_or_number():
    for value, count in (("1", 1), (1, 1), ("0", 0), (0, 0), ("12", 12)):
        assert confirmed({"SubscriptionsConfirmed": value, "SubscriptionsPending": "0"}) == count
        assert type(confirmed({"SubscriptionsConfirmed": value})) is int
    for value in (True, False, "one", "-1", -1, "", " 1", "1\n", "1.0", 1.0, None, "١"):  # "١": Arabic one
        with pytest.raises(ValueError, match="SubscriptionsConfirmed"):
            confirmed({"SubscriptionsConfirmed": value})
    with pytest.raises(ValueError, match="SubscriptionsConfirmed"):
        confirmed({"SubscriptionsPending": "1"})


# --- the whole path, on the real frozen code ------------------------------------------------------------------------

def test_a_night_runs_the_real_frozen_code_and_keeps_its_text(world, direct):
    summary = world.night(main)
    assert list(world.records.history) == [NOTE]
    [version] = world.records.history[NOTE]
    assert version.lock == TEN_YEARS
    doc = json.loads(version.body)
    assert doc["progress"].encode("utf-8") == direct
    assert doc["progress_sha256"] == sha256(direct)
    assert (doc["mode"], doc["ran_at"], doc["exit_code"]) == ("night", "2026-12-17T02:20:31Z", 0)
    assert doc["model"]["build_id"] == BUILD
    assert doc["model"] == notes.model_facts(json.loads(world.models.objects["latest.json"]))
    assert doc["code"] == notes.code_facts(COMMIT)
    assert doc["stored_result"] is None
    assert world.records.ops == [("versions", RESULT_KEY), ("versions", GATE_MARKER),  # no result, and no marker
                                 ("put_locked", NOTE)]
    assert world.mails == []
    assert (summary["action"], summary["gate"], summary["result"]) == ("recorded", "not reached", "none")
    assert (summary["note"], summary["dry_run"], summary["email"], summary["exit_code"]) == (NOTE, "", "none", 0)
    assert world.models.ops == [("read", "latest.json")] + [
        ("download", f"models/{BUILD}/{table}.parquet") for table in THREE]


def test_a_later_night_compares_with_the_stored_result(world, direct):
    version = store(world.records, direct)
    summary = world.night(main)
    assert (summary["exit_code"], summary["action"], summary["result"], summary["email"]) == (
        0, "recorded", "stored", "none")
    assert world.mails == []
    assert note_doc(world.records)["stored_result"] == {"key": RESULT_KEY, "sha256": sha256(direct),
                                                        "version_id": version}

    # one byte more in the stored result: the frozen code keeps it and answers 1; the night is good and tells once
    world.records = MemoryRecordBucket()
    version = store(world.records, direct + b" ")
    marker = notes.differs_marker(direct)
    seen = []
    summary = world.night(main, mailer=lambda subject, body: seen.append(
        (subject, body, marker in world.records.history)))
    assert (summary["exit_code"], summary["action"], summary["result"], summary["email"]) == (
        1, "differs", "stored", "sent: differs")
    doc = note_doc(world.records)
    assert doc["exit_code"] == 1 and doc["progress"].encode("utf-8") == direct
    assert seen == [(*notes.differs_email(direct, version, NOTE, BUILD, COMMIT), False)]  # no marker at the send
    assert world.records.ops == [("versions", RESULT_KEY), ("read_current", RESULT_KEY), ("versions", note_at(-1)),
                                 ("put_locked", NOTE), ("read_current", GATE_MARKER), ("read_current", marker),
                                 ("put_new", marker)]
    assert json.loads(world.records.history[marker][0].body) == {"format": 1, "told_at": "2026-12-17T02:20:31Z",
                                                                 "note": NOTE}
    assert [v.body for v in world.records.history[RESULT_KEY]] == [direct + b" "]  # kept as it is
    assert world.pings[-1][0] == ADDRESS  # a good night


def test_one_email_for_each_differing_text(world):
    version = store(world.records, GATE)
    world.night(fake_record(TEXT, code=1))
    world.night(fake_record(TEXT, code=1), clock=days(1))  # the same text the next night: nothing sent
    summary = world.night(fake_record(OTHER, code=1), clock=days(2))  # another text: sent again
    assert world.mails == [notes.differs_email(TEXT, version, NOTE, BUILD, COMMIT),
                           notes.differs_email(OTHER, version, note_at(2), BUILD, COMMIT)]
    assert summary["email"] == "sent: differs" and summary["action"] == "differs"
    assert sorted(key for key in world.records.history if key.startswith("state/told-differs-")) == sorted(
        [notes.differs_marker(TEXT), notes.differs_marker(OTHER)])
    assert [ping[0] for ping in world.pings] == [f"{ADDRESS}/start", ADDRESS] * 3  # three good nights


# --- the gate and the first result ---------------------------------------------------------------------------------

def test_the_gate_night_stores_the_result_after_the_note_and_emails(world):
    summary = world.night(fake_record(GATE, result=GATE))
    assert world.records.ops == [("versions", RESULT_KEY), ("versions", GATE_MARKER), ("put_locked", NOTE),
                                 ("put_locked", RESULT_KEY), ("read_current", GATE_MARKER), ("put_new", GATE_MARKER)]
    assert world.records.history[RESULT_KEY] == [
        Version("v2", GATE, TEN_YEARS, {"note": NOTE, "model-build-id": BUILD, "commit": COMMIT})]
    assert world.mails == [notes.gate_email(GATE, world.records.name, "v2", NOTE, BUILD)]
    assert f"{RESULT_KEY}, version v2" in world.mails[0][1]
    assert json.loads(world.records.history[GATE_MARKER][0].body) == {"format": 1, "told_at": "2026-12-17T02:20:31Z",
                                                                      "note": NOTE}
    assert note_doc(world.records)["stored_result"] is None  # the note holds the result as the run found it
    assert (summary["result"], summary["gate"], summary["email"], summary["action"]) == (
        "stored tonight", GATE_AT, "sent: gate", "recorded")


def test_a_result_is_stored_only_when_none_was_and_the_frozen_code_wrote_one(world):
    store(world.records, GATE)
    summary = world.night(fake_record(GATE, result=LATER))  # a stored result, and the frozen code writes none of its own
    assert puts(world.records) == [("put_locked", NOTE)]
    assert summary["result"] == "stored"
    world.records = MemoryRecordBucket()
    summary = world.night(fake_record(TEXT), clock=days(1))  # no stored result, and none written
    assert puts(world.records) == [("put_locked", note_at(1))]
    assert summary["result"] == "none"


def test_a_note_key_already_taken_fails_and_the_first_stays(world):
    world.records.put_locked(NOTE, b"the first", retain_until(NOW))
    world.records.ops.clear()
    with pytest.raises(ConditionFailed) as info:
        world.night(fake_record(GATE, result=GATE))
    failed_with(world, info.value)
    assert [version.body for version in world.records.history[NOTE]] == [b"the first"]
    assert puts(world.records) == [("put_locked", NOTE)]  # the refused put, and no result put after it
    assert RESULT_KEY not in world.records.history
    assert world.mails == []


def test_a_result_that_is_not_tonights_progress_stores_nothing(world):
    with pytest.raises(RecordError) as info:
        world.night(fake_record(GATE, result=LATER))
    failed_with(world, info.value)
    assert world.records.ops == [("versions", RESULT_KEY), ("versions", GATE_MARKER)]
    assert world.records.history == {} and world.mails == []


def test_a_raced_result_is_refused_and_the_stored_object_unchanged(world):
    world.records.hooks[("put_locked", RESULT_KEY)] = lambda: world.records.hand_put(RESULT_KEY, b"by hand")
    with pytest.raises(ConditionFailed) as info:
        world.night(fake_record(GATE, result=GATE))
    assert world.records.hooks == {}  # the hand acted
    failed_with(world, info.value)
    assert [(version.body, version.lock) for version in world.records.history[RESULT_KEY]] == [(b"by hand", None)]
    assert world.mails == [] and GATE_MARKER not in world.records.history


def test_a_failed_result_put_fails_the_night_and_the_next_night_stores_its_own(world):
    refused = ClientError({"Error": {"Code": "InternalError", "Message": "We encountered an internal error."}},
                          "PutObject")
    world.records.fail[("put_locked", RESULT_KEY)] = [refused]
    with pytest.raises(ClientError) as info:
        world.night(fake_record(GATE, result=GATE))
    failed_with(world, info.value)
    assert list(world.records.history) == [NOTE]  # the note, and no result
    assert world.mails == []

    world.pings.clear()
    summary = world.night(fake_record(GATE, result=GATE), clock=days(1))
    [result] = world.records.history[RESULT_KEY]
    assert (result.body, result.lock[0], result.metadata["note"]) == (GATE, LOCK_MODE, note_at(1))
    assert world.mails == [notes.gate_email(GATE, world.records.name, result.version_id, note_at(1), BUILD)]
    assert summary["result"] == "stored tonight" and summary["email"] == "sent: gate"


def test_a_failed_send_stores_everything_marks_nothing_and_fails(world, caplog):
    caplog.set_level(logging.INFO)

    def refused(subject, body):
        raise RuntimeError("SNS refused the message")

    with pytest.raises(NotTold) as info:
        world.night(fake_record(GATE, result=GATE), mailer=refused)
    assert str(info.value) == "the gate's email was not sent: RuntimeError: SNS refused the message"
    failed_with(world, info.value)
    assert sorted(world.records.history) == [NOTE, RESULT_KEY]
    assert "record email failed: SNS refused the message" in caplog.messages
    [logged] = logged_summaries(caplog)
    assert logged["email"] == "failed: gate: RuntimeError: SNS refused the message"

    # the next night finds the stored result and no marker: it sends the email, then writes the marker
    summary = world.night(fake_record(GATE, result=GATE), clock=days(1))
    version = world.records.history[RESULT_KEY][0].version_id
    assert world.mails == [notes.gate_email(GATE, world.records.name, version, note_at(1), BUILD)]
    assert json.loads(world.records.history[GATE_MARKER][0].body)["note"] == note_at(1)
    assert (summary["result"], summary["email"]) == ("stored", "sent: gate")


def test_the_gate_nights_result_passes_the_next_night(world):
    """The labels the gate night stores the result with come back with the next night's read, and name its note,
    which the bucket holds."""
    world.night(fake_record(GATE, result=GATE))
    world.records.ops.clear()
    summary = world.night(fake_record(GATE), clock=days(1))
    assert (summary["result"], summary["email"], summary["action"]) == ("stored", "none", "recorded")
    assert world.records.ops[:3] == [("versions", RESULT_KEY), ("read_current", RESULT_KEY), ("versions", NOTE)]
    assert world.pings[-1][0] == ADDRESS  # a good night


@pytest.mark.parametrize("marker", ["as written", "under a hand's delete marker"])
def test_a_result_removed_after_the_gate_stops_the_night_and_the_dry_run(world, marker):
    """The gate night stores the result and its email's marker; then the result's one version is deleted for good, as
    the console's delete does by default. The key lists nothing, as before the gate: without the marker's check the
    next night would store a new "first" result with every check green, and send no email, the marker being there.
    A plain delete of the marker first hides it from a read of the current object, not from the listing."""
    world.night(fake_record(GATE, result=GATE))
    [stored] = world.records.history[RESULT_KEY]
    if marker == "under a hand's delete marker":
        world.records.hand_delete(GATE_MARKER)
    world.records.hand_delete_version(RESULT_KEY, stored.version_id)
    before = {key: list(entries) for key, entries in world.records.history.items()}
    assert sorted(before) == [NOTE, GATE_MARKER]
    for mode, n in (("night", 1), ("dry_run", 2)):
        world.pings.clear()
        world.records.ops.clear()
        calls = []
        with pytest.raises(StoredResultError) as info:
            world.night(fake_record(GATE, result=GATE, calls=calls), mode=mode, clock=days(n))
        assert str(info.value).endswith("the key now holds none: it was removed; the night stops before the frozen "
                                        "code runs")
        failed_with(world, info.value)
        assert world.pings[-1][1].startswith("StoredResultError: ")
        assert calls == []  # the frozen code never ran
        assert world.records.ops == [("versions", RESULT_KEY), ("versions", GATE_MARKER)]
    assert world.records.history == before  # nothing stored: no note, no result, no marker, no dry run's file
    assert world.mails == [notes.gate_email(GATE, world.records.name, stored.version_id, NOTE, BUILD)]  # the gate's


def test_a_hand_upload_before_the_gate_stops_the_night(world):
    """A plain upload before the gate makes one version, with none of the night's labels. Taken as the stored result,
    its gate email would go out early and its marker would leave the real gate with none."""
    world.records.hand_put(RESULT_KEY, GATE)
    calls = []
    with pytest.raises(StoredResultError) as info:
        world.night(fake_record(GATE, calls=calls))
    assert "version v1 has no note, model-build-id, commit in its metadata" in str(info.value)
    failed_with(world, info.value)
    assert world.pings[-1][1].startswith("StoredResultError: ")
    assert calls == [] and world.mails == []
    assert list(world.records.history) == [RESULT_KEY]  # no note, no marker
    assert world.records.ops == [("versions", RESULT_KEY), ("read_current", RESULT_KEY)]


@pytest.mark.parametrize("night", ["a gate night", "a plain night"])
def test_no_confirmed_subscription_sends_nothing_stores_everything_and_fails(world, caplog, night):
    caplog.set_level(logging.INFO)
    sent = []
    record = fake_record(GATE, result=GATE) if night == "a gate night" else fake_record(TEXT)
    with pytest.raises(NotTold) as info:
        world.night(record, subscriptions=lambda: 0, mailer=lambda subject, body: sent.append(subject))
    assert str(info.value) == ("the topic has no confirmed subscription: nothing was sent; the night's files are "
                               "stored")
    failed_with(world, info.value)
    assert sent == []
    assert sorted(world.records.history) == ([NOTE, RESULT_KEY] if night == "a gate night" else [NOTE])
    [logged] = logged_summaries(caplog)
    assert logged["email"] == "not sent: no confirmed subscription" and logged["subscriptions_confirmed"] == 0
    assert logged["note"] == NOTE


def unreadable() -> int:
    """A count GetTopicAttributes could not give: SNS's throttle, raised while another error was being handled, so
    that it carries a context whose words must not reach the reason."""
    try:
        raise RuntimeError("the chain's own words")
    except RuntimeError:
        raise ClientError({"Error": {"Code": "Throttling", "Message": "Rate exceeded"}}, "GetTopicAttributes")


UNREAD = ("the topic's subscription count could not be read: ClientError: An error occurred (Throttling) when calling "
          "the GetTopicAttributes operation: Rate exceeded; nothing was sent; the night's files are stored")


@pytest.mark.parametrize("night", ["a gate night", "a plain night"])
def test_a_count_that_cannot_be_read_sends_nothing_stores_everything_and_fails(world, caplog, night):
    """Design, step 10 and call 9: the files are stored first. A count the night cannot read is taken as zero: nothing
    sent, nothing marked as told, and the night fails, its reason naming the error's type and message, never its
    chain."""
    caplog.set_level(logging.INFO)
    sent = []
    record = fake_record(GATE, result=GATE) if night == "a gate night" else fake_record(TEXT)
    with pytest.raises(NotTold) as info:
        world.night(record, subscriptions=unreadable, mailer=lambda subject, body: sent.append(subject))
    assert str(info.value) == UNREAD
    failed_with(world, info.value)
    assert "ClientError" in world.pings[-1][1] and "the chain's own words" not in world.pings[-1][1]
    assert sent == []
    assert sorted(world.records.history) == ([NOTE, RESULT_KEY] if night == "a gate night" else [NOTE])
    if night == "a gate night":
        assert world.records.history[RESULT_KEY][0].body == GATE
    [logged] = logged_summaries(caplog)
    assert logged["email"] == "not sent: the subscription count could not be read"
    assert type(logged["subscriptions_confirmed"]) is int and logged["subscriptions_confirmed"] == 0
    assert logged["note"] == NOTE


def test_a_dry_run_fails_on_a_count_that_cannot_be_read(world):
    """The dry run, the deploy's first run in AWS, stops where it reads the count, as before: a count it cannot read is
    a fault of the deploy (a permission, the topic), and a dry run that reported zero would hide it."""
    calls = []
    with pytest.raises(ClientError) as info:
        world.night(fake_record(GATE, result=GATE, calls=calls), mode="dry_run", subscriptions=unreadable)
    failed_with(world, info.value)
    assert calls == [] and world.models.ops == [] and world.records.ops == []


# --- the summary ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("action", ["recorded", "differs", "dry_run"])
def test_the_summary_says_where_the_gate_stands_and_carries_no_count(world, caplog, action):
    caplog.set_level(logging.INFO)
    if action == "differs":
        store(world.records, GATE)
        summary = world.night(fake_record(LATER, code=1))
    else:
        summary = world.night(fake_record(GATE, result=GATE), mode="dry_run" if action == "dry_run" else "night")
    assert list(summary) == SUMMARY_KEYS
    assert (summary["action"], summary["model_build_id"], summary["gate"]) == (action, BUILD, GATE_AT)
    assert summary["exit_code"] == (1 if action == "differs" else 0)
    assert summary["note"] == ("" if action == "dry_run" else NOTE)
    assert summary["dry_run"] == (DRY_RUN if action == "dry_run" else "")
    assert summary["result"] == {"recorded": "stored tonight", "differs": "stored", "dry_run": "none"}[action]
    assert summary["email"] == {"recorded": "sent: gate", "differs": "sent: differs", "dry_run": "none"}[action]
    assert summary["subscriptions_confirmed"] == 1
    phases = ["read", "record", "total"] + ([] if action == "dry_run" else ["store"])
    assert sorted(summary["seconds"]) == sorted(phases)
    assert all(isinstance(value, float) for value in summary["seconds"].values())
    assert summary["seconds_left"] == 800.0
    assert summary["memory_mb"]["size"] == 3008
    assert isinstance(summary["memory_mb"]["peak"], float) and summary["memory_mb"]["peak"] > 0
    assert isinstance(summary["tmp_mb"]["peak"], float) and summary["tmp_mb"]["peak"] > 0
    assert summary["tmp_mb"]["size"] == round(shutil.disk_usage(world.work.parent).total / 2**20, 1)
    assert summary["model_fingerprint"] == fingerprint() and summary["recorder_sha256"] == notes.RECORDER_SHA256
    assert summary["frozen_sha256"] == notes.FROZEN_SHA256 and summary["commit"] == COMMIT
    assert summary["duckdb"] == duckdb.__version__ and summary["python"] == platform.python_version()
    assert summary["tzdata"] == notes.tzdata_version() and summary["tzpath"] == list(zoneinfo.TZPATH)

    line = json.dumps(summary)
    assert world.pings[-1] == (ADDRESS, line) and line in caplog.messages
    for text in (world.pings[-1][1], next(m for m in caplog.messages if m.startswith("{"))):
        plain = json.dumps({key: value for key, value in json.loads(text).items() if key not in MEASURED})
        assert GATE_AT in plain
        assert "row_cancelled" not in plain and "61.5" not in plain and not BARE_217.search(plain)


# --- the dry run, the drill and a failed night ---------------------------------------------------------------------

def test_a_dry_run_stores_no_note_no_result_and_sends_nothing(world):
    summary = world.night(fake_record(GATE, result=GATE), mode="dry_run", subscriptions=lambda: 0)
    assert world.records.ops == [("versions", RESULT_KEY), ("versions", GATE_MARKER), ("put_new", DRY_RUN)]
    [version] = world.records.history[DRY_RUN]
    assert version.lock is None
    doc = json.loads(version.body)
    assert list(doc) == sorted(notes.NOTE_FIELDS)
    assert (doc["mode"], doc["ran_at"], doc["exit_code"]) == ("dry_run", "2026-12-17T02:20:31Z", 0)
    assert doc["progress"].encode("utf-8") == GATE and doc["stored_result"] is None
    assert doc["model"] == notes.model_facts(json.loads(world.models.objects["latest.json"]))
    assert doc["code"] == notes.code_facts(COMMIT)
    assert world.mails == []
    assert (summary["action"], summary["dry_run"], summary["note"]) == ("dry_run", DRY_RUN, "")
    assert (summary["email"], summary["result"], summary["subscriptions_confirmed"]) == ("none", "none", 0)
    assert world.pings[-1][0] == ADDRESS  # a good night, with no subscription

    # with a stored result, the dry run's file names it, for the proof to place the same one
    world.records = MemoryRecordBucket()
    stored = store(world.records, GATE)
    world.night(fake_record(GATE), mode="dry_run", clock=days(1))
    assert puts(world.records) == [("put_new", "dry-run/20261218T022031Z.json")]
    doc = json.loads(world.records.history["dry-run/20261218T022031Z.json"][0].body)
    assert doc["stored_result"] == {"key": RESULT_KEY, "sha256": sha256(GATE), "version_id": stored}


def test_no_note_on_a_drill_or_a_failed_night(world):
    with pytest.raises(DrillError):
        world.night(fake_record(TEXT), mode="drill")
    with pytest.raises(RecordError):
        world.night(fake_record(TEXT, code=2))
    world.models.objects.pop("latest.json")
    with pytest.raises(ModelError):
        world.night(fake_record(TEXT))
    assert world.records.history == {}
    assert puts(world.records) == []


def test_the_drill_fails_before_reading_anything_and_sends_the_test_email(world):
    calls, counted = [], []
    with pytest.raises(DrillError) as info:
        world.night(fake_record(TEXT, calls=calls), mode="drill", clock=iter([NOW]).__next__,
                    subscriptions=lambda: counted.append(1) or 1)
    assert str(info.value) == "alert drill of the nightly record: nothing was read or written; test email sent"
    assert world.models.ops == [] and world.records.ops == []
    assert calls == [] and counted == [] and not world.work.exists()
    assert world.mails == [notes.drill_email(NOW)]
    assert world.mails[0][0] == "Will It Fly?: test email from the nightly record"
    failed_with(world, info.value)
    assert "nightly record" in world.pings[1][1] and "test email sent" in world.pings[1][1]


def test_a_drill_whose_email_fails_says_so(world, caplog):
    def refused(subject, body):
        raise RuntimeError("SNS refused the message")

    with pytest.raises(DrillError) as info:
        world.night(fake_record(TEXT), mode="drill", mailer=refused)
    assert str(info.value) == ("alert drill of the nightly record: nothing was read or written; test email not "
                               "sent: RuntimeError: SNS refused the message")
    assert "test email failed: SNS refused the message" in caplog.text
    failed_with(world, info.value)


# --- pings and failures --------------------------------------------------------------------------------------------

def test_pings_start_then_success_with_the_summary(world, caplog):
    caplog.set_level(logging.INFO)
    summary = world.night(fake_record(TEXT))
    assert world.pings == [(f"{ADDRESS}/start", ""), (ADDRESS, json.dumps(summary))]
    assert json.loads(world.pings[1][1]) == summary
    assert json.dumps(summary) in caplog.messages
    assert not world.work.exists()  # removed after a good night


def no_pointer(world: World) -> None:
    world.models.objects.pop("latest.json")


def other_code(world: World) -> None:
    manifest = json.loads(world.models.objects["latest.json"])
    manifest["code"]["model_fingerprint"] = "0123456789ab" + "d" * 52
    world.models.force("latest.json", json.dumps(manifest).encode())


def table_key(world: World, table: str) -> str:
    return json.loads(world.models.objects["latest.json"])["tables"][table]["key"]


def bad_table(world: World) -> None:
    key = table_key(world, "observations")
    body = world.models.objects[key]
    world.models.force(key, body[:-1] + bytes([body[-1] ^ 1]))  # the same size, another SHA-256


def short_table(world: World) -> None:
    world.models.short.add(table_key(world, "observations"))


def no_archive(world: World) -> None:
    manifest = json.loads(world.models.objects["latest.json"])
    del manifest["archive"]
    world.models.force("latest.json", json.dumps(manifest).encode())


def two_versions(world: World) -> None:
    store(world.records, GATE)
    world.records.hand_put(RESULT_KEY, b"by hand")


def hand_upload(world: World) -> None:
    world.records.hand_put(RESULT_KEY, GATE)


def unheld_note(world: World) -> None:
    """A result with the night's labels, its note never written."""
    world.records.put_locked(RESULT_KEY, GATE, retain_until(NOW),
                             {"note": note_at(-1), "model-build-id": BUILD, "commit": COMMIT})


def removed(world: World) -> None:
    """A result stored and told, then deleted for good."""
    world.records.hand_delete_version(RESULT_KEY, store(world.records, GATE))


def taken_note(world: World) -> None:
    world.records.put_locked(NOTE, b"the first", retain_until(NOW))


def system_exit(argv: list[str]) -> int:
    raise SystemExit(2)  # how the frozen code's argument parser ends


def writes_nothing(argv: list[str]) -> int:
    return 0


@pytest.mark.parametrize("setup, record, kind, words", [
    (no_pointer, fake_record(TEXT), ModelError, "no latest.json in"),
    (other_code, fake_record(TEXT), ModelError, "built by other model code"),
    (bad_table, fake_record(TEXT), ModelError, "observations: "),
    (short_table, fake_record(TEXT), ModelError, "bytes, the manifest says"),
    (no_archive, fake_record(TEXT), ModelError, "the manifest has no archive"),
    (two_versions, fake_record(GATE), StoredResultError, "has 2 versions and 0 delete markers"),
    (hand_upload, fake_record(GATE), StoredResultError, "has no note, model-build-id, commit in its metadata"),
    (unheld_note, fake_record(GATE), StoredResultError, "which is no key under record-v1/nights/ that the bucket"),
    (removed, fake_record(GATE, result=GATE), StoredResultError, "the key now holds none: it was removed"),
    (None, fake_record(TEXT, code=2), RecordError, "returned 2, not 0 or 1"),
    (None, system_exit, RecordError, "SystemExit(2)"),
    (None, writes_nothing, RecordError, "wrote no record-v1/progress.json"),
    (None, fake_record(TEXT, code=1), RecordError, "returned 1, which answers a stored result, and none was"),
    (taken_note, fake_record(TEXT), ConditionFailed, NOTE),
], ids=["no latest.json", "other model code", "table hash", "table one byte short", "no archive facts",
        "two versions of the result", "a result without the labels", "a note label the bucket does not hold",
        "a result removed after the gate", "exit 2", "SystemExit", "no progress.json", "exit 1 with nothing copied in",
        "note key taken"])
def test_each_failure_pings_fail_with_its_reason(world, setup, record, kind, words):
    if setup is not None:
        setup(world)
    results = list(world.records.history.get(RESULT_KEY, []))
    with pytest.raises(kind) as info:
        world.night(record)
    assert words in str(info.value)
    failed_with(world, info.value)
    assert world.mails == []
    if setup is not taken_note:  # every other failure comes before tonight's note
        assert NOTE not in world.records.history
    assert world.records.history.get(RESULT_KEY, []) == results  # no result stored, none changed


def test_no_healthcheck_url_means_empty_ping_urls(world):
    world.cfg = dataclasses.replace(world.cfg, healthcheck_url="")
    summary = world.night(fake_record(TEXT))
    assert world.pings == [("", ""), ("", json.dumps(summary))]
    with pytest.raises(DrillError) as info:
        world.night(fake_record(TEXT), mode="drill")
    assert world.pings[2:] == [("", ""), ("", f"DrillError: {info.value}")]


def no_passes(text: bytes) -> bytes:
    """`text` with each sign's lift.passes taken out, in the frozen code's form."""
    doc = json.loads(text)
    for sign in doc["signs"].values():
        del sign["lift"]["passes"]
    return (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode()


# What a failure's reason must never hold: the text's counters and the lift's fields, as the text holds them, and the
# made-up figures result_text gives S1 and the row. "lift" is screened as the quoted key: the gate email's refusal
# names the field lift.passes (src/recorder/notes.py, _passes), a name and no figure.
SCREENED = ("row_cancelled", "cancelled_with", "flights_with", '"lift"', "61.5")
FIGURES = re.compile(r"(?<![A-Za-z0-9])(?:217|31|802|160|11344)(?![A-Za-z0-9])")  # the row's count, S1's lift
CUT_SHORT = (b'{"row_cancelled": 217, "days": 61.5, "signs": {"S1": {"lift": {"cancelled_with": 31, '
             b'"flights_with": 802, "cancelled_without": 160, "flights_without": 11344,')  # not JSON: cut short


@pytest.mark.parametrize("case", ["a progress.json that is not JSON", "a result that is not tonight's progress",
                                  "a stored result whose signs lack passes"])
def test_no_failure_reason_carries_the_records_text(world, case):
    if case == "a progress.json that is not JSON":
        texts = [CUT_SHORT]
        record, kind = fake_record(CUT_SHORT), RecordError
    elif case == "a result that is not tonight's progress":
        texts = [GATE, LATER]
        record, kind = fake_record(GATE, result=LATER), RecordError
    else:
        stored = no_passes(GATE)
        texts = [stored]
        store(world.records, stored, told=False)
        record, kind = fake_record(stored), ValueError
    for text in texts:  # the screen looks for what the texts hold
        assert all(word.encode() in text for word in SCREENED)
        assert sorted(set(FIGURES.findall(text.decode()))) == ["11344", "160", "217", "31", "802"]
    with pytest.raises(kind) as info:
        world.night(record)
    failed_with(world, info.value)
    reason = world.pings[-1][1]
    assert [word for word in SCREENED if word in reason] == []
    assert FIGURES.findall(reason) == [] and not BARE_217.search(reason)


# --- the work folder, the machine's zone, the extensions and the clock ---------------------------------------------

def leftovers(work: Path) -> None:
    """What a night killed mid-run leaves in a reused /tmp: another text's result, a progress, tables and a stray."""
    for rel, body in {f"out/{TAG}/result.json": GATE, f"out/{TAG}/progress.json": TEXT,
                      "model/flights.parquet": b"PAR1 last night", "model/receipts.parquet": b"PAR1 stray",
                      "stray.txt": b"x"}.items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_bytes(body)


def test_a_warm_start_leaves_nothing_from_last_night(world, tmp_path, monkeypatch):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    before = Path.cwd()
    leftovers(world.work)
    summary = world.night(main)
    assert (summary["exit_code"], summary["action"], summary["result"]) == (0, "recorded", "none")
    assert RESULT_KEY not in world.records.history
    assert not world.work.exists()  # emptied first, and removed after a good night
    assert Path.cwd() == before

    seen = []

    def broken(argv: list[str]) -> int:
        seen.append((Path.cwd(), sorted(p.relative_to(world.work).as_posix() for p in world.work.rglob("*"))))
        raise ValueError("the frozen code stopped")

    leftovers(world.work)
    with pytest.raises(ValueError, match="the frozen code stopped"):
        world.night(broken, clock=days(1))
    assert seen == [(world.work.resolve(), ["model", *(f"model/{table}.parquet" for table in THREE)])]
    assert Path.cwd() == before


def test_the_night_reads_utc_on_an_israeli_machine(world, israeli_machine):  # noqa: F811
    world.night(main)
    [version] = world.records.history[NOTE]
    assert json.loads(version.body)["ran_at"] == "2026-12-17T02:20:31Z"
    assert version.lock == TEN_YEARS
    world.night(main, mode="dry_run")
    assert DRY_RUN in world.records.history


def test_an_installed_extension_fails_the_night(world):
    calls = []
    with pytest.raises(ExtensionError) as info:
        world.night(fake_record(TEXT, calls=calls), extensions=lambda: ["httpfs"])
    assert "httpfs" in str(info.value)
    assert calls == [] and world.models.ops == [] and world.records.ops == []
    failed_with(world, info.value)


def test_the_clock_must_be_utc(world):
    for moment in (NOW.replace(tzinfo=None), NOW.astimezone(timezone(timedelta(hours=2)))):
        with pytest.raises(ValueError, match="not a timezone-aware UTC time"):
            world.night(fake_record(TEXT), clock=lambda: moment)
    assert world.models.ops == [] and world.records.ops == []


def test_a_missing_tzdata_is_none_and_not_a_failure(world, monkeypatch):
    real = importlib.metadata.version

    def version(name: str) -> str:
        if name == "tzdata":
            raise importlib.metadata.PackageNotFoundError(name)
        return real(name)

    monkeypatch.setattr(importlib.metadata, "version", version)
    summary = world.night(fake_record(TEXT))
    assert summary["tzdata"] is None
    assert note_doc(world.records)["code"]["tzdata"] is None


# --- what src/recorder/ may import, and do -------------------------------------------------------------------------

def test_the_frozen_call_is_the_real_main():
    assert inspect.signature(run).parameters["record"].default is timeline.record.main


ALLOWED = {"boto3", "botocore", "duckdb", "nightly", "publisher", "recorder", "timeline", "model"}  # and the stdlib
BANNED = ("collector", "urllib", "http", "requests", "timeline.load", "timeline.counting", "timeline.rates")
RECORD_NAMES = ("main", "TAG")  # all src/recorder/ may use of timeline.record
MODEL_NAMES = ("model.stage", "model.stage.fingerprint")  # all it may use of model
WALKED = sorted(RECORDER.glob("*.py"))


def frozen_use(name: str) -> bool:
    """Whether a dotted name, imported or reached as an attribute, uses a frozen module beyond what src/recorder/ may:
    of timeline.record (or a name `record`) only main and TAG, of model only model.stage.fingerprint, and nothing of
    timeline.load, counting or rates."""
    for module in ("timeline.record", "record"):
        if name.startswith(module + "."):
            return name.split(".")[module.count(".") + 1] not in RECORD_NAMES
    if name == "model" or name.startswith("model."):
        return name not in MODEL_NAMES
    return any(name == module or name.startswith(module + ".")
               for module in ("timeline.load", "timeline.counting", "timeline.rates", "counting", "rates"))


def chains(tree: ast.AST) -> list[str]:
    """Each attribute chain on a name, as dotted text: `timeline.record.main` gives timeline.record and
    timeline.record.main."""
    found = []
    for node in ast.walk(tree):
        parts, value = [], node
        while isinstance(value, ast.Attribute):
            parts.append(value.attr)
            value = value.value
        if parts and isinstance(value, ast.Name):
            found.append(".".join([value.id, *reversed(parts)]))
    return found


ALIAS_FREE = ("timeline", "model")  # an import of these, or of a module under them, never takes an `as` name
DYNAMIC = ("getattr", "import_module", "__import__")  # a lookup by text, which no walk of the names can read


def aliased(tree: ast.AST) -> list[str]:
    """Each import of timeline, model or a module under them that carries an `as` name: the frozen modules' names
    are read off the source, and an alias would hide them (`import timeline.record as tr; tr.COUNTING_START`)."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names if alias.asname and alias.name.split(".")[0] in ALIAS_FREE]
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in ALIAS_FREE:
            found += [f"{node.module}.{alias.name}" for alias in node.names if alias.asname]
    return found


def dynamic(tree: ast.AST) -> list[str]:
    """Each call of getattr, importlib.import_module or __import__, by its name or as an attribute."""
    return [ast.unparse(node) for node in ast.walk(tree) if isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Name) and node.func.id in DYNAMIC)
        or (isinstance(node.func, ast.Attribute) and node.func.attr in DYNAMIC))]


def misdeeds(path: Path, source: str | None = None) -> list[str]:
    """Each import src/recorder/ may not make, each use of a frozen module beyond its two names, each import of
    timeline or model under another name, each lookup by text, and, by the publisher's guard, each setattr call and
    each assignment to an attribute of any name but self."""
    text = source if source is not None else path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    bad = [found for found in publisher_misdeeds(path, text) if not found.startswith("imports ")]
    bad += [f"imports {name}" for name in imported(path, text)
            if name.split(".")[0] not in ALLOWED | sys.stdlib_module_names
            or any(name == banned or name.startswith(banned + ".") for banned in BANNED) or frozen_use(name)]
    bad += [f"uses {chain}" for chain in chains(tree) if frozen_use(chain)]
    bad += [f"imports {name} under another name" for name in aliased(tree)]
    bad += [f"looks up by text: {call}" for call in dynamic(tree)]
    return bad


def test_recorder_imports_and_patches_nothing_it_should_not():
    assert {"__init__.py", "bucket.py", "frozen.py", "handler.py", "notes.py"} <= {path.name for path in WALKED}
    assert {path.name: misdeeds(path) for path in WALKED} == {path.name: [] for path in WALKED}
    handler_source = (RECORDER / "handler.py").read_text(encoding="utf-8")
    assert re.findall(r'boto3\.client\("(\w+)"', handler_source) == ["s3", "sns"]
    for path in WALKED:  # it never names the source's hosts: data.gov.il is the collector's alone
        assert "data.gov.il" not in path.read_text(encoding="utf-8")
        assert "iaa.gov.il" not in path.read_text(encoding="utf-8")


@pytest.mark.parametrize("source", [
    "from timeline.record import run", "record.COUNTING_START", "timeline.record.write(...)",
    "from timeline import counting", "from model import build", "import urllib.request", "import collector",
    'setattr(record, "TAG", "x")', 'record.TAG = "x"', "import timeline.load", "from timeline.rates import x",
    "import model.build", "model.stage.MARKER", "from model.stage import MARKER", "import requests",
    "import http.client", "import yaml",
    # an alias or a lookup by text hides the name the walk reads
    "import timeline.record as tr\ntr.COUNTING_START", "from timeline import record as tr\ntr.run()",
    'getattr(timeline.record, "COUNTING_START")', 'importlib.import_module("timeline.counting")',
    "from timeline.record import main as run_it", "import model.stage as stage", "import timeline as t",
    '__import__("timeline.counting")', 'from importlib import import_module\nimport_module("timeline.rates")',
])
def test_the_guard_refuses_what_recorder_may_not_do(source):
    assert misdeeds(RECORDER / "x.py", source) != []


@pytest.mark.parametrize("source", [
    "from timeline.record import TAG, main", "import timeline.record", "timeline.record.main([])",
    "from model.stage import fingerprint", "from publisher import source", "record.TAG", "records.put_new(k, b)",
    "import boto3", "from nightly.handler import ping", "from . import notes", "import json", "self.name = name",
    "import datetime as dt", "from publisher import source as reader",  # an alias outside timeline and model
])
def test_the_guard_allows_the_rest(source):
    assert misdeeds(RECORDER / "x.py", source) == []
