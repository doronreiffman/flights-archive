"""AWS Lambda entry point of the nightly record. EventBridge Scheduler calls handler() once a night.

One night (docs/nightly-record.md, "What one night does", steps 1 to 11): ping healthchecks.io's /start and empty the
work folder; check that DuckDB has nothing installed beyond its built-in extensions, and ask the email topic how many
confirmed subscriptions it has; read latest.json once and refuse a model of other model code; fetch the three tables
it names, each checked by size and SHA-256; read the stored first result only when its key holds exactly one version
and no delete marker, the object read is that version and it carries the night's labels, and stop when the key holds
nothing though the gate's marker is there (frozen.read_stored); copy it where the frozen code looks, and call
timeline.record.main unchanged in the work folder; write the night's note, once, locked; when no result was stored
and the frozen code wrote one tonight, store it, once, locked, after the note; email the owner what waits (the gate,
a run that differs), each marked as told only after AWS accepted it; fail the night, its files stored, when the topic
has no confirmed subscription, its count could not be read (taken as zero for the rest of the night), or an email that
was due could not be sent; log one summary line and send it as the success ping.
Anything that raises after the start ping is logged, sent to /fail with its reason (the error's type and message,
never its chain), and raised.

"Differs" is the frozen code's exit code and the gate is the file it wrote: nothing here computes anything about the
test. Of the frozen code this module calls timeline.record.main and model.stage.fingerprint, unchanged, and reads what
they return or write. What main prints goes to the function's log, which is private. No running count is in the
summary, a ping or an email: the summary says only where the gate stands.

Manual events:
  {"drill": true}    fail on purpose before reading anything, to prove the alert, and send one test email
  {"dry_run": true}  read the model and the stored result and run the frozen code as a night does, then write the
                     night's note to dry-run/<UTC time>.json instead (for scripts/record_check.py): no note, no
                     result, no marker and no email, and no failure on a topic with no confirmed subscription;
                     a count that cannot be read still fails it, before anything is read
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import time
import zoneinfo
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import timeline.record
from model.stage import fingerprint
from nightly.bucket import Bucket
from nightly.handler import ExtensionError, Runtime, installed_extensions, ping
from nightly.measure import Sampler, peak_memory_mb
from publisher import source
from publisher.notes import dry_run_key
from recorder import frozen, notes
from recorder.bucket import RecordBucket, retain_until
from recorder.notes import GATE_MARKER, RESULT_KEY

log = logging.getLogger()
log.setLevel(logging.INFO)

WORK_DIR = Path("/tmp/record")  # under /tmp, the one folder a Lambda function can write
MB = 2**20
COMMIT = re.compile(r"[0-9a-f]{40}")  # `git rev-parse HEAD`, as the deploy script passes it
DIGITS = re.compile(r"[0-9]+")  # ASCII only: str.isdigit() and int() take other scripts' digits too
SETTINGS = ("MODEL_BUCKET", "RECORD_BUCKET", "TOPIC_ARN", "COMMIT")
NO_SUBSCRIPTION = "the topic has no confirmed subscription: nothing was sent; the night's files are stored"
UNREAD = "the topic's subscription count could not be read"
EMAILS = {"gate": "the gate's email", "differs": "the differing run's email"}  # each email the night can owe


@dataclass(frozen=True)
class Config:
    model_bucket: str
    record_bucket: str
    topic_arn: str
    commit: str
    healthcheck_url: str = ""
    work_dir: Path = WORK_DIR

    @classmethod
    def from_env(cls, env: dict[str, str]) -> Config:
        """ValueError naming each of MODEL_BUCKET, RECORD_BUCKET, TOPIC_ARN and COMMIT that is missing or blank; when
        the two buckets are one; and when COMMIT is not 40 lower-case hexadecimal characters. HEALTHCHECK_URL is
        optional."""
        values = {key: env.get(key, "").strip() for key in SETTINGS}
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise ValueError(f"missing environment variables: {missing}")
        if values["MODEL_BUCKET"] == values["RECORD_BUCKET"]:
            raise ValueError(f"MODEL_BUCKET and RECORD_BUCKET both name {values['MODEL_BUCKET']}: the record needs a "
                             "bucket of its own, write-once and locked, where the model's builds are deleted")
        if not COMMIT.fullmatch(values["COMMIT"]):
            raise ValueError(f"COMMIT is {values['COMMIT']!r}, not a commit: 40 lower-case hexadecimal characters, "
                             "as git rev-parse HEAD prints them")
        return cls(model_bucket=values["MODEL_BUCKET"], record_bucket=values["RECORD_BUCKET"],
                   topic_arn=values["TOPIC_ARN"], commit=values["COMMIT"],
                   healthcheck_url=env.get("HEALTHCHECK_URL", "").rstrip("/"))


class DrillError(Exception):
    """Raised on purpose by a {"drill": true} event, to prove the alert fires."""


class NotTold(Exception):
    """The night's files are stored, and something that waits for the owner was not sent: the topic has no confirmed
    subscription, its count could not be read, or an email that was due could not be sent (docs/nightly-record.md,
    section 6)."""


def parse_event(event) -> str:
    """"drill" for {"drill": true}, "dry_run" for {"dry_run": true}, each only for an exact true, the drill first;
    "night" for anything else, the schedule's event among them."""
    if isinstance(event, dict) and event.get("drill") is True:
        return "drill"
    if isinstance(event, dict) and event.get("dry_run") is True:
        return "dry_run"
    return "night"


def confirmed(attributes: dict) -> int:
    """The topic's SubscriptionsConfirmed, from GetTopicAttributes' Attributes, which botocore's model gives as a map
    of text to text: a whole number, or its ASCII digits. ValueError for anything else, or none: a truthiness test
    would take the text "0" for a subscription (docs/nightly-record-plan.md, Review Focus 4)."""
    if "SubscriptionsConfirmed" not in attributes:
        raise ValueError("the topic's attributes hold no SubscriptionsConfirmed")
    value = attributes["SubscriptionsConfirmed"]
    if type(value) is int and value >= 0:  # a bool is no count
        return value
    if isinstance(value, str) and DIGITS.fullmatch(value):
        return int(value)
    raise ValueError(f"the topic's SubscriptionsConfirmed is {value!r}, not a count")


@contextmanager
def _timed(seconds: dict[str, float], name: str) -> Iterator[None]:
    """The block's duration added to seconds[name], on the monotonic clock, never the injected one."""
    start = time.monotonic()
    yield
    seconds[name] = seconds.get(name, 0.0) + time.monotonic() - start


def _due(records: RecordBucket, ran: frozen.Ran, stored: frozen.Stored | None, note: str, build_id: str,
         commit: str) -> list[tuple[str, str, tuple[str, str]]]:
    """The emails that wait for the owner tonight, gate first, each with its marker and its subject and body. The gate
    is due when a result is stored and its marker is missing, so a night that failed before sending is made up the
    next night; a differing text when the frozen code answered 1 and that text's marker is missing. Every email's
    words are written here, before any is sent: a fault in them fails the night with nothing sent."""
    due = []
    if stored is not None and records.read_current(GATE_MARKER) is None:
        due.append(("gate", GATE_MARKER, notes.gate_email(stored.body, records.name, stored.version_id, note,
                                                          build_id)))
    if ran.exit_code == 1:
        marker = notes.differs_marker(ran.progress)
        if records.read_current(marker) is None:
            due.append(("differs", marker, notes.differs_email(ran.progress, stored.version_id, note, build_id,
                                                               commit)))
    return due


def _send(records: RecordBucket, mailer: Callable[[str, str], None], count: int, unread: str, now: datetime,
          note: str, due: list[tuple[str, str, tuple[str, str]]]) -> tuple[str, list[str]]:
    """Each due email sent, and its marker written only once the send returned. Returns the summary's word on the
    emails and the reasons the night must fail: none is sent when the count could not be read (`unread`, the error's
    type and message) or the topic has no confirmed subscription; a failed send is logged and kept, and the next is
    tried."""
    if unread:
        return "not sent: the subscription count could not be read", [
            f"{UNREAD}: {unread}; nothing was sent; the night's files are stored"]
    if not count:
        return "not sent: no confirmed subscription", [NO_SUBSCRIPTION]
    sent, failed = [], []
    for name, marker, message in due:
        try:
            mailer(*message)
        except Exception as err:  # noqa: BLE001 - kept, and the night fails once its files are stored and the rest tried
            log.error("record email failed: %s", err)
            failed.append((name, f"{type(err).__name__}: {err}"))
            continue
        records.put_new(marker, notes.marker_body(now, note))
        sent.append(name)
    parts = ([f"sent: {', '.join(sent)}"] if sent else []) + [f"failed: {name}: {why}" for name, why in failed]
    return "; ".join(parts) or "none", [f"{EMAILS[name]} was not sent: {why}" for name, why in failed]


def _summary(action: str, build_id: str, ran: frozen.Ran, result: str, email: str, count: int, *, note: str = "",
             dry_run: str = "") -> dict:
    """The summary's first half: what the night did, and where the gate stands as the result.json in the frozen
    code's folder gives it (the stored result copied in, or the one it wrote tonight). No count: the summary leaves
    AWS in the success ping (docs/nightly-record.md, section 9)."""
    return {"action": action, "model_build_id": build_id, "exit_code": ran.exit_code,
            "gate": notes.gate_of(ran.result), "note": note, "dry_run": dry_run, "result": result, "email": email,
            "subscriptions_confirmed": count}


def _measured(seconds: dict[str, float], started: float, runtime: Runtime, work: Path, tmp_peak: int, own: str,
              code: dict) -> dict:
    """The summary's second half: the night's seconds by step, its limits and peaks, and the code that ran, as the
    night's note gives it."""
    seconds["total"] = time.monotonic() - started
    return {
        "seconds": {name: round(value, 1) for name, value in seconds.items()},
        "seconds_left": round(runtime.seconds_left(), 1),
        "memory_mb": {"peak": round(peak_memory_mb(), 1), "size": runtime.memory_mb},
        "tmp_mb": {"peak": round(tmp_peak / MB, 1), "size": round(shutil.disk_usage(work).total / MB, 1)},
        "model_fingerprint": own, "recorder_sha256": code["recorder_sha256"], "frozen_sha256": code["frozen_sha256"],
        "commit": code["commit"], "duckdb": code["duckdb"], "python": code["python"], "tzdata": code["tzdata"],
        "tzpath": list(zoneinfo.TZPATH),
    }


def run(cfg: Config, models: Bucket, records: RecordBucket, runtime: Runtime, clock: Callable[[], datetime],
        pinger: Callable[[str, str], None], mailer: Callable[[str, str], None], subscriptions: Callable[[], int],
        mode: str = "night", record: Callable[[list[str]], int] = timeline.record.main,
        extensions: Callable[[], list[str]] = installed_extensions) -> dict:
    """One night; returns its summary. `clock` gives tonight's time (timezone-aware UTC, or ValueError), the note's
    key and the lock's start; every duration is read off the monotonic clock. `record` is the frozen code's main,
    passed in only so that a test can run the gate's path on a stand-in."""
    started = time.monotonic()
    url = cfg.healthcheck_url
    pinger(f"{url}/start" if url else "", "")
    try:
        summary, untold = _night(cfg, models, records, runtime, clock, mailer, subscriptions, mode, record,
                                 extensions, started)
        line = json.dumps(summary)
        log.info(line)
        if untold:  # the files are stored: the night goes red with the reason, and the owner hears through the check
            raise NotTold("; ".join(untold))
        pinger(url, line)
        shutil.rmtree(cfg.work_dir, ignore_errors=True)
    except Exception as err:
        # The type and message only: an error's chain can hold the record's text (a JSONDecodeError keeps the whole
        # document), and this reason leaves AWS in the /fail ping.
        log.error("nightly record failed: %s: %s", type(err).__name__, err)
        pinger(f"{url}/fail" if url else "", f"{type(err).__name__}: {err}")
        raise
    return summary


def _night(cfg: Config, models: Bucket, records: RecordBucket, runtime: Runtime, clock: Callable[[], datetime],
           mailer: Callable[[str, str], None], subscriptions: Callable[[], int], mode: str,
           record: Callable[[list[str]], int], extensions: Callable[[], list[str]],
           started: float) -> tuple[dict, list[str]]:
    if mode == "drill":
        try:
            mailer(*notes.drill_email(clock()))
            told = "test email sent"
        except Exception as err:  # noqa: BLE001 - the drill's own reason says the email failed
            log.error("test email failed: %s", err)
            told = f"test email not sent: {type(err).__name__}: {err}"
        raise DrillError(f"alert drill of the nightly record: nothing was read or written; {told}")
    # A reused Lambda environment keeps /tmp, even after a failure: last night's result.json in the out folder would
    # be judged by the frozen code as the stored result (docs/nightly-record-plan.md, Review Focus 1).
    work = cfg.work_dir
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    found = extensions()
    if found:
        raise ExtensionError(f"DuckDB lists extensions installed that are not built in: {', '.join(found)}")
    now = clock()
    if now.utcoffset() != timedelta(0):
        raise ValueError(f"the clock gave {now!r}, not a timezone-aware UTC time")
    try:
        count, unread = subscriptions(), ""
    except Exception as err:  # noqa: BLE001 - taken as zero: the files are stored first, then the night fails (call 9)
        if mode == "dry_run":  # the deploy's first run in AWS: a count it cannot read is the deploy's to fix
            raise
        log.error("record subscription count failed: %s: %s", type(err).__name__, err)
        count, unread = 0, f"{type(err).__name__}: {err}"  # the type and message only, never the chain

    seconds: dict[str, float] = {}
    own = fingerprint()
    with _timed(seconds, "read"):
        manifest = source.read_pointer(models)  # once: a pointer that moves later tonight changes nothing
        source.check_code(manifest, own)
        model = notes.model_facts(manifest)
        source.fetch_tables(models, manifest, work / "model")
        stored = frozen.read_stored(records)
    build_id = model["build_id"]

    with _timed(seconds, "record"):
        with Sampler(lambda: shutil.disk_usage(work).used) as disk:
            ran = frozen.call(record, work / "model", work / "out", work, stored.body if stored else None)
    if ran.exit_code == 1 and stored is None:  # the frozen code answers 1 only beside a result it was given
        raise frozen.RecordError("timeline.record returned 1, which answers a stored result, and none was copied in; "
                                 "nothing is stored")
    code = notes.code_facts(cfg.commit)
    as_found = None if stored is None else (stored.sha256, stored.version_id)
    result = "none" if stored is None else "stored"

    if mode == "dry_run":  # steps 1 to 6 of a night, and its note as a file of its own: nothing else is stored or sent
        dry_run = dry_run_key(now)
        records.put_new(dry_run, notes.note_body("dry_run", now, ran.exit_code, ran.progress, model, code, as_found))
        summary = _summary("dry_run", build_id, ran, result, "none", count, dry_run=dry_run)
        return summary | _measured(seconds, started, runtime, work, disk.peak, own, code), []

    with _timed(seconds, "store"):
        until = retain_until(now)
        note = notes.note_key(now)
        body = notes.note_body("night", now, ran.exit_code, ran.progress, model, code, as_found)
        # The note first, so the result never names a note that is missing
        records.put_locked(note, body, until)
        if stored is None and ran.wrote_result:  # the gate, reached tonight: the first result, stored once
            version = records.put_locked(RESULT_KEY, ran.result, until,
                                         {"note": note, "model-build-id": build_id, "commit": cfg.commit})
            stored, result = frozen.Stored(ran.result, version), "stored tonight"
        due = _due(records, ran, stored, note, build_id, cfg.commit)
        email, untold = _send(records, mailer, count, unread, now, note, due)

    # A run that differs is a good night: its note holds the text, and its email carries the news (section 5)
    summary = _summary("differs" if ran.exit_code == 1 else "recorded", build_id, ran, result, email, count, note=note)
    return summary | _measured(seconds, started, runtime, work, disk.peak, own, code), untold


def handler(event, context):  # pragma: no cover - thin AWS wiring, covered by run(), parse_event() and confirmed()
    import boto3

    from nightly.bucket import S3Bucket
    from recorder.bucket import S3RecordBucket

    cfg = Config.from_env(dict(os.environ))
    s3 = boto3.client("s3")
    sns = boto3.client("sns")

    def mailer(subject: str, body: str) -> None:
        sns.publish(TopicArn=cfg.topic_arn, Subject=subject, Message=body)

    def subscriptions() -> int:
        return confirmed(sns.get_topic_attributes(TopicArn=cfg.topic_arn)["Attributes"])

    runtime = Runtime(context.aws_request_id, int(context.memory_limit_in_mb),
                      lambda: context.get_remaining_time_in_millis() / 1000)
    return run(cfg, S3Bucket(s3, cfg.model_bucket), S3RecordBucket(s3, cfg.record_bucket), runtime,
               clock=lambda: datetime.now(timezone.utc), pinger=ping, mailer=mailer, subscriptions=subscriptions,
               mode=parse_event(event))
