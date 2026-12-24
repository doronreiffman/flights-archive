"""The free rules the forecast model's recipe uses, held by what they return on a small made-up model
(docs/forecast-model.md, "The freeze"): a flight's label in lists, the hour rule, a number's own label, a page's
rows, the flight whose airline a page takes, the days ahead the chances are worked out for, which stored files a night
downloads and so its test can see, which chance a page shows once a verdict stands, and when the weather is asked for
no more. The files they live in may change; these results may not while the version is scored or shown. Expected values
by hand; a label by its name in words.py, whose wording may change. This file imports nothing from the tests folder:
what it took from there could change what it holds without the tag noticing (tests/test_forecast_recipe.py).

The last sighting is LAST. Two numbers of one flight (counting rule C1) share their time, direction, airport, terminal,
desks and expected time here. All times are naive UTC, two hours behind Israel's.
"""
import time
from datetime import datetime, timedelta
from fractions import Fraction
from itertools import product
from types import SimpleNamespace

import pytest

from timeline import build, counting, display, flights, forecast, views, words
from timeline.chances import DayAhead, InputError
from timeline.inputs import needed
from timeline.recipe import LIMITS, Recipe, Weights
from timeline.trial import Verdict
from timeline.words import CANCELLED, DEPARTED, LANDED, NO_NEWS_YET, UNKNOWN, UPCOMING


@pytest.fixture
def israeli_machine(monkeypatch):
    """Run as on the owner's Mac: a naive astimezone() would then read UTC values as Israel time."""
    monkeypatch.setenv("TZ", "Asia/Jerusalem")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def T(day: int, hour: int, minute: int = 0) -> datetime:
    """A model time (naive UTC) in November 2026."""
    return datetime(2026, 11, day, hour, minute)


LAST = T(10, 12)  # the last sighting


def number(fid: str, sched_utc: datetime, **kw) -> dict:
    """A row of the model's flights table with the columns counting reads, and the first scheduled time a retime
    leaves behind; `kw` sets any of them. By default: LY 1 departing to ATH, never retimed, departed on time from
    terminal 3 at desks 1-5, first seen three days before its time and last seen at it."""
    local = sched_utc + timedelta(hours=2)
    r = {"flight_id": fid, "airline": "LY", "flight_no": "1", "direction": "D", "airport": "ATH",
         "sched_utc_final": sched_utc, "sched_local_first": local, "sched_local_final": local,
         "est_utc_final": sched_utc, "terminal_final": 3, "counters_final": "1-5", "outcome": "departed",
         "first_seen_at": sched_utc - timedelta(days=3), "last_seen_at": sched_utc}
    unknown = set(kw) - set(r)
    assert not unknown, unknown
    return r | kw


def row(fid: str, sched_utc: datetime, outcome: str, late: int | None = 0, **kw) -> dict:
    """A row of the model's flights table with every column a page's rows read, last expected `late` minutes after its
    scheduled time (None: no expected time). `kw` sets any column of `number`."""
    est = None if late is None else sched_utc + timedelta(minutes=late)
    cancelled = outcome == "canceled"
    return number(fid, sched_utc, outcome=outcome, est_utc_final=est, **kw) | {
        "est_minus_sched_min": late, "est_local_final": None if est is None else est + timedelta(hours=2),
        "airline_name": "AN AIRLINE", "city_en": "A CITY", "city_he": None, "uncanceled": False,
        "canceled_first_seen_at": sched_utc - timedelta(hours=10) if cancelled else None,
        "cancel_lead_min": 600.0 if cancelled else None, "cancel_lead_max_min": 616.0 if cancelled else None,
        "cancel_lead_censored": False if cancelled else None, "codeshare_group_id": fid}


def lh(fid: str, sched_utc: datetime, outcome: str, flight_no: str) -> dict:
    return row(fid, sched_utc, outcome, airline="LH", flight_no=flight_no, airport="FRA")


def waw(fid: str, sched_utc: datetime, outcome: str, airline: str, flight_no: str, late: int = 0) -> dict:
    return row(fid, sched_utc, outcome, late, airline=airline, flight_no=flight_no, airport="WAW")


TABLE = [
    # flights of one number
    row("departed", T(8, 6), "departed", 59, flight_no="1"),
    row("departed 60", T(8, 7), "departed", 60, flight_no="1"),
    row("landed", T(8, 9), "landed", 60, flight_no="2", direction="A"),
    row("landed 59", T(8, 10), "landed", 59, flight_no="4", direction="A"),
    row("no time", T(8, 12), "departed", None, flight_no="3"),
    row("retimed", T(8, 13), "departed", sched_local_first=T(8, 12), flight_no="3"),  # from 12:00 in Israel to 15:00
    row("cancelled", T(8, 15), "canceled", 60, flight_no="5"),
    row("vanished", T(8, 18), "vanished", 60, flight_no="7"),
    row("gap", T(8, 19), "gap", flight_no="7"),
    row("dropped", T(8, 20), "dropped", flight_no="7"),
    # past, though 13:00 in Israel reads after LAST, and so does the time it is expected at
    row("no news", T(10, 11), "open", 90, flight_no="9"),
    row("upcoming", T(11, 6), "open", 60, flight_no="11"), row("upcoming 12th", T(12, 6), "open", flight_no="11"),
    # ahead, though it was first scheduled, and is now expected, before LAST
    row("early", T(10, 13), "open", -90, flight_no="13", sched_local_first=T(10, 11)),
    row("cancelled ahead", T(11, 9), "canceled", flight_no="13"),
    # ended with its scheduled time still ahead: landed early, or off the list just before it
    row("landed early", T(10, 12, 10), "landed", -90, flight_no="6", direction="A"),
    row("dropped ahead", T(10, 12, 30), "dropped", flight_no="7"),
    # flights of two numbers, each ending its own way
    lh("a1", T(9, 6), "canceled", "0691A"), lh("a2", T(9, 6), "departed", "695"),
    lh("b1", T(9, 9), "open", "0691A"), lh("b2", T(9, 9), "departed", "695"),
    lh("c1", T(9, 12), "canceled", "0691A"), lh("c2", T(9, 12), "vanished", "695"),
    lh("d1", T(10, 12), "canceled", "0691A"), lh("d2", T(10, 12), "open", "695"),  # at the last sighting
    lh("e1", T(11, 12), "canceled", "0691A"), lh("e2", T(11, 12), "open", "695"),  # ahead of it
    # LY 9255: the nearest day ahead, on the 11th, is sold as LO 155 too and cancelled
    waw("ly9255 8th", T(8, 7), "departed", "LY", "9255"),
    waw("ly9255 10th", T(10, 12), "open", "LY", "9255", 30),  # at the last sighting: not ahead, though expected later
    waw("ly9255 12th", T(12, 7), "open", "LY", "9255"),
    waw("ly9255 11th", T(11, 7), "canceled", "LY", "9255"), waw("lo155 11th", T(11, 7), "canceled", "LO", "155"),
    # LY 9257: no day ahead; its newest, on the 9th, is sold as LO 157 too
    waw("ly9257 9th", T(9, 7), "departed", "LY", "9257"), waw("lo157 9th", T(9, 7), "departed", "LO", "157"),
    waw("ly9257 7th", T(7, 7), "departed", "LY", "9257"),
    # LY 9259: the nearest day ahead, sold as LO 159 too, has left the list
    waw("ly9259 11th", T(11, 8), "vanished", "LY", "9259"), waw("lo159 11th", T(11, 8), "gap", "LO", "159"),
    waw("ly9259 12th", T(12, 8), "open", "LY", "9259"),
    # LY 9261: two flights at one time, to Kutaisi as LH 163 and to Batumi as LO 161. The airport's code puts Batumi
    # first, though its row comes second
    row("ly9261 a", T(11, 9), "open", airline="LY", flight_no="9261", airport="KUT"),
    row("lh163 11th", T(11, 9), "open", airline="LH", flight_no="163", airport="KUT"),
    row("ly9261 b", T(11, 9), "open", airline="LY", flight_no="9261", airport="BUS"),
    row("lo161 11th", T(11, 9), "open", airline="LO", flight_no="161", airport="BUS"),
]
BY_ID = {r["flight_id"]: r for r in TABLE}


def test_display_label_on_the_made_up_model(israeli_machine):
    assert {f.numbers: display.label(f, BY_ID, LAST) for f in counting.flights(TABLE, LAST)} == {
        ("departed",): DEPARTED, ("departed 60",): DEPARTED, ("landed",): LANDED, ("landed 59",): LANDED,
        ("no time",): DEPARTED, ("retimed",): DEPARTED, ("cancelled",): CANCELLED, ("vanished",): UNKNOWN,
        ("gap",): UNKNOWN, ("dropped",): UNKNOWN, ("no news",): NO_NEWS_YET, ("upcoming",): UPCOMING,
        ("upcoming 12th",): UPCOMING, ("early",): UPCOMING, ("cancelled ahead",): CANCELLED,
        ("landed early",): LANDED, ("dropped ahead",): UNKNOWN,
        ("a1", "a2"): DEPARTED,  # one number cancelled, the other departed
        ("b1", "b2"): DEPARTED,  # one still listed, the other departed
        ("c1", "c2"): CANCELLED,  # one cancelled, the other gone without a word
        ("d1", "d2"): NO_NEWS_YET,  # one cancelled, the other still listed, at the last sighting
        ("e1", "e2"): UPCOMING,  # the same, ahead of it
        ("ly9255 8th",): DEPARTED, ("ly9255 10th",): NO_NEWS_YET, ("ly9255 12th",): UPCOMING,
        ("lo155 11th", "ly9255 11th"): CANCELLED,
        ("lo157 9th", "ly9257 9th"): DEPARTED, ("ly9257 7th",): DEPARTED,
        ("lo159 11th", "ly9259 11th"): UNKNOWN, ("ly9259 12th",): UPCOMING,
        ("lh163 11th", "ly9261 a"): UPCOMING, ("lo161 11th", "ly9261 b"): UPCOMING}


def test_delayed_an_hour_on_the_made_up_model():
    expected = {"departed": False, "landed 59": False,  # 59 minutes, leaving and landing
                "departed 60": True, "landed": True,  # 60
                "landed early": False,  # 90 minutes before its time
                "no time": False,
                "retimed": False}  # three hours after its first scheduled time, on time by its last
    assert {fid: display.delayed_an_hour(BY_ID[fid]) for fid in expected} == expected


def test_main_label_on_the_made_up_model(israeli_machine):
    def label(fid: str) -> str:
        return words.main_label(BY_ID[fid]["outcome"], BY_ID[fid]["sched_utc_final"], LAST)

    assert label("e2") == UPCOMING  # still listed ahead
    assert label("e1") == CANCELLED  # cancelled ahead
    assert label("d2") == NO_NEWS_YET  # still listed at the last sighting
    assert label("no news") == NO_NEWS_YET
    # off the list, or landed, with their time still ahead
    assert [label(fid) for fid in ("ly9259 11th", "lo159 11th", "dropped ahead")] == [UNKNOWN, UNKNOWN, UNKNOWN]
    assert label("landed early") == LANDED


def shown() -> list[flights.Row]:
    """The table's rows ready to show, in its order."""
    return flights.make_rows(TABLE, [], LAST, 1, frozenset())


def test_make_rows_label_and_delayed_on_the_made_up_model(israeli_machine):
    expected = {
        "departed": (DEPARTED, False),  # 59 minutes
        "departed 60": (DEPARTED, True), "landed": (LANDED, True),  # 60
        "landed 59": (LANDED, False),
        "no time": (DEPARTED, False),
        "retimed": (DEPARTED, False),
        "cancelled": (CANCELLED, False),  # 60, and never beside CANCELLED
        "vanished": (UNKNOWN, False),  # nor beside UNKNOWN
        "gap": (UNKNOWN, False), "dropped": (UNKNOWN, False),
        "no news": (NO_NEWS_YET, True),
        "upcoming": (UPCOMING, True), "early": (UPCOMING, False),
        "cancelled ahead": (CANCELLED, False), "ly9259 11th": (UNKNOWN, False), "lo159 11th": (UNKNOWN, False),
        "landed early": (LANDED, False), "dropped ahead": (UNKNOWN, False),
        "a1": (CANCELLED, False), "a2": (DEPARTED, False)}  # a number's own label, whatever its flight's other did
    got = {r.flight_id: (r.label, r.delayed) for r in shown()}
    assert {fid: got[fid] for fid in expected} == expected


def test_page_flight_on_the_made_up_model(israeli_machine):
    def of(airline: str, flight_no: str) -> tuple[str, tuple[str, ...]]:
        page = [r for r in shown() if (r.airline, r.flight_no, r.direction) == (airline, flight_no, "D")]
        f = views.page_flight(page, LAST, counting.flights(TABLE, LAST))
        return f.airline, f.numbers

    # the nearest day ahead, though cancelled and with a later one still listed; the partner's lower number leads it
    assert of("LY", "9255") == ("LO", ("lo155 11th", "ly9255 11th"))
    assert of("LY", "9259") == ("LO", ("lo159 11th", "ly9259 11th"))  # the nearest day ahead, though off the list
    assert of("LY", "9257") == ("LO", ("lo157 9th", "ly9257 9th"))  # none ahead: the newest
    assert of("LY", "9261") == ("LO", ("lo161 11th", "ly9261 b"))  # of two at one time, the first by its airport
    assert of("LY", "11") == ("LY", ("upcoming",))  # sold alone: its own; the nearest day ahead, though delayed
    assert of("LY", "13") == ("LY", ("early",))  # ahead by its scheduled time, though expected before the last sighting


def test_the_days_ahead_on_the_made_up_model(israeli_machine):
    by_page: dict[str, list[flights.Row]] = {}
    for r in shown():
        by_page.setdefault(r.page, []).append(r)
    of = counting.flight_of(counting.flights(TABLE, LAST))
    page_flights = {page: [of[r.flight_id] for r in page_rows] for page, page_rows in by_page.items()}
    assert build.days_ahead(by_page, page_flights, LAST) == [
        # its own number is cancelled, though its flight goes on as the next one
        DayAhead("e1", ("LH", "0691A", "D"), "LH", "FRA", T(11, 12), upcoming=False, delayed=False),
        DayAhead("lh163 11th", ("LH", "163", "D"), "LH", "KUT", T(11, 9), upcoming=True, delayed=False),
        DayAhead("e2", ("LH", "695", "D"), "LH", "FRA", T(11, 12), upcoming=True, delayed=False),
        DayAhead("lo155 11th", ("LO", "155", "D"), "LO", "WAW", T(11, 7), upcoming=False, delayed=False),
        DayAhead("lo159 11th", ("LO", "159", "D"), "LO", "WAW", T(11, 8), upcoming=False, delayed=False),
        DayAhead("lo161 11th", ("LO", "161", "D"), "LO", "BUS", T(11, 9), upcoming=True, delayed=False),
        DayAhead("upcoming", ("LY", "11", "D"), "LY", "ATH", T(11, 6), upcoming=True, delayed=True),
        DayAhead("upcoming 12th", ("LY", "11", "D"), "LY", "ATH", T(12, 6), upcoming=True, delayed=False),
        DayAhead("early", ("LY", "13", "D"), "LY", "ATH", T(10, 13), upcoming=True, delayed=False),
        DayAhead("cancelled ahead", ("LY", "13", "D"), "LY", "ATH", T(11, 9), upcoming=False, delayed=False),
        DayAhead("landed early", ("LY", "6", "A"), "LY", "ATH", T(10, 12, 10), upcoming=False, delayed=False),
        DayAhead("dropped ahead", ("LY", "7", "D"), "LY", "ATH", T(10, 12, 30), upcoming=False, delayed=False),
        # under LO, whose flight the nearest day is, on the later day too
        DayAhead("ly9255 11th", ("LY", "9255", "D"), "LO", "WAW", T(11, 7), upcoming=False, delayed=False),
        DayAhead("ly9255 12th", ("LY", "9255", "D"), "LO", "WAW", T(12, 7), upcoming=True, delayed=False),
        DayAhead("ly9259 11th", ("LY", "9259", "D"), "LO", "WAW", T(11, 8), upcoming=False, delayed=False),
        DayAhead("ly9259 12th", ("LY", "9259", "D"), "LO", "WAW", T(12, 8), upcoming=True, delayed=False),
        DayAhead("ly9261 b", ("LY", "9261", "D"), "LO", "BUS", T(11, 9), upcoming=True, delayed=False),
        DayAhead("ly9261 a", ("LY", "9261", "D"), "LO", "KUT", T(11, 9), upcoming=True, delayed=False)]


def test_the_stored_files_a_night_downloads(israeli_machine):
    """The trial sees no chance file but these: from the start on, to the second."""
    weights = dict.fromkeys(("delays", "cancellations"), Weights(airline=100, number=14))
    weather = ["weather/20261027T1200Z.json.gz", "weather/20270131T1200Z.json.gz", "weather/20270201T1200Z.json.gz"]
    before, at_the_start, later = ("chances/20270131T215959Z.json.gz", "chances/20270131T220000Z.json.gz",
                                   "chances/20270315T020105Z.json.gz")
    own = ["chances/verdicts/forecast-v1-cancellations.json", "chances/verdicts/forecast-v1-delays.json"]
    others = ["chances/verdicts/forecast-v2-delays.json", "chances/verdicts/rehearsal-delays.json"]
    keys = [before, at_the_start, later, *own, *others, *weather]
    started = Recipe(weights, LIMITS, datetime(2027, 1, 31, 22))  # 1 February 2027, 00:00 in Israel
    for no_start in (Recipe({}, LIMITS, None), Recipe(weights, LIMITS, None)):
        assert needed(keys, no_start) == weather
    assert needed(keys, started) == [at_the_start, later, *own, *weather]
    for stray in ("chances/20270315T0201Z.json.gz", "weather/notes.txt", "chances/verdicts/forecast-v1-weather.json",
                  "state/published.json"):
        for recipe in (started, Recipe(weights, LIMITS, None)):
            with pytest.raises(InputError, match=stray):
                needed([*keys, stray], recipe)


def verdict(half: str, **changes) -> Verdict:
    """A made-up verdict: a pass that kept the weather, unless `changes` say otherwise."""
    return Verdict(**{
        "version": "forecast-v1", "half": half, "start": datetime(2027, 1, 31, 22), "close": datetime(2027, 3, 24, 9),
        "board_time": datetime(2027, 3, 27, 1, 30), "flights": 21700, "happened": 1217, "weather": (0.0517, 0.0561),
        "weather_kept": True, "total": "fits", "gaps": (61.5, 217.25), "se": 70.75, "errors": (0.0517, 0.0617),
        "error_lower": True, "tenth": (Fraction(615, 2), Fraction(217)), "tenth_holds": True, "passed": True,
        "tenth_size": 2170, "lead": (0.01, 0.0025, 0.0175), "ahead": "model", "luck": False,
        "model_build": "20270327T014015Z-1a2b3c4d", "commit": "c" * 40} | changes)


def test_the_chance_a_page_shows_after_a_verdict():
    """The blend's until its half's test is decided and after a fail; after a pass the model's, or the model without
    its weather number when the verdict left the weather out. The other half's never moves it."""
    outcomes = {"undecided": {}, "failed": {"passed": False}, "passed": {"passed": True},
                "failed without": {"passed": False, "weather_kept": False},
                "passed without": {"passed": True, "weather_kept": False}}
    shown = {"undecided": "blend", "failed": "blend", "failed without": "blend", "passed": "model",
             "passed without": "plain"}
    for half, other in (("delays", "cancellations"), ("cancellations", "delays")):
        for name, changes in outcomes.items():
            for beside, others in outcomes.items():
                verdicts = ({} if name == "undecided" else {half: verdict(half, **changes)}) | (
                    {} if beside == "undecided" else {other: verdict(other, **others)})
                assert forecast.slot(SimpleNamespace(verdicts=verdicts), half) == shown[name], (half, name, beside)


def test_the_fetch_is_over_once_both_verdicts_left_the_weather_out():
    """Over any sooner, a half still under test would lose its weather in silence, and so would one that kept it: after
    a fail as after a pass, since the model goes on being stored and its table goes on growing."""
    undecided, passed, failed = None, {"passed": True}, {"passed": False}
    left_out = [passed | {"weather_kept": False}, failed | {"weather_kept": False}]
    for pair in product((undecided, passed, failed, *left_out), repeat=2):
        verdicts = {half: verdict(half, **changes) for half, changes in zip(("delays", "cancellations"), pair)
                    if changes is not undecided}
        assert forecast.fetch_over(verdicts) == all(changes in left_out for changes in pair), pair
