"""The stored first result and the frozen call (docs/nightly-record.md, section 3, "Copy, then run" and "What the
function reads afterwards"; section 4, "So the function checks"; "The frozen record").

- The stored result is read only when it is unambiguous: the versions at exactly `record-v1/result.json` are listed,
  and only one version with no delete marker is read. The current object is then read, and the version id S3 returns
  with it must be the listed one, so a write between the listing and the read is caught too. Anything else stops the
  night before the frozen code runs. Their order is never read, only how many there are.
- Two checks added after the build (design, section 4, "Two checks added after the build"). No version and no
  delete marker, but a version of the gate's marker listed: the gate's email was sent only once a result was stored,
  so the result was removed (a version deleted for good, as the console's delete does), and the night stops. The
  marker is listed, not read: a hand's plain delete puts a delete marker on top, which hides it from a read of the
  current object. One version: it must carry the three labels the night stores it with, each a non-empty text, and
  its note must be a key under `record-v1/nights/` that the bucket holds a version of; else a hand put it there, or its
  note was deleted for good, and the night stops.
- The call: the stored result, if any, copied to `<out>/record-v1/result.json`, where the frozen code looks for it;
  then `timeline.record.main` called unchanged, with `--model` and `--out` and nothing else, in the work folder; then
  its exit code and the files it wrote read back.

"Differs" is the frozen code's exit code, and the gate is the file it wrote: nothing here computes anything about the
test. Of the frozen code this module reads TAG; `main` is passed in. What `main` prints is left alone: it goes to the
function's log, which is private. No message raised here holds any byte of `progress.json` or `result.json`: a
failure's reason leaves AWS in the `/fail` ping, and the text holds the record's counts.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from recorder.bucket import Current, RecordBucket
from recorder.notes import GATE_MARKER, NIGHTS, RESULT_KEY
from timeline.record import TAG

PROGRESS = "progress.json"  # written by the frozen code on every run
RESULT = "result.json"  # the first result: written by the frozen code once, when the gate is reached
LABELS = ("note", "model-build-id", "commit")  # the metadata the night stores the result with (handler.py)


class StoredResultError(Exception):
    """The stored result's key holds other than one version with no delete marker, or the object read is not it, or
    it lacks the night's labels; or the key holds nothing after the gate's email was sent."""


class RecordError(Exception):
    """The frozen call ended in neither of its two answers, or left files that cannot be taken as they are."""


@dataclass(frozen=True)
class Stored:
    """The stored first result: its bytes, and the version id they were read with."""
    body: bytes
    version_id: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.body).hexdigest()


@dataclass(frozen=True)
class Ran:
    """One call of the frozen code: its exit code, the progress.json it wrote, the result.json in its folder afterwards
    (None when there is none), and whether that is one it wrote tonight: there now, and not copied in."""
    exit_code: int
    progress: bytes
    result: bytes | None
    wrote_result: bool


def _count(n: int, thing: str) -> str:
    return f"{n} {thing}" + ("" if n == 1 else "s")


def _check_labels(records: RecordBucket, current: Current) -> None:
    """StoredResultError unless the result read carries the night's labels, each a non-empty text, and its note is a
    key under the nights that the bucket holds a version of (listed at its exact key: a delete marker on top of a note
    leaves its version there). The message names the labels missing, or the note; never a byte of the result."""
    metadata = current.metadata
    missing = [label for label in LABELS if not (isinstance(metadata.get(label), str) and metadata[label])]
    if missing:
        raise StoredResultError(
            f"{RESULT_KEY} version {current.version_id} has no {', '.join(missing)} in its metadata, where the night "
            f"stores its result with {', '.join(LABELS[:-1])} and {LABELS[-1]}, each a non-empty text: something "
            "other than the night put this version there; the night stops before the frozen code runs")
    note = metadata["note"]
    if not (note.startswith(NIGHTS) and records.versions(note).versions):
        raise StoredResultError(
            f"{RESULT_KEY} version {current.version_id} names the note {note!r}, which is no key under {NIGHTS} that "
            "the bucket holds: either something other than the night put this version there, or its note was deleted "
            "for good; the night stops before the frozen code runs")


def read_stored(records: RecordBucket) -> Stored | None:
    """The stored first result, or None when its key has no version and no delete marker and the gate's marker has no
    version either. StoredResultError, before any read of the key, when it holds more than one version or any delete
    marker, or holds nothing while a version of the gate's marker is listed; and when the current object is missing,
    is not the one version listed, or lacks the night's labels."""
    listed = records.versions(RESULT_KEY)
    found = (len(listed.versions), len(listed.delete_markers))
    if found == (0, 0):
        # The marker is written only once the gate's email was accepted, and that email is sent only once a result is
        # stored: a marker with no result follows a removal. Its versions are listed, delete markers ignored, as for
        # the note: a hand's plain delete hides it from a read of the current object, and the night's emails' read of
        # it (handler._due) only sends one more email, where here an absent marker would store a new "first" result
        if records.versions(GATE_MARKER).versions:
            raise StoredResultError(
                f"{RESULT_KEY} has no version and no delete marker, but a version of {GATE_MARKER} is listed: unless "
                "the marker was put there by hand, the gate's email was accepted, so a result was stored, and the key "
                "now holds none: it was removed; the night stops before the frozen code runs")
        return None
    if found != (1, 0):
        raise StoredResultError(
            f"{RESULT_KEY} has {_count(found[0], 'version')} and {_count(found[1], 'delete marker')}, where a stored "
            "result is one version and no delete marker: something other than the night wrote or deleted at the key; "
            "the night stops before the frozen code runs")
    current = records.read_current(RESULT_KEY)
    if current is None:
        raise StoredResultError(f"{RESULT_KEY} has no current object, though its one version {listed.versions[0]} "
                                "was listed: it was deleted between the listing and the read")
    body, version_id, _ = current
    if version_id != listed.versions[0]:
        raise StoredResultError(f"{RESULT_KEY}'s current object is version {version_id}, not the listed "
                                f"{listed.versions[0]}: it was written between the listing and the read")
    _check_labels(records, current)
    return Stored(body, version_id)


def _current_folder(work: Path) -> str:
    """The current folder, to go back to after the call; the work folder's parent when the current folder no longer
    exists, as in publisher.handler: a process that outlived a killed night still sits in a folder since removed."""
    try:
        return os.getcwd()
    except FileNotFoundError:
        return str(work.parent)


def _shown(code: object) -> str:
    """What a message says of a return value: its repr when it is a number or None, else only its type."""
    return repr(code) if code is None or isinstance(code, int) else f"a {type(code).__name__}"


def call(record_main: Callable[[list[str]], int], model_dir: Path, out_dir: Path, work: Path,
         stored: bytes | None) -> Ran:
    """`record_main` (timeline.record.main) called on `model_dir` and `out_dir` in `work`, with `stored`, when given,
    copied first to where it looks for the stored result; its exit code and files read back. RecordError when it
    raises SystemExit, returns other than 0 or 1, leaves no progress.json or one that is not UTF-8 JSON, or writes a
    result.json tonight that is not the same bytes as its progress.json."""
    # Absolute first: with `work` the current folder, a relative folder would name another place
    model_dir, out_dir, work = model_dir.resolve(), out_dir.resolve(), work.resolve()
    folder = out_dir / TAG
    if stored is not None:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / RESULT).write_bytes(stored)
    here = _current_folder(work)
    os.chdir(work)  # the frozen loader opens DuckDB with its defaults, and a Lambda's code folder is read-only
    try:
        code = record_main(["--model", str(model_dir), "--out", str(out_dir)])
    except SystemExit as stop:  # how its argument parser ends; caught so that the night still pings /fail
        raise RecordError(f"timeline.record ended with SystemExit({stop.code!r})") from stop
    finally:
        os.chdir(here)
    if type(code) is not int or code not in (0, 1):  # a bool is no exit code
        raise RecordError(f"timeline.record returned {_shown(code)}, not 0 or 1")
    try:
        progress = (folder / PROGRESS).read_bytes()
    except FileNotFoundError:
        raise RecordError(f"timeline.record returned {code} and wrote no {TAG}/{PROGRESS}") from None
    try:
        json.loads(progress.decode("utf-8"))
    except ValueError as err:  # its message and its chain could quote the text: only its type is named
        raise RecordError(f"{TAG}/{PROGRESS} is not UTF-8 JSON ({type(err).__name__})") from None
    try:
        result = (folder / RESULT).read_bytes()
    except FileNotFoundError:
        result = None
    wrote = stored is None and result is not None  # the gate was reached tonight
    if wrote and result != progress:
        raise RecordError(f"timeline.record wrote a {TAG}/{RESULT} that is not the same bytes as its {PROGRESS}; "
                          "nothing is stored as a result")
    return Ran(code, progress, result, wrote)
