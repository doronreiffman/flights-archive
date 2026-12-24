"""The site's pages after every outcome of the forecast model's test, from made-up verdicts, to be read before the rules
are fixed (docs/forecast-model.md, "What the traveller reads"). On the night a half of the test is decided the site
changes by itself and nobody looks first. Run from the repository root, on a folder the site is built from:

    PYTHONPATH=src .venv/bin/python scripts/verdict_pages.py --model DIR --out data/forecast/pages

and open index.html there. It gives every paragraph of all the pages once, by the part of a page it stands on, each with
a link to a page that shows it. What it repeats of a paragraph above, or of today's site, is grey or folded away.

Beside it stands one folder for each state of the test, with the style sheet, the scripts and the fonts, so that it
opens from the disk: "How this works", the front page and, in the first folder for each of the nine pairs of chances a
page can show, a flight page for each of SITUATIONS. A few links lead to pages that are not made (other days, other
flights).

The pages come from the site's own functions (timeline.views, by way of timeline.forecast), and no word of them is
written here. Made up are the test's start, the verdicts, the tables, the weights, the level and the weather, and so the
new version's chances; and that a flight ahead is late, where the model may have none. Nothing is learned or scored. The
flights and the counts of past flights are the model's own: what is written stays on this machine, and only the owner
runs this on a model later than the one of 15 November 2026. Three things of a page are changed: its title says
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
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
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

HOUR = timedelta(hours=1)

# --- what is made up ---------------------------------------------------------------------------------

# Weights small enough that every history takes its turn to lead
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


def verdict(half: str, result: str, luck: bool = False, kept: bool = True, **changes) -> trial.Verdict:
    """A verdict whose answers are the ones its figures give; `kept` is whether it kept the weather."""
    made = MADE[half][result]
    new, first = errors = made.close if luck else made.errors
    lead, reach = round(first - new, 6), 0.002 if luck else round(abs(first - new) / 2, 6)
    other = round(new + 0.0004, 6)  # the new version's average error by the other choice on the weather
    return trial.Verdict(**OF_HALF[half] | dict(
        version=TAG, half=half, start=RECIPE.start, weather=(new, other) if kept else (other, new), weather_kept=kept,
        total=made.total, gaps=made.gaps, errors=errors, error_lower=new < first, tenth=made.tenth,
        tenth_holds=made.tenth[0] >= made.tenth[1], passed=result != FAIL, ahead="model" if new < first else "blend",
        lead=(lead, round(lead - reach, 6), round(lead + reach, 6)), luck=luck) | changes)


Verdicts = tuple[trial.Verdict, ...]


def states() -> dict[str, Verdicts]:
    """The 73 states docs/forecast-model.md asks for: both halves undecided; and for each half a pass, a pass by the
    nearer total and a fail, each with and without the luck sentence, with the weather used and not used, and with the
    other half undecided, passed and failed. tests/test_verdict_pages.py holds them to the ones the page's own tests
    use."""
    found: dict[str, Verdicts] = {"both undecided": ()}
    for half, other in (HALVES, HALVES[::-1]):
        for result, luck, kept, beside in itertools.product(MADE[half], (False, True), (True, False),
                                                            (None, PASS, FAIL)):
            name = (f"{half} {result}{' (could be luck)' if luck else ''}, {'with' if kept else 'without'} the "
                    f"weather; {other} {beside or 'undecided'}")
            found[name] = (verdict(half, result, luck, kept), *([verdict(other, beside, kept=kept)] if beside else []))
    return found


LEVEL = MADE[DELAYS][FAIL].errors[1]
BESIDE: dict[str, Verdicts] = {  # what the 73 leave out: two passes of which one kept the weather; two versions level
    "delays passed, with the weather; cancellations passed, without it": (
        verdict(DELAYS, PASS), verdict(CANCELLATIONS, PASS, kept=False)),
    "delays passed, without the weather; cancellations passed, with it": (
        verdict(DELAYS, PASS, kept=False), verdict(CANCELLATIONS, PASS)),
    "delays failed, level with the first version, the weather making no difference; cancellations undecided": (
        verdict(DELAYS, FAIL, luck=True, kept=False, errors=(LEVEL, LEVEL), weather=(LEVEL, LEVEL), ahead="level",
                lead=(0.0, -0.002, 0.002)),)}

SITUATIONS = STORM, CALM, NOT_KNOWN, LATE, NONE_AHEAD, PARTNER = (
    "a storm", "calm weather", "weather not known", "a day already DELAYED", "no flight ahead", "a partner's number")
HERE, THERE = "here", "there"
# Where each storm is, and which way its flight goes when the words tell the two apart: in turn, over the pairs of
# chances of which one uses the weather
STORMS = (((HERE,), None), ((THERE,), "D"), ((THERE,), "A"), ((HERE, THERE), None))
FINE = (20.0, 24000.0, 0.0)  # the wind, the visibility and the snow of an hour
STORMY = (float(LIMITS.gust_kmh), 24000.0, 0.0)
AN_HOUR_LATE = timedelta(minutes=75)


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

    def given(self, page: str, situation: str, verdicts: Verdicts | None,
              bad: Sequence[str] = ()) -> tuple[list[flights.Row], str | None, forecast.PageChances]:
        """What the flight page is given in the situation, with a storm at the ends in `bad`: its rows, the name it says
        for its airline, and its chances."""
        rows, top = self.by_page[page], next(iter(self.ahead(page)), None)
        if situation == LATE:
            rows = [dataclasses.replace(r, delayed=True, est_final=r.sched_final + AN_HOUR_LATE) if r is top else r
                    for r in rows]
        known = None if situation == NOT_KNOWN or top is None else self.weather(top, bad)
        days = chances.work_out(build.days_ahead({page: rows}, self.flown, self.last), self.last, self.records,
                                self.pooled_, TONIGHT, lambda run: known, RECIPE)
        airline = self.airline(page)
        spoken = views.said(rows, airline, self.records.published)
        return rows, spoken, forecast.page(self.night(verdicts, days), build.key(rows[0]), airline, rows, spoken,
                                           self.summary.first_record)

    def weather(self, top: flights.Row, bad: Sequence[str]) -> dict[str, weather.Hours]:
        """A week of calm at Ben Gurion and at the other airport of the day `top`, but for strong gusts at the ends in
        `bad` in the hour its plane is due there."""
        week = [self.last.replace(minute=0, second=0, microsecond=0) + n * HOUR for n in range(-24, 24 * 7)]
        found = {code: dict.fromkeys(week, FINE) for code in (weather.HOME, top.airport)}
        for code in [{HERE: weather.HOME, THERE: top.airport}[end] for end in bad]:
            due = weather.due(top.direction, code, top.sched_utc_final)
            found[code][due.replace(minute=0, second=0, microsecond=0)] = STORMY
        return found

    def flight(self, page: str, situation: str, verdicts: Verdicts | None, bad: Sequence[str] = ()) -> str:
        rows, spoken, shown = self.given(page, situation, verdicts, bad)
        return views.flight_page(rows, self.partners, self.others, self.last, self.records, self.flown[page],
                                 self.by_id, spoken, shown, started=verdicts is not None)

    def fits(self, page: str, situation: str, way: str | None) -> bool:
        """Whether the page can show the situation; `way` is the direction its flight must have, None for either. The
        late day is its page's only one ahead: then the page has no delay chance, and no line for one."""
        ahead, partner = self.ahead(page), self.airline(page) != self.by_page[page][0].airline
        if situation == NONE_AHEAD or not ahead:
            return situation == NONE_AHEAD and not ahead and not partner
        top = ahead[0]
        return (top.label == words.UPCOMING and not top.delayed and way in (None, top.direction)
                and top.airport in airports.POSITIONS and top.airport != weather.HOME
                and partner == (situation == PARTNER) and (situation != LATE or len(ahead) == 1))

    def forms(self, page: str, situation: str, verdicts: Verdicts) -> set[str]:
        """The page's "Worked out from" lines, once a chance has one of its own, whatever their figures and names."""
        lines = self.given(page, situation, verdicts)[2].lines
        return {form(words.worked_line(line, str, marked).text) for line in lines}


def facts(model: Model, verdicts: Verdicts) -> forecast.HowFacts:
    """What the pages tell of the test on NIGHT, when these verdicts stand."""
    return dataclasses.replace(forecast.how(model.night(verdicts)), upto=NIGHT - counting.CLOSED_AFTER)


class Page(NamedTuple):
    kind: str  # HOW, FLIGHT or FRONT
    state: str
    name: str  # what the index calls it: its state, or a flight page's number and situation
    path: str  # from the folder of the index
    html: str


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


def choose(model: Model, showing: Mapping[str, Verdicts]) -> dict[str, list[Chosen]]:
    """For each state in `showing` a flight page for each situation, no page twice in a state. It is the one with the
    most "Worked out from" lines whose form no page before it has, and of two alike the one whose new forms fewer pages
    have, so that few of the approved forms go unread. NoPage when no page fits."""
    storms = itertools.cycle(STORMS)
    options = []
    for name, verdicts in showing.items():
        for situation in SITUATIONS:
            bad, way = (), None
            if situation == STORM:  # a page none of whose chances uses the weather says nothing of any storm
                bad, way = next(storms) if facts(model, verdicts).weathered else STORMS[0]
            options.append((name, situation, bad, {
                page: model.forms(page, situation, verdicts) for page in model.by_page
                if model.fits(page, situation, way)}))
    pages_with = Counter(told for *_, fitting in options for forms in fitting.values() for told in forms)
    found: dict[str, list[Chosen]] = {name: [] for name in showing}
    seen: set[str] = set()
    for name, situation, bad, fitting in options:
        left = [page for page in fitting if page not in {chosen.page for chosen in found[name]}]
        if not left:
            raise NoPage(f"no page left in this model for {situation}")
        page = max(left, key=lambda page: (len(fitting[page] - seen),
                                           sum(Fraction(1, pages_with[told]) for told in fitting[page] - seen)))
        seen |= fitting[page]
        found[name].append(Chosen(page, situation, bad))
    return found


def every_page(model: Model) -> tuple[list[Page], list[str]]:
    """The pages of every state, the flight pages in the first folder of their pair of chances; and today's site's own
    for each of them: "How this works", the front page and the same flight pages before the test has a start."""
    every = states() | BESIDE
    first: dict[tuple[str, ...], str] = {}  # the first state that shows each pair of chances
    for name, verdicts in every.items():
        first.setdefault(tuple(forecast.slot(model.night(verdicts), half) for half in HALVES), name)
    chosen = choose(model, {name: every[name] for name in first.values()})
    pages, today = [], [model.how(None), model.front(None)]
    fronts: dict[bool, str] = {}  # there are two, by whether a chance uses the weather
    for n, (name, verdicts) in enumerate(every.items(), 1):
        folder, state = f"{n:02}-{re.sub('[^a-z]+', '-', name).strip('-')}", name[0].upper() + name[1:]
        told = facts(model, verdicts)
        uses = bool(told.weathered)
        if uses not in fronts:
            fronts[uses] = made_up(model.front(told))
        pages += [Page(HOW, state, state, f"{folder}/how-it-works.html", made_up(model.how(told))),
                  Page(FRONT, state, state, f"{folder}/index.html", fronts[uses])]
        for page, situation, bad in chosen.get(name, ()):
            row = model.by_page[page][0]
            pages.append(Page(FLIGHT, state, f"{row.airline} {row.flight_no}: {situation}", f"{folder}/{page}",
                              made_up(model.flight(page, situation, verdicts, bad))))
            today.append(model.flight(page, situation, None))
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
    """The text whatever its figures, its dates and the airport's names in it: two texts of one form read alike."""
    return FIGURE.sub("#", CALENDAR.sub("#", re.sub("…(?:'s|')(?= )", "…'s", DATA.sub("…", text))))


def sentences(text: str) -> list[str]:
    """The text's sentences, in order; joined by a space they are the text."""
    return re.split(rf"(?<=[.?!]) (?=[A-Z“{OPEN}\d])", text)


class Block(NamedTuple):
    """A paragraph, a heading or an item of a list, one cell; or a table, whole."""
    rows: tuple[tuple[str, ...], ...]
    within: tuple[str, ...]  # the elements it is in and their classes, its own the last
    heading: str | None  # the <h2> it stands under
    hidden: bool  # until the page's script shows it

    @property
    def text(self) -> str:
        return " ".join(cell for row in self.rows for cell in row)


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


class Entry(NamedTuple):
    block: Block
    page: Page  # one that has the block, and shows it when any does
    on: set[str]  # the paths of all that have it


def _told(block: Block, read: set[str]) -> str:
    """The block for the index; a paragraph's sentences that are in `read` already in grey, the others then added."""
    if "table" in block.within:
        head, *body = [[html.escape(clean(cell)) for cell in row] for row in block.rows]
        return "\n".join(['<div class="table-card">', "<table>",
                          f"<tr>{''.join(f'<th>{cell}</th>' for cell in head)}</tr>",
                          *(f"<tr>{''.join(f'<td>{cell}</td>' for cell in row)}</tr>" for row in body), "</table>",
                          "</div>"])
    out = []
    for sentence in sentences(block.text):
        said, known = html.escape(clean(sentence)), form(sentence) in read
        read.add(form(sentence))
        out.append(f'<span class="seen">{said}</span>' if known else said)
    return f"<p>{' '.join(out)}</p>"


def _entry(entry: Entry, told: str, of: int) -> str:
    """The paragraph, and under it how many pages have it, with a link that opens one of them at the place."""
    page, link = entry.page, quote(entry.page.path)
    if entry.block.hidden:
        where = " Hidden there until the page's own script shows it."
    else:
        starts = re.match(r".{1,80}(?= |$)|\S+", clean(entry.block.rows[0][0]))[0]
        where, link = "", f"{link}#:~:text={quote(starts, safe='').replace('-', '%2D')}"
    state = "" if page.name == page.state else f" ({html.escape(page.state)})"
    return "\n".join(['<div class="read">', told,
                      f'<p class="note">On {len(entry.on)} of {of} pages.{where} Open '
                      f'<a href="{html.escape(link)}">{html.escape(page.name)}</a>{state}</p>', "</div>"])


STYLE = """.read { margin-top: 22px; max-width: 44em; } .read > p { margin: 0; } .read .note { margin-top: 2px; }
.seen { color: var(--soft); } details { margin-top: 28px; } main ul ul { padding-left: 1.25em; }"""


def _list(items: Iterable[str]) -> str:
    return "\n".join(["<ul>", *(f"<li>{item}</li>" for item in items), "</ul>"])


def index(pages: Sequence[Page], today: Sequence[str], updated: str) -> str:
    """The page to read: every paragraph of `pages` once, whatever its figures, dates and names, under its place, the
    ones that `today`'s pages have too folded away at the end of it; then every page by its state. `updated` is the
    time of the list the flights are from."""
    before = [block for page in today for block in blocks(page)]
    known = {form(block.text) for block in before}
    read = {form(sentence) for block in before for sentence in sentences(block.text)}
    places: dict[str, dict[str, Entry]] = {}
    for page in pages:
        for block in blocks(page.html):
            where, told = places.setdefault(place(page.kind, block), {}), form(block.text)
            if block.within[-1] == "h2" and page.kind != FLIGHT:  # the place's own name
                continue
            entry = where.setdefault(told, Entry(block, page, set()))
            entry.on.add(page.path)
            if entry.block.hidden and not block.hidden:
                where[told] = Entry(block, page, entry.on)
    places |= {where: places.pop(where) for where in (TOP, FOOT) if where in places}  # the two shared by all, last
    kinds = Counter(page.kind for page in pages)

    sections, contents = [], []
    for n, (where, entries) in enumerate(places.items(), 1):
        of = kinds.get(where.partition(":")[0], len(pages))
        new = [_entry(entry, _told(entry.block, read), of) for told, entry in entries.items() if told not in known]
        old = [_entry(entry, _told(entry.block, set()), of) for told, entry in entries.items() if told in known]
        contents.append(f'<a href="#part-{n}">{html.escape(where)}</a>: '
                        f"{f'{len(new)} to read' if new else 'as on the site today'}")
        sections += [f'<section id="part-{n}">', f"<h2>{html.escape(where)}</h2>", *new]
        if old:
            sections += ["<details>", f"<summary>As on the site today: {len(old)}</summary>", *old, "</details>"]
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
        "level, the weather and the delay of a flight ahead are made up, and the new version's chances are worked out "
        "from them. Only the flights, and the counts of past flights, are the airport list's own. "
        f"{html.escape(updated)}.</p>",
        "<p>Each paragraph stands here once, under the part of the page it is on. Two that differ only in a number, a "
        "date or a name count as one. What is grey was already said further up, or is on the site today; the rest is "
        "to be read. The line under each opens a whole page that has it.</p>",
        "<p>On those pages the clock stands half an hour after their last update, so a flight ahead stays ahead. Links "
        "to other days and other flights lead to pages that were not made.</p>",
        _list([*contents, '<a href="#every-page">Every page, by its state</a>']), *sections,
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
    write(args.out, {"index.html": index(pages, today, words.updated_at(model.last)), **static,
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
