"""The proof script of the nightly record (scripts/record_check.py; docs/nightly-record.md, "Deploy and prove", steps 5
and 6; "The Mac's role"; the proof row of "Tests and mutation checks"): a dry run's text and exit code, as the function
writes them, against a run on this machine of the frozen code on the same model, byte for byte, with the stored result
placed as the function placed it, and three fingerprints checked first; no count printed.

The function's side here is what the function writes: Task 4's run() in dry-run mode with the real
timeline.record.main, on the small model, into an in-memory record bucket. The real main runs unpatched on both sides,
with its own counting start and gate, which the small model does not reach. Every text written here is made up.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import importlib.util
import inspect
import json
import platform
import re
import zoneinfo
from datetime import timedelta
from pathlib import Path

import pytest

import timeline.record
from model.build import TABLES
from model.stage import fingerprint
from nightly.bucket import MemoryBucket
from recorder import notes
from recorder.bucket import MemoryRecordBucket, retain_until
from recorder.handler import run
from recorder.notes import FROZEN_SHA256, RECORDER_SHA256, RESULT_KEY, tzdata_version
from recorder_helpers import (BUILD, COMMIT, GATE_AT, MODEL_BUCKET, NOW, RECORD_BUCKET, RUNTIME, config,  # noqa: F401
                              fake_record, manifest, model_bucket, model_dir, result_text)
from timeline.record import TAG

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "record_check.py"
DRY_RUN = "dry-run/20261217T022031Z.json"  # the dry run's file, written at NOW
EARLIER = "dry-run/20261216T022031Z.json"  # one written a day before
MANIFEST = f"models/{BUILD}/manifest.json"
SECOND = "20261218T014015Z-5e6f7a8b"  # a later model build
THREE = ("flights", "observations", "snapshots")  # the tables timeline.record reads
NIGHT = NOW - timedelta(days=1)  # the night that stored the first result, in the tests that have one
STORED = result_text(GATE_AT, {"S1": True, "S4": True})  # a stored result that differs from any run on the small model
TEXT = b'{\n  "made_up": true\n}\n'  # a stand-in's text
# The lines on the two sides' Python and zone data, as this machine runs both sides in these tests
ZONE_PATH = (f"zone path: mac {json.dumps(list(zoneinfo.TZPATH))}, read before the tzdata package; the dry run's note "
             "holds none (its summary's tzpath does)")


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("record_check_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def function_side(models: MemoryBucket, root: Path, stored: bytes | None = None) -> MemoryRecordBucket:
    """A record bucket after one dry run of the function on `models` at NOW, with the real frozen code; with `stored`,
    a first result stored before it as the function stores one: its night's note first (v1), then the result (v2),
    both locked, the result's metadata naming the note. The calls made on both buckets are cleared."""
    records = MemoryRecordBucket()
    if stored is not None:
        records.put_locked(notes.note_key(NIGHT), b'{"made_up": "note"}', retain_until(NIGHT))
        records.put_locked(RESULT_KEY, stored, retain_until(NIGHT),
                           {"note": notes.note_key(NIGHT), "model-build-id": BUILD, "commit": COMMIT})
    summary = run(config(root), models, records, RUNTIME, lambda: NOW, lambda url, message: None,
                  lambda subject, body: None, lambda: 1, mode="dry_run", record=timeline.record.main,
                  extensions=lambda: [])
    assert summary["dry_run"] == DRY_RUN
    models.ops.clear()
    records.ops.clear()
    return records


@pytest.fixture
def models(model_dir) -> MemoryBucket:  # noqa: F811
    return model_bucket(model_dir)


@pytest.fixture
def records(models, tmp_path) -> MemoryRecordBucket:
    return function_side(models, tmp_path / "function")


def run_main(check, cap, records: MemoryRecordBucket, models: MemoryBucket, work: Path,
             record_main=timeline.record.main, opens: bool = True) -> tuple[int, str, str]:
    """main() with an opener that hands over the bucket of each name, and what it wrote to each stream (`cap` is capsys
    or capfd, emptied first); the opener is called for the record bucket, then the model bucket, or never when not
    `opens` (a refusal made before any AWS call)."""
    opened = []
    buckets = {RECORD_BUCKET: records, MODEL_BUCKET: models}

    def opener(name: str):
        opened.append(name)
        return buckets[name]

    cap.readouterr()
    code = check.main(["--record-bucket", RECORD_BUCKET, "--model-bucket", MODEL_BUCKET, "--work", str(work)],
                      opener=opener, record_main=record_main)
    assert opened == ([RECORD_BUCKET, MODEL_BUCKET] if opens else [])
    out, err = cap.readouterr()
    return code, out, err


def dry_run_doc(records: MemoryRecordBucket, key: str = DRY_RUN) -> dict:
    return json.loads(records.history[key][-1].body)


def set_dry_run(records: MemoryRecordBucket, doc: dict, key: str = DRY_RUN) -> None:
    """The dry run's file at `key` replaced by `doc`, as a plain upload: no call in the bucket's ops."""
    records.hand_put(key, json.dumps(doc, sort_keys=True, indent=2).encode())


def sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def text_of(records: MemoryRecordBucket) -> bytes:
    return dry_run_doc(records)["progress"].encode("utf-8")


def stand_in(calls: list):
    """A stand-in for the frozen code's main that records each call: a test that expects a refusal expects none."""
    return fake_record(TEXT, calls=calls)


def version_lines(stored: str = "stored result: none") -> list[str]:
    """The lines on both sides' Python and zone data, and the stored result's, when this machine ran both sides."""
    tzdata = tzdata_version() or "not installed"
    return [f"python: lambda {platform.python_version()}, mac {platform.python_version()}",
            f"tzdata: lambda {tzdata}, mac {tzdata}", ZONE_PATH, stored]


def test_the_same_model_and_code_compare_identical(check, records, models, tmp_path, capsys):
    work = tmp_path / "work"
    code, out, err = run_main(check, capsys, records, models, work)
    assert code == 0, out + err
    text = text_of(records)
    assert sha256(text) == dry_run_doc(records)["progress_sha256"]
    assert out.splitlines() == [
        f"dry run {DRY_RUN}, read from {RECORD_BUCKET}",
        f"model build {BUILD}, read from {MANIFEST} in {MODEL_BUCKET}",
        f"commit {COMMIT}, the one the function was deployed from",
        f"recorder SHA-256 {RECORDER_SHA256}: this checkout's equals the function's",
        *[f"frozen file {path} SHA-256 {digest}: this checkout's equals the function's"
          for path, digest in FROZEN_SHA256.items()],
        f"model fingerprint {fingerprint()}: this checkout's equals the function's",
        *version_lines(),
        f"text SHA-256: lambda {sha256(text)}, mac {sha256(text)}",
        "exit code: lambda 0, mac 0",
        check.IDENTICAL,
    ]
    assert check.IDENTICAL == "identical: the record's text, byte for byte, and its exit code"
    assert err == ""
    assert sorted(p.name for p in work.iterdir()) == ["mac", "model", "record.log"]
    assert (work / "mac" / TAG / "progress.json").read_bytes() == text
    assert not (work / "mac" / TAG / "result.json").exists()  # none stored, none placed, and no gate reached
    for table in THREE:  # the tables fetched are the ones the dry run read
        assert (work / "model" / f"{table}.parquet").read_bytes() == models.objects[f"models/{BUILD}/{table}.parquet"]
    # read-only, both buckets: the newest dry run, no stored result; the manifest of its build, then the three tables
    assert records.ops == [("list", "dry-run/"), ("read", DRY_RUN)]
    tables = json.loads(models.objects[MANIFEST])["tables"]
    assert models.ops == [("read", MANIFEST)] + [("download", tables[table]["key"]) for table in THREE]


def test_one_byte_that_differs_is_a_difference(check, records, models, tmp_path, capsys):
    """One character of the dry run's text changed: the row's count, 0 on the small model, read as 1."""
    doc = dry_run_doc(records)
    text = doc["progress"]
    assert text.count('"row_cancelled": 0,') == 1
    doc["progress"] = text.replace('"row_cancelled": 0,', '"row_cancelled": 1,')
    set_dry_run(records, doc)
    code, out, err = run_main(check, capsys, records, models, tmp_path / "work")
    assert code == 1, out + err
    assert out.splitlines()[-3:] == [
        f"text SHA-256: lambda {sha256(doc['progress'].encode())}, mac {sha256(text.encode())}",
        "exit code: lambda 0, mac 0",
        "text differs",
    ]
    assert check.IDENTICAL not in out and "exit code differs" not in out
    assert err == ""


def test_another_exit_code_is_a_difference(check, records, models, tmp_path, capsys):
    doc = dry_run_doc(records)
    doc["exit_code"] = 1
    set_dry_run(records, doc)
    code, out, err = run_main(check, capsys, records, models, tmp_path / "work")
    assert code == 1, out + err
    text = doc["progress"].encode()
    assert out.splitlines()[-3:] == [
        f"text SHA-256: lambda {sha256(text)}, mac {sha256(text)}",
        "exit code: lambda 1, mac 0",
        "exit code differs",
    ]
    assert check.IDENTICAL not in out and "text differs" not in out
    assert err == ""


def test_both_differences_are_named(check, records, models, tmp_path, capsys):
    doc = dry_run_doc(records)
    doc["progress"] += " "
    doc["exit_code"] = 1
    set_dry_run(records, doc)
    code, out, err = run_main(check, capsys, records, models, tmp_path / "work")
    assert code == 1, out + err
    assert out.splitlines()[-3:] == ["exit code: lambda 1, mac 0", "text differs", "exit code differs"]


@pytest.mark.parametrize("field", ["recorder", "frozen", "model"])
def test_another_fingerprint_is_refused(check, records, models, tmp_path, capsys, field):
    """The dry run names other code: refused before the model is read or the frozen code runs, naming both
    fingerprints and the commit to check out."""
    doc = dry_run_doc(records)
    path = "src/timeline/record.py"
    if field == "recorder":
        doc["code"]["recorder_sha256"], what, ours = "0" * 64, "recorder SHA-256", RECORDER_SHA256
    elif field == "frozen":
        doc["code"]["frozen_sha256"][path], what, ours = "0" * 64, f"frozen file {path} SHA-256", FROZEN_SHA256[path]
    else:
        doc["model"]["model_fingerprint"], what, ours = "0" * 64, "model fingerprint", fingerprint()
    set_dry_run(records, doc)
    work, calls = tmp_path / "work", []
    code, out, err = run_main(check, capsys, records, models, work, stand_in(calls))
    assert code == 2, out + err
    assert err == (f"{what}: this checkout's is {ours}, the dry run's {'0' * 64}: not the code the function ran, so "
                   f"a difference would prove nothing about the machine; check out {COMMIT}, the commit the function "
                   "was deployed from, and run the check again\n")
    assert out == "" and calls == [] and models.ops == []
    assert records.ops == [("list", "dry-run/"), ("read", DRY_RUN)]
    assert not work.exists()


def test_every_fingerprint_that_differs_is_named(check, records, models, tmp_path, capsys):
    doc = dry_run_doc(records)
    doc["code"]["recorder_sha256"] = "1" * 64
    doc["code"]["frozen_sha256"]["src/timeline/load.py"] = "2" * 64
    doc["code"]["frozen_sha256"]["src/timeline/rates.py"] = "3" * 64
    doc["model"]["model_fingerprint"] = "4" * 64
    set_dry_run(records, doc)
    code, out, err = run_main(check, capsys, records, models, tmp_path / "work")
    assert code == 2, out + err
    assert err.startswith(
        f"recorder SHA-256: this checkout's is {RECORDER_SHA256}, the dry run's {'1' * 64}; "
        f"frozen file src/timeline/load.py SHA-256: this checkout's is {FROZEN_SHA256['src/timeline/load.py']}, "
        f"the dry run's {'2' * 64}; "
        f"frozen file src/timeline/rates.py SHA-256: this checkout's is {FROZEN_SHA256['src/timeline/rates.py']}, "
        f"the dry run's {'3' * 64}; "
        f"model fingerprint: this checkout's is {fingerprint()}, the dry run's {'4' * 64}: not the code ")


def test_a_stored_result_is_placed_before_the_run(check, records, models, tmp_path, capsys):
    text = text_of(records)
    # The stored result equal to the run's text, stored as the function stores one, then a dry run: the frozen code
    # meets it on both sides, finds it equal and answers 0
    records = function_side(models, tmp_path / "function", stored=text)
    doc = dry_run_doc(records)
    assert (doc["exit_code"], doc["progress"].encode(), doc["stored_result"]) == (
        0, text, {"key": RESULT_KEY, "sha256": sha256(text), "version_id": "v2"})
    work = tmp_path / "work"
    code, out, err = run_main(check, capsys, records, models, work)
    assert code == 0, out + err
    assert out.splitlines()[-7:] == [
        *version_lines(f"stored result: version v2, SHA-256 {sha256(text)}, placed on both sides before the run"),
        f"text SHA-256: lambda {sha256(text)}, mac {sha256(text)}", "exit code: lambda 0, mac 0", check.IDENTICAL]
    assert (work / "mac" / TAG / "result.json").read_bytes() == text  # placed where the frozen code reads it
    assert records.ops == [("list", "dry-run/"), ("read", DRY_RUN), ("read", RESULT_KEY)]

    # A stored result that differs from the run: the frozen code answers 1 only beside a result placed before it ran
    differing = function_side(models, tmp_path / "function", stored=STORED)
    assert dry_run_doc(differing)["exit_code"] == 1
    work = tmp_path / "differing"
    code, out, err = run_main(check, capsys, differing, models, work)
    assert code == 0, out + err
    assert out.splitlines()[-4:] == [
        f"stored result: version v2, SHA-256 {sha256(STORED)}, placed on both sides before the run",
        f"text SHA-256: lambda {sha256(text)}, mac {sha256(text)}", "exit code: lambda 1, mac 1", check.IDENTICAL]
    assert (work / "mac" / TAG / "result.json").read_bytes() == STORED  # kept as it is

    # A plain upload over the stored result after the dry run: refused before the frozen code runs
    records.hand_put(RESULT_KEY, text + b" ")
    work, calls = tmp_path / "replaced", []
    code, out, err = run_main(check, capsys, records, models, work, stand_in(calls))
    assert code == 2, out + err
    assert err == (f"{RESULT_KEY} in {RECORD_BUCKET} has SHA-256 {sha256(text + b' ')}, where the dry run found "
                   f"{sha256(text)}: it changed after the dry run, so this machine cannot place what the function "
                   "placed; nothing was run\n")
    assert out == "" and calls == [] and not (work / "mac").exists()

    # A plain delete over it: refused too
    records.hand_delete(RESULT_KEY)
    work = tmp_path / "deleted"
    code, out, err = run_main(check, capsys, records, models, work, stand_in(calls))
    assert code == 2, out + err
    assert err == (f"{RECORD_BUCKET} holds no {RESULT_KEY}, where the dry run found one with SHA-256 {sha256(text)}: "
                   "it changed after the dry run, so this machine cannot place what the function placed; nothing "
                   "was run\n")
    assert out == "" and calls == [] and not (work / "mac").exists()


@pytest.mark.parametrize("stored", [None, STORED], ids=["no stored result", "a stored result"])
def test_the_versions_are_printed_and_never_judged(check, models, tmp_path, capsys, monkeypatch, stored):
    """Each side's Python and tzdata, the function's as its dry run's note records them, the Mac's as this machine
    runs; the Mac's zone path; the stored result. Another Python or zone data on one side changes no exit code: the
    text's comparison is the judge."""
    records = function_side(models, tmp_path / "function", stored=stored)
    doc = dry_run_doc(records)
    doc["code"]["python"], doc["code"]["tzdata"] = "0.0.0", None  # made up: no real Python, and no tzdata package
    set_dry_run(records, doc)
    real = importlib.metadata.version

    def version(name: str) -> str:
        return "0000.0" if name == "tzdata" else real(name)  # made up: no real tzdata version

    monkeypatch.setattr(importlib.metadata, "version", version)
    code, out, err = run_main(check, capsys, records, models, tmp_path / "work")
    assert code == 0, out + err
    found = "none" if stored is None else (
        f"version v2, SHA-256 {sha256(stored)}, placed on both sides before the run")
    lines = out.splitlines()
    assert lines[-7:-3] == [f"python: lambda 0.0.0, mac {platform.python_version()}",
                            "tzdata: lambda not installed, mac 0000.0", ZONE_PATH, f"stored result: {found}"]
    assert lines[-1] == check.IDENTICAL and err == ""


def test_no_dry_run_is_refused(check, models, tmp_path, capsys):
    records = MemoryRecordBucket()
    records.hand_put(notes.note_key(NIGHT), b"{}")  # a night's note is no dry run
    work, calls = tmp_path / "work", []
    code, out, err = run_main(check, capsys, records, models, work, stand_in(calls))
    assert code == 2, out + err
    assert err == (f"{RECORD_BUCKET} holds nothing under dry-run/: no dry run to compare with yet; invoke the function "
                   'with {"dry_run": true} first\n')
    assert out == "" and calls == [] and models.ops == []
    assert records.ops == [("list", "dry-run/")]


def test_a_file_that_is_not_a_dry_runs_is_refused(check, records, models, tmp_path, capsys):
    doc = dry_run_doc(records)
    doc["mode"] = "night"
    set_dry_run(records, doc)
    calls = []
    code, out, err = run_main(check, capsys, records, models, tmp_path / "work", stand_in(calls))
    assert code == 2, out + err
    assert err == f"{DRY_RUN} in {RECORD_BUCKET} is not a dry run's file: its mode is 'night', not 'dry_run'\n"
    assert out == "" and calls == [] and models.ops == []


def test_the_newest_dry_run_is_read(check, records, models, tmp_path, capsys):
    """Two dry runs: the later key is read. The earlier one's text differs, so reading it would be a difference."""
    doc = dry_run_doc(records)
    doc["progress"] += " "
    set_dry_run(records, doc, EARLIER)
    assert sorted(records.history) == [EARLIER, DRY_RUN]
    code, out, err = run_main(check, capsys, records, models, tmp_path / "work")
    assert code == 0, out + err
    assert out.splitlines()[0] == f"dry run {DRY_RUN}, read from {RECORD_BUCKET}"
    assert out.splitlines()[-1] == check.IDENTICAL
    assert records.ops == [("list", "dry-run/"), ("read", DRY_RUN)]


def test_a_model_cleaned_up_is_refused(check, records, models, tmp_path, capsys):
    """The model's function deleted the dry run's build (its 30-day clean-up) after the pointer moved on."""
    tables = {table: models.objects[f"models/{BUILD}/{table}.parquet"] for table in TABLES}
    for table, body in tables.items():
        models.force(f"models/{SECOND}/{table}.parquet", body)
    models.force(f"models/{SECOND}/manifest.json", manifest(SECOND, tables))
    models.force("latest.json", manifest(SECOND, tables))
    for key in [key for key in models.objects if key.startswith(f"models/{BUILD}/")]:
        models.delete(key)
    models.ops.clear()
    work, calls = tmp_path / "work", []
    code, out, err = run_main(check, capsys, records, models, work, stand_in(calls))
    assert code == 2, out + err
    assert err == (f"{MODEL_BUCKET} holds no {MANIFEST}: the model build the dry run read is gone (removed by the "
                   "model's 30-day clean-up?); run a new dry run, and this check on it\n")
    assert out == "" and calls == [] and models.ops == [("read", MANIFEST)]
    assert not work.exists()


def test_a_table_that_is_not_the_manifests_is_refused(check, records, models, tmp_path, capsys):
    key = f"models/{BUILD}/observations.parquet"
    body = bytearray(models.objects[key])
    body[len(body) // 2] ^= 0xFF  # the same size: only the hash tells
    models.force(key, bytes(body))
    work, calls = tmp_path / "work", []
    code, out, err = run_main(check, capsys, records, models, work, stand_in(calls))
    assert code == 2, out + err
    assert err.startswith(f"observations: {key} has SHA-256 ") and "the manifest says" in err
    assert out == "" and calls == [] and not (work / "mac").exists()


def test_a_work_folder_in_use_is_refused(check, records, models, tmp_path, capsys):
    work = tmp_path / "work"
    work.mkdir()
    (work / "notes.txt").write_text("mine\n")
    calls = []
    code, out, err = run_main(check, capsys, records, models, work, stand_in(calls), opens=False)
    assert code == 2
    assert err == f"{work} is not an empty folder: give a new folder, or an empty one\n" and out == ""
    # compare() refuses it too, when called directly, before it reads either bucket
    with pytest.raises(check.Refused, match="is not an empty folder"):
        check.compare(records, models, work, record_main=stand_in(calls))
    assert [p.relative_to(work).as_posix() for p in work.rglob("*")] == ["notes.txt"]
    assert records.ops == [] and models.ops == [] and calls == []


def test_a_work_folder_in_use_is_refused_before_any_bucket_is_opened(check, tmp_path, capsys):
    """A file where the folder should be: refused before the opener is called, so before the identity check."""
    work = tmp_path / "work"
    work.write_text("mine\n")

    def opener(name: str):
        raise AssertionError(f"opened {name}")

    code = check.main(["--record-bucket", RECORD_BUCKET, "--model-bucket", MODEL_BUCKET, "--work", str(work)],
                      opener=opener, record_main=stand_in([]))
    assert code == 2
    assert capsys.readouterr().err == f"{work} is not an empty folder: give a new folder, or an empty one\n"


def test_an_empty_or_relative_work_folder_is_used(check, records, models, tmp_path, capsys, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    code, out, err = run_main(check, capsys, records, models, work)
    assert code == 0, out + err
    assert out.splitlines()[-1] == check.IDENTICAL

    monkeypatch.chdir(tmp_path)
    code, out, err = run_main(check, capsys, records, models, Path("relative"))
    assert code == 0, out + err
    assert out.splitlines()[-1] == check.IDENTICAL
    assert (tmp_path / "relative" / "mac" / TAG / "progress.json").read_bytes() == text_of(records)
    assert "cancelled in the row" in (tmp_path / "relative" / "record.log").read_text()


def lines_of(text: bytes) -> list[str]:
    """The text's lines that carry a letter or a digit, stripped: a key, a figure or a time."""
    return [line.strip() for line in text.decode().splitlines() if re.search(r"[A-Za-z0-9]", line)]


@pytest.mark.parametrize("stored", [None, STORED], ids=["identical", "stored-differs"])
def test_the_output_carries_no_count(check, models, tmp_path, capfd, stored):
    """Both streams, at the file level: what the frozen code prints (the row's count on every run; both texts when the
    stored result differs) goes to record.log, and this script prints no line of either text."""
    records = function_side(models, tmp_path / "function", stored=stored)
    work = tmp_path / "work"
    code, out, err = run_main(check, capfd, records, models, work)
    assert code == 0, out + err
    exit_code = 0 if stored is None else 1  # with a stored result that differs, the real main answers 1 on both sides
    assert out.splitlines()[-2:] == [f"exit code: lambda {exit_code}, mac {exit_code}", check.IDENTICAL]
    texts = [text_of(records)] + ([] if stored is None else [stored])
    for stream in (out, err):
        for words in ("cancelled in the row", "Stored:", "This run:", "row_cancelled", "kept as it is"):
            assert words not in stream
        for text in texts:
            assert lines_of(text)
            for line in lines_of(text):
                assert line not in stream
        assert not {line.strip() for line in stream.splitlines()} & {
            line.strip() for text in texts for line in text.decode().splitlines()}
    log = (work / "record.log").read_text()
    assert "cancelled in the row" in log
    assert ("Stored:" in log) is (stored is not None)
    assert err == ""


def test_the_proof_runs_the_real_frozen_code(check):
    assert inspect.signature(check.compare).parameters["record_main"].default is timeline.record.main
    assert inspect.signature(check.main).parameters["record_main"].default is timeline.record.main
