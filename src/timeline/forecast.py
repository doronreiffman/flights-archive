"""One night's chances, worked out once in the site build (docs/forecast-model.md, "As it stood then", rule 1): the
pages and the stored chance file both read the Result made here, so the two cannot differ.

Not part of the recipe, so it stays free to change, and it holds no rule: what a chance is, which flights count, as of
which moment, what a flag says and how the night is put together are chances.py's and the files it calls; which flights
are scored, whether a half's test has closed and its verdict are trial.py's. This file opens the stored files through
inputs.Folder, hands them on, and keeps what comes back. Two rules are here all the same, held by what they return
(tests/test_forecast_free_rules.py): which chance a page shows after a verdict (`slot`), and when the weather is asked
for no more (`fetch_over`). It also gathers what a page says of the chances it shows (`page`): whose history each rests
on, by the counts the chance itself was worked out from, and where the weather raised one; and what "How this works"
tells of the two halves once their test has started (`how`), with which of the approved lines stand (`lines`). All
times are naive UTC; no clock.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from types import MappingProxyType
from typing import NamedTuple

from . import airports, blend, chances, pooled, trial, weather, words
from .flights import Row
from .inputs import Folder
from .pooled import CANCELLATIONS, DELAYS
from .recipe import HALVES, Limits, Recipe, Weights
from .weather import Hours
from .words import Basis, History, WeatherNote


@dataclass(frozen=True)
class Result:
    """A night's chances and all that its chance file says of them."""
    days: dict[str, chances.Day]  # each day ahead by its flight_id, in the order given
    figures: dict[str, pooled.Figures]  # by half; empty while the recipe is off
    run: datetime | None  # the run of the weather the days' flags were read from; None when its file is not there
    no_position: tuple[str, ...]  # of Ben Gurion and the days' airports, those airports.py does not place
    last: datetime  # the last sighting, the moment of every record here
    blended: blend.Records
    pooled_: pooled.Records | None  # None while the recipe is off
    recipe: Recipe
    # of the halves decided by now alone, by half; nothing is kept of one that is not
    verdicts: dict[str, trial.Verdict] = field(default_factory=dict)  # the stored one, or tonight's
    taken: tuple[str, ...] = ()  # the halves whose verdict is tonight's, for the night to store
    tables: dict[str, trial.Table] = field(default_factory=dict)

    def body(self, written: datetime, build_id: str, commit: str) -> bytes:
        """The night's chance file, for a night with the recipe on (chances.body)."""
        return chances.body(tuple(self.days.values()), written=written, build_id=build_id, board_time=self.last,
                            commit=commit, run=self.run, blended=self.blended, pooled_=self.pooled_,
                            figures=self.figures, recipe=self.recipe)


def work_out(now: chances.Moment, ahead: Sequence[chances.DayAhead], folder: Folder, recipe: Recipe) -> Result:
    """The night's chances of every day in `ahead` (chances.night), with the stored weather in `folder`; and once the
    recipe has a start, what the stored chances and verdicts there say of each half's test (trial.decide)."""
    def hours(run: datetime) -> Mapping[str, Hours] | None:
        stored = folder.weather(run)
        return None if stored is None else stored.hours

    night = chances.night(now, ahead, hours, recipe)
    tonight = weather.tonights_run(now.last)
    tests = {} if recipe.start is None else {half: trial.decide(half, now, folder, recipe.start) for half in HALVES}
    decided = {half: test for half, test in tests.items() if test is not None}
    return Result(days={day.ahead.flight_id: day for day in night.days}, figures=night.figures,
                  run=tonight if tonight in folder.weather_runs() else None,
                  no_position=tuple(sorted({weather.HOME, *(a.airport for a in ahead)} - airports.POSITIONS.keys())),
                  last=now.last, blended=now.blended, pooled_=night.pooled_, recipe=recipe,
                  verdicts={half: test.verdict for half, test in decided.items()},
                  taken=tuple(half for half, test in decided.items() if test.taken),
                  tables={half: test.table for half, test in decided.items()})


def fetch_over(verdicts: Mapping[str, trial.Verdict]) -> bool:
    """Whether the weather is asked for no more: both halves are decided, and both verdicts left it out."""
    return all(half in verdicts and not verdicts[half].weather_kept for half in HALVES)


# --- what a page is given --------------------------------------------------------------------------

class PageChances(NamedTuple):
    """The chances a flight page prints and what it says of them (views.flight_page). It works out none of its own."""
    days: Mapping[str, chances.Day]  # by flight_id; at least the page's days ahead
    next: Mapping[str, chances.Three]  # by half: its next flight's, for when no day is ahead (chances.next_chance)
    slots: Mapping[str, str]  # by half: which of a Three's chances is shown
    # the page's "Worked out from" lines in their order, once a half's new version holds its slot. Until then none is
    # given, and the page has the first version's one line
    lines: tuple[Basis, ...] = ()
    # by flight_id, what a chance that the day shows took from the weather: its flag, "yes" or "no"; no other day
    weather: Mapping[str, str] = MappingProxyType({})
    notes: Mapping[str, WeatherNote] = MappingProxyType({})  # of those days, the ones whose bad weather raised a chance

    @property
    def headline(self) -> tuple[float, float] | None:
        """The next flight's two chances by their slots, the cancellation first. None when either is missing, and the
        page then shows no chance at all."""
        both = tuple(getattr(self.next[half], self.slots[half]) for half in (CANCELLATIONS, DELAYS))
        return None if None in both else both

    @property
    def credit(self) -> bool:
        """Whether a chance the page shows used the weather, so that the page owes its source's credit."""
        return bool(self.weather)


def slot(result: Result, half: str) -> str:
    """Which of a Three's chances the pages show for `half`: the blend's until its test is decided and after a fail;
    after a pass the model's, or the model without its weather number when the verdict left the weather out."""
    verdict = result.verdicts.get(half)
    if verdict is None or not verdict.passed:
        return "blend"
    return "model" if verdict.weather_kept else "plain"


def leads(n: int, a: int, w: Weights) -> str:
    """Whose history a new chance rests on most, with `n` flights counted for the number and `a` for its airline. Of the
    chance's three parts, the number's own n / (n + N), its airline's N / (n + N) x a / (a + A) and all flights', the
    rest, it is the one that is half or more, looked at in this order; "mix" when none is. In whole numbers."""
    whole = (n + w.number) * (a + w.airline)
    parts = {"number": n * (a + w.airline), "airline": w.number * a, "airport": w.number * w.airline}
    return next((who for who, part in parts.items() if 2 * part >= whole), "mix")


def _first_leads(n: int, a: int) -> str:
    """The same for the first version, by the rule its own line has always had."""
    # read for its delay line alone. Its cancellation line is words.worked_out's, which makes this choice itself, by the
    # same two numbers, and reads neither `leads` nor `second`
    if n >= words.MOSTLY_BELOW_NUMBER:
        return "number"
    return "airline" if a >= words.MOSTLY_BELOW_AIRLINE else "airport"


def history(name: str, t: blend.Tally) -> History:
    """A record of the first version, as a page's words take it."""
    return History(name, t.flights, t.cancelled, t.delayed, blend.bad_week(t))


def listed_since(rows: Sequence[Row], last: datetime | None) -> bool:
    """Whether the airport's list has shown a flight of the number since its cancelled one of `last`: one scheduled
    after it and still listed after its time. True when none was cancelled."""
    return last is None or any(r.sched_utc_final > last and r.last_seen_at > last for r in rows)


def _counted(result: Result, half: str, key: blend.Key, airline: str) -> tuple[History, History, datetime | None]:
    """The flights the half's chance on a page counts, whichever version holds its slot: the number's, its airline's,
    and the last cancelled one of the number's. For a delay they are the flights that flew."""
    names = f"{key[0]} {key[1]}", result.blended.published[airline]
    first = result.blended.numbers[key], result.blended.airlines[airline]
    new = slot(result, half) != "blend"
    counts = pooled.counts(half, result.pooled_, key, airline)[:2] if new else ()
    if half == DELAYS:
        flew = counts or [pooled.Count(t.delayed, t.flew) for t in first]
        own, theirs = (History(name, c.n, 0, c.k, None) for name, c in zip(names, flew))
        return own, theirs, None
    if not new:
        own, theirs = map(history, names, first)
        return own, theirs, first[0].last_cancelled
    gone = pooled.cancelled(result.pooled_, key, airline)
    own, theirs = (History(name, c.n, c.k, 0, blend.bad_week(g)) for name, c, g in zip(names, counts, gone))
    return own, theirs, gone[0].last_cancelled


def _basis(result: Result, half: str, key: blend.Key, airline: str, rows: Sequence[Row], spoken: str | None,
           since: date) -> Basis:
    """What the half's line on a page says, in its form with a flight ahead."""
    own, theirs, last = _counted(result, half, key, airline)
    new = slot(result, half) != "blend"
    if new:
        w = result.recipe.weights[half]
        lead, weight = leads(own.flights, theirs.flights, w), w.airline
    else:
        lead, weight = _first_leads(own.flights, theirs.flights), words.MOSTLY_BELOW_AIRLINE
    return Basis(half=half, new=new, leads=lead, number=own, airline=theirs, spoken=spoken,
                 second="airline" if theirs.flights >= weight else "airport", direction=key[2], since=since,
                 upto=result.pooled_.closed_until if new and half == CANCELLATIONS else None, ahead=True,
                 listed_since=listed_since(rows, last))


def _used(result: Result, day: chances.Day) -> tuple[str, ...]:
    """The halves whose chance took the weather's word, of those that a day with chances shows (a day already DELAYED
    shows no delay chance): the new version's with its weather number, that number on, and the day's weather known."""
    if day.flag.value == "unknown":
        return ()
    shown = [half for half in HALVES if half == CANCELLATIONS or day.delay.model is not None]
    return tuple(half for half in shown if slot(result, half) == "model" and result.figures[half].on)


def _raised(result: Result, day: chances.Day, half: str) -> bool:
    """Whether bad weather raised the half's chance on a day that used its flag: the number for it is above 1 and above
    the one for calm weather, and it left the chance higher in every stretch the day shows. A chance at its limit
    (pooled.CAP) without that number is there with it too."""
    if day.flag.value != "yes" or result.figures[half].yes <= max(1.0, result.figures[half].no):
        return False
    shown = day.cancel.values() if half == CANCELLATIONS else [day.delay]
    return all(three.model > three.plain for three in shown)


def _note(result: Result, day: chances.Day, used: tuple[str, ...], city: str) -> WeatherNote | None:
    """What the day says of bad weather; None when it raised no chance the day shows."""
    raised = tuple(half for half in used if _raised(result, day, half))
    if not raised:
        return None
    away = [code for code in day.flag.at if code != weather.HOME]
    return WeatherNote(city=city if away else None, arrival=day.ahead.key[2] == "A", home=weather.HOME in day.flag.at,
                       raised=raised)


def page(result: Result, key: blend.Key, airline: str, rows: Sequence[Row], spoken: str | None,
         since: date) -> PageChances:
    """What the page of the number `key` is given. `rows` are the page's, `airline` is the page's (views.page_flight)
    and `spoken` the name it says for it (views.said), and `since` is the day of the first record. The lines and the
    weather are of the chances the page shows, so a page that shows none has neither."""
    slots = {half: slot(result, half) for half in HALVES}
    coming = {half: chances.next_chance(half, result.blended, result.pooled_, result.figures, key, airline,
                                        result.recipe) for half in HALVES}
    given = PageChances(result.days, coming, slots)
    if set(slots.values()) == {"blend"} or given.headline is None:
        return given
    cities = {r.flight_id: r.city for r in rows}
    ahead = {fid: result.days[fid] for fid in cities if fid in result.days and result.days[fid].cancel}
    delays_ahead = any(getattr(day.delay, slots[DELAYS]) is not None for day in ahead.values())
    cancel, delay = (_basis(result, half, key, airline, rows, spoken, since) for half in (CANCELLATIONS, DELAYS))
    used = {fid: halves for fid, day in ahead.items() if (halves := _used(result, day))}
    notes = {fid: _note(result, ahead[fid], halves, cities[fid]) for fid, halves in used.items()}
    return given._replace(
        lines=(*([cancel] if ahead else []), *([delay] if delays_ahead else []), replace(cancel, ahead=False),
               replace(delay, ahead=False)),
        weather={fid: ahead[fid].flag.value for fid in used},
        notes={fid: note for fid, note in notes.items() if note is not None})


# --- what "How this works" is given -------------------------------------------------------------------

@dataclass(frozen=True)
class HalfFacts:
    """One half's chance on the site and its test. An undecided half has no verdict, table or figures, so nothing here
    can say how it is doing."""
    half: str
    weights: Weights
    slot: str  # which of a Three's chances the site shows
    verdict: trial.Verdict | None  # its figures are the deciding night's and never move
    table: trial.Table | None  # tonight's, once decided
    figures: pooled.Figures | None  # tonight's level and weather numbers, only while the new version holds the slot


@dataclass(frozen=True)
class HowFacts:
    """What the page tells of the two versions and the test between them, once the test has a start."""
    tag: str
    fixed_on: date  # the Israel day before the start, which is the first midnight after the tag was pushed
    start: date
    upto: datetime  # naive UTC: every flight scheduled by then is closed, and so may be in a table
    limits: Limits
    weather_over: bool  # whether the weather is asked for no more
    delays: HalfFacts
    cancellations: HalfFacts

    @property
    def halves(self) -> tuple[HalfFacts, HalfFacts]:
        return self.delays, self.cancellations

    @property
    def weathered(self) -> tuple[str, ...]:
        """The halves whose new version gives the site's chance and kept the weather."""
        return tuple(h.half for h in self.halves if h.slot == "model")


def how(result: Result) -> HowFacts | None:
    """The night's facts for the page. None without a start: the page, and every footer, is then as it was before there
    was a test."""
    start = result.recipe.start
    if start is None:
        return None

    def of(half: str) -> HalfFacts:
        held = slot(result, half)
        return HalfFacts(half, result.recipe.weights[half], held, result.verdicts.get(half), result.tables.get(half),
                         None if held == "blend" else result.figures[half])

    first_day = words.il_time(start).date()
    return HowFacts(tag=result.recipe.version, fixed_on=first_day - timedelta(days=1), start=first_day,
                    upto=result.pooled_.closed_until, limits=result.recipe.limits,
                    weather_over=fetch_over(result.verdicts), delays=of(DELAYS), cancellations=of(CANCELLATIONS))


def lines(facts: HowFacts) -> tuple[str, ...]:
    """Which of W-how-8 to W-how-25 stand on the page, in its order, by the ids of docs/forecast-model-words.md ("Which
    lines stand in which state"). A line on one half alone ends in the half's name; "W-how-8 cancellations" is the first
    version's text on that chance alone, and "W-how-20 both" the last line of W-how-20."""
    new = {h.half for h in facts.halves if h.slot != "blend"}
    if not new:
        chance = ["W-how-8"]
    else:
        chance = ["W-how-9",
                  *(["W-how-11", "W-how-12 cancellations"] if CANCELLATIONS in new else ["W-how-8 cancellations"]),
                  *(["W-how-10", "W-how-12 delays"] if DELAYS in new else ["W-how-14"]),
                  *(["W-how-13"] if facts.weathered else []), "W-how-15"]
    test = ["W-how-19"]
    for h in facts.halves:
        if h.verdict is None:
            test.append(f"W-how-20 {h.half}")
        else:
            luck = h.verdict.luck or h.verdict.ahead == "level"
            test += [f"W-how-{n} {h.half}" for n in (21, 22, *((23,) if luck else ()), 24, 25)]
    if facts.delays.verdict is None and facts.cancellations.verdict is None:
        test.append("W-how-20 both")
    return (*(["W-how-16"] if facts.weathered else []), *chance, *test,
            *(["W-how-17"] if CANCELLATIONS in new else []), *(["W-how-18"] if DELAYS in new else []))
