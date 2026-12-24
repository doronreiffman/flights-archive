"""The trial (src/timeline/trial.py; docs/forecast-model.md, "The test" and "The public accuracy record"): which flights
are scored and from which stored chance file, when a half's test closes, the weather's own test, the three parts of
the bar, the luck, the verdict's file and the accuracy table.

Made-up flights, chance files and chances: no real model and no real score. Expected values are by hand, on figures a
computer holds exactly (halves, quarters, eighths), so that each edge is met to the last bit. The rules both halves
share are held on the delay half's cases; the cancellation half has its own for which flights are scored, what counts
as cancelled and the way to a verdict. The made-up start is START, 1 February 2027 at 00:00 in Israel; the model's
newest list is from LAST, 20 February 01:30, so a flight is closed when scheduled by 18 February 01:30. All times are
naive UTC."""
import json
import random
from dataclasses import fields, replace
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction

import pytest

from counting_helpers import board, seen
from test_blend import number
from test_forecast_files import BLENDED, FIGURES, LY1, POOLED, WEIGHTS, changed, put, refused_in_silence
from test_forecast_weather import any_machine  # noqa: F401  (a fixture: this machine, then the owner's Mac)
from test_timeline_words import israeli_machine  # noqa: F401  (any_machine asks for it by name)
from timeline import chances, counting, trial
from timeline.chances import NO_CHANCE, DayAhead, InputError, Three
from timeline.inputs import Folder, chances_key
from timeline.recipe import LIMITS, Recipe
from timeline.trial import (EDGES, NEED, SHARE_FLOOR, Decided, Scored, Table, Verdict, body, closes_at, decide,
                            read_verdict, scored, stored_verdict, table, take, waiting)
from timeline.weather import Flag

SECOND, MINUTE, HOUR, DAY = (timedelta(seconds=1), timedelta(minutes=1), timedelta(hours=1), timedelta(days=1))
START = datetime(2027, 1, 31, 22)  # a made-up start: 1 February 2027, 00:00 in Israel
LAST = datetime(2027, 2, 20, 1, 30)
CLOSED = LAST - 48 * HOUR  # a flight scheduled by then is closed
NOON = datetime(2027, 2, 10, 12)  # when most flights here are scheduled
POINT = NOON - DAY  # the 24-hour point of such a flight
NIGHT = datetime(2027, 2, 9, 2, 5)  # the last night's file before that point
TAGGED, REHEARSAL = Recipe(WEIGHTS, LIMITS, START), Recipe(WEIGHTS, LIMITS, None)
GIVEN, OTHER = Three(blend=0.25, model=0.5, plain=0.125), Three(blend=0.75, model=0.875, plain=0.0625)

Case = tuple[dict, list[dict]]


# --- made-up flights and chance files --------------------------------------------------------------

def flight(fid: str, sched: datetime = NOON, *changes: tuple[datetime, dict], first: datetime | None = None,
           **kw) -> Case:
    """A number's row and what the list showed for it: ON TIME from `first`, three days before its time unless given,
    then each change at its time. By default LY 1 to ATH, which departed on time."""
    first = first or sched - 3 * DAY
    states = [(first, {"sched_utc": sched, "status": "ON TIME"})]
    for at, change in changes:
        states.append((at, states[-1][1] | change))
    row = number(fid, states[-1][1]["sched_utc"], first_seen_at=first, **kw)
    return row, [seen(fid, rn, at, **state) for rn, (at, state) in enumerate(states, 1)]


def archive(*cases: Case, last: datetime = LAST) -> tuple[list[dict], list[dict], list[dict], list[counting.Flight]]:
    """The model of the cases, with its flights as of `last`: what `scored` and `waiting` take."""
    table_ = [row for row, _ in cases]
    return table_, [o for _, own in cases for o in own], board(last), counting.flights(table_, last)


def chance_file(written: datetime, delays: dict[str, Three] | None = None,
                cancellations: dict[str, Three] | None = None, recipe: Recipe = TAGGED) -> bytes:
    """A night's chance file as the build writes it. It holds, for each flight_id given, the three chances of a delay
    and, at the 24-hour checkpoint, of a cancellation, which at every other checkpoint are 0.9. Every row stands under
    LY 1's page, whose counts the file holds too."""
    delays, cancellations = delays or {}, cancellations or {}
    days = [chances.Day(DayAhead(fid, LY1, "LY", "ATH", written + 30 * HOUR, True, False),
                        cancel={h: cancellations[fid] if h == 24 else Three(0.9, 0.9, 0.9)
                                for h in counting.CHECKPOINTS} if fid in cancellations else {},
                        delay=delays.get(fid, NO_CHANCE), flag=Flag("unknown", ()))
            for fid in sorted({*delays, *cancellations})]
    return chances.body(days, written=written, build_id="20270209T014013Z-0123abcd", board_time=written - 35 * MINUTE,
                        commit="0f29c2e", run=None, blended=BLENDED, pooled_=POOLED, figures=FIGURES, recipe=recipe)


class Files:
    """A night's folder of chance files, by the time in each one's name, and of stored verdicts, by half. `opened` lists
    the chance files read, in order."""

    def __init__(self, files: dict[datetime, bytes], verdicts: dict[str, bytes] | None = None):
        self.files, self.verdicts, self.opened = files, verdicts or {}, []

    def chance_times(self) -> list[datetime]:
        return list(self.files)  # in the order they were put in: the trial sorts them itself

    def chance_file(self, written: datetime) -> chances.Stored:
        self.opened.append(written)
        return chances.read(self.files[written])

    def verdict(self, half: str) -> bytes | None:
        return self.verdicts.get(half)


def nights(*files: tuple[datetime, dict[str, Three]]) -> Files:
    """A folder with one file of this version for each (the time it was written, its delay chances by flight_id)."""
    return Files({written: chance_file(written, delays) for written, delays in files})


def read_from(files, *cases: Case, half: str = "delays", start: datetime = START) -> list[Scored]:
    return scored(half, *archive(*cases), files, start)


def chances_of(found: list[Scored]) -> list[Three]:
    return [Three(s.blend, s.model, s.plain) for s in found]


def ids(found: list[Scored]) -> list[str]:
    """The smallest flight_id of each flight."""
    return [s.key[3] for s in found]


# --- which flights are scored, and from which file -------------------------------------------------

def test_a_flight_is_scored_from_the_chances_stored_a_day_ahead(tmp_path):
    late = flight("a", late=75.0)
    on_time = flight("b", NOON + HOUR, airline="LO", flight_no="155", late=59.0)
    files = nights((NIGHT, {"a": GIVEN, "b": OTHER}))
    found = read_from(files, on_time, late)
    assert found == [
        Scored(key=("D", "ATH", NOON, "a"), airline="LY", day=date(2027, 2, 10), at=NOON, y=1,
               blend=0.25, model=0.5, plain=0.125),
        Scored(("D", "ATH", NOON + HOUR, "b"), "LO", date(2027, 2, 10), NOON + HOUR, 0, 0.75, 0.875, 0.0625)]
    # the night's own folder gives the same
    put(tmp_path, chances_key(NIGHT), files.files[NIGHT])
    assert read_from(Folder(tmp_path), on_time, late) == found


def test_the_time_is_the_one_shown_at_the_24_hour_point():
    """Put off six hours, five hours before it was due: the file of the night before its first time still decides, and
    the flight counts at that first time. Its Israel day is its last time's, as the frozen record groups it."""
    put_off = flight("a", NOON + 6 * HOUR, (NOON + HOUR, {"sched_utc": NOON + 12 * HOUR}))
    found, = read_from(nights((NIGHT, {"a": GIVEN})), put_off)
    assert (found.at, found.key, found.day) == (NOON + 6 * HOUR, ("D", "ATH", NOON + 12 * HOUR, "a"), date(2027, 2, 11))
    # put off before its point: the point is the new time's, and so is the file
    early = flight("a", NOON, (NOON - 40 * HOUR, {"sched_utc": NOON + 12 * HOUR}))
    files = nights((NIGHT, {"a": GIVEN}), (POINT + 11 * HOUR, {"a": OTHER}), (POINT + 13 * HOUR, {"a": GIVEN}))
    found, = read_from(files, early)
    assert (found.at, chances_of([found])) == (NOON + 12 * HOUR, [OTHER])


def test_only_flights_first_listed_from_the_start_are_scored(any_machine):  # noqa: F811
    """START is 22:00 UTC. Read as a time in Israel it would be two hours earlier, and the first flight would be in."""
    at = START + 30 * HOUR
    before = flight("a", at, first=START - SECOND)
    at_it = flight("b", at + HOUR, first=START, flight_no="2")
    files = nights((START + 4 * HOUR + 5 * MINUTE, {"a": GIVEN, "b": GIVEN, "c": GIVEN, "d": GIVEN}))
    assert ids(read_from(files, before, at_it)) == ["b"]
    assert ids(read_from(files, before, at_it, start=START - SECOND)) == ["a", "b"]
    assert read_from(files, before, at_it, start=START + SECOND) == []
    # every one of a flight's numbers: LO 155 was listed in time, and its partner LY 9255 a second early
    lot = flight("c", at + 2 * HOUR, first=START, airline="LO", flight_no="155")
    partner = flight("d", at + 2 * HOUR, first=START - SECOND, flight_no="9255")
    assert ids(read_from(files, lot)) == ["c"]
    assert read_from(files, lot, partner) == []


def test_the_newest_file_written_by_the_24_hour_point_decides():
    a = flight("a", late=75.0)

    def read(*files: tuple[datetime, dict[str, Three]]) -> list[Three]:
        return chances_of(read_from(nights(*files), a))

    assert read((POINT, {"a": GIVEN})) == [GIVEN]  # written at the point itself
    assert read((POINT + SECOND, {"a": GIVEN})) == []  # a second later
    assert read((POINT - DAY, {"a": GIVEN}), (POINT + SECOND, {"a": OTHER})) == [GIVEN]
    assert read((POINT - 3 * HOUR, {"a": GIVEN}), (POINT - HOUR, {"a": OTHER})) == [OTHER]  # two the same day
    assert read((POINT - 3 * DAY, {"a": OTHER}), (POINT - 2 * DAY, {"a": OTHER}),
                (POINT - DAY, {"a": GIVEN})) == [GIVEN]


def test_a_file_with_no_chance_decides_too():
    """A day that turned DELAYED on the last night has no delay chance there, and is not scored on the one from the
    night before (docs/forecast-model-plan.md, "What this plan decided", 2)."""
    a = flight("a", late=75.0)
    for none in (NO_CHANCE, Three(0.25, None, None), Three(None, 0.5, 0.125), Three(0.25, 0.5, None),
                 Three(0.25, None, 0.125)):
        assert read_from(nights((POINT - DAY, {"a": GIVEN}), (POINT - HOUR, {"a": none})), a) == []
        assert read_from(nights((POINT - HOUR, {"a": none})), a) == []
    assert len(read_from(nights((POINT - DAY, {"a": NO_CHANCE}), (POINT - HOUR, {"a": GIVEN})), a)) == 1


def test_a_flight_with_no_row_in_its_file_is_not_scored():
    """Its lead number changed after its chance was stored: LY 9255's day stood alone when the night wrote its file, and
    LO 155, the smaller number, joined the flight two hours after the 24-hour point. No row is under LO 155's
    flight_id, so the flight is not scored, and nothing fails."""
    ly = flight("ly", flight_no="9255", late=75.0)
    lo = flight("lo", airline="LO", flight_no="155", first=POINT + 2 * HOUR)
    files = nights((POINT - DAY, {"ly": GIVEN}), (POINT - HOUR, {"ly": GIVEN}))
    assert ids(read_from(files, ly)) == ["ly"]
    assert read_from(files, ly, lo) == []
    # a flight_id that the newest file does not hold, though an older one does: the older one is not tried
    a = flight("a")
    assert read_from(nights((POINT - DAY, {"a": GIVEN}), (POINT - HOUR, {"b": GIVEN})), a) == []
    # and a night of this version with no day ahead at all decides the same way
    assert read_from(nights((POINT - DAY, {"a": GIVEN}), (POINT - HOUR, {})), a) == []


def test_a_rehearsals_file_and_another_versions_are_passed_over():
    a = flight("a")
    rehearsal = chance_file(POINT - 2 * HOUR, {"a": OTHER}, recipe=REHEARSAL)
    # another version's, in a format of its own and with a time of its own inside
    later = changed(chance_file(POINT - HOUR, {"a": OTHER}), version="forecast-v2", format=2,
                    written="2027-01-01T00:00:00Z")
    files = Files({POINT - DAY: chance_file(POINT - DAY, {"a": GIVEN}), POINT - 2 * HOUR: rehearsal,
                   POINT - HOUR: later})
    assert chances_of(read_from(files, a)) == [GIVEN]
    assert read_from(Files({POINT - 2 * HOUR: rehearsal}), a) == []
    assert read_from(Files({POINT - HOUR: later}), a) == []
    # a rehearsal's file under another time is still no file
    assert read_from(Files({POINT - HOUR: rehearsal}), a) == []


def test_a_file_of_this_version_that_cannot_be_read_stops_the_trial():
    a = flight("a")
    good = chance_file(POINT - HOUR, {"a": GIVEN})
    for bad in (changed(good, format=2), changed(good, "format"), changed(good, rows=[217]), b"61 of 217"):
        for at in (POINT - HOUR, POINT + 5 * DAY):  # whether a flight needs it or none does yet
            with pytest.raises(InputError) as stop:
                read_from(Files({POINT - DAY: chance_file(POINT - DAY, {"a": GIVEN}), at: bad}), a)
            assert "217" not in str(stop.value)


def test_a_file_that_says_another_time_than_its_name_is_refused():
    """Read as it stands, it would decide for flights whose point came before it was written."""
    a = flight("a")
    for inside in (POINT - 2 * HOUR, POINT + 2 * HOUR):
        with pytest.raises(InputError, match="20270209T110000Z"):
            read_from(Files({POINT - HOUR: chance_file(inside, {"a": GIVEN})}), a)


def test_with_no_file_nothing_is_scored_and_nothing_is_decided():
    a = flight("a", late=75.0)
    assert read_from(Files({}), a) == read_from(Folder(None), a) == []
    assert closes_at("delays", [], [], START) is None  # so no verdict is taken, and with none there is no table
    with pytest.raises(ValueError, match="no flight"):
        take("delays", [], START + 42 * DAY, START, LAST)


def test_only_closed_flights_of_the_24_hour_row_that_flew_are_scored_for_delays():
    cases = [
        flight("in", late=60.0),
        flight("closed-to-the-second", CLOSED, flight_no="2", late=59.0),
        # and these are out: open; listed a second after its 24-hour point; cancelled before the point; cancelled after
        # it, so in the row, but it never flew; and no known result
        flight("open", CLOSED + MINUTE, flight_no="3"),
        flight("listed-late", NOON + HOUR, first=POINT + HOUR + SECOND, flight_no="4"),
        flight("cancelled-early", NOON + 2 * HOUR, (POINT - 6 * HOUR, {"status": "CANCELED"}), outcome="canceled",
               flight_no="5"),
        flight("cancelled-late", NOON + 3 * HOUR, (NOON - 10 * HOUR, {"status": "CANCELED"}), outcome="canceled",
               flight_no="6"),
        flight("vanished", NOON + 4 * HOUR, outcome="vanished", flight_no="7")]
    files = nights((START + 4 * HOUR, {row["flight_id"]: GIVEN for row, _ in cases}))
    found = read_from(files, *cases)
    assert [(s.key[3], s.y, s.at) for s in found] == [("in", 1, NOON), ("closed-to-the-second", 0, CLOSED)]


def test_each_half_is_scored_on_its_own_flights_and_chances():
    """A cancelled flight is scored for cancellations alone; one that flew, for both, by each half's own chance: a
    delay's, and a cancellation's at the 24-hour checkpoint."""
    flew = flight("a", late=75.0)
    cancelled = flight("b", NOON + HOUR, (NOON - 10 * HOUR, {"status": "CANCELED"}), outcome="canceled", flight_no="2")
    no_checkpoint = flight("c", NOON + 2 * HOUR, flight_no="3")
    files = Files({NIGHT: chance_file(NIGHT, delays={"a": GIVEN, "b": GIVEN, "c": GIVEN},
                                      cancellations={"a": OTHER, "b": OTHER})})
    cases = (flew, cancelled, no_checkpoint)
    assert [(s.key[3], s.y, *chances_of([s])) for s in read_from(files, *cases)] == [("a", 1, GIVEN), ("c", 0, GIVEN)]
    assert [(s.key[3], s.y, *chances_of([s])) for s in read_from(files, *cases, half="cancellations")] == [
        ("a", 0, OTHER), ("b", 1, OTHER)]
    for use in (lambda: read_from(files, flew, half="both"), lambda: closes_at("both", [], [], START),
                lambda: take("both", [one(0, NOON)], NOON, START, LAST)):
        with pytest.raises(ValueError, match="no half named 'both'"):
            use()


def cancelled(fid: str, sched: datetime, *hours: float, **kw) -> Case:
    """A flight the list showed as cancelled from the first of `hours` after its time (before it, a number below 0),
    back ON TIME from the second, cancelled again from the third."""
    words = ("CANCELED", "ON TIME")
    return flight(fid, sched, *((sched + h * HOUR, {"status": words[n % 2]}) for n, h in enumerate(hours)),
                  outcome="canceled" if len(hours) % 2 else "departed", **kw)


def test_which_flights_are_scored_for_cancellations():
    """A cancellation counts however late the list showed it (C7), and by the number's last word (C3). A flight that
    flew counts 0, an hour late too."""
    cases = [
        cancelled("a-day-before", NOON, -23.5),
        cancelled("after-its-time", NOON + HOUR, 1.5, flight_no="2"),
        cancelled("put-back-and-again", NOON + 2 * HOUR, -20, -10, -1, flight_no="3"),
        cancelled("put-back-and-flew", NOON + 3 * HOUR, -20, -10, flight_no="4"),
        flight("flew-late", NOON + 4 * HOUR, late=75.0, flight_no="5"),
        cancelled("closed-to-the-second", CLOSED, -2, flight_no="6"),
        # and these are out: listed as cancelled at its 24-hour point, though put back later; no known result; open
        cancelled("cancelled-at-the-point", NOON + 5 * HOUR, -25, -23, -2, flight_no="7"),
        flight("vanished", NOON + 6 * HOUR, outcome="vanished", flight_no="8"),
        cancelled("open", CLOSED + MINUTE, -2, flight_no="9")]
    files = Files({START + 4 * HOUR: chance_file(START + 4 * HOUR, cancellations={
        row["flight_id"]: GIVEN for row, _ in cases})})
    found = read_from(files, *cases, half="cancellations")
    assert [(s.key[3], s.y) for s in found] == [
        ("a-day-before", 1), ("after-its-time", 1), ("put-back-and-again", 1), ("put-back-and-flew", 0),
        ("flew-late", 0), ("closed-to-the-second", 1)]
    assert set(chances_of(found)) == {GIVEN}


def test_a_flight_of_two_numbers_is_cancelled_when_none_of_them_flew():
    """LO 155 and LY 9255 are one flight, read by LO 155's chances. At its 24-hour point LO 155 was listed as cancelled
    and LY 9255 was not, so the flight is in the row."""
    lo = cancelled("b-lo", NOON, -30, airline="LO", flight_no="155")
    files = Files({NIGHT: chance_file(NIGHT, cancellations={"a-ly": OTHER, "b-lo": GIVEN})})
    for partner, y in ((cancelled("a-ly", NOON, -5, flight_no="9255"), 1),
                       (flight("a-ly", outcome="vanished", flight_no="9255"), 1),
                       (flight("a-ly", flight_no="9255"), 0)):
        assert read_from(files, partner, lo, half="cancellations") == [
            Scored(("D", "ATH", NOON, "a-ly"), "LO", date(2027, 2, 10), NOON, y, *GIVEN)]
    assert read_from(files, lo, half="cancellations") == []  # alone, it was cancelled by then


def test_a_flight_is_read_by_its_lead_number():
    """LO 155 and LY 9255 are one flight, under LO (C8: the smaller number), whatever the order of their flight_ids.
    The delay is any of its numbers': here its partner's, LY 9255's, while the chances are LO 155's."""
    ly = flight("a-ly", flight_no="9255", late=60.0)
    lo = flight("b-lo", airline="LO", flight_no="155")
    found = read_from(nights((NIGHT, {"a-ly": OTHER, "b-lo": GIVEN})), ly, lo)
    assert found == [Scored(("D", "ATH", NOON, "a-ly"), "LO", date(2027, 2, 10), NOON, 1, *GIVEN)]


def test_every_file_is_read_once_oldest_first():
    """Five flights a day apart, each with a file an hour before its point, which gives every flight another figure;
    and two at one time, in the order of their keys."""
    cases = [flight(f"f{n}", NOON + n * DAY, flight_no=str(n)) for n in range(5)]
    files = Files({POINT + n * DAY - HOUR: chance_file(
        POINT + n * DAY - HOUR, {f"f{k}": Three(0.25, (n + 1) / 8, 0.125) for k in range(5)}) for n in (4, 3, 2, 1, 0)})
    found = read_from(files, *cases[::-1])
    assert [(s.key[3], s.model) for s in found] == [("f0", 0.125), ("f1", 0.25), ("f2", 0.375), ("f3", 0.5),
                                                    ("f4", 0.625)]
    assert files.opened == sorted(files.files) != list(files.files) and len(files.opened) == 5  # put in newest first
    pair = [flight("y", airport="VIE", flight_no="8"), flight("x", flight_no="9")]
    assert ids(read_from(nights((NIGHT, {"x": GIVEN, "y": GIVEN})), *pair)) == ["x", "y"]  # ATH before VIE
    # by their times first: the flight to VIE is two hours earlier, and a file comes between the two points
    pair = [flight("x", flight_no="9"), flight("y", NOON - 2 * HOUR, airport="VIE", flight_no="8")]
    found = read_from(nights((NIGHT, {"x": GIVEN, "y": GIVEN}), (POINT - HOUR, {"x": OTHER, "y": OTHER})), *pair)
    assert (ids(found), chances_of(found)) == (["y", "x"], [GIVEN, OTHER])


# --- when a half's test closes ---------------------------------------------------------------------

def one(n: int, at: datetime, y: int = 0, three: Three = Three(0.5, 0.5, 0.5), airline: str = "LY") -> Scored:
    """A scored flight, the n-th made up: `at` is its time as shown a day ahead."""
    return Scored(("D", "ATH", at, f"f{n:05}"), airline, (at + 2 * HOUR).date(), at, y, *three)


CLOSE = START + 50 * DAY


def thousand() -> list[Scored]:
    """1,000 delayed flights a minute apart, the last of them at CLOSE."""
    return [one(n, CLOSE - (999 - n) * MINUTE, 1) for n in range(1000)]


def test_the_delay_test_closes_after_42_days_and_1000_delayed_flights(any_machine):  # noqa: F811
    assert NEED["delays"] == (42, 1000)
    day_42 = START + 42 * DAY
    assert day_42 == datetime(2027, 3, 14, 22)  # 15 March, 00:00 in Israel
    enough = [one(n, START + 10 * DAY + n * MINUTE, 1) for n in range(1000)]  # all 1,000 by the eleventh day
    assert closes_at("delays", enough, [], START) is None
    assert closes_at("delays", [*enough, one(1000, day_42 - SECOND)], [], START) is None  # 41 days, 23:59:59
    assert closes_at("delays", [one(1002, day_42 + HOUR), one(1001, day_42), one(1000, day_42 - SECOND), *enough],
                     [], START) == day_42
    assert closes_at("delays", [*enough[:-1], one(999, day_42, 1)], [], START) == day_42  # the 1,000th at 42 days

    after = [one(n, day_42 + n * MINUTE, 1) for n in range(999)]
    more = [one(2000 + n, day_42 + DAY + n * MINUTE) for n in range(50)]  # not delayed
    assert closes_at("delays", [*after, *more], [], START) is None  # 999
    later = [one(999, day_42 + 2 * DAY, 1), one(3000, day_42 + 3 * DAY, 1)]
    assert closes_at("delays", [*after, *more, *later], [], START) == day_42 + 2 * DAY
    assert closes_at("delays", [*later[::-1], *more, *after[::-1]], [], START) == day_42 + 2 * DAY


def test_the_cancellation_test_needs_60_days_and_200():
    assert NEED["cancellations"] == (60, 200)
    day_60 = START + 60 * DAY
    cancelled = [one(n, day_60 + n * MINUTE, 1) for n in range(200)]
    assert closes_at("cancellations", cancelled, [], START) == day_60 + 199 * MINUTE
    assert closes_at("cancellations", cancelled[:-1], [], START) is None
    assert closes_at("cancellations", [one(n, day_60 - DAY + n * MINUTE, 1) for n in range(200)], [], START) is None
    assert closes_at("delays", cancelled, [], START) is None  # each half by its own count


def test_an_open_flight_at_or_before_the_close_holds_it_back():
    flights = thousand()
    assert closes_at("delays", flights, [], START) == CLOSE
    assert closes_at("delays", flights, [CLOSE + SECOND, CLOSE + DAY], START) == CLOSE
    assert closes_at("delays", flights, [CLOSE], START) is None
    assert closes_at("delays", flights, [CLOSE + DAY, START + DAY], START) is None
    assert closes_at("delays", random.Random(0).sample(flights, len(flights)), [], START) == CLOSE


def test_the_waiting_list_is_every_open_flight_since_the_start(any_machine):  # noqa: F811
    soon = LAST - 10 * HOUR  # 34 hours past its 24-hour point, and not closed for 38 hours yet
    cases = [
        # put off six hours, five hours before it was due: it waits at the time shown at its 24-hour point
        flight("at-the-start", soon, (soon - 5 * HOUR, {"sched_utc": soon + 6 * HOUR}), first=START, outcome="open",
               last_seen_at=LAST),
        flight("flew-yesterday", soon - DAY, first=START + SECOND, flight_no="2"),
        # LO 155 and LY 9255 are one flight. Until 20 hours before, LY 9255 showed a time two hours later, so it
        # passed its own 24-hour point two hours after LO 155 did. The flight waits once, at the earlier of the two
        flight("lot", soon - 3 * HOUR, first=START, airline="LO", flight_no="155", outcome="open", last_seen_at=LAST),
        flight("partner", soon - HOUR, (soon - 23 * HOUR, {"sched_utc": soon - 3 * HOUR}), first=START,
               flight_no="9255", outcome="open", last_seen_at=LAST),
        # and these do not wait: listed a second before the start; closed; not yet at its 24-hour point; and listed as
        # cancelled by then
        flight("before-the-start", soon + HOUR, first=START - SECOND, flight_no="3", outcome="open",
               last_seen_at=LAST),
        flight("closed", CLOSED, first=START, flight_no="4"),
        flight("two-days-ahead", LAST + 25 * HOUR, flight_no="5", outcome="open", last_seen_at=LAST),
        flight("cancelled-by-then", soon + 2 * HOUR, (soon - 30 * HOUR, {"status": "CANCELED"}), first=START,
               flight_no="6", outcome="canceled", last_seen_at=LAST)]
    assert waiting(*archive(*cases), START) == [soon - DAY, soon - 3 * HOUR, soon]
    assert waiting(*archive(*cases[::-1]), START) == [soon - DAY, soon - 3 * HOUR, soon]
    assert waiting(*archive(*cases), START - SECOND) == [soon - DAY, soon - 3 * HOUR, soon, soon + HOUR]
    assert waiting(*archive(*cases), START + SECOND) == [soon - DAY]


def test_the_verdict_reads_every_flight_up_to_the_close_and_none_after():
    at_it = [one(2000 + n, CLOSE, n % 2) for n in range(4)]
    after = [one(3000, CLOSE + SECOND, 1), one(3001, CLOSE + DAY, 1)]
    flights = [*after, *at_it, *thousand()]
    close = closes_at("delays", flights, [], START)
    v = take("delays", flights, close, START, LAST)
    assert close == CLOSE and (v.flights, v.happened, v.close) == (1004, 1002, CLOSE)
    # the night it runs does not change it
    grown = [*flights, one(4000, CLOSE + 2 * DAY, 1)]
    assert closes_at("delays", grown, [], START) == CLOSE and take("delays", grown, close, START, LAST) == v


def test_a_small_trial_from_the_model_to_the_verdict(monkeypatch):
    """With a bar of two delayed flights and no days, to follow a flight's time from the list to the verdict. The
    second flight was put off six hours, five hours before it was due: the test closes at its first time."""
    monkeypatch.setitem(trial.NEED, "delays", (0, 2))
    cases = [flight("a", late=60.0),
             flight("b", NOON + DAY, (NOON + 19 * HOUR, {"sched_utc": NOON + 30 * HOUR}), flight_no="2", late=90.0),
             flight("c", NOON + 2 * DAY, flight_no="3"),
             flight("d", LAST - 10 * HOUR, flight_no="4", outcome="open", last_seen_at=LAST)]
    model = archive(*cases)
    found = scored("delays", *model, nights((NIGHT, {fid: GIVEN for fid in "abcd"})), START)
    still_open = waiting(*model, START)
    close = closes_at("delays", found, still_open, START)
    assert (ids(found), still_open, close) == (["a", "b", "c"], [LAST - 10 * HOUR], NOON + DAY)
    assert closes_at("delays", found, [*still_open, NOON + DAY], START) is None
    v = take("delays", found, close, START, LAST)
    assert (v.flights, v.happened, v.close, v.start, v.board_time) == (2, 2, NOON + DAY, START, LAST)
    assert table(found, v.weather_kept).flights == 3  # the table goes on past the close


# --- a half's test on one night's model ------------------------------------------------------------

TAKEN_ON = {"model_build": "20270220T014013Z-0123abcd", "commit": "f53dcb5"}  # what a night adds before it stores one
GOOD, BAD = Three(blend=0.5, model=0.75, plain=0.625), Three(blend=0.5, model=0.125, plain=0.25)


def night_of(*cases: Case, last: datetime = LAST) -> chances.Moment:
    """The night whose newest list is from `last`, as the build and the trial both read a model."""
    return chances.moment(*archive(*cases, last=last)[:3])


def two_late_and_two_not() -> list[Case]:
    """LY 1 and LY 2 of the 10th an hour late, LO 3 of the 11th and LO 4 of the 12th on time."""
    return [flight("a", late=60.0), flight("b", NOON + HOUR, flight_no="2", late=60.0),
            flight("c", NOON + DAY, airline="LO", flight_no="3"),
            flight("d", NOON + 2 * DAY, airline="LO", flight_no="4")]


def files_for(late: Three, not_late: Three, **verdicts: bytes) -> Files:
    """One file, of the night before the 10th, with those delay chances for `two_late_and_two_not`."""
    return Files({NIGHT: chance_file(NIGHT, {"a": late, "b": late, "c": not_late, "d": not_late})}, verdicts)


def test_a_half_is_undecided_until_its_test_has_closed(monkeypatch):
    """With a bar of two delayed flights and no days. The night's own list closes the test, and nothing of a half that
    is undecided comes back."""
    monkeypatch.setitem(trial.NEED, "delays", (0, 2))
    cases, files = two_late_and_two_not(), files_for(GOOD, BAD)
    assert decide("delays", night_of(cases[0], *cases[2:]), files, START) is None  # one
    decided = decide("delays", night_of(*cases), files, START)
    found = scored("delays", *archive(*cases), files, START)
    assert decided == Decided(verdict=take("delays", found, NOON + HOUR, START, LAST), taken=True,
                              table=table(found, True))
    assert (decided.verdict.flights, decided.table.flights) == (2, 4)  # the table goes on past the close
    assert decided.verdict.passed and decided.verdict.weather_kept
    # a flight not yet closed whose time was at the close: the night waits for it, and one a day later does not
    for at, waits in ((NOON + HOUR, True), (NOON + DAY, False)):
        still_open = flight("e", at, (at - 5 * HOUR, {"sched_utc": LAST - HOUR}), flight_no="5", outcome="open",
                            last_seen_at=LAST)
        assert (decide("delays", night_of(*cases, still_open), files, START) is None) == waits
    # the other half has no chance in these files, and its own bar: neither half's answer hangs on the other's
    assert decide("cancellations", night_of(*cases), files, START) is None
    monkeypatch.setitem(trial.NEED, "cancellations", (0, 1))
    assert decide("cancellations", night_of(*cases), files, START) is None


def test_the_nights_own_verdict_is_the_one_it_stores(monkeypatch):
    """The pages of the night a verdict is taken and of every later one are built from the same reading of the same
    bytes."""
    monkeypatch.setitem(trial.NEED, "delays", (0, 2))
    now, files = night_of(*two_late_and_two_not()), files_for(GOOD, BAD)
    tonight = decide("delays", now, files, START)
    # which build it was taken on is for the night to say: the same lists and files give the same verdict on any
    assert (tonight.verdict.model_build, tonight.verdict.commit) == (None, None)
    named = replace(tonight.verdict, **TAKEN_ON)
    later = decide("delays", now, Files(files.files, {"delays": body(named)}), START)
    assert (tonight.taken, later.taken) == (True, False)
    assert later == replace(tonight, verdict=named, taken=False) and body(later.verdict) == body(named)
    # and it is of the types a stored one is read back in, whatever `take` gives
    exact = take("delays", scored("delays", *archive(*two_late_and_two_not()), files, START), NOON + HOUR, START, LAST)
    monkeypatch.setattr(trial, "take", lambda *args: replace(exact, se=1 / 3))
    assert decide("delays", now, files, START).verdict == replace(exact, se=0.333333333333)


def test_a_stored_verdict_stands(monkeypatch):
    """It is not taken again: not when the chance files would now give the other answer, and not when the test would no
    longer have closed. The table goes on by the model it kept."""
    monkeypatch.setitem(trial.NEED, "delays", (0, 2))
    cases = two_late_and_two_not()
    failed = replace(decide("delays", night_of(*cases), files_for(BAD, GOOD), START).verdict, **TAKEN_ON)
    assert not failed.passed and not failed.weather_kept
    assert decide("delays", night_of(*cases), files_for(GOOD, BAD), START).verdict.passed
    for now in (night_of(*cases), night_of(cases[0], *cases[2:])):
        files = files_for(GOOD, BAD, delays=body(failed))
        found = scored("delays", now.table, now.obs, now.snaps, now.flights, files, START)
        assert decide("delays", now, files, START) == Decided(failed, taken=False, table=table(found, False))
    # a flight still open does not hold back what is decided
    still_open = flight("e", NOON, (NOON - 5 * HOUR, {"sched_utc": LAST - HOUR}), flight_no="5", outcome="open",
                        last_seen_at=LAST)
    assert decide("delays", night_of(*cases, still_open), files_for(GOOD, BAD, delays=body(failed)), START) is not None


def test_a_stored_verdict_of_another_version_or_half_is_refused():
    """Its key names the version and the half; followed under another's name it would switch the wrong chance."""
    v = replace(rich(), **TAKEN_ON)
    assert stored_verdict("delays", body(v)) == v
    for half, stored in (("cancellations", body(v)), ("delays", body(replace(v, half="cancellations"))),
                         ("delays", body(replace(v, version="forecast-v2"))),
                         ("delays", body(replace(v, version="rehearsal"))), ("delays", b"61 of 217")):
        for read in (stored_verdict, lambda half, stored: decide(half, night_of(), Files({}, {half: stored}), START)):
            with pytest.raises(InputError, match=f"the stored verdict of forecast-v1 on {half}") as stop:
                read(half, stored)
            assert "217" not in str(stop.value)


def test_a_verdict_reads_back_with_or_without_the_build_it_was_taken_on():
    """`take` cannot know it, and nothing is decided by it: one stored without stands all the same, and is the night's
    to refuse, before the build (forecast_files.stored_verdicts)."""
    v = rich()
    assert (v.model_build, v.commit) == (None, None) and read_verdict(body(v)) == v
    named = replace(v, **TAKEN_ON)
    assert read_verdict(body(named)) == named and json.loads(body(named)) == json.loads(body(v)) | TAKEN_ON
    for stored in (v, named, replace(named, commit=None)):
        assert stored_verdict("delays", body(stored)) == stored
        assert decide("delays", night_of(), Files({}, {"delays": body(stored)}), START).verdict == stored


def test_the_three_parts_on_cancelled_flights(monkeypatch):
    """From the list to the verdict, with a bar of eight cancelled flights and no days. El Al's eight flights of the
    10th were cancelled and LOT's eight of the 11th flew, but for one of each: El Al's first flew and LOT's last was
    cancelled, an hour after its time."""
    monkeypatch.setitem(trial.NEED, "cancellations", (0, 8))
    ly = [cancelled(f"ly{n}", NOON + n * MINUTE, -3, flight_no=str(n)) for n in range(1, 8)]
    lo = [flight(f"lo{n}", NOON + DAY + n * MINUTE, airline="LO", flight_no=str(n), late=90.0) for n in range(7)]
    cases = [flight("ly0", flight_no="0"), *ly, *lo,
             cancelled("lo7", NOON + DAY + 7 * MINUTE, 1, airline="LO", flight_no="7"),
             flight("after", NOON + 2 * DAY, flight_no="8"),  # past the close
             flight("ahead", LAST - 10 * HOUR, flight_no="9", outcome="open", last_seen_at=LAST)]
    # with its weather number the model gives El Al's 0.75 and LOT's 0.25, without it 0.5 each; the blend 0.5 and 0.375
    given = {fid: Three(0.5, 0.75, 0.5) if fid.startswith("ly") else Three(0.375, 0.25, 0.5)
             for fid in (row["flight_id"] for row, _ in cases)}
    model = archive(*cases)
    # its delay chances say another thing, and are not read
    found = scored("cancellations", *model, Files({NIGHT: chance_file(
        NIGHT, dict.fromkeys(given, Three(0.125, 0.125, 0.125)), given)}), START)
    still_open = waiting(*model, START)
    close = closes_at("cancellations", found, still_open, START)
    assert (len(found), sum(s.y for s in found), still_open) == (17, 8, [LAST - 10 * HOUR])
    assert close == NOON + DAY + 7 * MINUTE  # the eighth cancelled flight's time, not when the list showed it
    assert closes_at("cancellations", found, [*still_open, close], START) is None
    v = take("cancellations", found, close, START, LAST)
    assert (v.half, v.flights, v.happened) == ("cancellations", 16, 8)
    # seven of each eight are 0.0625 off and one is 0.5625; without the weather number, 0.25 each
    assert v.weather == (0.125, 0.25) and v.weather_kept
    # part 1: El Al 7 of 8 where 6 were expected, LOT 1 of 8 where 2 were: the gaps are 1 and -1, and add up to 0
    assert (v.gaps, v.total) == ((0.0, 8 - 8 * 0.5 - 8 * 0.375), "fits")
    # part 2: the blend is 0.25 off for El Al's eight; for LOT's, 0.140625 for seven and 0.390625 for one
    assert v.errors == (0.125, 0.2109375) and v.error_lower and v.ahead == "model"
    # part 3: two places, shared by El Al's eight, seven of them cancelled, for the model and the blend alike
    assert (v.tenth_size, v.tenth, v.tenth_holds) == (2, (Fraction(7, 4), Fraction(7, 4)), True)
    assert v.passed and read_verdict(body(v)) == v
    # the table: the blend's sixteen and the model's, and the one flight past the close
    rows = table(found, v.weather_kept).rows
    assert rows[5] == (9, 1, 9, 1) and rows[6] == (8, 7, 8, 7) and table(found, True).flights == 17


# --- the verdict: the three parts, the weather and the luck ----------------------------------------

def made(*groups: tuple) -> list[Scored]:
    """Scored flights, from groups of (how many, airline, day of February 2027, y, the model's chance, the blend's)
    and, for a weather number that made a difference, a seventh: the model's chance without it."""
    out: list[Scored] = []
    for many, airline, day, y, model, blend, *plain in groups:
        for _ in range(many):
            at = datetime(2027, 2, day, 10) + len(out) * MINUTE
            out.append(Scored(("D", "ATH", at, f"f{len(out):04}"), airline, date(2027, 2, day), at, y, blend, model,
                              plain[0] if plain else model))
    return out


def verdict(*groups: tuple) -> Verdict:
    """The delay half's verdict on the groups. The other half's is the same but for its name, whatever it is."""
    flights = made(*groups)
    v, other_half = (take(half, flights, max(s.at for s in flights), START, LAST) for half in NEED)
    assert other_half == replace(v, half="cancellations")
    return v


def test_the_verdict_says_what_it_was_taken_from():
    flights = made((3, "LY", 9, 1, 0.75, 0.5), (5, "LO", 10, 0, 0.25, 0.5))
    v = take("delays", flights, flights[-1].at, START, LAST)
    assert (v.version, v.half, v.start, v.close, v.board_time) == ("forecast-v1", "delays", START, flights[-1].at, LAST)
    assert (v.flights, v.happened, v.tenth_size) == (8, 3, 1)
    assert take("cancellations", flights, flights[-1].at, START, LAST) == replace(v, half="cancellations")


def test_a_total_within_two_standard_errors_fits():
    """The gaps add up to 3 for El Al and 1 for LOT: a total of 4, whose standard error is their difference, 2, by
    both groupings. So the total is exactly two standard errors from zero, on either side."""
    under = verdict((4, "LY", 9, 1, 0.125, 0.0), (4, "LY", 9, 0, 0.125, 0.0),
                    (4, "LO", 10, 1, 0.5, 0.0), (4, "LO", 10, 0, 0.25, 0.0))
    assert (under.gaps, under.se, under.total) == ((4.0, 8.0), 2.0, "fits")
    over = verdict((4, "LY", 9, 0, 0.875, 0.0), (4, "LY", 9, 1, 0.875, 0.0),
                   (4, "LO", 10, 0, 0.5, 0.0), (4, "LO", 10, 1, 0.75, 0.0))
    assert (over.gaps, over.se, over.total) == ((-4.0, 8.0), 2.0, "fits")
    # well within: it fits though the blend's total is nearer
    within = verdict((4, "LY", 9, 1, 0.25, 0.5), (4, "LY", 9, 0, 0.25, 0.5),
                     (4, "LO", 10, 1, 0.75, 0.5), (4, "LO", 10, 0, 0.25, 0.5))
    assert (within.gaps, within.se, within.total) == ((2.0, 0.0), 2.0, "fits")


def beyond(blend: float) -> Verdict:
    """The gaps add up to 3 and 1.25: a total of 4.25 with a standard error of 1.75, so more than two of them."""
    return verdict((4, "LY", 9, 1, 0.125, blend), (4, "LY", 9, 0, 0.125, blend),
                   (4, "LO", 10, 1, 0.4375, blend), (4, "LO", 10, 0, 0.25, blend))


@pytest.mark.parametrize("blend, its_gap, total", [
    (0.0, 8.0, "nearer"), (0.78125, -4.5, "nearer"),  # the blend further off, on the same side and on the other
    (0.234375, 4.25, "neither"), (0.765625, -4.25, "neither"),  # as far off, on either side: equal does not count
    (0.25, 4.0, "neither"), (0.75, -4.0, "neither"), (0.5, 0.0, "neither")])  # the blend nearer
def test_a_total_beyond_them_passes_only_when_nearer_than_the_blends(blend, its_gap, total):
    v = beyond(blend)
    assert (v.gaps, v.se, v.total) == ((4.25, its_gap), 1.75, total)
    assert not v.passed or total == "nearer"


def test_the_larger_of_the_two_groupings_is_used():
    """Two airlines on two days of one week, two flights in each of the four. The gaps add up to 2."""
    # the days differ and the airlines do not: 3 and -1 by day, 1 and 1 by airline
    by_day = verdict((2, "LY", 9, 1, 0.25, 0.0), (2, "LY", 10, 0, 0.25, 0.0),
                     (2, "LO", 9, 1, 0.25, 0.0), (2, "LO", 10, 0, 0.25, 0.0))
    assert (by_day.gaps[0], by_day.se, by_day.total) == (2.0, 4.0, "fits")
    # the airlines differ and the days do not
    by_airline = verdict((2, "LY", 9, 1, 0.25, 0.0), (2, "LY", 10, 1, 0.25, 0.0),
                         (2, "LO", 9, 0, 0.25, 0.0), (2, "LO", 10, 0, 0.25, 0.0))
    assert (by_airline.gaps[0], by_airline.se, by_airline.total) == (2.0, 4.0, "fits")


def test_an_airline_is_grouped_by_the_week():
    """One airline on Saturday 6 February and on Sunday 7, the first day of the next week in Israel: two groups. By
    airline alone, or by weeks that start on Monday, they would be one, with no standard error."""
    assert (date(2027, 2, 6).isoweekday(), date(2027, 2, 7).isoweekday()) == (6, 7)
    v = verdict((4, "LY", 6, 1, 0.25, 0.0), (4, "LY", 7, 1, 0.75, 0.0))
    assert (v.gaps[0], v.se, v.total) == (4.0, 2.0, "fits")


@pytest.mark.parametrize("groups", [
    [(4, "LY", 9, 1, 0.25), (4, "LY", 9, 0, 0.25)],  # one airline on one day
    [(4, "LY", 9, 1, 0.25), (4, "LO", 9, 0, 0.25)],  # two airlines on one day
    [(4, "LY", 9, 1, 0.25), (4, "LY", 10, 0, 0.25)]],  # one airline on two days of one week
    ids=["one airline, one day", "two airlines, one day", "one airline, one week"])
def test_one_group_gives_no_standard_error_and_passes_only_as_nearer(groups):
    """The gaps add up to 2. Both groupings need two groups, as for the frozen record's own ranges."""
    nearer = verdict(*((*group, 0.0) for group in groups))  # the blend's gaps add up to 4
    assert (nearer.gaps, nearer.se, nearer.total) == ((2.0, 4.0), None, "nearer")
    assert nearer.lead[1:] == (None, None) and nearer.luck  # with no range, nothing shows it was more than luck
    no_nearer = verdict(*((*group, 0.25) for group in groups))
    assert (no_nearer.gaps, no_nearer.se, no_nearer.total) == ((2.0, 2.0), None, "neither")


# El Al's eight flights were all delayed and LOT's eight were not. The model gives them 0.75 and 0.25, an error of
# 0.0625 each. The blend is right about six of each eight and gives the other two 0.5: 4 errors of 0.25 in 16 flights,
# 0.0625 on average too.
LEVEL = [(6, "LY", 9, 1, 0.75, 1.0), (1, "LY", 9, 1, 0.75, 0.5), (1, "LY", 9, 1, 0.75, 0.5),
         (6, "LO", 10, 0, 0.25, 0.0), (2, "LO", 10, 0, 0.25, 0.5)]


def test_an_equal_average_error_fails():
    level = verdict(*LEVEL)
    assert level.errors == (0.0625, 0.0625) and not level.error_lower and level.ahead == "level"
    assert (level.total, level.tenth, level.tenth_holds) == ("fits", (2, 2), True)  # the other two parts pass
    assert not level.passed
    assert level.lead == (0.0, 0.0, 0.0) and level.luck
    # one flight better: 0.875 for a delayed flight is an error of 0.015625
    better = verdict((1, "LY", 9, 1, 0.875, 1.0), (5, "LY", 9, 1, 0.75, 1.0), *LEVEL[1:])
    assert better.errors == (0.0595703125, 0.0625) and better.error_lower and better.ahead == "model"
    assert (better.total, better.tenth, better.tenth_holds, better.passed) == ("fits", (2, 2), True, True)
    # one flight worse: 0.625 is an error of 0.140625
    worse = verdict((1, "LY", 9, 1, 0.625, 1.0), (5, "LY", 9, 1, 0.75, 1.0), *LEVEL[1:])
    assert worse.errors == (0.0673828125, 0.0625) and not worse.error_lower and worse.ahead == "blend"
    assert worse.total == "fits" and worse.tenth_holds and not worse.passed


def test_a_figure_decides_as_it_is_stored():
    """Cut to 12 significant digits first: a lead past the twelfth is no lead, or the page would say "passed" over two
    figures it prints alike."""
    def nudged(by: float) -> Verdict:  # the blend a little further off on one delayed flight
        return verdict(LEVEL[0], LEVEL[1], (1, "LY", 9, 1, 0.75, 0.5 - by), *LEVEL[3:])

    assert nudged(1e-13).errors == (0.0625, 0.0625) and nudged(1e-13).ahead == "level" and not nudged(1e-13).passed
    assert nudged(1e-9).errors == (0.0625, 0.0625000000625) and nudged(1e-9).ahead == "model" and nudged(1e-9).passed
    # the weather the same way: without it the error is higher past the twelfth digit alone
    hair = verdict((7, "LY", 9, 1, 0.75, 0.5, 0.75), (1, "LY", 9, 1, 0.75, 0.5, 0.75 - 1e-13),
                   (8, "LO", 10, 0, 0.25, 0.5, 0.25))
    assert hair.weather == (0.0625, 0.0625) and not hair.weather_kept


# 21 flights. The model gives one delayed flight 0.875 and four flights 0.75, three of them delayed; the 16 others,
# none delayed, 0.125. Its riskiest tenth is 3 flights: the first, and two places shared by the four tied, each of
# which counts as half a flight. So it holds 1 + 3 x 1/2 delayed flights.
TIED = [(1, "LY", 9, 1, 0.875), (3, "LY", 9, 1, 0.75), (1, "LY", 9, 0, 0.75), (16, "LO", 10, 0, 0.125)]


def tenth_against(*blends: float) -> Verdict:
    """The 21 flights, the blend's chances for the first five given one by one; 0.125 from it for the other 16."""
    first = [(1, "LY", 9, y, model, blend) for (many, _, _, y, model), blend in
             zip([group for group in TIED[:3] for _ in range(group[0])], blends)]
    return verdict(*first, (*TIED[3], 0.125))


def test_the_riskiest_tenth():
    # the blend's top three are two delayed flights and the one that was not
    fewer = tenth_against(0.875, 0.625, 0.125, 0.125, 0.75)
    assert (fewer.tenth_size, fewer.tenth, fewer.tenth_holds) == (3, (Fraction(5, 2), Fraction(2)), True)
    # the same chances from both: equal counts pass
    equal = tenth_against(0.875, 0.75, 0.75, 0.75, 0.75)
    assert (equal.tenth, equal.tenth_holds) == ((Fraction(5, 2), Fraction(5, 2)), True)
    # the blend's top three were all delayed: fewer fails, and that alone fails the model
    more = tenth_against(0.875, 0.75, 0.625, 0.125, 0.125)
    assert (more.tenth, more.tenth_holds) == ((Fraction(5, 2), Fraction(3)), False)
    assert (more.total, more.error_lower, more.passed) == ("fits", True, False)
    # every flight at one chance: each counts as 3 of 21, and 4 were delayed
    flat = verdict((4, "LY", 9, 1, 0.25, 0.25), (17, "LO", 10, 0, 0.25, 0.25))
    assert flat.tenth == (Fraction(4, 7), Fraction(4, 7))
    # 20 flights, so two places: four tied for them, one of the four delayed. It counts as half a flight
    half = verdict((1, "LY", 9, 1, 0.75, 0.75), (3, "LY", 9, 0, 0.75, 0.75), (16, "LO", 10, 0, 0.125, 0.125))
    assert (half.tenth_size, half.tenth) == (2, (Fraction(1, 2), Fraction(1, 2)))
    # a tie above the cut is taken whole: two tied for the first two of three places
    whole = verdict((2, "LY", 9, 1, 0.75, 0.75), (1, "LY", 9, 1, 0.5, 0.5), (18, "LO", 10, 0, 0.125, 0.125))
    assert whole.tenth == (3, 3)


def test_the_total_alone_can_fail_the_model():
    """Four delayed flights and four that were not, for each of two airlines on its own day. The model's gaps add up
    to 1 for each, so nothing wanders and the total of 2 does not fit; the blend's total is exact. The model's error is
    lower and its riskiest tenth holds two delayed flights to the blend's one."""
    v = verdict((4, "LY", 9, 1, 0.75, 0.5), (4, "LY", 9, 0, 0.0, 0.5),
                (4, "LO", 10, 1, 0.75, 0.5), (4, "LO", 10, 0, 0.0, 0.5))
    assert (v.gaps, v.se, v.total) == ((2.0, 0.0), 0.0, "neither")
    assert (v.errors, v.error_lower, v.tenth, v.tenth_holds) == ((0.03125, 0.25), True, (2, 1), True)
    assert not v.passed


@pytest.mark.parametrize("flights, size", [(1, 1), (9, 1), (10, 1), (11, 2), (20, 2), (21, 3), (100, 10), (101, 11)])
def test_a_tenth_is_rounded_up(flights, size):
    assert verdict((flights, "LY", 9, 0, 0.25, 0.25)).tenth_size == size


def test_the_weather_goes_first():
    """Eight delayed flights and eight not. With the weather number the model gives them 0.75 and 0.125, without it 0.5
    each, as the blend does."""
    kept = verdict((8, "LY", 9, 1, 0.75, 0.5, 0.5), (8, "LO", 10, 0, 0.125, 0.5, 0.5))
    assert kept.weather == (0.0390625, 0.25) and kept.weather_kept
    # the three parts are the model's with it: its gaps add up to 1, where without it they add up to 0
    assert (kept.gaps, kept.errors, kept.tenth) == ((1.0, 0.0), (0.0390625, 0.25), (2, 1))
    assert kept.passed
    # and so is the luck: the blend's error less the model's is 0.1875 a flight for the delayed and 0.234375 for the
    # others, 0.2109375 on average, with a standard error of 0.0234375
    assert kept.lead == (0.2109375, 0.1640625, 0.2578125) and not kept.luck
    # the other way round: higher with it, so the parts are the model's without it
    dropped = verdict((8, "LY", 9, 1, 0.5, 0.5, 0.75), (8, "LO", 10, 0, 0.5, 0.5, 0.125))
    assert dropped.weather == (0.25, 0.0390625) and not dropped.weather_kept
    assert (dropped.gaps, dropped.errors, dropped.tenth) == ((1.0, 0.0), (0.0390625, 0.25), (2, 1))
    assert dropped.passed
    # the luck too: read from the model with its weather number, which gives what the blend gives, it would be 0
    assert dropped.lead == (0.2109375, 0.1640625, 0.2578125) and not dropped.luck
    # a number that was 1 for every flight: equal, so it stays off
    calm = verdict((8, "LY", 9, 1, 0.75, 0.5), (8, "LO", 10, 0, 0.125, 0.5))
    assert calm.weather == (0.0390625, 0.0390625) and not calm.weather_kept
    # equal on other chances: without it the model is right about six delayed flights and gives two 0.5. Its gaps
    # then add up to -1, where with it they add up to 0
    tie = verdict((6, "LY", 9, 1, 0.75, 0.5, 1.0), (2, "LY", 9, 1, 0.75, 0.5, 0.5), (8, "LO", 10, 0, 0.25, 0.5, 0.25))
    assert tie.weather == (0.0625, 0.0625) and not tie.weather_kept
    assert (tie.gaps[0], tie.errors[0], tie.tenth[0]) == (-1.0, 0.0625, 2)


def test_the_lead_could_be_luck_when_its_range_takes_in_zero():
    """The blend's error less the model's is 0.75 a flight for El Al's four and 0.25 for LOT's: 0.5 on average, with a
    standard error of 0.25. So the range starts at zero exactly."""
    touches = verdict((4, "LY", 9, 1, 0.5, 0.0), (4, "LO", 10, 0, 0.0, 0.5))
    assert touches.errors == (0.125, 0.625) and touches.ahead == "model"
    assert touches.lead == (0.5, 0.0, 1.0) and touches.luck
    # 0.5625 a flight for LOT's: 0.65625 on average, and a standard error of 0.09375
    clear = verdict((4, "LY", 9, 1, 0.5, 0.0), (4, "LO", 10, 0, 0.0, 0.75))
    assert clear.lead == (0.65625, 0.46875, 0.84375) and not clear.luck and clear.ahead == "model"
    # the same the other way round, the blend ahead
    behind = verdict((4, "LY", 9, 1, 0.0, 0.5), (4, "LO", 10, 0, 0.5, 0.0))
    assert behind.lead == (-0.5, -1.0, 0.0) and behind.luck and behind.ahead == "blend"
    well_behind = verdict((4, "LY", 9, 1, 0.0, 0.5), (4, "LO", 10, 0, 0.75, 0.0))
    assert well_behind.lead == (-0.65625, -0.84375, -0.46875) and not well_behind.luck
    # zero inside the range
    inside = verdict((4, "LY", 9, 1, 0.5, 0.0), (4, "LO", 10, 0, 0.5, 0.0))
    assert inside.lead == (0.25, -0.75, 1.25) and inside.luck


def test_a_range_that_touches_zero_is_luck_in_the_figures_as_stored():
    """Tenths, which a computer does not hold exactly. None of the eight flights was delayed. To El Al's four the
    blend gave 0.3 and the model no chance: 0.09 a flight. To LOT's four the blend gave 0.2 and the model 0.1: 0.03. So
    the lead is 0.06 on average with a standard error of 0.03, and the range starts at zero. Worked out to the
    computer's last bits it would start a hair above zero; with the blend ahead, it would end a hair below."""
    ahead = verdict((4, "LY", 9, 0, 0.0, 0.3), (4, "LO", 10, 0, 0.1, 0.2))
    assert ahead.lead == (0.06, 0.0, 0.12) and ahead.luck and ahead.ahead == "model"
    behind = verdict((4, "LY", 9, 0, 0.3, 0.0), (4, "LO", 10, 0, 0.2, 0.1))
    assert behind.lead == (-0.06, -0.12, 0.0) and behind.luck and behind.ahead == "blend"
    # sixths, which 12 digits do not hold exactly. One of El Al's three flights gains 0.75 and one of LOT's three
    # 0.25; the other four gain nothing. The mean is 1/6 and twice its standard error is 1/6: both are stored as
    # 0.166666666667, where the standard error cut by itself and then doubled would come to 0.1666666666666
    sixth = verdict((1, "LY", 9, 1, 0.5, 0.0), (2, "LY", 9, 1, 1.0, 1.0),
                    (1, "LO", 10, 0, 0.0, 0.5), (2, "LO", 10, 0, 0.0, 0.0))
    assert sixth.lead == (0.166666666667, 0.0, 0.333333333334) and sixth.luck
    other_way = verdict((1, "LY", 9, 1, 0.0, 0.5), (2, "LY", 9, 1, 1.0, 1.0),
                        (1, "LO", 10, 0, 0.5, 0.0), (2, "LO", 10, 0, 0.0, 0.0))
    assert other_way.lead == (-0.166666666667, -0.333333333334, 0.0) and other_way.luck
    # a hair in the stored figures still counts: 0.201 from the blend for LOT's four and the range clears zero
    clear = verdict((4, "LY", 9, 0, 0.0, 0.3), (4, "LO", 10, 0, 0.1, 0.201))
    assert clear.lead[1] > 0 and not clear.luck
    # and the answer is the one the stored range gives
    for v in (ahead, behind, sixth, other_way, clear):
        assert v.luck == (v.lead[1] <= 0 <= v.lead[2])


# --- the accuracy table ----------------------------------------------------------------------------

def test_a_chance_on_an_edge_is_in_the_band_above():
    assert EDGES == (0.01, 0.02, 0.05, 0.10, 0.20, 0.50)

    def band(chance: float) -> int:
        rows = table([one(0, NOON, 1, Three(chance, chance, chance))], True).rows
        assert len(rows) == 7 and sum(map(sum, rows)) == 4
        return [row[0] for row in rows].index(1)

    chances_ = [0.0, 0.0099, 0.01, 0.0199, 0.02, 0.0499, 0.05, 0.0999, 0.1, 0.1999, 0.2, 0.4999, 0.5, 0.95]
    assert [band(chance) for chance in chances_] == [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6]


def test_the_table_counts_each_flight_for_the_blend_and_for_the_model():
    """For each band: the blend's flights and how many were delayed, then the model's. The model is the one the verdict
    kept."""
    flights = [one(0, NOON, 1, Three(blend=0.005, model=0.03, plain=0.3)),
               one(1, NOON, 0, Three(blend=0.15, model=0.03, plain=0.6))]
    nothing = (0, 0, 0, 0)
    assert table(flights, True) == Table(
        rows=((1, 1, 0, 0), nothing, (0, 0, 2, 1), nothing, (1, 0, 0, 0), nothing, nothing), flights=2)
    assert table(flights, False) == Table(
        rows=((1, 1, 0, 0), nothing, nothing, nothing, (1, 0, 0, 0), (0, 0, 1, 1), (0, 0, 1, 0)), flights=2)
    assert table(flights[::-1], True) == table(flights, True)
    assert table([], True) == Table(rows=(nothing,) * 7, flights=0)


def test_a_band_gives_nine_delayed_and_ten_as_they_are():
    """A band's share is printed from SHARE_FLOOR delayed flights on: 9 are under it and 10 are not."""
    flights = ([one(n, NOON, 1, Three(0.03, 0.3, 0.3)) for n in range(9)] + [one(9, NOON, 1, Three(0.3, 0.3, 0.3))]
               + [one(n, NOON, 0, Three(0.03, 0.3, 0.3)) for n in range(10, 30)])
    rows = table(flights, True).rows
    assert (rows[2], rows[5]) == ((29, 9, 0, 0), (1, 1, 30, 10))
    assert rows[2][1] < SHARE_FLOOR == 10 == rows[5][3]


# --- the verdict's file ----------------------------------------------------------------------------

def rich() -> Verdict:
    """A verdict with a part of a flight in its tenth."""
    return tenth_against(0.875, 0.625, 0.125, 0.125, 0.75)


def test_the_verdict_reads_back_and_prints_the_same(any_machine):  # noqa: F811
    v = rich()
    stored = body(v)
    assert read_verdict(stored) == v and body(read_verdict(stored)) == stored
    doc = json.loads(stored)
    assert list(doc) == sorted(f.name for f in fields(Verdict))
    assert (doc["start"], doc["close"], doc["board_time"]) == (
        "2027-01-31T22:00:00Z", "2027-02-10T10:20:00Z", "2027-02-20T01:30:00Z")
    assert (doc["version"], doc["half"], doc["flights"], doc["happened"]) == ("forecast-v1", "delays", 21, 4)
    assert (doc["tenth"], doc["tenth_size"], doc["tenth_holds"]) == (["5/2", "2"], 3, True)
    assert stored.isascii() and stored.endswith(b"}\n")
    for name in ("weather", "gaps", "errors", "lead", "tenth"):  # in the types it was taken in
        assert type(getattr(read_verdict(stored), name)) is tuple
    assert all(type(count) is Fraction for count in read_verdict(stored).tenth)
    # a figure is cut to 12 significant digits, so that a later night's sum cannot print another page
    odd = replace(v, se=1 / 3, weather=(2 / 3, 0.1 + 0.2), lead=(1e-17 / 3, None, None))
    again = read_verdict(body(odd))
    assert (again.se, again.weather) == (0.333333333333, (0.666666666667, 0.3))
    assert again.lead == (3.33333333333e-18, None, None)
    assert again != odd and body(again) == body(odd)
    none = replace(v, se=None)
    assert read_verdict(body(none)) == none


def test_the_bytes_do_not_hang_on_the_order_of_the_flights():
    """Every other flight was delayed. The model gives those 0.9 and the others 0.1, so its gaps all but cancel: 45 of
    1 - 0.9, which a computer holds as a hair under 0.1, and 45 of -0.1. Added up one by one, what is left of them
    hangs on the order."""
    shuffle = random.Random(11)
    flights = [Scored(("D", "ATH", NOON + (n // 3) * HOUR, f"f{n:03}"), "LY" if n % 3 else "LO",
                      date(2027, 2, 10 + n % 5), NOON + (n // 3) * HOUR, n % 2,
                      0.7 if n % 2 else 0.3, 0.9 if n % 2 else 0.1, (1 + n % 13) / 100) for n in range(120)]
    close = NOON + 29 * HOUR
    stored = body(take("delays", flights, close, START, LAST))
    doc = json.loads(stored)
    assert (doc["flights"], doc["happened"], doc["weather_kept"]) == (90, 45, True)
    assert 0 < abs(doc["gaps"][0]) < 1e-14
    for _ in range(5):
        again = shuffle.sample(flights, len(flights))
        assert body(take("delays", again, close, START, LAST)) == stored
        assert table(again, True) == table(flights, True)
    assert body(take("delays", flights[::-1], close, START, LAST)) == stored


LEFT_OUT = object()
UNREADABLE = {"empty": b"", "no JSON": b"61 of 217", "a list": b"[217]", "a number": b"217",
              "not UTF-8": b'"\xff\xfe 217"', "nested too deep": b"[" * 100_000}
# the stored verdict with these fields changed, left out or added
MISFITS: dict[str, dict[str, object]] = {
    "a field short": {"flights": LEFT_OUT}, "a field more": {"more": 217}, "a count as text": {"flights": "217"},
    "a count and a half": {"flights": 217.5}, "a count below zero": {"happened": -217},
    "yes for a count": {"tenth_size": True}, "a figure as text": {"errors": ["0.217", 0.61]},
    "one figure of two": {"gaps": [0.217]}, "three of two": {"weather": [0.217, 0.61, 0.61]},
    "no number": {"se": float("nan")}, "a number without end": {"errors": [0.217, float("inf")]},
    "a number past any float": {"se": 10 ** 400}, "a pair as text": {"gaps": "0.217, 0.61"},
    "a part over nothing": {"tenth": ["217/0", "2"]}, "a part not cut down": {"tenth": ["10/4", "2"]},
    "a part as a number": {"tenth": [2.5, 2]}, "a part in words": {"tenth": ["217 and a half", "2"]},
    "a time with no Z": {"start": "2027-01-31T22:00:00"}, "a time in Israel": {"start": "2027-02-01T00:00:00+02:00"},
    "a time with an offset and a Z": {"close": "2027-02-10T12:20:00+02:00Z"}, "a day alone": {"close": "2027-02-10Z"},
    "a time in words": {"board_time": "day 61"}, "a time as a number": {"board_time": 217},
    "another half": {"half": "both"}, "another total": {"total": "passed"}, "another lead": {"ahead": "nobody"},
    "yes as text": {"passed": "true"}, "yes as a number": {"luck": 1}, "no answer": {"weather_kept": None},
    "a lead of two": {"lead": [0.217, None]}, "a range in words": {"lead": [0.217, "none", "none"]},
    "a mean left out": {"lead": [None, 0.217, 0.61]}, "a version that is no text": {"version": 217},
    "a build that is no text": {"model_build": 217}, "a commit that is no text": {"commit": [217]},
    "no build": {"model_build": LEFT_OUT}, "no commit": {"commit": LEFT_OUT}}


def other(changes: dict[str, object]) -> bytes:
    doc = json.loads(body(rich())) | changes
    return json.dumps({name: value for name, value in doc.items() if value is not LEFT_OUT}).encode()


@pytest.mark.parametrize("stored", [*UNREADABLE.values(), *MISFITS.values()], ids=[*UNREADABLE, *MISFITS])
def test_a_verdict_in_another_form_is_refused_with_none_of_its_content(stored):
    assert read_verdict(other({})) == rich()  # written in one line, it reads the same
    refused_in_silence(read_verdict, stored if type(stored) is bytes else other(stored))


def test_a_verdict_keeps_no_time_with_an_offset_and_no_figure_that_is_none():
    """The publisher's times carry an offset, and a time written with one would not read back."""
    with pytest.raises(ValueError, match="naive UTC"):
        body(replace(rich(), board_time=LAST.replace(tzinfo=timezone.utc)))
    with pytest.raises(ValueError):
        body(replace(rich(), se=float("nan")))
