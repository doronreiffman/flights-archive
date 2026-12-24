"""The sentence checks (docs/nightly-site.md, "The sentence checks": the table and "What each check counts, exactly"):
four sentences on "How this works" rest on the data, and the build stops when one no longer holds, naming the
sentence and the counts it measured. Each stop's number is the owner's, set on 2026-12-10 (docs/nightly-site.md,
"Approved by me", item 3).

It reads only what the frozen modules return (counting's flights, rates' rows by way of blend's records) and the
flights table; it assigns to, wraps and patches nothing in them. Pure functions; model times are naive UTC.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from . import blend, counting

# Sentences 2 to 5, exactly as the site prints them (tests/test_timeline_sentences.py holds them to the page).
GUARDED: dict[int, str] = {
    2: "A flight that is already cancelled when it first shows up is almost never seen, so the table is about flights "
       "that reached the list normally.",
    3: "A flight number's own history is often short: one with 6 flights and none cancelled could be a flight that is "
       "never cancelled, or one that is cancelled a third of the time.",
    4: "Most departures show an expected time 15 to 59 minutes after the scheduled time.",
    5: "Then it's adjusted for how soon the flight leaves, because the closer a flight gets, the less likely it is to "
       "be cancelled.",
}
# Fewer counted flights than this, two weeks of a daily flight, is what sentence 3's check calls a short history. The
# first version's own weight is 14 too (blend.NUMBER_WEIGHT); this one stays when a new version leans by another.
SHORT_HISTORY = 14
TIME_LEFT_ROWS = (3, 24, 70)  # sentence 5's rows of the "from here" table, in hours: three well apart


@dataclass(frozen=True)
class Reading:
    """One check's result. `counts` is one pair (upper, lower) for sentences 2 to 4, and for sentence 5 three pairs
    (cancelled, flights), the 3-, 24- and 70-hour rows."""
    sentence: int
    counts: tuple[tuple[int, int], ...]
    holds: bool


class SentenceError(ValueError):
    """A guarded sentence no longer holds: the build stops."""


def _counted(flights_: list[counting.Flight]) -> list[counting.Flight]:
    """The flights behind the front page's total: closed, with a known result."""
    return [f for f in flights_ if f.closed and f.result != "unknown"]


def first_sight(flights_: list[counting.Flight], by_id: dict[str, dict]) -> Reading:
    """Sentence 2: of the counted flights, those every one of whose numbers already read CANCELED at its first
    listing, whatever the flight's result. Stops past 1 in 200."""
    counted = _counted(flights_)
    upper = sum(all(by_id[fid]["canceled_at_first_sight"] for fid in f.numbers) for f in counted)
    lower = len(counted)
    return Reading(2, ((upper, lower),), holds=not upper * 200 > lower)


def short_histories(records: blend.Records) -> Reading:
    """Sentence 3: of the flight pages (each key of `records.numbers`), those whose number has a short history: fewer
    than 14 flights with a known ending. Stops under 25%."""
    lower = len(records.numbers)
    upper = sum(t.flights < SHORT_HISTORY for t in records.numbers.values())
    return Reading(3, ((upper, lower),), holds=not upper * 4 < lower)


def _minutes(f: counting.Flight, by_id: dict[str, dict]) -> float | None:
    """A flight's expected time less its scheduled time, in minutes: the largest among its numbers that departed or
    landed, the reading blend.delayed takes for "an hour or more"; None when none of them has one."""
    flown = [by_id[fid]["est_minus_sched_min"] for fid in f.numbers
             if by_id[fid]["outcome"] in counting.OPERATED and by_id[fid]["est_minus_sched_min"] is not None]
    return max(flown, default=None)


def expected_band(flights_: list[counting.Flight], by_id: dict[str, dict]) -> Reading:
    """Sentence 4: of the closed departures that flew (the flights behind the departures' delay figure), those whose
    minutes are 15 to 59; one with no expected time stays in the lower count only. Stops under 55%."""
    flew = [f for f in flights_ if f.closed and f.result == "operated" and f.key[0] == "D"]
    minutes = [m for f in flew if (m := _minutes(f, by_id)) is not None]
    upper, lower = sum(15 <= m < 60 for m in minutes), len(flew)
    return Reading(4, ((upper, lower),), holds=not upper * 100 < lower * 55)


def time_left(airport: blend.Airport) -> Reading:
    """Sentence 5: the 3-, 24- and 70-hour rows each clear C8's floor, and their shares cancelled fall in order, the
    3-hour row's below the 24-hour row's and that below the 70-hour row's, compared in whole numbers by multiplying
    across. Stops when a row is below the floor or either comparison fails."""
    r3, r24, r70 = (airport.rows[h] for h in TIME_LEFT_ROWS)
    floor = all(r.clears_floor for r in (r3, r24, r70))
    falls = r3.cancelled * r24.flights < r24.cancelled * r3.flights
    falls_again = r24.cancelled * r70.flights < r70.cancelled * r24.flights
    return Reading(5, tuple((r.cancelled, r.flights) for r in (r3, r24, r70)), holds=floor and falls and falls_again)


def read(table: list[dict], flights_: list[counting.Flight], records: blend.Records) -> tuple[Reading, ...]:
    """Sentences 2, 3, 4 and 5, in that order, on the model's flights table, its flights
    (counting.flights(table, the last sighting)) and its records (blend.records)."""
    by_id = {r["flight_id"]: r for r in table}
    return (first_sight(flights_, by_id), short_histories(records), expected_band(flights_, by_id),
            time_left(records.airport))


def _counts(r: Reading) -> str:
    if r.sentence == 5:
        return "; ".join(f"{h} hours: {c} of {n}" for h, (c, n) in zip(TIME_LEFT_ROWS, r.counts))
    (upper, lower), = r.counts
    return f"{upper} of {lower}"


def check(readings: Iterable[Reading]) -> None:
    """SentenceError naming each sentence that no longer holds, its words and its counts; nothing when all hold."""
    failing = [r for r in readings if not r.holds]
    if failing:
        raise SentenceError("a sentence on \"How this works\" no longer holds, so the build stops "
                            "(docs/nightly-site.md, \"The sentence checks\"): "
                            + " | ".join(f"sentence {r.sentence}, \"{GUARDED[r.sentence]}\": {_counts(r)}"
                                         for r in failing))
