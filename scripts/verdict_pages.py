"""The site's pages after every outcome of the forecast model's test, from made-up verdicts, to be read before the rules
are fixed (docs/forecast-model.md, "What the traveller reads"). On the night a half of the test is decided the site
changes by itself and nobody looks first. Run from the repository root, on a folder the site is built from:

    PYTHONPATH=src .venv/bin/python scripts/verdict_pages.py --model DIR --out data/forecast/pages

and open index.html there. It gives every paragraph of all the pages once, by the part of a page it stands on, each with
when it stands and a link to a page that shows it. What it repeats of a paragraph above, or of today's site, is cut to
"…", and a paragraph with nothing else in it is folded away.

Beside it stands one folder for each state of the test, with the style sheet, the scripts and the fonts, so that it
opens from the disk: "How this works", the front page and, in the first folder for each of the nine pairs of chances a
page can show, a flight page for each of SITUATIONS. A few links lead to pages that are not made (other days, other
flights).

The pages come from the site's own functions (timeline.views, by way of timeline.forecast), and no word of them is
written here. Made up are the test's start, the verdicts, the tables, the weights, the level and the weather, and so the
new version's chances; that a flight ahead is late; and the counts in the "Worked out from" lines (LINES), so that every
form of docs/forecast-model-words.md is there to be read whatever the model holds. Nothing is learned or scored. The
flights and the other counts of past flights are the model's own: what is written stays on this machine, and only the
owner runs this on a model later than the one of 15 November 2026. Three things of a page are changed: its title says
"Made-up"; its clock stands half an hour after its last update, since by the visitor's own clock its script would soon
find every flight gone; and its font preloads are left out, which fail from the disk.

Each folder then goes through the check every upload goes through (timeline.check). The folder at --out must be new or
empty, and nothing is written outside it. Exit 0; 1 when the check refuses a page, each one named; 2 when there is
nothing to work on, and then nothing is written.
"""
from __future__ import annotations

import argparse
import calendar
import dataclasses
import html
import itertools
import re
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from fractions import Fraction
from html.parser import HTMLParser
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote

from model.report import ATTRIBUTION
from model.rules import GAP_HOURS
from timeline import (airports, build, chances, check, counting, display, flights, forecast, pooled, trial, views,
                      weather, words)
from timeline.load import load
from timeline.pooled import CANCELLATIONS, DELAYS, Figures
from timeline.recipe import HALVES, LIMITS, TAG, Recipe, Weights
from timeline.words import Basis, History

HOUR = timedelta(hours=1)

# --- what is made up ---------------------------------------------------------------------------------

# Of the weights the learning tries, small ones: LINES' counts are chosen for them
RECIPE = Recipe({DELAYS: Weights(airline=50, number=10), CANCELLATIONS: Weights(airline=100, number=5)}, LIMITS,
                datetime(2027, 1, 31, 22))  # 1 February 2027, 00:00 in Israel
NIGHT = datetime(2027, 4, 12, 1, 30)  # the last list of a night after both verdicts: when "How this works" was updated
TONIGHT = {DELAYS: Figures(level=1.06, yes=1.4, no=0.98, on=True),
           CANCELLATIONS: Figures(level=1.132, yes=1.75, no=0.9, on=True)}
TABLES = {  # for each band: the first version's flights and how many were delayed (cancelled), then the new one's
    DELAYS: trial.Table(((310, 2, 412, 3), (1480, 19, 1733, 24), (7210, 262, 6905, 229), (8460, 498, 7990, 455),
                         (4180, 371, 4310, 391), (960, 101, 1210, 135), (40, 9, 80, 25)), 22640),
    CANCELLATIONS: trial.Table(((15200, 61, 15820, 52), (5600, 58, 5010, 49), (2400, 60, 2260, 57),
                                (520, 27, 560, 34), (130, 10, 180, 18), (36, 4, 52, 9), (4, 1, 8, 2)), 23890)}
PASS, NEAR, FAIL = "passed", "passed by the nearer total", "failed"
OF_HALF = {DELAYS: dict(flights=21700, happened=1217, tenth_size=2170, se=70.75, close=datetime(2027, 3, 24, 9),
                        board_time=datetime(2027, 3, 27, 1, 30)),
           CANCELLATIONS: dict(flights=22900, happened=212, tenth_size=2290, se=15.2, close=datetime(2027, 4, 1, 9),
                               board_time=datetime(2027, 4, 3, 22, 30))}


class Made(NamedTuple):
    """A result's figures, the new version's first in each pair."""
    total: str
    gaps: tuple[float, float]
    tenth: tuple[Fraction, Fraction]
    errors: tuple[float, float]  # with a lead that is more than luck
    close: tuple[float, float]  # with one that could be luck


MADE = {
    DELAYS: {
        PASS: Made("fits", (61.5, 217.25), (Fraction(615, 2), Fraction(217)), (0.0517, 0.0617), (0.0612, 0.0617)),
        NEAR: Made("nearer", (161.5, 217.25), (Fraction(231), Fraction(217)), (0.0517, 0.0617), (0.0612, 0.0617)),
        FAIL: Made("neither", (233.5, 217.25), (Fraction(190), Fraction(217)), (0.0644, 0.0617), (0.0621, 0.0617))},
    CANCELLATIONS: {
        PASS: Made("fits", (12.4, 30.1), (Fraction(61), Fraction(48)), (0.0081, 0.0093), (0.0092, 0.0093)),
        NEAR: Made("nearer", (33.2, 41.7), (Fraction(48), Fraction(48)), (0.0081, 0.0093), (0.0092, 0.0093)),
        FAIL: Made("neither", (-44.6, 41.7), (Fraction(121, 3), Fraction(48)), (0.0099, 0.0093), (0.0094, 0.0093))}}


def verdict(half: str, made: Made, luck: bool = False, kept: bool | None = True) -> trial.Verdict:
    """A verdict whose answers are the ones its figures give, the pass by all three parts too; `kept` is whether it kept
    the weather, None when the weather changes nothing and is left out for that."""
    new, first = errors = made.close if luck else made.errors
    lead, reach = round(first - new, 6), 0.002 if luck else round(abs(first - new) / 2, 6)
    other = new if kept is None else round(new + 0.0004, 6)  # the average error by the other choice on the weather
    lower, holds = new < first, made.tenth[0] >= made.tenth[1]
    return trial.Verdict(**OF_HALF[half], version=TAG, half=half, start=RECIPE.start,
                         weather=(new, other) if kept else (other, new), weather_kept=bool(kept), total=made.total,
                         gaps=made.gaps, errors=errors, error_lower=lower, tenth=made.tenth, tenth_holds=holds,
                         passed=made.total != "neither" and lower and holds,
                         ahead="model" if lower else "blend" if new > first else "level",
                         lead=(lead, round(lead - reach, 6), round(lead + reach, 6)), luck=luck)


Verdicts = tuple[trial.Verdict, ...]


def states() -> dict[str, Verdicts]:
    """The 73 states docs/forecast-model.md asks for: both halves undecided; and for each half a pass, a pass by the
    nearer total and a fail, each with and without the luck sentence, with the weather used and not used, and with the
    other half undecided, passed and failed. tests/test_verdict_pages.py holds them to the ones the page's own tests
    use."""
    found: dict[str, Verdicts] = {"both undecided": ()}
    for half, other in (HALVES, HALVES[::-1]):
        for (result, made), luck, kept, beside in itertools.product(MADE[half].items(), (False, True), (True, False),
                                                                    (None, PASS, FAIL)):
            name = (f"{half} {result}{' (could be luck)' if luck else ''}, {'with' if kept else 'without'} the "
                    f"weather; {other} {beside or 'undecided'}")
            found[name] = (verdict(half, made, luck, kept),
                           *([verdict(other, MADE[other][beside], kept=kept)] if beside else []))
    return found


def alone(half: str, *parts: str) -> Made:
    """A pass, but for these figures of a fail."""
    return MADE[half][PASS]._replace(**{part: getattr(MADE[half][FAIL], part) for part in parts})


# What the 73 leave out: two passes of which one kept the weather; two versions level; and for each half a fail on one
# part alone, once with the new version ahead by what could be luck, and a pass whose weather changed nothing
BESIDE: dict[str, Verdicts] = {
    "delays passed, with the weather; cancellations passed, without it": (
        verdict(DELAYS, MADE[DELAYS][PASS]), verdict(CANCELLATIONS, MADE[CANCELLATIONS][PASS], kept=False)),
    "delays passed, without the weather; cancellations passed, with it": (
        verdict(DELAYS, MADE[DELAYS][PASS], kept=False), verdict(CANCELLATIONS, MADE[CANCELLATIONS][PASS])),
    "delays failed, level with the first version, the weather changing nothing; cancellations undecided": (
        verdict(DELAYS, MADE[DELAYS][FAIL]._replace(close=(0.0617, 0.0617)), luck=True, kept=None),),
    **{f"{half} {told}; {other} undecided": (verdict(half, made, luck, kept),)
       for half, other in (HALVES, HALVES[::-1]) for told, made, luck, kept in (
           ("failed on the total alone (could be luck), with the weather", alone(half, "total", "gaps"), True, True),
           ("failed on the average error alone, with the weather", alone(half, "errors"), False, True),
           ("failed on the highest chances alone, with the weather", alone(half, "tenth"), False, True),
           ("passed, the weather changing nothing", MADE[half][PASS], False, None))}}

SITUATIONS = STORM, CALM, NOT_KNOWN, LATE, NONE_AHEAD, PARTNER = (
    "a storm", "calm weather", "weather not known", "a day already DELAYED", "no flight ahead", "a partner's number")
HERE, THERE = "here", "there"
# Where each storm is, and which way its flight goes when the words tell the two apart: in turn, over the pairs of
# chances of which one uses the weather
STORMS = (((HERE,), None), ((THERE,), "D"), ((THERE,), "A"), ((HERE, THERE), None))
FINE = (20.0, 24000.0, 0.0)  # the wind, the visibility and the snow of an hour
STORMY = (float(LIMITS.gust_kmh), 24000.0, 0.0)
AN_HOUR_LATE = timedelta(minutes=75)


class Case(NamedTuple):
    """The counts a "Worked out from" line is made of; whose history leads follows from them (`basis`). A cancellation
    counts closed flights and the cancelled ones among them, a delay flights that flew and the late ones."""
    own: tuple[int, int]
    theirs: tuple[int, int]  # the airline's
    way: str | None = None  # the direction of the page's flights, where the words tell the two apart
    named: bool = True  # whether the airline has a spoken name
    week: tuple[date, date] | None = None  # the bad week of the history that leads
    upto: datetime = datetime(2026, 12, 20, 23, 30)  # early in the morning in Israel, as on every scheduled night
    listed_since: bool = True


WEEK = date(2026, 11, 6), date(2026, 11, 9)
ONE_DAY = date(2026, 11, 6), date(2026, 11, 6)
TWO_MONTHS = date(2026, 10, 30), date(2026, 11, 3)
BY_DAY = datetime(2026, 12, 21, 7, 46)  # as after a build by hand
SINCE = date(2026, 10, 27)
UNNAMED = dict(named=False)
# Every form of W-page-1 to W-page-16 in docs/forecast-model-words.md, by half, by whether the new version gives the
# chance and by whether a flight is ahead, in the order they are read. tests/test_verdict_pages.py holds them to the
# document. A delay's line is the same with a flight ahead or none. There is room for no more than the pages of a kind:
# 30, 6, 10, 2, 30 and 10; the last page of all is a partner's number's, so the last case has a name.
LINES: dict[tuple[str, bool, bool], list[Case]] = {
    (CANCELLATIONS, True, True): [
        Case((22, 0), (722, 9)), Case((22, 1), (60, 2)), Case((22, 3), (722, 9), **UNNAMED, upto=BY_DAY),
        Case((22, 3), (722, 9), week=WEEK), Case((22, 3), (60, 2), week=ONE_DAY),
        Case((22, 3), (722, 9), **UNNAMED, week=TWO_MONTHS),
        Case((2, 0), (722, 3), week=WEEK), Case((2, 0), (722, 3), **UNNAMED, week=ONE_DAY), Case((1, 0), (722, 0)),
        Case((0, 0), (722, 9), upto=BY_DAY),
        Case((2, 0), (12, 1)), Case((1, 0), (1, 0), **UNNAMED), Case((0, 0), (12, 1)), Case((0, 0), (1, 0), **UNNAMED),
        Case((2, 0), (0, 0)), Case((2, 0), (0, 0), **UNNAMED), Case((0, 0), (0, 0)), Case((0, 0), (0, 0), **UNNAMED),
        Case((4, 0), (300, 2)), Case((4, 1), (300, 2), **UNNAMED), Case((4, 3), (300, 2), week=WEEK),
        Case((1, 1), (120, 2)), Case((1, 0), (120, 2), **UNNAMED)],
    (CANCELLATIONS, True, False): [
        Case((22, 0), (722, 9)), Case((22, 1), (60, 2)), Case((22, 3), (722, 9), **UNNAMED),
        Case((22, 3), (722, 9), week=WEEK, listed_since=False), Case((22, 3), (722, 9), week=WEEK),
        Case((4, 0), (300, 2))],
    (CANCELLATIONS, False, True): [
        Case((22, 0), (722, 9)), Case((22, 1), (722, 9), **UNNAMED), Case((22, 3), (722, 9)),
        Case((22, 3), (722, 9), week=WEEK), Case((2, 0), (722, 3), week=WEEK), Case((1, 0), (722, 0), **UNNAMED),
        Case((0, 0), (722, 9)), Case((2, 0), (12, 1)), Case((0, 0), (12, 1)), Case((0, 0), (0, 0))],
    (CANCELLATIONS, False, False): [
        Case((22, 0), (722, 9)), Case((22, 3), (722, 9), week=WEEK, listed_since=False)],
    (DELAYS, True, True): [
        Case((22, 0), (722, 40)), Case((22, 3), (722, 40), **UNNAMED), Case((22, 1), (30, 2), "D"),
        Case((22, 3), (30, 2), "A"),
        Case((2, 0), (361, 37), "D"), Case((2, 0), (361, 37), "A", **UNNAMED), Case((1, 0), (361, 0), "A"),
        Case((0, 0), (361, 0), "D"), Case((0, 0), (361, 1), "A", **UNNAMED),
        Case((2, 0), (12, 1), "D"), Case((1, 0), (12, 1), "A", **UNNAMED), Case((2, 0), (1, 0), "D"),
        Case((2, 0), (1, 0), "A", **UNNAMED), Case((0, 0), (12, 1), "D"), Case((0, 0), (12, 1), "A", **UNNAMED),
        Case((2, 0), (0, 0), "D"), Case((2, 0), (0, 0), "A", **UNNAMED), Case((0, 0), (0, 0), "D"),
        Case((0, 0), (0, 0), "A", **UNNAMED),
        Case((8, 1), (300, 9), "D"), Case((1, 0), (50, 2), "A"), Case((1, 1), (50, 2), "D", **UNNAMED)],
    (DELAYS, False, True): [
        Case((2, 0), (361, 37)), Case((1, 0), (361, 37), **UNNAMED), Case((0, 0), (361, 0)),
        Case((0, 0), (361, 1), **UNNAMED),
        Case((2, 0), (12, 1), "D"), Case((1, 0), (12, 1), "A", **UNNAMED), Case((2, 0), (1, 0), "D"),
        Case((0, 0), (12, 1), "A"), Case((2, 0), (0, 0), "A", **UNNAMED), Case((2, 0), (0, 0), "D")]}


def basis(half: str, new: bool, ahead: bool, case: Case, number: str, airline: str, spoken: str | None,
          direction: str) -> Basis:
    """What the line of the case says on a page of the flight `number` and its `airline`, whose history leads and who
    is named second chosen by the site's own rules, for the new version at RECIPE's weights."""
    n, a = case.own[0], case.theirs[0]
    w = RECIPE.weights[half]
    leads = forecast.leads(n, a, w) if new else forecast._first_leads(n, a)

    def history(name: str, counts: tuple[int, int], led: bool) -> History:
        k = counts[1]
        return History(name, counts[0], *((k, 0) if half == CANCELLATIONS else (0, k)), case.week if led else None)
    return Basis(half=half, new=new, leads=leads, number=history(number, case.own, leads in ("number", "mix")),
                 airline=history(airline, case.theirs, leads == "airline"), spoken=spoken if case.named else None,
                 second="airline" if a >= (w.airline if new else words.MOSTLY_BELOW_AIRLINE) else "airport",
                 direction=direction, since=SINCE, upto=case.upto if new and half == CANCELLATIONS else None,
                 ahead=ahead, listed_since=case.listed_since)


class NoPage(Exception):
    """The model has no flight page for one of the situations."""


# --- the pages ---------------------------------------------------------------------------------------

class Model:
    """A model's rows and records, gathered as the site build gathers them (timeline.build.render), and its pages by
    made-up verdicts. Verdicts of None are today's site: a test that has no start."""

    def __init__(self, table: list[dict], obs: list[dict], snaps: list[dict]) -> None:
        now = chances.moment(table, obs, snaps)
        self.last, self.records = now.last, now.blended
        self.gaps = counting.holes(snaps)
        self.pooled_ = pooled.records(table, now.flights, now.blended, now.last)
        resumes = frozenset({snaps[0]["fetched_at"]} | {end for _, end in self.gaps})
        self.rows = flights.make_rows(table, obs, self.last, GAP_HOURS, resumes)
        self.lists = flights.group_flights(self.rows, table, self.last)
        self.days = flights.day_infos(self.lists, self.last, build._partial_days(
            {r.day for r in self.rows}, snaps[0]["fetched_at"], self.last))
        self.summary = display.summary(table, obs, snaps)
        self.partners, self.others = flights.partners(self.lists, table), flights.others(self.lists)
        self.by_id = {f["flight_id"]: f for f in table}
        self.by_page: dict[str, list[flights.Row]] = {}
        for r in self.rows:
            self.by_page.setdefault(r.page, []).append(r)
        of = counting.flight_of(now.flights)
        self.flown = {page: [of[r.flight_id] for r in rows] for page, rows in self.by_page.items()}

    def night(self, verdicts: Verdicts | None, days: Sequence[chances.Day] = ()) -> forecast.Result:
        """The night these verdicts stand, with the made-up figures of TONIGHT; nothing of it is worked out from what
        happened to a flight but the counts."""
        verdicts = verdicts or ()
        return forecast.Result(
            days={day.ahead.flight_id: day for day in days}, figures=TONIGHT, run=None, no_position=(), last=self.last,
            blended=self.records, pooled_=self.pooled_, recipe=RECIPE, verdicts={v.half: v for v in verdicts},
            tables={v.half: TABLES[v.half] for v in verdicts})

    def how(self, told: forecast.HowFacts | None) -> str:
        """"How this works"; when it tells of a test, as on NIGHT, so that no date there lies after the page's own."""
        # the frozen record's tag and the start of its counting: record.TAG and record.COUNTING_START, written once
        # more, since no new file may import that module. The test that sets this page beside the build's holds them
        return views.how_it_works_page(self.summary, self.records.airport, ATTRIBUTION, self.gaps, "record-v1",
                                       datetime(2026, 11, 15, 22), self.last if told is None else NIGHT, told)

    def front(self, told: forecast.HowFacts | None) -> str:
        story = flights.featured(self.lists, {fid: f["cancel_lead_censored"] for fid, f in self.by_id.items()})
        past = [day for day in self.days if day.state != "ahead"][-build.CHART_DAYS:]
        return views.front_page(
            self.summary, self.records.airport, story and (story, flights.page_title(self.by_page[story.page])),
            flights.recent_cancellations(self.lists), past + [day for day in self.days if day.state == "ahead"],
            self.days, flights.search_entries(self.rows), self.last, weather=told is not None and bool(told.weathered),
            started=told is not None)

    def ahead(self, page: str) -> list[flights.Row]:
        """The page's days ahead, the traveller's own first."""
        return views._days(self.by_page[page], self.last)[1]

    def airline(self, page: str) -> str:
        return views.page_flight(self.by_page[page], self.last, self.flown[page]).airline

    def spoken(self, page: str) -> str | None:
        """The name the page says for its airline."""
        return views.said(self.by_page[page], self.airline(page), self.records.published)

    def flight(self, page: str, situation: str, verdicts: Verdicts | None, bad: Sequence[str] = (),
               lines: Sequence[Basis] = ()) -> str:
        """The flight page in the situation, with a storm at the ends in `bad`; with `lines` in place of its own "Worked
        out from" lines, when there are any."""
        rows, top = self.by_page[page], next(iter(self.ahead(page)), None)
        if situation == LATE:
            rows = [dataclasses.replace(r, delayed=True, est_final=r.sched_final + AN_HOUR_LATE) if r is top else r
                    for r in rows]
        known = None if situation == NOT_KNOWN or top is None else self.weather(top, bad)
        days = chances.work_out(build.days_ahead({page: rows}, self.flown, self.last), self.last, self.records,
                                self.pooled_, TONIGHT, lambda run: known, RECIPE)
        airline, spoken = self.airline(page), self.spoken(page)
        shown = forecast.page(self.night(verdicts, days), build.key(rows[0]), airline, rows, spoken,
                              self.summary.first_record)
        return views.flight_page(rows, self.partners, self.others, self.last, self.records, self.flown[page],
                                 self.by_id, spoken, shown._replace(lines=tuple(lines) or shown.lines),
                                 started=verdicts is not None)

    def weather(self, top: flights.Row, bad: Sequence[str]) -> dict[str, weather.Hours]:
        """A week of calm at Ben Gurion and at the other airport of the day `top`, but for strong gusts at the ends in
        `bad` in the hour its plane is due there."""
        week = [self.last.replace(minute=0, second=0, microsecond=0) + n * HOUR for n in range(-24, 24 * 7)]
        found = {code: dict.fromkeys(week, FINE) for code in (weather.HOME, top.airport)}
        for code in [{HERE: weather.HOME, THERE: top.airport}[end] for end in bad]:
            due = weather.due(top.direction, code, top.sched_utc_final)
            found[code][due.replace(minute=0, second=0, microsecond=0)] = STORMY
        return found

    def fits(self, page: str, situation: str, way: str | None) -> bool:
        """Whether the page can show the situation, and says a name for its airline; `way` is the direction its flight
        must have, None for either. The late day is its page's only one ahead: then the page has no delay chance, and no
        line for one."""
        ahead, first = self.ahead(page), self.by_page[page][0]
        partner = self.airline(page) != first.airline
        if self.spoken(page) is None or way not in (None, first.direction):
            return False
        if situation == NONE_AHEAD or not ahead:
            return situation == NONE_AHEAD and not ahead and not partner
        top = ahead[0]
        return (top.label == words.UPCOMING and not top.delayed and top.airport in airports.POSITIONS
                and top.airport != weather.HOME and partner == (situation == PARTNER)
                and (situation != LATE or len(ahead) == 1))


def facts(model: Model, verdicts: Verdicts) -> forecast.HowFacts:
    """What the pages tell of the test on NIGHT, when these verdicts stand."""
    return dataclasses.replace(forecast.how(model.night(verdicts)), upto=NIGHT - counting.CLOSED_AFTER)


class Page(NamedTuple):
    kind: str  # HOW, FLIGHT or FRONT
    state: str  # its name in states() or BESIDE
    name: str  # what the index calls it: its state, or a flight page's number and situation
    path: str  # from the folder of the index
    html: str
    when: str = ""  # when a flight page's bad weather is told
    # of the made-up lines a flight page shows, by their form: where each is read and when it stands
    lines: Mapping[str, tuple[tuple[int, ...], str, str]] = {}


HOW, FLIGHT, FRONT = "How this works", "A flight page", "The front page"


def made_up(page: str) -> str:
    """The page with "Made-up" in its title and its clock stopped half an hour after its last update, and without its
    font preloads: from the disk a browser refuses them, and then the faces themselves."""
    updated = datetime.fromisoformat(re.search(r'data-updated="([^"]+)"', page)[1]).astimezone(timezone.utc)
    now = int((updated + timedelta(minutes=30)).timestamp() * 1000)
    page = re.sub(r'<link rel="preload"[^>]*>\n', "", page).replace("<title>", "<title>Made-up: ", 1)
    return page.replace("</title>", f"</title>\n<script>Date.now = () => {now};</script>", 1)


class Chosen(NamedTuple):
    page: str
    situation: str
    bad: Sequence[str]  # the ends with a storm
    cases: Mapping[tuple[str, bool, bool], Case]  # by LINES' key, the lines its chances have


def choose(model: Model, showing: Mapping[str, Verdicts]) -> dict[str, list[Chosen]]:
    """For each state in `showing` a flight page for each situation, no page twice in a state, and its lines: LINES'
    cases one after the other, each to the first page that can say it. NoPage when no page fits."""
    storms = itertools.cycle(STORMS)
    left = {key: list(cases) for key, cases in LINES.items()}
    used: Counter[str] = Counter()

    def take(key: tuple[str, bool, bool], situation: str, way: str | None) -> Case:
        """The first case not shown yet, or the first of all once each has been, that a page in the situation can say:
        the page of a partner's number always has a name for its airline."""
        case = next(case for case in (*left[key], *LINES[key])
                    if (way is None or case.way in (None, way)) and (case.named or situation != PARTNER))
        if case in left[key]:
            left[key].remove(case)
        return case

    found: dict[str, list[Chosen]] = {}
    for name, verdicts in showing.items():
        new = {half: forecast.slot(model.night(verdicts), half) != "blend" for half in HALVES}
        found[name] = []
        for situation in SITUATIONS:
            bad, way = (), None
            if situation == STORM:  # a page none of whose chances uses the weather says nothing of any storm
                bad, way = next(storms) if facts(model, verdicts).weathered else STORMS[0]
            cases = {}
            if any(new.values()):
                key = CANCELLATIONS, new[CANCELLATIONS], situation != NONE_AHEAD
                cases[key] = take(key, situation, None)
                key = DELAYS, new[DELAYS], True
                cases[key] = LINES[key][0] if situation == LATE else take(key, situation, way)  # hidden on a late day
                way = way or cases[key].way
            fitting = [page for page in model.by_page if model.fits(page, situation, way)
                       and page not in {chosen.page for chosen in found[name]}]
            if not fitting:
                raise NoPage(f"no page left in this model for {situation}")
            page = min(fitting, key=lambda page: used[page])
            used[page] += 1
            found[name].append(Chosen(page, situation, bad, cases))
    return found


LEADS = {"number": "its own history leads", "airline": "its airline's history leads", "airport": "all flights lead",
         "mix": "no history leads"}


def said(model: Model, chosen: Chosen) -> tuple[list[Basis], dict[str, tuple[tuple[int, ...], str, str]]]:
    """The lines of a chosen page as the site would give them (forecast.page): with a flight ahead, but no delay's on a
    late day, and then with none; and of the ones the page shows, Page.lines."""
    row, spoken = model.by_page[chosen.page][0], model.spoken(chosen.page)
    published = model.records.published[model.airline(chosen.page)]
    shown, later, where = [], [], {}
    for (half, new, ahead), case in chosen.cases.items():
        line = basis(half, new, True, case, f"{row.airline} {row.flight_no}", published, spoken, row.direction)
        later.append(dataclasses.replace(line, ahead=False))
        if chosen.situation == NONE_AHEAD:
            line = later[-1]
        elif chosen.situation == LATE and half == DELAYS:
            continue
        else:
            shown.append(line)
        lead = words.LEAD_WORDS[half]
        where[form(f"{lead} {words.worked_line(line, str, marked).text}")] = (
            (HALVES[::-1].index(half), not new, not ahead, LINES[half, new, ahead].index(case)),
            f"{lead[:-1]}, {'from the new version' if new else 'still from the first version'}",
            f"{'When' if ahead else 'With no flight ahead, when'} {LEADS[line.leads]}"
            f"{'' if case.named else ', and no spoken name is kept'}")
    return [*shown, *later], where


def every_page(model: Model) -> tuple[list[Page], list[str]]:
    """The pages of every state, the flight pages in the first folder of their pair of chances; and today's site's own
    for each of them: "How this works", the front page and the same flight pages before the test has a start, with every
    form of the line the site has today."""
    every = states() | BESIDE
    first: dict[tuple[str, ...], str] = {}  # the first state that shows each pair of chances
    for name, verdicts in every.items():
        first.setdefault(tuple(forecast.slot(model.night(verdicts), half) for half in HALVES), name)
    chosen = choose(model, {name: every[name] for name in first.values()})
    pages, today = [], [model.how(None), model.front(None)]
    fronts: dict[bool, str] = {}  # there are two, by whether a chance uses the weather
    for n, (name, verdicts) in enumerate(every.items(), 1):
        folder = f"{n:02}-{re.sub('[^a-z]+', '-', name).strip('-')}"
        told = facts(model, verdicts)
        uses = bool(told.weathered)
        if uses not in fronts:
            fronts[uses] = made_up(model.front(told))
        pages += [Page(HOW, name, name, f"{folder}/how-it-works.html", made_up(model.how(told))),
                  Page(FRONT, name, name, f"{folder}/index.html", fronts[uses])]
        for one in chosen.get(name, ()):
            row = model.by_page[one.page][0]
            lines, where = said(model, one)
            storm = f"On a day with a storm, {when({name}, {name: verdicts}, USES).lower()}" if uses else ""
            pages.append(Page(FLIGHT, name, f"{row.airline} {row.flight_no}: {one.situation}", f"{folder}/{one.page}",
                              made_up(model.flight(one.page, one.situation, verdicts, one.bad, lines)), storm, where))
            today.append(model.flight(one.page, one.situation, None))
            today += [f"<p>{words.worked_line(line, views.e, views.d).text}</p>" for line in lines
                      if line.half == CANCELLATIONS and not line.new]
    return pages, today


# --- the index ---------------------------------------------------------------------------------------

OPEN, CLOSE = "\ue000", "\ue001"  # around a string from the airport's data, in a block's text
PARAGRAPHS = {"p", "li", "h1", "h2", "h3", "summary", "label"}
VOID = {"meta", "link", "input", "br"}
FIGURE = re.compile(r"\d(?:[\d,.:]*\d)?")
CALENDAR = re.compile(r"\b(?:%s)\b" % "|".join(filter(None, (  # each list of months starts with an empty text
    *calendar.month_name, *calendar.month_abbr, *calendar.day_name, *calendar.day_abbr))))
DATA = re.compile(f"{OPEN}[^{CLOSE}]*{CLOSE}")
TOP, FOOT = "The top line of every page", "The foot of every page"
FLIGHT_PLACES = {"fig": "the chances", "one": "the chances", "weather": "bad weather",
                 "worked": "what each chance was worked out from", "support": "the other lines under the chances"}


def marked(data: str) -> str:
    return f"{OPEN}{data}{CLOSE}"


def clean(text: str) -> str:
    return text.replace(OPEN, "").replace(CLOSE, "")


def form(text: str) -> str:
    """The text whatever its figures ("about 8%", "under 1%"), its dates and the airport's names in it, with the ending
    a name takes: two texts of one form read alike."""
    named = re.sub(r"…(?:'s\b|'(?!\w))", "…'s", DATA.sub("…", text))
    return re.sub("(?:about|under) #%", "#%", FIGURE.sub("#", CALENDAR.sub("#", named)))


def sentences(text: str) -> list[str]:
    """The text's sentences, in order; joined by a space they are the text."""
    return re.split(rf"(?<=[.?!]) (?=[A-Z“{OPEN}\d])", text)


def key(sentence: str) -> str:
    """What tells a sentence from the ones already read: its form, without the lead word of a chance's line."""
    for lead in words.LEAD_WORDS.values():
        sentence = sentence.removeprefix(f"{lead} ")
    return form(sentence)


class Block(NamedTuple):
    """A paragraph, a heading or an item of a list, one cell; or a table, whole."""
    rows: tuple[tuple[str, ...], ...]
    within: tuple[str, ...]  # the elements it is in and their classes, its own the last
    heading: str | None  # the <h2> it stands under
    hidden: bool  # until the page's script shows it

    @property
    def text(self) -> str:
        return " ".join(cell for row in self.rows for cell in row)

    @property
    def pieces(self) -> list[str]:
        """What is read of it or left out: a sentence at a time, a table whole."""
        return [self.text] if "table" in self.within else sentences(self.text)


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[Block] = []
        self.open: list[tuple[str, tuple[str, ...], bool]] = []  # each element's tag, classes and `hidden`
        self.rows: list[list[str]] | None = None  # the block being read
        self.heading: str | None = None

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in VOID:
            return
        given = dict(attrs)
        self.open.append((tag, tuple((given.get("class") or "").split()), "hidden" in given))
        if self.rows is None and tag in PARAGRAPHS | {"table"}:
            self.rows = [] if tag == "table" else [[""]]
        elif self.rows is not None and tag == "tr":
            self.rows.append([])
        elif self.rows is not None and tag in ("td", "th"):
            self.rows[-1].append("")
        elif self.open[-1][:2] == ("span", ("d",)):
            self.handle_data(OPEN)

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        """A shape in a drawing: it holds no text."""

    def handle_data(self, data: str) -> None:
        if self.rows and self.rows[-1]:
            self.rows[-1][-1] += data

    def handle_endtag(self, tag: str) -> None:
        if self.open[-1][:2] == ("span", ("d",)):
            self.handle_data(CLOSE)
        elif self.rows is not None and tag in PARAGRAPHS | {"table"}:
            rows = tuple(tuple(" ".join(cell.split()) for cell in row) for row in self.rows)
            if tag == "h2":
                self.heading = clean(rows[0][0])
            self.found.append(Block(rows, tuple(name for tag_, classes, _ in self.open for name in (tag_, *classes)),
                                    self.heading, any(hidden for *_, hidden in self.open)))
            self.rows = None
        self.open.pop()


def blocks(page: str) -> list[Block]:
    """The page's text, block by block, in its order; a block with no word in it (a day of the strip) is left out."""
    reader = _Reader()
    reader.feed(page)
    reader.close()
    return [block for block in reader.found if any(c.isalpha() for c in block.text)]


def place(kind: str, block: Block) -> str:
    """The part of a page the block stands on, as the index names it."""
    if "header" in block.within:
        return TOP
    if "footer" in block.within:
        return FOOT
    if kind == FLIGHT:
        return f"{kind}: " + next((where for name, where in FLIGHT_PLACES.items() if name in block.within),
                                  "its title, its days and what changed")
    return f"{kind}: {'at the top' if block.heading is None or 'h1' in block.within else block.heading}"


def _result(verdicts: Verdicts, half: str) -> str:
    v = next((v for v in verdicts if v.half == half), None)
    if v is None:
        return "undecided"
    return (NEAR if v.total == "nearer" else PASS) if v.passed else "not passed"


RESULTS = "undecided", PASS, NEAR, "not passed"


def ranked(page: Page, verdicts: Verdicts) -> Iterator[tuple[Block, tuple[int, ...], str]]:
    """The page's blocks, each with its rank in its place and the group it is read in: the test by half and then by
    result, and a flight page's lines by chance and then by version. Anywhere else the pages' own order stands."""
    half, under = None, False
    for block in blocks(page.html):
        if page.kind == FLIGHT and "worked" in block.within:
            yield block, *page.lines.get(form(block.text), ((), "", ""))[:2]
        elif page.kind == HOW and block.heading == words.THE_TEST and "h2" not in block.within:
            for each in HALVES:
                if block.text.startswith(f"{each.capitalize()}: "):
                    half, under = each, False
            if half is None:
                yield block, (0,), "What is tested"
            elif under:
                yield block, (9,), "Under the last table"
            else:
                result = _result(verdicts, half)
                yield block, (1 + HALVES.index(half), RESULTS.index(result)), f"{half.capitalize()}, {result}"
            under = under or "table" in block.within
        else:
            yield block, (), ""


# --- when a paragraph stands

Rule = Callable[[trial.Verdict | None, trial.Verdict | None], bool]  # of the delays' verdict and the cancellations'


def _passed(v: trial.Verdict | None) -> bool:
    return v is not None and v.passed


def _failed(v: trial.Verdict | None) -> bool:
    return v is not None and not v.passed


def _uses(v: trial.Verdict | None) -> bool:
    return _passed(v) and v.weather_kept


def _either(rule: Callable[[trial.Verdict], bool]) -> Rule:
    """Whether the rule holds for a verdict that was taken."""
    return lambda d, c: any(v is not None and rule(v) for v in (d, c))


KEPT, LEFT_OUT = " with the weather", " without the weather"


def _of_one(half: str, other: str) -> list[tuple[str, Rule]]:
    """What can be said of one half's verdict, or of one part of it, beside the other's."""
    def rule(told: Rule) -> Rule:
        return told if half == DELAYS else lambda d, c: told(c, d)
    said_of_other = (("are undecided", lambda o: o is None), ("did not", _failed))
    return [(text, rule(told)) for text, told in (
        (f"While the {half} are undecided", lambda v, o: v is None),
        (f"Once the {half} are decided", lambda v, o: v is not None),
        (f"When only the {half} are decided", lambda v, o: v is not None and o is None),
        (f"When the {half} passed", lambda v, o: _passed(v)),
        (f"When the {half} did not pass", lambda v, o: _failed(v)),
        (f"When the {half}' total fits", lambda v, o: v is not None and v.total == "fits"),
        (f"When the {half}' total passes only by being nearer", lambda v, o: v is not None and v.total == "nearer"),
        (f"When the {half}' total does not pass", lambda v, o: v is not None and v.total == "neither"),
        (f"When the {half}' highest chances pass", lambda v, o: v is not None and v.tenth_holds),
        (f"When the {half}' highest chances do not pass", lambda v, o: v is not None and not v.tenth_holds),
        (f"Unless the {half} passed", lambda v, o: not _passed(v)),
        (f"When only the {half} passed", lambda v, o: _passed(v) and not _passed(o)),
        (f"When both passed and only the {half} kept the weather",
         lambda v, o: _uses(v) and _passed(o) and not _uses(o)),
        *((f"When the {half} passed{more} and the {other} {ending}",
           lambda v, o, holds=holds, more=more: _passed(v) and holds(o) and (not more or _uses(v) == (more == KEPT)))
          for ending, holds in said_of_other for more in ("", KEPT, LEFT_OUT)),
        (f"When the {half} did not pass and the {other} are undecided", lambda v, o: _failed(v) and o is None))]


USES: list[tuple[str, Rule]] = [
    ("When both chances use the weather", lambda d, c: _uses(d) and _uses(c)),
    ("When only the chance of a delay uses the weather", lambda d, c: _uses(d) and not _uses(c)),
    ("When only the chance of being cancelled uses the weather", lambda d, c: _uses(c) and not _uses(d))]
RULES: list[tuple[str, Rule]] = [
    ("In every state", lambda d, c: True),
    ("While both are undecided", lambda d, c: d is None and c is None),
    ("Once one or both are decided", _either(lambda v: True)),
    ("Once both are decided", lambda d, c: None not in (d, c)),
    ("When both passed", lambda d, c: _passed(d) and _passed(c)),
    ("When both did not pass", lambda d, c: _failed(d) and _failed(c)),
    ("While neither has passed", lambda d, c: not _passed(d) and not _passed(c)),
    *USES,
    ("When a chance uses the weather", lambda d, c: _uses(d) or _uses(c)),
    ("While no chance uses the weather", lambda d, c: not _uses(d) and not _uses(c)),
    ("When one or both passed, and no chance uses the weather",
     lambda d, c: (_passed(d) or _passed(c)) and not _uses(d) and not _uses(c)),
    ("When both passed without the weather", lambda d, c: _passed(d) and _passed(c) and not _uses(d) and not _uses(c)),
    ("When both left the weather out", lambda d, c: None not in (d, c) and not d.weather_kept and not c.weather_kept),
    ("Unless both left the weather out", lambda d, c: None in (d, c) or d.weather_kept or c.weather_kept),
    ("When the average error passes in one test or both", _either(lambda v: v.error_lower)),
    ("When the average error fails in one test or both", _either(lambda v: not v.error_lower)),
    ("When the new version leads by what could be luck in one test or both",
     _either(lambda v: v.luck and v.ahead == "model")),
    ("When the first version leads by what could be luck in one test or both",
     _either(lambda v: v.luck and v.ahead == "blend")),
    ("When the two versions are level in one test or both", _either(lambda v: v.ahead == "level")),
    ("When one test or both kept the weather", _either(lambda v: v.weather_kept)),
    ("When the weather made the average error worse in one test or both",
     _either(lambda v: v.weather[0] > v.weather[1])),
    ("When the weather changed nothing in one test or both", _either(lambda v: v.weather[0] == v.weather[1])),
    ("When a count of the highest chances is not whole", _either(lambda v: any(x.denominator > 1 for x in v.tenth))),
    *_of_one(DELAYS, CANCELLATIONS), *_of_one(CANCELLATIONS, DELAYS)]


def when(on: set[str], every: Mapping[str, Verdicts], rules: Sequence[tuple[str, Rule]] = RULES) -> str:
    """In words, when a paragraph stands that stands in the states `on` of `every`, and in no other: the first rule that
    holds in just those; "" when none does."""
    halves = {name: [next((v for v in verdicts if v.half == half), None) for half in HALVES]
              for name, verdicts in every.items()}
    return next((text for text, rule in rules if {name for name, pair in halves.items() if rule(*pair)} == on), "")


# --- the page to read

class Entry(NamedTuple):
    rank: tuple[int, ...]
    group: str
    block: Block
    page: Page  # one that has the block where it is read, and shows it when any does
    on: dict[str, str]  # all that have it: the state of each, by its path


def merged(orders: Iterable[Sequence[str]]) -> list[str]:
    """The paragraphs of several pages in one order, each page's own; one that a page has twice goes by the second, and
    where two pages disagree the first one stands. Where that leaves a choice, what comes second on a page goes first
    and what nothing follows goes last, so that the ways a part can open, or end, stand together; then the one found
    first."""
    after: dict[str, set[str]] = {}
    second: set[str] = set()

    def leads(one: str, other: str) -> bool:
        seen, left = set(), [one]
        while left:
            told = left.pop()
            if told not in seen:
                seen.add(told)
                left += after[told]
        return other in seen

    for order in orders:
        own = list(dict.fromkeys(reversed(order)))[::-1]
        second.update(own[1:2])
        for told in own:
            after.setdefault(told, set())
        for one, other in itertools.pairwise(own):
            if not leads(other, one):
                after[one].add(other)
    left, out = list(after), []
    while left:
        held = set().union(*(after[told] for told in left))
        out.append(min((told for told in left if told not in held),
                       key=lambda told: (not after[told], told not in second)))
        left.remove(out[-1])
    return out


def _told(block: Block, read: set[str]) -> tuple[str, bool]:
    """The block for the index, and whether there is anything in it to read: what is not in `read` yet, which gains it.
    A run of the rest is cut to "…", unless there is nothing else."""
    fresh = [key(piece) not in read for piece in block.pieces]
    read |= {key(piece) for piece in block.pieces}
    if "table" in block.within:
        head, *body = [[html.escape(clean(cell)) for cell in row] for row in block.rows]
        return "\n".join(['<div class="table-card">', "<table>",
                          f"<tr>{''.join(f'<th>{cell}</th>' for cell in head)}</tr>",
                          *(f"<tr>{''.join(f'<td>{cell}</td>' for cell in row)}</tr>" for row in body), "</table>",
                          "</div>"]), any(fresh)
    out: list[str] = []
    for piece, new in zip(block.pieces, fresh):
        if new or not any(fresh):
            out.append(html.escape(clean(piece)))
        elif out[-1:] != ["…"]:
            out.append("…")
    return f"<p>{' '.join(out)}</p>", any(fresh)


def _entry(entry: Entry, told: str, stands: str) -> str:
    """The paragraph, and under it when it stands, with a link that opens a page at the place."""
    page, link = entry.page, quote(entry.page.path)
    if not entry.block.hidden:
        starts = re.match(r".{1,80}(?= |$)|\S+", clean(entry.block.rows[0][0]))[0]
        link += f"#:~:text={quote(starts, safe='').replace('-', '%2D')}"
    name = page.name.partition(":")[0] if page.kind == FLIGHT else "it on a page"
    return "\n".join(['<div class="read">', told,
                      f'<p class="note">{f"{html.escape(stands)}. " if stands else ""}'
                      f'<a href="{html.escape(link)}">See {html.escape(name)}</a></p>', "</div>"])


def _stands(entry: Entry, every: Mapping[str, Verdicts], pages: Sequence[Page]) -> str:
    if "footer" in entry.block.within or "header" in entry.block.within:
        return ("On every page" if len(entry.on) == len(pages) else
                "On a flight page with a chance that used the weather")
    if entry.page.kind == FLIGHT:
        line = entry.page.lines.get(form(entry.block.text))
        return line[2] if line else entry.page.when if "weather" in entry.block.within else ""
    heading = "A new heading. " if "h2" in entry.block.within else ""
    return heading + when(set(entry.on.values()), every)


STYLE = """.read { margin-top: 22px; max-width: 44em; } .read > p { margin: 0; } .read .note { margin-top: 2px; }
main h3 { margin-top: 36px; } details { margin-top: 28px; } main ul ul { padding-left: 1.25em; }"""


def _list(items: Iterable[str]) -> str:
    return "\n".join(["<ul>", *(f"<li>{item}</li>" for item in items), "</ul>"])


def _not_shown() -> list[str]:
    """The approved lines that stand on no page, and why."""
    one = [words.worked_line(dataclasses.replace(
        basis(DELAYS, True, True, Case((2, 0), (1, late)), "LH 697", "", "Lufthansa", "D"), leads="airline")).text
        for late in (1, 0)]
    return [f"“{html.escape(line)}” (W-page-10). An airline with one flight never leads: even at the smallest weight "
            "that is tried, 5 flights, one flight is a sixth of its airline's figure." for line in one] + [
        "The line for a version withdrawn before its night (W-how-26). It is not built."]


def index(pages: Sequence[Page], today: Sequence[str], updated: str, every: Mapping[str, Verdicts]) -> str:
    """The page to read: every paragraph of `pages` once, whatever its figures, dates and names, under its place, in the
    order of `ranked`; one that says nothing beyond `today`'s pages and the ones above it is folded away at the end of
    its place. Then what is approved and on no page, and every page by its state, whose verdicts `every` gives.
    `updated` is the time of the list the flights are from. A line kept hidden for when its flight has left is passed
    over: the pages with no flight ahead show its form."""
    read = {key(piece) for page in today for block in blocks(page) for piece in block.pieces}
    places: dict[str, dict[str, Entry]] = {}
    orders: dict[str, dict[str, list[tuple[str, tuple[int, ...]]]]] = {}  # by place and page, its own order
    for page in pages:
        for block, rank, group in ranked(page, every[page.state]):
            if block.hidden and "worked" in block.within:
                continue
            here, told = place(page.kind, block), form(block.text)
            where = places.setdefault(here, {})
            if "h2" in block.within and page.kind != FLIGHT and key(block.text) in read:  # the place's own name
                continue
            had = where.get(told)
            if had is None or (had.block.hidden, had.rank) > (block.hidden, rank):
                where[told] = Entry(rank, group, block, page, {} if had is None else had.on)
            where[told].on[page.path] = page.state
            if page.kind != FLIGHT and here not in (TOP, FOOT):  # a flight's days come in any order
                orders.setdefault(here, {}).setdefault(page.path, []).append((told, rank))
    places |= {where: places.pop(where) for where in (TOP, FOOT) if where in places}  # the two shared by all, last

    sections, contents = [], []
    for n, (where, entries) in enumerate(places.items(), 1):
        new, old, group, count = [], [], "", 0
        order = merged([told for told, rank in own if entries[told].rank == rank]
                       for own in orders.get(where, {}).values()) or list(entries)
        for entry in sorted((entries[told] for told in order), key=lambda entry: entry.rank):
            told, fresh = _told(entry.block, read)
            item = _entry(entry, told, _stands(entry, every, pages))
            if entry.group != group and (fresh or entry.page.kind == FLIGHT):
                group = entry.group
                new.append(f"<h3>{html.escape(group)}</h3>")
                if not fresh:
                    lead = html.escape(group.partition(",")[0])
                    new.append(f"<p class=\"note\">Today's words with “{lead}:” in front. They are folded away at the "
                               "end of this part.</p>")
            (new if fresh else old).append(item)
            count += fresh
        contents.append(f'<a href="#part-{n}">{html.escape(where)}</a>: '
                        f"{f'{count} to read' if count else 'nothing new'}")
        sections += [f'<section id="part-{n}">', f"<h2>{html.escape(where)}</h2>", *new]
        if old:
            sections += ["<details>", f"<summary>Already read, or on the site today: {len(old)}</summary>", *old,
                         "</details>"]
        sections.append("</section>")

    listed = []
    for _, own in itertools.groupby(pages, key=lambda page: page.state):
        how, *others = [f'<a href="{html.escape(quote(page.path))}">{html.escape(page.name)}</a>'
                        for page in own if page.kind != FRONT]
        listed.append(how + (f"\n{_list(others)}" if others else ""))
    return "\n".join([
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n<meta name="robots" content="noindex">',
        "<title>Made-up pages: every outcome of the test</title>",
        f'<link rel="stylesheet" href="style.css">\n<style>\n{STYLE}\n</style>\n</head>\n<body>\n<main>',
        "<h1>Made-up pages</h1>",
        "<p>Take every figure here as invented. The start of the test, its verdicts and tables, the weights, the "
        "level, the weather, the delay of a flight ahead and the counts in the “Worked out from” lines are made up. "
        "Only the flights, and the other counts of past flights, are the airport list's own, so on a flight's page the "
        f"lines don't agree with each other. {html.escape(updated)}.</p>",
        "<p>Each paragraph stands here once, under the part of a page it is on, with when it stands and a link to a "
        "page that shows it. Two that differ only in a number, a date or a name count as one. “…” is what was "
        "already said further up, or is on the site today. A paragraph with nothing else in it is folded away at the "
        "end of its part.</p>",
        "<p>On those pages the clock stands half an hour after their last update, so a flight ahead stays ahead. Links "
        "to other days and other flights lead to pages that were not made.</p>",
        _list([*contents, '<a href="#not-shown">Approved, and on no page here</a>',
               '<a href="#every-page">Every page, by its state</a>']), *sections,
        '<section id="not-shown">', "<h2>Approved, and on no page here</h2>", _list(_not_shown()), "</section>",
        '<section id="every-page">', "<h2>Every page, by its state</h2>", _list(listed), "</section>",
        "</main>\n</body>\n</html>\n"])


# --- the folder --------------------------------------------------------------------------------------

def write(out: Path, files: Mapping[str, str | bytes]) -> None:
    """Without the site build's marker, so that scripts/publish.sh refuses the folder."""
    for name, content in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())


def faults(site: Path) -> list[str]:
    """What the upload check finds in one state's folder, as its own command words it."""
    return [f"{site.name}/{name}: {phrase!r}" for name, phrase in check.scan(site)] + [
        f"{site.name}/{name}: {check.lacks(which)}" for name, which in check.missing_notices(site)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", type=Path, required=True, help="the folder of a data model")
    parser.add_argument("--out", type=Path, required=True, help="a new or empty folder")
    args = parser.parse_args(argv)
    if not (args.model / "flights.parquet").exists():
        print(f"no model under {args.model}", file=sys.stderr)
        return 2
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        print(f"{args.out} is not a new or empty folder; nothing written", file=sys.stderr)
        return 2
    model = Model(*load(args.model))
    try:
        pages, today = every_page(model)
    except NoPage as err:
        print(f"{err}; nothing written", file=sys.stderr)
        return 2
    static = {name: (build.STATIC / name).read_bytes() for name in ("style.css", "search.js", "fromhere.js")}
    static |= {f"fonts/{name}": (build.STATIC / "fonts" / name).read_bytes() for name in build.FONT_FILES}
    folders = list(dict.fromkeys(page.path.partition("/")[0] for page in pages))
    write(args.out, {"index.html": index(pages, today, words.updated_at(model.last), states() | BESIDE), **static,
                     **{f"{folder}/{name}": content for folder in folders for name, content in static.items()},
                     **{page.path: page.html for page in pages}})
    refused = [fault for folder in folders for fault in faults(args.out / folder)]
    for fault in refused:
        print(fault, file=sys.stderr)
    print(f"{len(folders)} states, {sum(page.kind == FLIGHT for page in pages)} flight pages, "
          f"{'NOT every' if refused else 'every'} page through the upload check -> {args.out}/index.html")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
