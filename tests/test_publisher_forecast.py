"""The forecast model's part of a night (src/publisher/forecast_files.py and its place in handler.py;
docs/forecast-model.md, "Where it runs"; docs/forecast-model-plan.md, Task 7): one weather run fetched and stored once,
the stored files read before the build, every chance stored before the first page goes up, what stops a night and what
does not, and three nights without weather failing the check after the site is published. Made-up weights, positions and
weather, in-memory buckets, and a real build of the small model; nothing here calls the weather service."""
from __future__ import annotations

import functools
import gzip
import hashlib
import http.client
import inspect
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import timeline.build
from nightly.bucket import ConditionFailed, MemoryBucket
from publisher import forecast_files, open_meteo, upload
from publisher.forecast_files import Item, WeatherFailed, alarm, failed_in_a_row, fetch_inputs, weather_step
from publisher.handler import run
from publisher.open_meteo import Fetched, Reply
from publisher_helpers import ADDRESS, BUILD, COMMIT, FACTS, NOW, STATE_BUCKET, fake_build
from test_forecast_build import ON, told
from test_forecast_weather import reply
from test_publisher_handler import (DRY_RUN, NOTE, SECOND, STATE, SUMMARY_KEYS, World, failed_with,  # noqa: F401
                                    model_dir, next_build, pages, prime_state, site_writes, state_doc, world)
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import airports, chances
from timeline.chances import InputError
from timeline.inputs import Folder, chances_key, verdict_key, weather_body, weather_key
from timeline.recipe import LIMITS, LIVE, Recipe
from timeline.weather import Flag

DAY = timedelta(days=1)
RUN = datetime(2026, 12, 9, 12)  # the run the small model's night reads: its last list is of 10 December, 08:00
BEFORE = [RUN - 3 * DAY, RUN - 2 * DAY, RUN - DAY]  # the three nights before it, oldest first
WEATHER = "weather/20261209T1200Z.json.gz"  # its file
CHANCES = "chances/20261211T020015Z.json.gz"  # a chance file written at NOW
PLACES = {"TLV": (0.0, 0.0), "ATH": (0.0, 1.0), "JFK": (0.0, 9.0)}  # made up; the airports the small model needs
START = datetime(2026, 12, 9, 22)  # a made-up start of the test: 10 December, 00:00 in Israel
build = functools.partial(timeline.build.build, check_sentences=False, recipe=ON)


@pytest.fixture(autouse=True)
def places(monkeypatch):
    for code, position in PLACES.items():
        monkeypatch.setitem(airports.POSITIONS, code, position)


class Service:
    """A made-up weather service, in place of open_meteo.fetch: calm weather at every place asked for but `lost`, and a
    record of each call."""

    def __init__(self, *lost: str, refused: str | None = None):
        self.lost, self.refused, self.calls = lost, refused, []

    def __call__(self, run: datetime, places) -> Fetched:
        self.calls.append((run, list(places), Path.cwd()))
        replies = {code: told(run, set()) for code, _ in places if code not in self.lost}
        return Fetched(replies, self.refused, {code: "TimeoutError: timed out" for code in self.lost})


def never(run: datetime, places) -> Fetched:
    raise AssertionError("the night asked the weather service")


def silent() -> Service:
    """Nothing arrives."""
    return Service(*PLACES)


def night(world: World, fetch=None, build=build, recipe: Recipe = ON, **kw) -> dict:
    return world.night(build, fetch=fetch or Service(), recipe=recipe, **kw)


def good(run: datetime) -> bytes:
    return weather_body(run, ["TLV", "ATH"], {code: told(run, set()) for code in ("TLV", "ATH")}, None)


def bad(run: datetime) -> bytes:
    """The weather file of a night on which nothing arrived."""
    return weather_body(run, ["TLV", "ATH"], {}, None)


def store(state: MemoryBucket, *files: tuple[datetime, bytes]) -> None:
    for run, body in files:
        state.force(weather_key(run), body)


def flags(state: MemoryBucket, key: str = CHANCES) -> set[Flag]:
    """The flags in a stored chance file, of its four days ahead."""
    rows = chances.read(state.objects[key]).rows
    assert len(rows) == 4
    return {row["flag"] for row in rows.values()}


def stopped(world: World, err: BaseException) -> None:
    """The night failed with the site untouched and no state, and sent the reason."""
    assert site_writes(world.site) == [] and STATE not in world.state.objects
    failed_with(world, err)


# --- the recipe's switch -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["publish", "dry_run"])
def test_with_the_recipe_off_a_night_is_todays(world, pages, mode):  # noqa: F811
    store(world.state, (BEFORE[0], b"not a weather file"))
    given = []
    fake = fake_build(pages, FACTS, [])

    def recorded(model_dir: Path, out_dir: Path, *inputs):  # noqa: F811
        given.append((inputs, (model_dir.parent / "inputs").exists()))
        return fake(model_dir, out_dir, *inputs)

    clock = iter([NOW] * (3 if mode == "publish" else 1)).__next__  # no reading more than today
    summary = world.night(recorded, mode=mode, clock=clock)  # its fetch raises: World.night
    assert summary["forecast"] is None and list(summary) == SUMMARY_KEYS
    assert given == [((None,), False)]
    assert world.state.ops == [("read", STATE)] + (
        [("put_new", NOTE), ("put_new", STATE)] if mode == "publish" else [("put_new", DRY_RUN)])
    assert not {"weather", "inputs"} & set(summary["seconds"])
    if mode == "dry_run":
        assert "inputs" not in json.loads(world.state.objects[DRY_RUN])


def test_the_live_night_has_the_live_recipe_and_the_real_service():
    parameters = inspect.signature(run).parameters
    assert parameters["recipe"].default is LIVE and parameters["fetch"].default is open_meteo.fetch


# --- the order of a night ------------------------------------------------------------------------------------------

def test_the_order_of_a_night(world):  # noqa: F811
    """The weather file, the build, the chance file, the first page; the state last."""
    ops = world.state.ops = world.site.ops = []  # one list for both buckets
    service = Service()

    def building(*args):
        ops.append(("build", ""))
        return build(*args)

    summary = night(world, service, building)
    puts = [i for i, (op, _) in enumerate(ops) if op == "put"]
    assert len(puts) == summary["files"]["total"] > 10
    assert ops[:puts[0]] == [("read", STATE), ("read", WEATHER), ("put_new", WEATHER), ("list", "weather/"),
                             ("list", "chances/"), ("download", WEATHER), ("build", ""), ("list", ""),
                             ("put_new", CHANCES)]
    assert ops[puts[-1]:] == [("put", "index.html"), ("list", ""), ("put_new", NOTE), ("put_new", STATE)]
    # one call to the service, for the whole of the run, Ben Gurion first, from the one folder a Lambda can write
    assert service.calls == [(RUN, [(code, PLACES[code]) for code in ("TLV", "ATH", "JFK")], world.work.resolve())]
    assert summary["forecast"] == {
        "weather": {"run": "2026-12-09T12:00:00Z", "source": "fetched", "asked": 3, "arrived": 3, "refused": None,
                    "no_position": []},
        "weather_failed_in_a_row": 0, "chances": CHANCES, "delays": "not decided", "cancellations": "not decided",
        "verdict_email": "none"}
    assert sorted(summary["seconds"]) == ["build", "check", "inputs", "read", "total", "upload", "weather"]
    assert list(summary) == SUMMARY_KEYS
    assert world.pings[1:] == [(ADDRESS, json.dumps(summary))]
    assert flags(world.state) == {Flag("no", ())}  # the build read the file just stored
    doc = json.loads(gzip.decompress(world.state.objects[CHANCES]))
    assert (doc["model_build"], doc["commit"], doc["weather_run"]) == (BUILD, COMMIT, "2026-12-09T12:00:00Z")
    assert doc["board_time"] == "2026-12-10T08:00:00Z"


def test_the_chance_files_time_is_read_just_before_it_is_written(world, israeli_machine):  # noqa: F811
    times = [NOW, NOW + timedelta(seconds=70.6), NOW + timedelta(seconds=80), NOW + timedelta(seconds=95)]
    summary = night(world, clock=iter(times).__next__)
    key = "chances/20261211T020125Z.json.gz"
    assert summary["forecast"]["chances"] == key and key in world.state.objects
    assert chances.read(world.state.objects[key]).written == datetime(2026, 12, 11, 2, 1, 25)
    note = json.loads(world.state.objects["published/20261211T020150Z.json"])
    assert note["upload_began_at"] == "2026-12-11T02:01:35Z"


def test_a_warm_start_leaves_no_old_input(world):  # noqa: F811
    old = world.work / "inputs"
    for key in (weather_key(BEFORE[2]), "chances/20261210T020015Z.json.gz"):
        (old / key).parent.mkdir(parents=True)
        (old / key).write_bytes(b"last night's")
    seen = []

    def looking(model_dir: Path, out_dir: Path, inputs_dir: Path):  # noqa: F811
        seen.append({p.relative_to(inputs_dir).as_posix() for p in inputs_dir.rglob("*") if p.is_file()})
        return build(model_dir, out_dir, inputs_dir)

    night(world, build=looking)
    assert seen == [{WEATHER}]


# --- what stops a night --------------------------------------------------------------------------------------------

def test_a_chance_file_that_cannot_be_written_stops_the_night(world):  # noqa: F811
    world.state.fail[("put_new", CHANCES)] = [RuntimeError("S3 refused the chance file")]
    with pytest.raises(RuntimeError, match="refused the chance file") as info:
        night(world)
    stopped(world, info.value)
    assert list(world.state.objects) == [WEATHER]


def test_a_chance_file_of_the_same_second_stops_the_night(world):  # noqa: F811
    world.state.force(CHANCES, b"another run's")
    with pytest.raises(ConditionFailed, match=CHANCES) as info:
        night(world)
    stopped(world, info.value)
    assert world.state.objects[CHANCES] == b"another run's"


@pytest.mark.parametrize("second", [NOW.astimezone(timezone(timedelta(hours=2))), NOW.replace(tzinfo=None)],
                         ids=["two hours ahead", "no zone"])
def test_a_clock_not_in_utc_when_the_chances_are_stored_stops_the_night(world, second):  # noqa: F811
    """Its file would be named and dated wrong, and it is never written again."""
    with pytest.raises(ValueError, match="not a timezone-aware UTC time") as info:
        night(world, clock=iter([NOW, second, NOW, NOW]).__next__)
    stopped(world, info.value)
    assert list(world.state.objects) == [WEATHER]


FORMAT_2 = gzip.compress(json.dumps(json.loads(gzip.decompress(good(RUN))) | {"format": 2}).encode())


@pytest.mark.parametrize("stored, words", [
    ({WEATHER: b"not a weather file"}, WEATHER),
    ({WEATHER: FORMAT_2}, f"{WEATHER}: .*format 1"),
    ({WEATHER: good(BEFORE[2])}, f"{WEATHER}: .*another run"),
    # tonight's failed, so the night looks back at the one before, which no flight of the small model needs
    ({WEATHER: bad(RUN), weather_key(BEFORE[2]): b"not a weather file"}, weather_key(BEFORE[2])),
    ({"weather/notes.txt": b"a stray file"}, "weather/notes.txt"),
], ids=["tonight's", "of format 2", "another run's", "the night before's", "a stray one"])
@pytest.mark.parametrize("mode", ["publish", "dry_run"])
def test_a_stored_file_that_cannot_be_read_stops_the_night(world, stored, words, mode):  # noqa: F811
    for key, body in stored.items():
        world.state.force(key, body)
    with pytest.raises(InputError, match=words) as info:
        night(world, mode=mode)
    stopped(world, info.value)
    assert not [key for key in world.state.objects if key.startswith(("chances/", "dry-run/"))]


@pytest.mark.parametrize("call", [("read", WEATHER), ("put_new", WEATHER), ("list", "chances/"), ("download", WEATHER)])
def test_a_bucket_that_refuses_stops_the_night_before_the_build(world, call):  # noqa: F811
    world.state.fail[call] = [RuntimeError("S3 refused")]
    built = []
    with pytest.raises(RuntimeError, match="S3 refused") as info:
        night(world, build=lambda *args: built.append(args))
    stopped(world, info.value)
    assert built == []


def test_a_fault_in_the_code_stops_the_night_and_stores_nothing(world):  # noqa: F811
    def broken(run: datetime, places) -> Fetched:
        raise TypeError("a fault of our own")

    with pytest.raises(TypeError) as info:
        night(world, broken)
    stopped(world, info.value)
    assert world.state.objects == {}


# --- the weather ---------------------------------------------------------------------------------------------------

def test_a_stored_run_is_not_fetched_again(world):  # noqa: F811
    """The second run of a day whose first one failed in the upload."""
    service = Service()
    world.site.fail[("put", "style.css")] = [RuntimeError("S3 refused style.css")]
    with pytest.raises(RuntimeError, match="style.css"):
        night(world, service)
    first = world.state.objects[WEATHER]
    assert STATE not in world.state.objects

    summary = night(world, service, clock=lambda: NOW + timedelta(minutes=5))
    assert len(service.calls) == 1 and world.state.objects[WEATHER] == first
    assert world.state.ops.count(("put_new", WEATHER)) == 1
    assert summary["action"] == "published"
    assert summary["forecast"]["weather"] == {"run": "2026-12-09T12:00:00Z", "source": "stored", "asked": 3,
                                              "arrived": 3, "refused": None, "no_position": []}
    assert sorted(key for key in world.state.objects if key.startswith("chances/")) == [
        CHANCES, "chances/20261211T020515Z.json.gz"]


def test_a_run_stored_meanwhile_is_read(world):  # noqa: F811
    theirs = weather_body(RUN, ["TLV", "ATH", "JFK"], {"TLV": told(RUN, set())}, "HTTP 429")
    world.state.hooks[("put_new", WEATHER)] = lambda: world.state.force(WEATHER, theirs)
    summary = night(world)
    assert summary["action"] == "published" and world.state.objects[WEATHER] == theirs
    told_ = summary["forecast"]["weather"]
    assert (told_["source"], told_["arrived"], told_["refused"]) == ("stored", 1, "HTTP 429")


def test_a_race_that_leaves_no_file_stops_the_night(world):  # noqa: F811
    world.state.fail[("put_new", WEATHER)] = [ConditionFailed(f"{WEATHER}: ConditionalRequestConflict")]
    with pytest.raises(ConditionFailed) as info:
        night(world)
    stopped(world, info.value)


def lost_connection(run: datetime, places) -> Fetched:
    raise ConnectionResetError("connection reset by peer")


def broken_reply(run: datetime, places) -> Fetched:
    raise http.client.IncompleteRead(b"")  # no OSError


def refusing(run: datetime, places) -> Fetched:
    """The real fetch, on a made-up answer to each call: no more for today."""
    said = json.dumps({"error": True, "reason": 'Daily "limit"\nexceeded, é'}).encode()
    return open_meteo.fetch(run, places, lambda url, timeout: Reply(429, "application/json", said))


@pytest.mark.parametrize("fetch, refused", [
    (silent(), None), (lost_connection, None), (broken_reply, None),
    (refusing, 'HTTP 429: Daily "limit"\nexceeded, é')],
    ids=["no answer", "a lost connection that reached the night", "a broken reply that did", "a refusal"])
def test_nothing_arrived_is_stored_and_the_night_goes_on(world, caplog, fetch, refused):  # noqa: F811
    caplog.set_level(logging.INFO)
    summary = night(world, fetch)
    assert summary["action"] == "published" and STATE in world.state.objects
    assert summary["forecast"]["weather"] == {"run": "2026-12-09T12:00:00Z", "source": "fetched", "asked": 3,
                                              "arrived": 0, "refused": refused, "no_position": []}
    assert summary["forecast"]["weather_failed_in_a_row"] == 1
    stored = json.loads(gzip.decompress(world.state.objects[WEATHER]))
    assert stored == {"format": 1, "run": "2026-12-09T12:00:00Z", "asked": ["TLV", "ATH", "JFK"], "refused": refused,
                      "replies": {}}
    assert flags(world.state) == {Flag("unknown", ())}
    # what the service said is written escaped, on one line of plain ASCII, in the ping and in the log
    url, line = world.pings[-1]
    assert url == ADDRESS and line.isascii() and "\n" not in line and json.loads(line) == summary
    [why] = [message for message in caplog.messages if "no reply" in message]
    assert why.isascii() and "\n" not in why and all(code in why for code in PLACES)


def test_a_reply_without_a_whole_hour_did_not_arrive(world):  # noqa: F811
    nulls = reply(hourly={name: [None] * 120 for name in ("wind_gusts_10m", "visibility", "snowfall")})

    def fetch(run: datetime, places) -> Fetched:
        return Fetched({code: nulls if code == "JFK" else told(run, set()) for code, _ in places}, None, {})

    told_ = night(world, fetch)["forecast"]["weather"]
    assert (told_["asked"], told_["arrived"]) == (3, 2)


def test_an_airport_with_no_position_is_left_out_and_named(model_dir):  # noqa: F811
    def step(*placed: str) -> tuple[dict, list[str], list[str]]:
        state, service = MemoryBucket(STATE_BUCKET), Service()
        weather = weather_step(state, model_dir, {code: PLACES[code] for code in placed}, service, True)
        [(_, called, _)] = service.calls
        return weather, [code for code, _ in called], json.loads(gzip.decompress(state.objects[WEATHER]))["asked"]

    for placed, named in ((("JFK", "TLV"), ["ATH"]), (("ATH", "JFK"), ["TLV"]), (("ATH",), ["TLV", "JFK"])):
        weather, called, asked = step(*placed)
        assert called == asked == sorted(placed, key=lambda code: (code != "TLV", code))
        assert weather["no_position"] == named
        assert weather["asked"] == weather["arrived"] == len(placed)


# --- the dry run ---------------------------------------------------------------------------------------------------

def test_a_dry_run_fetches_nothing_and_stores_only_its_list(world):  # noqa: F811
    seen = []

    def looking(model_dir: Path, out_dir: Path, inputs_dir: Path):  # noqa: F811
        seen.append(sorted(p.name for p in inputs_dir.rglob("*") if p.is_file()))  # a folder, even with no file yet
        return build(model_dir, out_dir, inputs_dir)

    summary = night(world, never, looking, mode="dry_run")
    assert list(world.state.objects) == [DRY_RUN] and site_writes(world.site) == []
    assert json.loads(world.state.objects[DRY_RUN])["inputs"] == []
    assert summary["forecast"] == {
        "weather": {"run": "2026-12-09T12:00:00Z", "source": "not stored", "asked": 0, "arrived": 0, "refused": None,
                    "no_position": []},
        "weather_failed_in_a_row": None, "chances": None, "delays": "not decided", "cancellations": "not decided",
        "verdict_email": "none"}

    files = {weather_key(at): body for at, body in ((BEFORE[1], bad(BEFORE[1])), (BEFORE[2], bad(BEFORE[2])),
                                                    (RUN, bad(RUN)))}
    for key, body in files.items():
        world.state.force(key, body)
    summary = night(world, never, looking, mode="dry_run", clock=lambda: NOW + timedelta(hours=1))
    later = "dry-run/20261211T030015Z.json"
    assert sorted(world.state.objects) == sorted([DRY_RUN, later, *files]) and site_writes(world.site) == []
    assert json.loads(world.state.objects[later])["inputs"] == [
        {"key": key, "size": len(body), "sha256": hashlib.sha256(body).hexdigest()} for key, body in files.items()]
    told_ = summary["forecast"]
    assert told_["weather"]["source"] == "stored" and told_["chances"] is None
    assert told_["weather_failed_in_a_row"] == 3  # said, and no failure: only a night that publishes fails for it
    assert seen == [[], sorted(key.split("/")[1] for key in files)]
    assert sorted(summary["seconds"]) == ["build", "check", "inputs", "read", "total", "weather"]


# --- three nights without weather ----------------------------------------------------------------------------------

@pytest.mark.parametrize("before", [2, 3])
def test_the_third_failed_weather_night_fails_after_publishing(world, caplog, before):  # noqa: F811
    caplog.set_level(logging.INFO)
    store(world.state, *((at, bad(at)) for at in BEFORE[-before:]))
    with pytest.raises(WeatherFailed) as info:
        night(world, silent())
    assert world.site.objects["index.html"] and len(site_writes(world.site)) == len(world.site.objects) > 10
    assert world.state.ops[-1] == ("put_new", STATE) and state_doc(world.state)["model_build_id"] == BUILD
    assert CHANCES in world.state.objects and NOTE in world.state.objects
    failed_with(world, info.value)
    reason = str(info.value)
    assert f"{before + 1} nights in a row" in reason
    assert [f"2026-12-0{n}T12:00:00Z" in reason for n in (6, 7, 8, 9)] == [False, True, True, True]  # the newest three
    # the night's figures are in the log all the same, before the error
    [figures] = [i for i, message in enumerate(caplog.messages) if message.startswith("{")]
    [error] = [i for i, record in enumerate(caplog.records) if record.levelno == logging.ERROR]
    assert figures < error
    summary = json.loads(caplog.messages[figures])
    assert summary["action"] == "published" and summary["forecast"]["weather_failed_in_a_row"] == before + 1

    # a second run the same day finds nothing new, and its check passes
    world.pings.clear()
    assert night(world, never)["action"] == "unchanged"
    assert [url for url, _ in world.pings] == [f"{ADDRESS}/start", ADDRESS]


@pytest.mark.parametrize("stored, fetch, failed", [
    ([(BEFORE[2], bad(BEFORE[2]))], silent(), 2),  # a second one
    ([(at, bad(at)) for at in BEFORE], Service(), 0),  # a good one after three
    ([(BEFORE[0], bad(BEFORE[0])), (BEFORE[1], bad(BEFORE[1])), (BEFORE[2], good(BEFORE[2]))], silent(), 1),
], ids=["a second", "a good one", "the first since a good one"])
def test_a_night_that_is_no_third_failed_one_passes(world, stored, fetch, failed):  # noqa: F811
    store(world.state, *stored)
    summary = night(world, fetch)
    assert summary["action"] == "published" and summary["forecast"]["weather_failed_in_a_row"] == failed
    assert world.pings[-1] == (ADDRESS, json.dumps(summary))


def test_the_count_goes_back_from_tonights_file_and_reads_no_more_than_it_needs(tmp_path):
    def put(run: datetime, body: bytes) -> None:
        (tmp_path / weather_key(run)).parent.mkdir(exist_ok=True)
        (tmp_path / weather_key(run)).write_bytes(body)

    folder = Folder(tmp_path)
    assert failed_in_a_row(folder, RUN) is None  # no file at all: not known, which is not "none failed"
    put(RUN - 9 * DAY, b"not a weather file")  # behind a good one: never opened
    put(RUN - 8 * DAY, good(RUN - 8 * DAY))
    put(RUN - 5 * DAY, bad(RUN - 5 * DAY))  # the files are counted, not the days: the model missed some nights
    put(RUN - DAY, bad(RUN - DAY))
    assert failed_in_a_row(folder, RUN) is None  # tonight's is not there, as on a dry run before the night
    assert alarm(folder, RUN, None) is None
    put(RUN + DAY, b"not a weather file")  # a later night's: not looked at
    put(RUN, bad(RUN))
    assert failed_in_a_row(folder, RUN) == 3
    assert failed_in_a_row(folder, RUN - 5 * DAY) == 1
    assert failed_in_a_row(folder, RUN - 8 * DAY) == 0


# --- nothing new ---------------------------------------------------------------------------------------------------

def test_an_unchanged_night_writes_no_chance_file(world):  # noqa: F811
    prime_state(world.state)
    store(world.state, *((at, bad(at)) for at in BEFORE[1:]))  # two failed nights: this one is not a third
    before = dict(world.state.objects)
    summary = night(world, never, clock=iter([NOW]).__next__)
    assert summary["action"] == "unchanged"
    assert summary["forecast"] == {"weather": None, "weather_failed_in_a_row": None, "chances": None,
                                   "delays": "not decided", "cancellations": "not decided", "verdict_email": "none"}
    assert world.state.objects == before and world.state.ops == [("read", STATE)]
    assert sorted(summary["seconds"]) == ["read", "total"]
    assert world.pings[-1] == (ADDRESS, json.dumps(summary))


def test_the_next_night_reads_the_nights_before(world):  # noqa: F811
    night(world)
    next_build(world.models)  # the same lists under a new build, so the same run
    summary = night(world, never, clock=lambda: NOW + timedelta(hours=1))
    assert (summary["action"], summary["model_build_id"]) == ("published", SECOND)
    assert summary["forecast"]["weather"]["source"] == "stored"


# --- the stored files, downloaded ----------------------------------------------------------------------------------

def test_the_inputs_are_downloaded_to_the_paths_their_keys_give(tmp_path):
    early, late = chances_key(START - timedelta(seconds=1)), chances_key(START)
    stored = {weather_key(at): f"the weather of {at}".encode() for at in (*BEFORE, RUN)} | {
        early: b"before the start", late: b"since the start", verdict_key("delays"): b"a verdict",
        verdict_key("delays", "forecast-v2"): b"another version's"}
    others = {STATE: b"the state", NOTE: b"a note"}
    weathers = [weather_key(at) for at in (*BEFORE, RUN)]
    for recipe, wanted in ((ON, weathers),
                           (Recipe(ON.weights, LIMITS, START), [*weathers, late, verdict_key("delays")])):
        state, dest = MemoryBucket(STATE_BUCKET, stored | others), tmp_path / recipe.version / "inputs"
        items = fetch_inputs(state, dest, recipe)
        assert items == [Item(key, len(stored[key]), hashlib.sha256(stored[key]).hexdigest()) for key in wanted]
        assert {p.relative_to(dest).as_posix(): p.read_bytes() for p in dest.rglob("*") if p.is_file()} == {
            key: stored[key] for key in wanted}
        assert [op for op in state.ops if op[0] != "download"] == [("list", "weather/"), ("list", "chances/")]


def test_eight_downloads_at_once(tmp_path):
    keys = [weather_key(RUN - n * DAY) for n in range(16)]
    state = MemoryBucket(STATE_BUCKET, dict.fromkeys(keys, b"a file"))
    eight, counting, now, most = threading.Barrier(8), threading.Lock(), 0, 0

    def together() -> None:
        nonlocal now, most
        with counting:
            now += 1
            most = max(most, now)
        eight.wait(10)  # broken, and the test with it, unless eight downloads are under way together
        with counting:
            now -= 1

    state.hooks = {("download", key): together for key in keys}
    assert [item.key for item in fetch_inputs(state, tmp_path / "inputs", ON)] == sorted(keys)
    assert most == 8 == forecast_files.WORKERS == upload.UPLOAD_WORKERS  # the S3 client has that many connections
