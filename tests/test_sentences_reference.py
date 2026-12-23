"""The sentence checks on the reference build (docs/nightly-site.md, "The sentence checks", "The reference"): on the
copy of model build 20261210T074913Z-6beddde9 kept on the owner's Mac, each check reproduces the design's "Today"
figures exactly, and the build hands back that night's facts. The copy is local, so these tests run on the Mac and
skip in CI; they read the copy and write nothing."""
import hashlib
from datetime import datetime
from pathlib import Path

import pytest

from publisher_helpers import OFF
from timeline import blend, build, counting, sentences
from timeline.load import load
from timeline.sentences import Reading

ROOT = Path(__file__).resolve().parent.parent
REFERENCE = ROOT / "data" / "model-20261210T074913Z-6beddde9"
pytestmark = pytest.mark.skipif(not (REFERENCE / "flights.parquet").exists(),
                                reason="the kept copy of build 20261210T074913Z-6beddde9 is on the owner's Mac only")

# The three tables' SHA-256, by `shasum -a 256` on 2026-12-10: other bytes fail, they do not skip.
SHA256 = {"flights": "f73b7a5b33a899ca37b4702afa9b19c4826c76470d16b42c8cc6b53e29167213",
          "observations": "d0e6833f02da1180a13b0ea05c8517d4cb655ffb966b66cd8bee05cf49b748d6",
          "snapshots": "f444b45e67eb945a78aca4fc65b8768f74b5e0010b0a3e43885c65d5e0e42538"}
# The design's "Today" column: 16 of 13,754; 631 of 1,261; 4,490 of 6,769; 39 of 12,784, 87 of 12,481 and 111 of 12,061.
TODAY = (Reading(2, ((16, 13754),), True), Reading(3, ((631, 1261),), True), Reading(4, ((4490, 6769),), True),
         Reading(5, ((39, 12784), (87, 12481), (111, 12061)), True))


@pytest.fixture(scope="module")
def model():
    return load(REFERENCE)


def test_the_kept_copy_is_the_reference_build():
    assert {table: hashlib.sha256((REFERENCE / f"{table}.parquet").read_bytes()).hexdigest()
            for table in SHA256} == SHA256


def test_the_checks_read_the_designs_today_figures(model):
    table, obs, snaps = model
    flights_ = counting.flights(table, counting.last_sighting(snaps))
    assert sentences.read(table, flights_, blend.records(table, obs, snaps)) == TODAY


def test_the_build_hands_back_the_nights_facts(model):
    facts = build.render(*model, recipe=OFF).facts
    assert facts.board_time == datetime(2026, 12, 10, 7, 46, 45)
    assert facts.story == "6H 972 · New York to Tel Aviv, 11 December"
    assert facts.names_waiting == ()  # the eight names approved 2026-12-10 are kept
    assert facts.names_fallback == ()
    assert facts.readings == TODAY
