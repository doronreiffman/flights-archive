"""Reading the model (docs/nightly-site.md, section 2, "Reading the model"): latest.json read once, a model of other
model code refused, and exactly the three tables timeline.load.load() reads fetched, each checked by size and SHA-256.

The model bucket here holds what the model's function writes: one night of nightly.handler.run, with the real
model.build, on small_archive. Each test gets its own copy of that bucket.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

import model.build
from model.stage import fingerprint
from nightly.bucket import MemoryBucket
from nightly.handler import Config, run
from nightly.output import POINTER
from nightly_helpers import NOW, RUNTIME, archive_bucket, small_archive
from publisher.source import ModelError, check_code, fetch_tables, read_pointer
from timeline.load import load

MODEL_BUCKET = "flights-archive-model-modelbucket-x1y2z3"
BUILD = "20261120T014003Z-1a2b3c4d"  # NOW and RUNTIME's request id
THREE = ("flights", "observations", "snapshots")  # the tables timeline.load.load() reads, written out here
OTHER = "0123456789ab" + "d" * 52  # a model fingerprint that is not this checkout's


@pytest.fixture(scope="module")
def night(tmp_path_factory) -> dict[str, bytes]:
    """The model bucket's objects after one night of the model's function on small_archive, with the real build."""
    root = tmp_path_factory.mktemp("night")
    raw, receipts = small_archive(root / "data")
    models = MemoryBucket(MODEL_BUCKET)
    cfg = Config(archive_bucket="flights-archive-archive", model_bucket=MODEL_BUCKET, work_dir=root / "work")
    run(cfg, archive_bucket(raw, receipts), models, RUNTIME, lambda: NOW, lambda url, message: None,
        build=model.build.build, extensions=lambda: [])
    return dict(models.objects)


@pytest.fixture
def models(night) -> MemoryBucket:
    return MemoryBucket(MODEL_BUCKET, night)


def pointer(models: MemoryBucket) -> dict:
    return json.loads(models.objects[POINTER])


def client_error(code: str, status: int) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}, "ResponseMetadata": {"HTTPStatusCode": status}},
                       "GetObject")


# --- latest.json ---------------------------------------------------------------------------------------------------

def test_the_pointer_is_read_once(models):
    manifest = read_pointer(models)
    assert manifest == pointer(models)
    assert manifest["build_id"] == BUILD
    assert models.ops == [("read", "latest.json")]  # one read, and no listing


@pytest.mark.parametrize("how, reason", [
    ("no pointer", f"no latest.json in {MODEL_BUCKET}: no model to publish"),
    # without a list permission on the bucket, S3 answers a missing key with 403 (docs/nightly-site.md, section 5)
    ("403", f"latest.json in {MODEL_BUCKET} answered 403: missing, or not readable; the function has no list "
            "permission there; no model to publish"),
], ids=["no pointer", "403"])
def test_a_missing_pointer_is_no_model(models, how, reason):
    if how == "no pointer":
        del models.objects[POINTER]
    else:
        models.fail[("read", POINTER)] = [client_error("AccessDenied", 403)]
    # matched in full: an empty manifest also ends in a ModelError, with another reason
    with pytest.raises(ModelError, match=re.escape(reason)) as info:
        read_pointer(models)
    assert "no model to publish" in str(info.value)
    assert models.ops == [("read", POINTER)]


def test_another_error_is_raised_as_it_is(models):
    err = client_error("SlowDown", 503)
    models.fail[("read", POINTER)] = [err]
    with pytest.raises(ClientError) as info:
        read_pointer(models)
    assert info.value is err


@pytest.mark.parametrize("body, reason", [
    (b"not json", "latest.json is not JSON"),
    (b"[]", "latest.json is not a JSON object"),
    ("latest", "the manifest's build_id is not a build id: 'latest'"),  # a manifest whose build_id is "latest"
], ids=["not json", "a list", "build_id latest"])
def test_an_unreadable_pointer_fails(models, body, reason):
    if isinstance(body, str):
        body = json.dumps({**pointer(models), "build_id": body}).encode()
    models.objects[POINTER] = body
    with pytest.raises(ModelError, match=re.escape(reason)):
        read_pointer(models)


# --- the model's code -------------------------------------------------------------------------------------------

def test_a_model_of_other_code_is_refused(models):
    manifest = read_pointer(models)
    manifest["code"]["model_fingerprint"] = OTHER
    own = fingerprint()
    with pytest.raises(ModelError, match="other model code") as info:
        check_code(manifest, own)
    message = str(info.value)
    assert OTHER[:12] in message and own[:12] in message
    assert OTHER[:13] not in message and own[:13] not in message  # the first 12 hex characters of each


def test_the_same_code_passes(models):
    # the model's function wrote its own model.stage.fingerprint(): the same model code as this package's
    assert check_code(read_pointer(models), fingerprint()) is None


@pytest.mark.parametrize("change", ["no code", "no fingerprint", "code not an object"])
def test_a_manifest_without_the_code_is_refused(models, change):
    manifest = read_pointer(models)
    if change == "no code":
        del manifest["code"]
    elif change == "no fingerprint":
        del manifest["code"]["model_fingerprint"]
    else:
        manifest["code"] = "model"
    own = fingerprint()
    with pytest.raises(ModelError, match="names no code.model_fingerprint") as info:
        check_code(manifest, own)
    assert own[:12] in str(info.value)


# --- the three tables -------------------------------------------------------------------------------------------

def test_exactly_the_three_tables_named_are_fetched(models, tmp_path):
    manifest = read_pointer(models)
    tables = manifest["tables"]
    assert {"receipts", "snapshot_runs"} <= tables.keys()  # named in the manifest, and not fetched below
    models.ops.clear()
    dest = tmp_path / "model"  # made by fetch_tables
    fetch_tables(models, manifest, dest)
    assert models.ops == [("download", tables[table]["key"]) for table in THREE]
    assert sorted(path.name for path in dest.iterdir()) == [f"{table}.parquet" for table in THREE]
    for table in THREE:
        assert (dest / f"{table}.parquet").read_bytes() == models.objects[tables[table]["key"]]


@pytest.mark.parametrize("how, reason", [
    ("short", "bytes"),  # one byte fewer: the hash differs too
    ("changed", "SHA-256"),  # one byte changed, the same size
    ("bytes wrong", "bytes"),  # the manifest's size off by one, its SHA-256 right: only the size check catches it
])
def test_a_table_whose_size_or_hash_differs_fails(models, tmp_path, how, reason):
    manifest = read_pointer(models)
    key = manifest["tables"]["observations"]["key"]
    if how == "short":
        models.short.add(key)
    elif how == "changed":
        body = models.objects[key]
        models.objects[key] = body[:-1] + bytes([body[-1] ^ 1])
    else:
        manifest["tables"]["observations"]["bytes"] += 1
    with pytest.raises(ModelError, match=f"^observations: {re.escape(key)} .*{reason}"):
        fetch_tables(models, manifest, tmp_path / "model")


@pytest.mark.parametrize("change", ["no entry", "no key", "no bytes", "no sha256"])
def test_a_manifest_without_a_table_fails(models, tmp_path, change):
    manifest = read_pointer(models)
    if change == "no entry":
        del manifest["tables"]["snapshots"]
    else:
        del manifest["tables"]["snapshots"][change.removeprefix("no ")]
    models.ops.clear()
    with pytest.raises(ModelError, match="snapshots"):
        fetch_tables(models, manifest, tmp_path / "model")
    assert models.ops == []  # every entry is checked before the first download


def test_the_three_tables_are_the_ones_load_reads(models, tmp_path):
    manifest = read_pointer(models)
    fetch_tables(models, manifest, tmp_path / "three")
    whole = tmp_path / "whole"
    whole.mkdir()
    for table, entry in manifest["tables"].items():
        (whole / f"{table}.parquet").write_bytes(models.objects[entry["key"]])
    assert len(list(whole.iterdir())) == len(model.build.TABLES) == 5
    flights, observations, snapshots = load(whole)
    assert flights and observations and snapshots  # the small model has rows in each
    assert load(tmp_path / "three") == (flights, observations, snapshots)
