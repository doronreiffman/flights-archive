"""The bad-weather rule (src/timeline/weather.py; docs/forecast-model.md, "Bad weather: the one new factor"): the run a
night reads, a stored reply turned into hours, the hour a plane is due at each airport, and whether that is bad weather.
Made-up replies and positions; expected values by hand. All times are naive UTC."""
import json
import math
from datetime import date, datetime, timedelta

import pytest

from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import airports
from timeline.recipe import Limits
from timeline.weather import (Flag, distance_km, due, flag, flight_time, hours_of, night_of, reads, run_of,
                              tonights_run, tripped)

LIMITS = Limits(60, 1000, 1)  # the tests' own: the recipe's may move
CALM = (20.0, 24140.0, 0.0)  # gusts in km/h, visibility in metres, snow in cm
GUSTY = (70.0, 24140.0, 0.0)
NOTHING = (None, None, None)
# Ben Gurion on the equator, and an airport 800 km east of it: an hour and a half away
PLACES = {"TLV": (0.0, 0.0), "AAA": (0.0, math.degrees(800 / 6371))}


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 11, hour, minute)


def day(changed: dict[int, tuple] | None = None) -> dict[datetime, tuple]:
    """The hours of 11 December, calm but for those in `changed`."""
    return {at(hour): (changed or {}).get(hour, CALM) for hour in range(24)}


def three(gusts=(20.0,) * 3, visibility=(24140.0,) * 3, snow=(0.0,) * 3) -> dict[datetime, tuple]:
    """09:00, 10:00 and 11:00 of 11 December: what a plane due from 10:00 to 10:59 reads."""
    return dict(zip((at(9), at(10), at(11)), zip(gusts, visibility, snow)))


# --- the night and its run -------------------------------------------------------------------------

@pytest.fixture(params=["this machine", "the owner's Mac"])
def any_machine(request):
    if request.param == "the owner's Mac":
        request.getfixturevalue("israeli_machine")


def test_the_night_and_its_run(any_machine):
    assert night_of(datetime(2026, 12, 11, 2, 4, 59)) == date(2026, 12, 10)
    assert night_of(datetime(2026, 12, 11, 2, 5)) == date(2026, 12, 11)
    assert night_of(datetime(2026, 12, 11, 23, 59)) == date(2026, 12, 11)
    assert run_of(date(2026, 12, 11)) == datetime(2026, 12, 10, 12)
    assert run_of(date(2027, 1, 1)) == datetime(2026, 12, 31, 12)


def test_tonights_run_goes_by_the_last_sightings_date(any_machine):
    """The night's newest list is from about 01:30, before the 02:05 that a past flight's night goes by."""
    assert tonights_run(datetime(2026, 12, 11, 1, 30, 40)) == datetime(2026, 12, 10, 12)
    assert tonights_run(datetime(2026, 12, 10, 23, 45)) == datetime(2026, 12, 9, 12)


# --- when a plane is due ---------------------------------------------------------------------------

def test_distance_and_flight_time():
    assert distance_km((0, 0), (0, 90)) == pytest.approx(10007.543, abs=0.001)  # a quarter of the way round
    assert distance_km((90, 0), (0, 45)) == pytest.approx(10007.543, abs=0.001)
    assert distance_km((60, 0), (60, 180)) == pytest.approx(6671.696, abs=0.001)  # over the pole: 60 degrees
    assert distance_km((32, 35), (32, 35)) == 0
    assert flight_time(800) == timedelta(minutes=90)
    assert flight_time(0) == timedelta(minutes=30)


def test_the_other_airports_time():
    assert due("D", "AAA", at(10), PLACES) == at(11, 30)
    assert due("A", "AAA", at(10), PLACES) == at(8, 30)

    def named_by(direction: str, code: str) -> list[int]:
        """The hours that raise the flag when they alone are gusty at that airport."""
        return [hour for hour in range(24)
                if flag(direction, "AAA", at(10), {"TLV": day(), "AAA": day()} | {code: day({hour: GUSTY})}, LIMITS,
                        PLACES) == Flag("yes", (code,))]

    assert named_by("D", "AAA") == [10, 11, 12]
    assert named_by("A", "AAA") == [7, 8, 9]
    assert named_by("D", "TLV") == named_by("A", "TLV") == [9, 10, 11]


def test_no_hour_without_both_positions():
    assert due("D", "ZZZ", at(10), PLACES) is None
    assert due("D", "AAA", at(10), {"AAA": PLACES["AAA"]}) is None
    assert due("D", "TLV", at(10), {}) == due("A", "TLV", at(10), PLACES) == at(10)


def test_the_positions_are_the_tables(monkeypatch):
    for code, place in PLACES.items():
        monkeypatch.setitem(airports.POSITIONS, code, place)
    run = {"TLV": day(), "AAA": day({12: GUSTY})}
    assert due("D", "AAA", at(10)) == at(11, 30)
    assert flag("D", "AAA", at(10), run, LIMITS) == Flag("yes", ("AAA",))


# --- bad weather at one airport --------------------------------------------------------------------

@pytest.mark.parametrize("when", [at(10), at(10, 20), at(10, 59), at(10, 20) + timedelta(seconds=30.5)], ids=str)
def test_the_three_hours(when):
    assert [hour for hour in range(24) if tripped(day({hour: GUSTY}), when, LIMITS)] == [9, 10, 11]
    assert [hour for hour in range(24) if reads(day({hour: GUSTY}), when, LIMITS)] == [9, 10, 11]
    assert reads(day({8: GUSTY, 12: GUSTY}), when, LIMITS) is False
    assert reads(day({8: NOTHING, 12: NOTHING}), when, LIMITS) is False


def test_the_three_hours_across_midnight():
    hours = day() | {datetime(2026, 12, 12): GUSTY}
    assert reads(hours, at(23, 5), LIMITS) is True


@pytest.mark.parametrize("hours, limit, bad", [
    (three(gusts=(20, 60, 20)), "gusts", True), (three(gusts=(59.9, 59.9, 59.9)), "gusts", False),
    (three(visibility=(24140, 24140, 999)), "visibility", True), (three(visibility=(1000,) * 3), "visibility", False),
    (three(snow=(0.4, 0.3, 0.3)), "snow", True), (three(snow=(0.21, 0.70, 0.09)), "snow", True),
    (three(snow=(0.01, 0.29, 0.70)), "snow", True),  # they add up to a hair under 1 without the rounding
    (three(snow=(0.4, 0.3, 0.2)), "snow", False), (three(snow=(0.35, 0.35, 0.28)), "snow", False),
])
def test_each_limit_at_its_edge(hours, limit, bad):
    assert tripped(hours, at(10), LIMITS) == ((limit,) if bad else ())
    assert reads(hours, at(10), LIMITS) is bad


def test_the_limits_are_the_ones_given_and_named_in_order():
    hours = three(gusts=(20, 20, 65), visibility=(900, 24140, 24140), snow=(0.5, 0.5, 0.5))
    assert tripped(hours, at(10), LIMITS) == ("gusts", "visibility", "snow")
    assert tripped(hours, at(10), Limits(70, 1000, 1)) == ("visibility", "snow")
    assert tripped(hours, at(10), Limits(60, 800, 2)) == ("gusts",)
    assert reads(hours, at(10), Limits(70, 800, 2)) is False


def test_a_null_hour():
    for nulled in (three(gusts=(20, None, 20)), three(visibility=(None, 24140, 24140)), three(snow=(0, 0, None))):
        assert reads(nulled, at(10), LIMITS) is None
        assert tripped(nulled, at(10), LIMITS) == ()
    assert reads(three(gusts=(None, 70, 20)), at(10), LIMITS) is True
    assert reads(three(snow=(None, 1.2, None)), at(10), LIMITS) is True
    assert reads({at(9): CALM, at(10): CALM}, at(10), LIMITS) is None  # 11:00 is missing from the reply
    assert reads({at(9): CALM, at(10): GUSTY}, at(10), LIMITS) is True
    assert reads({}, at(10), LIMITS) is None


# --- the flag --------------------------------------------------------------------------------------

BAD, UNREAD = day({hour: GUSTY for hour in range(24)}), day({hour: NOTHING for hour in range(24)})


@pytest.mark.parametrize("run, expected", [
    ({"TLV": day(), "AAA": day()}, Flag("no", ())),
    ({"TLV": BAD, "AAA": day()}, Flag("yes", ("TLV",))), ({"TLV": day(), "AAA": BAD}, Flag("yes", ("AAA",))),
    ({"AAA": BAD, "TLV": BAD}, Flag("yes", ("TLV", "AAA"))),
    ({"TLV": day()}, Flag("unknown", ())), ({"AAA": day()}, Flag("unknown", ())),
    ({"TLV": day(), "AAA": UNREAD}, Flag("unknown", ())), ({"TLV": UNREAD, "AAA": day()}, Flag("unknown", ())),
    ({"TLV": BAD}, Flag("yes", ("TLV",))), ({"TLV": UNREAD, "AAA": BAD}, Flag("yes", ("AAA",))),
    ({}, Flag("unknown", ())), (None, Flag("unknown", ())),
])
@pytest.mark.parametrize("direction", ["D", "A"])
def test_the_flag(direction, run, expected):
    assert flag(direction, "AAA", at(10), run, LIMITS, PLACES) == expected


def test_the_flag_of_an_airport_with_no_position():
    """Its own reading is unknown, whatever its reply says; bad weather at Ben Gurion still counts."""
    assert flag("D", "ZZZ", at(10), {"TLV": day(), "ZZZ": BAD}, LIMITS, PLACES) == Flag("unknown", ())
    assert flag("D", "ZZZ", at(10), {"TLV": BAD, "ZZZ": day()}, LIMITS, PLACES) == Flag("yes", ("TLV",))


def test_the_flag_of_a_flight_whose_other_airport_is_ben_gurion():
    assert flag("D", "TLV", at(10), {"TLV": day()}, LIMITS, {}) == Flag("no", ())
    assert flag("A", "TLV", at(10), {"TLV": BAD}, LIMITS, {}) == Flag("yes", ("TLV",))
    assert flag("D", "TLV", at(10), {"TLV": UNREAD}, LIMITS, {}) == Flag("unknown", ())


# --- a stored reply --------------------------------------------------------------------------------

FIRST = datetime(2026, 12, 10, 12)


def reply(top: dict | None = None, units: dict | None = None, hourly: dict | None = None) -> str:
    """A reply of the service's shape, five days by the hour from FIRST, with these fields changed."""
    stamps = [(FIRST + timedelta(hours=n)).strftime("%Y-%m-%dT%H:%M") for n in range(120)]
    return json.dumps({
        "latitude": 32.0, "longitude": 34.875, "generationtime_ms": 0.25, "utc_offset_seconds": 0, "timezone": "GMT",
        "timezone_abbreviation": "GMT", "elevation": 36.0,
        "hourly_units": {"time": "iso8601", "wind_gusts_10m": "km/h", "visibility": "m", "snowfall": "cm"}
        | (units or {}),
        "hourly": {"time": stamps, "wind_gusts_10m": [None, 28.1] + [27.0] * 118, "visibility": [12980.0] * 120,
                   "snowfall": [None, 0.07] + [0] * 118} | (hourly or {})} | (top or {}))


LISTS = json.loads(reply())["hourly"]


def test_a_good_reply(any_machine):
    hours = hours_of(reply())
    assert list(hours) == [FIRST + timedelta(hours=n) for n in range(120)]
    assert hours[FIRST] == (None, 12980.0, None)
    assert hours[datetime(2026, 12, 10, 13)] == (28.1, 12980.0, 0.07)
    assert hours[datetime(2026, 12, 15, 11)] == (27.0, 12980.0, 0.0)
    assert flag("D", "TLV", datetime(2026, 12, 10, 15), {"TLV": hours}, LIMITS) == Flag("no", ())


@pytest.mark.parametrize("name", ["wind_gusts_10m", "visibility", "snowfall"])
@pytest.mark.parametrize("value, read", [
    (0, 0.0), (-0.0, 0.0), (-0.1, None), (-999, None), (1_000_000, 1_000_000.0), (1_000_001, None), (1e308, None),
])
def test_a_value_no_weather_has_reads_as_a_null(name, value, read):
    """A filler such as -999, or a slip: the reply does not say, and the rest of it stands."""
    column = ["wind_gusts_10m", "visibility", "snowfall"].index(name)
    good = hours_of(reply())
    hours = hours_of(reply(hourly={name: LISTS[name][:3] + [value] * 3 + LISTS[name][6:]}))
    for n, hour in enumerate(good):
        expected = list(good[hour])
        if 3 <= n < 6:
            expected[column] = read
        assert hours[hour] == tuple(expected)
    if read is None:
        assert reads(hours, FIRST + timedelta(hours=4), LIMITS) is None


def without(name: str) -> str:
    return json.dumps({key: value for key, value in json.loads(reply()).items() if key != name})


MALFORMED = {
    "nothing": "", "cut at once": "{", "cut late": reply()[:-40], "a list": "[]", "null": "null", "a number": "3",
    "a text": '"hourly"', "nested too deep": "[" * 100_000,
    "an error": json.dumps({"error": True, "reason": "No run."}),
    "no hourly": without("hourly"), "hourly null": reply({"hourly": None}), "hourly a list": reply({"hourly": []}),
    "units null": reply({"hourly_units": None}), "no hours": reply(hourly={name: [] for name in LISTS}),
    "a null for a list": reply(hourly={"visibility": None}), "a number for a list": reply(hourly={"snowfall": 0}),
    "times as numbers": reply(hourly={"time": [1797076800 + 3600 * n for n in range(120)]}),
    "times as words": reply(hourly={"time": ["soon"] * 120}),
    "an hour repeated": reply(hourly={"time": LISTS["time"][:119] + LISTS["time"][118:119]}),
    "every hour at half past": reply(hourly={"time": [stamp.replace(":00", ":30") for stamp in LISTS["time"]]}),
    "one hour a second late": reply(hourly={"time": LISTS["time"][:119] + [LISTS["time"][119] + ":01"]}),
} | {f"{name} cut short": reply(hourly={name: values[:119]}) for name, values in LISTS.items()} | {
    f"{name} one too long": reply(hourly={name: values + values[-1:]}) for name, values in LISTS.items()} | {
    f"{type(value).__name__} {str(value)[:4]} in a list": reply(hourly={"wind_gusts_10m": [27.0] * 119 + [value]})
    for value in ("27.0", True, [27.0], {}, math.nan, math.inf, 10 ** 400)}


@pytest.mark.parametrize("text", MALFORMED.values(), ids=MALFORMED.keys())
def test_a_malformed_reply_did_not_arrive(text):
    assert hours_of(text) is None


OTHER_FORMS = {
    "gusts in mph": reply(units={"wind_gusts_10m": "mp/h"}), "visibility in feet": reply(units={"visibility": "ft"}),
    "snow in inches": reply(units={"snowfall": "inch"}), "no units": reply({"hourly_units": {"time": "iso8601"}}),
    "two hours ahead": reply({"utc_offset_seconds": 7200}), "offset null": reply({"utc_offset_seconds": None}),
    "no offset": without("utc_offset_seconds"),
    "an offset in each time": reply(hourly={"time": [f"{stamp}+02:00" for stamp in LISTS["time"]]}),
}


@pytest.mark.parametrize("text", OTHER_FORMS.values(), ids=OTHER_FORMS.keys())
def test_a_reply_in_other_units_or_with_an_offset_did_not_arrive(text):
    assert hours_of(text) is None
