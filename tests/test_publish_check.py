"""The proof script (scripts/publish_check.py, docs/nightly-site.md, "Deploy and prove", steps 5 and 6; "The Mac's
role"): a dry run's file list, as the function writes it, against a build on this machine of the same model, file by
file, by key, size, SHA-256 and content type, with both code fingerprints checked first.

The function's side here is what the function writes: run() in dry-run mode, with the site build's sentence checks off
(the small model is too small for them), on the small model, into in-memory buckets; once with the forecast's recipe
off, and once with a made-up recipe on (docs/forecast-model.md, "Where it runs"), after a night that stored its weather
and its chances. Each test gets a copy of the model bucket and the state bucket the dry run left, and the script builds
with the same build. Nothing here calls the weather service or AWS.
"""
from __future__ import annotations

import functools
import hashlib
import importlib.util
import inspect
import json
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

import test_publisher_verdict as verdicts
import timeline.build
from model.build import TABLES
from model.stage import fingerprint
from nightly.bucket import MemoryBucket
from publisher.bucket import MemorySiteBucket
from publisher.handler import run
from publisher.site import SITE_CODE_SHA256, site_files
from publisher.source import TABLES as THREE
from publisher_helpers import (BUILD, COMMIT, MODEL_BUCKET, NOW, OFF, RUNTIME, STATE_BUCKET, add_build, config,
                               model_bucket, quiet_build, small_model)
from test_forecast_build import ON
from test_publisher_forecast import CHANCES, PLACES, START, WEATHER, Service, never
from test_publisher_handler import World
from timeline import airports
from timeline.recipe import LIMITS, Recipe

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "publish_check.py"
DRY_RUN = "dry-run/20261211T020015Z.json"  # the dry run's file, written at NOW
EARLIER = "dry-run/20261210T020015Z.json"  # one written a day before
MANIFEST = f"models/{BUILD}/manifest.json"
SECOND = "20261212T014015Z-1a2b3c4d"  # a later model build
MINUTE = timedelta(minutes=1)
NEXT = "dry-run/20261211T020115Z.json"  # the dry run's file, written a minute after NOW
LATER = "chances/20261211T023015Z.json.gz"  # a chance file written after the dry run
STARTED = Recipe(ON.weights, LIMITS, START)  # its test has started, so a build reads the chance files too
started_build = functools.partial(timeline.build.build, check_sentences=False, recipe=STARTED)


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("publish_check_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def function_side(tmp_path_factory) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """The model bucket's and the state bucket's objects after one dry run of the function on the small model."""
    root = tmp_path_factory.mktemp("function")
    models, state = model_bucket(small_model(root)), MemoryBucket(STATE_BUCKET)
    summary = run(config(root), models, MemorySiteBucket(), state, RUNTIME, lambda: NOW, lambda url, message: None,
                  lambda subject, body: None, mode="dry_run", build=quiet_build, extensions=lambda: [], fetch=never,
                  recipe=OFF)
    assert summary["dry_run"] == DRY_RUN and list(state.objects) == [DRY_RUN]
    return dict(models.objects), dict(state.objects)


@pytest.fixture(scope="module")
def forecast_side(tmp_path_factory) -> Iterator[tuple[dict[str, bytes], dict[str, bytes]]]:
    """The same with the recipe on: a night at NOW, which stored its weather and its chances, then a dry run a minute
    later. The made-up positions stay for the builds of the tests that ask for this."""
    root = tmp_path_factory.mktemp("forecast")
    with pytest.MonkeyPatch.context() as placed:
        for code, position in PLACES.items():
            placed.setitem(airports.POSITIONS, code, position)
        verdicts.check_after_the_start(placed)
        world = World(config(root), model_bucket(small_model(root)), MemorySiteBucket(), MemoryBucket(STATE_BUCKET))
        world.night(started_build, fetch=Service(), recipe=STARTED)
        world.night(started_build, fetch=never, recipe=STARTED, mode="dry_run", clock=lambda: NOW + MINUTE)
        yield dict(world.models.objects), dict(world.state.objects)


@pytest.fixture
def models(function_side) -> MemoryBucket:
    return MemoryBucket(MODEL_BUCKET, function_side[0])


@pytest.fixture
def state(function_side) -> MemoryBucket:
    return MemoryBucket(STATE_BUCKET, function_side[1])


@pytest.fixture
def forecast_models(forecast_side) -> MemoryBucket:
    return MemoryBucket(MODEL_BUCKET, forecast_side[0])


@pytest.fixture
def forecast_state(forecast_side) -> MemoryBucket:
    return MemoryBucket(STATE_BUCKET, forecast_side[1])


class Recording:
    """A build, the quiet one unless told, recording the three folders of each call: model, site and stored files."""

    def __init__(self, build=quiet_build):
        self.build = build
        self.calls: list[tuple[Path, Path, Path | None]] = []

    def __call__(self, model_dir: Path, out_dir: Path, inputs_dir: Path | None):
        self.calls.append((model_dir, out_dir, inputs_dir))
        return self.build(model_dir, out_dir, inputs_dir)


def files_in(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def run_main(check, capsys, state: MemoryBucket, models: MemoryBucket, work: Path, build=None,
             opens: bool = True) -> tuple[int, str, str]:
    """main() with an opener that hands over the bucket of each name; the opener is called for the state bucket, then
    the model bucket, or never when not `opens` (a refusal made before any AWS call)."""
    opened = []
    buckets = {STATE_BUCKET: state, MODEL_BUCKET: models}

    def opener(name: str) -> MemoryBucket:
        opened.append(name)
        return buckets[name]

    code = check.main(["--state-bucket", STATE_BUCKET, "--model-bucket", MODEL_BUCKET, "--work", str(work)],
                      opener=opener, build=build or quiet_build)
    assert opened == ([STATE_BUCKET, MODEL_BUCKET] if opens else [])
    out, err = capsys.readouterr()
    return code, out, err


def dry_run(state: MemoryBucket, key: str = DRY_RUN) -> dict:
    return json.loads(state.objects[key])


def set_dry_run(state: MemoryBucket, doc: dict, key: str = DRY_RUN) -> None:
    state.force(key, json.dumps(doc, sort_keys=True, indent=2).encode())


def entry(doc: dict, key: str) -> dict:
    """The dry run's entry for `key`."""
    [found] = [file for file in doc["files"] if file["key"] == key]
    return found


def test_the_same_model_and_code_compare_identical(check, state, models, tmp_path, capsys):
    work, build = tmp_path / "work", Recording()
    code, out, err = run_main(check, capsys, state, models, work, build)
    assert code == 0, out + err
    doc = dry_run(state)
    n = len(doc["files"])
    assert n > 10 and doc["board_time"].endswith("Z")
    assert out.splitlines() == [
        f"dry run {DRY_RUN}, read from {STATE_BUCKET}",
        f"model build {BUILD}, read from {MANIFEST} in {MODEL_BUCKET}",
        f"board time {doc['board_time']}",
        f"commit {COMMIT}, the one the function was deployed from",
        f"site code SHA-256 {SITE_CODE_SHA256}: this checkout's equals the function's",
        f"model fingerprint {fingerprint()}: this checkout's equals the function's",
        f"files: lambda {n:,}, mac {n:,}",
        check.IDENTICAL,
    ]
    assert err == ""
    assert build.calls == [(work / "model", work / "mac", None)]
    assert sorted(p.name for p in work.iterdir()) == ["mac", "model"]
    assert [file._asdict() for file in site_files(work / "mac")] == doc["files"]
    for table in THREE:  # the tables fetched are the ones the dry run read
        assert (work / "model" / f"{table}.parquet").read_bytes() == models.objects[f"models/{BUILD}/{table}.parquet"]
    # read-only, both buckets: the newest dry run; the manifest of its build, then the three tables it names
    assert state.ops == [("list", "dry-run/"), ("read", DRY_RUN)]
    manifest = json.loads(models.objects[MANIFEST])
    assert models.ops == [("read", MANIFEST)] + [("download", manifest["tables"][t]["key"]) for t in THREE]


@pytest.mark.parametrize("field", ["sha256", "size"])
def test_one_byte_that_differs_is_a_difference(check, state, models, tmp_path, capsys, field):
    """The dry run's entry for one page names another hash (one byte changed), or another size."""
    doc = dry_run(state)
    page = entry(doc, "index.html")
    page[field] = hashlib.sha256(b"another page").hexdigest() if field == "sha256" else page["size"] + 1
    set_dry_run(state, doc)
    code, out, err = run_main(check, capsys, state, models, tmp_path / "work")
    assert code == 1, out + err
    assert out.splitlines()[-1] == "differs: index.html" and check.IDENTICAL not in out
    assert out.splitlines()[-2] == f"files: lambda {len(doc['files']):,}, mac {len(doc['files']):,}"
    assert err == ""


@pytest.mark.parametrize("side", ["lambda", "mac"])
def test_a_file_on_one_side_only_is_a_difference(check, state, models, tmp_path, capsys, side):
    doc = dry_run(state)
    n = len(doc["files"])
    if side == "lambda":  # the function built a page this machine did not
        doc["files"].append({"key": "day/2099-01-01.html", "size": 5, "sha256": "0" * 64,
                             "content_type": "text/html; charset=utf-8"})
        counts, line = (n + 1, n), "only in lambda: day/2099-01-01.html"
    else:  # this machine built a page the function did not
        doc["files"].remove(entry(doc, "how-it-works.html"))
        counts, line = (n - 1, n), "only in mac: how-it-works.html"
    set_dry_run(state, doc)
    code, out, err = run_main(check, capsys, state, models, tmp_path / "work")
    assert code == 1, out + err
    assert out.splitlines()[-2:] == [f"files: lambda {counts[0]:,}, mac {counts[1]:,}", line]
    assert err == ""


def test_a_content_type_that_differs_is_a_difference(check, state, models, tmp_path, capsys):
    doc = dry_run(state)
    entry(doc, "index.html")["content_type"] = "text/plain; charset=utf-8"
    set_dry_run(state, doc)
    code, out, err = run_main(check, capsys, state, models, tmp_path / "work")
    assert code == 1, out + err
    assert out.splitlines()[-1] == ("content type differs: index.html "
                                    "(text/plain; charset=utf-8 / text/html; charset=utf-8)")
    assert "differs: index.html" not in out.splitlines()  # the same bytes: only the type
    assert err == ""


def refused_for_code(check, state, models, tmp_path, capsys, field, ours, what):
    """The dry run names other code in `field`: refused before the model is read or anything is built, naming both
    fingerprints and the commit to check out."""
    doc = dry_run(state)
    doc[field] = "0" * 64
    set_dry_run(state, doc)
    work, build = tmp_path / "work", Recording()
    code, out, err = run_main(check, capsys, state, models, work, build)
    assert code == 2, out + err
    assert err == (f"{what}: this checkout's is {ours}, the dry run's {'0' * 64}: not the code the function ran, so "
                   f"a difference would prove nothing about the machine; check out {COMMIT}, the commit the function "
                   "was deployed from, and run the check again\n")
    assert out == "" and build.calls == [] and models.ops == []
    assert not work.exists() or not any(work.iterdir())


def test_another_site_code_is_refused(check, state, models, tmp_path, capsys):
    refused_for_code(check, state, models, tmp_path, capsys, "site_code_sha256", SITE_CODE_SHA256,
                     "site code SHA-256")


def test_another_model_code_is_refused(check, state, models, tmp_path, capsys):
    refused_for_code(check, state, models, tmp_path, capsys, "model_fingerprint", fingerprint(), "model fingerprint")


def test_both_codes_that_differ_are_named(check, state, models, tmp_path, capsys):
    doc = dry_run(state)
    doc["site_code_sha256"], doc["model_fingerprint"] = "1" * 64, "2" * 64
    set_dry_run(state, doc)
    code, out, err = run_main(check, capsys, state, models, tmp_path / "work")
    assert code == 2, out + err
    assert err.startswith(f"site code SHA-256: this checkout's is {SITE_CODE_SHA256}, the dry run's {'1' * 64}; "
                          f"model fingerprint: this checkout's is {fingerprint()}, the dry run's {'2' * 64}: ")


def test_no_dry_run_is_refused(check, models, tmp_path, capsys):
    state = MemoryBucket(STATE_BUCKET, {"state/published.json": b"{}", "published/20261211T020312Z.json": b"{}"})
    work, build = tmp_path / "work", Recording()
    code, out, err = run_main(check, capsys, state, models, work, build)
    assert code == 2, out + err
    assert err == (f"{STATE_BUCKET} holds nothing under dry-run/: no dry run to compare with yet; invoke the function "
                   'with {"dry_run": true} first\n')
    assert out == "" and build.calls == [] and models.ops == []
    assert state.ops == [("list", "dry-run/")]


def test_the_newest_dry_run_is_read(check, state, models, tmp_path, capsys):
    """Two dry runs: the later key is read. The earlier one lacks a page, so reading it would be a difference."""
    doc = dry_run(state)
    doc["files"] = doc["files"][1:]
    set_dry_run(state, doc, EARLIER)
    assert sorted(state.objects) == [EARLIER, DRY_RUN]
    code, out, err = run_main(check, capsys, state, models, tmp_path / "work")
    assert code == 0, out + err
    assert out.splitlines()[0] == f"dry run {DRY_RUN}, read from {STATE_BUCKET}"
    assert out.splitlines()[-1] == check.IDENTICAL
    assert state.ops == [("list", "dry-run/"), ("read", DRY_RUN)]


def test_the_newest_dry_run_function_returns_the_key_and_its_json(check, state):
    set_dry_run(state, {"format": 1, "files": []}, EARLIER)
    assert check.newest_dry_run(state) == (DRY_RUN, dry_run(state))


def test_a_model_cleaned_up_is_refused(check, state, models, tmp_path, capsys):
    """The model's function deleted the dry run's build (its 30-day clean-up) after the pointer moved on."""
    tables = {table: models.objects[f"models/{BUILD}/{table}.parquet"] for table in TABLES}
    add_build(models, tables, SECOND)
    for key in [key for key in models.objects if key.startswith(f"models/{BUILD}/")]:
        models.delete(key)
    models.ops.clear()
    work, build = tmp_path / "work", Recording()
    code, out, err = run_main(check, capsys, state, models, work, build)
    assert code == 2, out + err
    assert err == (f"{MODEL_BUCKET} holds no {MANIFEST}: the model build the dry run read is gone (removed by the "
                   "model's 30-day clean-up?); run a new dry run, and this check on it\n")
    assert out == "" and build.calls == [] and models.ops == [("read", MANIFEST)]
    assert not (work / "model").exists()


def test_a_model_half_cleaned_up_is_gone_too(check, state, models, tmp_path, capsys):
    """The clean-up deletes in key order, so one that stopped on the way leaves the manifest without the flights."""
    models.objects.pop(f"models/{BUILD}/flights.parquet")
    work, build = tmp_path / "work", Recording()
    code, out, err = run_main(check, capsys, state, models, work, build)
    assert code == 2, out + err
    assert err == (f"{MODEL_BUCKET} holds {MANIFEST}, but not every table it names: the model build the dry run read "
                   "is gone (removed by the model's 30-day clean-up?); run a new dry run, and this check on it\n")
    assert out == "" and build.calls == []


def test_another_aws_error_is_not_a_model_gone(check, state, models, tmp_path):
    denied = ClientError({"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "GetObject")
    models.fail["download", f"models/{BUILD}/flights.parquet"] = [denied]
    with pytest.raises(ClientError, match="AccessDenied"):
        check.compare(state, models, tmp_path / "work", build=Recording())


@pytest.mark.parametrize("body", [b"not JSON", b"\xff", b"[]"], ids=["not JSON", "not text", "a list"])
def test_a_manifest_that_is_no_json_object_is_refused(check, state, models, tmp_path, capsys, body):
    models.force(MANIFEST, body)
    work, build = tmp_path / "work", Recording()
    code, out, err = run_main(check, capsys, state, models, work, build)
    assert (code, out, err) == (2, "", f"{MANIFEST} in {MODEL_BUCKET} is not a JSON object\n")
    assert build.calls == []


def test_a_table_that_is_not_the_manifests_is_refused(check, state, models, tmp_path, capsys):
    key = f"models/{BUILD}/observations.parquet"
    body = bytearray(models.objects[key])
    body[len(body) // 2] ^= 0xFF  # the same size: only the hash tells
    models.force(key, bytes(body))
    work, build = tmp_path / "work", Recording()
    code, out, err = run_main(check, capsys, state, models, work, build)
    assert code == 2, out + err
    assert err.startswith(f"observations: {key} has SHA-256 ") and "the manifest says" in err
    assert out == "" and build.calls == [] and not (work / "mac").exists()


def test_a_work_folder_in_use_is_refused(check, state, models, tmp_path, capsys):
    work = tmp_path / "work"
    work.mkdir()
    (work / "notes.txt").write_text("mine\n")
    build = Recording()
    code, out, err = run_main(check, capsys, state, models, work, build, opens=False)
    assert code == 2
    assert err == f"{work} is not an empty folder: give a new folder, or an empty one\n" and out == ""
    # compare() refuses it too, when called directly, before it reads either bucket
    with pytest.raises(check.Refused, match="is not an empty folder"):
        check.compare(state, models, work, build=build)
    assert [p.relative_to(work).as_posix() for p in work.rglob("*")] == ["notes.txt"]
    assert state.ops == [] and models.ops == [] and build.calls == []


def test_an_empty_work_folder_is_used(check, state, models, tmp_path, capsys):
    work = tmp_path / "work"
    work.mkdir()
    code, out, err = run_main(check, capsys, state, models, work)
    assert code == 0, out + err
    assert out.splitlines()[-1] == check.IDENTICAL


# --- the stored weather, chance and verdict files ------------------------------------------------------------------

def test_the_proof_builds_from_the_listed_inputs(check, forecast_state, forecast_models, tmp_path, capsys):
    """Exactly the files the dry run lists, at the paths their keys give, whatever the bucket holds by now."""
    stored = {key: forecast_state.objects[key] for key in (WEATHER, CHANCES)}
    assert [file["key"] for file in dry_run(forecast_state, NEXT)["inputs"]] == list(stored)
    forecast_state.force(LATER, stored[CHANCES])
    work, build = tmp_path / "work", Recording(started_build)
    code, out, err = run_main(check, capsys, forecast_state, forecast_models, work, build)
    assert code == 0, out + err
    assert build.calls == [(work / "model", work / "mac", work / "inputs")]
    assert files_in(work / "inputs") == stored
    assert out.splitlines()[0] == f"dry run {NEXT}, read from {STATE_BUCKET}"
    assert "stored weather, chance and verdict files read by both: 2" in out.splitlines()
    assert out.splitlines()[-1] == check.IDENTICAL and err == ""
    assert forecast_state.ops == [("list", "dry-run/"), ("read", NEXT), ("read", WEATHER), ("read", CHANCES)]


def test_the_proof_can_fail_on_the_stored_files(check, tmp_path, monkeypatch, capsys):
    """On a model whose pages change with them: the two sites are identical when this machine builds from the files the
    dry run lists, and differ in every flight page, the front page and "How this works" when its list lacks the
    verdict."""
    world = verdicts.follows_a_verdict(tmp_path / "night", monkeypatch)
    verdicts.night(world, never, mode="dry_run", clock=lambda: NOW + MINUTE)
    code, out, err = run_main(check, capsys, world.state, world.models, tmp_path / "all", verdicts.build)
    assert (code, err) == (0, "") and out.splitlines()[-1] == check.IDENTICAL
    doc = dry_run(world.state, NEXT)
    listed = [file for file in doc["inputs"] if file["key"] != verdicts.DELAYS]
    assert len(listed) == len(doc["inputs"]) - 1
    set_dry_run(world.state, doc | {"inputs": listed}, NEXT)
    code, out, err = run_main(check, capsys, world.state, world.models, tmp_path / "without it", verdicts.build)
    pages = sorted(file["key"] for file in doc["files"]
                   if file["key"].startswith("flight/") or file["key"] in ("how-it-works.html", "index.html"))
    assert (code, err) == (1, "") and len(pages) > 20
    assert [line for line in out.splitlines() if "differs" in line] == [f"differs: {key}" for key in pages]


CHANGED = "has changed since the dry run read it"


@pytest.mark.parametrize("key", [WEATHER, CHANCES])
@pytest.mark.parametrize("change, words", [
    (lambda state, key, item: state.force(key, state.objects[key][:-1] + b"?"), CHANGED),
    (lambda state, key, item: item.update(size=item["size"] + 1), CHANGED),
    (lambda state, key, item: state.objects.pop(key), "is gone, though the dry run read it"),
], ids=["one byte changed", "another size", "gone"])
def test_a_stored_file_that_is_not_the_listed_one_is_refused(check, forecast_state, forecast_models, tmp_path, capsys,
                                                             key, change, words):
    doc = dry_run(forecast_state, NEXT)
    [item] = [item for item in doc["inputs"] if item["key"] == key]
    change(forecast_state, key, item)
    set_dry_run(forecast_state, doc, NEXT)
    work, build = tmp_path / "work", Recording(started_build)
    code, out, err = run_main(check, capsys, forecast_state, forecast_models, work, build)
    assert code == 2, out + err
    assert err == (f"{key} in {STATE_BUCKET} {words}.\n"
                   "A stored file is written once and never changed or removed, so something is wrong.\n"
                   "Nothing was compared: stop, and tell the session.\n")
    assert out == "" and build.calls == [] and not (work / "mac").exists()


@pytest.mark.parametrize("key", ["../../escaped.txt", "/escaped.txt", "weather/../../model/flights.parquet"])
def test_a_listed_key_that_is_no_stored_files_name_is_refused(check, forecast_state, forecast_models, tmp_path, capsys,
                                                              key):
    """Its key is the path it is written to, so one of another form could land outside inputs/."""
    if key.startswith("/"):
        key = str(tmp_path) + key  # an absolute path, and one a test may write to
    forecast_state.force(key, b"out")
    doc = dry_run(forecast_state, NEXT)
    doc["inputs"].append({"key": key, "size": 3, "sha256": hashlib.sha256(b"out").hexdigest()})
    set_dry_run(forecast_state, doc, NEXT)
    work, build = tmp_path / "work", Recording(started_build)
    code, out, err = run_main(check, capsys, forecast_state, forecast_models, work, build)
    assert code == 2, out + err
    assert err == (f"{key} is not the name of a weather file, a chance file or a verdict, though the dry run lists "
                   "it.\n"
                   "Nothing was compared: stop, and tell the session.\n")
    assert out == "" and build.calls == [] and ("read", key) not in forecast_state.ops
    assert not (tmp_path / "escaped.txt").exists()
    table = f"models/{BUILD}/flights.parquet"
    assert (work / "model" / "flights.parquet").read_bytes() == forecast_models.objects[table]


def test_a_dry_run_with_no_stored_file_builds_from_an_empty_folder(check, forecast_state, forecast_models, tmp_path,
                                                                   capsys):
    """The first dry run with the recipe on, before any weather is stored: the build still wants the folder."""
    doc = dry_run(forecast_state, NEXT) | {"inputs": []}
    set_dry_run(forecast_state, doc, NEXT)
    work, build = tmp_path / "work", Recording(started_build)
    code, out, err = run_main(check, capsys, forecast_state, forecast_models, work, build)
    assert build.calls == [(work / "model", work / "mac", work / "inputs")]
    assert (work / "inputs").is_dir() and files_in(work / "inputs") == {}
    assert "stored weather, chance and verdict files read by both: 0" in out.splitlines() and err == ""
    assert forecast_state.ops == [("list", "dry-run/"), ("read", NEXT)]


def test_a_dry_run_without_inputs_compares_as_before(check, state, models, tmp_path, capsys):
    """With the recipe off the dry run's file names no stored files: none is read, whatever the bucket holds, and the
    build is given no folder."""
    assert "inputs" not in dry_run(state)
    state.force(WEATHER, b"a stored file")
    work, build = tmp_path / "work", Recording()
    code, out, err = run_main(check, capsys, state, models, work, build)
    assert code == 0, out + err
    assert build.calls == [(work / "model", work / "mac", None)]
    assert sorted(p.name for p in work.iterdir()) == ["mac", "model"]
    assert "stored" not in out and err == ""
    assert state.ops == [("list", "dry-run/"), ("read", DRY_RUN)]


def test_the_proof_builds_with_the_sentence_checks_on(check):
    """Deviations 1: only the tests turn the sentence checks off. The proof builds as this machine builds, with every
    check the function's build runs."""
    assert inspect.signature(check.compare).parameters["build"].default is timeline.build.build
    assert inspect.signature(check.main).parameters["build"].default is timeline.build.build
    assert b"check_sentences" not in SCRIPT.read_bytes()
