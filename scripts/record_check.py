"""The proof of the nightly record: the text and exit code a dry run of the function got from timeline.record against
a run on this machine of the same frozen code on the same model (docs/nightly-record.md, "Deploy and prove", steps 5
and 6; "The Mac's role"). Same code, same model, the same stored result; what could still differ is the machine.

It reads the newest dry run's file under dry-run/ in the record bucket, read-only, and refuses unless this checkout's
three fingerprints are the ones the function ran: the recorder package's (recorder.notes.RECORDER_SHA256), each of the
four frozen timeline files' SHA-256 (recorder.notes.FROZEN_SHA256) and the model code's (model.stage.fingerprint()),
naming each that differs and the commit to check out. It reads the manifest of the model build the dry run read,
models/<build id>/manifest.json, not latest.json, which may have moved since, and downloads the three tables
timeline.record reads, refusing any whose bytes or SHA-256 differ from the manifest's. When the dry run found a stored
first result, it reads record-v1/result.json again and refuses unless its SHA-256 is the one the dry run found. Then it
runs timeline.record.main unchanged through recorder.frozen.call, as the function runs it: the stored result, if any,
placed first where the frozen code reads it. It compares the text the frozen code wrote with the dry run's, byte for
byte, and its exit code with the dry run's.

It never prints the text. The frozen code prints the row's count on every run, and both texts when a stored result
differs, and this script's output goes into a public document: both streams of the call go to record.log in the work
folder. This script prints the keys and buckets it read, the commit, the fingerprints, each side's Python and tzdata
versions and this machine's zone path, the stored result's version id and SHA-256 (or none), each text's SHA-256 and
each exit code. The versions inform and never change the exit code: the text's comparison is the judge. Run from the
repository root:

    PYTHONPATH=src .venv/bin/python scripts/record_check.py --record-bucket <RecordBucketName> \
        --model-bucket <ModelBucketName> --work DIR

--record-bucket and --model-bucket are the record stack's RecordBucketName and the model stack's ModelBucketName
outputs, both read as profile flights-sam, which must be arn:aws:iam::137953273942:user/doron-admin (the function's
role may write dry-run/ but not read it; this script reads the dry runs under the owner's own login). Nothing is
written to either bucket. --work is a new or empty folder, checked before any AWS call: the tables go to model/, the
frozen code's files to mac/, what it printed to record.log. Exit 0 when identical; 1 on any difference, or on an
unexpected error, with its traceback; 2 when it refuses to compare, or on a usage error (argparse's).
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import platform
import sys
import zoneinfo
from collections.abc import Callable
from pathlib import Path

import timeline.record
from model.stage import fingerprint
from nightly.bucket import Bucket
from publisher.source import ModelError, fetch_tables
from recorder.frozen import call
from recorder.notes import FROZEN_SHA256, RECORDER_SHA256, RESULT_KEY, tzdata_version

# scripts/nightly_check.py holds the identity check, and scripts/publish_check.py the work folder's check and the read
# of the newest dry run. They are imported from there, the script's own folder put on the path, so that one check of
# who is reading guards the three proofs, and the two dry runs' files are found by one rule.
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.append(str(SCRIPTS))
from nightly_check import Refused, open_bucket  # noqa: E402
from publish_check import check_work, newest_dry_run  # noqa: E402

IDENTICAL = "identical: the record's text, byte for byte, and its exit code"
CHANGED = "it changed after the dry run, so this machine cannot place what the function placed; nothing was run"


def _sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _tzdata(version: str | None) -> str:
    """A tzdata version as printed: None is the package not installed (recorder.notes.tzdata_version)."""
    return "not installed" if version is None else version


def version_lines(doc: dict) -> list[str]:
    """The lines on each side's Python and zone data, and on the stored result. The function's side is its dry run's
    note: its Python and tzdata versions (the note holds no zone path; the dry run's summary does, as tzpath). This
    machine's side is its own, with zoneinfo.TZPATH: zoneinfo opens a zone's file from those folders first and reads
    the tzdata package only for a zone none of them holds, so the package's version alone could mislead."""
    ran, found = doc["code"], doc["stored_result"]
    return [
        f"python: lambda {ran['python']}, mac {platform.python_version()}",
        f"tzdata: lambda {_tzdata(ran['tzdata'])}, mac {_tzdata(tzdata_version())}",
        f"zone path: mac {json.dumps(list(zoneinfo.TZPATH))}, read before the tzdata package; the dry run's note holds "
        "none (its summary's tzpath does)",
        "stored result: none" if found is None else
        f"stored result: version {found['version_id']}, SHA-256 {found['sha256']}, placed on both sides before the run",
    ]


def check_code(doc: dict, own_model: str) -> None:
    """Refused, naming each fingerprint that differs and the commit to check out, unless this checkout's recorder
    package, its four frozen timeline files and its model code (`own_model`, model.stage.fingerprint()) are the ones
    the dry run ran."""
    code = doc["code"]
    differ = []
    if RECORDER_SHA256 != code["recorder_sha256"]:
        differ.append(f"recorder SHA-256: this checkout's is {RECORDER_SHA256}, the dry run's "
                      f"{code['recorder_sha256']}")
    for path, ours in FROZEN_SHA256.items():
        theirs = code["frozen_sha256"].get(path)
        if ours != theirs:
            differ.append(f"frozen file {path} SHA-256: this checkout's is {ours}, the dry run's {theirs}")
    if own_model != doc["model"]["model_fingerprint"]:
        differ.append(f"model fingerprint: this checkout's is {own_model}, the dry run's "
                      f"{doc['model']['model_fingerprint']}")
    if differ:
        raise Refused("; ".join(differ) + ": not the code the function ran, so a difference would prove nothing about "
                      f"the machine; check out {code['commit']}, the commit the function was deployed from, and run "
                      "the check again")


def stored_result(records: Bucket, doc: dict) -> bytes | None:
    """The stored first result the dry run found, read again to be placed as the function placed it; None when the dry
    run found none. Refused when the bucket now holds none, or one whose SHA-256 is not the one the dry run found."""
    found = doc["stored_result"]
    if found is None:
        return None
    read = records.read(RESULT_KEY)
    if read is None:
        raise Refused(f"{records.name} holds no {RESULT_KEY}, where the dry run found one with SHA-256 "
                      f"{found['sha256']}: {CHANGED}")
    body = read[0]
    if _sha256(body) != found["sha256"]:
        raise Refused(f"{RESULT_KEY} in {records.name} has SHA-256 {_sha256(body)}, where the dry run found "
                      f"{found['sha256']}: {CHANGED}")
    return body


def compare(records: Bucket, models: Bucket, work: Path,
            record_main: Callable[[list[str]], int] = timeline.record.main) -> int:
    """The newest dry run's text and exit code against this machine's run of the frozen code on the same model, in
    work/. Prints what was compared and IDENTICAL or each difference, never the text; returns 0 when identical, 1 on
    any difference. Refused when it cannot compare."""
    check_work(work)  # main has checked it before any AWS call; kept for a direct call
    key, doc = newest_dry_run(records)
    if doc.get("mode") != "dry_run":
        raise Refused(f"{key} in {records.name} is not a dry run's file: its mode is {doc.get('mode')!r}, not "
                      "'dry_run'")
    own = fingerprint()
    check_code(doc, own)
    build_id = doc["model"]["build_id"]
    manifest_key = f"models/{build_id}/manifest.json"
    found = models.read(manifest_key)
    if found is None:
        raise Refused(f"{models.name} holds no {manifest_key}: the model build the dry run read is gone (removed by "
                      "the model's 30-day clean-up?); run a new dry run, and this check on it")
    try:
        fetch_tables(models, json.loads(found[0]), work / "model")
    except ModelError as err:
        raise Refused(str(err)) from err
    stored = stored_result(records, doc)
    # The frozen code prints the row's count on every run, and both texts when a stored result differs; this script's
    # output goes into a public document, so both its streams go to the log for the call
    with (work / "record.log").open("w", encoding="utf-8") as log:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            ran = call(record_main, work / "model", work / "mac", work, stored)
    theirs = doc["progress"].encode("utf-8")  # the dry run's text: the function's progress.json, byte for byte
    lines = []
    if theirs != ran.progress:
        lines.append("text differs")
    if doc["exit_code"] != ran.exit_code:
        lines.append("exit code differs")

    print(f"dry run {key}, read from {records.name}")
    print(f"model build {build_id}, read from {manifest_key} in {models.name}")
    print(f"commit {doc['code']['commit']}, the one the function was deployed from")
    print(f"recorder SHA-256 {RECORDER_SHA256}: this checkout's equals the function's")
    for path, digest in FROZEN_SHA256.items():
        print(f"frozen file {path} SHA-256 {digest}: this checkout's equals the function's")
    print(f"model fingerprint {own}: this checkout's equals the function's")
    for line in version_lines(doc):
        print(line)
    print(f"text SHA-256: lambda {_sha256(theirs)}, mac {_sha256(ran.progress)}")
    print(f"exit code: lambda {doc['exit_code']}, mac {ran.exit_code}")
    for line in lines or [IDENTICAL]:
        print(line)
    return 1 if lines else 0


def main(argv: list[str], opener: Callable[[str], Bucket] = open_bucket,
         record_main: Callable[[list[str]], int] = timeline.record.main) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--record-bucket", required=True,
                        help="the record bucket: the record stack's RecordBucketName output")
    parser.add_argument("--model-bucket", required=True,
                        help="the model bucket: the model stack's ModelBucketName output")
    parser.add_argument("--work", type=Path, required=True,
                        help="a new or empty folder, for the tables, the frozen code's files and its log")
    args = parser.parse_args(argv)
    try:
        check_work(args.work)  # a local refusal comes before the identity check
        return compare(opener(args.record_bucket), opener(args.model_bucket), args.work, record_main)
    except Refused as refused:
        print(refused, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
