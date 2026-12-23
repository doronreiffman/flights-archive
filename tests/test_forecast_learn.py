"""Learning the forecast model's two weights (src/timeline/learn.py; docs/forecast-model.md, "What is learned, and
when" and "As it stood then"): each night's records as the list had shown them, the night a flight's chance is read
from, every pair and the blend scored on the same flights, and what the command says.

Made-up flights, LY 1 departing to ATH by default; expected values by hand. A flight first listed 10 hours before its
time gives the records something to hold and is itself not scored: it has no 24-hour point. The last sighting is LAST,
20 November 00:00. All times are naive UTC."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from counting_helpers import T, board, seen
from test_blend import H, model, number  # noqa: F401  (model is a fixture)
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import blend, counting, learn, pooled
from timeline.learn import LADDER, Learned, flown_at, stood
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


def daily(airline: str, flight_no: str, hour: int, late: int, days: int = 10, **kw) -> list[Case]:
    """The number's flight at `hour` on each of the first `days` days of November, the first `late` of them an hour
    late: all closed by the night of 13 November."""
    return [flown(f"{airline}{flight_no}-{d}-{hour}", T(d, hour), 60.0 if d <= late else 0.0, airline=airline,
                  flight_no=flight_no, **kw) for d in range(1, days + 1)]


def archive(*cases: Case, last: datetime = LAST) -> tuple[list[dict], list[dict], list[dict]]:
    return [row for row, _ in cases], [o for _, own in cases for o in own], board(last)


def rebuilt(night: date, *cases: Case) -> tuple[pooled.Records, blend.Records]:
    table, obs, snaps = archive(*cases)
    flights_ = counting.flights(table, LAST)
    return stood("delays", night, table, obs, snaps, flights_, flown_at(table, obs, flights_))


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
    ours, ours_blend = stood("delays", at.date(), table, obs, snaps, flights_, flown_at(table, obs, flights_))
    assert ours.numbers["delays"] == {key: c for key, c in theirs.numbers["delays"].items() if c.n}
    assert ours.airlines["delays"] == theirs.airlines["delays"]
    assert ours.airport.delay == ours_blend.airport.delay == theirs.airport.delay
    assert ours.closed_until == theirs.closed_until
    for own, full in ((ours_blend.numbers, theirs_blend.numbers), (ours_blend.airlines, theirs_blend.airlines)):
        assert {name: (t.delayed, t.flew) for name, t in own.items()} == {
            name: (t.delayed, t.flew) for name, t in full.items() if t.flew}
    assert sum(c.k for c in ours.airlines["delays"].values()) > 50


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


def test_a_flights_facts_are_worked_out_once_and_a_nights_records_once(monkeypatch):
    """The real record has over 12,000 flights and about 44 nights, and there are 49 pairs."""
    cases = [*two_airlines(), flown("e", T(14, 11), ahead=72, flight_no="1")]
    late, nights = [], []
    one_flight, one_night = blend.delayed, learn._night
    monkeypatch.setattr(blend, "delayed", lambda f, by_id: late.append(f.key) or one_flight(f, by_id))
    monkeypatch.setattr(learn, "_night", lambda night, *rest: nights.append(night) or one_night(night, *rest))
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
    path = out / "20261120T000000Z" / "delays.json"  # by the last sighting: every fetched model's folder is `model`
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
    assert sorted(p.name for p in out.iterdir()) == ["20261120T000000Z", "20261120T010000Z"]


def test_no_flight_to_score_is_an_error_that_says_so(run):
    listed_late = daily("LY", "1", 5, 6)  # they flew, and none was on the list a day ahead
    no_chance = [flown("a", T(3, 5), ahead=72)]  # no departure had closed by its night
    for cases in ([], listed_late, no_chance):
        with pytest.raises(ValueError, match="no flight to score") as stop:
            learn.learn("delays", *archive(*cases))
        assert not any(c.isdigit() for c in str(stop.value))
        code, said, out = run(*cases)
        assert (code, said.out, said.err) == (2, "", f"{stop.value}\n") and not out.exists()


def test_the_cancellation_half_is_refused_until_it_is_built(tmp_path, capsys):
    # before the model is read: this folder has none
    assert learn.main(["--model", str(tmp_path), "--half", "cancellations", "--out", str(tmp_path / "learn")]) == 2
    said = capsys.readouterr()
    assert said.out == "" and "cancellations is not built yet" in said.err and not (tmp_path / "learn").exists()
    table, obs, snaps = archive(*two_airlines())
    flights_ = counting.flights(table, LAST)
    with pytest.raises(ValueError, match="not built yet"):
        learn.learn("cancellations", table, obs, snaps)
    with pytest.raises(ValueError, match="not built yet"):
        stood("cancellations", date(2026, 11, 14), table, obs, snaps, flights_, flown_at(table, obs, flights_))


def test_the_command_needs_a_model_and_a_folder_to_write_to(tmp_path, capsys):
    assert learn.main(["--model", str(tmp_path), "--half", "delays", "--out", str(tmp_path / "learn")]) == 2
    assert "no model" in capsys.readouterr().err
    for args in ("--half delays --out x", "--model x --out x", "--model x --half delays",
                 "--model x --half delay --out x"):
        with pytest.raises(SystemExit):
            learn.main(args.split())
