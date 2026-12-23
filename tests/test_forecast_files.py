"""The forecast model's stored files (src/timeline/inputs.py and src/timeline/chances.py; docs/forecast-model.md, "As it
stood then" and "Where it runs"): their names, the weather file, what a night downloads, and the chances: tonight's for
each day ahead, the past flights the level and the weather numbers are read from, a page with no flight ahead, and the
chance file. Made-up flights, records and replies; expected values by hand. All times are naive UTC; the newest list of
the night is from LAST, 11 December 01:30, so a flight is closed when scheduled by 9 December 01:30."""
import gzip
import json
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from counting_helpers import board, seen
from test_blend import made, model, number, tally  # noqa: F401  (model is a fixture)
from test_forecast_pooled import AIRPORT, by_hand
from test_forecast_weather import CALM, GUSTY, any_machine, reply  # noqa: F401  (any_machine is a fixture)
from test_timeline_words import israeli_machine  # noqa: F401  (any_machine asks for it by name)
from timeline import airports, blend, chances, counting, pooled
from timeline.chances import DayAhead, InputError, Three, next_chance, past_flights, read, work_out
from timeline.inputs import (CHANCES, VERDICTS, WEATHER, Folder, Weather, asked, chances_key, needed, parse_key,
                             read_weather, verdict_key, weather_body, weather_key)
from timeline.pooled import Count, Figures, Past
from timeline.recipe import LIMITS, Recipe, Weights
from timeline.weather import Flag, hours_of

approx = pytest.approx
SECOND, HOUR = timedelta(seconds=1), timedelta(hours=1)
LAST = datetime(2026, 12, 11, 1, 30)
RUN = datetime(2026, 12, 10, 12)  # the run that night reads
WRITTEN = datetime(2026, 12, 11, 2, 1, 5)
START = datetime(2027, 1, 31, 22)  # a made-up start: 1 February 2027, 00:00 in Israel
WEIGHTS = {"delays": Weights(airline=100, number=14), "cancellations": Weights(airline=50, number=20)}
RECIPE = Recipe(WEIGHTS, LIMITS, None)  # a rehearsal
OFF = Recipe({}, LIMITS, None)
NO_CHANCE = Three(None, None, None)
LY1, LY1_IN = ("LY", "1", "D"), ("LY", "1", "A")


# --- the names -------------------------------------------------------------------------------------

def test_the_keys(any_machine):  # noqa: F811
    assert weather_key(RUN) == "weather/20261210T1200Z.json.gz"
    assert chances_key(WRITTEN) == "chances/20261211T020105Z.json.gz"
    assert verdict_key("delays") == "chances/verdicts/forecast-v1-delays.json"
    assert verdict_key("cancellations", "forecast-v2") == "chances/verdicts/forecast-v2-cancellations.json"
    assert parse_key(weather_key(RUN)) == (WEATHER, RUN)
    assert parse_key(chances_key(WRITTEN)) == (CHANCES, WRITTEN)
    assert parse_key(verdict_key("delays")) == (VERDICTS, "forecast-v1-delays")


@pytest.mark.parametrize("key", [
    "chances/notes.txt", "chances/", "weather/", "weather/20261210T1200Z.json", "weather/20261211T020105Z.json.gz",
    "chances/20261210T1200Z.json.gz", "weather/2026121T1200Z.json.gz", "weather/20261310T1200Z.json.gz",
    "WEATHER/20261210T1200Z.json.gz", "weather/20261210T1200Z.json.gz.part", "chances/verdicts/",
    "chances/verdicts/forecast-v1-weather.json", "chances/verdicts/old/forecast-v1-delays.json",
    "chances/verdicts/forecast-v1-delays.json.part",
    "state/told-forecast-v1-delays.json"])
def test_a_key_in_no_known_form_is_named(key):
    with pytest.raises(InputError) as stop:
        parse_key(key)
    assert key in str(stop.value)


# --- the airports asked for ------------------------------------------------------------------------

def listed(fid: str, sched: datetime, *changes: tuple[datetime, dict], status: str = "ON TIME", **kw
           ) -> tuple[dict, list[dict]]:
    """A number's row and its observations: on the list three days before `sched`, then each change at its time. The
    row's scheduled time is the last one shown."""
    states = [(sched - timedelta(days=3), {"sched_utc": sched, "status": status})]
    for at, change in changes:
        states.append((at, states[-1][1] | change))
    row = number(fid, states[-1][1]["sched_utc"], **kw)
    return row, [seen(fid, rn, at, **state) for rn, (at, state) in enumerate(states, 1)]


def made_model(*numbers: tuple[dict, list[dict]]) -> tuple[list[dict], list[dict], list[dict]]:
    return [row for row, _ in numbers], [o for _, own in numbers for o in own], board(LAST)


def test_the_airports_asked_tonight_are_those_with_a_flight_ahead():
    table, obs, snaps = made_model(
        listed("a", LAST + 9 * HOUR, airport="VIE", outcome="open"),
        listed("b", LAST + 5 * HOUR, airport="ATH", outcome="open"),
        listed("c", LAST + 6 * HOUR, airport="ATH", outcome="canceled", flight_no="2"),
        listed("d", LAST + SECOND, airport="ZZZ", outcome="open"), listed("e", LAST, airport="CDG"),
        listed("f", LAST + 7 * HOUR, airport="TLV", outcome="open"))
    last = counting.last_sighting(snaps)
    ahead = {r["airport"] for r in table if r["sched_utc_final"] > last} - {"TLV"}
    assert asked(table, obs, last) == ["TLV", *sorted(ahead)] == ["TLV", "ATH", "VIE", "ZZZ"]
    assert asked([], [], LAST) == ["TLV"]


def test_the_airports_of_a_past_night_are_as_the_list_stood_then():
    noon = datetime(2026, 12, 8, 12)
    table, obs, _ = made_model(
        listed("a", noon, (noon - 5 * HOUR, {"sched_utc": noon + 24 * HOUR}), airport="ATH"),  # put off a day
        listed("b", noon + 24 * HOUR, (noon - 5 * HOUR, {"sched_utc": noon - HOUR}), airport="VIE"),  # brought forward
        listed("c", noon + 80 * HOUR, airport="CDG"))  # listed 8 hours after noon
    assert asked(table, obs, noon - 5 * HOUR - SECOND) == ["TLV", "ATH", "VIE"]
    assert asked(table, obs, noon - 5 * HOUR) == ["TLV", "ATH", "VIE"]
    assert asked(table, obs, noon) == ["TLV", "ATH"]
    assert asked(table, obs[::-1], noon) == ["TLV", "ATH"]
    assert asked(table, obs, noon + 8 * HOUR) == ["TLV", "ATH", "CDG"]
    assert asked(table, obs, noon + 24 * HOUR) == ["TLV", "CDG"]  # a's new time has come


# --- the weather file ------------------------------------------------------------------------------

NULLS = reply(hourly={name: [None] * 120 for name in ("wind_gusts_10m", "visibility", "snowfall")})
HOLED = reply(hourly={"visibility": [None] * 120})  # gusts and snow alone: no hour holds all three
OTHERS = [f"A{i:02}" for i in range(78)]


def night(*missing: str, codes=("TLV", *OTHERS), **texts: str) -> Weather:
    """The weather file of a night that asked for `codes`, read back: no reply from the `missing`, the given text from
    those in `texts` and a good reply from the rest."""
    replies = {code: texts.get(code, reply()) for code in codes if code not in missing}
    return read_weather(weather_body(RUN, codes, replies, None))


def test_a_failed_night():
    assert not night().failed
    assert night("TLV").failed  # 78 of 78 others arrived
    assert not night(*OTHERS[:39]).failed
    assert night(*OTHERS[:40]).failed
    assert night("TLV", *OTHERS).failed and night(codes=()).failed
    # alone, or with one other
    assert not night(codes=("TLV",)).failed
    assert night("A01", codes=("TLV", "A01")).failed


def test_an_airport_not_asked_does_not_count():
    """One with no position is not asked. Neither side counts it, whatever its reply would have said."""
    replies = {code: reply() for code in ("TLV", "A00", "ZZZ")}
    one_of_three = read_weather(weather_body(RUN, ["TLV", "A00", "A01", "A02"], replies, None))
    assert one_of_three.arrived == ("TLV", "A00") and one_of_three.failed
    assert not read_weather(weather_body(RUN, ["TLV", "A00", "A01"], replies, None)).failed


def test_a_reply_of_nulls_did_not_arrive():
    assert night(TLV=NULLS).failed and night(TLV=HOLED).failed and night(TLV="{}").failed
    some = night(codes=("TLV", "A02", "A01", "A00"), A00=NULLS, A01=HOLED)
    assert some.arrived == ("TLV", "A02") and some.failed  # in the order asked; 2 of 3 others did not arrive
    # one whole hour is enough, and the flags still read every reply as it is
    first_only = reply(hourly={"wind_gusts_10m": [20.0] + [None] * 119, "snowfall": [0.0] + [None] * 119})
    assert night(codes=("TLV",), TLV=first_only).arrived == ("TLV",)
    assert some.hours["A00"][RUN] == (None, None, None) and some.hours["A01"][RUN + HOUR] == (28.1, None, 0.07)


def test_the_weather_file_reads_back(any_machine):  # noqa: F811
    replies = {"TLV": reply(), "VIE": NULLS, "ATH": '{"error": true}'}
    why = "HTTP 429: too many calls, \u05e2\u05d5\u05de\u05e1 \u2028 \"later\""
    body = weather_body(RUN, ["TLV", "VIE", "ATH", "CDG"], replies, why)
    found = read_weather(body)
    assert found == Weather(RUN, ("TLV", "VIE", "ATH", "CDG"), {"TLV": hours_of(reply()), "VIE": hours_of(NULLS)}, why)
    stored = json.loads(gzip.decompress(body))
    assert stored == {"format": 1, "run": "2026-12-10T12:00:00Z", "asked": ["TLV", "VIE", "ATH", "CDG"],
                      "refused": why, "replies": replies}  # each reply as the text that arrived
    assert gzip.decompress(body).isascii()
    # the same input, the same bytes: no time of its own in the gzip header, and the replies in any order
    assert body[4:8] == bytes(4)
    assert weather_body(RUN, ["TLV", "VIE", "ATH", "CDG"], dict(reversed(replies.items())), why) == body
    empty = read_weather(weather_body(RUN, ["TLV", "VIE"], {}, None))
    assert empty == Weather(RUN, ("TLV", "VIE"), {}, None) and empty.failed


def packed(doc: object) -> bytes:
    return gzip.compress(json.dumps(doc).encode(), mtime=0)


def changed(body: bytes, *left_out: str, **fields: object) -> bytes:
    """The stored file with these fields changed or left out."""
    doc = json.loads(gzip.decompress(body)) | fields
    return packed({name: value for name, value in doc.items() if name not in left_out})


def refused_in_silence(reader, body: bytes) -> None:
    """An InputError that holds none of the file's content, nor hangs on to an error that might."""
    with pytest.raises(InputError) as stop:
        reader(body)
    assert "217" not in str(stop.value) and "61" not in str(stop.value)
    assert stop.value.__cause__ is None and (stop.value.__context__ is None or stop.value.__suppress_context__)


WHOLE = weather_body(RUN, ["TLV"], {"TLV": reply()}, "61 of 217")
UNREADABLE = {"no gzip": b"61 of 217", "plain JSON": gzip.decompress(WHOLE), "empty": b"", "cut": WHOLE[:-30],
              "damaged": WHOLE[:20] + b"217217" + WHOLE[26:], "gzip of no JSON": gzip.compress(b"61 of 217"),
              "a list": packed([61, 217]), "a number": packed(217), "nested too deep": gzip.compress(b"[" * 100_000),
              "not UTF-8": gzip.compress(b'"\xff\xfe 217"')}


@pytest.mark.parametrize("body", [
    *UNREADABLE.values(), changed(WHOLE, format=2), changed(WHOLE, "format"), changed(WHOLE, "run"),
    changed(WHOLE, run="217"), changed(WHOLE, "asked"), changed(WHOLE, "refused"), changed(WHOLE, replies=[217])],
    ids=[*UNREADABLE, "format 2", "no format", "no run", "another run", "no asked", "no refused", "replies a list"])
def test_a_weather_file_in_another_form_is_refused_with_none_of_its_content(body):
    refused_in_silence(read_weather, body)


# --- what a night downloads ------------------------------------------------------------------------

def test_what_a_night_needs(any_machine):  # noqa: F811
    old, new = weather_key(datetime(2026, 10, 27, 12)), weather_key(START)
    early, at_it, later = (chances_key(START + n * SECOND) for n in (-1, 0, 86400))
    mine = [verdict_key("cancellations"), verdict_key("delays")]
    keys = [early, at_it, later, *mine, verdict_key("delays", "forecast-v2"), old, new]
    assert needed(keys, RECIPE) == needed(keys, OFF) == [old, new]  # no start: the weather alone
    assert needed(iter(keys), Recipe(WEIGHTS, LIMITS, START)) == [at_it, later, *mine, old, new]
    assert needed([], Recipe(WEIGHTS, LIMITS, START)) == []


@pytest.mark.parametrize("recipe", [RECIPE, Recipe(WEIGHTS, LIMITS, START)], ids=["a rehearsal", "with a start"])
def test_a_stray_file_stops_the_night_by_name(recipe):
    for stray in ("chances/notes.txt", "weather/.DS_Store"):
        with pytest.raises(InputError, match=stray):
            needed([weather_key(RUN), stray], recipe)


# --- the folder ------------------------------------------------------------------------------------

def put(folder, key: str, body: bytes) -> None:
    (folder / key).parent.mkdir(parents=True, exist_ok=True)
    (folder / key).write_bytes(body)


def test_the_folder(tmp_path, any_machine):  # noqa: F811
    runs = [datetime(2026, 11, 30, 12), datetime(2026, 12, 9, 12), RUN]
    for run in runs[::-1]:
        put(tmp_path, weather_key(run), weather_body(run, ["TLV"], {}, None))
    for written in (WRITTEN, WRITTEN - timedelta(days=1)):
        put(tmp_path, chances_key(written), stored(written=written))
    put(tmp_path, verdict_key("delays"), b"the verdict")
    folder = Folder(tmp_path)
    assert folder.weather_runs() == runs and [w.run for w in folder.weathers()] == runs
    assert folder.weather(RUN) == Weather(RUN, ("TLV",), {}, None)
    assert folder.weather(datetime(2026, 12, 8, 12)) is None
    assert folder.chance_times() == [WRITTEN - timedelta(days=1), WRITTEN]
    assert folder.chance_file(WRITTEN) == read(stored())
    assert folder.verdict("delays") == b"the verdict" and folder.verdict("cancellations") is None


def test_an_empty_folder(tmp_path):
    for folder in (Folder(None), Folder(tmp_path)):
        assert folder.weather_runs() == folder.chance_times() == list(folder.weathers()) == []
        assert folder.weather(RUN) is None and folder.verdict("delays") is None


def test_the_folder_reads_one_file_at_a_time_and_names_the_one_it_cannot_read(tmp_path):
    first, second = weather_key(RUN), weather_key(RUN + timedelta(days=1))
    put(tmp_path, first, weather_body(RUN, ["TLV"], {}, None))
    put(tmp_path, second, b"61 of 217")
    put(tmp_path, chances_key(WRITTEN), b"61 of 217")
    folder = Folder(tmp_path)
    assert len(folder.weather_runs()) == 2  # by the names alone
    files = folder.weathers()
    assert next(files).run == RUN  # the second is not read yet
    for key, use in ((second, lambda: next(files)), (chances_key(WRITTEN), lambda: folder.chance_file(WRITTEN)),
                     (second, lambda: folder.weather(RUN + timedelta(days=1)))):
        with pytest.raises(InputError) as stop:
            use()
        assert str(stop.value).startswith(key) and "217" not in str(stop.value)
    for name in ("weather/.DS_Store", "chances/.DS_Store"):  # the Mac's own, in any folder it has shown
        put(tmp_path, name, b"")
    assert len(folder.weather_runs()) == 2 and folder.chance_times() == [WRITTEN]
    put(tmp_path, "weather/notes.txt", b"")
    with pytest.raises(InputError, match="weather/notes.txt"):
        folder.weather_runs()


def test_a_weather_file_under_another_runs_name_is_refused(tmp_path):
    """Read as it stands, it would flag a night's flights by another night's weather."""
    name = weather_key(RUN)
    put(tmp_path, name, weather_body(RUN - timedelta(days=1), ["TLV"], {}, None))
    for use in (lambda: Folder(tmp_path).weather(RUN), lambda: next(Folder(tmp_path).weathers())):
        with pytest.raises(InputError, match=name):
            use()


# --- tonight's chances -----------------------------------------------------------------------------

@pytest.fixture
def places(monkeypatch):
    """Ben Gurion on the equator and Athens on the same spot: half an hour's flight."""
    for code in ("TLV", "ATH"):
        monkeypatch.setitem(airports.POSITIONS, code, (0.0, 0.0))


def forecast(*gusty: datetime) -> dict[str, dict]:
    """Fourteen days of hours from 5 December 00:00 at Ben Gurion and Athens, calm but for the hours that hold the
    `gusty` moments, at Ben Gurion alone."""
    hours = {datetime(2026, 12, 5) + n * HOUR: CALM for n in range(14 * 24)}
    storm = {moment.replace(minute=0): GUSTY for moment in gusty}
    return {"TLV": hours | storm, "ATH": dict(hours)}


def ahead(fid: str, hours: float, upcoming: bool = True, delayed: bool = False, key=LY1, airline: str = "LY",
          airport: str = "ATH") -> DayAhead:
    return DayAhead(fid, key, airline, airport, LAST + hours * HOUR, upcoming, delayed)


# LY 1: 2 of 10 cancelled and 2 of 8 delayed for the blend, 1 of 8 cancelled once closed. El Al: 3 of 20 cancelled and 4
# of 17 delayed for the blend, 2 of 18 closed, and 3 of the 10 departures delayed.
BLENDED = blend.Records({LY1: tally(10, 2, 8, 2), LY1_IN: tally(0, 0, 0, 0)}, {"LY": tally(20, 3, 17, 4)}, AIRPORT, {})
POOLED = by_hand(delays=({LY1: Count(2, 8)}, {("LY", "D"): Count(3, 10)}),
                 cancellations=({LY1: Count(1, 8)}, {("LY", ""): Count(2, 18)}))
FIGURES = {"delays": Figures(level=1.1, yes=1.5, no=0.9, on=True),
           "cancellations": Figures(level=1.3, yes=1.8, no=0.7, on=True)}
# by hand, before the level, the weather and the curve; the airport's own shares are 0.1 (AIRPORT)
DELAY = (2 + 14 * (3 + 100 * 0.1) / 110) / 22
CANCEL = (1 + 20 * (2 + 50 * 0.1) / 68) / 28
BLEND_DELAY = (2 + 14 * (4 + 100 * 0.1) / 117) / 22
BLEND_CANCEL = (2 + 14 * (3 + 100 * 0.1) / 120) / 24
CURVE = {70: 0.9, 48: 0.8, 24: 0.5, 12: 0.4, 6: 0.3, 3: 0.2}


def tonight(*days: DayAhead, readings=None, recipe: Recipe = RECIPE, last: datetime = LAST):
    on = recipe.on
    return work_out(days, last, BLENDED, POOLED if on else None, FIGURES if on else {}, lambda run: readings, recipe)


def test_the_day_and_its_chances(places):
    day, = tonight(ahead("a", 30), readings=forecast(LAST + 30 * HOUR))
    assert day.ahead == ahead("a", 30) and day.flag == Flag("yes", ("TLV",))
    assert list(day.cancel) == [48, 24, 12, 6, 3]
    for h, three in day.cancel.items():
        assert three == Three(blend=approx(BLEND_CANCEL * CURVE[h]), model=approx(CANCEL * CURVE[h] * 1.3 * 1.8),
                              plain=approx(CANCEL * CURVE[h] * 1.3))
    assert day.delay == Three(blend=approx(BLEND_DELAY), model=approx(DELAY * 1.1 * 1.5), plain=approx(DELAY * 1.1))


@pytest.mark.parametrize("hours, checkpoints", [
    (90, [70, 48, 24, 12, 6, 3]), (48 + 1 / 3600, [70, 48, 24, 12, 6, 3]), (48, [48, 24, 12, 6, 3]),
    (24, [24, 12, 6, 3]), (3, [3]), (1 / 3600, [3])])
def test_a_chance_for_each_stretch_still_ahead(hours, checkpoints):
    day, = tonight(ahead("a", hours))
    assert list(day.cancel) == checkpoints
    left = [h for after, _, h in blend.STRETCHES if after < hours]
    assert checkpoints == left and checkpoints[0] == blend.row_for(hours)  # the first is the one it is in now


def test_a_cancelled_day_has_no_chance_and_a_delayed_one_no_delay_chance(places):
    cancelled, late, both = tonight(ahead("a", 30, upcoming=False), ahead("b", 30, delayed=True),
                                    ahead("c", 30, upcoming=False, delayed=True), readings=forecast())
    assert (cancelled.cancel, cancelled.delay) == (both.cancel, both.delay) == ({}, NO_CHANCE)
    assert list(late.cancel) == [48, 24, 12, 6, 3] and late.delay == NO_CHANCE
    assert all(None not in three for three in late.cancel.values())
    assert cancelled.flag == late.flag == Flag("no", ())


def test_two_days_of_one_number_differ_by_their_own_weather(places):
    stormy, calm, unread = tonight(ahead("a", 30), ahead("b", 54), ahead("c", 54, airport="ZZZ"),
                                   readings=forecast(LAST + 30 * HOUR))
    assert [day.flag for day in (stormy, calm, unread)] == [Flag("yes", ("TLV",)), Flag("no", ()), Flag("unknown", ())]
    assert [day.delay.model for day in (stormy, calm, unread)] == [
        approx(DELAY * 1.1 * 1.5), approx(DELAY * 1.1 * 0.9), approx(DELAY * 1.1)]
    assert [day.cancel[24].model for day in (stormy, calm, unread)] == [
        approx(CANCEL * 0.5 * 1.3 * 1.8), approx(CANCEL * 0.5 * 1.3 * 0.7), approx(CANCEL * 0.5 * 1.3)]
    # without the weather number, and from the blend, the days are alike
    assert stormy.delay.plain == calm.delay.plain == unread.delay.plain == unread.delay.model
    assert stormy.delay.blend == calm.delay.blend and stormy.cancel[24].blend == calm.cancel[24].blend


def test_the_airline_is_the_pages():
    """LY 1's page stands under LO here, whose own record is clean."""
    lo = (tally(100, 0, 100, 0), Count(0, 100))
    blended = blend.Records(BLENDED.numbers, BLENDED.airlines | {"LO": lo[0]}, AIRPORT, {})
    pooled_ = by_hand(delays=(POOLED.numbers["delays"], POOLED.airlines["delays"] | {("LO", "D"): lo[1]}),
                      cancellations=(POOLED.numbers["cancellations"],
                                     POOLED.airlines["cancellations"] | {("LO", ""): lo[1]}))
    day, = work_out([ahead("a", 3, airline="LO")], LAST, blended, pooled_, FIGURES, lambda run: None, RECIPE)
    model = approx((1 + 20 * 50 * 0.1 / 150) / 28 * 0.2 * 1.3)
    assert day.cancel == {3: Three(approx((2 + 14 * 0.05) / 24 * 0.2), model, model)}
    model = approx((2 + 14 * 0.05) / 22 * 1.1)
    assert day.delay == Three(approx((2 + 14 * 0.05) / 22), model, model)
    row = read(stored([day], blended=blended, pooled_=pooled_)).rows["a"]
    assert row["airline"] == "LO" and row["number"] == LY1
    assert row["counts"] == {"blend": [[2, 10, 2, 8], [0, 100, 0, 100]], "delays": [[2, 8], [0, 100]],
                             "cancellations": [[1, 8], [0, 100]]}


def test_the_limits_are_the_recipes(places):
    higher = Recipe(WEIGHTS, LIMITS._replace(gust_kmh=80), None)
    storm = forecast(LAST + 30 * HOUR, datetime(2026, 12, 8, 12))
    day, = tonight(ahead("a", 30), readings=storm, recipe=higher)
    assert day.flag == Flag("no", ())
    past = [listed("a", datetime(2026, 12, 8, 12))]
    assert flags(past_of(past, lambda run: storm)) == {"1": "yes"}
    assert flags(past_of(past, lambda run: storm, recipe=higher)) == {"1": "no"}


def test_with_the_recipe_off_there_is_the_blend_alone():
    day, = tonight(ahead("a", 20), recipe=OFF)
    assert day.cancel == {h: Three(approx(BLEND_CANCEL * CURVE[h]), None, None) for h in (24, 12, 6, 3)}
    assert day.delay == Three(approx(BLEND_DELAY), None, None) and day.flag == Flag("unknown", ())


@pytest.mark.parametrize("last", [LAST, datetime(2026, 12, 11, 0, 0), datetime(2026, 12, 11, 23, 59)], ids=str)
def test_tonights_run_is_the_day_befores(last, any_machine):  # noqa: F811
    calls = []
    work_out([ahead("a", 30), ahead("b", 54), ahead("c", 60, upcoming=False)], last, BLENDED, POOLED, FIGURES,
             lambda run: calls.append(run), RECIPE)
    assert calls == [RUN]  # once, and for no other


# --- the past flights ------------------------------------------------------------------------------

def past_of(numbers, hours=lambda run: None, last: datetime = LAST, recipe: Recipe = RECIPE) -> dict[str, list[Past]]:
    table, obs, _ = made_model(*numbers)
    return past_flights(table, obs, board(last), counting.flights(table, last), hours, recipe)


def flags(past: dict[str, list[Past]]) -> dict[str, str]:
    """Each flight number's flag, the same in both halves."""
    by_half = [{p.key[1]: p.flag for p in past[half]} for half in ("delays", "cancellations")]
    assert by_half[0] == by_half[1]
    return dict(sorted(by_half[0].items()))


def test_a_past_flights_weather_is_its_own_nights(places, any_machine):  # noqa: F811
    """Two flights whose 24-hour points are 11 December 02:04 and 02:05: the night's chances are taken as written at
    02:05, so the first had only the night before's."""
    later = datetime(2026, 12, 20, 1, 30)
    numbers = [listed("a", datetime(2026, 12, 12, 2, 4)), listed("b", datetime(2026, 12, 12, 2, 5), flight_no="2")]
    before, own, last_nights = datetime(2026, 12, 9, 12), datetime(2026, 12, 10, 12), datetime(2026, 12, 19, 12)
    storm = forecast(datetime(2026, 12, 12, 2))

    def with_storm_in(*runs: datetime) -> dict[str, str]:
        return flags(past_of(numbers, lambda run: storm if run in runs else forecast(), later))

    assert with_storm_in() == {"1": "no", "2": "no"}
    assert with_storm_in(before) == {"1": "yes", "2": "no"}
    assert with_storm_in(own) == {"1": "no", "2": "yes"}
    assert with_storm_in(last_nights, datetime(2026, 12, 8, 12), datetime(2026, 12, 11, 12)) == {"1": "no", "2": "no"}
    # a night whose file is missing leaves its own flights unknown
    assert flags(past_of(numbers, lambda run: None if run == before else storm, later)) == {"1": "unknown", "2": "yes"}


def test_a_past_flights_weather_is_read_at_the_time_shown_at_its_24_hour_point(places):
    """Retimed six hours later, five hours before it was due."""
    noon = datetime(2026, 12, 8, 12)
    late = [listed("a", noon, (noon - 5 * HOUR, {"sched_utc": noon + 6 * HOUR}))]
    for gusty, flag in ((noon, "yes"), (noon + 6 * HOUR, "no")):
        assert flags(past_of(late, lambda _: forecast(gusty))) == {"1": flag}


def test_the_other_airports_weather_is_read_when_the_plane_is_due_there(places, monkeypatch):
    """A quarter of the world away, 13 hours: a departure is there later than its time, an arrival left it earlier."""
    monkeypatch.setitem(airports.POSITIONS, "ATH", (0.0, 90.0))
    noon, ours = datetime(2026, 12, 8, 12), LAST + 30 * HOUR
    past = [listed("a", noon), listed("b", noon, flight_no="2", direction="A", outcome="landed")]
    for hours, expected in ((13, ["yes", "no"]), (-13, ["no", "yes"])):
        run = forecast()
        run["ATH"] |= {(at + hours * HOUR).replace(minute=0): GUSTY for at in (noon, ours)}
        assert list(flags(past_of(past, lambda _: run)).values()) == expected
        assert [day.flag.value for day in tonight(ahead("a", 30), ahead("b", 30, key=LY1_IN), readings=run)] == expected


def test_a_weather_file_is_read_once_for_all_its_flights(places):
    first = datetime(2026, 12, 7, 8)
    numbers = [listed(f"{day}-{i:02}", first + timedelta(days=day, minutes=i), flight_no=str(100 * day + i))
               for i in range(20) for day in (1, 0)]
    calls = []
    past = past_of(numbers, lambda run: calls.append(run) or forecast())
    assert calls == [datetime(2026, 12, 5, 12), datetime(2026, 12, 6, 12)]  # oldest first
    assert len(past["delays"]) == len(past["cancellations"]) == 40


def test_the_level_and_the_figure_read_closed_flights_of_the_24_hour_row_only():
    noon = datetime(2026, 12, 7, 12)

    def one(no: int, *changes, at: datetime = noon, **kw):
        return listed(str(no), at + no * timedelta(minutes=5), *changes, flight_no=str(no), **kw)

    closed = LAST - 48 * HOUR
    unlisted = one(9)
    unlisted[1][0]["observed_at"] = unlisted[0]["sched_utc_final"] - 24 * HOUR + SECOND
    numbers = [
        one(1), one(2, late=60.0), one(3, late=59.0), one(4, late=90.0, outcome="landed", direction="A"),
        # cancelled ten hours before it was due: it was in the row
        one(5, (noon - 10 * HOUR, {"status": "CANCELED"}), outcome="canceled", late=90.0),
        listed("6", closed, flight_no="6"),  # 48 hours ago to the second
        # and these are out: open; cancelled before the 24-hour point; no known result; listed too late
        listed("7", closed + timedelta(minutes=1), flight_no="7"),
        one(8, (noon - 30 * HOUR, {"status": "CANCELED"}), outcome="canceled"),
        unlisted, one(10, outcome="vanished"), one(11, outcome="canceled", status="CANCELED")]
    past = past_of(numbers)
    assert {p.key: p.y for p in past["delays"]} == {
        ("LY", "1", "D"): 0, ("LY", "2", "D"): 1, ("LY", "3", "D"): 0, ("LY", "4", "A"): 1, ("LY", "6", "D"): 0}
    assert {p.key: p.y for p in past["cancellations"]} == {
        ("LY", "1", "D"): 0, ("LY", "2", "D"): 0, ("LY", "3", "D"): 0, ("LY", "4", "A"): 0, ("LY", "5", "D"): 1,
        ("LY", "6", "D"): 0}
    assert all(p.flag == "unknown" for half in past.values() for p in half)
    assert [len(half) for half in past.values()] == [5, 6]  # each flight once


def test_a_past_flight_goes_by_its_lead_number_its_airline_and_its_israel_day():
    """LO 155, LY 9255 and UA 7000 are one flight, under LO (C8: the smallest number); 22:30 UTC is the next day in
    Israel. The delay is any of its numbers'."""
    at = datetime(2026, 12, 7, 22, 30)
    past = past_of([listed("a", at, airline="LY", flight_no="9255", late=75.0),
                    listed("b", at, airline="LO", flight_no="155", late=0.0),
                    listed("c", at, airline="UA", flight_no="7000", late=0.0)])
    expected = Past(("LO", "155", "D"), "LO", date(2026, 12, 8), 1, "unknown")
    assert past == {"delays": [expected], "cancellations": [expected._replace(y=0)]}


def test_the_past_flights_of_a_larger_model_are_the_frozen_tables_row(model):  # noqa: F811
    """On the counting's hand-built model: the 24-hour row's own flights, each under a number and an airline its records
    hold."""
    table, obs, snaps = model
    last, blended = counting.last_sighting(snaps), blend.records(*model)
    flights_ = counting.flights(table, last)
    past = past_flights(table, obs, snaps, flights_, lambda run: None, RECIPE)
    row = blended.airport.rows[24]
    assert (sum(p.y for p in past["cancellations"]), len(past["cancellations"])) == (row.cancelled, row.flights)
    assert len(past["delays"]) == row.flights - row.cancelled
    r = pooled.records(table, flights_, blended, last)
    for half, own in past.items():
        for p in own:
            number_, airline, _ = pooled.counts(half, r, p.key, p.airline)
            assert number_.n and airline.n and number_.k >= p.y and airline.k >= p.y


# --- the night, put together -----------------------------------------------------------------------

def test_a_night_is_put_together_as_of_the_last_sighting(places):
    """The last list was stored at 19:30 and seen again until LAST, by when a cancelled flight of 49 hours before is
    closed. Each half has its own past flights, set against its own weights."""
    noon = datetime(2026, 12, 7, 12)

    def cancelled(fid: str, sched: datetime, **kw):
        return listed(fid, sched, (sched - 10 * HOUR, {"status": "CANCELED"}), outcome="canceled", **kw)

    lo = dict(airline="LO", flight_no="2")
    table, obs, _ = made_model(
        listed("late", noon, late=60.0), listed("b", noon - 24 * HOUR), listed("c", noon - 48 * HOUR),
        cancelled("just closed", LAST - 49 * HOUR), listed("e", noon + HOUR, **lo),
        cancelled("f", noon - 23 * HOUR, **lo), cancelled("g", noon - 47 * HOUR, **lo))
    snaps, days = board((LAST - 6 * HOUR, LAST)), [ahead("soon", 4), ahead("stormy", 30, delayed=True)]
    flights_, blended = counting.flights(table, LAST), blend.records(table, obs, snaps)
    now, storm = chances.moment(table, obs, snaps), forecast(noon, LAST + 30 * HOUR)
    assert now == chances.Moment(table, obs, snaps, LAST, flights_, blended)

    def put_together(recipe: Recipe):
        return chances.night(now, days, lambda run: storm, recipe)

    records = pooled.records(table, flights_, blended, LAST)
    past = past_flights(table, obs, snaps, flights_, lambda run: storm, RECIPE)
    figures = {"delays": pooled.figures("delays", records, past["delays"], Weights(airline=100, number=14)),
               "cancellations": pooled.figures("cancellations", records, past["cancellations"],
                                               Weights(airline=50, number=20))}
    found = put_together(RECIPE)
    assert found == chances.Night(work_out(days, LAST, blended, records, figures, lambda run: storm, RECIPE), figures,
                                  records)
    assert records.numbers["cancellations"][LY1] == Count(1, 4) and records.numbers["delays"][LY1] == Count(1, 3)
    assert figures["delays"].level != 1 != figures["cancellations"].level
    assert [list(day.cancel) for day in found.days] == [[6, 3], [48, 24, 12, 6, 3]]  # by the hours left at LAST
    # with the recipe off, the blend's chances alone
    assert put_together(OFF) == chances.Night(work_out(days, LAST, blended, None, {}, lambda run: storm, OFF), {}, None)


@pytest.mark.parametrize("recipe", [RECIPE, OFF], ids=["on", "off"])
def test_a_day_already_past_stops_the_night(recipe):
    """It has no time left to give a chance for, and its row would be stored."""
    now = chances.moment(*made_model(listed("a", LAST - 50 * HOUR)))
    soon = ahead("in a second", 1 / 3600)
    assert [day.ahead for day in chances.night(now, [soon], lambda run: None, recipe).days] == [soon]
    for hours in (0, -1 / 3600, -30):
        with pytest.raises(ValueError, match="day 217 is not ahead"):
            chances.night(now, [soon, ahead("day 217", hours)], lambda run: None, recipe)


# --- a page with no flight ahead -------------------------------------------------------------------

def test_the_next_chance():
    """The 70-hour row for a cancellation, the level in, and neither weather number; a delay's by its own direction."""
    def shown(half: str, key, recipe: Recipe = RECIPE) -> Three:
        on = recipe.on
        return next_chance(half, BLENDED, POOLED if on else None, FIGURES if on else {}, key, "LY", recipe)

    level = approx(CANCEL * 0.9 * 1.3)
    assert shown("cancellations", LY1) == Three(approx(BLEND_CANCEL * 0.9), level, level)
    level = approx(DELAY * 1.1)
    assert shown("delays", LY1) == Three(approx(BLEND_DELAY), level, level)
    # LY 1's arrivals have no flight and El Al's none in that direction: the airport's arrivals alone, 0.05
    assert shown("delays", LY1_IN) == Three(approx((4 + 100 * 0.05) / 117), approx(0.055), approx(0.055))
    assert shown("cancellations", LY1, OFF) == Three(approx(BLEND_CANCEL * 0.9), None, None)
    assert shown("delays", LY1, OFF) == Three(approx(BLEND_DELAY), None, None)


# --- the chance file -------------------------------------------------------------------------------

DAYS = (ahead("a-1", 30), ahead("a-2", 54.5), ahead("b", 7.25, delayed=True), ahead("c", 71, upcoming=False),
        ahead("d", 1, key=LY1_IN))


def stored(days=None, **changes) -> bytes:
    facts = {"written": WRITTEN, "build_id": "20261211T014013Z-0123abcd", "board_time": LAST,
             "commit": "0f29c2e", "run": RUN, "blended": BLENDED, "pooled_": POOLED, "figures": FIGURES,
             "recipe": RECIPE}
    return chances.body(tonight(*DAYS) if days is None else days, **(facts | changes))


def test_a_chance_file_reads_back(places, any_machine):  # noqa: F811
    days = tonight(*DAYS, readings=forecast(LAST + 30 * HOUR))
    body = stored(days)
    found = read(body)
    assert (found.version, found.written) == ("rehearsal", WRITTEN)
    assert list(found.rows) == [day.ahead.flight_id for day in days] == ["a-1", "a-2", "b", "c", "d"]
    for day in days:  # exactly, to the last bit, and in the types it was given in
        row, a = found.rows[day.ahead.flight_id], day.ahead
        counts = row.pop("counts")
        assert row == {"number": a.key, "airline": a.airline, "airport": a.airport, "sched_utc": a.sched_utc,
                       "flag": day.flag, "cancel": day.cancel, "delay": day.delay}
        assert set(counts) == {"blend", "delays", "cancellations"}
        assert all(type(three) is Three for three in (row["delay"], *row["cancel"].values()))
        assert type(row["flag"]) is Flag and type(row["number"]) is tuple
    first, late, cancelled = (found.rows[fid] for fid in ("a-1", "b", "c"))
    assert first["flag"].value == "yes" and first["cancel"][24].model == days[0].cancel[24].model > 0
    assert late["delay"] == cancelled["delay"] == NO_CHANCE
    assert list(late["cancel"]) == [12, 6, 3] and cancelled["cancel"] == {}
    assert body[4:8] == bytes(4) and stored(days) == body  # the same input, the same bytes
    assert read(stored(())).rows == {}


def test_a_figure_reads_back_whatever_its_digits():
    odd = [1 / 3, 0.1 + 0.2, 5e-324, 1e-17, 0.95, 0.0]
    day = tonight(ahead("a", 90))[0]
    given = chances.Day(day.ahead, {h: Three(x, x / 3, x / 7) for h, x in zip(day.cancel, odd)}, Three(0.1, None, None),
                        day.flag)
    row = read(stored([given])).rows["a"]
    assert row["cancel"] == given.cancel and row["delay"] == Three(0.1, None, None)


@pytest.mark.parametrize("figure", [float("nan"), float("inf")])
def test_a_chance_that_is_no_number_is_not_stored(figure):
    """It stops the night that made it. Stored, it would stop every later night that reads the file."""
    day, = tonight(ahead("a", 30))
    for days, figures in (([replace(day, delay=day.delay._replace(model=figure))], FIGURES),
                          ([replace(day, cancel=day.cancel | {24: Three(figure, None, None)})], FIGURES),
                          ([day], FIGURES | {"delays": FIGURES["delays"]._replace(level=figure)})):
        with pytest.raises(ValueError):
            stored(days, figures=figures)


def test_the_chance_file_holds_what_its_chances_were_worked_out_from(places):
    doc = json.loads(gzip.decompress(stored(tonight(*DAYS, readings=forecast(LAST + 30 * HOUR)))))
    rows = doc.pop("rows")
    assert doc == {
        "format": 1, "version": "rehearsal", "written": "2026-12-11T02:01:05Z",
        "model_build": "20261211T014013Z-0123abcd", "board_time": "2026-12-11T01:30:00Z", "commit": "0f29c2e",
        "weather_run": "2026-12-10T12:00:00Z",
        "weights": {"delays": {"airline": 100, "number": 14}, "cancellations": {"airline": 50, "number": 20}},
        "limits": {"gust_kmh": 60, "visibility_m": 1000, "snow_cm": 1},
        # k of n flights, and whether they clear C8's floor
        "airport": {"cancelled": [100, 1000, True],
                    "rows": {"70": [90, 1000, True], "48": [80, 1000, True], "24": [50, 1000, True],
                             "12": [40, 1000, True], "6": [30, 1000, True], "3": [20, 1000, True]},
                    "delayed": {"D": [100, 1000, True], "A": [50, 1000, True]}},
        "figures": {"delays": {"level": 1.1, "yes": 1.5, "no": 0.9, "on": True},
                    "cancellations": {"level": 1.3, "yes": 1.8, "no": 0.7, "on": True}}}
    first = rows["a-1"]
    assert {name: value for name, value in first.items() if name not in ("cancel", "delay")} == {
        "number": ["LY", "1", "D"], "airline": "LY", "airport": "ATH", "sched_utc": "2026-12-12T07:30:00Z",
        "flag": ["yes", ["TLV"]],
        # the number's, then its airline's: for the blend cancelled, flights, delayed, flew; for each half k and n
        "counts": {"blend": [[2, 10, 2, 8], [3, 20, 4, 17]], "delays": [[2, 8], [3, 10]],
                   "cancellations": [[1, 8], [2, 18]]}}
    assert rows["b"]["delay"] is rows["c"]["delay"] is None and rows["c"]["cancel"] == {}  # none to give: null
    assert rows["d"]["counts"] == {"blend": [[0, 0, 0, 0], [3, 20, 4, 17]], "delays": [[0, 0], [0, 0]],
                                   "cancellations": [[0, 0], [2, 18]]}


def test_the_file_says_which_rates_clear_the_floor():
    """Nine cancelled do not: the row's chances were then scaled by another row."""
    thin = replace(AIRPORT, rows=AIRPORT.rows | {24: made(9, 1000)}, delay=AIRPORT.delay | {"A": made(9, 1000)})
    airport = json.loads(gzip.decompress(stored((), pooled_=replace(POOLED, airport=thin))))["airport"]
    assert airport["rows"]["24"] == airport["delayed"]["A"] == [9, 1000, False]
    assert airport["rows"]["48"] == [80, 1000, True]


def test_a_night_with_no_weather_file_says_so():
    assert json.loads(gzip.decompress(stored(run=None)))["weather_run"] is None


def test_the_time_in_a_chance_file_is_its_names(any_machine):  # noqa: F811
    """Cut to the second, as the name is, so that the two never differ."""
    written = WRITTEN + timedelta(microseconds=999_999)
    assert read(stored(written=written)).written == WRITTEN == parse_key(chances_key(written))[1]


@pytest.mark.parametrize("version, start", [("forecast-v1", START), ("rehearsal", None)])
def test_a_chance_file_in_another_format_is_refused(version, start):
    body = stored(recipe=Recipe(WEIGHTS, LIMITS, start))
    assert read(body).version == version and len(read(body).rows) == 5  # the version is the recipe's own
    for other in (changed(body, format=2), changed(body, "format"), changed(body, format="1"), changed(body, "rows"),
                  changed(body, rows=[217])):
        with pytest.raises(InputError):
            read(other)


@pytest.mark.parametrize("version", ["forecast-v2", "forecast-v0"])
def test_another_versions_file_comes_back_with_no_rows(version):
    """Whatever its format: it is passed over, not read."""
    body = changed(stored(), version=version)
    for other in (body, changed(body, format=2), changed(body, "format"), changed(body, "rows"),
                  changed(body, rows={"x": None})):
        assert read(other) == chances.Stored(version, WRITTEN, {})


@pytest.mark.parametrize("body", [
    *UNREADABLE.values(), changed(stored(), "version"), changed(stored(), version=217), changed(stored(), "written"),
    changed(stored(), written="61 of 217"), changed(stored(), written=217)],
    ids=[*UNREADABLE, "no version", "version a number", "no time", "time in words", "time a number"])
def test_a_chance_file_in_another_form_is_refused_with_none_of_its_content(body):
    refused_in_silence(read, body)


ROW = json.loads(gzip.decompress(stored()))["rows"]["a-1"]
MISFITS = {f"no {name}": {field: value for field, value in ROW.items() if field != name} for name in ROW} | {
    "no field": {}, "null": None, "a list": list(ROW), "cancel a list": ROW | {"cancel": [[0.217, 0.217, 0.217]]},
    "another checkpoint": ROW | {"cancel": {"36": [0.217, 0.217, 0.217]}},
    "a checkpoint in words": ROW | {"cancel": {"a day": [0.217, 0.217, 0.217]}},
    "two parts of a number": ROW | {"number": ["LY", "217"]}, "a number in one text": ROW | {"number": "LY1"},
    "a flag alone": ROW | {"flag": ["yes"]}, "a flag as text": ROW | {"flag": "no"},
    "a time in words": ROW | {"sched_utc": "at 217"}, "a time as a number": ROW | {"sched_utc": 217},
    "a time with an offset": ROW | {"sched_utc": "2026-12-12T07:30+02:00"}}
CHANCES_OF_ANOTHER_SHAPE = {
    "two figures": [0.217, 0.217], "four": [0.217] * 4, "one figure": 0.217, "text": "217", "an object": {},
    "a text among them": [0.217, "0.217", None], "true": [0.217, True, None], "no number": [0.217, float("nan"), None],
    "a number past any float": [0.217, 10 ** 400, None]}
MISFITS |= {f"a delay of {name}": ROW | {"delay": value} for name, value in CHANCES_OF_ANOTHER_SHAPE.items()}
MISFITS |= {f"a cancellation of {name}": ROW | {"cancel": ROW["cancel"] | {"24": value}}
            for name, value in CHANCES_OF_ANOTHER_SHAPE.items()}


@pytest.mark.parametrize("row", MISFITS.values(), ids=MISFITS.keys())
def test_a_row_of_another_shape_is_refused(row):
    """Read as it stands, it would leave its flight unscored in silence."""
    assert read(changed(stored(), rows={"y": ROW})).rows["y"]["cancel"][24].blend == approx(BLEND_CANCEL * 0.5)
    refused_in_silence(read, changed(stored(), rows={"y": ROW, "flight 217": row}))
