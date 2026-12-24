"""The script that fetches what the nightly job last published from (scripts/fetch_published.py; docs/forecast-model.md,
"Where it runs", "The same input still gives the same pages"): the published build's tables, not the newest build's, and
the stored weather, chance and verdict files; what it refuses; and that a run that stops keeps nothing.

The buckets are what a night of the function leaves, run() on the small model with a made-up recipe on, and a newer
model build beside the published one. In memory: nothing here calls the weather service or AWS."""
from __future__ import annotations

import importlib.util
import inspect
import json
import shlex
from collections.abc import Iterator
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import ClientError, ProfileNotFound

import test_publisher_verdict as verdicts
from model.build import TABLES
from nightly.bucket import MemoryBucket, S3Bucket
from publisher.bucket import MemorySiteBucket
from publisher.notes import STATE_KEY
from publisher.source import TABLES as THREE
from publisher_helpers import BUILD, MODEL_BUCKET, STATE_BUCKET, add_build, config, model_bucket, small_model
from test_forecast_build import ON
from test_publisher_forecast import CHANCES, PLACES, START, WEATHER, Service, build
from test_publisher_handler import World
from timeline import airports
from timeline.build import MARKER
from timeline.recipe import LIMITS, LIVE, Recipe

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "fetch_published.py"
MANIFEST = f"models/{BUILD}/manifest.json"
NEWER = "20261212T014015Z-1a2b3c4d"
STARTED = Recipe(ON.weights, LIMITS, START)  # its test has started, so the chance files are needed too


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("fetch_published_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def night(tmp_path_factory) -> Iterator[World]:
    """One published night. The made-up positions stay for the build of the test that builds."""
    root = tmp_path_factory.mktemp("night")
    with pytest.MonkeyPatch.context() as placed:
        for code, position in PLACES.items():
            placed.setitem(airports.POSITIONS, code, position)
        world = World(config(root), model_bucket(small_model(root)), MemorySiteBucket(), MemoryBucket(STATE_BUCKET))
        assert world.night(build, fetch=Service(), recipe=ON)["action"] == "published"
        yield world


@pytest.fixture
def models(night) -> MemoryBucket:
    """The model bucket a day later: a newer build has moved latest.json on."""
    bucket = MemoryBucket(MODEL_BUCKET, night.models.objects)
    add_build(bucket, {table: b"a newer table" for table in TABLES}, NEWER)
    return bucket


@pytest.fixture
def state(night) -> MemoryBucket:
    return MemoryBucket(STATE_BUCKET, night.state.objects)


@pytest.fixture
def fetch(tool, state, models, capsys):
    """main() on the two buckets; returns its exit code, its output and its errors."""
    def run(out: Path, recipe: Recipe = ON) -> tuple[int, str, str]:
        code = tool.main(["--state-bucket", STATE_BUCKET, "--model-bucket", MODEL_BUCKET, "--out", str(out)],
                         opener={STATE_BUCKET: state, MODEL_BUCKET: models}.__getitem__, recipe=recipe)
        return code, *capsys.readouterr()
    return run


def files_in(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def published(models: MemoryBucket) -> dict[str, bytes]:
    return {f"model/{table}.parquet": models.objects[f"models/{BUILD}/{table}.parquet"] for table in THREE}


# --- what it fetches -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("recipe, keys", [(ON, [WEATHER]), (STARTED, [WEATHER, CHANCES])],
                         ids=["before the test's start", "after it"])
def test_the_published_model_and_its_stored_files(fetch, state, models, tmp_path, recipe, keys):
    out = tmp_path / "new" / "published"
    code, said, err = fetch(out, recipe)
    assert (code, err) == (0, "")
    assert files_in(out) == published(models) | {f"inputs/{key}": state.objects[key] for key in keys}
    assert said == (f"The last site the nightly job published: model build {BUILD}, the airport's list up to "
                    "2026-12-10T08:00:00Z.\n"
                    f"Its model is in {out}/model\n"
                    f"The stored weather, chance and verdict files are in {out}/inputs ({len(keys)})\n"
                    "To build a site from them:\n"
                    f"    PYTHONPATH=src .venv/bin/python -m timeline.build --model {out}/model --inputs {out}/inputs "
                    "--out <a new folder>\n")
    # read-only, both buckets, and latest.json is never looked at
    assert {op for op, _ in state.ops + models.ops} == {"read", "list", "download"}
    assert models.ops[0] == ("read", MANIFEST) and ("read", "latest.json") not in models.ops


def test_a_build_from_the_two_folders_is_the_published_site(fetch, night, tmp_path):
    out = tmp_path / "published"
    assert fetch(out)[0] == 0
    build(out / "model", out / "site", out / "inputs")
    pages = files_in(out / "site")
    assert pages.pop(MARKER) and pages == night.site.objects and len(pages) > 10


def test_the_build_follows_the_fetched_files(tool, tmp_path, monkeypatch):
    """A site whose pages change with the stored files: built from all that is fetched it is the published one, and with
    the verdict left out every flight page is another, and the two pages that tell of the chances."""
    world, out = verdicts.follows_a_verdict(tmp_path / "night", monkeypatch), tmp_path / "published"
    assert tool.main(["--state-bucket", STATE_BUCKET, "--model-bucket", MODEL_BUCKET, "--out", str(out)],
                     opener={STATE_BUCKET: world.state, MODEL_BUCKET: world.models}.__getitem__,
                     recipe=verdicts.STARTED) == 0

    def pages(name: str) -> dict[str, bytes]:
        verdicts.build(out / "model", out / name, out / "inputs")
        built = files_in(out / name)
        assert built.pop(MARKER)
        return built
    assert pages("site") == world.site.objects
    (out / "inputs" / verdicts.DELAYS).unlink()
    other = pages("without it")
    assert other.keys() == world.site.objects.keys()
    assert {path for path in other if other[path] != world.site.objects[path]} == {
        path for path in other if path.startswith("flight/") or path in ("how-it-works.html", "index.html")}


def test_with_no_file_stored_the_folder_is_there_and_empty(fetch, state, tmp_path):
    del state.objects[WEATHER]
    code, said, err = fetch(tmp_path)
    assert (code, err) == (0, "") and f"are in {tmp_path}/inputs (0)\n" in said
    assert (tmp_path / "inputs").is_dir() and files_in(tmp_path / "inputs") == {}


def test_the_command_it_prints_takes_a_folder_with_a_space_in_its_name(fetch, tmp_path):
    out = tmp_path / "my files"
    said = fetch(out)[1].splitlines()[-1]
    assert shlex.split(said.partition(" --out ")[0])[-4:] == ["--model", f"{out}/model", "--inputs", f"{out}/inputs"]


# --- what it refuses -----------------------------------------------------------------------------------------------

def nothing_kept(out: Path) -> bool:
    return not out.exists() or not any(out.iterdir())


def test_a_model_the_clean_up_removed_is_refused(fetch, models, tmp_path):
    for key in [key for key in models.objects if key.startswith(f"models/{BUILD}/")]:
        del models.objects[key]
    assert fetch(tmp_path / "out") == (2, "", (
        f"{MODEL_BUCKET} holds no {MANIFEST}: the model of the last published site is gone.\n"
        "A model is removed after 30 days: run this again after the next night that publishes.\n"
        "If the site was published in the last 30 days, check the bucket: it is the model stack's ModelBucketName "
        "output.\n"
        "Nothing was kept.\n"))
    assert models.ops == [("read", MANIFEST)] and nothing_kept(tmp_path / "out")


def test_a_model_half_removed_is_gone_too(fetch, models, tmp_path):
    """The clean-up stopped after the flights, the first in key order: the manifest is still there."""
    del models.objects[f"models/{BUILD}/flights.parquet"]
    code, said, err = fetch(tmp_path / "out")
    assert (code, said) == (2, "") and nothing_kept(tmp_path / "out")
    assert err.startswith(f"{MODEL_BUCKET} holds {MANIFEST}, but not every table it names: the model of the last "
                          "published site is gone.\nA model is removed after 30 days: run this again after the next ")


def test_a_manifest_that_is_not_json_is_refused(fetch, models, tmp_path):
    models.force(MANIFEST, b"not JSON")
    assert fetch(tmp_path / "out") == (2, "", (
        f"{MANIFEST} in {MODEL_BUCKET} is not a JSON object. Nothing was kept. Tell the session.\n"))
    assert nothing_kept(tmp_path / "out")


@pytest.mark.parametrize("file", [False, True], ids=["a folder in use", "a file"])
def test_a_folder_in_use_is_refused_before_any_bucket_is_opened(tool, tmp_path, capsys, file):
    out = tmp_path / "out"
    if file:
        out.write_text("mine\n")
    else:
        out.mkdir()
        (out / "notes.txt").write_text("mine\n")
    assert tool.main(["--state-bucket", "b", "--model-bucket", "m", "--out", str(out)],
                     opener=lambda name: pytest.fail("a bucket was opened")) == 2
    assert capsys.readouterr() == ("", f"{out} is not an empty folder: give a new folder, or an empty one\n")
    assert files_in(tmp_path) == {"out" if file else "out/notes.txt": b"mine\n"}


def test_a_bucket_that_is_not_the_publishers_is_refused(fetch, state, models, tmp_path):
    del state.objects[STATE_KEY]
    assert fetch(tmp_path / "out") == (2, "", (
        f"{STATE_BUCKET} holds no {STATE_KEY}, so it is not the publisher's private bucket. Nothing was fetched. Use "
        "the publish stack's StateBucketName output.\n"))
    assert models.ops == [] and nothing_kept(tmp_path / "out")


def test_a_state_of_another_format_is_refused(fetch, state, models, tmp_path):
    state.force(STATE_KEY, json.dumps(json.loads(state.objects[STATE_KEY]) | {"format": 2}).encode())
    code, said, err = fetch(tmp_path / "out")
    assert (code, said) == (2, "") and models.ops == [] and nothing_kept(tmp_path / "out")
    assert err == (f"{STATE_KEY} in {STATE_BUCKET} is of format 2; this code reads and writes format 1. Nothing was "
                   "kept. Tell the session.\n")


def test_a_table_that_is_not_the_manifests_is_refused(fetch, models, tmp_path):
    key = f"models/{BUILD}/snapshots.parquet"  # the last of the three: the others are fetched by then
    models.force(key, models.objects[key][:-1] + b"?")
    code, said, err = fetch(tmp_path / "out")
    assert (code, said) == (2, "") and nothing_kept(tmp_path / "out")
    assert err.startswith(f"snapshots: {key} has SHA-256 ")
    assert err.endswith(". Nothing was kept. Tell the session.\n") and err.count("\n") == 1


def test_a_strange_file_among_the_stored_ones_is_refused(fetch, state, tmp_path):
    state.force("weather/notes.txt", b"mine")
    assert fetch(tmp_path / "out") == (2, "", (
        "weather/notes.txt is not the name of a weather file, a chance file or a verdict. Nothing was kept. Tell the "
        "session.\n"))
    assert nothing_kept(tmp_path / "out")


# --- a run that stops ----------------------------------------------------------------------------------------------

DENIED = ClientError({"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "GetObject")
AWS = ("Stopped by an AWS error: An error occurred (AccessDenied) when calling the GetObject operation: Access Denied. "
       "Nothing was kept. Mend it and run the same command again.\n")
MAC = ("Stopped by an error on this Mac: [Errno 28] No space left on device. Nothing was kept. Mend it and run the "
       "same command again.\n")


@pytest.mark.parametrize("fault, said", [(DENIED, AWS), (OSError(28, "No space left on device"), MAC)],
                         ids=["AWS", "this Mac"])
def test_a_run_that_stops_keeps_nothing_and_can_be_run_again(fetch, state, models, tmp_path, fault, said):
    """It stops at the last file: the model is fetched by then, and half of it all would pass for the whole."""
    state.fail["download", WEATHER] = [fault]
    out = tmp_path / "out"
    assert fetch(out) == (2, "", said)
    assert ("download", f"models/{BUILD}/flights.parquet") in models.ops and nothing_kept(out)
    assert fetch(out)[0] == 0 and len(files_in(out)) == 4


def test_ctrl_c_keeps_nothing(fetch, state, tmp_path):
    state.fail["list", "weather/"] = [KeyboardInterrupt()]
    with pytest.raises(KeyboardInterrupt):
        fetch(tmp_path / "out")
    assert nothing_kept(tmp_path / "out")


def test_a_profile_that_is_missing_and_another_identity_are_one_plain_line(tool, tmp_path, capsys):
    given = ["--state-bucket", "b", "--model-bucket", "m", "--out", str(tmp_path / "out")]
    for fault, said in ((ProfileNotFound(profile="flights-sam"), "Stopped by an AWS error: The config profile "
                         "(flights-sam) could not be found. Nothing was kept. Mend it and run the same command again."),
                        (tool.Refused("AWS identity someone else: nothing read"),
                         "AWS identity someone else: nothing read")):
        def opener(name: str):
            raise fault
        assert tool.main(given, opener=opener) == 2
        assert capsys.readouterr() == ("", said + "\n")


@pytest.mark.parametrize("name", ["s3://the-state-bucket", ""])
def test_what_is_no_buckets_name_is_said_in_one_line(tool, tmp_path, capsys, name):
    """By boto3's own check of a name, made before it sends anything. The address is this machine's, where nothing
    listens, so that no test reaches AWS whatever that check does."""
    def opener(name: str) -> S3Bucket:
        return S3Bucket(boto3.client("s3", region_name="il-central-1", endpoint_url="http://127.0.0.1:9",
                                     aws_access_key_id="x", aws_secret_access_key="x"), name)
    given = ["--state-bucket", name, "--model-bucket", "the-model-bucket", "--out", str(tmp_path / "out")]
    assert tool.main(given, opener=opener) == 2
    assert capsys.readouterr() == ("", (
        f"One of these is not a bucket's name: {name!r}, 'the-model-bucket'. Nothing was fetched. Use the publish "
        "stack's StateBucketName output and the model stack's ModelBucketName output as they are, without s3://.\n"))


def test_the_command_uses_the_live_recipe_and_the_checks_own_identity_check(tool):
    import nightly_check  # found once the script has put its own folder on the path

    parameters = inspect.signature(tool.main).parameters
    assert parameters["recipe"].default is LIVE
    assert parameters["opener"].default is nightly_check.open_bucket and tool.Refused is nightly_check.Refused
