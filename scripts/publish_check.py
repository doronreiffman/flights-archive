"""The proof of the nightly site publish: the site a dry run of the function built against a build on this machine of
the same model and the same stored files (docs/nightly-site.md, "Deploy and prove", steps 5 and 6; "The Mac's role";
docs/forecast-model.md, "Where it runs"). Same code, same input; what could still differ is the machine.

It reads the newest dry run's file under dry-run/ in the state bucket, read-only, and refuses unless this checkout's
site code fingerprint (publisher.site.SITE_CODE_SHA256) and model code fingerprint (model.stage.fingerprint()) are the
ones the function ran, naming the commit to check out. It reads the manifest of the model build the dry run read,
models/<build id>/manifest.json, not latest.json, which may have moved since; it downloads the three tables the site
reads, refusing any whose bytes or SHA-256 differ from the manifest's. When the dry run names the stored weather,
chance and verdict files it was built from, it downloads exactly those, not what the bucket holds by now, refusing one
that is gone, whose size or SHA-256 is another, or whose key is no stored file's name. It builds the site from them
with timeline.build.build, every check on, as this machine builds it, and compares the two sites file by file: each key
on one side only, each file whose size or SHA-256 differs, and each content type that differs. Run from the repository
root:

    PYTHONPATH=src .venv/bin/python scripts/publish_check.py --state-bucket <StateBucketName> \
        --model-bucket <ModelBucketName> --work DIR

--state-bucket and --model-bucket are the publish stack's StateBucketName and the model stack's ModelBucketName
outputs, both read as profile flights-sam, which must be arn:aws:iam::137953273942:user/doron-admin (the function can
only write its dry runs; this reads them under the owner's own login). Nothing is written to either bucket. --work is
a new or empty folder, checked before any AWS call: the tables go to model/, the stored files to inputs/, the site to
mac/. Exit 0 when identical; 1 on any difference, or on an unexpected error, with its traceback; 2 when it refuses to
compare, or on a usage error (argparse's).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from botocore.exceptions import ClientError

import timeline.build
from model.stage import fingerprint
from nightly.bucket import MISSING_CODES, Bucket
from publisher.notes import DRY_RUNS
from publisher.site import SITE_CODE_SHA256, SiteFile, site_files
from publisher.source import ModelError, fetch_tables
from timeline.chances import InputError
from timeline.inputs import parse_key

# scripts/nightly_check.py holds the identity check. It is imported from there, the script's own folder put on the
# path, so that one check of who is reading guards both proofs: the model's and the site's.
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.append(str(SCRIPTS))
from nightly_check import Refused, open_bucket  # noqa: E402

IDENTICAL = "identical: every file's key, size, SHA-256 and content type"
GONE = ("the model build the dry run read is gone (removed by the model's 30-day clean-up?); run a new dry run, and "
        "this check on it")
STOP = "Nothing was compared: stop, and tell the session."
NEVER_CHANGED = f"A stored file is written once and never changed or removed, so something is wrong.\n{STOP}"


def check_work(work: Path) -> None:
    """Refused unless work is a new or empty folder: the tables and the build write there."""
    if work.exists() and (not work.is_dir() or any(work.iterdir())):
        raise Refused(f"{work} is not an empty folder: give a new folder, or an empty one")


def newest_dry_run(states: Bucket) -> tuple[str, dict]:
    """The largest key under dry-run/ and its JSON; Refused when there is none. The keys are the dry runs' UTC times,
    to the second, so the largest is the newest."""
    items = states.list(DRY_RUNS)
    if not items:
        raise Refused(f"{states.name} holds nothing under {DRY_RUNS}: no dry run to compare with yet; invoke the "
                      'function with {"dry_run": true} first')
    key = max(item.key for item in items)
    body, _etag = states.read(key)
    return key, json.loads(body)


def check_code(doc: dict, own: str) -> None:
    """Refused, naming each fingerprint that differs and the commit to check out, unless this checkout's site code
    and model code (`own`, model.stage.fingerprint()) are the ones the dry run ran."""
    differ = []
    if SITE_CODE_SHA256 != doc["site_code_sha256"]:
        differ.append(f"site code SHA-256: this checkout's is {SITE_CODE_SHA256}, the dry run's "
                      f"{doc['site_code_sha256']}")
    if own != doc["model_fingerprint"]:
        differ.append(f"model fingerprint: this checkout's is {own}, the dry run's {doc['model_fingerprint']}")
    if differ:
        raise Refused("; ".join(differ) + ": not the code the function ran, so a difference would prove nothing about "
                      f"the machine; check out {doc['commit']}, the commit the function was deployed from, and run "
                      "the check again")


def differences(theirs: list[dict], ours: list[SiteFile]) -> list[str]:
    """The function's file list against this machine's, by key: each key on one side only, then each file on both
    whose size or SHA-256 differs, and each whose content type differs; each group in key order."""
    lam = {file["key"]: file for file in theirs}
    mac = {file.key: file._asdict() for file in ours}
    lines = [f"only in lambda: {key}" for key in sorted(lam.keys() - mac.keys())]
    lines += [f"only in mac: {key}" for key in sorted(mac.keys() - lam.keys())]
    for key in sorted(lam.keys() & mac.keys()):
        a, b = lam[key], mac[key]
        if a["size"] != b["size"] or a["sha256"] != b["sha256"]:
            lines.append(f"differs: {key}")
        if a["content_type"] != b["content_type"]:
            lines.append(f"content type differs: {key} ({a['content_type']} / {b['content_type']})")
    return lines


def fetch_build(models: Bucket, build_id: str, dest: Path, gone: str) -> str:
    """The three tables the site reads of one model build, by the build's own manifest, whose key it returns. Refused
    with the words `gone` when the bucket holds no manifest of the build, or no longer every table it names, as when a
    clean-up stopped on the way; ModelError when the manifest is no JSON object, or a table is not the manifest's."""
    key = f"models/{build_id}/manifest.json"
    found = models.read(key)
    if found is None:
        raise Refused(f"{models.name} holds no {key}: {gone}")
    try:
        manifest = json.loads(found[0])
    except ValueError:  # not JSON, or bytes that are no text
        manifest = None
    if not isinstance(manifest, dict):
        raise ModelError(f"{key} in {models.name} is not a JSON object")
    try:
        fetch_tables(models, manifest, dest)
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") not in MISSING_CODES:
            raise
        raise Refused(f"{models.name} holds {key}, but not every table it names: {gone}") from err
    return key


def fetch_listed(states: Bucket, items: Sequence[dict], dest: Path) -> None:
    """The stored files a dry run lists ({"key", "size", "sha256"} each), at the paths under `dest` their keys give;
    `dest` is made for an empty list too. Refused, naming the file, at one whose key is no stored file's name (another
    form could lead out of `dest`), that is gone, or whose size or SHA-256 is not the listed one."""
    dest.mkdir(parents=True, exist_ok=True)
    for item in items:
        key = item["key"]
        try:
            parse_key(key)
        except InputError as err:
            raise Refused(f"{err}, though the dry run lists it.\n{STOP}") from err
        found = states.read(key)
        if found is None:
            raise Refused(f"{key} in {states.name} is gone, though the dry run read it.\n{NEVER_CHANGED}")
        body = found[0]
        if len(body) != item["size"] or hashlib.sha256(body).hexdigest() != item["sha256"]:
            raise Refused(f"{key} in {states.name} has changed since the dry run read it.\n{NEVER_CHANGED}")
        path = dest / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)


def compare(states: Bucket, models: Bucket, work: Path,
            build: Callable[[Path, Path, Path | None], object] = timeline.build.build) -> int:
    """The newest dry run's file list against this machine's build of the same model and the same stored files, in
    work/. Prints what was compared and IDENTICAL or each difference; returns 0 when identical, 1 on any difference.
    Refused when it cannot compare."""
    check_work(work)  # main has checked it before any AWS call; kept for a direct call
    key, doc = newest_dry_run(states)
    own = fingerprint()
    check_code(doc, own)
    try:
        manifest_key = fetch_build(models, doc["model_build_id"], work / "model", GONE)
    except ModelError as err:
        raise Refused(str(err)) from err
    inputs = None
    if "inputs" in doc:  # an empty list too: the build then wants the folder all the same
        inputs = work / "inputs"
        fetch_listed(states, doc["inputs"], inputs)
    build(work / "model", work / "mac", inputs)
    ours = site_files(work / "mac")
    lines = differences(doc["files"], ours)

    print(f"dry run {key}, read from {states.name}")
    print(f"model build {doc['model_build_id']}, read from {manifest_key} in {models.name}")
    if inputs is not None:
        print(f"stored weather, chance and verdict files read by both: {len(doc['inputs']):,}")
    print(f"board time {doc['board_time']}")
    print(f"commit {doc['commit']}, the one the function was deployed from")
    print(f"site code SHA-256 {SITE_CODE_SHA256}: this checkout's equals the function's")
    print(f"model fingerprint {own}: this checkout's equals the function's")
    print(f"files: lambda {len(doc['files']):,}, mac {len(ours):,}")
    for line in lines or [IDENTICAL]:
        print(line)
    return 1 if lines else 0


def main(argv: list[str], opener: Callable[[str], Bucket] = open_bucket,
         build: Callable[[Path, Path, Path | None], object] = timeline.build.build) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--state-bucket", required=True,
                        help="the state bucket: the publish stack's StateBucketName output")
    parser.add_argument("--model-bucket", required=True,
                        help="the model bucket: the model stack's ModelBucketName output")
    parser.add_argument("--work", type=Path, required=True,
                        help="a new or empty folder, for what is downloaded and the build")
    args = parser.parse_args(argv)
    try:
        check_work(args.work)  # a local refusal comes before the identity check
        return compare(opener(args.state_bucket), opener(args.model_bucket), args.work, build)
    except Refused as refused:
        print(refused, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
