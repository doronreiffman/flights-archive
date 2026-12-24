"""The forecast model's formula (src/timeline/pooled.py; docs/forecast-model.md, "The formula" and "What is learned,
and when"): the records each half reads, the three steps, the time-left curve, the level, the weather numbers and the
chance. Made-up flights and records; expected values by hand. All times are naive UTC; the last sighting is LAST,
6 November 00:00, so a flight is closed when scheduled by 4 November 00:00."""
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from counting_helpers import T, board
from test_blend import AP, LAST, made, model, number, tally  # noqa: F401  (model is a fixture)
from timeline import blend, counting, rates
from timeline.pooled import (CAP, NONE_CANCELLED, Cancelled, Count, Figures, Past, Records, cancelled, chance, counts,
                             figures, pooled, raw, records)
from timeline.recipe import Weights

approx = pytest.approx
W = Weights(airline=100, number=14)
NONE = Count(0, 0)
LY1 = ("LY", "1", "D")
SECOND = timedelta(seconds=1)
# One in ten of all flights was cancelled, and of the departures delayed; one in twenty of the arrivals. The 24-hour
# row holds half the airport's own rate, so its factor is 0.5; the 70-hour row's is 0.9.
AIRPORT = blend.Airport(total=made(100, 1000),
                        rows={70: made(90, 1000), 48: made(80, 1000), 24: made(50, 1000), 12: made(40, 1000),
                              6: made(30, 1000), 3: made(20, 1000)},
                        delay={"D": made(100, 1000), "A": made(50, 1000)})


def of(*rows: dict, last: datetime = LAST) -> tuple[Records, blend.Records]:
    """The model's records of `rows` and the blend's, as of `last`."""
    table = list(rows)
    blended = blend.records(table, [], board(last))
    return records(table, counting.flights(table, last), blended, last), blended


def by_hand(delays: tuple[dict, dict] = ({}, {}), cancellations: tuple[dict, dict] = ({}, {}),
            airport: blend.Airport = AIRPORT) -> Records:
    """Records with the counts given: for each half its numbers' and its airlines'."""
    return Records(numbers={"delays": delays[0], "cancellations": cancellations[0]},
                   airlines={"delays": delays[1], "cancellations": cancellations[1]},
                   airport=airport, closed_until=T(4, 0))


def past(happened: int, n: int, flag: str = "unknown", airlines: int = 5, days: int = 5, key=None) -> list[Past]:
    """n past flights, the first `happened` of them delayed (or cancelled), spread over `airlines` airlines and `days`
    days. Unless `key` names their number, no record holds them, so that each has the airport's own share."""
    return [Past(key or (f"A{i % airlines}", "1", "D"), key[0] if key else f"A{i % airlines}",
                 T(1 + i % days, 0).date(), int(i < happened), flag) for i in range(n)]


# --- the three steps -------------------------------------------------------------------------------

def test_the_three_steps():
    everyone = Count(100, 1000)
    # the airline: (3 + 100 x 0.1) / (20 + 100) = 0.108333; the number: (2 + 14 x 0.108333) / (10 + 14)
    assert pooled(Count(2, 10), Count(3, 20), everyone, W) == approx(0.1465277778)
    assert pooled(NONE, NONE, everyone, W) == approx(0.1)
    assert pooled(NONE, Count(3, 20), everyone, W) == approx(13 / 120)  # a number with none takes its airline's
    assert pooled(Count(2, 10), NONE, everyone, W) == approx((2 + 14 * 0.1) / 24)  # leans on the airport
    assert pooled(Count(2, 10), Count(3, 20), NONE, W) is None and pooled(NONE, NONE, NONE, W) is None
    assert pooled(Count(0, 10), Count(0, 20), Count(0, 1000), W) == 0.0


# --- the delay records -----------------------------------------------------------------------------

def test_an_airlines_delays_are_by_direction():
    r, _ = of(number("a", T(3, 0), late=60.0), number("b", T(3, 1)),
              number("c", T(3, 2), "landed", direction="A"), number("d", T(3, 3), "landed", direction="A"),
              number("e", T(3, 4), "landed", late=90.0, direction="A", flight_no="2"))
    assert r.airlines["delays"] == {("LY", "A"): Count(1, 3), ("LY", "D"): Count(1, 2)}
    assert r.numbers["delays"] == {LY1: Count(1, 2), ("LY", "1", "A"): Count(0, 2), ("LY", "2", "A"): Count(1, 1)}
    # what a chance is worked out from: the number's, its airline's in that direction and the direction's own share
    assert counts("delays", r, LY1, "LY") == (Count(1, 2), Count(1, 2), Count(1, 2))
    assert counts("delays", r, ("LY", "2", "A"), "LY") == (Count(1, 1), Count(1, 3), Count(1, 3))
    # the airline: (1 + 100 / 3) / 103 = 1/3; the number: (1 + 14 / 3) / 15
    assert raw("delays", r, ("LY", "2", "A"), "LY", 24, W) == approx(17 / 45)
    # a delay has no curve: the same at every distance
    uneven = by_hand(delays=({LY1: Count(2, 10)}, {("LY", "D"): Count(3, 20), ("LY", "A"): Count(9, 9)}))
    assert [raw("delays", uneven, LY1, "LY", h, W) for h in counting.CHECKPOINTS] == [approx(0.1465277778)] * 6


def test_a_delay_record_counts_a_flight_once_it_has_flown():
    ly1 = ("LY", "1", "A")
    r, _ = of(number("a", T(3, 0), "landed", direction="A"),
              number("b", T(5, 23), "landed", late=60.0, direction="A"),  # an hour before the last sighting
              number("c", T(6, 3), "open", late=90.0, direction="A"),  # still ahead
              number("d", T(3, 5), "canceled", late=90.0, direction="A"),
              number("e", T(3, 7), "vanished", late=90.0, direction="A"))
    assert r.numbers["delays"][ly1] == r.airlines["delays"][("LY", "A")] == Count(1, 2)
    # the airport's share leaves out b, not closed: 0 of 1. The airline: 1 / 102; the number: (1 + 14 / 102) / 16
    assert counts("delays", r, ly1, "LY")[2] == Count(0, 1)
    assert raw("delays", r, ly1, "LY", 24, W) == approx((1 + 14 / 102) / 16)


def test_a_flight_under_two_numbers_counts_once_for_each_and_once_for_its_airline():
    """LO 155 and LY 9255 are one flight, under LO (C8: 155 before 9255)."""
    def pair(at: datetime, outcome: str, late: float) -> list[dict]:
        return [number(f"{no}-{at:%d%H}", at, outcome, late=late, airline=airline, flight_no=no)
                for airline, no in (("LO", "155"), ("LY", "9255"))]

    r, _ = of(*pair(T(3, 0), "departed", 60.0), *pair(T(3, 5), "canceled", 0.0))
    lo, ly = ("LO", "155", "D"), ("LY", "9255", "D")
    assert r.numbers == {"delays": {lo: Count(1, 1), ly: Count(1, 1)},
                         "cancellations": {lo: Count(1, 2), ly: Count(1, 2)}}
    assert r.airlines == {"delays": {("LO", "D"): Count(1, 1)}, "cancellations": {("LO", ""): Count(1, 2)}}
    # LY has no flight of its own here: its number leans on the airport alone
    assert counts("cancellations", r, ly, "LY") == (Count(1, 2), NONE, Count(1, 2))
    # one number listed twice for one flight is one flight, as it is for the blend
    twice, blended = of(number("a", T(3, 0), "canceled"), number("b", T(3, 0), "canceled"))
    assert twice.numbers["cancellations"][LY1] == Count(1, 1)
    assert (blended.numbers[LY1].cancelled, blended.numbers[LY1].flights) == (1, 1)


# --- the cancellation records ----------------------------------------------------------------------

def test_a_cancelled_flight_waits_its_48_hours():
    rows = [number("a", T(5, 0), "canceled"),  # yesterday
            number("b", T(6, 9), "canceled"),  # ahead
            number("c", T(4, 0), "canceled", direction="A"),  # 48 hours ago to the second
            number("d", T(3, 0), "vanished"),  # closed, its result not known
            number("e", T(5, 3)), number("f", T(3, 3))]  # departed: yesterday, and three days ago
    r, blended = of(*rows)
    assert r.closed_until == T(4, 0)
    assert (blended.numbers[LY1].cancelled, blended.numbers[LY1].flights) == (2, 4)  # a and b; e and f
    assert r.numbers["cancellations"] == {LY1: Count(0, 1), ("LY", "1", "A"): Count(1, 1)}  # f; c
    assert r.airlines["cancellations"] == {("LY", ""): Count(1, 2)}  # both directions
    early, _ = of(*rows, last=T(7, 0) - SECOND)
    later, blended = of(*rows, last=T(7, 0))
    assert early.numbers["cancellations"][LY1] == Count(0, 1)
    assert later.numbers["cancellations"][LY1] == Count(1, 2)  # a, 48 hours past its time
    assert (blended.numbers[LY1].cancelled, blended.numbers[LY1].flights) == (2, 4)
    assert later.closed_until == T(5, 0)


def test_the_cancelled_flights_behind_a_count_are_the_closed_ones():
    """Their Israel days and the last one's time, for a page's words: of the flights the count holds and no other, so
    that a bad week and "since" speak of the flights the line counts. The blend's own hold two more."""
    late = dict(airline="LH", flight_no="694", direction="A")
    r, blended = of(number("a", T(2, 23), "canceled", **late),  # 01:00 on the 3rd in Israel
                    number("b", T(1, 9), "canceled", **late), number("c", T(3, 9), **late),
                    number("d", T(5, 9), "canceled", **late), number("e", T(6, 9), "canceled", **late),  # not closed
                    number("f", T(3, 12), "canceled", airline="LH", flight_no="695"), number("g", T(3, 13)))
    lh694 = ("LH", "694", "A")
    own, theirs = cancelled(r, lh694, "LH")
    assert own == Cancelled((T(1, 0).date(), T(3, 0).date()), T(2, 23))
    assert theirs == Cancelled((T(1, 0).date(), T(3, 0).date(), T(3, 0).date()), T(3, 12))  # both directions
    counted = counts("cancellations", r, lh694, "LH")
    assert [len(c.cancelled_days) for c in (own, theirs)] == [c.k for c in counted[:2]] == [2, 3]
    assert len(blended.numbers[lh694].cancelled_days) == 4 and blended.numbers[lh694].last_cancelled == T(6, 9)
    # the blend's rule for a bad week reads them as it reads its own
    assert blend.bad_week(own) == (T(1, 0).date(), T(3, 0).date())
    assert cancelled(r, LY1, "LY") == (NONE_CANCELLED, NONE_CANCELLED) and blend.bad_week(NONE_CANCELLED) is None
    # one flight under two numbers is each number's, and its airline's once
    pair, _ = of(*(number(no, T(3, 0), "canceled", airline=airline, flight_no=no)
                   for airline, no in (("LO", "155"), ("LY", "9255"))))
    assert cancelled(pair, ("LY", "9255", "D"), "LO") == (Cancelled((T(3, 0).date(),), T(3, 0)),) * 2


def test_the_time_left_curve_is_the_blends():
    """With the blend's weights and its counts, the blend's own chance."""
    lh = ("LH", "694", "D")
    r = by_hand(cancellations=({lh: Count(4, 14)}, {("LH", ""): Count(11, 183)}), airport=AP)
    their_number, their_airline = tally(14, 4, 10, 0), tally(183, 11, 172, 7)
    below = {h: made(9, 5000) for h in counting.CHECKPOINTS}  # 9 cancelled: under the floor
    for airport in (AP, replace(AP, rows=AP.rows | {24: below[24]}), replace(AP, rows=below)):
        ours = [raw("cancellations", replace(r, airport=airport), lh, "LH", h, W) for h in counting.CHECKPOINTS]
        assert ours == [blend.cancel_chance(their_number, their_airline, airport, h) for h in counting.CHECKPOINTS]
    # the last of them has no row above the floor, and no curve: (4 + 14 x 0.0449) / 28
    assert ours == [approx(0.165297, rel=1e-4)] * 6


def test_no_cancelled_flight_at_the_airport_gives_no_chance():
    key, clean = ("LO", "155", "D"), ({("LO", "155", "D"): Count(0, 22)}, {("LO", ""): Count(0, 127)})
    for total in (made(0, 1000), rates.rate([])):
        none = replace(AIRPORT, total=total, rows=dict.fromkeys(counting.CHECKPOINTS, total))
        assert [raw("cancellations", by_hand(cancellations=clean, airport=none), key, "LO", h, W)
                for h in counting.CHECKPOINTS] == [None] * 6
    # with one cancelled anywhere, an airline with none and a number with none still have a chance
    assert all(raw("cancellations", by_hand(cancellations=clean), key, "LO", h, W) > 0 for h in counting.CHECKPOINTS)
    assert raw("cancellations", by_hand(), key, "LO", 70, W) == approx(0.09)  # no record: the row's own rate


@pytest.mark.parametrize("work_out", [lambda r: raw("delay", r, LY1, "LY", 24, W),
                                      lambda r: figures("delay", r, past(61, 217), W)])
def test_a_half_that_is_neither_is_refused(work_out):
    """The error names the half and holds no figure: a failed night's reason leaves AWS."""
    with pytest.raises(ValueError, match="'delay'") as stop:
        work_out(by_hand(cancellations=({LY1: Count(61, 217)}, {})))
    assert not any(c.isdigit() for c in str(stop.value))


def test_the_records_of_a_larger_model_add_up(model):  # noqa: F811
    """On the counting's hand-built model of 650 flights: each flight is in one airline's record, once."""
    table, _, snaps = model
    last, blended = counting.last_sighting(snaps), blend.records(*model)
    r = records(table, counting.flights(table, last), blended, last)
    ended = r.airlines["cancellations"].values()
    assert (sum(c.k for c in ended), sum(c.n for c in ended)) == (blended.airport.total.cancelled,
                                                                  blended.airport.total.flights) == (12, 492)
    for airline, theirs in blended.airlines.items():  # the blend's counts cover both directions
        ways = [r.airlines["delays"].get((airline, d), NONE) for d in "DA"]
        assert (sum(c.k for c in ways), sum(c.n for c in ways)) == (theirs.delayed, theirs.flew)


# --- the level -------------------------------------------------------------------------------------

def test_the_level():
    r = by_hand()
    assert figures("delays", r, past(48, 400), W) == Figures(approx(1.2), 1.0, 1.0, False)  # 400 x 0.1 expected
    assert figures("delays", r, past(20, 400), W).level == approx(0.5)
    assert figures("delays", r, past(0, 400), W).level == 1.0
    assert figures("delays", r, [], W).level == 1.0
    clean = replace(AIRPORT, delay={"D": made(0, 1000), "A": made(0, 1000)})
    assert figures("delays", by_hand(airport=clean), past(5, 400), W).level == 1.0  # none expected
    bare = replace(AIRPORT, delay={"D": rates.rate([]), "A": made(50, 1000)})
    assert figures("delays", by_hand(airport=bare), past(5, 400), W).level == 1.0  # no chance to add up
    # a flight with no chance is in neither side: 3 arrivals over 40 x 0.05, and not 8
    both = past(5, 400) + past(3, 40, key=("LY", "1", "A"))
    assert figures("delays", by_hand(airport=bare), both, W).level == approx(1.5)


def test_the_level_expects_each_flight_by_its_own_number():
    iz2 = ("IZ", "2", "D")
    r = by_hand(delays=({LY1: Count(5, 10), iz2: Count(0, 10)},
                        {("LY", "D"): Count(30, 100), ("IZ", "D"): Count(0, 100)}))
    # LY: 40 / 200 = 0.2, LY 1: (5 + 2.8) / 24 = 0.325; IZ: 10 / 200 = 0.05, IZ 2: 0.7 / 24.
    # 8 flights of LY 1 and 24 of IZ 2: 2.6 + 0.7 = 3.3 expected
    flights = past(4, 8, key=LY1) + past(2, 24, key=iz2)
    assert figures("delays", r, flights, W).level == approx(6 / 3.3)
    # the airline is the one the flight is counted under
    assert figures("delays", r, [p._replace(airline="IZ") for p in flights], W).level == approx(
        6 / (8 * (5 + 14 * 0.05) / 24 + 0.7))


def test_no_cap_inside_the_expected_number():
    r = by_hand(delays=({LY1: Count(1000, 1000)}, {("LY", "D"): Count(1000, 1000)}))
    each = (1000 + 14 * 1010 / 1100) / 1014  # 0.99887
    assert each > CAP
    assert figures("delays", r, past(100, 100, key=LY1), W).level == approx(1 / each)


def test_the_expected_number_has_the_curve_in():
    r = by_hand()
    # 400 flights at 0.1, by the 24-hour row's 0.5: 20 expected
    assert figures("cancellations", r, past(24, 400), W).level == approx(1.2)
    assert figures("cancellations", r, past(0, 400), W).level == 1.0
    none = replace(AIRPORT, total=made(0, 1000), rows=dict.fromkeys(counting.CHECKPOINTS, made(0, 1000)))
    assert figures("cancellations", by_hand(airport=none), past(0, 400), W) == Figures(1.0, 1.0, 1.0, False)


def test_the_order_of_the_flights_makes_no_difference():
    numbers = {("LY", str(i), "D"): Count(i % 7, 7 + i) for i in range(1, 60)}
    r = by_hand(delays=(numbers, {("LY", "D"): Count(30, 100)}))
    flights = [p for i, key in enumerate(numbers) for p in past(3, 5, "yes" if i % 2 else "no", key=key)]
    flights += past(10, 10, "yes")  # these clear the floor
    found = figures("delays", r, flights, W)
    assert found.on
    assert figures("delays", r, flights[::-1], W) == found
    assert figures("delays", r, sorted(flights, key=lambda p: (p.y, p.key)), W) == found


# --- the weather numbers ---------------------------------------------------------------------------

@pytest.mark.parametrize("yes", [past(9, 50, "yes"), past(10, 50, "yes", airlines=4), past(10, 50, "yes", days=4)],
                         ids=["9 delayed", "4 airlines", "4 days"])
def test_no_weather_numbers_below_the_floor(yes):
    others = past(30, 100, "no") + past(30, 100, "unknown")  # theirs do not count towards it
    assert figures("delays", by_hand(), yes + others, W) == Figures(
        approx((sum(p.y for p in yes) + 60) / 25), 1.0, 1.0, False)


def test_the_weather_figure():
    r = by_hand()
    # at the floor: 10 delayed of 5 expected, and 5 of 10; together 15 of 15, a level of 1
    assert figures("delays", r, past(10, 50, "yes") + past(5, 100, "no"), W) == Figures(
        approx(1.0), approx(20 / 15), approx(15 / 20), True)
    # with a level: 36 of 30 is 1.2, so 12 are expected on each side; the unknown ones are in the level alone
    three = past(20, 100, "yes") + past(4, 100, "no") + past(12, 100, "unknown")
    assert figures("delays", r, three, W) == Figures(approx(1.2), approx(30 / 22), approx(14 / 22), True)
    # 120 of 40, and 2 of 40; the unknown ones, 58 of 100, bring the level to 1
    both = past(120, 400, "yes") + past(2, 400, "no")
    assert figures("delays", r, both + past(58, 1000), W) == Figures(approx(1.0), 2.0, 0.5, True)
    # nothing flagged no: that number has the 10 on each side alone
    assert figures("delays", r, past(10, 100, "yes"), W) == Figures(approx(1.0), approx(1.0), 1.0, True)


def test_no_cap_inside_the_weathers_expected_number():
    """The flights flagged yes are of airlines with 4,400 of 4,400 delayed: (4400 + 100 x 0.1) / 4500 = 0.98 each,
    above the cap, and 1.225 with the level."""
    r = by_hand(delays=({}, {(f"A{i}", "D"): Count(4400, 4400) for i in range(5)}))
    # expected: 100 x 0.98 = 98, and 420 x 0.1 = 42 for a number with no record; 175 of 140 is a level of 1.25.
    # yes: 100 of 98 x 1.25 = 122.5, so 110 / 132.5 = 0.830189; no: 75 of 42 x 1.25 = 52.5, so 85 / 62.5 = 1.36
    flights = past(100, 100, "yes") + past(75, 420, "no", key=("IZ", "2", "D"))
    assert figures("delays", r, flights, W) == Figures(approx(1.25), approx(0.830189, abs=1e-6), approx(1.36), True)


def test_the_weather_figure_of_cancellations_has_the_curve_in():
    # 100 flights at 0.05 on each side: 5 expected, and 10 of 10 happened together
    found = figures("cancellations", by_hand(), past(10, 100, "yes") + past(0, 100, "no"), W)
    assert found == Figures(approx(1.0), approx(20 / 15), approx(10 / 15), True)


# --- the chance ------------------------------------------------------------------------------------

def test_the_chance():
    f = Figures(level=1.2, yes=1.5, no=0.75, on=True)
    flags = ("yes", "no", "unknown")
    assert [chance(0.1, f, flag, True) for flag in flags] == [approx(0.18), approx(0.09), approx(0.12)]
    assert [chance(0.1, f, flag, False) for flag in flags] == [approx(0.12)] * 3
    assert chance(0.9, f, "unknown", True) == chance(0.9, f, "yes", False) == 0.95  # 1.08 before the cap
    assert chance(0.7, f, "yes", True) == 0.95  # the cap comes after the weather
    assert chance(0.9, f, "no", True) == approx(0.81)
    assert chance(None, f, "yes", True) is None and chance(None, f, "yes", False) is None
    assert chance(0.0, f, "yes", True) == 0.0  # no chance of it, not no figure
    with pytest.raises(KeyError):
        chance(0.1, f, "maybe", True)


def test_weather_numbers_of_1_change_nothing():
    f = Figures(level=1.0563, yes=1.0, no=1.0, on=False)
    for flag in ("yes", "no", "unknown"):
        for thousandths in range(1001):
            x = thousandths / 1000
            assert chance(x, f, flag, True) == chance(x, f, flag, False)
