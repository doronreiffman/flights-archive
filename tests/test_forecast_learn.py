"""Learning the forecast model's two weights (src/timeline/learn.py; docs/forecast-model.md, "What is learned, and
when" and "As it stood then"): each night's records as the list had shown them, the night a flight's chance is read
from, every pair and the blend scored on the same flights, and what the command says: for cancellations the pair, two
answers and a path, and no figure besides.

Made-up flights, LY 1 departing to ATH by default; expected values by hand. A flight first listed 10 hours before its
time gives the records something to hold and is itself not scored: it has no 24-hour point. The lists are half an hour
apart, and the last sighting is LAST, 20 November 00:00. All times are naive UTC."""
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from counting_helpers import T, board, seen
from model import build as model_build
from model_helpers import cut_archive
from test_blend import H, model, number  # noqa: F401  (model is a fixture)
from test_record_cut import ABSENT, Archive, differences, listing
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import blend, counting, learn, pooled, weather
from timeline.learn import LADDER, Learned, ended_at, flown_at, stood
from timeline.load import load
from timeline.pooled import Count
from timeline.recipe import Weights

approx = pytest.approx
LAST = T(20, 0)
MINUTE = timedelta(minutes=1)
LY1 = ("LY", "1", "D")

Case = tuple[dict, list[dict]]


def flown(fid: str, sched: datetime, late: float = 0.0, ahead: float = 10, shown: datetime | None = None,
          **kw) -> Case:
    """A flight's row and its observations: first listed `ahead` hours before its time, and shown DEPARTED (an
    arrival, LANDED) at `shown`, 20 minutes after its time unless given."""
    outcome = "landed" if kw.get("direction") == "A" else "departed"
    first, shown = sched - ahead * H, shown or sched + 20 * MINUTE
    return (number(fid, sched, outcome, late=late, first_seen_at=first, last_seen_at=shown, **kw),
            [seen(fid, 1, first, sched_utc=sched), seen(fid, 2, shown, sched_utc=sched, status=outcome.upper())])


def not_flown(fid: str, sched: datetime, outcome: str, **kw) -> Case:
    """A flight listed three days ahead until its time, which ended listed as cancelled, or left the list."""
    first = sched - 72 * H
    own = [seen(fid, 1, first, sched_utc=sched)]
    if outcome == "canceled":
        own.append(seen(fid, 2, sched - H, sched_utc=sched, status="CANCELED"))
    return number(fid, sched, outcome, first_seen_at=first, last_seen_at=sched, **kw), own


def listed(fid: str, sched: datetime, *changes: tuple[float, str], outcome: str = "canceled", ahead: float = 72,
           left: float = 0.0, **kw) -> Case:
    """A flight listed ON TIME from `ahead` hours before its time, then each status from so many hours after its time
    (before it, a number below 0), and last seen `left` hours after it."""
    states = [(-ahead, "ON TIME"), *changes]
    return (number(fid, sched, outcome, first_seen_at=sched - ahead * H, last_seen_at=sched + left * H, **kw),
            [seen(fid, rn, sched + at * H, sched_utc=sched, status=status)
             for rn, (at, status) in enumerate(states, 1)])


def daily(airline: str, flight_no: str, hour: int, late: int, days: int = 10, **kw) -> list[Case]:
    """The number's flight at `hour` on each of the first `days` days of November, the first `late` of them an hour
    late: all closed by the night of 13 November."""
    return [flown(f"{airline}{flight_no}-{d}-{hour}", T(d, hour), 60.0 if d <= late else 0.0, airline=airline,
                  flight_no=flight_no, **kw) for d in range(1, days + 1)]


def archive(*cases: Case, last: datetime = LAST) -> tuple[list[dict], list[dict], list[dict]]:
    """The model of the cases, with a list on every hour and half past it from 31 October, each seen again ten minutes
    later, and one from `last`."""
    lists = [T(1, 0) - 24 * H + n * 30 * MINUTE for n in range(48 * 21)]
    snaps = board(*((t, t + 10 * MINUTE) for t in lists if t < last), last)
    return [row for row, _ in cases], [o for _, own in cases for o in own], snaps


def rebuilt(night: date, *cases: Case, half: str = "delays") -> tuple[pooled.Records, blend.Records]:
    table, obs, snaps = archive(*cases)
    flights_ = counting.flights(table, LAST)
    return stood(half, night, table, obs, snaps, flights_, ended_at(table, obs, snaps, flights_))


def cancelled_of(records) -> dict:
    """k and n of each number's and each airline's record: of the model's cancellation half, or of the blend's."""
    if isinstance(records, pooled.Records):
        return records.numbers["cancellations"] | records.airlines["cancellations"]
    return {name: (t.cancelled, t.flights) for name, t in (records.numbers | records.airlines).items()}


def rate_of(r) -> tuple[int, int]:
    return r.cancelled, r.flights


# --- when a flight had ended -----------------------------------------------------------------------

def test_a_flight_has_flown_from_the_first_list_that_showed_it():
    """LO 155 and LY 9255 are one flight. LY 9255 shows DEPARTED first, and goes back to FINAL for a while."""
    at = T(3, 5)
    lo, lo_seen = flown("lo", at, shown=at + 40 * MINUTE, airline="LO", flight_no="155")
    ly, ly_seen = flown("ly", at, shown=at + 25 * MINUTE, flight_no="9255")
    ly_seen += [seen("ly", 3, at + 30 * MINUTE, sched_utc=at, status="FINAL"),
                seen("ly", 4, at + 50 * MINUTE, sched_utc=at, status="DEPARTED")]
    table, obs, _ = archive((lo, lo_seen), (ly, ly_seen), flown("a", T(3, 7), direction="A"),
                            not_flown("c", T(4, 5), "canceled"), not_flown("v", T(4, 6), "vanished"))
    flights_ = counting.flights(table, LAST)
    assert {f.numbers: flown_at(table, obs, flights_)[f.key] for f in flights_} == {
        ("lo", "ly"): at + 25 * MINUTE, ("a",): T(3, 7, 20),  # a: LANDED
        ("c",): T(6, 5), ("v",): T(6, 6)}  # neither flew: 48 hours after its time


# A flight's own cancellation, listed before the night it is scored from, by two roads. Each is due on the 14th at
# 05:00, so its 24-hour point is the 13th at 05:00 and its night's list is the one 27.5 hours before its time.
KINDS = {
    # LY 9255 cancelled 50 hours before; its partner LO 155 listed ON TIME until 10 hours before, then gone
    "a partner still listed": [
        listed("ly", T(14, 5), (-50, "CANCELED"), flight_no="9255"),
        listed("lo", T(14, 5), outcome="vanished", left=-10, airline="LO", flight_no="155")],
    # cancelled 40 hours before, back 30 hours before, cancelled again 10 hours before
    "put back and cancelled again": [
        listed("a", T(14, 5), (-40, "CANCELED"), (-30, "ON TIME"), (-10, "CANCELED"))],
    # the same, put back only after its night's list, which showed it as cancelled
    "put back after its night": [
        listed("a", T(14, 5), (-40, "CANCELED"), (-26, "ON TIME"), (-10, "CANCELED"))]}


def test_a_cancelled_flight_has_ended_once_it_was_cancelled_for_good():
    at = T(5, 12)
    desks = listed("d", at + 3 * H, (-9, "CANCELED"), (-5, "CANCELED"), (-2, "CANCELED"))
    for o, counters in zip(desks[1], ("1-5", "1-5", "", "7-9")):  # its desks changed twice while it was cancelled
        o["counters"] = counters
    cases = [
        listed("once", at, (-10, "CANCELED")),
        listed("w6", at + H, (-50, "CANCELED"), airline="W6", flight_no="2741"),  # one flight of two numbers
        listed("ua", at + H, (-20, "CANCELED"), airline="UA", flight_no="9002"),
        listed("again", at + 2 * H, (-40, "CANCELED"), (-28, "ON TIME"), (-10, "CANCELED")), desks,
        listed("ly", at + 4 * H, (-50, "CANCELED"), flight_no="9255"),  # its partner was last seen 7 hours before
        listed("lo", at + 4 * H, outcome="vanished", left=-7, airline="LO", flight_no="155"),
        listed("shut", at + 5 * H, (-50, "CANCELED"), flight_no="9355"),  # its partner is listed to the end
        listed("open", at + 5 * H, outcome="open", left=(LAST - at) / H - 5, airline="LO", flight_no="255"),
        listed("iz", at + 6 * H, (-50, "CANCELED"), airline="IZ", flight_no="1083"),
        listed("iz-2", at + 6 * H, (0.5, "DEPARTED"), outcome="departed", left=20, airline="IZ",
               flight_no="83"),  # it departed, and was listed for hours after
        not_flown("gone", at + 7 * H, "vanished")]
    table, obs, snaps = archive(*cases)
    flights_ = counting.flights(table, LAST)
    assert {f.numbers: ended_at(table, obs, snaps, flights_)[f.key] for f in flights_} == {
        ("once",): at - 10 * H, ("ua", "w6"): at - 19 * H, ("again",): at - 8 * H, ("d",): at - 6 * H,
        ("lo", "ly"): at - 2.5 * H,  # the first list that no longer showed the partner
        ("open", "shut"): datetime.max,  # not ended while a number of it is listed
        ("iz", "iz-2"): at + 6.5 * H, ("gone",): at + 55 * H}  # flown; not known, and in no record


# --- one night's records ---------------------------------------------------------------------------

def test_a_night_knows_only_what_the_list_had_shown(israeli_machine):
    night = date(2026, 11, 10)
    known = [flown("a", T(10, 1), 60.0, shown=T(10, 1, 29)), flown("b", T(10, 0), shown=T(10, 1, 30)),
             flown("c", T(9, 5), 60.0, direction="A"),
             flown("d", T(8, 1, 30), airline="W6", flight_no="9"),  # 48 hours before 01:30 to the second: closed
             flown("e", T(8, 1, 31), 60.0, airline="W6", flight_no="9"),  # a minute after it: not
             flown("k", T(7, 5), 60.0, shown=T(10, 1, 31))]  # closed, and not shown DEPARTED yet: in no record
    minute_late = flown("f", T(10, 1, 5), 60.0, shown=T(10, 1, 31))
    later = [minute_late, *(flown(f"z{d}", T(d, 12), 60.0) for d in range(11, 16)),
             not_flown("g", T(7, 7), "canceled"), not_flown("h", T(7, 8), "vanished")]
    ours, blended = rebuilt(night, *known)
    assert ours.numbers == {"delays": {LY1: Count(1, 2), ("LY", "1", "A"): Count(1, 1), ("W6", "9", "D"): Count(1, 2)}}
    assert ours.airlines == {"delays": {("LY", "D"): Count(1, 2), ("LY", "A"): Count(1, 1), ("W6", "D"): Count(1, 2)}}
    assert ours.closed_until == T(8, 1, 30)
    # the airport's share waits its 48 hours: d alone
    assert {d: (r.cancelled, r.flights) for d, r in ours.airport.delay.items()} == {"D": (0, 1), "A": (0, 0)}
    assert ours.airport is blended.airport
    assert {a: (t.delayed, t.flew) for a, t in blended.airlines.items()} == {"LY": (2, 3), "W6": (1, 2)}  # both ways
    # what the list showed from 01:31 on changes nothing of that night, nor does a flight that never flew
    assert rebuilt(night, *known, *later) == (ours, blended)
    # and the night after knows both that showed at 01:31, f and k
    after, _ = rebuilt(date(2026, 11, 11), *known, minute_late)
    assert after.numbers["delays"][LY1] == Count(3, 4)
    assert (after.airport.delay["D"].cancelled, after.airport.delay["D"].flights) == (2, 3)  # d, e and k
    # there is nothing in them to work out a chance of cancelling from
    assert blend.cancel_chance(blend.EMPTY, blend.EMPTY, blended.airport, 24) is None


def test_a_night_counts_the_cancellations_the_list_had_shown(israeli_machine):
    """The blend's records: every flight whose ending was shown by 01:30 on the 10th. The model's, the airport's share
    and the time-left rows: of those, the ones closed by then."""
    night, shown = date(2026, 11, 10), T(10, 1, 30)
    early, late = T(8, 1, 30), T(8, 1, 31)  # 48 hours before 01:30 to the second, and a minute after it
    known = [
        flown("a", T(7, 5)), flown("b", T(9, 5)),  # flew: closed, and not
        listed("c", early, (-20, "CANCELED")), listed("d", late, (-20, "CANCELED"), direction="A"),
        listed("e", T(7, 9), (-80, "CANCELED"), ahead=80, airline="W6", flight_no="2"),  # so when first listed: no row
        listed("f", T(12, 5), (-51.5, "CANCELED")),  # two days ahead, first shown on the list of 01:30 itself
        not_flown("g", T(7, 7), "vanished")]  # closed, its result not known: in neither
    later = [
        listed("h", T(12, 6), (-52.5 + 1 / 60, "CANCELED")),  # first shown at 01:31
        listed("i", T(7, 11), ((shown + MINUTE - T(7, 11)) / H, "CANCELED"), left=72),  # closed, and shown at 01:31
        *(listed(f"z{d}", T(d, 12), (-2, "CANCELED")) for d in range(11, 16))]
    ours, blended = rebuilt(night, *known, half="cancellations")
    assert cancelled_of(blended) == {LY1: (2, 4), ("LY", "1", "A"): (1, 1), ("W6", "2", "D"): (1, 1),
                                     "LY": (3, 5), "W6": (1, 1)}
    assert cancelled_of(ours) == {LY1: Count(1, 2), ("W6", "2", "D"): Count(1, 1), ("LY", ""): Count(1, 2),
                                  ("W6", ""): Count(1, 1)}  # a and c; e
    assert ours.closed_until == early and ours.airport is blended.airport
    assert rate_of(ours.airport.total) == (2, 3)  # a, c and e
    # a was first listed 10 hours before its time, and c marked cancelled 20 hours before
    assert {h: rate_of(r) for h, r in ours.airport.rows.items()} == {
        70: (1, 1), 48: (1, 1), 24: (1, 1), 12: (0, 0), 6: (0, 1), 3: (0, 1)}
    # what the list showed from 01:31 on changes nothing of that night
    assert rebuilt(night, *known, *later, half="cancellations") == (ours, blended)
    # and the night after knows it: h and i, and d is closed
    after, blend_after = rebuilt(date(2026, 11, 11), *known, *later, half="cancellations")
    assert cancelled_of(blend_after)[LY1] == (4, 6) and cancelled_of(after)[LY1] == Count(2, 3)
    assert rate_of(after.airport.total) == (4, 5) and rate_of(after.airport.rows[24]) == (3, 3)
    # there is nothing in them to work out a chance of a delay from
    assert blend.delay_chance(blend.EMPTY, blend.EMPTY, blended.airport, "D") is None


@pytest.mark.parametrize("kind", KINDS)
def test_a_flights_own_cancellation_is_in_no_record_it_is_scored_from(israeli_machine, kind):
    own, others = KINDS[kind], [flown("x", T(9, 5)), listed("y", T(9, 7), (-30, "CANCELED"), airline="W6"),
                                listed("z", T(15, 7), (-60, "CANCELED"), airline="W6"),
                                flown("w", T(14, 9), ahead=72, flight_no="5")]  # w is scored from that night too
    night = date(2026, 11, 13)
    table, obs, snaps = archive(*own, *others)
    in_row, = [c for c in counting.cells(counting.flights(table, LAST),
                                         counting.passings(counting.stretches(table, obs), counting.holes(snaps)))
               if c.h == 24 and c.flight.key[2] == T(14, 5)]
    assert (weather.night_of(in_row.t), in_row.k) == (night, 1)  # it is scored from that night, as cancelled
    listed_by_then = min(o["observed_at"] for o in obs if o["status"] == "CANCELED" and o["flight_id"] in
                         in_row.flight.numbers)
    assert listed_by_then < datetime.combine(night, weather.BOARD)
    # that night's records are what they would be without the flight
    assert rebuilt(night, *own, *others, half="cancellations") == rebuilt(night, *others, half="cancellations")
    with_it, without = (learn.learn("cancellations", *archive(*cases)) for cases in ([*own, *others], others))
    assert with_it.flights == without.flights + 1
    # the night after, it had been cancelled for good: the blend counts it, and the model once it is closed
    ours, blended = rebuilt(date(2026, 11, 14), *own, *others, half="cancellations")
    number_ = ("LY", own[0][0]["flight_no"], "D")
    assert blended.numbers[number_].cancelled == 1 and cancelled_of(ours).get(number_, Count(0, 0)).k == 0
    ours, _ = rebuilt(date(2026, 11, 17), *own, *others, half="cancellations")
    assert cancelled_of(ours)[number_] == (Count(1, 2) if number_ == LY1 else Count(1, 1))


def test_no_cancelled_flight_of_a_larger_model_is_in_the_records_it_is_scored_from(model):  # noqa: F811
    """On the counting's hand-built model: each cancelled flight of its 24-hour row, taken out of the model, leaves the
    records of its night as they were."""
    table, obs, snaps = model
    last = counting.last_sighting(snaps)

    def night_records(night: date, without: tuple[str, ...]) -> tuple[pooled.Records, blend.Records]:
        rows = [r for r in table if r["flight_id"] not in without]
        flights_ = counting.flights(rows, last)
        return stood("cancellations", night, rows, obs, snaps, flights_, ended_at(rows, obs, snaps, flights_))

    row = [c for c in counting.cells(counting.flights(table, last), counting.passings(counting.stretches(table, obs),
                                                                                       counting.holes(snaps)))
           if c.h == 24 and c.k]
    assert len(row) == 8
    for c in row:
        assert night_records(weather.night_of(c.t), c.flight.numbers) == night_records(weather.night_of(c.t), ())


def test_a_night_after_every_flight_has_the_models_own_records(model):  # noqa: F811
    """On the counting's hand-built model of 650 flights, with one number in seven an hour late: once all have flown
    and closed, what the night's own build and the blend read, count for count."""
    table, obs, snaps = model
    table = [r | {"est_minus_sched_min": 60.0} if i % 7 == 0 else r for i, r in enumerate(table)]
    at = datetime(2026, 11, 10, 1, 30)
    snaps = [*snaps, *board(at)]
    flights_ = counting.flights(table, at)
    theirs_blend = blend.records(table, obs, snaps)
    theirs = pooled.records(table, flights_, theirs_blend, at)
    ended = ended_at(table, obs, snaps, flights_)
    ours, ours_blend = stood("delays", at.date(), table, obs, snaps, flights_, ended)
    assert ours.numbers["delays"] == {key: c for key, c in theirs.numbers["delays"].items() if c.n}
    assert ours.airlines["delays"] == theirs.airlines["delays"]
    assert ours.airport.delay == ours_blend.airport.delay == theirs.airport.delay
    assert ours.closed_until == theirs.closed_until
    for own, full in ((ours_blend.numbers, theirs_blend.numbers), (ours_blend.airlines, theirs_blend.airlines)):
        assert {name: (t.delayed, t.flew) for name, t in own.items()} == {
            name: (t.delayed, t.flew) for name, t in full.items() if t.flew}
    assert sum(c.k for c in ours.airlines["delays"].values()) > 50
    # and the cancellation half's, the total and the time-left rows with them
    ours, ours_blend = stood("cancellations", at.date(), table, obs, snaps, flights_, ended)
    assert ours.numbers["cancellations"] == theirs.numbers["cancellations"]
    assert ours.airlines["cancellations"] == theirs.airlines["cancellations"]
    assert (ours.airport.total, ours.airport.rows) == (theirs.airport.total, theirs.airport.rows)
    assert ours.airport is ours_blend.airport and ours.closed_until == theirs.closed_until
    for own, full in ((ours_blend.numbers, theirs_blend.numbers), (ours_blend.airlines, theirs_blend.airlines)):
        assert {name: (t.cancelled, t.flights) for name, t in own.items()} == {
            name: (t.cancelled, t.flights) for name, t in full.items() if t.flights}
    assert rate_of(ours.airport.total)[0] == 14 and rate_of(ours.airport.rows[24])[0] == 10


# --- against a model built from the archive as it stood ----------------------------------------------

Shown = tuple[datetime, dict | None]  # from this list on, what the list shows for a number; None: it is not on it


def number_on(airline: str, flight_no: str, sched: datetime, *changes: Shown, first: datetime = T(1, 0) - 24 * H,
              **kw) -> tuple[str, str, datetime, dict, list[Shown]]:
    """A number listed ON TIME from `first`, with the changes given, until 24 hours after its time or, when the last
    change takes it off the list, until then."""
    off = [] if changes and changes[-1][1] is None else [(sched + 24 * H, None)]
    return airline, flight_no, sched, kw, [(first, {}), *changes, *off]


CANCELED, DEPARTED, ON_TIME = {"status": "CANCELED"}, {"status": "DEPARTED"}, {"status": "ON TIME"}
# The lists are from half past every hour, from 31 October 00:30 to 6 November 00:30.
SIX_DAYS = [
    number_on("LY", "1", T(1, 6), (T(1, 6, 30), DEPARTED), est_local="2026-11-01T09:15:00"),  # 75 minutes late
    number_on("LY", "1", T(3, 6), (T(3, 6, 30), DEPARTED)),
    number_on("LO", "155", T(1, 8), (T(1, 8, 30), DEPARTED)),  # one flight with LY 9255
    number_on("LY", "9255", T(1, 8), (T(1, 9, 30), DEPARTED)),
    number_on("LY", "2", T(1, 10), (T(1, 0, 30), CANCELED)),
    number_on("IZ", "3", T(1, 12), (T(1, 12, 30), {"status": "LANDED"}), direction="A"),
    number_on("IZ", "3", T(2, 1), (T(1, 22, 30), CANCELED)),
    number_on("LY", "2", T(3, 15), (T(3, 9, 30), CANCELED)),
    number_on("W6", "4", T(5, 10), (T(3, 20, 30), CANCELED)),
    number_on("W6", "5", T(5, 11), (T(4, 5, 30), CANCELED)),
    number_on("LY", "6", T(4, 1), (T(4, 1, 30), DEPARTED)),
    number_on("LY", "7", T(4, 1, 10), (T(4, 2, 30), DEPARTED), est_local="2026-11-04T04:20:00"),
    number_on("W6", "8", T(1, 14), (T(1, 9, 30), None)),  # it left the list with no final word
    # a partner listed until the 4th at 19:30; one number put back on the 3rd and cancelled again on the 4th
    number_on("LY", "9355", T(5, 14), (T(3, 12, 30), CANCELED)),
    number_on("LO", "255", T(5, 14), (T(4, 20, 30), None)),
    # a partner last listed on the 4th at 01:30: the list of a night that still shows it has not shown the flight's end
    number_on("LY", "9555", T(5, 19), (T(3, 12, 30), CANCELED)),
    number_on("LO", "455", T(5, 19), (T(4, 2, 30), None)),
    number_on("LY", "10", T(5, 16), (T(3, 5, 30), CANCELED), (T(3, 18, 30), ON_TIME), (T(4, 12, 30), CANCELED)),
    # The frozen record's three stated kinds (tests/test_record_cut.py, ACCEPTED), each seen from the 4th at 01:30.
    # Kind 1, a number that left the list and came back: LO 355, LY 9455's partner, is off it from 22:30 to 04:30.
    number_on("LY", "9455", T(5, 18), (T(3, 12, 30), CANCELED)),
    number_on("LO", "355", T(5, 18), (T(3, 22, 30), None), (T(4, 4, 30), ON_TIME), (T(4, 20, 30), None)),
    # Kind 2, a key of the same number linked as a retime: LY 500 of 10:00 leaves the list as LY 500 of 00:15 joins it,
    # and comes back on the 4th at 02:30.
    number_on("LY", "500", T(2, 10), (T(1, 9, 30), None), (T(4, 2, 30), ON_TIME), (T(4, 5, 30), None)),
    number_on("LY", "500", T(2, 0, 15), (T(2, 0, 30), DEPARTED), first=T(1, 9, 30)),
    # Kind 3, C1's inputs read at the end: LY 9614 moves to other desks than EY 607's on the 4th at 06:30.
    number_on("EY", "607", T(5, 12), (T(3, 10, 30), CANCELED)),
    number_on("LY", "9614", T(5, 12), (T(3, 10, 30), CANCELED), (T(4, 6, 30), {"counters": "30-35"})),
    # And the design's own ("As it stood then"), a late change of result: both cancelled on the 3rd and put back on the
    # 4th at 08:30, W6 11 to be cancelled again and W6 12 to depart.
    number_on("W6", "11", T(5, 20), (T(3, 14, 30), CANCELED), (T(4, 8, 30), ON_TIME), (T(4, 18, 30), CANCELED)),
    number_on("W6", "12", T(5, 21), (T(3, 14, 30), CANCELED), (T(4, 8, 30), ON_TIME), (T(5, 21, 30), DEPARTED))]


def on_the_list(at: datetime) -> list[dict]:
    """The board of the list from `at`: each number's changes up to then, one laid over the other."""
    rows = []
    for airline, flight_no, sched, kw, changes in SIX_DAYS:
        so_far = [change for since, change in changes if since <= at]
        if so_far and so_far[-1] is not None:
            state = {name: value for change in so_far if change for name, value in change.items()}
            rows.append(listing(airline, flight_no, sched, **kw | state))
    return rows


@pytest.fixture(scope="module")
def six_days(tmp_path_factory):
    """The model of the whole small archive, and a function that gives the one of the archive cut at a moment."""
    root = tmp_path_factory.mktemp("six-days")
    archive_ = Archive(root)
    for hour in range(6 * 24 + 1):
        at = T(1, 0, 30) - 24 * H + hour * H
        archive_.store(at, on_the_list(at))

    def built(raw: Path, receipts: Path, out: Path):
        model_build.build(raw, out, receipts)
        return load(out)

    def cut(moment: datetime):
        dest = tmp_path_factory.mktemp(f"cut-{moment:%d%H%M}")
        return built(*cut_archive(archive_.raw, archive_.receipts, moment, dest), dest / "model")
    return built(archive_.raw, archive_.receipts, root / "model"), cut


def laid_out(half: str, ours: pooled.Records, blended: blend.Records) -> dict:
    """The half's side of a night's records, by name; one with no flight is left out."""
    def k_n(t: blend.Tally) -> tuple[int, int]:
        return (t.delayed, t.flew) if half == "delays" else (t.cancelled, t.flights)

    airport = ours.airport.delay if half == "delays" else ours.airport.rows | {"total": ours.airport.total}
    assert ours.airport is blended.airport
    return ({("model", name): (c.k, c.n) for name, c in (ours.numbers[half] | ours.airlines[half]).items() if c.n}
            | {("blend", name): k_n(t) for name, t in (blended.numbers | blended.airlines).items() if k_n(t)[1]}
            | {("airport", name): rate for name, rate in airport.items()} | {"closed until": ours.closed_until})


NO_9455, NO_355 = ("LY", "9455", "D"), ("LO", "355", "D")
W6_11, W6_12 = ("W6", "11", "D"), ("W6", "12", "D")
# (the rebuilt night's, the cut's) for each name that differs, k and n of it: the cancellation half's on the 4th
STATED = {
    # kind 1: on the cut LO 355 had left the list, so the flight had ended; the whole list knows that it came back
    ("blend", NO_9455): (ABSENT, (1, 1)), ("blend", NO_355): (ABSENT, (1, 1)),
    ("blend", "LO"): ((0, 1), (1, 2)),  # LO 155 and LY 9255, and on the cut LO 355 and LY 9455
    # kind 2: linked, LY 500 was listed 48 hours before its time, which was then 10:00
    ("airport", 48): ((1, 1), (1, 2)),
    # kind 3: on the cut LY 9614 is one flight with EY 607, under EY; at the end it is a flight of its own, under LY
    ("blend", "LY"): ((3, 7), (2, 6)),
    # a late change of result: the cut has both as cancelled
    ("blend", W6_11): (ABSENT, (1, 1)), ("blend", W6_12): (ABSENT, (1, 1)), ("blend", "W6"): ((1, 1), (3, 3))}


@pytest.mark.parametrize("half", ["cancellations", "delays"])
@pytest.mark.parametrize("day", [1, 2, 3, 4, 5])
def test_as_it_stood_on_a_cut_model(israeli_machine, six_days, day, half):
    """A night's rebuilt records are those of a model built from the archive cut at its 01:30, but for the cases the
    frozen record and the design already state: all of them on the night of the 4th, for cancellations."""
    (table, obs, snaps), cut = six_days
    night, at = date(2026, 11, day), T(day, 1, 30)
    flights_ = counting.flights(table, counting.last_sighting(snaps))
    found = laid_out(half, *stood(half, night, table, obs, snaps, flights_, ended_at(table, obs, snaps, flights_)))
    then, then_obs, then_snaps = cut(at)
    assert counting.last_sighting(then_snaps) == at
    blended = blend.records(then, then_obs, then_snaps)
    expected = laid_out(half, pooled.records(then, counting.flights(then, at), blended, at), blended)
    differ = {name: tuple(rate_of(r) if hasattr(r, "flights") else r for r in pair)
              for name, pair in differences(found, expected).items()}
    assert differ == (STATED if (day, half) == (4, "cancellations") else {})
    if day == 4:  # and there was something to compare
        assert rate_of(found["airport", "total" if half == "cancellations" else "D"]) == (
            (2, 6) if half == "cancellations" else (1, 3))


# --- the night a flight is read from ---------------------------------------------------------------

@pytest.mark.parametrize("minute, knows", [(4, False), (5, True)])
def test_a_flight_reads_the_night_that_scoring_would(israeli_machine, minute, knows):
    """LY 1 flew five times on time, and an hour late on the 10th at 12:00. A flight whose 24-hour point is 02:04 on
    the 11th reads the night of the 10th, which had not seen that; at 02:05, the night of the 11th, which had."""
    found = learn.learn("delays", *archive(*daily("LY", "1", 5, 0, days=5), flown("late", T(10, 12), 60.0),
                                           flown("scored", T(12, 2, minute), ahead=72)))
    airline = 1 / (6 + 100)  # 1 of 6, pulled towards the closed departures' 0 of 5
    assert found.scores[Weights(100, 20)] == (approx(((1 + 20 * airline) / (6 + 20)) ** 2) if knows else 0.0)
    assert (found.flights, found.nights) == (1, 1)


# --- the ladder ------------------------------------------------------------------------------------

def two_airlines() -> list[Case]:
    """LY's departures were late 10 times in 20, IZ's never in 20: the airlines differ. LY 1 and LY 2 did not differ
    by more than luck, and the two scored flights of theirs go the other way. Scored: a and c on the night of the
    13th, b and d on that of the 14th, IZ 2 with no record of its own. Beside them, flights that are not scored."""
    return [*daily("LY", "1", 5, 6), *daily("LY", "2", 6, 4), *daily("IZ", "1", 7, 0), *daily("IZ", "1", 8, 0),
            *daily("LY", "3", 9, 0, direction="A"),
            flown("a", T(14, 5), 0.0, ahead=72), flown("c", T(14, 7), 0.0, ahead=72, airline="IZ"),
            flown("b", T(15, 6), 60.0, ahead=72, flight_no="2"),
            flown("d", T(15, 7), 0.0, ahead=72, airline="IZ", flight_no="2"),
            not_flown("cancelled", T(16, 5), "canceled"), not_flown("left", T(16, 6), "vanished"),
            flown("short", T(16, 7), 60.0, ahead=20),  # first listed 20 hours ahead: not in the row
            flown("open", T(18, 5), 60.0, ahead=72)]  # flew, and is not closed yet


# All departures: 10 late of 40. The model's airlines at A = 5, departures alone; the blend's at 100, both ways, so
# LY's 10 of 30; and b, the one late, is 1 where the others are 0.
LY_5, IZ_5 = (10 + 5 * 0.25) / (20 + 5), (0 + 5 * 0.25) / (20 + 5)
LY_100, IZ_100 = (10 + 100 * 0.25) / (30 + 100), (0 + 100 * 0.25) / (20 + 100)
OURS = (((6 + 500 * LY_5) / 510) ** 2 + ((4 + 500 * LY_5) / 510 - 1) ** 2
        + ((0 + 500 * IZ_5) / 520) ** 2 + IZ_5 ** 2) / 4
BLENDS = (((6 + 14 * LY_100) / 24) ** 2 + ((4 + 14 * LY_100) / 24 - 1) ** 2
          + ((0 + 14 * IZ_100) / 34) ** 2 + IZ_100 ** 2) / 4


def test_the_ladder_picks_the_lowest_score(israeli_machine):
    found = learn.learn("delays", *archive(*two_airlines()))
    assert found.weights == Weights(airline=5, number=500)
    assert found.score == approx(OURS) and found.blend_score == approx(BLENDS)
    assert (found.flights, found.nights) == (4, 2)
    assert list(found.scores) == [Weights(a, n) for a in LADDER for n in LADDER] and len(found.scores) == 49
    assert found.score == found.scores[found.weights] == min(found.scores.values())
    # another pair by hand: 100 and 5
    ly, iz = (10 + 25) / 120, 25 / 120
    assert found.scores[Weights(100, 5)] == approx(
        (((6 + 5 * ly) / 15) ** 2 + ((4 + 5 * ly) / 15 - 1) ** 2 + (5 * iz / 25) ** 2 + iz ** 2) / 4)


def test_a_flight_with_no_chance_is_left_out_of_every_score():
    """By the nights of the 2nd and the 4th no arrival had closed, so IZ's two have no chance; LY's departure on the
    4th has one."""
    cases = [*daily("LY", "1", 5, 6), flown("a", T(14, 5), 60.0, ahead=72), flown("b", T(5, 3), 60.0, ahead=26)]
    arrivals = [flown(fid, at, 60.0, ahead=26, airline="IZ", direction="A") for fid, at in (("c", T(3, 4)),
                                                                                            ("d", T(5, 4)))]
    found = learn.learn("delays", *archive(*cases, *arrivals))
    assert (found.flights, found.nights) == (2, 2)
    assert found == learn.learn("delays", *archive(*cases))


def test_a_flight_is_scored_by_its_lead_number():
    """LO 155 and LY 9255 are one flight, LO 155's (155 before 9255), though LY 9255's flight_id sorts first."""
    found = learn.learn("delays", *archive(*daily("LO", "155", 5, 5), *daily("LY", "9255", 7, 0),
                                           flown("a", T(14, 5), 60.0, ahead=72, flight_no="9255"),
                                           flown("b", T(14, 5), 60.0, ahead=72, airline="LO", flight_no="155")))
    lo = (5 + 100 * 5 / 20) / (10 + 100)  # LO's 5 of 10, pulled towards all departures' 5 of 20
    assert found.flights == 1 and found.scores[Weights(100, 20)] == approx((1 - (5 + 20 * lo) / (10 + 20)) ** 2)


def test_a_flight_whose_point_fell_in_a_hole_in_the_lists_is_not_scored():
    table, obs, _ = archive(*daily("LY", "1", 5, 6), flown("a", T(14, 5), ahead=72), flown("b", T(15, 6), ahead=72))
    hole = board((T(1, 0), T(13, 0)), (T(13, 10), LAST))  # nothing was fetched for ten hours around a's point
    assert learn.learn("delays", table, obs, board(LAST)).flights == 2
    found = learn.learn("delays", table, obs, hole)
    assert (found.flights, found.nights) == (1, 1)


def test_a_tie_takes_the_larger_airline_weight_then_the_larger_number_weight():
    # nothing was ever late: every chance is 0, and right
    clean = learn.learn("delays", *archive(*daily("LY", "1", 5, 0), flown("a", T(14, 5), ahead=72)))
    assert set(clean.scores.values()) == {0.0} and clean.weights == Weights(500, 500)
    # LY is the whole airport, 3 of 10, and the scored numbers have no record: every pair gives 0.3, in exact numbers
    even = learn.learn("delays", *archive(*daily("LY", "1", 5, 3), flown("a", T(14, 5), 60.0, ahead=72, flight_no="7"),
                                          flown("b", T(14, 6), ahead=72, flight_no="8")))
    assert even.score == approx((0.7 ** 2 + 0.3 ** 2) / 2)
    assert even.weights == Weights(500, 500) and not even.ahead  # the blend gives 0.3 too
    # two airlines and no record: the airline's weight decides, and every number's weight ties
    first = learn.learn("delays", *archive(*daily("LY", "1", 5, 10), *daily("IZ", "1", 7, 0),
                                           flown("a", T(14, 5), 60.0, ahead=72, flight_no="7"),
                                           flown("b", T(14, 7), ahead=72, airline="IZ", flight_no="7")))
    assert first.weights == Weights(5, 500)
    # one airline, 5 of 10, and two numbers that do differ: the number's weight decides, and every airline's ties
    second = learn.learn("delays", *archive(*daily("LY", "1", 5, 10), *daily("LY", "2", 7, 0),
                                            flown("a", T(14, 5), 60.0, ahead=72),
                                            flown("b", T(14, 7), ahead=72, flight_no="2")))
    assert second.weights == Weights(500, 5)


# LY, IZ, W6, LO and LH flew once a day from 1 to 10 November, W6 as an arrival. For each: at what hour, on how many of
# its days it was cancelled when first listed, and on how many of the next 5 hours before its time. All were first
# listed 10 hours before, so none has a 24-hour point, and the 6-hour row holds all but those cancelled when first
# listed. Of 50 flights 20 were cancelled: 0.4. In the 6-hour row 10 of 40, from five airlines and seven days: 0.25.
# It is the only row that clears the floor, so every chance is multiplied by 0.25 / 0.4.
FIVE = {"LY": (5, 5, 3), "IZ": (7, 4, 2), "W6": (9, 1, 2), "LO": (11, 0, 2), "LH": (13, 0, 1)}
CURVE = 0.25 / 0.4


def five_airlines() -> list[Case]:
    cases = []
    for airline, (hour, unseen, in_row) in FIVE.items():
        for d in range(1, 11):
            fid, at = f"{airline}-{d}", T(d, hour)
            kw = {"airline": airline, "direction": "A" if airline == "W6" else "D"}
            if d <= unseen:
                cases.append(listed(fid, at, ahead=10, **kw))
                cases[-1][1][0]["status"] = "CANCELED"
            elif d <= unseen + in_row:
                cases.append(listed(fid, at, (-5, "CANCELED"), ahead=10, **kw))
            else:
                cases.append(flown(fid, at, **kw))
    return cases


def scored_cancellations() -> list[Case]:
    """Scored from the night of the 13th: a, LY 1's, cancelled that evening; b, of LH, and c, a departure of W6's,
    which both flew. From the night of the 14th, whose blend knows a's ending while its model waits: d, LY 1's,
    cancelled; and e, IZ 1's, which flew. Beside them, flights that are not scored."""
    return [listed("a", T(14, 5), (-10, "CANCELED")), flown("b", T(14, 13), 90.0, ahead=72, airline="LH"),
            flown("c", T(14, 9), ahead=72, airline="W6", flight_no="2"),
            listed("d", T(15, 5), (-1, "CANCELED")), flown("e", T(15, 7), ahead=72, airline="IZ"),
            listed("early", T(15, 6), (-30, "CANCELED"), flight_no="3"),  # cancelled before its 24-hour point
            not_flown("left", T(15, 8), "vanished"), listed("open", T(18, 5), (-10, "CANCELED"), flight_no="3")]


def test_the_ladder_of_the_cancellations(israeli_machine):
    def chance(number_: tuple[int, int], airline: tuple[int, int], a: int, n: int) -> float:
        k, flights = airline
        own = (k + a * 0.4) / (flights + a)
        return (number_[0] + n * own) / (number_[1] + n) * CURVE

    def error(*chances: float) -> float:  # a, b, c, d and e; a and d were cancelled
        return sum((x - y) ** 2 for x, y in zip(chances, (1, 0, 0, 1, 0))) / 5

    ly, iz, w6, lh = (8, 10), (6, 10), (3, 10), (1, 10)
    found = learn.learn("cancellations", *archive(*five_airlines(), *scored_cancellations()))
    assert (found.flights, found.nights) == (5, 2)
    assert found.scores == {Weights(a, n): approx(error(
        chance(ly, ly, a, n), chance(lh, lh, a, n), chance((0, 0), w6, a, n), chance(ly, ly, a, n),
        chance(iz, iz, a, n))) for a in LADDER for n in LADDER}
    assert found.weights == Weights(5, 5) and found.score == min(found.scores.values())
    # the blend, at 100 and 14: on the second night a is in LY 1's record and in LY's; "early" is in LY's alone
    assert found.blend_score == approx(error(
        chance(ly, ly, 100, 14), chance(lh, lh, 100, 14), chance((0, 0), w6, 100, 14),
        chance((9, 11), (10, 12), 100, 14), chance(iz, iz, 100, 14)))


def test_a_chance_of_cancelling_is_read_at_the_24_hour_row(israeli_machine):
    """Four flights a day of each of five airlines, on five days: two flew, one was cancelled 30 hours before its time
    and one 15 hours before. So 50 of 100 were cancelled; in the rows of 70 and 48 hours too; in that of 24 hours 25
    of 75; and none in the rows after. None of them is scored: by their nights no cancelled flight had closed yet, the
    fifth day's being due before 02:05. The one that is, of LY's, whose 10 of 20 are the airport's own share, has a
    chance of 0.5 x (25 / 75) / 0.5 at every pair, and by the blend."""
    cases = []
    for d in range(1, 6):
        for i, airline in enumerate(FIVE):
            for n, changes in enumerate(((), (), ((-30, "CANCELED"),), ((-15, "CANCELED"),))):
                fid, at = f"{airline}{n}-{d}", T(d, 5 if d < 5 else 0, 3 * (4 * i + n))
                kw = {"airline": airline, "flight_no": str(n)}
                cases.append(listed(fid, at, *changes, **kw) if changes else flown(fid, at, ahead=72, **kw))
    found = learn.learn("cancellations", *archive(*cases, flown("scored", T(9, 5), ahead=72, flight_no="9")))
    assert (found.flights, found.nights) == (1, 1)
    assert found.scores == dict.fromkeys(found.scores, approx(1 / 9)) and found.blend_score == approx(1 / 9)


def test_a_night_with_no_cancelled_flight_scores_nothing():
    """No chance of cancelling before the airport had a closed cancelled flight: its night's flights are in no score,
    the blend's included."""
    cases = [*five_airlines(), *scored_cancellations()]
    first = listed("first", T(2, 20), (-30, "CANCELED"), (-26, "ON TIME"), (-3, "CANCELED"), ahead=40, flight_no="9")
    assert learn.learn("cancellations", *archive(*cases, first)).flights == 5
    with pytest.raises(ValueError, match="no flight to score"):
        learn.learn("cancellations", *archive(*(c for c in cases if c[0]["outcome"] != "canceled")))


@pytest.mark.parametrize("use", [
    lambda cases: learn.learn("both", *archive(*cases)),
    lambda cases: rebuilt(date(2026, 11, 13), *cases, half="both")])
def test_a_half_that_is_neither_is_refused(use):
    with pytest.raises(ValueError, match="no half named 'both'"):
        use(five_airlines())


def test_the_rows_are_worked_out_once(monkeypatch):
    calls, cells = [], learn._cells
    monkeypatch.setattr(learn, "_cells", lambda *args: calls.append(1) or cells(*args))
    assert learn.learn("cancellations", *archive(*five_airlines(), *scored_cancellations())).nights == 2
    assert calls == [1]


def test_a_flights_facts_are_worked_out_once_and_a_nights_records_once(monkeypatch):
    """The real record has over 12,000 flights and about 44 nights, and there are 49 pairs."""
    cases = [*two_airlines(), flown("e", T(14, 11), ahead=72, flight_no="1")]
    late, nights = [], []
    one_flight, one_night = blend.delayed, learn._night
    monkeypatch.setattr(blend, "delayed", lambda f, by_id: late.append(f.key) or one_flight(f, by_id))
    monkeypatch.setattr(learn, "_night", lambda half, night, facts: nights.append(night) or one_night(half, night,
                                                                                                      facts))
    learn.learn("delays", *archive(*cases))
    assert len(late) == len(set(late)) == len(cases) - 2  # each flight that flew
    assert nights == [date(2026, 11, 13), date(2026, 11, 14)]


# --- what is said ----------------------------------------------------------------------------------

def learned(airline: int, number_: int, score: float, blend_score: float) -> Learned:
    w = Weights(airline, number_)
    return Learned(w, score, blend_score, 4321, 44, {w: score})


@pytest.mark.parametrize("found, at_an_end, ahead", [
    (learned(50, 20, 0.0712, 0.0713), False, True), (learned(5, 20, 0.0712, 0.0713), True, True),
    (learned(50, 500, 0.0714, 0.0713), True, False), (learned(500, 20, 0.0713, 0.0713), True, False),  # level: behind
    (learned(50, 5, 0.0712, 0.0713), True, True), (learned(10, 200, 0.0714, 0.0713), False, False)])
def test_an_end_of_the_ladder_and_a_pair_behind_the_blend_are_said(found, at_an_end, ahead):
    assert (found.at_an_end, found.ahead) == (at_an_end, ahead)
    said = learn.text("delays", found, LAST, Path("x.json")).splitlines()
    assert f"Won by a weight at an end of the ladder, 5 or 500: {'yes' if at_an_end else 'no'}." in said
    assert f"The pair is ahead of the blend: {'yes' if ahead else 'no'}." in said


TEXT = """\
Learning the weights for delays, on the lists up to 2026-11-20 00:00 UTC.
Flights scored: 4, from the records of 2 nights.
The pair that wins: 5 for the airline, 500 for the flight number.
Its score: {ours:.6f}. The blend's: {blends:.6f}. Lower is better.
Won by a weight at an end of the ladder, 5 or 500: yes.
The pair is ahead of the blend: yes.
Every pair's score is in {path}
"""


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """Runs the command on a model of the cases given: its exit code, what it printed and the folder it writes to."""
    folder, out = tmp_path / "model", tmp_path / "learn"
    folder.mkdir()
    (folder / "flights.parquet").write_bytes(b"")  # load is replaced: the folder only has to hold a model

    def _run(*cases: Case, half: str = "delays", last: datetime = LAST):
        monkeypatch.setattr(learn, "load", lambda model_dir: archive(*cases, last=last))
        code = learn.main(["--model", str(folder), "--half", half, "--out", str(out)])
        return code, capsys.readouterr(), out
    return _run


def test_the_command_prints_its_lines_and_writes_every_score(israeli_machine, run):
    code, said, out = run(*two_airlines())
    path = out / "delays" / "20261120T000000Z.json"  # by the last sighting: every fetched model's folder is `model`
    assert (code, said.err) == (0, "")
    assert OURS < BLENDS and said.out == TEXT.format(ours=OURS, blends=BLENDS, path=path)
    written = json.loads(path.read_text(encoding="utf-8"))
    scores = written.pop("scores")
    assert written == {"half": "delays", "weights": {"airline": 5, "number": 500}, "score": approx(OURS),
                       "blend_score": approx(BLENDS), "flights": 4, "nights": 2, "at_an_end": True, "ahead": True}
    assert len(scores) == 49 and scores[0].keys() == {"airline", "number", "score"}
    assert min(scores, key=lambda s: s["score"]) == {"airline": 5, "number": 500, "score": written["score"]}
    # a later model's scores stand beside these
    run(*two_airlines(), last=LAST + timedelta(hours=1, microseconds=5))
    assert sorted(p.name for p in path.parent.iterdir()) == ["20261120T000000Z.json", "20261120T010000Z.json"]


def test_no_flight_to_score_is_an_error_that_says_so(run):
    listed_late = daily("LY", "1", 5, 6)  # they flew, and none was on the list a day ahead
    no_chance = [flown("a", T(3, 5), ahead=72)]  # no departure had closed by its night
    for cases in ([], listed_late, no_chance):
        with pytest.raises(ValueError, match="no flight to score") as stop:
            learn.learn("delays", *archive(*cases))
        assert not any(c.isdigit() for c in str(stop.value))
        code, said, out = run(*cases)
        assert (code, said.out, said.err) == (2, "", f"{stop.value}\n") and not out.exists()


CANCELLATIONS_TEXT = """\
Learning the weights for cancellations.
The pair that wins: 5 for the airline, 5 for the flight number.
Won by a weight at an end of the ladder, its lowest or its highest: yes.
The pair is ahead of the blend: yes.
Every pair's score is in {path}
Tell the session the pair and the two answers, and nothing from that file.
"""


def figures_in(said: str, path: Path) -> set[str]:
    """Every number in what was printed, the path left out."""
    return set(re.findall(r"\d+(?:\.\d+)?", said.replace(str(path), "")))


def test_the_cancellation_learning_prints_no_score_and_no_count(israeli_machine, run):
    code, said, out = run(*five_airlines(), *scored_cancellations(), half="cancellations")
    path = out / "cancellations" / "20261120T000000Z.json"
    assert (code, said.err) == (0, "") and said.out == CANCELLATIONS_TEXT.format(path=path)
    assert figures_in(said.out, path) == {"5"}
    assert [p for p in out.rglob("*") if p.is_file()] == [path]
    run(*five_airlines(), *scored_cancellations())  # nobody sent to read the delays' scores comes upon these
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*")) == [
        "cancellations", "cancellations/20261120T000000Z.json", "delays", "delays/20261120T000000Z.json"]
    written = json.loads(path.read_text(encoding="utf-8"))
    assert (written["half"], written["weights"], written["flights"], written["nights"]) == (
        "cancellations", {"airline": 5, "number": 5}, 5, 2)
    assert len(written["scores"]) == 49 and written["score"] == min(s["score"] for s in written["scores"])
    assert written["ahead"] and written["score"] < written["blend_score"]


@pytest.mark.parametrize("found, at_an_end, ahead", [
    (learned(50, 20, 0.0712, 0.0713), "no", "yes"), (learned(500, 20, 0.0714, 0.0713), "yes", "no"),
    (learned(10, 5, 0.0713, 0.0713), "yes", "no")])
def test_the_cancellation_words_hold_the_pair_the_two_answers_and_the_path(found, at_an_end, ahead):
    path = Path("learn/cancellations/20261120T000000Z.json")
    said = learn.text("cancellations", found, LAST, path)
    assert figures_in(said, path) == {str(found.weights.airline), str(found.weights.number)}
    assert f"its lowest or its highest: {at_an_end}.\nThe pair is ahead of the blend: {ahead}.\n" in said


def test_a_cancellation_run_with_nothing_to_score_says_no_figure(run):
    code, said, out = run(*daily("LY", "1", 5, 0), half="cancellations")  # none was on the list a day ahead
    assert (code, said.out) == (2, "") and "no flight to score" in said.err
    assert not any(c.isdigit() for c in said.err) and not out.exists()


FAULT = ("The learning stopped on a fault, {kind} in {where}. Nothing was learned. Tell the session this line; the "
         "fault's own words are left out, since they can hold a count.\n")


@pytest.mark.parametrize("kind, where, break_it", [
    # the frozen counting's own error: "1 number the counting rule cannot place: a (LY 1) has no direction"
    ("ValueError", "flights", lambda cases, patch: cases[0][0].update(direction=None)),
    ("KeyError", "break_records", lambda cases, patch: patch(pooled, "raw", break_records)),
    ("OSError", "break_write", lambda cases, patch: patch(Path, "write_text", break_write))])
def test_a_fault_in_the_cancellation_half_gives_its_kind_and_its_place_alone(run, monkeypatch, kind, where, break_it):
    cases = [*five_airlines(), *scored_cancellations()]
    break_it(cases, monkeypatch.setattr)
    code, said, _ = run(*cases, half="cancellations")
    assert (code, said.out, said.err) == (1, "", FAULT.format(kind=kind, where=where))


def break_records(*args):
    raise KeyError("61 cancelled of 217")


def break_write(*args, **kw):
    raise OSError("61 cancelled of 217")


def test_a_fault_in_the_delay_half_is_shown_whole(run, monkeypatch):
    monkeypatch.setattr(pooled, "raw", break_records)
    with pytest.raises(KeyError, match="61 cancelled of 217"):
        run(*two_airlines())


def test_the_command_needs_a_model_and_a_folder_to_write_to(tmp_path, capsys):
    assert learn.main(["--model", str(tmp_path), "--half", "delays", "--out", str(tmp_path / "learn")]) == 2
    assert "no model" in capsys.readouterr().err
    for args in ("--half delays --out x", "--model x --out x", "--model x --half delays",
                 "--model x --half delay --out x"):
        with pytest.raises(SystemExit):
            learn.main(args.split())
