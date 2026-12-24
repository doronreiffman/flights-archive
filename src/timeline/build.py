"""Build the site: python -m timeline.build --model data/model --out site (docs/site-redesign.md, "How it is built").

The build hands back, with its files or counts, the night's facts (docs/nightly-site.md, section 3, "The build and its
checks"): the board time, the story, the airlines waiting for a spoken name and those whose partner lines took the
fallback, the airport's own name title-cased (docs/nightly-site.md, "A missing spoken name"); and the four sentence
checks' readings. A sentence on "How this works" that no longer holds stops the build (sentences.py;
docs/nightly-site.md, "The sentence checks").

Every chance is worked out once a build (forecast.py), and handed back too, for the night to store. With the forecast's
recipe on, the build also reads the folder of stored weather, chance and verdict files: --inputs
(docs/forecast-model.md, "Where it runs"). On the first night a half's test has closed, its verdict comes back with the
chances, and the pages of that build already follow it. The command refuses such a build: only the night stores a
verdict.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import NamedTuple

from model.report import ATTRIBUTION
from model.rules import GAP_HOURS

from . import blend, chances, counting, display, flights, forecast, names, record, sentences, views, words
from .inputs import Folder
from .load import load
from .recipe import LIVE, Recipe

STATIC = Path(__file__).parent / "static"
MARKER = ".timeline-site"
# The four faces the style sheet names, and their licence, served beside them (docs/site-redesign.md, "Look A"): copied
# byte for byte, since the faces are binary and the licence keeps its own line ends.
FONT_FILES = ("sans-cond-300.woff2", "sans-cond-400.woff2", "sans-cond-600.woff2", "hebrew-sans-400.woff2",
              "LICENSE.txt")
# The board keeps a past flight at least this long and lists a flight this far ahead (measured on 61 boards, 12 to 27 October 2026).
BOARD_KEEPS = timedelta(hours=22)
BOARD_AHEAD = timedelta(hours=72)
CHART_DAYS = 14  # past days (today included) with flights on the front page's chart; every later day is added


@dataclass(frozen=True)
class Facts:
    """What a build knows that the night needs besides its files (docs/nightly-site.md, section 3). `story` is the
    front page's story, its flight page's title and its day ("IZ 991 · Tel Aviv to Athens, 28 October"), None with
    no story."""
    board_time: datetime  # the last sighting (counting.last_sighting), the model's naive UTC: every page's data-updated
    story: str | None
    names_waiting: tuple[tuple[str, str, int, str], ...]  # names.waiting: names.needed's rows with no kept name
    names_fallback: tuple[str, ...]  # the airlines, by code and sorted, whose pages' partner lines took names.fallback
    readings: tuple[sentences.Reading, ...] = ()  # sentences.read's four, as checked; none with the checks off


class Site(NamedTuple):
    files: dict[str, str | bytes]  # every file of the site, by path
    facts: Facts
    forecast: forecast.Result  # the chances its pages show


class Built(NamedTuple):
    counts: dict[str, int]  # "days", "flight_pages" and "flights" (flight numbers)
    facts: Facts
    forecast: forecast.Result


class VerdictByHand(Exception):
    """A build by hand would decide a half's test. It says nothing of which half, or how it went."""


def _utc(day: date) -> datetime:
    """Midnight starting a local Israel date, as naive UTC like the model's times."""
    return datetime.combine(day, time(), tzinfo=words.ISRAEL).astimezone(timezone.utc).replace(tzinfo=None)


def _partial_days(days: set[date], first_check: datetime, last_check: datetime) -> set[date]:
    """Days the records may not hold whole: they began after the board stopped listing the day's earliest
    flights, or ended before it listed the day's latest."""
    out = set()
    for day in days:
        start, end = _utc(day), _utc(day + timedelta(days=1))
        partial = first_check > start + BOARD_KEEPS or last_check < end - BOARD_AHEAD
        if partial:
            out.add(day)
    return out


def key(r: flights.Row) -> blend.Key:
    """The flight number and direction a row's page is for."""
    return r.airline, r.flight_no, r.direction


def days_ahead(by_page: dict[str, list[flights.Row]], page_flights: dict[str, list[counting.Flight]],
               last: datetime) -> list[chances.DayAhead]:
    """Every page's days ahead of `last`, the last sighting, as the chances are worked out for them: page by page, each
    page's in time order. `page_flights` are the flights (C1) of each page's rows. A free rule the forecast's recipe
    uses, held by what it returns (tests/test_forecast_free_rules.py)."""
    days = []
    for page, page_rows in sorted(by_page.items()):
        airline = views.page_flight(page_rows, last, page_flights[page]).airline
        days += [chances.DayAhead(flight_id=r.flight_id, key=key(r), airline=airline, airport=r.airport,
                                  sched_utc=r.sched_utc_final, upcoming=r.label == words.UPCOMING, delayed=r.delayed)
                 for r in views._days(page_rows, last)[1]]
    return days


# check_sentences is for tests only, since a made-up model never clears sentence 5's floor; every other caller leaves it
# on (main passes nothing).
def render(table: list[dict], obs: list[dict], snaps: list[dict], *, inputs: Folder = Folder(None),
           recipe: Recipe = LIVE, check_sentences: bool = True) -> Site:
    """Every file of the site, by path, from the model's flights table, observations and snapshots as `load`
    returns them: the pages, scripts and style sheet as text, the fonts and their licence as bytes; the build's facts;
    and its chances, by `recipe` and the stored files in `inputs`, none of which is opened while the recipe is off.
    Pure: the same rows and files give the same site, facts and chances. SentenceError when a guarded sentence on "How
    this works" no longer holds (sentences.check)."""
    undated = [f"{f['airline']} {f['flight_no']}" for f in table if f["sched_local_final"] is None]
    if undated:
        raise ValueError(f"{len(undated)} flights have no final scheduled time ({undated[:10]}); "
                         "every flight must land on a day page")
    # The records once, for the front page's rates and the flight pages' chances, and the counting rule's flights (C1),
    # as of the last sighting. The forecast's recipe chooses that moment (chances.moment), since every stored chance is
    # made from it; this file only passes it on.
    now = chances.moment(table, obs, snaps)
    first_check, last_check, c1_flights, records = snaps[0]["fetched_at"], now.last, now.flights, now.blended
    gaps = counting.holes(snaps)  # the counting rule's own holes, so the pages and the figures read the same gaps
    # A first record in the records' first list or the first list after a hole reads "Already on the list": a record's
    # observed_at is its snapshot's fetched_at, the time each of these is (tests/test_timeline_build.py).
    resumes = frozenset({first_check} | {end for _, end in gaps})
    rows = flights.make_rows(table, obs, last_check, GAP_HOURS, resumes)
    flights.check_unique(rows)
    flights_ = flights.group_flights(rows, table, last_check)
    infos = flights.day_infos(flights_, last_check, _partial_days({r.day for r in rows}, first_check, last_check))
    shown = [i for i in infos if i.state != "ahead"][-CHART_DAYS:]
    chart_days = shown + [i for i in infos if i.state == "ahead"]
    censored = {f["flight_id"]: f["cancel_lead_censored"] for f in table}
    by_page: dict[str, list[flights.Row]] = {}
    for r in rows:
        by_page.setdefault(r.page, []).append(r)

    # The build stops when the delay line's "It's about the same however soon you fly." no longer holds, or one of the
    # four sentences the sentence checks guard.
    blend.flat_delays(table, obs, snaps, records.airport)
    readings: tuple[sentences.Reading, ...] = ()
    if check_sentences:
        readings = sentences.read(table, c1_flights, records)
        sentences.check(readings)
    summary = display.summary(table, obs, snaps)
    story = flights.featured(flights_, censored)
    told = None if story is None else (story, flights.page_title(by_page[story.page]))  # its flight page's title
    partners, others = flights.partners(flights_, table), flights.others(flights_)
    # Each page's flights (C1), and the airlines whose partner lines take the fallback: a partner line names the
    # airline a page's flight is grouped under (C8) by its spoken name, and one with no kept name by the airport's own
    # name, title-cased (views.flight_page; docs/nightly-site.md, "A missing spoken name").
    of = counting.flight_of(c1_flights)
    by_id = {f["flight_id"]: f for f in table}
    page_flights = {page: [of[r.flight_id] for r in page_rows] for page, page_rows in by_page.items()}
    fallback = sorted({airline for page, page_rows in by_page.items()
                       for airline in [views.page_flight(page_rows, last_check, page_flights[page]).airline]
                       if airline != page_rows[0].airline and names.spoken(airline) is None})
    worked_out = forecast.work_out(now, days_ahead(by_page, page_flights, last_check),
                                   inputs if recipe.on else Folder(None), recipe)
    # What "How this works" tells of the forecast model's test, from its start on; and with that start the line at the
    # foot of every page changes, so every page is told of it.
    facts = forecast.how(worked_out)
    started = facts is not None
    files = {"index.html": views.front_page(summary, records.airport, told,
                                            flights.recent_cancellations(flights_), chart_days, infos,
                                            flights.search_entries(rows), last_check,
                                            weather=started and bool(facts.weathered), started=started)}
    files["how-it-works.html"] = views.how_it_works_page(summary, records.airport, ATTRIBUTION, gaps, record.TAG,
                                                         record.COUNTING_START, last_check, facts)
    files["cancellations.html"] = views.cancellations_page(flights_, last_check, started)
    by_day: dict[date, list[flights.ListFlight]] = {}
    for fl in flights_:
        by_day.setdefault(fl.day, []).append(fl)
    for info in infos:
        files[f"day/{info.day:%Y-%m-%d}.html"] = views.day_page(info, by_day[info.day], last_check, started)
    for page, page_rows in sorted(by_page.items()):
        airline = views.page_flight(page_rows, last_check, page_flights[page]).airline
        spoken = views.said(page_rows, airline, records.published)
        shown_there = forecast.page(worked_out, key(page_rows[0]), airline, page_rows, spoken, summary.first_record)
        files[page] = views.flight_page(page_rows, partners, others, last_check, records, page_flights[page], by_id,
                                        spoken, shown_there, started)
    for name in ("search.js", "fromhere.js", "style.css"):
        files[name] = (STATIC / name).read_text(encoding="utf-8")
    for name in FONT_FILES:
        files[f"fonts/{name}"] = (STATIC / "fonts" / name).read_bytes()
    return Site(files, Facts(board_time=last_check,
                             story=None if told is None else f"{told[1]}, {story.day.day} {story.day:%B}",
                             names_waiting=tuple(names.waiting(records, table, c1_flights)), readings=readings,
                             names_fallback=tuple(fallback)), worked_out)


def _siblings(out_dir: Path) -> tuple[Path, Path]:
    return out_dir.with_name(out_dir.name + ".building"), out_dir.with_name(out_dir.name + ".old")


def refuse_foreign(out_dir: Path) -> None:
    """A folder this generator did not make (no marker) is never replaced or deleted: `--out data` must not
    delete the archive copy, and neither may a stray `<out>.building` or `<out>.old` that someone else owns."""
    for folder in (out_dir, *_siblings(out_dir)):
        if folder.exists() and not (folder / MARKER).exists():
            raise SystemExit(f"{folder} exists and was not made by timeline.build (no {MARKER}); refusing to replace it")


def write_site(files: dict[str, str | bytes], out_dir: Path, inputs: str = "none") -> None:
    """Build beside out_dir, then swap: the old site moves aside, then the new one moves in. A crash leaves the
    old site, the new one, or (only between the two renames) neither; every leftover carries the marker, and
    the next build clears it. The marker's second line says which stored files the site was built with: `inputs`."""
    refuse_foreign(out_dir)
    tmp, old = _siblings(out_dir)
    for leftover in (tmp, old):
        if leftover.exists():
            shutil.rmtree(leftover)
    tmp.mkdir(parents=True)
    (tmp / MARKER).write_text(f"Made by timeline.build; replaced whole on every build.\ninputs: {inputs}\n",
                              encoding="utf-8")
    for rel, content in files.items():
        path = tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
    if out_dir.exists():
        out_dir.rename(old)
    tmp.rename(out_dir)
    if old.exists():
        shutil.rmtree(old)


def _stored(inputs_dir: Path) -> int:
    """How many files the folder holds, but for those inputs.Folder passes over: a name that starts with a dot."""
    return sum(p.is_file() and not p.name.startswith(".") for p in inputs_dir.rglob("*"))


def build(model_dir: Path, out_dir: Path, inputs_dir: Path | None = None, *, recipe: Recipe = LIVE,
          check_sentences: bool = True, by_hand: bool = False) -> Built:
    """The site of the model in `model_dir`, written whole to `out_dir`; its counts, its facts and its chances. A stop
    in `render`, a sentence check's among them, leaves `out_dir` as it was. `inputs_dir` is the folder of stored
    weather, chance and verdict files, which a `recipe` that is on cannot do without. `check_sentences` as for
    `render`. `by_hand`: VerdictByHand, with `out_dir` as it was, when the build takes a verdict itself, since nothing
    then stores it."""
    refuse_foreign(out_dir)  # before doing any work
    if recipe.on and inputs_dir is None:
        raise ValueError("the forecast's recipe is on, so the build needs the folder of stored weather, "
                         "chance and verdict files: --inputs")
    if inputs_dir is not None and not inputs_dir.is_dir():
        raise ValueError(f"{inputs_dir} is not a folder, so it holds no stored weather, chance or verdict files")
    table, obs, snaps = load(model_dir)
    files, facts, worked_out = render(table, obs, snaps, inputs=Folder(inputs_dir), recipe=recipe,
                                      check_sentences=check_sentences)
    if by_hand and worked_out.taken:
        raise VerdictByHand
    write_site(files, out_dir, f"{_stored(inputs_dir)} files" if recipe.on else "none")
    return Built({"days": sum(p.startswith("day/") for p in files),
                  "flight_pages": sum(p.startswith("flight/") for p in files), "flights": len(table)}, facts,
                 worked_out)


def main(argv: list[str] | None = None, *, recipe: Recipe = LIVE) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=Path("data/model"))
    parser.add_argument("--inputs", type=Path, help="the folder of stored weather, chance and verdict files")
    parser.add_argument("--out", type=Path, default=Path("site"))
    args = parser.parse_args(argv)
    if not (args.model / "flights.parquet").exists():
        print(f"no model under {args.model}; run model.build first", file=sys.stderr)
        return 2
    try:
        counts = build(args.model, args.out, args.inputs, recipe=recipe, by_hand=True).counts
    except VerdictByHand:
        print("A half's test would be decided by this build, and only the nightly function takes a verdict: it stores "
              "it before any page shows it. Nothing was written. Build from the last published build instead: "
              "scripts/fetch_published.py fetches its model and stored files.", file=sys.stderr)
        return 2
    print(f"{counts['days']} day pages, {counts['flight_pages']} flight pages, {counts['flights']} flight numbers "
          f"-> {args.out}/index.html")
    return 0


if __name__ == "__main__":
    sys.exit(main())
