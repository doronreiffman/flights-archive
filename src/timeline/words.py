"""Every sentence and label of the site, and the time helpers they use (docs/site-redesign.md, "Words").

Pure functions from model values to text. Model times (`*_at`, `*_utc`) are naive UTC; the airport's times
(`*_local`) are Israel wall-clock as published. Ranges and lower bounds only: a notice is never a measured
moment, and no delay is shown under an hour (display.delayed_an_hour).
"""
from __future__ import annotations

import math
import string
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from typing import NamedTuple
from zoneinfo import ZoneInfo

from timeline.rates import Rate

ISRAEL = ZoneInfo("Asia/Jerusalem")

UNOFFICIAL = ("This site is unofficial: it isn't run by, connected to or approved by the Israel Airports Authority, "
              "data.gov.il or the State of Israel.")
SOURCE_SHORT = "Flight data: Israel Airports Authority, published on data.gov.il."
TIMES_NOTE = "All times are Israel time."
ESTIMATES = "The chances on this site are estimates from past flights, not promises."  # until the test has started
MEANS = "What the numbers mean"  # the footer's link to that section of how-it-works.html
MEANS_ANCHOR = "what-the-numbers-mean"
PLACEHOLDER = "[owner's wording]"  # the upload check refuses a site that still contains it
BUILT_BY = "Doron Reiffman (linkedin.com/in/doronreiffman)"
CODE_URL = "https://github.com/doronreiffman/flights-archive"
EXPECTED_NOTE = ("Expected times are the airport's own. Delays under an hour aren't counted, because the airport "
                 "doesn't say whether its time means leaving the gate or taking off.")
FINAL_NOTE = "“Final” and “not final” are the airport's own words. It doesn't explain them."
NOTICE_GIVEN = "Notice given"  # the column and phone label for a cancellation's notice, in lists

DEPARTED, LANDED, CANCELLED, UPCOMING, NO_NEWS_YET, UNKNOWN = (
    "DEPARTED", "LANDED", "CANCELLED", "UPCOMING", "NO NEWS YET", "UNKNOWN")
LABEL_ORDER = (DEPARTED, LANDED, CANCELLED, UPCOMING, NO_NEWS_YET, UNKNOWN)


def estimates(started: bool) -> str:
    """The footer's line on the chances: another once the test of the forecast model has `started`, since the model may
    use the weather (docs/forecast-model-words.md, W-mean-1)."""
    return "The chances on this site are estimates, not promises." if started else ESTIMATES


# --- times -----------------------------------------------------------------------------------------

def il_time(utc_naive: datetime) -> datetime:
    """A naive UTC value from the model, in Israel time. The UTC mark is explicit: a naive astimezone()
    would read the value in the machine's own zone (on an Israeli Mac, 18:04Z would stay 18:04)."""
    return utc_naive.replace(tzinfo=timezone.utc).astimezone(ISRAEL)


def clock(local: datetime, page_date: date | None) -> str:
    """HH:MM for a time on the page's date, with day and month for any other date (always, without a page date)."""
    return f"{local:%H:%M}" if local.date() == page_date else f"{local.day} {local:%b %H:%M}"


def hours(n: int) -> str:
    return "1 hour" if n == 1 else f"{n} hours"


def _down(minutes: float) -> int:
    """Whole hours rounded down: the lower end of a range (the spec's h(x, down))."""
    return math.floor(minutes / 60)


def _up(minutes: float) -> int:
    """Whole hours rounded up: the upper end of a range (h(x, up))."""
    return math.ceil(minutes / 60)


def _verb(direction: str) -> str:
    return "leave" if direction == "D" else "land"


# --- labels ----------------------------------------------------------------------------------------

def main_label(outcome: str, sched_utc_final: datetime, last_fetch: datetime) -> str:
    """The flight's one main label. Both times are the model's naive UTC: an Israel wall-clock scheduled time
    would turn 29 October's late-evening flights (23:30 to 23:55, last record 22:02 UTC) into UPCOMING."""
    match outcome:
        case "departed":
            return DEPARTED
        case "landed":
            return LANDED
        case "canceled":
            return CANCELLED
        case "open":
            return UPCOMING if sched_utc_final > last_fetch else NO_NEWS_YET
        case "gap" | "vanished" | "dropped":
            return UNKNOWN
    raise ValueError(f"unknown outcome {outcome!r}")


def label_note(f: dict, label: str, ahead: bool) -> str | None:
    """The line under a NO NEWS YET or UNKNOWN label (docs/site-redesign.md, "Labels"); `ahead` is whether the
    flight's day is still ahead of the last sighting, which adds a sentence to a vanished flight's."""
    if label == NO_NEWS_YET:
        return "Its time has passed, and the airport hasn't said how it ended."
    match f["outcome"]:
        case "gap":
            return "There's no record of how this flight ended."
        case "vanished":
            early = _down((f["sched_utc_final"] - f["last_seen_at"]).total_seconds() / 60)
            how = "less than an hour" if early < 1 else hours(early)  # Question 6g, never "0 hours"
            note = (f"The airport removed this flight {how} early without saying why. "
                    "It may have been cancelled or moved to another time.")
            return f"{note} Check with your airline." if ahead else note
        case "dropped":
            return "The airport removed this flight without saying why."
    return None


def changed_back(f: dict, label: str) -> str | None:
    """A line under the final label when the flight was marked cancelled, then back on."""
    if not f["uncanceled"]:  # NULL (cancelled from its earliest record on) counts as false
        return None
    if label == CANCELLED:
        return "Cancelled, back on, then cancelled again."
    return "Marked cancelled for a while, then back on."


def scheduled(direction: str, local: datetime, page_date: date | None) -> str:
    return f"scheduled to {_verb(direction)} at {clock(local, page_date)}"


def shows_expected(est: datetime | None, sched: datetime, label: str) -> bool:
    """Whether a day's time line says "landed around", "left around" or "expected" (and so needs EXPECTED_NOTE)."""
    if est is None:
        return False
    return label in (LANDED, DEPARTED) or (label in (UPCOMING, NO_NEWS_YET, UNKNOWN) and est != sched)


def time_line(direction: str, sched: datetime, est: datetime | None, label: str, page_date: date) -> str:
    """A day's time line, from Israel wall-clock times (docs/site-redesign.md, "Labels"). A day that landed or left
    shows both times, even when they are the same; a day with no final word shows the expected time when it differs
    from the scheduled one; no difference is computed on the line."""
    if not shows_expected(est, sched, label):
        return scheduled(direction, sched, page_date)
    if label in (LANDED, DEPARTED):
        said = "left" if direction == "D" else "landed"
        return f"scheduled {clock(sched, page_date)} · {said} around {clock(est, page_date)}"
    return f"scheduled {clock(sched, page_date)} · expected {clock(est, page_date)}"


# --- notice ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Notice:
    """How long before its scheduled time the airport's list already showed the flight as cancelled: the sentence
    for a flight page, and the short form for a list's "Notice given"."""
    sentence: str
    short: str


def _at_least(lo: float) -> str:
    """"Cancelled with at least 23 hours' notice." ("at least" always follows "with"); "1 hour's notice" for one."""
    h = _down(lo)
    return f"Cancelled with at least {h} hour's notice." if h == 1 else f"Cancelled with at least {h} hours' notice."


def notice(f: dict) -> Notice | None:
    """The notice table of docs/site-redesign.md ("Notice"), in order; the first matching rule wins, so each condition
    leaves out what an earlier rule already took. `lo` is from the first record showing the flight cancelled to its
    scheduled time, `hi` from the record before that (None when the earliest record already showed it cancelled)."""
    if f["outcome"] != "canceled":
        return None
    lo, hi, censored = f["cancel_lead_min"], f["cancel_lead_max_min"], f["cancel_lead_censored"]
    gap = "(There's a gap in the records then.)"
    if hi is None:
        if lo >= 60:  # rule 1
            return Notice(f"{_at_least(lo)} It was already cancelled when it first appeared.", f"{_down(lo)}+ hours")
        return Notice("How much notice is unknown: it was already cancelled when it first appeared.", "unknown")
    if hi < 0 and not censored:  # a non-censored range is at most an hour wide; -hi is its nearer end
        should = f"it should have {'left' if f['direction'] == 'D' else 'landed'}"
        if -lo < 60:
            amount = "less than an hour"
        elif -hi < 120:
            amount = "about an hour"
        else:
            amount = f"about {hours(_down(-hi))}"
        return Notice(f"Cancelled with no notice: it was marked cancelled {amount} after {should}.", "none")
    if hi < 0:
        return Notice("Cancelled with no notice: it was only marked cancelled after its scheduled time. " + gap, "none")
    if censored and lo >= 60:
        return Notice(f"Cancelled between {_down(lo)} and {hours(_up(hi))} before its scheduled time. {gap}",
                      f"{_down(lo)} to {hours(_up(hi))}")
    if censored and lo >= 0:
        return Notice(f"Cancelled up to {hours(_up(hi))} before its scheduled time. {gap}",
                      f"up to {hours(_up(hi))}")
    if censored:
        return Notice("How much notice is unknown: there's a gap in the records then.", "unknown")
    if lo >= 60:
        return Notice(_at_least(lo), f"{_down(lo)}+ hours")
    if lo >= 0 and hi < 60:
        return Notice("Cancelled less than an hour before its scheduled time.", "under an hour")
    if lo >= 0:
        return Notice("Cancelled about an hour before its scheduled time.", "about an hour")
    return Notice("Cancelled around its scheduled time.", "almost none")


# --- what changed ----------------------------------------------------------------------------------

# The airport's status words, lower case; "final" and "not final" quoted: the airport does not define them.
STATUS_WORDS = {"ON TIME": "on time", "NOT FINAL": "“not final”", "FINAL": "“final”", "DELAYED": "delayed",
                "LANDING": "landing", "LANDED": "landed", "DEPARTED": "departed", "CANCELED": "cancelled",
                "EARLY": "early"}


def _status(status: str) -> str:
    return STATUS_WORDS.get(status, status.lower())


def _cancelled(o: dict) -> bool:
    return "status" in o["changed_fields"] and o["status"] == "CANCELED"


def _listed(o: dict, page_date: date, resumes: frozenset[datetime]) -> str:
    """The first line's left column: when the flight was first on the list, with the date when it is not the page's.
    "Already on the list" when the record is in the records' first list or the first list after a hole (`resumes`):
    the flight was on the airport's list before the records could see it, so "first on the list" would be untrue."""
    local = il_time(o["observed_at"])
    when = f"at {local:%H:%M}" if local.date() == page_date else f"on {local.day} {local:%b} at {local:%H:%M}"
    return f"{'Already' if o['observed_at'] in resumes else 'First'} on the list {when}"


def _earliest(o: dict, direction: str, page_date: date) -> str:
    """What the earliest record has; empty values left out (the model keeps empty desks and zone as '').
    "Already cancelled": the time beside it is when the record was made, never a cancellation time."""
    parts = ["already cancelled" if o["status"] == "CANCELED" else _status(o["status"])]
    if o["est_local"] is not None and o["est_local"] != o["sched_local"]:
        parts.append(f"expected to {_verb(direction)} at {clock(o['est_local'], page_date)}")
    if o["terminal"] is not None:
        parts.append(f"terminal {o['terminal']}")
    if o["counters"]:
        parts.append(f"check-in desks {o['counters']}")
    if o["zone"]:
        parts.append(f"zone {o['zone']}")
    return ", ".join(parts)


def _change(o: dict, before: dict, direction: str, page_date: date) -> str | None:
    """A record's changes, after the record `before` it; None when only the Hebrew status or a name's spelling
    changed. A retime's expected time is said only when it differs from the new scheduled time."""
    changed, retime = o["changed_fields"], o["change_kind"] == "retime"
    parts = []
    if retime:
        parts.append(f"moved to a new scheduled time: {clock(before['sched_local'], page_date)} → "
                     f"{clock(o['sched_local'], page_date)}")
    if _cancelled(o):
        parts.append("cancelled")
    if "est_local" in changed and not (retime and o["est_local"] == o["sched_local"]):
        parts.append(f"expected to {_verb(direction)} at {clock(o['est_local'], page_date)} instead"
                     if o["est_local"] is not None else "no expected time")
    if "status" in changed and not _cancelled(o):
        parts.append(f"status {_status(o['status'])}")
    if "terminal" in changed:
        parts.append(f"terminal {o['terminal']}" if o["terminal"] is not None else "no terminal")
    if "counters" in changed:
        parts.append(f"check-in desks {o['counters']}" if o["counters"] else "no check-in desks")
    if "zone" in changed:
        parts.append(f"zone {o['zone']}" if o["zone"] else "no check-in zone")
    if not parts:
        return None
    text = ", ".join(parts)
    return text[0].upper() + text[1:]


def cancel_split(text: str) -> tuple[str, str, str] | None:
    """A change line's text around the word that says the flight was cancelled, for the sheet's red
    (docs/site-redesign.md, "Look A"): _change writes it as a part of its own, first ("Cancelled", "Cancelled, terminal
    3") or after a move
    ("Moved to a new scheduled time: 30 Oct 23:30 → 01:10, cancelled"). (before, word, after), which join back to the
    text; None for a line with no cancellation, the earliest record's "already cancelled" among them."""
    parts = text.split(", ")
    at = 0 if parts[0] == "Cancelled" else 1 if parts[1:2] == ["cancelled"] else None
    if at is None:
        return None
    return "".join(f"{p}, " for p in parts[:at]), parts[at], "".join(f", {p}" for p in parts[at + 1:])


def change_lines(obs: list[dict], direction: str, page_date: date, gap_hours: float,
                 resumes: frozenset[datetime]) -> list[tuple[str, str]]:
    """What changed, oldest first: (left column, text) for the earliest record and each record that changed
    something shown. The earliest record's left column says when the flight was first on the list, or "already"
    on it when its time is one of `resumes` (the model's naive UTC: the records' first list and each hole's end,
    as build.render gives them). Every other left column is the record's time when it came within `gap_hours` of
    the flight's previous appearance (`prev_observed_at`: an appearance with no change is not a line, so this can
    be later than the previous line), else "Between" that appearance and the record. A cancellation is always a
    range."""
    lines = []
    for i, o in enumerate(obs):
        seen = clock(il_time(o["observed_at"]), page_date)
        if o["change_kind"] == "first":
            lines.append((_listed(o, page_date, resumes), _earliest(o, direction, page_date)))
            continue
        text = _change(o, obs[i - 1], direction, page_date)
        if text is None:
            continue
        after = o["prev_observed_at"]
        if _cancelled(o) or o["observed_at"] - after > timedelta(hours=gap_hours):
            lines.append((f"Between {clock(il_time(after), page_date)} and {seen}", text))
        else:
            lines.append((seen, text))
    return lines


# --- a count as written, with thousands separators ("6,115") ----------------------------------------

def _n(x: int) -> str:
    return f"{x:,}"


# --- other numbers of one flight (docs/flight-lookup.md, "Flight page: other situations") -----------------------

ALSO_SOLD = "Also sold as"  # then the partners' numbers, linked, and SAME_PLANE
SAME_PLANE = "(probably the same plane)."
_TWIN = {"departed": ("This number was cancelled, but the flight probably left as", "."),
         "landed": ("This number was cancelled, but the flight probably landed as", "."),
         "is still listed": ("This number is marked cancelled, but the flight is probably still on, as", "."),
         "has no news yet": ("This number was cancelled, but the flight may have gone ahead as", ".")}  # Question 6h


def twin(verb: str) -> tuple[str, str]:
    """The twin line's words before and after the linked numbers, for what the flight's other numbers did
    (flights.others: "departed", "landed", "is still listed" ahead of their time or "has no news yet")."""
    return _TWIN[verb]


# --- numbers (docs/flight-lookup.md, "Words": How numbers are written) --------------------------------------------

def pct1(k: int, n: int) -> str:
    """k of n as a percentage to one decimal, halves up, worked in integers so that 3 of 2,000 is 0.2%, not the
    float's 0.1% (the table, the tiles)."""
    tenths = (2000 * k + n) // (2 * n)
    return f"{tenths // 10}.{tenths % 10}%"


def average(k: int, n: int) -> str:
    """"under 1%" below 1%, else the table's one decimal (the all-airlines figures, the total's sentence)."""
    return "under 1%" if 100 * k < n else pct1(k, n)


def about(x: float) -> str:
    """A share as a chance: "under 1%" below 0.01, else "about N%", whole, halves up; never "0%". The percentage is
    read to nine decimals first, past float noise, at the 1% edge as at the halves: an exact 1% the float holds as
    0.009999999999999998 reads "about 1%"."""
    percent = round(x * 100, 9)
    return "under 1%" if percent < 1 else f"about {math.floor(percent + 0.5)}%"


def _outward(one_in: float, up: bool) -> str:
    tenths = round(1000 / one_in, 6)  # the end's share in tenths of a percent, past float noise
    tenths = math.ceil(tenths) if up else math.floor(tenths)
    return f"{tenths // 10}.{tenths % 10}%"


def pct_range(rate: Rate) -> str | None:
    """"1.7% (between 1.1% and 2.9%)": one decimal, the ends outward; None below the floor and for a rate with no
    range (every flight in it cancelled)."""
    if not rate.clears_floor or rate.one_in_from is None or rate.one_in_to is None or rate.one_in is None:
        return None
    return (f"{pct1(rate.cancelled, rate.flights)} (between {_outward(rate.one_in_to, False)} "
            f"and {_outward(rate.one_in_from, True)})")


def _fill(text: Callable[[str], str], template: str, **names: str) -> str:
    """A sentence whose fixed words go through `text` and whose names (already marked by `data`) stand as given:
    the views pass html.escape and views.d, the tests the identity."""
    out = []
    for literal, field, _, _ in string.Formatter().parse(template):
        out.append(text(literal))
        if field is not None:
            out.append(names[field])
    return "".join(out)


def _flights(n: int) -> str:
    return "1 flight" if n == 1 else f"{_n(n)} flights"


def _day_month(day: date) -> str:
    return f"{day.day} {day:%B}"


# --- the front page: the table and the total ---------------------------------------------------------------------

TABLE_HEADING = "Chance of cancellation, by how soon you fly"
TABLE_COLUMNS = ("Your flight is…", "Chance it's cancelled")
NOT_ENOUGH = "Not enough flights yet"
ROW_NAMES = {70: "3 days away", 48: "2 days away", 24: "1 day away", 12: "12 hours away", 6: "6 hours away",
             3: "3 hours away"}
DELAY_LEAD = "Chance of a delay of an hour or more:"


def table_first(first: str, last: str) -> str:
    return f"If your flight is still on 3 days before, there's about a {first} chance it gets cancelled. By 3 hours before, it's {last}."


def under_table(mean_flights: int, since: date) -> str:
    return (f"These are averages for all airlines, from about {_n(mean_flights)} flights since {_day_month(since)}. "
            "A delayed flight still counts as “still on”.")


def delay_line(departures: float, arrivals: float) -> str:
    """"about 8% for departures and 5% for arrivals": the second "about" is dropped after a first one."""
    first, second = about(departures), about(arrivals)
    if first.startswith("about "):
        second = second.removeprefix("about ")
    return f"{first} for departures and {second} for arrivals. It's about the same however soon you fly."


def total_tiles(rate: Rate) -> list[tuple[str, str]]:
    """(figure, label) per tile; the third tile is the percentage alone, so its label is empty. Below the floor
    there are two tiles."""
    tiles = [(_n(rate.flights), "flights"), (_n(rate.cancelled), "cancelled")]
    if rate.clears_floor:
        tiles.append((pct1(rate.cancelled, rate.flights), ""))
    return tiles


def total_sentence(rate: Rate, since: date) -> str:
    were = "was" if rate.cancelled == 1 else "were"
    first = f"Since {_day_month(since)}, {_n(rate.cancelled)} of {_n(rate.flights)} flights at Ben Gurion {were} cancelled"
    if rate.clears_floor:
        return f"{first} ({average(rate.cancelled, rate.flights)})."
    return f"{first}. Not enough flights yet for a percentage."


def late_line(late: int, cancelled: int) -> str | None:
    if late == 0:
        return None
    return (f"Some flights (at least {_n(late)} of the {_n(cancelled)}) were only marked cancelled after their "
            "scheduled time had passed.")


def left_out(n: int) -> str | None:
    if n == 0:
        return None
    if n == 1:
        return "1 flight is left out because there's no record of how it ended."
    return f"{_n(n)} flights are left out because there's no record of how they ended."


# --- the front page: the search, the introduction and the headings (docs/site-redesign.md, "Front page") ---------

TITLE = "Will It Fly? Tel Aviv airport (Ben Gurion), unofficial"  # the browser tab and a shared link
FIND_LABEL = "Find your flight"  # the label over the box
SEARCH_HINT = "Flight number or city, like LY 001 or Paris"  # in the box
FIND_HINT = "Your flight number is on your ticket or booking email."  # under the box
FIND_OFF = ("To find your flight, ", "pick its day below", ".")  # without scripts, in the box's place; the middle links
STORY_HEADING = "A recent cancellation, step by step"
RECENT_HEADING = "Recent cancellations"
ALL_CANCELLED = "All cancelled flights"  # the link under the recent cancellations
CHART_HEADING = "Flights each day"
PICK_A_DAY = "Pick a day:"  # over the list of every day


def intro(since: date, weather: bool = False) -> str:
    """The introduction under the search; `since` is the Israel date of the records' first list, `weather` whether one
    of the site's chances uses the weather (docs/forecast-model-words.md, W-page-24)."""
    return ("Look up your flight to see the chance it's cancelled or delayed an hour or more. Based on every flight at "
            f"Ben Gurion Airport since {_day_month(since)}{', and on the weather expected' if weather else ''}.")


def description() -> str:
    """The front page's description, not shown on the page; read when the page is built, the built-by wording in the
    design's "[owner's wording]", and one full stop whatever that wording ends with."""
    return ("Look up a flight at Ben Gurion Airport to see the chance it's cancelled or delayed an hour or more. "
            f"Unofficial. Built by {BUILT_BY.removesuffix('.')}.")


# --- the flight page: the headline, "Worked out from", the lines in smaller type ---------------------------------

def headline(cancel: float, delay: float | None, ahead: bool) -> tuple[tuple[str, str], ...]:
    """(label, figure) for the cancellation and then the delay, left out when there is no chance of one to give
    (`delay` None); without a flight ahead both say "its next flight"."""
    it = "it's" if ahead else "its next flight is"
    cancelled = (f"Chance {it} cancelled:", about(cancel))
    return (cancelled,) if delay is None else (cancelled, (f"Chance {it} delayed an hour or more:", about(delay)))


@dataclass(frozen=True)
class History:
    """A number's or an airline's counted flights. `week` is the first and last Israel day of a bad week: set when
    two or more of its cancelled flights all fall within 7 days."""
    name: str
    flights: int
    cancelled: int
    delayed: int
    week: tuple[date, date] | None


@dataclass(frozen=True)
class Worked:
    """One of a page's "Worked out from" lines, and whether it already gives the number's and the airline's bad-week
    dates."""
    text: str
    names_number_week: bool
    names_airline_week: bool


MOSTLY_BELOW_NUMBER, MOSTLY_BELOW_AIRLINE = 14, 100  # fewer counted flights than this: the next record leads


def _all_in(week: tuple[date, date]) -> str:
    first, last = week
    if first == last:
        return f"all on {_day_month(first)}"
    if (first.year, first.month) == (last.year, last.month):
        return f"all between {first.day} and {_day_month(last)}"
    return f"all between {_day_month(first)} and {_day_month(last)}"


def _were_cancelled(h: History) -> str:
    if h.flights == 1:
        return "its 1 flight was cancelled" if h.cancelled else "its 1 flight was not cancelled"
    if h.cancelled == 0:
        return f"none of its {_n(h.flights)} flights was cancelled"
    if h.cancelled == 1:
        return f"1 of its {_n(h.flights)} flights was cancelled"
    return f"{_n(h.cancelled)} of its {_n(h.flights)} flights were cancelled"


def possessive(name: str) -> str:
    """The ending a name takes: a bare apostrophe after a lowercase "s" ("British Airways'"), else 's ("SAS's")."""
    return "'" if name.endswith("s") else "'s"


def _airlines(spoken: str | None, what: str, text: Callable[[str], str], data: Callable[[str], str]) -> str:
    """What belongs to an airline: "Lufthansa's history", "its airline's departures", or "Lufthansa's" alone."""
    after = f" {what}" if what else ""
    if not spoken:
        return text(f"its airline's{after}")
    return _fill(text, "{s}" + possessive(spoken) + after, s=data(spoken))


def _whose(spoken: str | None, text: Callable[[str], str], data: Callable[[str], str]) -> str:
    return _airlines(spoken, "history", text, data)


def worked_out(number: History, airline: History, spoken: str | None, ahead: bool, listed_since: bool,
               text: Callable[[str], str] = str, data: Callable[[str], str] = str) -> Worked:
    """The first version's line (the blend's), in the form docs/flight-lookup.md picks: a number with 14 counted flights
    or more leads; below that its airline does ("mostly from"), and below 100 flights of its own, all airlines. It
    serves both chances until a half has passed its test, and then the cancellation alone (`worked_line`). `spoken` is
    the airline's spoken name, None for "its airline"; `listed_since` is whether a flight of the number is
    scheduled after its last cancelled one and was still on the airport's list after that one's time."""
    num = data(number.name)
    if number.flights >= MOSTLY_BELOW_NUMBER:
        whose = _whose(spoken, text, data)
        if number.week is not None:
            line = text(f"Worked out from this flight's history: {_n(number.cancelled)} of its {_n(number.flights)} "
                        f"flights were cancelled, {_all_in(number.week)}.")
            if ahead:
                line += text(" Also from ") + whose + text(", and how soon it leaves.")
            elif not listed_since:
                line += text(" It hasn't been on the airport's list since.")
            return Worked(line, True, False)
        line = text(f"Worked out from this flight's history ({_were_cancelled(number)})")
        if ahead:
            return Worked(line + text(", ") + whose + text(", and how soon it leaves."), False, False)
        return Worked(line + text(" and ") + whose + text("."), False, False)
    have = "has no flights so far" if number.flights == 0 else f"has only {_flights(number.flights)} so far"
    if airline.flights < MOSTLY_BELOW_AIRLINE:
        if number.flights == 0 and airline.flights == 0:
            return Worked(_fill(text, "Worked out from all airlines at Ben Gurion, because {n} and its airline have "
                                      "no flights so far.", n=num), False, False)
        return Worked(_fill(text, "Worked out mostly from all airlines at Ben Gurion, because {n} {have} and its "
                                  "airline only {a}.", n=num, have=text(have), a=_n(airline.flights)), False, False)
    who = data(spoken or airline.name)
    first = _fill(text, "Worked out mostly from {p}, because {n} {have}.", p=_whose(spoken, text, data), n=num, have=text(have))
    if airline.cancelled == 0:
        second = text(" ") + who + text(f" cancelled none of its {_n(airline.flights)} flights.")
    else:
        tail = f", {_all_in(airline.week)}" if airline.week is not None else ""
        second = text(" ") + who + text(f" cancelled {_n(airline.cancelled)} of its {_n(airline.flights)} flights{tail}.")
    return Worked(first + second, False, airline.week is not None)


def so_far(h: History, with_week: bool, text: Callable[[str], str] = str,
           data: Callable[[str], str] = str) -> tuple[str, str]:
    """(bold part, rest) of a "so far" line; `with_week` adds the bad week's dates to the cancelled count."""
    cancelled = "none cancelled" if h.cancelled == 0 else f"{_n(h.cancelled)} cancelled"
    if with_week and h.week is not None and h.cancelled:
        cancelled += f", {_all_in(h.week)}"
    delayed = ("none delayed an hour or more" if h.delayed == 0
               else f"{_n(h.delayed)} delayed an hour or more")
    return _fill(text, "{n} so far:", n=data(h.name)), text(f"{_flights(h.flights)} · {cancelled} · {delayed}")


def partner(number: str, lead: str, spoken: str, text: Callable[[str], str] = str,
            data: Callable[[str], str] = str) -> str:
    """The line above an airline's "so far" line on the page of a number sold with another airline's flight."""
    return _fill(text, "{a} is also sold as {b}, so the numbers here are worked out from {s}" + possessive(spoken)
                 + " history.",
                 a=data(number), b=data(lead), s=data(spoken))


STRETCH_NAMES = {70: "2 to 3 days", 48: "1 to 2 days", 24: "12 to 24 hours", 12: "6 to 12 hours", 6: "3 to 6 hours",
                 3: "less than 3 hours"}


def all_airlines(h: int | None, cancel: str, delay: str, direction: str) -> tuple[str, str]:
    """(bold part, rest) of the all-airlines line: `h` is the checkpoint of the stretch, None without a time left;
    `cancel` and `delay` are the figures as written ("under 1%", "1.6%", "about 5%")."""
    when = "" if h is None else f", {STRETCH_NAMES[h]} before a flight"
    of = "departures" if direction == "D" else "arrivals"
    return (f"All airlines at Ben Gurion{when}:", f"{cancel} cancelled · {delay} of {of} delayed an hour or more")


# --- a line for each chance, once a half's new version holds its slot (docs/forecast-model-words.md, W-page) ------

LEAD_WORDS = {"cancellations": "Cancellation:", "delays": "Delay:"}  # by half, in the order the lines stand


@dataclass(frozen=True)
class Basis:
    """What one line says a chance was worked out from: every fact its words are given."""
    half: str  # "delays" or "cancellations"
    new: bool  # whether the chance comes from the half's new version, or still from the first
    leads: str  # whose history it rests on most: "number", "airline", "airport" (all flights) or "mix"
    number: History  # the flights that chance counts: for a delay, those that flew
    airline: History
    spoken: str | None  # the airline's spoken name; None for "its airline"
    second: str  # named after the number's own history when that leads: "airline" or "airport"
    direction: str
    since: date  # the first record's day
    upto: datetime | None  # naive UTC: the flights of a new cancellation chance are counted up to then
    ahead: bool  # the form with a flight ahead
    listed_since: bool  # as for worked_out, from the last cancelled flight this chance counts


def counted_to(upto: datetime) -> str:
    """The moment flights are counted up to, naive UTC, as a line says it in Israel time: "early on 21 December" before
    06:00, since most of that day is not counted yet, else "21 December at 09:46"."""
    local = il_time(upto)
    day = _day_month(local)
    return f"early on {day}" if local.hour < 6 else f"{day} at {local:%H:%M}"


def worked_line(b: Basis, text: Callable[[str], str] = str, data: Callable[[str], str] = str) -> Worked:
    """A chance's own line, without its lead word."""
    if b.half == "delays":
        return Worked(_delay_line(b, text, data), False, False)
    if not b.new:  # W-page-15
        return worked_out(b.number, b.airline, b.spoken, b.ahead, b.listed_since, text, data)
    return _cancellation_line(b, text, data)


def _cancellation_line(b: Basis, text: Callable[[str], str], data: Callable[[str], str]) -> Worked:
    """The new version's (W-page-1 to W-page-8). It counts closed flights, so each form says up to when."""
    own, theirs = b.number, b.airline
    upto, history = counted_to(b.upto), _whose(b.spoken, text, data)
    if b.leads == "number":
        second = history if b.second == "airline" else text("all airlines at Ben Gurion")
        start = f"Worked out from this flight's history up to {upto}"
        if own.week is None:
            joined, end = (", ", ", and how soon it leaves.") if b.ahead else (" and ", ".")
            return Worked(text(f"{start} ({_were_cancelled(own)}){joined}") + second + text(end), False, False)
        line = text(f"{start}: {_were_cancelled(own)}, {_all_in(own.week)}.")
        if b.ahead:
            line += text(" Also from ") + second + text(", and how soon it leaves.")
        elif not b.listed_since:
            line += text(" It hasn't been on the airport's list since.")
        return Worked(line, True, False)
    if b.leads == "mix":
        week = f", {_all_in(own.week)}" if own.week is not None else ""
        end = "all airlines at Ben Gurion, and how soon it leaves." if b.ahead else "and all airlines at Ben Gurion."
        start = f"Worked out from a mix: this flight's history up to {upto} ({_were_cancelled(own)}{week}), "
        return Worked(text(start) + history + text(f", {end}"), own.week is not None, False)
    names = dict(number=data(own.name), history=history, airlines=_airlines(b.spoken, "", text, data),
                 airline=data(b.spoken or theirs.name))
    counted = f"counted from {_day_month(b.since)} to {upto}"
    short = f"{{number}}'s own history is still short ({_flights(own.flights)} {counted})"
    if b.leads == "airline":
        because = short if own.flights else f"no flight of {{number}} could be {counted}"
        cancelled = "none" if theirs.cancelled == 0 else _n(theirs.cancelled)
        week = f", {_all_in(theirs.week)}" if theirs.week is not None else ""
        line = (f"mostly from {{history}}, because {because}. {{airline}} cancelled {cancelled} of its "
                f"{_n(theirs.flights)} flights in that time{week}.")
        return Worked(_fill(text, f"Worked out {line}", **names), False, theirs.week is not None)
    everyone = "from all airlines at Ben Gurion, because"
    if own.flights and theirs.flights:
        line = f"mostly {everyone} {short} and so is {{airlines}} ({_flights(theirs.flights)})."
    elif own.flights:
        line = f"mostly {everyone} {short} and none of {{airlines}} could be counted."
    elif theirs.flights:
        line = (f"mostly {everyone} no flight of {{number}} could be {counted}, and only {_n(theirs.flights)} of "
                "{airlines}.")
    else:
        line = f"{everyone} no flight of {{number}}, and none of {{airlines}}, could be {counted}."
    return Worked(_fill(text, f"Worked out {line}", **names), False, False)


def _delay_line(b: Basis, text: Callable[[str], str], data: Callable[[str], str]) -> str:
    """Either version's (W-page-9 to W-page-13, and W-page-16), the same with a flight ahead or none. The new one counts
    its airline's departures, or its arrivals; the first one, its airline's flights in both directions."""
    own, theirs = b.number, b.airline
    ways = "departures" if b.direction == "D" else "arrivals"
    kind = ways if b.new else "flights"  # what is counted of the airline's
    names = dict(number=data(own.name), history=_whose(b.spoken, text, data),
                 airlines=_airlines(b.spoken, "", text, data), counted=_airlines(b.spoken, kind, text, data),
                 ways=_airlines(b.spoken, ways, text, data))
    delayed = "none" if own.delayed == 0 else _n(own.delayed)
    flew = f"this flight's history ({_flights(own.flights)} that flew, {delayed} delayed an hour or more)"
    short = f"{{number}}'s own history is still short ({_flights(own.flights)} that flew since {_day_month(b.since)})"
    never = "there's no record yet of {number} flying"
    everyone = f"from all {ways} at Ben Gurion, because"
    if b.leads == "number":
        line = f"from {flew} and " + ("{history}." if b.second == "airline" else f"all {ways} at Ben Gurion.")
    elif b.leads == "mix":
        line = f"from a mix: {flew}, {{history}}, and all {ways} at Ben Gurion."
    elif b.leads == "airline":
        if theirs.flights == 1:
            late = "it was" if theirs.delayed else "it wasn't"
        else:
            late = {0: "none of them was", 1: "1 of them was"}.get(theirs.delayed, f"{_n(theirs.delayed)} of them were")
        line = (f"mostly from {'{counted}' if b.new else '{history}'}, because {short if own.flights else never}. "
                f"{_n(theirs.flights)} of {{counted}} flew, and {late} delayed an hour or more.")
    elif own.flights and theirs.flights:
        many = f"1 {kind[:-1]}" if theirs.flights == 1 else f"{_n(theirs.flights)} {kind}"
        line = f"mostly {everyone} {short} and so is {{airlines}} ({many} that flew)."
    elif own.flights:
        # none of them flew. A cancelled flight is on record all the same, so "flights" alone would be untrue
        line = (f"mostly {everyone} {short} and there's no record yet of any of {{counted}}"
                f"{'' if b.new else ' flying'}.")
    elif theirs.flights:
        line = f"mostly {everyone} {never}, and only {_n(theirs.flights)} of {{counted}} flew."
    else:
        line = f"{everyone} {never}, or of any of {{ways}}."
    return _fill(text, f"Worked out {line}", **names)


# --- bad weather, where it raised a chance --------------------------------------------------------------------------

WEATHER_CREDIT = "Weather data by Open-Meteo.com."  # linked to WEATHER_URL wherever it stands
WEATHER_URL = "https://open-meteo.com/"
_RAISED = {("delays",): "Its chance of a delay is higher because of that.",
           ("cancellations",): "Its chance of being cancelled is higher because of that.",
           ("delays", "cancellations"): "Both of its chances are higher because of that."}


class WeatherNote(NamedTuple):
    """Where bad weather is expected for a day's flight, and which of the chances that day shows it raised."""
    city: str | None  # the other airport's, when the weather is bad there
    arrival: bool
    home: bool  # whether it is bad at Ben Gurion
    raised: tuple[str, ...]  # the halves, in recipe.HALVES' order


def bad_weather(note: WeatherNote, text: Callable[[str], str] = str, data: Callable[[str], str] = str) -> str:
    """W-page-17 to W-page-20."""
    if note.city is None:
        where = "at Ben Gurion around this flight's time"
    elif note.home:
        where = "at both ends of this flight, Ben Gurion and {city}"
    else:
        where = f"in {{city}} around the time this flight is due to {'leave' if note.arrival else 'land'} there"
    return _fill(text, f"Bad weather is expected {where}. {_RAISED[note.raised]}", city=data(note.city or ""))


# --- freshness and other situations ------------------------------------------------------------------------------

def updated_at(t: datetime) -> str:
    local = il_time(t)
    return f"Updated {local.day} {local:%b} at {local:%H:%M}"


# --- every page's top line, the day page and the cancelled-flights page (docs/site-redesign.md, "Pages") ---------

NAME = "Will It Fly?"  # the site's name, linked to the front page on every page
WHERE = "Tel Aviv airport"  # beside the name


def long_date(day: date) -> str:
    """A date written out, as on a flight page and a day page: "Monday 16 November"."""
    return f"{day:%A} {_day_month(day)}"


def day_title(day: date, total: int, cancelled: int) -> str:
    """"Monday 16 November · 357 flights · 3 cancelled": a count of 0 leaves its part out (Question 6f)."""
    counts = [(total, _flights(total)), (cancelled, f"{_n(cancelled)} cancelled")]
    return " · ".join([long_date(day), *(part for n, part in counts if n)])


PART_MISSING = "Some flights from this day may be missing: the records don't cover the whole day."


def unknown_line(n: int) -> str | None:
    """The day page's line for its flights labelled UNKNOWN; none at 0 (Question 6f)."""
    if n == 0:
        return None
    if n == 1:
        return "For 1 of these flights, there's no record of how it ended."
    return f"For {_n(n)} of these flights, there's no record of how they ended."


NO_DEPARTURES = "No departures recorded."
NO_ARRIVALS = "No arrivals recorded."
CANCELLED_TITLE = "Cancelled flights"
CANCELLED_INTRO = "Every cancelled flight since 27 October, newest first."
CANCELLED_UNDER = ("“Notice given” is how long before the scheduled time the airport marked the flight cancelled. "
                   "Airlines may tell passengers sooner.")
CANCELLED_COLUMNS = ("Date", "Flight", "Route", NOTICE_GIVEN)
NONE_CANCELLED = "No cancelled flights so far."  # the cancelled-flights page and the front page's recent list


FRESH_REST = "Things may have changed, so check with your airline."
MORE_THAN_3_DAYS = ("Your flight is more than 3 days away. Flights show up on the airport's list about 3 days "
                    "ahead, so check back closer to the date.")
MARKED_CANCELLED = ("This flight is marked cancelled.", "Contact your airline.")


def has_passed(updated: datetime) -> str:
    local = il_time(updated)
    return (f"This flight's time has passed. The page was last updated on {local.day} {local:%b} at {local:%H:%M}, "
            "so it may not show what happened.")


def not_listed(number: str, last: date, still_listed: bool, text: Callable[[str], str] = str,
               data: Callable[[str], str] = str) -> str:
    """No flight ahead: the number is off the airport's list, or its last flight is still on it."""
    state = "has no upcoming flight on the airport's list right now" if still_listed else (
        "isn't on the airport's list right now")
    return _fill(text, "{n} " + state + f". The last one was on {last:%A} {_day_month(last)}.", n=data(number))


# --- the strip of days -------------------------------------------------------------------------------------------

def strip_heading(number: str, text: Callable[[str], str] = str, data: Callable[[str], str] = str) -> str:
    return _fill(text, "{n}, day by day", n=data(number))


def strip_key(counts: dict[str, int]) -> list[str]:
    """"landed 22", "upcoming 3": each kind of mark with its count, in LABEL_ORDER, none for a count of 0."""
    return [f"{label.lower()} {_n(counts[label])}" for label in LABEL_ORDER if counts.get(label)]


def mark_name(day: date, label: str) -> str:
    """A mark's name for a screen reader and a tooltip: "Tuesday 17 November, upcoming"."""
    return f"{day:%A} {_day_month(day)}, {label.lower()}"


# --- how this works (docs/site-redesign.md, "How this works"; docs/flight-lookup.md, "What the numbers mean") ------

_OPENING = ("Ben Gurion Airport publishes its list of departures and arrivals on data.gov.il, the government's "
            "open-data site. Since 27 October 2026, a small program I built has checked that list every 2 minutes "
            "and saved each new version. From that history, this site works out the chance that a flight is "
            "cancelled or delayed an hour or more.",
            "It's my own project, not an official airport site, and it isn't live: each page says when it was last "
            "updated.")
HOW_OPENING = " ".join(_OPENING)
# The start of the second paragraph below, which stays whichever version the chances come from.
_CHANCE_IN_SHORT = ("It starts from the flight's own history. When that history is short, it leans on the airline's "
                    "history, and beyond that on all flights at Ben Gurion. Then it's adjusted for how soon the flight "
                    "leaves, because the closer a flight gets, the less likely it is to be cancelled.")
# The disclaimer every page links to (MEANS, at MEANS_ANCHOR): seven paragraphs, each its (bold lead, rest) pairs; the
# fourth has two, as the approved words set "Cancelled" and "Notice given" both in bold.
WHAT_THE_NUMBERS_MEAN = (
    (("They're estimates from past flights.",
      "Since 27 October 2026, this site has kept a record of every flight on Ben Gurion Airport's public list. A “2% "
      "chance of cancellation” means that among past flights like yours, about 2 in 100 were cancelled. It's not a "
      "promise about your flight."),),
    (("How a flight's chance is worked out.",
      f"{_CHANCE_IN_SHORT} This is a simple first version. A fuller one, with more factors and a public check of how "
      "accurate it is, is on the way."),),
    (("Bad weeks come in bunches.",
      "An airline can cancel many flights in a few days, because of a strike, a storm or a security alert. When one "
      "bad week is behind a flight's number, the page says when it happened."),),
    (("“Cancelled”", "means the airport's list marked the flight cancelled."),
     ("“Notice given”", "is how long before the scheduled time that happened. The airline may have told passengers "
                        "earlier.")),
    (("“Delayed”",
      "means the airport's own expected time was an hour or more after the scheduled time. Smaller delays aren't "
      "counted, because the airport doesn't say whether its times mean leaving the gate or taking off."),),
    (("The pages aren't live.",
      "Each page says when it was last updated. Your flight may have changed since, so always check with your "
      "airline."),),
    (("Unofficial.",
      "Flight data: Israel Airports Authority, published on data.gov.il. This site isn't run by, connected to or "
      "approved by them or the State of Israel."),),
)


# --- how this works, once the test of the new version has started (docs/forecast-model-words.md, W-how and W-mean) -

# On that page alone "the first version" is the blend and "the new version" the forecast model. `half` is "delays" or
# "cancellations"; `weathered` holds the halves whose new version gives the site's chance and kept the weather. A pair
# is a paragraph's start in bold, then the rest of it. The ids are the document's.
_HALF = {"delays": "Delays", "cancellations": "Cancellations"}
_EVENT = {"delays": "a delay", "cancellations": "being cancelled"}
_DONE = {"delays": "delayed", "cancellations": "cancelled"}

THE_TEST = "The test of the new version"  # the section's heading, where the verdict's email sends its reader
LICENCE, LICENCE_URL = "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/"  # Open-Meteo's data are under it

# W-how-1
FROM_SAVED = "Every flight on this site, and what happened to it, comes from those saved versions."
# W-how-3
A_MIX = "It's a mix of several histories, made for one flight."
RESTS_ON = ("In place of a range, the words “Worked out from” at the top of a flight's page say what a chance rests "
            "on:")
LINES_BELOW = "The lines below give plain counts"
# W-how-4
NEVER_SAVED = "This site shows what is worked out from them, never the saved versions themselves."
# W-how-5
OWN_FILES = ("The build also reads a few files of its own: the weather, the chances it gave on earlier nights, and the "
             "results of the test. The same files always give the same pages, byte for byte: the build uses no clock "
             "and no random numbers.")
# W-how-7
FOUR_SIGNS = "Four signs being tested"
# W-how-8
NO_WEATHER = "The chances don't use the weather or the news."
LEARNED = "The numbers in the new version, below, are learned from past flights."
NEW_WRITTEN = f"A new version was written to take this one's place. Its test is described below, under “{THE_TEST}”."
FIRST_COUNTS = "The first version only counts what the airport's list has shown."
CANCELLATION_ALONE = ("The chance of being cancelled comes from three histories: the flight number's own, its "
                      "airline's, and all flights at Ben Gurion. Each is a count of flights that flew and flights that "
                      "were marked cancelled. This chance doesn't use the weather or the news.")
# W-how-10 and W-how-11: their first paragraphs and what follows their steps
IN_STEPS = {"delays": ("The chance of a delay is worked out in steps.", "Only flights that flew are counted."),
            "cancellations": ("The chance of being cancelled is worked out in steps.",
                              "A flight is counted two days after its scheduled time, whether it flew or was "
                              "cancelled.")}
DELAY_FLAT = ("It isn't adjusted for how soon the flight leaves, because the chance of a delay is about the same "
              "however soon you fly.")
DELAY_CAP = "And it's never more than 95%."
NEVER_ZERO = "A chance is never zero, and never more than 95%."
# W-how-14, before DELAY_FLAT
FIRST_DELAY = ("The chance of a delay comes from the first version.",
               "It takes how often this flight number was delayed, and pretends that it has 14 more flights, delayed "
               "as often as its airline's. The airline's own figure gets 100 more flights, delayed as often as all "
               "departures or all arrivals. These two numbers were a starting choice. Only flights that flew are "
               "counted.")
# W-how-17
DO_NOT_WAIT = "The “so far” lines on a flight's page don't wait. They take in every flight whose ending is known:"
DOES_WAIT = ("The chance of being cancelled does wait. It uses only flights counted two days after their time. That's "
             "why its “Worked out from” line says up to when it counts, and can give fewer flights than the “so far” "
             "lines.")
# W-how-18
DELAY_COUNTS = ("For a flight number and its airline, the chance of a delay counts a flight as soon as it has flown. "
                "For an airline it counts only departures, or only arrivals, so that number can be smaller than the "
                "airline's “so far” line.")
# W-how-20, its last line
BOTH_FIRST = "For now, both chances on this site come from the first version."
# W-how-22, the two lines under the three results
AN_ERROR = ("An error is the gap between a chance and what happened, multiplied by itself, so that a big miss counts "
            "for more.")
AT_THE_CUT = ("Where the one flight in ten ends, some flights had exactly the same chance, so each of them counts as "
              "part of a flight. That is why a number here can have a decimal.")
# W-how-25: the table's bands of chance, which are trial.EDGES
BANDS = ("under 1%", "1% to 2%", "2% to 5%", "5% to 10%", "10% to 20%", "20% to 50%", "50% or more")


def written(day: date) -> str:
    """A date with its year, as "How this works" writes one: "27 October 2026". A datetime is read as its own date."""
    return f"{day.day} {day:%B %Y}"


def verdict_day(board_time: datetime) -> str:
    """The date a verdict was taken on, for the page and the email alike: the Israel day of the lists' last sighting,
    which is naive UTC."""
    return written(il_time(board_time))


def how_opening(weathered: tuple[str, ...]) -> str:
    """The page's first paragraph, with W-how-16 once a chance uses the weather."""
    before, after = _OPENING
    if not weathered:
        return f"{before} {after}"
    looks = "also looks at the weather expected."
    return (f"{before} It {looks} {after}" if len(weathered) > 1
            else f"{before} For the chance of {_EVENT[weathered[0]]}, it {looks} {after}")


def numbers_mean(passed: Mapping[str, bool | None], weathered: tuple[str, ...]) -> tuple:
    """WHAT_THE_NUMBERS_MEAN once the test has started (W-mean-2 and W-mean-3), by whether each half's new version has
    `passed`; None while it is undecided."""
    come = {True: "from a newer version, which passed its test.",
            False: "from a simple first version. A newer one was tested and didn't pass.",
            None: "from a simple first version. A newer one is being tested."}
    if set(passed.values()) == {None}:
        end = ("This is a simple first version. A new one is being tested, on flights that weren't on the airport's "
               "list yet when its rules were fixed. The result will be given on this page.")
    elif passed["delays"] is passed["cancellations"]:
        end = f"Both chances come {come[passed['delays']]}"
    else:
        end = " ".join(f"The chance of {event} comes {come[passed[half]]}" for half, event in _EVENT.items())
    if weathered:
        end += (" Both chances also depend" if len(weathered) > 1
                else f" The chance of {_EVENT[weathered[0]]} also depends") + " on whether bad weather is expected."
    ((_, since),), ((lead, _),), *rest = WHAT_THE_NUMBERS_MEAN
    return (("They're estimates.", since),), ((lead, f"{_CHANCE_IN_SHORT} {end}"),), *rest


def weather_source(over: bool, credit: str, licence: str, text: Callable[[str], str] = str) -> str:
    """W-how-2, in its second form once the weather is asked for no more. `credit` and `licence` are links, and stand as
    given."""
    template = (
        "One more thing came from somewhere else: the weather expected at each airport, for the test of the new "
        "version. {credit}, under the {licence} licence. This site changed the data: it took the wind, the visibility "
        "and the snow around a flight's time and turned them into one answer, bad weather or not. The test left the "
        "weather out."
        if over else
        "One more thing comes from somewhere else: the weather expected at each airport. {credit}, under the {licence} "
        "licence. This site changes the data: it takes the wind, the visibility and the snow around a flight's time "
        "and turns them into one answer, bad weather or not. Only the new version of the chances can use it (see "
        f"“{THE_TEST}”, below).")
    return _fill(text, template, credit=credit, licence=licence)


def both_fixed(tag: str, text: Callable[[str], str] = str) -> str:
    """W-how-6. `tag` stands as given: it is a link."""
    return _fill(text, "The two versions behind a flight's chance, and the test between them, are fixed in the code "
                       "tagged {tag}.", tag=tag)


# How a flight's chance is worked out

def two_ways(new: tuple[str, ...], other_failed: bool) -> str:
    """W-how-9: which version each chance comes from. `new` holds the halves whose new version passed, one or both. With
    one, `other_failed` is true when the other half's did not pass and false while it is not decided yet; with both it
    is not read."""
    if len(new) == len(_HALF):
        return "Both chances come from the new version, which passed its test."
    [half], [other] = new, _HALF.keys() - set(new)
    why = "because the new one didn't pass" if other_failed else "while the new one is tested"
    return (f"The two chances are worked out in different ways. The chance of {_EVENT[half]} comes from the new "
            f"version, which passed its test. The chance of {_EVENT[other]} still comes from the first version, {why}.")


def delay_steps(shares: str, airline: int, number: int) -> list[tuple[str, str]]:
    """W-how-10, steps 1 to 3: each step's name and its words. `shares` is the sentences on both directions, with the
    space before them; `airline` and `number` are the learned weights."""
    return [("All flights.", "It starts from all departures at Ben Gurion, or all arrivals, whichever the flight is."
                             f"{shares}"),
            ("The airline.", "Next comes how often the airline's own departures, or arrivals, were delayed. The site "
                             f"pretends that the airline has {_n(airline)} more of them, delayed as often as "
                             "everyone's. An airline with a long history mostly speaks for itself."),
            ("The flight number.", "Then comes how often this flight number was delayed. The site pretends that it has "
                                   f"{_n(number)} more flights, delayed as often as its airline's. A flight number "
                                   "with a long history mostly speaks for itself.")]


def cancellation_steps(share: str, airline: int, number: int, time_left: str) -> list[tuple[str, str]]:
    """W-how-11, steps 1 to 4. `share` is the cancelled part of all flights as written, `time_left` the paragraph on how
    soon a flight leaves, which both versions share."""
    return [("All flights.", f"It starts from all flights at Ben Gurion: {share} of them were cancelled."),
            ("The airline.", "Next comes how often the airline's flights were cancelled. The site pretends that the "
                             f"airline has {_n(airline)} more flights, cancelled as often as everyone's."),
            ("The flight number.", "Then comes how often this flight number was cancelled. The site pretends that it "
                                   f"has {_n(number)} more flights, cancelled as often as its airline's."),
            ("How soon the flight leaves.", time_left)]


def _two_decimals(x: float) -> str:
    """At most two decimals, with no zero at the end: "1.06", "1.4", "1"."""
    return f"{x:.2f}".rstrip("0").rstrip(".")


def total_right(steps: str, level: float) -> tuple[str, str]:
    """The level's step, after `steps` others ("three")."""
    return ("Making the total right.",
            f"Added up over past flights, the first {steps} steps come out a little too low or too high. So every "
            "chance is multiplied by one number, the same for every flight, that corrects this. It's worked out again "
            f"every night. When this page was last updated, it was {_two_decimals(level)}.")


def weather_step(yes: float, no: float) -> tuple[str, str]:
    return ("The weather.",
            f"If bad weather is expected at either airport, the chance is multiplied by {_two_decimals(yes)}. If it "
            f"isn't, by {_two_decimals(no)}. These two numbers come from past flights and are worked out again every "
            "night. If the weather isn't known, the chance stays as it is.")


def weights_from(half: str, airline: int, number: int) -> tuple[str, str]:
    """W-how-12."""
    return (f"Where {_n(number)} and {_n(airline)} come from, for the chance of {_EVENT[half]}.",
            "They were learned from past flights. Seven numbers were tried for each, from 5 to 500, and the pair that "
            "came closest to what happened was kept. They were fixed before the test began, and they stay the same for "
            "as long as this version is used.")


def bad_weather_means(gust_kmh: int, visibility_m: int, snow_cm: int) -> tuple[str, str]:
    """W-how-13."""
    return ("What bad weather means here.",
            f"It means that at least one of three things is expected: gusts of wind of {_n(gust_kmh)} km/h or more, "
            f"visibility under {_n(visibility_m)} metres, or {_n(snow_cm)} cm of snow or more in all. The site looks "
            "at the hour the plane is due at the airport, the hour before and the hour after. It looks at Ben Gurion "
            "and at the other airport, and works out the time there from the distance. It uses the weather outlook "
            "made early in the afternoon, Israel time, on the day before the page was updated. The outlook is made by "
            "the European weather centre, ECMWF, and comes through Open-Meteo.")


def record_since(since: str) -> str:
    """W-how-15, its first line."""
    return f"The record only goes back to {since}."


def news(weathered: tuple[str, ...]) -> str:
    """W-how-15, what the chances know of the news and the weather, once one uses the weather."""
    looks = ("They look at the weather only" if len(weathered) > 1
             else f"Only the chance of {_EVENT[weathered[0]]} looks at the weather, and only")
    return (f"The chances know nothing about the news. {looks} as a yes or no, so a bad storm counts the same as an "
            "average one.")


# The test of the new version

def what_is_tested(fixed_on: date, start: date, tag: str, text: Callable[[str], str] = str) -> tuple[str, ...]:
    """W-how-19, a paragraph each. `tag` stands as given: it is a link."""
    return (
        text("This site began with a simple first version, whose numbers were a starting choice. A new version was "
             "written to take its place. Its numbers are learned from past flights, and it was also given the weather "
             "to look at."),
        _fill(text, f"The new version and the rules of its test were fixed on {written(fixed_on)}, in public, in the "
                    "code tagged {tag}. It is judged only on flights that first showed up on the airport's list on or "
                    f"after {written(start)}. So none of those flights was on the list yet when the rules were fixed.",
              tag=tag),
        text("To take over, it has to do three things on those flights. Its chances must add up to about what "
             "happened, or come nearer to it than the first version's. Its average error must be lower. And among the "
             "one flight in ten it gives the highest chances, at least as many must have been cancelled or delayed as "
             "among the first version's."),
        text("The two chances are tested apart. Each flight is judged by the last chance saved for it at least a day "
             "before its time."))


def undecided(half: str, days: int, count: int) -> tuple[str, str]:
    """W-how-20: what the half's test needs, and nothing of how it is going."""
    return (f"{_HALF[half]}: not decided yet.",
            f"The test needs at least {_n(days)} days and {_n(count)} {_DONE[half]} flights. Until then, nothing works "
            "out how the new version is doing. The result will be given here, whichever way it goes.")


def verdict(half: str, passed: bool, day: str) -> tuple[str, str]:
    """W-how-21. `day` is verdict_day's."""
    if passed:
        return (f"{_HALF[half]}: the new version passed, on {day}.",
                f"The chance of {_EVENT[half]} on this site now comes from it.")
    return (f"{_HALF[half]}: the new version did not pass, on {day}.",
            f"The chance of {_EVENT[half]} on this site still comes from the first version. The new version won't get "
            "a second try. A later one would be a new test, on new flights.")


def took_in(half: str, flights: int, close: datetime, happened: int) -> str:
    """W-how-21, what both verdicts add. `close` is naive UTC."""
    kind, done = ("flights that flew", "delayed an hour or more") if half == "delays" else ("flights", "cancelled")
    return (f"The test took in {_n(flights)} {kind}, scheduled up to {written(il_time(close))}. {_n(happened)} of them "
            f"were {done}.")


def _total_figures(which: str, happened: int, gaps: tuple[float, float], limit: float) -> list[str]:
    """What the new version's chances add up to, the limit, and what the first version's add up to, all with the same
    number of decimals: the fewest at which the printed figures say what `which` does, the new version's gap within the
    limit or past it, and the first version's further off or not."""
    new, first = (Decimal(happened) - Decimal(repr(gap)) for gap in gaps)
    for places in range(20):
        told = [f"{x:,.{places}f}" for x in (new, Decimal(repr(limit)), first)]
        new_sum, reach, first_sum = (Decimal(figure.replace(",", "")) for figure in told)
        within, further_off = abs(happened - new_sum) <= reach, abs(happened - first_sum) > abs(happened - new_sum)
        if within if which == "fits" else not within and further_off == (which == "nearer"):
            return told
    raise ValueError("the figures of a verdict's total do not say what the verdict says of it")


def total_result(half: str, which: str, happened: int, gaps: tuple[float, float],
                 limit: float | None) -> tuple[str, str]:
    """W-how-22, the total. `which` is the verdict's: "fits", "nearer" or "neither"; `gaps` are what happened less what
    the new version's chances add up to, then the first's; `limit` is the gap that luck alone could explain.

    ValueError with no limit: a verdict has none only when its flights are all of one day, or of one airline in one
    week, and no test is decided on so few days. There are no words for it."""
    if limit is None:
        raise ValueError("a verdict with no standard error has no limit to print")
    done = _DONE[half]
    new, reach, first = _total_figures(which, happened, gaps, limit)
    said = (f"The new version's chances add up to {new} {done} flights, and {_n(happened)} were {done}. Luck alone "
            f"could explain a gap of up to {reach}")
    if which == "fits":
        return "The total: passed.", f"{said}."
    if which == "nearer":
        return ("The total: passed, by being nearer.",
                f"{said}, and this one is bigger. But the first version's chances add up to {first}, which is further "
                "off.")
    return ("The total: not passed.",
            f"{said}, and this one is bigger. The first version's chances add up to {first}, which is as near, or "
            "nearer.")


def apart(a: float | Fraction, b: float | Fraction, start: int = 0) -> tuple[str, str]:
    """Two figures as they print side by side, with as many decimals as it takes for two that differ to read as
    different; two equal ones print alike. An average error prints from `start` decimals up. From 0, a count: whole when
    it is, else one decimal or more."""
    def told(x: float | Fraction, places: int) -> str:
        return f"{float(x):,.{0 if not start and x == int(x) else places}f}"

    for places in range(max(start, 1), 20):
        one, other = told(a, places), told(b, places)
        if a == b or Decimal(one.replace(",", "")) != Decimal(other.replace(",", "")):
            return one, other
    raise ValueError("two figures that differ and print alike")


ERROR_DECIMALS = 4  # an average error's, at least


def error_result(lower: bool, errors: tuple[float, float]) -> tuple[str, str]:
    """W-how-22, the average error: the new version's, then the first's."""
    new, first = apart(*errors, ERROR_DECIMALS)
    lead, end = ("passed", "Lower is better.") if lower else ("not passed", "It had to be lower.")
    return f"The average error: {lead}.", f"The new version's is {new}, and the first version's is {first}. {end}"


def tenth_result(half: str, holds: bool, size: int, counts: tuple[Fraction, Fraction]) -> tuple[str, str]:
    """W-how-22, the one flight in ten with the highest chances: how many were delayed (cancelled) by the new version's
    chances, then by the first's."""
    new, first = apart(*counts)
    return (f"The highest chances: {'passed' if holds else 'not passed'}.",
            f"Of the {_n(size)} flights with the new version's highest chances, {new} were {_DONE[half]}. Of the "
            f"{_n(size)} with the first version's highest chances, {first} were.")


def luck_line(ahead: str) -> str:
    """W-how-23, by which version was `ahead` on average error: "model", "blend" or "level". It stands only when the
    lead could be luck, or when there is none (forecast.lines)."""
    if ahead == "level":
        return "On average error, the two came out level."
    return (f"The {'new' if ahead == 'model' else 'first'} version was ahead on average error, but by so little that "
            "it could still be luck.")


def weather_result(kept: bool, errors: tuple[float, float]) -> tuple[str, str]:
    """W-how-24: the new version's average error with the weather, then without it."""
    with_it, without = apart(*errors, ERROR_DECIMALS)
    if errors[0] == errors[1]:
        return ("The weather was left out.",
                f"With it or without it, the new version's average error was {without}. It made no difference, so the "
                "results here are for the new version without it.")
    both = f"With it, the new version's average error was {with_it}. Without it, it was {without}."
    if kept:
        return ("The weather stayed in the new version.",
                f"{both} That's enough to keep it, but it doesn't prove that it helps.")
    return ("The weather was left out.",
            f"{both} It didn't help, so the results here are for the new version without it.")


def table_title(half: str) -> str:
    """W-how-25, this and what follows."""
    return f"{_HALF[half]}: the chances given, and what happened"


def table_counted(upto: datetime) -> str:
    return f"Counted up to {counted_to(upto)}. New flights are added every night. The results above don't change."


def table_columns(half: str) -> tuple[str, ...]:
    return ("The chance given", *(f"{version} version: {what}" for version in ("First", "New")
                                  for what in ("flights", _DONE[half])))


def table_cell(k: int, n: int, floor: int) -> str:
    """How many of a band's `n` flights were delayed (cancelled), with their share from `floor` of them up."""
    return f"{_n(k)} ({pct1(k, n)})" if k >= floor else _n(k)


def how_to_read(halves: tuple[str, ...], floor: int, start: date) -> tuple[tuple[str, str], str, str]:
    """The three paragraphs under the last table, the first of them a pair. `halves` are the decided ones, in the order
    of their tables: with two, the words serve both."""
    ended = _DONE[halves[0]] if len(halves) == 1 else (
        f"{_DONE[halves[0]]} (in the first table) or {_DONE[halves[1]]} (in the second)")
    return (("How to read it.",
             f"In the row “2% to 5%”, between 2 and 5 of every 100 flights should have been {ended}. The nearer the "
             f"table comes to that, the more accurate the chances are. A percentage is given only where {floor} or more "
             f"were {' or '.join(_DONE[half] for half in halves)}. A chance right on an edge is in the higher row."),
            "Each flight is in the table once for each version, with the last chance saved for it at least a day "
            f"before its time. Only flights that first showed up on the list on or after {written(start)} are in it.",
            "Both versions are still worked out every night, so the table goes on comparing them.")
