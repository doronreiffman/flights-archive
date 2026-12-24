"""The sentence checks (docs/nightly-site.md, "The sentence checks": the table and "What each check counts, exactly";
"Approved by me", item 3): each check's two counts and its stop, just inside and just outside the owner's number, on
made-up flights, flights-table rows, tallies and rows of the "from here" table. Expected values by hand."""
from datetime import date, datetime, timedelta

import pytest

from publisher_helpers import OFF
from test_timeline_build import delay_model, text
from test_timeline_views import STATES, how, how_facts
from timeline import blend, build, counting, rates, recipe, sentences
from timeline.sentences import GUARDED, Reading, SentenceError

SCHED = datetime(2026, 11, 20, 8)


def flight(*numbers: str, result: str = "operated", closed: bool = True, direction: str = "D") -> counting.Flight:
    """One of the counting rule's flights, sold under `numbers` (flight_ids)."""
    return counting.Flight(key=(direction, "ATH", SCHED, min(numbers)), numbers=tuple(sorted(numbers)), result=result,
                           closed=closed, airline="LY", day=SCHED.date(), first_seen=SCHED - timedelta(days=3))


def number(fid: str, *, first_sight: bool = False, outcome: str = "departed", minutes: float | None = 0.0) -> dict:
    """A flights-table row with the columns the checks read: whether its first listing read CANCELED, its last
    status's outcome and its last expected time less its last scheduled time, in minutes."""
    return {"flight_id": fid, "canceled_at_first_sight": first_sight, "outcome": outcome,
            "est_minus_sched_min": minutes}


def by_id(*rows: dict) -> dict[str, dict]:
    return {r["flight_id"]: r for r in rows}


def counted(n: int, first_sight: int) -> tuple[list[counting.Flight], dict[str, dict]]:
    """`n` closed flights of one number each, the first `first_sight` of them cancelled when first seen."""
    rows = [number(f"f{i}", first_sight=i < first_sight, outcome="canceled" if i < first_sight else "departed")
            for i in range(n)]
    return [flight(r["flight_id"], result="cancelled" if r["canceled_at_first_sight"] else "operated")
            for r in rows], by_id(*rows)


# --- sentence 2: "almost never seen" ----------------------------------------------------------------

def test_first_sight_counts_flights_whose_every_number_was():
    """A flight counts only when every one of its numbers read CANCELED at its first listing; its result plays no
    part. Flights still open, or with an unknown result, are not counted flights."""
    rows = by_id(number("a1", first_sight=True, outcome="canceled"), number("a2", outcome="canceled"),
                 number("b1", first_sight=True, outcome="canceled"),
                 number("c1", first_sight=True, outcome="canceled"), number("c2", first_sight=True),
                 number("d1", first_sight=True, outcome="canceled"),
                 number("e1", first_sight=True, outcome="canceled"),
                 number("f1"))
    flights_ = [flight("a1", "a2", result="cancelled"),  # one of its two numbers only: not in the upper count
                flight("b1", result="cancelled"),
                flight("c1", "c2"),  # flew after all: still in the upper count
                flight("d1", result="cancelled", closed=False),  # open: in neither
                flight("e1", result="unknown"),  # unknown result: in neither
                flight("f1")]
    assert sentences.first_sight(flights_, rows) == Reading(2, ((2, 4),), False)  # 2 in 4: past 1 in 200


def test_first_sight_holds_at_1_in_200_and_stops_past_it():
    assert sentences.first_sight(*counted(200, 1)) == Reading(2, ((1, 200),), True)
    assert sentences.first_sight(*counted(400, 2)) == Reading(2, ((2, 400),), True)
    assert sentences.first_sight(*counted(399, 2)) == Reading(2, ((2, 399),), False)
    assert sentences.first_sight(*counted(199, 1)) == Reading(2, ((1, 199),), False)


# --- sentence 3: "often short" ----------------------------------------------------------------------

def tally(flights: int) -> blend.Tally:
    return blend.Tally(flights=flights, cancelled=0, flew=flights, delayed=0, cancelled_days=(), last_cancelled=None)


def records(*counts: int) -> blend.Records:
    """Records whose flight pages have these numbers of flights with a known ending."""
    nobody = rates.rate([])
    return blend.Records(numbers={("LY", str(i), "D"): tally(n) for i, n in enumerate(counts)}, airlines={},
                         airport=blend.Airport(total=nobody, rows={}, delay={}), published={})


def test_short_histories_counts_pages_under_14():
    """A page whose number has 13 flights is short; one with 14, two weeks of a daily flight, is not."""
    assert sentences.short_histories(records(13, 14)) == Reading(3, ((1, 2),), True)
    assert sentences.short_histories(records(0, 1, 13, 14, 15, 400)) == Reading(3, ((3, 6),), True)


@pytest.mark.parametrize("learned", [5, 50, 500])
def test_short_histories_counts_at_14_whatever_the_weights(monkeypatch, learned):
    """The number is the check's own: if it followed a learned weight, the first night of a new version could stop on it
    with nobody watching (the plan, decision 9)."""
    for half in recipe.HALVES:
        monkeypatch.setitem(recipe.WEIGHTS, half, recipe.Weights(airline=100, number=learned))
    assert recipe.LIVE.on
    assert sentences.short_histories(records(4, 13, 14, 49, 499)) == Reading(3, ((2, 5),), True)


def test_short_histories_holds_at_25_percent_and_stops_under_it():
    assert sentences.short_histories(records(1, 20, 20, 20)) == Reading(3, ((1, 4),), True)
    assert sentences.short_histories(records(1, 20, 20, 20, 20)) == Reading(3, ((1, 5),), False)
    assert sentences.short_histories(records(1, 1, 20, 20, 20)) == Reading(3, ((2, 5),), True)


# --- sentence 4: "15 to 59 minutes" ----------------------------------------------------------------

def test_expected_band_reads_the_largest_flown_minutes():
    """A flight's minutes are the largest among its numbers that departed or landed; the band is 15 to 59. The lower
    count is the closed departures that flew, with or without an expected time."""
    rows = by_id(number("p1", minutes=10.0), number("p2", minutes=20.0),
                 number("q1", minutes=10.0), number("q2", outcome="canceled", minutes=30.0),
                 number("r1", minutes=15.0), number("s1", minutes=59.0),
                 number("t1", minutes=14.0), number("u1", minutes=60.0),
                 number("v1", minutes=None),
                 number("w1", outcome="landed", minutes=30.0),
                 number("x1", minutes=30.0),
                 number("y1", outcome="canceled", minutes=30.0))
    flights_ = [flight("p1", "p2"),  # 20, from the larger of 10 and 20: in the band
                flight("q1", "q2"),  # 10: the 30 of a number that did not depart or land is skipped
                flight("r1"), flight("s1"),  # 15 and 59: in the band
                flight("t1"), flight("u1"),  # 14 and 60: not
                flight("v1"),  # no expected time: in the lower count only
                flight("w1", direction="A"),  # an arrival: in neither
                flight("x1", closed=False),  # open: in neither
                flight("y1", result="cancelled")]  # cancelled: in neither
    assert sentences.expected_band(flights_, rows) == Reading(4, ((3, 7),), False)  # under 55%


def band(inside: int, n: int) -> tuple[list[counting.Flight], dict[str, dict]]:
    rows = [number(f"d{i}", minutes=20.0 if i < inside else 5.0) for i in range(n)]
    return [flight(r["flight_id"]) for r in rows], by_id(*rows)


def test_expected_band_holds_at_55_percent_and_stops_under_it():
    assert sentences.expected_band(*band(55, 100)) == Reading(4, ((55, 100),), True)
    assert sentences.expected_band(*band(54, 100)) == Reading(4, ((54, 100),), False)


# --- sentence 5: "the closer a flight gets" --------------------------------------------------------

def row(cancelled: int, flights: int, floor: bool = True) -> rates.Rate:
    """A row of the "from here" table: its cancelled flights on 5 airlines and 5 days, so that 10 or more clear C8's
    floor; with floor=False all on one airline, so that none does."""
    return rates.rate([rates.Counted(int(i < cancelled), "ABCDE"[i % 5] if floor else "A", date(2026, 11, 1 + i % 5))
                       for i in range(flights)])


def airport(r3: rates.Rate, r24: rates.Rate, r70: rates.Rate) -> blend.Airport:
    return blend.Airport(total=rates.rate([]), rows={70: r70, 24: r24, 3: r3}, delay={})


def test_time_left_holds_only_in_order_and_above_the_floor():
    counts = ((10, 1000), (20, 1000), (30, 1000))
    assert sentences.time_left(airport(row(10, 1000), row(20, 1000), row(30, 1000))) == Reading(5, counts, True)
    # the 3-hour share equal to the 24-hour one
    assert sentences.time_left(airport(row(20, 1000), row(20, 1000), row(30, 1000))) == Reading(
        5, ((20, 1000), (20, 1000), (30, 1000)), False)
    # the 24-hour share above the 70-hour one
    assert sentences.time_left(airport(row(10, 1000), row(30, 1000), row(20, 1000))) == Reading(
        5, ((10, 1000), (30, 1000), (20, 1000)), False)
    # the 24-hour share equal to the 70-hour one
    assert sentences.time_left(airport(row(10, 1000), row(20, 1000), row(20, 1000))) == Reading(
        5, ((10, 1000), (20, 1000), (20, 1000)), False)
    # shares, not counts: the counts rise but the 3-hour share (2.0%) is above the 24-hour one (1.5%)
    assert sentences.time_left(airport(row(10, 500), row(15, 1000), row(30, 1000))) == Reading(
        5, ((10, 500), (15, 1000), (30, 1000)), False)
    # and the counts fall from 24 to 70 hours (30, then 25) while the shares rise (1%, 3%, 5%)
    assert sentences.time_left(airport(row(10, 1000), row(30, 1000), row(25, 500))) == Reading(
        5, ((10, 1000), (30, 1000), (25, 500)), True)
    # in order, but one row below the floor: each of the three in turn
    assert not row(10, 1000, floor=False).clears_floor
    assert sentences.time_left(airport(row(10, 1000, floor=False), row(20, 1000), row(30, 1000))) == Reading(
        5, counts, False)
    assert sentences.time_left(airport(row(10, 1000), row(20, 1000, floor=False), row(30, 1000))) == Reading(
        5, counts, False)
    assert sentences.time_left(airport(row(10, 1000), row(20, 1000), row(30, 1000, floor=False))) == Reading(
        5, counts, False)


# --- the four together ------------------------------------------------------------------------------

def test_the_lower_counts_are_the_front_pages():
    """Sentence 2's counted flights are the front page's total, and sentence 4's departures that flew are the flights
    behind the departures' delay figure."""
    table, obs, snaps = delay_model(0)
    flights_ = counting.flights(table, counting.last_sighting(snaps))
    rows, airport_ = by_id(*table), blend.records(table, obs, snaps).airport
    assert sentences.first_sight(flights_, rows).counts[0][1] == airport_.total.flights == 200
    assert sentences.expected_band(flights_, rows).counts[0][1] == airport_.delay["D"].flights == 100


HOLDING = (Reading(2, ((16, 13754),), True), Reading(3, ((631, 1261),), True), Reading(4, ((4490, 6769),), True),
           Reading(5, ((39, 12784), (87, 12481), (111, 12061)), True))


def test_check_names_each_sentence_that_no_longer_holds():
    assert issubclass(SentenceError, ValueError)
    with pytest.raises(SentenceError) as raised:
        sentences.check([Reading(2, ((2, 399),), False)])
    message = str(raised.value)
    assert "sentence 2" in message and f'"{GUARDED[2]}"' in message and "2 of 399" in message
    assert "sentence 3" not in message
    with pytest.raises(SentenceError) as raised:
        sentences.check([HOLDING[0], Reading(3, ((1, 5),), False), HOLDING[2],
                         Reading(5, ((20, 1000), (20, 1000), (30, 1000)), False)])
    message = str(raised.value)
    assert "sentence 3" in message and f'"{GUARDED[3]}"' in message and "1 of 5" in message
    assert "sentence 5" in message and f'"{GUARDED[5]}"' in message
    assert "3 hours: 20 of 1000; 24 hours: 20 of 1000; 70 hours: 30 of 1000" in message
    assert "sentence 2" not in message and "sentence 4" not in message
    assert sentences.check(HOLDING) is None


def test_each_guarded_sentence_is_on_how_this_works():
    """A guarded sentence whose words change fails here, so that its check is looked at again (docs/nightly-site.md,
    "The sentence checks"). Sentence 5's check also covers the nearby "The closer a flight gets, the fewer
    cancellations are still to come." (the design, "Sentence 5")."""
    page = text(build.render(*delay_model(0), recipe=OFF, check_sentences=False).files["how-it-works.html"])
    assert sorted(GUARDED) == [2, 3, 4, 5]
    assert [n for n, words in GUARDED.items() if words not in page] == []
    assert "The closer a flight gets, the fewer cancellations are still to come." in page


def test_the_guarded_sentences_are_on_the_page_in_every_state():
    """No verdict of the new version's test takes one away, nor its start, so the checks go on guarding what the page
    says."""
    for name, verdicts in STATES.items():
        page = text(how(facts=how_facts(*verdicts)))
        assert [n for n, words in GUARDED.items() if page.count(words) != 1] == [], name
        assert page.count("The closer a flight gets, the fewer cancellations are still to come.") == 1, name
