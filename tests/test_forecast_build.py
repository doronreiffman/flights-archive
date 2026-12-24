"""A night's chances in the site build (src/timeline/forecast.py and its use in build.py and views.py;
docs/forecast-model.md, "As it stood then", rule 1): worked out once, for the pages and the chance file alike; the pages
as they were while the blend's chance is the one shown; and the folder of stored files the build reads. Made-up models,
weights and weather. All times are naive UTC."""
import gzip
import hashlib
import inspect
import json
import os
import socket
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from counting_helpers import board
from model import build as model_build
from model_helpers import write_snapshot
from publisher import open_meteo
from publisher_helpers import OFF
from test_forecast_free_rules import verdict
from test_forecast_weather import reply
from test_timeline_build import closing_model, delay_model, text
from test_timeline_flights import first, flight, then
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import airports, blend, build, chances, check, counting, forecast, pooled, sentences, trial, words
from timeline.chances import NO_CHANCE, Day, Three
from timeline.forecast import PageChances
from timeline.inputs import Folder, verdict_key, weather_body, weather_key
from timeline.recipe import HALVES, LIMITS, LIVE, Limits, Recipe, Weights
from timeline.weather import Flag

HOUR = timedelta(hours=1)
ON = Recipe({"delays": Weights(airline=100, number=14), "cancellations": Weights(airline=50, number=20)}, LIMITS, None)
LAST = datetime(2026, 11, 10)  # the last sighting of busy_model
RUN = datetime(2026, 11, 9, 12)  # the run of the weather that night reads
WRITTEN = datetime(2026, 11, 10, 2, 1, 5)
AB100 = "flight/AB100-D.html"
HOW = "how-it-works.html"
SOLD_BY = {("LY", "9102", "D"): "AD", ("AH", "9103", "D"): "AD",  # the pages under a partner
           ("LY", "9614", "D"): "EY", ("LY", "8090", "D"): "UA"}
CANCELLED = dict(outcome="canceled", cancel_lead_min=600.0, cancel_lead_max_min=616.0, cancel_lead_censored=False)


def busy_model() -> tuple[list[dict], list[dict], list[dict]]:
    """delay_model's 200 flown flights, an hour late in one of ten, with 60 more of its departures on time and 24
    cancelled, half of them ten hours before they were due, so that the time left counts; and days ahead of LAST: AB 100
    in 30 hours, and in 60 already an hour late; AC 101 cancelled in 20 hours, and in 40 on to an airport with no
    position; and AD 102, sold in 10 hours as LY 9102, whose airline has no flight of its own here, and in 34 as AH
    9103, whose airline has many."""
    table, obs, _ = delay_model(0)

    def add(fid: str, sched: datetime, **kw) -> dict:
        f = flight(fid, sched + 2 * HOUR, **{"airport": "ATH", "city_en": "ATHENS", **kw})  # Israel time, UTC+2
        table.append(f)
        obs.append(first(f, observed_at=f["first_seen_at"]) | {"sched_utc": sched, "est_utc": sched})
        return obs[-1]

    def past(fid: str, i: int, sched: datetime, **kw) -> dict:
        return add(fid, sched, airline="A" + "BCDEFGH"[i % 7], flight_no=str(100 + i),
                   first_seen_at=sched - 30 * HOUR, **kw)

    for i in range(60):  # no two flights share a minute, which would make them one
        past(f"on time {i}", i, datetime(2026, 10, 28, 0, 40) + i * 1.5 * HOUR)
    for i in range(24):
        sched = datetime(2026, 10, 28, 0, 50) + i * 5 * HOUR
        seen = past(f"cancelled {i}", i, sched, **CANCELLED)
        if i % 2:
            obs.append(then(seen, sched - 10 * HOUR, status="CANCELED"))
    ab, ac = dict(airline="AB", flight_no="100"), dict(airline="AC", flight_no="101")
    add("stormy", LAST + 30 * HOUR, outcome="open", **ab)
    add("late", LAST + 60 * HOUR, outcome="open", est_local_final=LAST + 63 * HOUR, **ab)
    add("off", LAST + 20 * HOUR, **ac, **CANCELLED)
    add("nowhere", LAST + 40 * HOUR, outcome="open", **ac | {"airport": "ZZZ"})
    add("sold as", LAST + 10 * HOUR, outcome="open", airline="LY", flight_no="9102")
    add("sold", LAST + 10 * HOUR, outcome="open", airline="AD", flight_no="102")
    add("sold again as", LAST + 34 * HOUR, outcome="open", airline="AH", flight_no="9103")
    add("sold again", LAST + 34 * HOUR, outcome="open", airline="AD", flight_no="102")
    return table, obs, board(LAST)


@pytest.fixture(scope="module")
def closing(tmp_path_factory) -> Path:
    """closing_model as the model build writes it; its last sighting is 29 October 12:00."""
    root = tmp_path_factory.mktemp("closing")
    for when, rows in closing_model():
        write_snapshot(root / "raw", when, rows)
    model_build.build(root / "raw", root / "model")
    return root / "model"


@pytest.fixture(scope="module")
def models(closing) -> dict[str, tuple]:
    return {"closing": build.load(closing), "delays": delay_model(0), "busy": busy_model()}


def told(run: datetime, gusty: set[datetime]) -> str:
    """The service's reply for five days from `run`: calm but for strong gusts in the `gusty` hours."""
    hours = [run + n * HOUR for n in range(120)]
    return reply(hourly={"time": [f"{hour:%Y-%m-%dT%H:%M}" for hour in hours], "visibility": [24140.0] * 120,
                         "snowfall": [0.0] * 120, "wind_gusts_10m": [70.0 if h in gusty else 20.0 for h in hours]})


RUNS = [datetime(2026, 10, 25, 12) + timedelta(days=n) for n in range(16)]  # 25 October to RUN
# gusts at Ben Gurion when each of delay_model's late flights was due, and in 30 hours from LAST
STORMS = {(datetime(2026, 10, 28) + i * 1.5 * HOUR).replace(minute=0) for i in range(0, 100, 10)} | {LAST + 30 * HOUR}


def store(folder: Path, *runs: datetime) -> Path:
    """A folder with the weather file of each run, for Ben Gurion and Athens."""
    for run in runs:
        path = folder / weather_key(run)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(weather_body(run, ["TLV", "ATH"], {"TLV": told(run, STORMS), "ATH": told(run, set())}, None))
    return folder


@pytest.fixture(scope="module")
def stored(tmp_path_factory) -> Path:
    return store(tmp_path_factory.mktemp("inputs"), *RUNS)


@pytest.fixture(autouse=True)
def places(monkeypatch):
    """Ben Gurion on the equator and Athens on the same spot: half an hour's flight."""
    for code in ("TLV", "ATH"):
        monkeypatch.setitem(airports.POSITIONS, code, (0.0, 0.0))


def render(model: tuple, inputs: Path | None = None, recipe: Recipe = ON) -> build.Site:
    return build.render(*model, inputs=Folder(inputs), recipe=recipe, check_sentences=False)


# --- the pages, while the blend's chance is the one shown ------------------------------------------

def by_hand(monkeypatch, model: tuple) -> dict[str, str | bytes]:
    """The site with each page's chances worked out here, by the blend's two functions."""
    def page(given: tuple, key: blend.Key, airline: str, *_) -> PageChances:
        blended, ahead, last = given
        records = blended.numbers[key], blended.airlines[SOLD_BY.get(key, key[0])], blended.airport

        def cancel(h: int) -> Three:
            return Three(blend.cancel_chance(*records, h), None, None)

        delay, days = Three(blend.delay_chance(*records, key[2]), None, None), {}
        for a in ahead:
            if a.key == key:
                hours = (a.sched_utc - last).total_seconds() / 3600
                still = [h for after, _, h in blend.STRETCHES if hours > after] if a.upcoming else []
                days[a.flight_id] = Day(a, {h: cancel(h) for h in still},
                                        delay if a.upcoming and not a.delayed else NO_CHANCE, Flag("unknown", ()))
        return PageChances(days, {"cancellations": cancel(70), "delays": delay}, dict.fromkeys(HALVES, "blend"))

    with monkeypatch.context() as patch:
        patch.setattr(forecast, "work_out", lambda now, ahead, folder, recipe: (now.blended, ahead, now.last))
        patch.setattr(forecast, "page", page)
        patch.setattr(forecast, "how", lambda result: None)
        return render(model, recipe=OFF).files


def with_chances(files: dict) -> tuple[int, int]:
    """How many flight pages have a chance for the next flight, and how many for a day ahead."""
    pages = [page for name, page in files.items() if name.startswith("flight/")]
    return sum("Chance its next flight is" in page for page in pages), sum('class="chances"' in page for page in pages)


@pytest.mark.parametrize("name, pages", [("closing", (10, 1)), ("delays", (200, 0)), ("busy", (202, 5))])
def test_with_the_recipe_off_every_page_is_as_before(models, monkeypatch, name, pages):
    expected = by_hand(monkeypatch, models[name])
    assert with_chances(expected) == pages
    site = render(models[name], recipe=OFF)
    assert site.files == expected
    assert site.forecast.pooled_ is None and site.forecast.figures == {}  # the model's records are not worked out


@pytest.mark.parametrize("name, pages", [("closing", (10, 1)), ("busy", (202, 5))])
def test_with_weights_and_no_start_every_page_is_as_before(models, stored, monkeypatch, name, pages):
    expected = by_hand(monkeypatch, models[name])
    assert with_chances(expected) == pages
    site = render(models[name], stored)
    assert site.files == expected
    given = [day.cancel[3] for day in site.forecast.days.values() if day.cancel]
    assert given and all(three.model not in (None, three.blend) for three in given)  # there was another to show


STARTED = Recipe(ON.weights, LIMITS, datetime(2026, 11, 8, 22))  # its test has started, with nothing scored yet


def ruled(folder: Path, *verdicts: trial.Verdict) -> Path:
    """`folder` with these verdicts stored beside its weather."""
    for v in verdicts:
        path = folder / verdict_key(v.half)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(trial.body(v))
    return folder


@pytest.mark.parametrize("name, pages, digest", [
    ("closing", 17, "0085ff28791b282f7b4782a93c377bee3f9444630b51a3c0f64ef01bc2310f45"),
    ("busy", 215, "681cca13a3698d34b63c1df6caa109e78c73dde17292bacd5eb377750c14f711")])
@pytest.mark.parametrize("recipe", [OFF, ON], ids=["off", "with weights and no start"])
def test_without_a_start_every_page_is_todays(models, tmp_path, name, pages, digest, recipe):
    """The owner's condition: byte for byte the pages the code before "How this works" knew of the test made (commit
    f9bf72a), the footer and "What the numbers mean" among them, whatever verdicts are stored. A page's words changed on
    purpose change these digests with it."""
    site = render(models[name], ruled(store(tmp_path, *RUNS), *map(verdict, HALVES)), recipe)
    assert forecast.how(site.forecast) is None
    made = {path: page for path, page in site.files.items() if path.endswith(".html")}
    assert (len(made), hashlib.sha256("\n".join(f"{path}\n{page}" for path, page in sorted(made.items())).encode())
            .hexdigest()) == (pages, digest)
    assert all(words.ESTIMATES in page and words.estimates(True) not in page for page in made.values())
    assert words.THE_TEST not in made[HOW] and "They&#x27;re estimates from past flights." in made[HOW]


@pytest.mark.parametrize("name", ["closing", "busy"])
@pytest.mark.parametrize("failed", [(), ("delays",), ("cancellations",), HALVES],
                         ids=["no verdict", "the delays failed", "the cancellations failed", "both failed"])
def test_until_a_half_passes_the_page_is_todays(models, tmp_path, monkeypatch, name, failed):
    """Byte for byte, the whole site but for the two things the start itself changes. The weather was kept."""
    folder = ruled(store(tmp_path, *RUNS), *(verdict(half, passed=False) for half in failed))
    site = render(models[name], folder, STARTED)
    assert tuple(site.forecast.verdicts) == failed
    expected = by_hand(monkeypatch, models[name])
    # once the test has started, "How this works" tells of it and the estimates line at the foot of every page changes
    before, now = (f"<p>{words.estimates(started)} <a href=" for started in (False, True))
    assert expected.pop(HOW) != site.files.pop(HOW)
    pages = [page for name, page in expected.items() if name.endswith(".html")]
    assert len(pages) > 15 and all(page.count(before) == 1 for page in pages)
    assert site.files == {name: page.replace(before, now) if name.endswith(".html") else page
                          for name, page in expected.items()}


def test_a_stored_pass_and_the_stored_weather_change_the_pages(models, tmp_path):
    """From the two stored files to the words: AB 100's flight in 30 hours has strong gusts at Ben Gurion, the figure of
    the late flights in those storms is on, and the delay's new version holds its slot."""
    before = render(models["busy"], store(tmp_path, *RUNS), STARTED)
    after = render(models["busy"], ruled(tmp_path, verdict("delays")), STARTED)
    figures = after.forecast.figures["delays"]
    assert figures.on and figures.yes > 1 > figures.no
    page = after.files[AB100]
    assert ('<p class="weather">Bad weather is expected at Ben Gurion around this flight&#x27;s time. Its chance of a '
            'delay is higher because of that. <a href="https://open-meteo.com/">Weather data by Open-Meteo.com.</a></p>'
            ) in page
    stormy = after.forecast.days["stormy"]
    word, figure = words.about(stormy.delay.model).split(" ")
    assert f'<span class="q">{word}</span> <b class="n">{figure}</b>' in page and stormy.delay.model > stormy.delay.blend
    # the weather file alone changes the page too: with tonight's gone, nothing is said and nothing credited
    (tmp_path / weather_key(RUN)).unlink()
    assert "eather" not in render(models["busy"], tmp_path, STARTED).files[AB100]
    changed = {path for path in after.files if after.files[path] != before.files[path]}
    assert changed == {"index.html", HOW} | {path for path, page in before.files.items()
                                             if path.startswith("flight/") and "Worked out" in page}
    out = tmp_path / "site"
    build.write_site(after.files, out)
    assert check.scan(out) == []
    assert {which for _, which in check.missing_notices(out)} == {"estimates line"}  # the check asks for today's yet


def test_the_front_page_names_the_weather_only_while_a_slot_uses_it(models, tmp_path):
    """W-page-24, by the night's stored verdicts: undecided, failed, and passed without the weather give today's
    sentence; a pass of either half that kept it gives the other."""
    today, with_it = "since 10 November.</p>", "since 10 November, and on the weather expected.</p>"
    folder = store(tmp_path, *RUNS)
    for half in HALVES:
        other = HALVES[half == HALVES[0]]
        for verdicts, uses in (((), False), ((verdict(half, passed=False),), False),
                               ((verdict(half, weather_kept=False),), False), ((verdict(half),), True),
                               ((verdict(half), verdict(other, passed=False)), True),
                               ((verdict(half, weather_kept=False), verdict(other)), True),
                               ((verdict(half, weather_kept=False), verdict(other, passed=False)), False)):
            for old in folder.glob("chances/verdicts/*"):
                old.unlink()
            page = render(models["busy"], ruled(folder, *verdicts), STARTED).files["index.html"]
            assert (page.count(today), page.count(with_it)) == (not uses, uses), [v.half for v in verdicts]


def test_how_this_works_follows_the_nights_result(models, tmp_path):
    """The build hands the page the night's own facts: a stored verdict's figures, tonight's level and weather numbers
    of the half that passed, and the moment the flights are counted up to."""
    site = render(models["busy"], ruled(store(tmp_path, *RUNS), verdict("delays")), STARTED)
    page, night = text(site.files[HOW]), site.forecast
    facts = forecast.how(night)
    assert facts.delays == forecast.HalfFacts("delays", ON.weights["delays"], "model", night.verdicts["delays"],
                                              night.tables["delays"], night.figures["delays"])
    assert facts.cancellations == forecast.HalfFacts("cancellations", ON.weights["cancellations"], "blend", None, None,
                                                     None)
    assert (facts.limits, facts.weather_over, facts.upto) == (LIMITS, False, LAST - timedelta(hours=48))
    assert "Delays: the new version passed, on 27 March 2027." in page and "Cancellations: not decided yet." in page
    assert "Counted up to early on 8 November." in page
    figures = night.figures["delays"]
    assert words.total_right("three", figures.level)[1] in page
    assert words.weather_step(figures.yes, figures.no)[1] in page and figures.on


def test_no_byte_of_the_chance_file_changed(models, stored):
    """What a page's lines need of the records is beside the counts, never in the chance file: this digest is of the file
    as the code before those lines wrote it (commit d58376e). Its text, since gzip's bytes may change with the machine."""
    result = render(models["busy"], stored, Recipe(ON.weights, Limits(60, 1000, 1), None)).forecast
    text = gzip.decompress(result.body(WRITTEN, "a build", "a commit"))
    assert (len(text), hashlib.sha256(text).hexdigest()) == (
        5157, "237355f4f1e68bbcc20f9d8b9b3167c3444514ab6c9eba2e5c5367020bb31fad")


def test_every_build_reads_the_live_recipe_unless_told():
    for made in (build.render, build.build, build.main):
        assert inspect.signature(made).parameters["recipe"].default is LIVE


# --- one result, for the pages and the file ---------------------------------------------------------

def test_the_page_and_the_file_come_from_one_result(models, stored, monkeypatch):
    real, shown = forecast.work_out, words.about(0.42)
    before = render(models["busy"], stored)
    assert shown not in before.files[AB100]

    def changed(*args) -> forecast.Result:
        result = real(*args)
        day = result.days["stormy"]
        cancel = day.cancel | {48: day.cancel[48]._replace(blend=0.42)}
        return replace(result, days=result.days | {"stormy": replace(day, cancel=cancel)})

    monkeypatch.setattr(forecast, "work_out", changed)
    after = render(models["busy"], stored)
    word, figure = shown.split(" ")
    assert after.files[AB100].count(f'<span class="q">{word}</span> <b class="n">{figure}</b>') == 1
    assert {name for name, page in after.files.items() if page != before.files[name]} == {AB100}
    old, new = (chances.read(site.forecast.body(WRITTEN, "a build", "a commit")).rows for site in (before, after))
    assert new["stormy"]["cancel"][48] == old["stormy"]["cancel"][48]._replace(blend=0.42)
    assert {fid for fid in new if new[fid] != old[fid]} == {"stormy"}


def test_a_page_shows_the_chance_that_holds_each_slot(models, monkeypatch):
    cancel, delay = Three(0.11, 0.22, 0.33), Three(0.44, 0.55, 0.66)
    coming = {"cancellations": Three(0.12, 0.23, 0.34), "delays": Three(0.45, 0.56, 0.67)}

    def of(page: str, block: str) -> list[str]:
        part = page[page.index(block):]
        return [figure.split("<")[0] for figure in part[:part.index("</div>")].split('<b class="n">')[1:]]

    def shown(**changes) -> str:
        def page(result: forecast.Result, key: blend.Key, airline: str, *_) -> PageChances:
            days = {fid: replace(day, cancel=dict.fromkeys(day.cancel, cancel), delay=delay)
                    for fid, day in result.days.items()}
            return PageChances(days, coming | changes, {"cancellations": "model", "delays": "plain"})
        monkeypatch.setattr(forecast, "page", page)
        return render(models["busy"], recipe=OFF).files[AB100]

    page = shown()
    assert of(page, '<div class="pair"') == ["22%", "66%"] and of(page, '<div class="none-ahead"') == ["23%", "67%"]
    # with no chance in one slot, whatever the other two would say, the page has none at all
    for bare in ({"cancellations": Three(0.12, None, 0.34)}, {"delays": Three(0.45, 0.56, None)}):
        assert "Chance" not in shown(**bare)


def test_the_result_is_of_the_last_sighting(models, stored, israeli_machine):  # noqa: F811
    """The last list was seen again six hours after it was first stored: the records, the past flights, the days ahead
    and the chance file are all of that moment. A flight cancelled 49 hours before it is closed by then, and was not
    when the list was stored; one due three hours before it is no day ahead any more."""
    table, obs, _ = models["busy"]
    last = LAST + 6 * HOUR
    gone = flight("just closed", last - 49 * HOUR + 2 * HOUR, airline="AB", flight_no="100", airport="ATH",
                  city_en="ATHENS", **CANCELLED)
    due = flight("just due", last - 3 * HOUR + 2 * HOUR, airline="AB", flight_no="100", outcome="open")
    table, snaps = [*table, gone, due], board((LAST, last))
    result = render((table, obs, snaps), stored).forecast
    flights_, blended = counting.flights(table, last), blend.records(table, obs, snaps)

    def hours(run: datetime) -> dict:
        return Folder(stored).weather(run).hours

    past = chances.past_flights(table, obs, snaps, flights_, hours, ON)
    records = pooled.records(table, flights_, blended, last)
    assert result.pooled_ == records and records.numbers["cancellations"][("AB", "100", "D")] == (2, 4)
    assert result.blended == blended
    assert result.figures == {half: pooled.figures(half, records, past[half], ON.weights[half]) for half in HALVES}
    assert result.figures["delays"].on and result.figures["delays"].yes > 1 > result.figures["delays"].no
    days = [day.ahead for day in result.days.values()]
    assert tuple(result.days.values()) == chances.work_out(days, last, blended, records, result.figures, hours, ON)
    assert "just due" not in result.days
    assert list(result.days["sold"].cancel) == [6, 3]  # 4 hours off, not 10
    doc = json.loads(gzip.decompress(result.body(WRITTEN, "20261110T014013Z-0123abcd", "c56fe7f")))
    assert (doc["board_time"], doc["written"]) == ("2026-11-10T06:00:00Z", "2026-11-10T02:01:05Z")
    assert (doc["model_build"], doc["commit"]) == ("20261110T014013Z-0123abcd", "c56fe7f")
    assert (doc["weather_run"], doc["version"]) == ("2026-11-09T12:00:00Z", "rehearsal")
    assert list(doc["rows"]) == list(result.days) == [
        "stormy", "late", "off", "nowhere", "sold", "sold again", "sold again as", "sold as"]


# --- the stored weather ------------------------------------------------------------------------------

def test_a_missing_weather_file_gives_unknown(models, stored, tmp_path):
    there = render(models["busy"], stored).forecast
    assert there.run == RUN
    assert {fid: day.flag for fid, day in there.days.items()} == {
        "stormy": Flag("yes", ("TLV",)), "late": Flag("no", ()), "off": Flag("no", ()), "nowhere": Flag("unknown", ()),
        "sold": Flag("no", ()), "sold as": Flag("no", ()), "sold again": Flag("no", ()),
        "sold again as": Flag("no", ())}
    for folder in (store(tmp_path / "all but tonight's", *RUNS[:-1]), None):
        result = render(models["busy"], folder).forecast
        assert result.run is None and {day.flag for day in result.days.values()} == {Flag("unknown", ())}
        assert all(day.cancel[3].model == day.cancel[3].plain for day in result.days.values() if day.cancel)
    assert not result.figures["delays"].on  # with no file at all no past flight has a flag either


def test_each_weather_file_is_read_once(models, stored):
    read = []

    class Watched(Folder):
        def weather(self, run: datetime):
            read.append(run)
            return super().weather(run)

    build.render(*models["busy"], inputs=Watched(stored), recipe=ON, check_sentences=False)
    assert read == [*RUNS[:8], RUN]  # each past night's for its flights, oldest first, then tonight's


def test_with_the_recipe_off_no_stored_file_is_opened(models, closing, tmp_path):
    """Not even one that could not be read."""
    folder = store(tmp_path / "inputs", *RUNS)
    for name in (weather_key(RUN), weather_key(datetime(2026, 10, 28, 12)), "weather/notes.txt"):
        (folder / name).write_bytes(b"not a weather file")
    with pytest.raises(chances.InputError):
        render(models["busy"], folder)
    site = render(models["busy"], folder, OFF)
    assert site.files == render(models["busy"], recipe=OFF).files and site.forecast.run is None
    build.build(closing, tmp_path / "site", folder, recipe=OFF, check_sentences=False)
    assert (tmp_path / "site" / build.MARKER).read_text(encoding="utf-8").endswith("\ninputs: none\n")


def test_an_airport_with_no_position_is_named_once(models, monkeypatch):
    table, obs, snaps = models["busy"]
    again = flight("nowhere again", LAST + 52 * HOUR, airline="AC", flight_no="101", airport="ZZZ", outcome="open")
    gone = flight("been there", LAST - 90 * HOUR, airline="AC", flight_no="101", airport="ZZY")
    model = [*table, again, gone], obs, snaps
    assert render(model).forecast.no_position == ("ZZZ",)  # of the days ahead alone
    monkeypatch.delitem(airports.POSITIONS, "TLV")  # without it no other airport's hour can be worked out
    assert render(model).forecast.no_position == ("TLV", "ZZZ")


# --- the build and its inputs ----------------------------------------------------------------------

def test_the_build_needs_its_inputs_once_the_recipe_is_on(closing, stored, tmp_path, monkeypatch):
    monkeypatch.setattr(sentences, "check", lambda readings: None)  # no made-up model clears sentence 5's floor
    out, command = tmp_path / "site", ["--model", str(closing), "--out", str(tmp_path / "site")]
    with pytest.raises(ValueError, match="--inputs"):
        build.build(closing, out, recipe=ON)
    with pytest.raises(ValueError, match="--inputs"):
        build.main(command, recipe=ON)
    (tmp_path / "a file").write_text("")
    for no_folder in (tmp_path / "nothing there", tmp_path / "a file"):
        for recipe in (ON, OFF):
            with pytest.raises(ValueError, match=f"{no_folder} is not a folder"):
                build.build(closing, out, no_folder, recipe=recipe)
    assert not out.exists()
    assert build.main([*command, "--inputs", str(stored)], recipe=ON) == 0
    built = build.build(closing, out, stored, recipe=ON)
    assert built.forecast.run == datetime(2026, 10, 28, 12) and len(built.forecast.days) == 1


def test_the_marker_says_which_inputs(closing, stored, tmp_path):
    def marker(*inputs, recipe: Recipe) -> list[str]:
        build.build(closing, tmp_path / "site", *inputs, recipe=recipe, check_sentences=False)
        return (tmp_path / "site" / build.MARKER).read_text(encoding="utf-8").splitlines()

    made = "Made by timeline.build; replaced whole on every build."
    assert marker(recipe=OFF) == [made, "inputs: none"]
    assert marker(stored, recipe=ON) == [made, "inputs: 16 files"]
    few = store(tmp_path / "few", *RUNS[:2])
    (few / "weather" / ".DS_Store").write_bytes(b"")  # the Mac's own, in any folder it has shown
    assert marker(few, recipe=ON) == [made, "inputs: 2 files"]


BUILD_AND_STORE = """
import sys
from datetime import datetime
from pathlib import Path
from test_forecast_build import ON, WRITTEN
from timeline import airports, build
airports.POSITIONS |= {"TLV": (0.0, 0.0), "JFK": (0.0, 9.0)}
model, inputs, out, file = map(Path, sys.argv[1:])
built = build.build(model, out, inputs, recipe=ON, check_sentences=False)
file.write_bytes(built.forecast.body(WRITTEN, "a build", "a commit"))
"""


def test_the_same_model_and_inputs_give_the_same_bytes(closing, stored, tmp_path):
    made = []
    for seed in ("1", "2"):
        out, file = tmp_path / f"site-{seed}", tmp_path / f"chances-{seed}"
        env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONPATH=os.pathsep.join(["src", "tests"]))
        subprocess.run([sys.executable, "-c", BUILD_AND_STORE, str(closing), str(stored), str(out), str(file)],
                       check=True, env=env, cwd=Path(__file__).parent.parent, capture_output=True)
        made.append({p.relative_to(out).as_posix(): p.read_bytes() for p in sorted(out.rglob("*")) if p.is_file()}
                    | {"the chance file": file.read_bytes()})
    assert made[0] == made[1] and len(made[0]) > 20
    assert len(chances.read(made[0]["the chance file"]).rows) == 1


# --- the tests themselves --------------------------------------------------------------------------

def test_no_test_can_reach_another_machine(monkeypatch):
    """tests/conftest.py refuses the lookup of a name and the connection, and the weather service's own module does not
    take that for a lost reply. ::1 is this machine all the same, so nothing leaves it if the guard is broken."""
    monkeypatch.setattr(open_meteo, "HOST", "[::1]:9")
    with socket.socket(socket.AF_INET6) as sock:
        for reach in (lambda: socket.getaddrinfo("::1", 9), lambda: sock.connect(("::1", 9)),
                      lambda: sock.connect_ex(("::1", 9)), lambda: open_meteo.fetch(RUN, [("TLV", (0.0, 0.0))])):
            with pytest.raises(pytest.fail.Exception, match="::1"):
                reach()
    for here in ("127.0.0.1", "localhost", None):
        assert socket.getaddrinfo(here, 9)
