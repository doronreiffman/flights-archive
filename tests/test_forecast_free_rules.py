"""The free rules the forecast model's recipe uses, held by what they return on a small made-up model
(docs/forecast-model.md, "The freeze"): a flight's label in lists, the hour rule, a number's own label, a page's rows
and the flight whose airline a page takes. The files they live in may change; these results may not while the version
is scored or shown. Expected values by hand.

The last sighting is LAST. Two numbers of one flight (counting rule C1) share their time, direction, airport, terminal,
desks and expected time here. All times are naive UTC, two hours behind Israel's.
"""
from datetime import datetime, timedelta

from counting_helpers import T, number
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import counting, display, flights, views, words

LAST = T(10, 12)  # the last sighting


def row(fid: str, sched_utc: datetime, outcome: str, late: int | None = 0, **kw) -> dict:
    """A row of the model's flights table with every column a page's rows read, last expected `late` minutes after its
    scheduled time (None: no expected time). `kw` sets any column of counting_helpers.number."""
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


def waw(fid: str, sched_utc: datetime, outcome: str, airline: str, flight_no: str) -> dict:
    return row(fid, sched_utc, outcome, airline=airline, flight_no=flight_no, airport="WAW")


TABLE = [
    # flights of one number
    row("departed", T(8, 6), "departed", 59, flight_no="1"),
    row("landed", T(8, 9), "landed", 60, flight_no="2", direction="A"),
    row("no time", T(8, 12), "departed", None, flight_no="3"),
    row("cancelled", T(8, 15), "canceled", 60, flight_no="5"),
    row("unknown", T(8, 18), "vanished", 60, flight_no="7"),
    row("no news", T(10, 11), "open", 60, flight_no="9"),  # 13:00 in Israel: past, though its clock reads after LAST
    row("upcoming", T(11, 6), "open", 60, flight_no="11"),
    row("cancelled ahead", T(11, 9), "canceled", flight_no="13"),
    # flights of two numbers, each ending its own way
    lh("a1", T(9, 6), "canceled", "0691A"), lh("a2", T(9, 6), "departed", "695"),
    lh("b1", T(9, 9), "open", "0691A"), lh("b2", T(9, 9), "departed", "695"),
    lh("c1", T(9, 12), "canceled", "0691A"), lh("c2", T(9, 12), "vanished", "695"),
    lh("d1", T(10, 12), "canceled", "0691A"), lh("d2", T(10, 12), "open", "695"),  # at the last sighting
    lh("e1", T(11, 12), "canceled", "0691A"), lh("e2", T(11, 12), "open", "695"),  # ahead of it
    # LY 9255: the nearest day ahead, on the 11th, is sold as LO 155 too and cancelled
    waw("ly9255 8th", T(8, 7), "departed", "LY", "9255"),
    waw("ly9255 10th", T(10, 12), "open", "LY", "9255"),  # at the last sighting: not ahead
    waw("ly9255 12th", T(12, 7), "open", "LY", "9255"),
    waw("ly9255 11th", T(11, 7), "canceled", "LY", "9255"), waw("lo155 11th", T(11, 7), "canceled", "LO", "155"),
    # LY 9257: no day ahead; its newest, on the 9th, is sold as LO 157 too
    waw("ly9257 9th", T(9, 7), "departed", "LY", "9257"), waw("lo157 9th", T(9, 7), "departed", "LO", "157"),
    waw("ly9257 7th", T(7, 7), "departed", "LY", "9257"),
]
BY_ID = {r["flight_id"]: r for r in TABLE}


def test_display_label_on_the_made_up_model(israeli_machine):
    assert {f.numbers: display.label(f, BY_ID, LAST) for f in counting.flights(TABLE, LAST)} == {
        ("departed",): "DEPARTED", ("landed",): "LANDED", ("no time",): "DEPARTED", ("cancelled",): "CANCELLED",
        ("unknown",): "UNKNOWN", ("no news",): "NO NEWS YET", ("upcoming",): "UPCOMING",
        ("cancelled ahead",): "CANCELLED",
        ("a1", "a2"): "DEPARTED",  # one number cancelled, the other departed
        ("b1", "b2"): "DEPARTED",  # one still listed, the other departed
        ("c1", "c2"): "CANCELLED",  # one cancelled, the other gone without a word
        ("d1", "d2"): "NO NEWS YET",  # one cancelled, the other still listed, at the last sighting
        ("e1", "e2"): "UPCOMING",  # the same, ahead of it
        ("ly9255 8th",): "DEPARTED", ("ly9255 10th",): "NO NEWS YET", ("ly9255 12th",): "UPCOMING",
        ("lo155 11th", "ly9255 11th"): "CANCELLED",
        ("lo157 9th", "ly9257 9th"): "DEPARTED", ("ly9257 7th",): "DEPARTED"}


def test_delayed_an_hour_on_the_made_up_model():
    assert [BY_ID[fid]["est_minus_sched_min"] for fid in ("departed", "landed", "no time")] == [59, 60, None]
    assert [display.delayed_an_hour(BY_ID[fid]) for fid in ("departed", "landed", "no time")] == [False, True, False]


def test_main_label_on_the_made_up_model(israeli_machine):
    def label(fid: str) -> str:
        return words.main_label(BY_ID[fid]["outcome"], BY_ID[fid]["sched_utc_final"], LAST)

    assert label("e2") == "UPCOMING"  # still listed ahead
    assert label("e1") == "CANCELLED"  # cancelled ahead
    assert label("d2") == "NO NEWS YET"  # still listed at the last sighting
    assert label("no news") == "NO NEWS YET"


def shown() -> list[flights.Row]:
    """The table's rows ready to show, in its order."""
    return flights.make_rows(TABLE, [], LAST, 1, frozenset())


def test_make_rows_label_and_delayed_on_the_made_up_model(israeli_machine):
    expected = {
        "departed": ("DEPARTED", False),  # 59 minutes
        "landed": ("LANDED", True),  # 60
        "no time": ("DEPARTED", False),
        "cancelled": ("CANCELLED", False),  # 60, and never beside CANCELLED
        "unknown": ("UNKNOWN", False),  # nor beside UNKNOWN
        "no news": ("NO NEWS YET", True),
        "upcoming": ("UPCOMING", True),
        "cancelled ahead": ("CANCELLED", False),
        "a1": ("CANCELLED", False), "a2": ("DEPARTED", False)}  # a number's own label, whatever its flight's other did
    got = {r.flight_id: (r.label, r.delayed) for r in shown()}
    assert {fid: got[fid] for fid in expected} == expected


def test_page_flight_on_the_made_up_model(israeli_machine):
    def of(airline: str, flight_no: str) -> tuple[str, tuple[str, ...]]:
        page = [r for r in shown() if (r.airline, r.flight_no, r.direction) == (airline, flight_no, "D")]
        f = views.page_flight(page, LAST, counting.flights(TABLE, LAST))
        return f.airline, f.numbers

    # the nearest day ahead, though cancelled and with a later one still listed; the partner's lower number leads it
    assert of("LY", "9255") == ("LO", ("lo155 11th", "ly9255 11th"))
    assert of("LY", "9257") == ("LO", ("lo157 9th", "ly9257 9th"))  # none ahead: the newest
    assert of("LY", "11") == ("LY", ("upcoming",))  # sold alone: its own
