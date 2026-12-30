"""The forecast model's recipe (src/timeline/recipe.py; docs/forecast-model.md, "The freeze"): its switches, its start,
the learned values, the files its tag holds, what those files may import, and that nothing in src/timeline/ reads a
clock, chance or the network. Expected values by hand."""
import ast
import hashlib
import re
import runpy
import sys
from datetime import datetime, time
from pathlib import Path

import pytest

from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import airports, words
from timeline.recipe import LIMITS, LIVE, Limits, Recipe, Weights

ROOT = Path(__file__).resolve().parent.parent
# The recipe's files: what the tag holds. Everything else stays free to change.
HELD = ("src/timeline/recipe.py", "src/timeline/airports.py", "src/timeline/weather.py", "src/timeline/pooled.py",
        "src/timeline/chances.py", "src/timeline/trial.py", "src/timeline/learn.py", "src/timeline/blend.py",
        "tests/test_forecast_free_rules.py")
HELD_SHA256: dict[str, str] = {  # each held file's SHA-256 in the tagged commit; empty until there is a start
    "src/timeline/recipe.py":
        "9f18c6b0c2be9545f9372102cfa5e6e3d548b65bbbc0886f665eb904984d8734",
    "src/timeline/airports.py":
        "724781aab2d8854ffd988839f62a3108b07bbfc0e885fbfeab4d65ae6dab2f1c",
    "src/timeline/weather.py":
        "256065493233a030bbecb850419e287dbe3ac21a87860b2c68685637fd9f285a",
    "src/timeline/pooled.py":
        "c568c4cede05b57c580bd6533897a34b47da21bbc1e72db1a2aa0ab9e5e773c3",
    "src/timeline/chances.py":
        "c4d4296a992b09a8f1b46866c9f2c3dc2c27180ef81ac7310543d75af58495e3",
    "src/timeline/trial.py":
        "4946fa5628b017dfc5fbc818ee72264a6cfed2996d1b235e37c0bffdc9040ea5",
    "src/timeline/learn.py":
        "72ac93b569a96212cb6d35cc4fa930f55ab898c55fc10fe7fec103399e27588c",
    "src/timeline/blend.py":
        "58ecdf930fcd2174b34fd3418c28cc08642bdbd5cd7cf21e23e5c95a9d302bfc",
    "tests/test_forecast_free_rules.py":
        "4950ff2c3e28f15a9a971b4294a84c440a39dcaf5ded1dde6b5b1dd71419f21b",
}
FEEDERS = ("src/timeline/inputs.py", "src/timeline/forecast.py")  # free: they open files for the held ones

MAY_IMPORT = {f"timeline.{name}" for name in ("recipe", "airports", "weather", "pooled", "chances", "trial", "blend",
                                              "counting", "rates", "load")}
BLENDS_OWN = {"timeline.counting", "timeline.display", "timeline.rates", "timeline.words"}

# What tells the time, or gives chance or the network, by the name of its module; and by the name of a date's own way.
MOVING = {"asyncio", "ftplib", "http", "imaplib", "poplib", "random", "sched", "secrets", "select", "selectors",
          "smtplib", "socket", "socketserver", "ssl", "time", "timeit", "urllib", "uuid", "webbrowser", "xmlrpc"}
CLOCKS = {"now", "today", "utcnow"}
BESIDE = {"duckdb", "model"}  # all that src/timeline/ may import from outside itself and the standard library

PAIR = Weights(airline=100, number=14)
START = datetime(2027, 1, 31, 22)  # a made-up start: 1 February 2027, 00:00 in Israel


# --- the switches ----------------------------------------------------------------------------------

def test_the_recipe_is_off_until_both_pairs_are_set():
    both = {"delays": PAIR, "cancellations": PAIR}
    assert not Recipe({}, LIMITS, None).on
    assert not Recipe({"delays": PAIR}, LIMITS, None).on
    assert not Recipe({"cancellations": PAIR}, LIMITS, None).on
    assert Recipe(both, LIMITS, None).on
    assert Recipe({}, LIMITS, None).version == "rehearsal"
    assert Recipe(both, LIMITS, None).version == "rehearsal"
    assert Recipe(both, LIMITS, START).version == "forecast-v1"
    for weights in ({}, {"delays": PAIR}, {"cancellations": PAIR}):
        with pytest.raises(ValueError, match="start"):
            Recipe(weights, LIMITS, START)


def starts_a_day(start: datetime | None) -> bool:
    return start is None or words.il_time(start).time() == time(0)


def test_a_start_is_an_israel_midnight(israeli_machine):
    assert starts_a_day(LIVE.start)
    assert starts_a_day(START) and not starts_a_day(datetime(2027, 2, 1))  # midnight UTC is 02:00 in Israel


def test_the_learned_values_are_the_designs():
    """docs/forecast-model.md, "Bad weather" and "What is learned, and when". From the tag on the held files' SHA-256
    keeps them; until then nothing else does, and the tag would freeze a slip."""
    assert LIVE.limits == LIMITS == Limits(gust_kmh=60, visibility_m=400, snow_cm=1)
    assert LIVE.weights == {"delays": Weights(airline=20, number=10), "cancellations": Weights(airline=500, number=200)}


# --- where the airports are ------------------------------------------------------------------------

def test_the_airports_positions():
    """Three by hand, from a map: two figures the wrong way round, or a row of another airport, would be far off."""
    places = runpy.run_path(airports.__file__)["POSITIONS"]  # not the shared one: a row a test took out comes back last
    for code, lat, lon in (("TLV", 32.0, 34.9), ("JFK", 40.6, -73.8), ("ATH", 37.9, 23.9)):
        assert places[code] == pytest.approx((lat, lon), abs=0.1)
    assert all(re.fullmatch("[A-Z]{3}", code) for code in places) and list(places) == sorted(places)
    assert all(-90 <= lat <= 90 and -180 <= lon <= 180 for lat, lon in places.values())
    assert len(set(places.values())) == len(places) == 3264


# --- the held files --------------------------------------------------------------------------------

def test_the_held_files_are_the_tags():
    """Stands for as long as this version is scored or shown: a held file that changes is a new version, with files, a
    tag and a start of its own."""
    if LIVE.start is None:
        assert HELD_SHA256 == {}
    else:
        assert HELD_SHA256 == {path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in HELD}


def every_import(source: str) -> set[str]:
    """What a module of the timeline package imports: "timeline.rates" for any way of writing that import, and the top
    package's name for any other."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            package = ["timeline"] if node.level == 1 else []  # more dots reach above the package
            base = package + (node.module.split(".") if node.module else [])
            if base in ([], ["timeline"]):  # `from . import rates`: the names are modules
                names |= {".".join([*base, alias.name]) for alias in node.names}
            else:
                names.add(".".join(base))
    parts = [name.split(".") for name in names]
    return {".".join(p[:2]) if p[0] == "timeline" else p[0] for p in parts}


def imports(source: str) -> set[str]:
    """Those of them from outside the standard library."""
    return every_import(source) - sys.stdlib_module_names


def refused(path: str, source: str) -> set[str]:
    """The imports in `source` that the file at `path` may not have: for a held file all but MAY_IMPORT, for the blend
    all but its own, and for a file that feeds them the signs alone."""
    if path in FEEDERS:
        return imports(source) & {"timeline.record"}
    return imports(source) - (BLENDS_OWN if path == "src/timeline/blend.py" else MAY_IMPORT)


def source_of(path: str, root: Path = ROOT, start: datetime | None = LIVE.start) -> str:
    """The file's text. One not written yet skips its test by name; once there is a start, it fails it."""
    file = root / path
    if start is None and not file.exists():
        pytest.skip(f"{path} is not written yet")
    return file.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", [*(p for p in HELD if p.startswith("src/")), *FEEDERS])
def test_no_recipe_file_imports_the_signs_a_page_or_the_publisher(path):
    assert refused(path, source_of(path)) == set()


def test_the_held_test_leans_on_no_other_test():
    """What it took from a file of the tests folder could change what it holds without the tag noticing."""
    held = "tests/test_forecast_free_rules.py"
    assert {name for name in imports(source_of(held)) if not name.startswith("timeline.")} == {"pytest"}


def test_a_file_is_skipped_only_while_it_is_not_written(tmp_path):
    path = "src/timeline/weather.py"
    with pytest.raises(pytest.skip.Exception, match="src/timeline/weather.py is not written yet"):
        source_of(path, tmp_path, None)
    with pytest.raises(FileNotFoundError):
        source_of(path, tmp_path, START)
    (tmp_path / path).parent.mkdir(parents=True)
    (tmp_path / path).write_text("from . import record\n", encoding="utf-8")
    assert refused(path, source_of(path, tmp_path, None)) == {"timeline.record"}


@pytest.mark.parametrize("source, named", [
    ("from . import record", "timeline.record"), ("from .record import signs", "timeline.record"),
    ("from timeline import record", "timeline.record"), ("from timeline.record import signs", "timeline.record"),
    ("import timeline.record", "timeline.record"), ("def f():\n    from . import record", "timeline.record"),
    ("from . import counting, views", "timeline.views"), ("from .words import CANCELLED", "timeline.words"),
    ("from . import display", "timeline.display"), ("from . import inputs", "timeline.inputs"),
    ("from . import learn", "timeline.learn"), ("import timeline", "timeline"), ("from . import *", "timeline.*"),
    ("import publisher.handler", "publisher"), ("from publisher import notes", "publisher"),
    ("from .. import publisher", "publisher"), ("from ..publisher import notes", "publisher"),
    ("from model.rules import GAP_HOURS", "model"), ("import duckdb", "duckdb"),
])
def test_the_guard_refuses_any_other_import_in_a_held_file(source, named):
    assert refused("src/timeline/weather.py", source) == {named}


@pytest.mark.parametrize("source", [
    "from __future__ import annotations", "import math", "from datetime import datetime, timedelta",
    "from . import airports, blend, chances, counting, pooled, rates, recipe, trial, weather", "from .load import load",
    "from timeline.recipe import LIMITS", "import timeline.rates",
])
def test_the_guard_allows_the_recipe_the_counting_and_the_standard_library(source):
    assert refused("src/timeline/weather.py", source) == set()


def test_the_blend_and_the_files_that_feed_the_recipe_have_rules_of_their_own():
    pages = "from . import display, record, views, words"
    assert refused("src/timeline/blend.py", pages) == {"timeline.record", "timeline.views"}
    for path in FEEDERS:
        assert refused(path, pages) == {"timeline.record"}


# --- the same input, the same pages ----------------------------------------------------------------

def moving(source: str) -> set[str]:
    """What in `source` could make the same model and stored files give other pages: an import of the time, chance or
    the network, one from outside that BESIDE does not name, and a date's own way to ask the clock, called or handed
    on."""
    asked = {f".{node.attr}" for node in ast.walk(ast.parse(source))
             if isinstance(node, ast.Attribute) and node.attr in CLOCKS}
    outside = {name for name in imports(source) if name.split(".")[0] != "timeline"} - BESIDE
    return every_import(source) & MOVING | outside | asked


@pytest.mark.parametrize("path", sorted((ROOT / "src" / "timeline").rglob("*.py")), ids=lambda path: path.name)
def test_nothing_in_the_timeline_reads_a_clock_chance_or_the_network(path):
    """None has a reason to today. One that gets a good one is named here, with it."""
    assert moving(path.read_text(encoding="utf-8")) == set()


@pytest.mark.parametrize("source, named", [
    ("import time", "time"), ("from time import monotonic", "time"), ("def f():\n    import time as t", "time"),
    ("import random", "random"), ("from random import shuffle", "random"), ("import secrets, uuid", "secrets uuid"),
    ("import urllib.request", "urllib"), ("from urllib import request", "urllib"), ("import http.client", "http"),
    ("from datetime import datetime\nat = datetime.now()", ".now"),
    ("from datetime import datetime, timezone\nat = datetime.now(timezone.utc)", ".now"),
    ("import datetime as d\nat = d.datetime.utcnow()", ".utcnow"),
    ("from datetime import date\nd = date.today()", ".today"),
    ("from datetime import datetime\nclock = datetime.now", ".now"),
    ("import requests", "requests"), ("import numpy.random", "numpy"),
])
def test_a_clock_chance_or_the_network_is_seen(source, named):
    assert moving(source) == set(named.split())


def test_a_time_from_the_model_or_a_files_name_is_no_clock():
    assert moving("import duckdb, json\nfrom datetime import datetime, time, timedelta\n"
                  "from model.rules import GAP_HOURS\nfrom . import chances\nmidnight = datetime.combine(now.last, time())\n"
                  "run = datetime.strptime(name, form)") == set()
