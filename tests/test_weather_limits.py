"""The count that sets the bad-weather limits (scripts/weather_limits.py; docs/forecast-model.md, "Bad weather: the one
new factor", "The limits must mean bad, not cold"): which flights are counted and by which night's weather, the 1 in 5,
each step and where it stops, and that no flight's result is read. Made-up flights, positions and weather; expected
values by hand. All times are naive UTC."""
from __future__ import annotations

import importlib.util
import json
import math
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import model.build
from counting_helpers import board, number, seen
from model_helpers import row, write_receipt, write_snapshot
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import airports
from timeline.inputs import Folder, Weather, weather_body, weather_key
from timeline.recipe import Limits
from timeline.weather import reads

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "weather_limits.py"
FIRST = Limits(60, 1000, 1)
CALM, GUSTY, MISTY, SNOWY = (20.0, 24000.0, 0.0), (65.0, 24000.0, 0.0), (20.0, 900.0, 0.0), (20.0, 24000.0, 0.5)
DUE = datetime(2026, 11, 20, 10)
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
LAST = datetime(2026, 12, 11, 1, 30)
# Ben Gurion on the equator, and AAA 800 km east of it: an hour and a half away
PLACES = {"TLV": (0.0, 0.0), "AAA": (0.0, math.degrees(800 / 6371))}


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("weather_limits_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def placed(monkeypatch):
    for code, place in PLACES.items():
        monkeypatch.setitem(airports.POSITIONS, code, place)


def planes(tool, *weathers: tuple[int, tuple]) -> list:
    """An airport's planes: for each (how many, the reading of all three hours), that many."""
    return [tool.Plane({DUE + n * HOUR: reading for n in (-1, 0, 1)}, DUE) for many, reading in weathers
            for _ in range(many)]


# --- the share, and the steps ----------------------------------------------------------------------------------------

def test_no_airport_above_leaves_the_limits_alone(tool):
    found = tool.work_out({"AAA": planes(tool, (16, CALM), (4, GUSTY)), "TLV": planes(tool, (30, CALM))})
    assert found.limits == FIRST == tool.FIRST and found.steps == [] and found.stuck is None
    assert found.shares == {"AAA": tool.Share(4, 20), "TLV": tool.Share(0, 30)}


def test_above_is_more_than_one_in_five(tool):
    assert not tool.Share(4, 20).above and tool.Share(5, 20).above
    assert not tool.Share(20, 100).above and tool.Share(21, 100).above
    found = tool.work_out({"AAA": planes(tool, (15, CALM), (5, GUSTY))})
    assert found.limits == Limits(70, 1000, 1) and len(found.steps) == 1


def test_an_airport_with_fewer_than_20_flights_is_not_counted(tool):
    assert tool.work_out({"AAA": planes(tool, (19, GUSTY)), "TLV": planes(tool, (20, CALM))}).shares == {
        "TLV": tool.Share(0, 20)}
    unknown = planes(tool, (1, (None, None, None)))  # nor is a flight whose weather there is not known
    assert tool.work_out({"AAA": planes(tool, (19, GUSTY)) + unknown, "TLV": planes(tool, (20, CALM)) + unknown}
                         ).shares == {"TLV": tool.Share(0, 20)}


def test_the_highest_share_goes_first_and_the_step_is_for_all(tool):
    """AAA's step clears BBB too: were each to take its own, the gusts would move twice."""
    found = tool.work_out({"BBB": planes(tool, (12, CALM), (8, GUSTY)), "AAA": planes(tool, (10, CALM), (10, GUSTY))})
    assert [(s.airport, s.limit) for s in found.steps] == [("AAA", "gusts")] and found.limits == Limits(70, 1000, 1)
    found = tool.work_out({"AAA": planes(tool, (12, CALM), (8, GUSTY)), "BBB": planes(tool, (10, CALM), (10, MISTY)),
                           "CCC": planes(tool, (11, CALM), (9, SNOWY))})
    assert [(s.airport, s.limit) for s in found.steps] == [("BBB", "visibility"), ("CCC", "snow"), ("AAA", "gusts")]
    assert [s.limits for s in found.steps] == [Limits(60, 800, 1), Limits(60, 800, 2), Limits(70, 800, 2)]
    assert found.limits == Limits(70, 800, 2) and found.stuck is None
    assert found.shares == dict.fromkeys(("AAA", "BBB", "CCC"), tool.Share(0, 20))


def test_equal_shares_go_by_more_flights_then_by_code(tool):
    twenty, forty = ((15, CALM), (5, GUSTY)), ((30, CALM), (10, MISTY))
    assert tool.work_out({"AAA": planes(tool, *twenty), "BBB": planes(tool, *forty)}).steps[0].airport == "BBB"
    assert tool.work_out({"BBB": planes(tool, *twenty), "AAA": planes(tool, *twenty)}).steps[0].airport == "AAA"


def test_the_limit_behind_most_of_the_flagged_flights_moves(tool):
    found = tool.work_out({"AAA": planes(tool, (12, CALM), (1, GUSTY), (3, MISTY), (4, SNOWY))})
    assert (found.steps[0].limit, found.steps[0].behind) == ("snow", 4)
    both = (65.0, 24000.0, 0.5)  # gusts, and 1.5 cm of snow: it counts for each
    found = tool.work_out({"AAA": planes(tool, (12, CALM), (3, MISTY), (2, GUSTY), (3, both))})
    assert (found.steps[0].limit, found.steps[0].behind) == ("gusts", 5)


@pytest.mark.parametrize("weathers, takes", [
    ((SNOWY, MISTY, GUSTY), "gusts"), ((SNOWY, GUSTY), "gusts"), ((SNOWY, MISTY), "visibility")])
def test_a_tie_of_limits_takes_gusts_then_visibility(tool, weathers, takes):
    calm = (20 - 4 * len(weathers), CALM)
    found = tool.work_out({"AAA": planes(tool, calm, *((4, weather) for weather in weathers))})
    assert (found.steps[0].limit, found.steps[0].behind) == (takes, 4)


def test_a_fourth_step_of_one_limit_stops(tool):
    storm, blizzard = (90.0, 24000.0, 0.0), (20.0, 24000.0, 1.5)  # past every step of the gusts; 4.5 cm
    found = tool.work_out({"AAA": planes(tool, (10, CALM), (10, storm)), "BBB": planes(tool, (14, CALM), (6, MISTY))})
    assert [s.limit for s in found.steps] == ["gusts"] * 3 and found.stuck == "gusts"
    assert found.limits == Limits(90, 1000, 1)
    assert found.shares == {"AAA": tool.Share(10, 20), "BBB": tool.Share(6, 20)}
    found = tool.work_out({"AAA": planes(tool, (10, CALM), (10, (89.0, 24000.0, 0.0)))})  # the third is allowed
    assert found.stuck is None and found.limits == Limits(90, 1000, 1)
    found = tool.work_out({"AAA": planes(tool, (10, CALM), (10, blizzard))})
    assert found.stuck == "snow" and found.limits == Limits(60, 1000, 4)
    found = tool.work_out({"AAA": planes(tool, (10, CALM), (10, (20.0, 100.0, 0.0)))})
    assert found.stuck == "visibility" and found.limits == Limits(60, 400, 1)


# --- the flights counted ---------------------------------------------------------------------------------------------

def flight(fid: str, sched: datetime, *changes: tuple[datetime, dict], **kw) -> tuple[dict, list[dict]]:
    """A number's row and what the list showed for it: ON TIME from three days before `sched`, then each change."""
    states = [(sched - 3 * DAY, {"sched_utc": sched, "status": "ON TIME"})]
    for at, change in changes:
        states.append((at, states[-1][1] | change))
    return (number(fid, states[-1][1]["sched_utc"], airport="AAA", **kw),
            [seen(fid, rn, at, **state) for rn, (at, state) in enumerate(states, 1)])


def weather_of(run: datetime, **bad: dict[datetime, tuple]) -> tuple[datetime, Weather]:
    """A run's file, calm at Ben Gurion and at AAA for five days but for the hours given."""
    calm = {run + n * HOUR: CALM for n in range(120)}
    return run, Weather(run, ("TLV", "AAA"), {code: calm | bad.get(code, {}) for code in ("TLV", "AAA")}, None)


def gather(tool, flights: list[tuple[dict, list[dict]]], *weathers):
    return tool.gather([r for r, _ in flights], [o for _, own in flights for o in own], board(LAST), dict(weathers))


def read(tool, found, code: str) -> list[bool | None]:
    return [reads(plane.hours, plane.due, FIRST) for plane in found.planes.get(code, [])]


def test_a_flight_is_read_by_the_run_of_its_own_night(tool, israeli_machine):  # noqa: F811
    """The night is the last one before the 24-hour point, and the hours are those of the time shown then."""
    ten = datetime(2026, 11, 20, 10)
    nights = [weather_of(datetime(2026, 11, day, 12), TLV={ten: GUSTY} if day == 18 else {}) for day in (17, 18, 19)]
    assert read(tool, gather(tool, [flight("a", ten)], *nights), "TLV") == [True]
    early = datetime(2026, 11, 20, 2)  # its 24-hour point is 02:00, before that night's chances
    nights = [weather_of(datetime(2026, 11, day, 12), TLV={early: GUSTY} if day == 17 else {}) for day in (17, 18, 19)]
    assert read(tool, gather(tool, [flight("a", early)], *nights), "TLV") == [True]
    # put off by three hours a few hours before it: the time shown a day ahead is the one read
    nights = [weather_of(datetime(2026, 11, 18, 12), TLV={ten: GUSTY})]
    later = flight("a", ten, (ten - 4 * HOUR, {"sched_utc": ten + 3 * HOUR}))
    assert read(tool, gather(tool, [later], *nights), "TLV") == [True]


@pytest.mark.parametrize("direction, due", [("D", 11), ("A", 8)])
def test_the_other_airport_is_read_when_the_plane_is_due_there(tool, direction, due):
    ten = datetime(2026, 11, 20, 10)
    for hour in range(5, 16):
        run = weather_of(datetime(2026, 11, 18, 12), AAA={ten.replace(hour=hour): GUSTY})
        found = gather(tool, [flight("a", ten, direction=direction)], run)
        assert read(tool, found, "AAA") == [abs(hour - due) <= 1] and read(tool, found, "TLV") == [False]


def test_which_flights_are_counted(tool):
    ten = datetime(2026, 11, 20, 10)
    ahead = LAST + 20 * HOUR
    flights = [
        flight("a", ten),
        flight("b", ten, terminal_final=3, flight_no="2", airline="EY"),  # sold under a second number: one flight
        flight("c", ten + HOUR, (ten - 30 * HOUR, {"status": "CANCELED"}), outcome="canceled"),  # by the 24-hour point
        flight("d", ten + 2 * HOUR, (ten - 5 * HOUR, {"status": "CANCELED"}), outcome="canceled"),  # after it
        flight("e", ahead, outcome="open", last_seen_at=LAST),  # not flown yet
        flight("f", LAST + 30 * HOUR, outcome="open", last_seen_at=LAST),  # its 24-hour point is still to come
        (number("g", ten + 3 * HOUR, airport="AAA"), [seen("g", 1, ten - 10 * HOUR, sched_utc=ten + 3 * HOUR)])]  # late
    runs = [weather_of(datetime(2026, 11, 18, 12)), weather_of(datetime(2026, 12, 9, 12))]
    found = gather(tool, flights, *runs)
    assert [plane.due for plane in found.planes["TLV"]] == [ten, ten + 2 * HOUR, ahead]
    assert len(found.planes["AAA"]) == 3 and (found.flights, found.left_out, found.unplaced) == (3, 0, [])


def test_flights_that_cannot_be_read(tool):
    ten = datetime(2026, 11, 20, 10)
    run, weather = weather_of(datetime(2026, 11, 18, 12))
    row_, obs = flight("a", ten)
    nowhere = (row_ | {"airport": "ZZZ"}, obs)
    found = gather(tool, [nowhere, flight("b", ten + 5 * DAY)], (run, weather))
    assert len(found.planes["TLV"]) == 1 and "AAA" not in found.planes and "ZZZ" not in found.planes
    assert (found.flights, found.left_out, found.unplaced) == (1, 1, ["ZZZ"])  # b's night has no file
    silent = Weather(run, ("TLV", "AAA"), {"TLV": weather.hours["TLV"]}, None)
    found = gather(tool, [(row_, obs)], (run, silent))
    assert list(found.planes) == ["TLV"] and found.unplaced == []


# --- what it prints --------------------------------------------------------------------------------------------------

def reply(run: datetime, reading: tuple, first=(None, 24000.0, None)) -> str:
    """The service's reply: `reading` at every hour of five days but the first."""
    columns = zip(first, *[reading] * 119)
    return json.dumps({
        "utc_offset_seconds": 0, "hourly_units": {"wind_gusts_10m": "km/h", "visibility": "m", "snowfall": "cm"},
        "hourly": dict(zip(("wind_gusts_10m", "visibility", "snowfall"), map(list, columns)))
        | {"time": [f"{run + n * HOUR:%Y-%m-%dT%H:%M}" for n in range(120)]}})


NIGHTS = [datetime(2026, 11, 1 + n, 12) for n in range(20)]  # their runs


@pytest.fixture
def folder(tmp_path) -> Path:
    """Twenty nights' files: gusts of 65 km/h at AAA in the first six, calm for the rest and at Ben Gurion."""
    for n, run in enumerate(NIGHTS):
        replies = {"TLV": reply(run, CALM), "AAA": reply(run, GUSTY if n < 6 else CALM)}
        path = tmp_path / "inputs" / weather_key(run)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(weather_body(run, ["TLV", "AAA"], replies, None))
    return tmp_path / "inputs"


def twenty(outcome=lambda n: "departed") -> tuple[list[dict], list[dict], list[dict]]:
    """A flight for each of those nights, at 10:00 two days after the run, with the result the list showed at its
    time; and one whose night has no file."""
    outcomes = {"departed": "DEPARTED", "canceled": "CANCELED", "unknown": "NOT FINAL"}
    flights = []
    for n in range(21):
        sched = NIGHTS[0] + n * DAY + 46 * HOUR
        flights.append(flight(f"f{n:02}", sched, (sched, {"status": outcomes[outcome(n)]}), outcome=outcome(n)))
    return [r for r, _ in flights], [o for _, own in flights for o in own], board(LAST)


SAID = """\
Flights counted: 20, each by the forecast of its own night. No file for their night: 1 more.
No flight's result was set beside the weather.

The weather on file, from 20 nights:
Gusts: 0.8% of readings missing. The highest is 65 km/h.
Visibility: 0.0% of readings missing. The highest is 24,000 m.
Snow in one hour: 0.8% of readings missing. The highest is 0 cm.

Bad weather is gusts of 60 km/h or more, visibility under 1,000 m, or 1 cm of snow or more in three hours.
Flights with bad weather at each airport, where at least 20 have a forecast:
  AAA: 6 of 20 (30.0%), above 1 in 5
  None at: TLV

Step 1. AAA has the highest share. Of its 6 flights with bad weather, 6 had strong gusts.
The limit for gusts goes from 60 km/h to 70 km/h, at every airport.
Above 1 in 5 now: none.

Flights with bad weather at each airport, by the new limits:
  None at: AAA, TLV

No airport is above 1 in 5. The limits: gusts 70 km/h, visibility 1,000 m, snow 1 cm.
"""


def test_what_it_prints(tool, folder):
    assert tool.report(*twenty(), Folder(folder)) == (SAID, 0)


def test_no_result_is_read(tool, folder):
    """Every flight's result swapped, in the table and on the list at its time: not a letter changes."""
    results = [lambda n: "departed", lambda n: "canceled", lambda n: "canceled" if n % 2 else "departed",
               lambda n: "unknown"]
    assert {tool.report(*twenty(result), Folder(folder)) for result in results} == {(SAID, 0)}


def test_airports_with_no_position_are_named_once(tool, folder):
    table, obs, snaps = twenty()
    for r in table[:3]:
        r["airport"] = "ZZZ"
    said, code = tool.report(table, obs, snaps, Folder(folder))
    assert code == 0 and said.count("ZZZ") == 1
    assert ("\nNo flight's result was set beside the weather.\n"
            "No position, so their own weather is not known: ZZZ.\n\n") in said
    assert "  None at: TLV\n" in said and "AAA" not in said  # 17 flights are left there


def test_where_it_stops_is_said_with_the_airports_still_above(tool, folder):
    for run in NIGHTS[:6]:
        replies = {"TLV": reply(run, CALM), "AAA": reply(run, (99.0, 24000.0, 0.0))}
        (folder / weather_key(run)).write_bytes(weather_body(run, ["TLV", "AAA"], replies, None))
    said, code = tool.report(*twenty(), Folder(folder))
    assert code == 1
    assert said.count("Above 1 in 5 now: AAA 6 of 20.\n") == 3
    assert said.endswith("The limit for gusts has moved three times and does not move again. Still above 1 in 5: "
                         "AAA 6 of 20.\nThe limits stand at gusts 90 km/h, visibility 1,000 m, snow 1 cm. "
                         "You decide before anything goes on.\n")


def test_a_filler_is_called_one(tool):
    run = NIGHTS[0]

    def lines(gusts, visibility, snow) -> list[str]:
        hours = {run: (gusts, visibility, snow), run + HOUR: (None, None, None)}
        return tool.on_file([Weather(run, ("TLV",), {"TLV": hours}, None)])

    filler = " That looks like a filler, not weather: tell the session before anything goes on."
    assert lines(9999.0, 99999.0, 999.0) == [
        "Gusts: 50.0% of readings missing. The highest is 9,999 km/h." + filler,
        "Visibility: 50.0% of readings missing. The highest is 99,999 m.",
        "Snow in one hour: 50.0% of readings missing. The highest is 999 cm." + filler]
    assert lines(143.6, None, 2.17) == [
        "Gusts: 50.0% of readings missing. The highest is 143.6 km/h.",
        "Visibility: 100.0% of readings missing.",
        "Snow in one hour: 50.0% of readings missing. The highest is 2.17 cm."]


# --- the command -----------------------------------------------------------------------------------------------------

def test_the_command_reads_a_built_model_and_writes_nothing(tool, folder, tmp_path, capsys):
    """Twenty flights ten minutes apart from 10:00 UTC on 5 November, on a list seen every half hour a day before."""
    rows = [row(airport="AAA", flight_no=f"{100 + n}",
                sched_local=f"{datetime(2026, 11, 5, 12) + n * timedelta(minutes=10):%Y-%m-%dT%H:%M:%S}")
            for n in range(20)]
    for n in range(11):
        at = datetime(2026, 11, 4, 9) + n * timedelta(minutes=30)
        write_receipt(tmp_path / "receipts", write_snapshot(tmp_path / "raw", at, rows), rows=20)
    model.build.build(tmp_path / "raw", tmp_path / "model", tmp_path / "receipts")
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    given = ["--model", str(tmp_path / "model"), "--inputs"]
    assert tool.main([*given, str(folder)]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("Flights counted: 20,") and "  AAA: 20 of 20 (100.0%), above 1 in 5\n" in out and err == ""
    assert {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*")} == before

    assert tool.main([*given, str(tmp_path / "none")]) == 2
    assert capsys.readouterr().err == f"No weather file in {tmp_path / 'none'}.\n"
    assert tool.main(["--model", str(tmp_path / "none"), "--inputs", str(folder)]) == 2
    assert capsys.readouterr().err == f"No model in {tmp_path / 'none'}.\n"
    damaged = folder / weather_key(datetime(2026, 11, 1, 12))
    whole = damaged.read_bytes()
    damaged.write_bytes(b"")
    assert tool.main([*given, str(folder)]) == 2
    out, err = capsys.readouterr()
    assert out == "" and err.count("\n") == 1
    assert err.endswith(f"Delete {damaged} and fetch again.\n")
    damaged.write_bytes(whole)
    (folder / weather_key(datetime(2026, 11, 3, 12))).unlink()  # the one night's file they are read by
    assert tool.main([*given, str(folder)]) == 2
    out, err = capsys.readouterr()
    assert out == "" and err == "No airport has 20 flights with a forecast on file, so there is nothing to count.\n"
