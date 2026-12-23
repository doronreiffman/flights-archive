"""For the nightly site publish's tests: the night's settings and clock, a small model the real build accepts, a model
bucket as the model's function leaves it, the site build with its sentence checks off, and a stand-in build that
records what it was given."""
from __future__ import annotations

import functools
import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import model.build
import timeline.build
from model.build import TABLES
from model.stage import fingerprint
from model_helpers import row, write_receipt, write_snapshot
from nightly.bucket import MemoryBucket
from nightly.handler import Runtime
from publisher.handler import Config
from timeline import blend, forecast, rates
from timeline.build import Built, Facts
from timeline.recipe import LIMITS, Recipe
from timeline.sentences import Reading

NOW = datetime(2026, 12, 11, 2, 0, 15, tzinfo=timezone.utc)
RUNTIME = Runtime("1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f809", 3008, lambda: 800.0)
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ADDRESS = "https://hc-ping.com/abc"
BUILD = "20261211T014015Z-1a2b3c4d"
MODEL_BUCKET = "flights-archive-model-modelbucket-x1y2z3"
SITE_BUCKET = "flights-archive-site-sitebucket-test"  # publisher.bucket.MemorySiteBucket's own
STATE_BUCKET = "flights-archive-publish-statebucket-test"
TOPIC_ARN = "arn:aws:sns:il-central-1:123456789012:flights-archive-publish-names"  # AWS's example account

# The small model's two boards, 18 hours and 18 h 15 min before NOW: the site fixture's flights
# (tests/test_timeline_build.py), a day later in the year so that the board is fresh at NOW.
FIRST_BOARD = datetime(2026, 12, 10, 7, 45)
LAST_BOARD = datetime(2026, 12, 10, 8, 0)
LY1 = row(sched_local="2026-12-11T10:00:00")
CODESHARE = [row(airline="EY", flight_no="607", sched_local="2026-12-11T12:00:00", counters="12-21"),
             row(airline="LY", flight_no="9614", sched_local="2026-12-11T12:00:00", counters="12-21")]
CANCELS = row(airline="IZ", flight_no="991", sched_local="2026-12-11T10:00:00", airport="ATH", city_en="ATHENS")
CANCELLED = row(airline="IZ", flight_no="991", sched_local="2026-12-11T10:00:00", airport="ATH", city_en="ATHENS",
                status="CANCELED", status_he="מבוטל")

# The four sentence checks' counts on model build 20261210T074913Z-6beddde9 (docs/nightly-site.md, "The sentence
# checks", "Today"), as a build with the checks on hands them back.
READINGS = (Reading(2, ((16, 13754),), True), Reading(3, ((631, 1261),), True), Reading(4, ((4490, 6769),), True),
            Reading(5, ((39, 12784), (87, 12481), (111, 12061)), True))
FACTS = Facts(board_time=(NOW - timedelta(hours=18)).replace(tzinfo=None),  # the model's naive UTC
              story="IZ 991 · Tel Aviv to Athens, 11 December", names_waiting=(), names_fallback=(),
              readings=READINGS)

# The forecast's recipe with no weights, for every build a test makes: LIVE has them from the day they are learned,
# and a build with them asks for the stored weather.
OFF = Recipe({}, LIMITS, None)
quiet_build = functools.partial(timeline.build.build, recipe=OFF, check_sentences=False)
# What a build with no page hands back for its chances.
NO_CHANCES = forecast.Result(
    days={}, figures={}, run=None, no_position=(), last=FACTS.board_time, pooled_=None, recipe=OFF,
    blended=blend.Records({}, {}, blend.Airport(rates.rate([]), {}, {}), {}))


def config(tmp_path: Path) -> Config:
    return Config(model_bucket=MODEL_BUCKET, site_bucket=SITE_BUCKET, state_bucket=STATE_BUCKET, topic_arn=TOPIC_ARN,
                  commit=COMMIT, healthcheck_url=ADDRESS, work_dir=tmp_path / "work")


def small_model(root: Path) -> Path:
    """A model built with model.build.build from two boards, each with its stored receipt; returns its folder,
    root / "model"."""
    raw, receipts = root / "raw", root / "receipts"
    first = write_snapshot(raw, FIRST_BOARD, [LY1, *CODESHARE, CANCELS])
    write_receipt(receipts, first, rows=4)
    last = write_snapshot(raw, LAST_BOARD, [row(sched_local="2026-12-11T10:00:00", est_local="2026-12-11T10:30:00"),
                                            *CODESHARE, CANCELLED])
    write_receipt(receipts, last, rows=4)
    model.build.build(raw, root / "model", receipts)
    return root / "model"


def manifest(build_id: str, tables: dict[str, bytes]) -> bytes:
    """A manifest as the model's function writes one, with what the publish reads: the build id, each table's key,
    bytes and SHA-256, and the fingerprint of the model code that built it."""
    entries = {table: {"key": f"models/{build_id}/{table}.parquet", "bytes": len(body),
                       "sha256": hashlib.sha256(body).hexdigest()} for table, body in tables.items()}
    return json.dumps({"build_id": build_id, "tables": entries, "code": {"model_fingerprint": fingerprint()}},
                      sort_keys=True, indent=2).encode()


def model_bucket(model_dir: Path, build_id: str = BUILD) -> MemoryBucket:
    """The five tables of `model_dir` under models/<build_id>/, its manifest beside them, and latest.json the same
    bytes as the manifest."""
    bucket = MemoryBucket(MODEL_BUCKET)
    add_build(bucket, {table: (model_dir / f"{table}.parquet").read_bytes() for table in TABLES}, build_id)
    return bucket


def add_build(bucket: MemoryBucket, tables: dict[str, bytes], build_id: str) -> None:
    """Another build of `tables` in `bucket`, written as the model's function would (no call in its ops), and the
    pointer moved onto it."""
    for table, body in tables.items():
        bucket.force(f"models/{build_id}/{table}.parquet", body)
    body = manifest(build_id, tables)
    bucket.force(f"models/{build_id}/manifest.json", body)
    bucket.force("latest.json", body)


def fake_build(files: dict[str, str | bytes], facts: Facts, calls: list) -> Callable[..., Built]:
    """A stand-in for timeline.build.build: records (model_dir, out_dir, the current folder) in `calls`, writes
    `files` and the marker into out_dir as the build writes them, and returns their counts with `facts` and no
    chances."""
    def build(model_dir: Path, out_dir: Path, inputs_dir: Path | None = None) -> Built:
        calls.append((model_dir, out_dir, Path.cwd()))
        timeline.build.write_site(files, out_dir)
        flight_pages = sum(key.startswith("flight/") for key in files)
        return Built({"days": sum(key.startswith("day/") for key in files), "flight_pages": flight_pages,
                      "flights": flight_pages}, facts, NO_CHANCES)
    return build
