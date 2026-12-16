"""What the nightly record keeps and what it tells the owner (docs/nightly-record.md, section 4, the keys, "The
night's note" and the archive facts; section 5, the marker and "What the email asks"; section 6, "How" and "Once";
section 9, the drill's email).

- The keys. Under the record's version, read from the frozen code's TAG: `record-v1/nights/<UTC time>.json`, a
  night's note, and `record-v1/result.json`, the first result. Beside them, the markers that an email was accepted:
  `state/told-gate.json`, and `state/told-differs-<12 hex>.json` for each differing text.
- The night's note: the frozen code's text byte for byte with its SHA-256, its exit code, and what the text was
  computed from: the model (build id, fingerprint, each table's SHA-256, the archive's facts, not its bucket's name)
  and the code (the commit, this package's fingerprint, each frozen timeline file's SHA-256, the DuckDB, Python and
  tzdata versions). A dry run's file is the same object with mode "dry_run".
- The emails: the gate's, a later run that differs, and the drill's. None carries a count or a lift: those are read
  from the stored file, inside the account.

Of the frozen code this module reads TAG and the bytes of its four timeline files, never a function. The text the
frozen code writes is read here as JSON: its gate_at and each sign's lift.passes, as written. Every time this module
writes is timezone-aware UTC, through publisher.notes.utc_z, which refuses any other.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import platform
from datetime import datetime
from pathlib import Path

import duckdb

import timeline
from publisher.notes import KEY_TIME, utc_z
from publisher.site import code_fingerprint
from publisher.source import TABLES, ModelError
from timeline.record import TAG

FORMAT = 1  # of the note, a dry run's file and a marker; a later format adds fields
NIGHTS = f"{TAG}/nights/"  # one note a night, written once and locked
RESULT_KEY = f"{TAG}/result.json"  # the first result, the frozen code's file byte for byte, written once and locked
GATE_MARKER = "state/told-gate.json"  # the gate's email was accepted
SHORT = 12  # the hex characters of a text's SHA-256 that its marker and its email name
MODES = ("night", "dry_run")
SIGNS = ("S1", "S2", "S3", "S4")  # the frozen code's signs in its order, read from its text; a test holds them equal
NOT_REACHED = "not reached"


def _dumps(doc: dict) -> bytes:
    return json.dumps(doc, sort_keys=True, indent=2).encode()


# --- the keys ------------------------------------------------------------------------------------------------------

def note_key(ran_at: datetime) -> str:
    """"record-v1/nights/20261217T022031Z.json": the night's time in UTC, to the second. ValueError unless `ran_at`
    is timezone-aware UTC."""
    utc_z(ran_at)
    return NIGHTS + f"{ran_at.strftime(KEY_TIME)}.json"


def _short(text: bytes) -> str:
    return hashlib.sha256(text).hexdigest()[:SHORT]


def differs_marker(progress: bytes) -> str:
    """"state/told-differs-<12 hex>.json", named by the start of the differing text's SHA-256: the same text emails
    once, and another text emails again."""
    return f"state/told-differs-{_short(progress)}.json"


# --- the code ------------------------------------------------------------------------------------------------------

FROZEN_FILES = ("load.py", "counting.py", "rates.py", "record.py")  # the timeline files the tag freezes
# Each one's SHA-256, its bytes read from the timeline package this function imports
FROZEN_SHA256: dict[str, str] = {
    f"src/timeline/{name}": hashlib.sha256((Path(timeline.__file__).parent / name).read_bytes()).hexdigest()
    for name in FROZEN_FILES}
RECORDER_SHA256 = code_fingerprint([Path(__file__).parent])  # this package's files


def tzdata_version() -> str | None:
    """The tzdata package's version; None when it is not installed, and the zone data comes from TZPATH alone."""
    try:
        return importlib.metadata.version("tzdata")
    except importlib.metadata.PackageNotFoundError:
        return None


def code_facts(commit: str) -> dict:
    """The code a night ran: the commit the function was deployed from, this package's fingerprint, each frozen
    timeline file's SHA-256, and the DuckDB, Python and tzdata versions."""
    return {"commit": commit, "recorder_sha256": RECORDER_SHA256, "frozen_sha256": dict(FROZEN_SHA256),
            "duckdb": duckdb.__version__, "python": platform.python_version(), "tzdata": tzdata_version()}


# --- the model -----------------------------------------------------------------------------------------------------

ARCHIVE_FIELDS = ("objects", "bytes", "newest_key", "listing_sha256")  # of each listing, receipts/ and raw/
LISTINGS = ("receipts", "raw")


def _field(manifest: dict, *path: str):
    """The manifest's value at `path`; ModelError naming the first part of the path that is missing."""
    value = manifest
    for depth, key in enumerate(path, 1):
        if not isinstance(value, dict) or key not in value:
            raise ModelError(f"the manifest has no {'.'.join(path[:depth])}, which the night's note copies")
        value = value[key]
    return value


def model_facts(manifest: dict) -> dict:
    """What a night's text was computed from, as the manifest gives it: the build id, the model code's fingerprint,
    the SHA-256 of each table read, and for receipts/ and raw/ the archive listing's four facts (the objects, the
    bytes, the newest key and the listing's SHA-256), with which the boards behind the night can be laid out again
    from the archive after the build itself is deleted. The archive bucket's name is not copied. ModelError naming
    the first field missing: a note without the archive's facts cannot be recounted."""
    return {"build_id": _field(manifest, "build_id"),
            "model_fingerprint": _field(manifest, "code", "model_fingerprint"),
            "tables": {table: _field(manifest, "tables", table, "sha256") for table in TABLES},
            "archive": {listing: {field: _field(manifest, "archive", listing, field) for field in ARCHIVE_FIELDS}
                        for listing in LISTINGS}}


# --- the night's note and the markers ------------------------------------------------------------------------------

NOTE_FIELDS = ("format", "mode", "ran_at", "exit_code", "progress", "progress_sha256", "model", "code",
               "stored_result")


def note_body(mode: str, ran_at: datetime, exit_code: int, progress: bytes, model: dict, code: dict,
              stored: tuple[str, str] | None) -> bytes:
    """A night's note, or a dry run's file: exactly NOTE_FIELDS, keys sorted. `progress` is the frozen code's
    progress.json, kept as its text; `model` is model_facts', `code` code_facts'; `stored` the stored result as the
    run found it, (SHA-256, version id), or None. ValueError for a mode other than "night" or "dry_run", for a text
    that is not UTF-8 (naming the byte's position, never the text), and for a time that is not UTC."""
    if mode not in MODES:
        raise ValueError(f"mode {mode!r} is neither a night's nor a dry run's")
    try:
        text = progress.decode("utf-8")  # strict, so the text encodes back to these bytes
    except UnicodeDecodeError as err:
        # The decoder's own message names the byte and its error holds the text: neither is passed on
        raise ValueError(f"the record's text is not UTF-8: {err.reason} at byte position {err.start}") from None
    return _dumps({"format": FORMAT, "mode": mode, "ran_at": utc_z(ran_at), "exit_code": exit_code,
                   "progress": text, "progress_sha256": hashlib.sha256(progress).hexdigest(), "model": model,
                   "code": code, "stored_result": None if stored is None else {
                       "key": RESULT_KEY, "sha256": stored[0], "version_id": stored[1]}})


def marker_body(told_at: datetime, note: str) -> bytes:
    """A marker's bytes: when AWS accepted the email, and the note of the night that sent it."""
    return _dumps({"format": FORMAT, "told_at": utc_z(told_at), "note": note})


# --- the result text, read -----------------------------------------------------------------------------------------

def _doc(result: bytes) -> dict:
    """The frozen code's text as a JSON object; ValueError, naming no part of the text, when it is not one."""
    try:
        doc = json.loads(result)
    except ValueError as err:  # not JSON, or not UTF-8: the decoder's own message can name a byte of the text
        raise ValueError(f"the record's text is not JSON ({type(err).__name__})") from None
    if not isinstance(doc, dict):
        raise ValueError("the record's text is not a JSON object")
    return doc


def gate_of(result: bytes | None) -> str:
    """"not reached" for no text, or a text whose gate_at is null; else its gate_at as the frozen code wrote it.
    ValueError, naming no part of the text, when it has no gate_at that is null or a string."""
    if result is None:
        return NOT_REACHED
    doc = _doc(result)
    gate = doc.get("gate_at")
    if "gate_at" not in doc or not (gate is None or isinstance(gate, str)):
        raise ValueError("the record's text has no gate_at that is null or a time")
    return NOT_REACHED if gate is None else gate


def _passes(doc: dict) -> dict[str, bool]:
    """Each sign's lift.passes as the frozen code wrote it, S1 to S4 in order. ValueError naming the sign, and no
    figure, when one lacks a true or false lift.passes."""
    signs = doc.get("signs")
    passes = {}
    for sign in SIGNS:
        entry = signs.get(sign) if isinstance(signs, dict) else None
        lift = entry.get("lift") if isinstance(entry, dict) else None
        passed = lift.get("passes") if isinstance(lift, dict) else None
        if not isinstance(passed, bool):
            raise ValueError(f"the stored result has no true or false lift.passes for {sign}")
        passes[sign] = passed
    return passes


# --- the emails ----------------------------------------------------------------------------------------------------

GATE_SUBJECT = "Will It Fly?: the record's gate is reached"
DIFFERS_SUBJECT = "Will It Fly?: a later run of the record differs from the stored result"
DRILL_SUBJECT = "Will It Fly?: test email from the nightly record"
FOLLOW_ONS = ("A sign that passed opens two follow-ons: its split on the site, then the re-test's start "
              '(docs/nightly-record.md, "The re-test: left to a named follow-on").')
NONE_PASSED = "No sign passed, so there is no split to show and no re-test to start."


def gate_email(result: bytes, bucket: str, version_id: str, note: str, build_id: str) -> tuple[str, str]:
    """The subject and body of the gate's email: the gate's time, whether each sign passed, where the stored result is
    and the command that reads it, and what waits. `result` is the stored result's text; the email gives no count and
    no lift, which are read from the stored file. `note` is the note of the night that sends it, a later night's when
    an earlier send failed, so the words never say the gate was reached tonight. ValueError when its gate_at is not a
    string, or a sign of S1 to S4 lacks a true or false lift.passes."""
    doc = _doc(result)
    gate_at = doc.get("gate_at")
    if not isinstance(gate_at, str):
        raise ValueError("the stored result names no gate: its gate_at is not a time")
    passes = _passes(doc)
    return GATE_SUBJECT, "\n\n".join([
        f"The nightly record has reached the gate of the sign test. The gate: {gate_at}.",
        " ".join(f"{sign}: {'passed' if passed else 'did not pass'}." for sign, passed in passes.items()),
        f"The first result is stored once, locked, and is never replaced: {RESULT_KEY}, version {version_id}, in the "
        f"bucket {bucket}. To read it:\n"
        f"aws s3api get-object --bucket {bucket} --key {RESULT_KEY} --version-id {version_id} --profile flights-sam "
        f"--region il-central-1 result.json",
        'What waits for you: the result goes on "How this works", either way. '
        + (FOLLOW_ONS if any(passes.values()) else NONE_PASSED),
        f"Sent by the night whose note is {note}, model build {build_id}; the result's own metadata names the night "
        'that stored it. docs/nightly-record.md, "The gate, and how the owner hears".',
    ])


def differs_email(progress: bytes, version_id: str, note: str, build_id: str, commit: str) -> tuple[str, str]:
    """The subject and body of the email about a later run that differs: the stored result stands, where tonight's
    text is, and what waits. It names the start of the text's SHA-256, as its marker does, and no figure."""
    return DIFFERS_SUBJECT, "\n\n".join([
        "Tonight's run of the frozen sign test differs from the first stored result. The stored result stands and is "
        f"not replaced: {RESULT_KEY}, version {version_id}.",
        f'Tonight\'s text is the "progress" field of tonight\'s note, {note}. The stored result is the object above.',
        "What waits for you: find the cause, which is one of two kinds: the stated limits of reading the full model, "
        'or a housekeeping change (docs/flight-lookup.md, "When a later run differs"). Then write the cause beside '
        "the result where it is published.",
        f"This email comes once for each differing text; this one's SHA-256 begins {_short(progress)}. Model build "
        f'{build_id}, commit {commit}. docs/nightly-record.md, "A later run that differs".',
    ])


def drill_email(now: datetime) -> tuple[str, str]:
    """The drill's test email: it proves the address still gets the function's emails, and asks nothing."""
    return (DRILL_SUBJECT,
            f"A drill of the nightly record, {utc_z(now)}. This email only proves that the address still gets the "
            f'function\'s emails: nothing waits for you. docs/nightly-record.md, "Alerts and the summary".')
