"""For the nightly record's tests (docs/nightly-record.md): the night's clock, a gate time, a manifest as the model's
function writes one with the archive's facts, a text in the frozen code's form, a stand-in for the frozen code's
`main`, and a small model built once for a test module. Every figure here is made up."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import pytest

import publisher_helpers
from timeline.record import SIGNS, TAG

NOW = datetime(2026, 12, 17, 2, 20, 31, tzinfo=timezone.utc)
GATE_AT = "2027-01-16T22:00:00Z"  # in the form the frozen code writes a time: UTC, ending in Z
ARCHIVE_BUCKET = "flights-archive-archivebucket-test"
# The manifest's facts about the archive, as nightly.archive.Listing.summary() gives them for each listing
ARCHIVE = {
    "receipts": {"objects": 34018, "bytes": 40311482, "listing_sha256": "1f" * 32,
                 "newest_key": "receipts/date=2026-12-17/014002Z-5f1e2d3c4b5a.json"},
    "raw": {"objects": 4398, "bytes": 1530227109, "listing_sha256": "2e" * 32,
            "newest_key": "raw/date=2026-12-17/013003Z-9a8b7c6d5e4f/page-000.json.gz"},
}


def manifest(build_id: str, tables: dict[str, bytes]) -> bytes:
    """publisher_helpers.manifest with the archive's facts added, as the model's function writes them
    (nightly.output.manifest): the archive bucket's name, and for receipts/ and raw/ the objects, the bytes, the newest
    key and the listing's SHA-256."""
    doc = json.loads(publisher_helpers.manifest(build_id, tables))
    doc["archive"] = {"bucket": ARCHIVE_BUCKET, **ARCHIVE}
    return json.dumps(doc, sort_keys=True, indent=2).encode()


def result_text(gate_at: str | None, passes: dict[str, bool], row_cancelled: int = 217, days: float = 61.5) -> bytes:
    """A text in the frozen code's form (timeline.record's `_text`: keys sorted, indent 2, a final newline): its
    start, `gate_at`, the row's count and days, and for each of S1 to S4 a lift and scores, its lift.passes from
    `passes` (False for a sign not named). Every sign clears the floor, so each sign that did not pass has a
    clears_floor that is the opposite of its passes: reading the wrong field shows."""
    signs = {}
    for n, sign in enumerate(SIGNS):
        lift = {"cancelled_with": 31 + n, "flights_with": 802 + n, "cancelled_without": 160 - n,
                "flights_without": 11344 - n, "airlines": 9, "days": 23, "clears_floor": True, "times": 2.84,
                "times_from": 1.9, "times_to": 4.25, "se_log": 0.205, "passes": passes.get(sign, False)}
        scores = {"one_rate": 0.0182, "split": 0.0179, "gain": 0.0003, "gain_from": 0.0001, "gain_to": 0.0005}
        signs[sign] = {"lift": lift, "scores": scores}
    plain = {"start": "2026-11-15T22:00:00Z", "gate_at": gate_at, "row_cancelled": row_cancelled, "days": days,
             "signs": signs}
    return (json.dumps(plain, sort_keys=True, indent=2) + "\n").encode()


def fake_record(progress: bytes, code: int = 0, result: bytes | None = None,
                calls: list | None = None) -> Callable[[list[str]], int]:
    """A stand-in for timeline.record.main: records (argv, the current folder, the bytes of a result.json already in
    its folder or None) in `calls`, writes `progress` to <--out>/<TAG>/progress.json, writes `result` to result.json
    beside it when given and none is there (as the frozen code never replaces one), and returns `code`. A relative
    --out is read against the current folder, as the frozen code reads it."""
    def record_main(argv: list[str]) -> int:
        folder = Path(argv[argv.index("--out") + 1]) / TAG
        stored = folder / "result.json"
        if calls is not None:
            calls.append((argv, Path.cwd(), stored.read_bytes() if stored.exists() else None))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "progress.json").write_bytes(progress)
        if result is not None and not stored.exists():
            stored.write_bytes(result)
        return code
    return record_main


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory) -> Path:
    """publisher_helpers.small_model, built once for the test module that imports this fixture."""
    return publisher_helpers.small_model(tmp_path_factory.mktemp("small"))
