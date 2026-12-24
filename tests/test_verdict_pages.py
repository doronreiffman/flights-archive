"""The pages from made-up verdicts (scripts/verdict_pages.py; docs/forecast-model.md, "What the traveller reads"): every
state is there and passes the upload check as a whole folder, every approved form of a flight page's lines is there
whatever the model holds, the pages are the site's own, they open from the disk, the index gives each paragraph once and
says when it stands, and nothing is written outside the folder asked for. Made-up models; all times are naive UTC."""
from __future__ import annotations

import dataclasses
import html
import importlib.util
import itertools
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

from publisher_helpers import OFF
from test_forecast_build import HOUR, LAST, busy_model
from test_timeline_flights import first, flight
from test_timeline_views import STATES
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import build, check, forecast, learn, words
from timeline.recipe import HALVES, Weights

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "verdict_pages.py"
HOW = "how-it-works.html"
STATIC = {"style.css", "search.js", "fromhere.js", *(f"fonts/{name}" for name in build.FONT_FILES)}
BAD = "Bad weather is expected"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("verdict_pages_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def a_model(ahead: int = 6, airline: str = "LO") -> tuple[list[dict], list[dict], list[dict]]:
    """busy_model with `ahead` more numbers of an airline with a spoken name each way, at Athens, each flown once and
    with one flight ahead of LAST, the first each way with two, and as many more that El Al sells under a number of its
    own."""
    table, obs, snaps = busy_model()

    def add(fid: str, sched: datetime, **kw) -> None:
        f = flight(fid, sched + 2 * HOUR, airport="ATH", city_en="ATHENS", first_seen_at=sched - 70 * HOUR, **kw)
        table.append(f)
        obs.append(first(f, observed_at=f["first_seen_at"]) | {"sched_utc": sched, "est_utc": sched})

    for i in range(ahead):
        for n, direction in enumerate("DA"):
            k, soon = 2 * i + n, LAST + (20.25 + 3 * i + n) * HOUR  # no minute of busy_model's: that would be one plane
            add(f"{k} flew", LAST - (100 + i) * HOUR, airline=airline, flight_no=str(700 + k), direction=direction,
                outcome="departed" if direction == "D" else "landed")
            add(f"{k} ahead", soon, airline=airline, flight_no=str(700 + k), direction=direction, outcome="open")
            if not i:
                add(f"{k} later", soon + 48 * HOUR, airline=airline, flight_no=str(700 + k), direction=direction,
                    outcome="open")
            for code, number in ((airline, 800 + k), ("LY", 9800 + k)):  # one plane: the same minute, place and desks
                add(f"{code} {k} sold", soon + HOUR / 2, airline=code, flight_no=str(number), direction=direction,
                    outcome="open")
    return table, obs, snaps


def run(tool, root: Path, model=a_model, out: str = "pages") -> tuple[int, Path]:
    """`main` on a made-up model, given in place of the one it would read from the folder."""
    folder = root / "model"
    folder.mkdir(exist_ok=True)
    (folder / "flights.parquet").touch()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(tool, "load", lambda asked: model() if asked == folder else pytest.fail(f"{asked} read"))
        return tool.main(["--model", str(folder), "--out", str(root / out)]), root / out


@pytest.fixture(scope="module")
def made(tool, tmp_path_factory) -> Path:
    """The folder written from a_model, for the tests that only read it."""
    code, out = run(tool, tmp_path_factory.mktemp("made"))
    assert code == 0
    return out


def pages_of(out: Path) -> dict[str, str]:
    """Every page but the index, by its path."""
    return {path.relative_to(out).as_posix(): path.read_text(encoding="utf-8") for path in sorted(out.rglob("*.html"))
            if path != out / "index.html"}


def text(page: str) -> str:
    return check.plain(check.strip_tags(page)).strip()


def slots(verdicts) -> tuple[str, str]:
    """The delays' slot, then the cancellations', by hand: what a passed half's verdict says of the weather."""
    found = {v.half: ("model" if v.weather_kept else "plain") if v.passed else "blend" for v in verdicts}
    return tuple(found.get(half, "blend") for half in HALVES)


# --- the states --------------------------------------------------------------------------------------

def test_the_73_states_are_the_page_tests_own(tool):
    """The script writes them once more, since it imports nothing from the tests; here the two are held the same."""
    unstamped = [tuple(dataclasses.replace(v, model_build=None, commit=None) for v in verdicts)
                 for verdicts in STATES.values()]
    assert len(tool.states()) == 73 and list(tool.states().values()) == unstamped


def test_the_states_beside_them_have_what_no_other_has(tool):
    """A weather kept by one half of two that passed, both ways round; two versions level; and for each half a fail on
    each part alone, the likeliest fails, and a pass whose weather changed nothing. No fail of the 73 passes a part."""
    first_, second, level, *others = tool.BESIDE.values()
    assert slots(first_) == ("model", "plain") and slots(second) == ("plain", "model")
    every = [v for verdicts in tool.states().values() for v in verdicts]
    assert not {("model", "plain"), ("plain", "model")} & {slots(verdicts) for verdicts in tool.states().values()}

    def parts(v) -> tuple:
        return v.passed, v.total, v.error_lower, v.tenth_holds, v.ahead, v.luck, v.weather[0] == v.weather[1]
    assert {parts(v)[:4] for v in every if not v.passed} == {(False, "neither", False, False)}
    assert [parts(v) for v in level] == [(False, "neither", False, False, "level", True, True)]
    alone = [(False, "neither", True, True, "model", True, False), (False, "fits", False, True, "blend", False, False),
             (False, "fits", True, False, "model", False, False), (True, "fits", True, True, "model", False, True)]
    assert [(v.half, parts(v)) for verdicts in others for v in verdicts] == [
        (half, told) for half in HALVES for told in alone]


def test_every_state_is_a_whole_folder_that_passes_the_upload_check(tool, made):
    states = tool.states() | tool.BESIDE
    folders = sorted(p.name for p in made.iterdir() if p.is_dir() and p.name != "fonts")
    assert len(folders) == len(states) == 84
    for folder, verdicts in zip(folders, states.values(), strict=True):
        site = made / folder
        assert check.scan(site) == [] and check.missing_notices(site) == [], folder
        assert {p.relative_to(site).as_posix() for p in site.rglob("*") if p.is_file()} >= {
            HOW, "index.html", *STATIC}
        page = text((site / HOW).read_text(encoding="utf-8"))
        for half in HALVES:  # the folder's page tells the folder's state
            v = next((v for v in verdicts if v.half == half), None)
            lead, _ = (words.undecided(half, 0, 0) if v is None else
                       words.verdict(half, v.passed, words.verdict_day(v.board_time)))
            assert page.count(lead) == 1 and page.count(f"{half.capitalize()}: ") == (1 if v is None else 2), folder
        kept = any(v.passed and v.weather_kept for v in verdicts)
        assert (", and on the weather expected." in text((site / "index.html").read_text(encoding="utf-8"))) is kept


# --- the flight pages --------------------------------------------------------------------------------

def flight_pages(tool, made: Path) -> dict[tuple[str, str], dict[str, str]]:
    """The flight pages by their pair of slots, each by what the index calls it."""
    found = {}
    index = (made / "index.html").read_text(encoding="utf-8")
    called = dict(re.findall(r'<li><a href="([^"]+/flight/[^"]+)">([^<]+)</a></li>', index))
    states = (tool.states() | tool.BESIDE).values()
    for folder, verdicts in zip(sorted(p for p in made.iterdir() if p.is_dir() and p.name != "fonts"), states):
        pages = {f"{folder.name}/flight/{path.name}": path for path in sorted((folder / "flight").glob("*.html"))}
        if pages:
            assert slots(verdicts) not in found
            found[slots(verdicts)] = {html.unescape(called[name]).partition(": ")[2]: path.read_text(encoding="utf-8")
                                      for name, path in pages.items()}
    return found


def test_a_flight_page_for_each_situation_and_pair_of_slots(tool, made):
    """What each page must show, read as a visitor without scripts sees it. The late day is alone on its page, which so
    has no delay chance, no line for one, and the weather only from the cancellation's."""
    found = flight_pages(tool, made)
    assert set(found) == {(a, b) for a in ("blend", "plain", "model") for b in ("blend", "plain", "model")}
    for pair, pages in found.items():
        assert set(pages) == set(tool.SITUATIONS) and len(pages) == 6
        uses = "model" in pair
        shown = {name: check.shown_text(page) for name, page in pages.items()}
        flags = {name: re.findall(r'data-weather="(\w+)"', page)[:1] for name, page in pages.items()}
        assert flags == {tool.STORM: ["yes"] * uses, tool.CALM: ["no"] * uses, tool.PARTNER: ["no"] * uses,
                         tool.LATE: ["no"] * (pair[1] == "model"), tool.NOT_KNOWN: [], tool.NONE_AHEAD: []}
        raised = {("model", "model"): "Both of its chances are higher"}.get(pair) or (
            "Its chance of a delay is higher" if pair[0] == "model" else "Its chance of being cancelled is higher")
        for name, page in shown.items():
            assert (f"{raised} because of that." in page) == (BAD in page) == (uses and name == tool.STORM)
            assert ("Weather data by Open-Meteo.com." in page) == bool(flags[name])
            new = pair != ("blend", "blend")
            late = name != tool.LATE
            assert page.count("Cancellation: Worked out") == new and page.count("Delay: Worked out") == (new and late)
            assert ("is also sold as" in page) == (name == tool.PARTNER)
            assert not (name == tool.PARTNER and "its airline's" in page)  # it always has a name to say
            assert ("Chance its next flight is cancelled:" in page) == (name == tool.NONE_AHEAD)
            assert ("Chance it's cancelled:" in page) == (name != tool.NONE_AHEAD)
        top = shown[tool.LATE].partition("Worked out")[0]
        assert re.search(r"· expected (?:\d+ Nov )?\d\d:\d\d · UPCOMING · DELAYED", top)
        assert "Chance it's delayed" not in top


def test_the_storms_stand_at_every_place_the_words_have(tool, made):
    lines = [re.search(rf"{BAD} (.*?) ?\. (?:Its|Both)", check.shown_text(pages[tool.STORM]))[1]
             for pair, pages in flight_pages(tool, made).items() if "model" in pair]
    assert {re.sub("in .* around the time", "in … around the time", line) for line in lines} == {
        "at Ben Gurion around this flight's time", "in … around the time this flight is due to land there",
        "in … around the time this flight is due to leave there",
        "at both ends of this flight, Ben Gurion and Athens"}


# --- the lines on what a chance was worked out from: every approved form ---------------------------------

# What the flight page's part of docs/forecast-model-words.md quotes, each once: its lines, and the forms written into
# its text. In braces are its slots.
FORMS = (
    # the slots' own values
    "its airline's", "27 October", "early on 21 December", "21 December at 09:46", "departures", "arrivals",
    "22 flights", "1 flight", "none of its 22 flights was cancelled", "1 of its 22 flights was cancelled",
    "3 of its 22 flights were cancelled", "its 1 flight was cancelled", "its 1 flight was not cancelled",
    "22 flights that flew, none delayed an hour or more", "22 flights that flew, 3 delayed an hour or more",
    "1 flight that flew, ...", "all between 6 and 9 November", "mix", "all airlines at Ben Gurion",
    "all {departures} at Ben Gurion",
    # W-page-1 to 4
    "Worked out from this flight's history", ", and how soon it leaves.",
    "Cancellation: Worked out from this flight's history up to {upto} ({cancelled}), {airline's} history, and how soon "
    "it leaves.",
    "Worked out from this flight's history:",
    "Cancellation: Worked out from this flight's history up to {upto}: {k} of its {n} flights were cancelled, {week}. "
    "Also from {airline's} history, and how soon it leaves.",
    "and", "Cancellation: Worked out from this flight's history up to {upto} ({cancelled}) and {airline's} history.",
    "It hasn't been on the airport's list since.",
    "Cancellation: Worked out from this flight's history up to {upto}: {k} of its {n} flights were cancelled, {week}. "
    "It hasn't been on the airport's list since.",
    # W-page-5
    "Cancellation: Worked out mostly from {airline's} history, because {number}'s own history is still short "
    "({n flights} counted from {since} to {upto}). {Airline} cancelled {k} of its {a} flights in that time, {week}.",
    "because no flight of {number} could be counted from {since} to {upto}.",
    "{Airline} cancelled none of its {a} flights in that time.", "in that time.",
    # W-page-6 and 7
    "Cancellation: Worked out mostly from all airlines at Ben Gurion, because {number}'s own history is still short "
    "({n flights} counted from {since} to {upto}) and so is {airline's} ({a flights}).",
    "because no flight of {number} could be counted from {since} to {upto}, and only {a} of {airline's}.",
    "({n flights} counted from {since} to {upto}) and none of {airline's} could be counted.",
    "Cancellation: Worked out from all airlines at Ben Gurion, because no flight of {number}, and none of {airline's}, "
    "could be counted from {since} to {upto}.", "still short", "only",
    # W-page-8
    ", and how soon it leaves", "all airlines", "(3 of its 12 flights were cancelled, {week})",
    "Cancellation: Worked out from a mix: this flight's history up to {upto} ({cancelled}), {airline's} history, all "
    "airlines at Ben Gurion, and how soon it leaves.",
    # W-page-9 and 10
    "Delay: Worked out from this flight's history ({delayed}) and {airline's} history.",
    "Delay: Worked out mostly from {airline's} {departures}, because {number}'s own history is still short "
    "({n flights} that flew since {since}). {a} of {airline's} {departures} flew, and {k} of them were delayed an "
    "hour or more.",
    "because there's no record yet of {number} flying.", "and none of them was delayed an hour or more.",
    "and 1 of them was delayed an hour or more.",
    # W-page-11 to 13
    "Delay: Worked out mostly from all {departures} at Ben Gurion, because {number}'s own history is still short "
    "({n flights} that flew since {since}) and so is {airline's} ({a} {departures} that flew).",
    "because there's no record yet of {number} flying, and only {a} of {airline's} {departures} flew.",
    "(1 departure that flew)", "(1 arrival that flew)",
    "({n flights} that flew since {since}) and there's no record yet of any of {airline's} {departures} flying.",
    "Delay: Worked out from all {departures} at Ben Gurion, because there's no record yet of {number} flying, or of "
    "any of {airline's} {departures} flying.",
    "Delay: Worked out from a mix: this flight's history ({delayed}), {airline's} history, and all {departures} at Ben "
    "Gurion.",
    # W-page-14 to 16
    "Cancellation:", "Delay:", "up to", "history", "flights", "{departures}",
    "Cancellation: Worked out from this flight's history ({cancelled}), {airline's} history, and how soon it leaves.",
    "Worked out mostly from {p}, because {n} {have}.",
    "Worked out mostly from all airlines at Ben Gurion, because {n} {have} and its airline only {a}.",
    "Worked out from all airlines at Ben Gurion, because {n} and its airline have no flights so far.",
    "Delay: Worked out mostly from {airline's} history, because {number}'s own history is still short ({n flights} "
    "that flew since {since}). {a} of {airline's} flights flew, and {k} of them were delayed an hour or more.",
    "Delay: Worked out mostly from all {departures} at Ben Gurion, because {number}'s own history is still short "
    "({n flights} that flew since {since}) and so is {airline's} ({a} flights that flew).",
    "any of {airline's} flights flying.", "any of {airline's} flights",
    # W-page-17 to 24
    "Bad weather is expected at Ben Gurion around this flight's time.",
    "Bad weather is expected in {city} around the time this flight is due to land there.",
    "Bad weather is expected in {city} around the time this flight is due to leave there.",
    "Bad weather is expected at both ends of this flight, Ben Gurion and {city}.",
    "Its chance of a delay is higher because of that.", "Its chance of being cancelled is higher because of that.",
    "Both of its chances are higher because of that.",
    "Flight data: Israel Airports Authority, published on data.gov.il.", "Weather data by Open-Meteo.com.",
    "Worked out from", "so far", "also sold as", "Updated",
    "Based on every flight at Ben Gurion Airport since {since}, and on the weather expected.",
    "Based on every flight at Ben Gurion Airport since 27 October.")
# What can never print: an airline with one flight never leads (W-page-10). The index says so itself.
NEVER = ("1 of {airline's} departures flew, and it was delayed an hour or more",
         "and it wasn't delayed an hour or more")
# Not a form: names given as examples, words the text says do not hold, and another site's.
NOT_A_FORM = ("LH 697", "Lufthansa's", "Lufthansa", "Could be counted", "had no flights",
              "next to any location Open-Meteo data are displayed")
# What the document says of its lines without writing it out: all flights named second, the ways a line ends, and the
# values a slot takes in one line and not in another.
ALSO = (
    "({cancelled}), all airlines at Ben Gurion, and how soon it leaves.",
    "all on 6 November. Also from all airlines at Ben Gurion, and how soon it leaves.",
    "all between 30 October and 3 November. Also", "({cancelled}) and all airlines at Ben Gurion.",
    "up to {upto}: {k} of its {n} flights were cancelled, {week}.$",
    "{airline's} history, and all airlines at Ben Gurion.",
    "a mix: this flight's history up to {upto} (none of its {n} flights was cancelled), {airline's} history, all",
    "a mix: this flight's history up to {upto} (1 of its 4", "(its 1 flight was cancelled), {airline's} history, all",
    "(its 1 flight was not cancelled), {airline's} history, all",
    "history (none of its {n} flights was cancelled), {airline's} history, and",
    "history (none of its {n} flights was cancelled) and {airline's} history.",
    "history (3 of its 22 flights were cancelled), {airline's} history, and",
    "history: {k} of its {n} flights were cancelled, {week}. Also",
    "history: {k} of its {n} flights were cancelled, {week}. It hasn't",
    "{number} has only 2 flights so far. {Airline} cancelled {k} of its {a} flights, {week}.",
    "{number} has only 1 flight so far. {Airline} cancelled none of its {a} flights.",
    "{number} has no flights so far. {Airline} cancelled {k} of its {a} flights.",
    "{number} has only 2 flights so far and its airline",
    "Cancellation: Worked out mostly from all airlines at Ben Gurion, because {number} has no flights so far and its "
    "airline only {a}.",
    "{delayed}) and all departures at Ben Gurion.", "{delayed}) and all arrivals at Ben Gurion.",
    "departures flew, and none of them was", "arrivals flew, and none of them was", "arrivals flew, and 1 of them was",
    "flights flew, and none of them was", "flights flew, and 1 of them was", "a mix: this flight's history (8 flights",
    "a mix: this flight's history (1 flight that flew, none",
    "a mix: this flight's history (1 flight that flew, 1 delayed",
    "(1 flight that flew)", "and only {a} of {airline's} flights flew.")
# How many lines of that part are neither set apart nor blank. A form could be written into one without quotation marks,
# which no test can tell from other words: a new line is to be read for one, and counted here.
PROSE = 51
NAMED = r"(?!its airline)[\w.&() -]+?(?:'s|')"
SLOTS = {"number": r"[A-Z0-9]{2,3} \w+", "airline's": rf"(?:its airline's|{NAMED})", "Airline": r"[\w.&'() -]+?",
         "city": r"[\w .'-]+?", "since": r"\d+ \w+", "upto": r"(?:early on \d+ \w+|\d+ \w+ at \d\d:\d\d)",
         "p": rf"(?:its airline's|{NAMED}) history", "have": r"has (?:no|only \d+) flights? so far",
         "departures": "(?:departures|arrivals)", "n flights": r"(?:1 flight|\d+ flights)",
         "a flights": r"(?:1 flight|\d+ flights)", "k": r"[\d,]+",
         "n": r"(?:[\d,]+|[A-Z0-9]{2,3} \w+)", "a": r"[\d,]+",
         "week": r"all (?:on|between) [\w ]+?",
         "delayed": r"\d+ flights? that flew, (?:none|\d+) delayed an hour or more",
         "cancelled": r"(?:none of its \d+ flights was|\d+ of its \d+ flights? (?:was|were)|its 1 flight was(?: not)?) "
                      "cancelled"}
BOTH_WAYS = {"airline's": ("its airline's", NAMED), "departures": ("departures", "arrivals")}
MONTH = r"\b(?:October|November|December)\b"


def pattern(quoted: str, figure: str = r"\\d+", **slots_: str) -> str:
    """The document's words as a pattern: its slots by SLOTS, or as given here, and any month for its own; for a figure
    of its own any other, unless `figure` keeps it. A "$" at the end is the line's end."""
    out = []
    for part in re.split(r"(\{[^}]*\})", quoted.replace("...", "").removesuffix("$")):
        if part.startswith("{"):
            out.append((SLOTS | slots_)[part[1:-1]])
        else:
            out.append(re.sub(r"\d+", figure, re.sub(MONTH, r"\\w+", re.escape(part))))
    return "".join(out) + "$" * quoted.endswith("$")


def approved() -> tuple[set[str], int]:
    """What the document quotes in its flight page's part and in its slots, and how many other lines it has there."""
    document = (ROOT / "docs" / "forecast-model-words.md").read_text(encoding="utf-8")
    quoted, prose = set(), 0
    for line in document[document.index("**Slots.**"):document.index("## W-how:")].splitlines():
        if line.startswith("> "):
            quoted.add(line[2:])
        elif line:
            quoted |= set(re.findall(r'"([^"]*)"', line))
            prose += 1
    return quoted, prose


def asked() -> dict[tuple[str, str], str]:
    """Every pattern a page must show: a form of the document, with a name for the airline and without one, of
    departures and of arrivals, where it has the slot; and ALSO, by its own figures."""
    out = {(form, value): pattern(form, **{slot: value}) for form in FORMS for slot, values in BOTH_WAYS.items()
           if f"{{{slot}}}" in form for value in values}
    out |= {(form, ""): pattern(form) for form in FORMS}
    return out | {(form, "also"): pattern(form, r"\g<0>") for form in ALSO}


@pytest.fixture(scope="module")
def shown(tool, made) -> set[str]:
    """Every paragraph a page shows without scripts, as text."""
    return {tool.clean(b.text) for page_ in pages_of(made).values() for b in tool.blocks(page_) if not b.hidden}


@pytest.fixture(scope="module")
def told(tool, made) -> set[str]:
    """Every sentence the index gives, folded or not."""
    return {sentence for kind, *rest in read((made / "index.html").read_text(encoding="utf-8")) if kind != "#"
            for piece in rest[0].split("…") for sentence in tool.sentences(piece.strip())}


def test_every_approved_form_is_on_a_page_and_in_the_index(shown, told):
    """A line or a form added to the document, or one of its words changed, fails here until it has a case."""
    quoted, prose = approved()
    assert len(set(FORMS)) == len(FORMS) and set(FORMS) | set(NEVER) | set(NOT_A_FORM) == quoted and prose == PROSE
    for what, wanted in asked().items():
        assert any(re.search(wanted, text_) for text_ in shown), what
    for form in FORMS:
        for sentence in re.split(r"(?<=\.) (?=[A-Z{])", form):
            assert any(re.search(pattern(sentence), text_) for text_ in told), sentence
    for form in NEVER:
        assert not any(re.search(pattern(form), text_) for text_ in shown), form


def test_every_made_up_line_is_asked_for(tool):
    """No case can go without a failure: each is the only one that has something `asked`."""
    lines = {}
    for (half, new, ahead), cases in tool.LINES.items():
        for case in cases:
            line = tool.basis(half, new, ahead, case, "LO 155", "LOT POLISH AIRLINES", "LOT", case.way or "D")
            lines[f"{words.LEAD_WORDS[half]} {words.worked_line(line).text}"] = half, new, ahead, case
    assert len(lines) == sum(map(len, tool.LINES.values()))
    having = [[line for line in lines if re.search(wanted, line)] for wanted in asked().values()]
    assert sorted(set(lines) - {line for only in having if len(only) == 1 for line in only}) == []


def test_the_lines_are_the_same_on_any_model(tool, made, shown):
    """The forms come from the script alone: another model, of other flights and another airline, shows the same."""
    def forms(pages: list) -> dict:
        return {told_: where for page_ in pages for told_, where in page_.lines.items()}
    first_, second = (forms(tool.every_page(tool.Model(*model))[0]) for model in (
        a_model(), a_model(ahead=8, airline="OS")))
    assert first_ == second and len(first_) == len({where[0] for where in first_.values()})
    assert Counter(where[0][:3] for where in first_.values()) == {
        (HALVES[::-1].index(half), not new, not ahead): len(cases) for (half, new, ahead), cases in tool.LINES.items()}
    lines = {t for t in shown if re.match("(?:Cancellation|Delay): ", t)}
    assert len({tool.form(t.replace("LOT", "…").replace("Air France", "…")) for t in lines}) >= 60


def test_whose_history_leads_is_the_sites_own_choice(tool):
    """And so an airline with one flight never leads, at any weights the learning tries: the two forms of W-page-10 that
    the index names as never printed."""
    for (half, new, ahead), cases in tool.LINES.items():
        for case in cases:
            line = tool.basis(half, new, ahead, case, "LO 155", "LOT POLISH AIRLINES", "LOT", "D")
            n, a = case.own[0], case.theirs[0]
            if new:
                assert line.leads == forecast.leads(n, a, tool.RECIPE.weights[half])
                assert line.second == ("airline" if a >= tool.RECIPE.weights[half].airline else "airport")
            else:
                assert line.leads == ("number" if n >= 14 else "airline" if a >= 100 else "airport")
    def of(own: int, theirs: int, new: bool) -> tuple[str, str]:
        line = tool.basis("delays", new, True, tool.Case((own, 0), (theirs, 0)), "LO 155", "LOT", "LOT", "D")
        return line.leads, line.second
    assert [of(12, 60, True), of(12, 60, False)] == [("number", "airline"), ("airport", "airport")]
    assert [of(14, 99, False), of(13, 100, False)] == [("number", "airport"), ("airline", "airline")]
    assert all(w in learn.LADDER for weights in tool.RECIPE.weights.values() for w in weights)
    assert {forecast.leads(n, 1, Weights(airline=a, number=b)) for n in range(600) for a in learn.LADDER
            for b in learn.LADDER} == {"number", "mix", "airport"}


def test_a_late_day_is_the_only_one_ahead(tool):
    """LO 700 has two days ahead: with one of them late its page would still have a delay chance, for the other."""
    model = tool.Model(*a_model())
    fits = {situation: [model.fits(f"flight/LO{number}-D.html", situation, None) for number in (700, 702)]
            for situation in (tool.CALM, tool.LATE)}
    assert fits == {tool.CALM: [True, True], tool.LATE: [False, True]}


def test_no_page_stands_twice_in_a_state(tool, monkeypatch):
    model = tool.Model(*a_model())
    chosen = tool.choose(model, {"both undecided": ()})["both undecided"]
    assert len({one.page for one in chosen}) == len(chosen) == 6 and not any(one.cases for one in chosen)
    monkeypatch.setattr(model, "fits", lambda page, situation, way: page == chosen[0].page)
    with pytest.raises(tool.NoPage, match=f"no page left in this model for {tool.CALM}"):
        tool.choose(model, {"both undecided": ()})


def test_a_model_without_a_page_for_a_situation_is_refused(tool, tmp_path, capsys):
    code, out = run(tool, tmp_path, busy_model)
    assert code == 2 and not out.exists()
    assert "no page left in this model for" in capsys.readouterr().err


# --- the pages are the site's own ---------------------------------------------------------------------

def test_with_no_start_they_are_the_builds_pages_byte_for_byte(tool):
    """The script gathers what the page functions are given as the site build does: without its made-up parts each kind
    of page is the one the build writes."""
    model = a_model()
    ours, site = tool.Model(*model), build.render(*model, recipe=OFF, check_sentences=False).files
    assert ours.front(None) == site["index.html"] and ours.how(None) == site[HOW]
    for page in ours.by_page:
        assert ours.flight(page, tool.CALM, None) == site[page], page


def test_every_page_says_made_up_in_its_title_and_nothing_else_is_added(tool, made):
    """The title's first words and the stopped clock are all that is put in, and the font preloads, which fail from the
    disk and take the faces with them, all that is taken out; the rest is the page function's."""
    for name, page in pages_of(made).items():
        assert page.count("<title>Made-up: ") == 1 == page.count("<title>") == page.count("Made-up"), name
        assert '<meta name="robots" content="noindex">' in page and "preload" not in page, name
    model, (name, verdicts) = tool.Model(*a_model()), list(tool.states().items())[2]
    told = tool.facts(model, verdicts)
    folder = sorted(p for p in made.iterdir() if p.is_dir())[2]
    for file, whole in (("index.html", model.front(told)), (HOW, model.how(told))):
        ours = (folder / file).read_text(encoding="utf-8")
        ours = re.sub(r"\n<script>Date.now = \(\) => \d+;</script>", "", ours).replace("<title>Made-up: ", "<title>")
        assert ours == "".join(line for line in whole.splitlines(keepends=True) if 'rel="preload"' not in line)


def test_the_clock_of_a_page_stands_half_an_hour_after_its_update(made):
    """Or the page's own script would find every flight ahead gone by the day the pages are read."""
    for name, page in pages_of(made).items():
        [now] = re.findall(r"<script>Date\.now = \(\) => (\d+);</script>", page)
        updated = re.search(r'data-updated="([^"]+)Z"', page)[1]
        assert int(now) / 1000 == (datetime.fromisoformat(updated).replace(tzinfo=timezone.utc)
                                   + timedelta(minutes=30)).timestamp(), name
        assert page.index("Date.now") < page.index("fromhere.js")
    how = [page for name, page in pages_of(made).items() if name.endswith(HOW)]
    assert all('data-updated="2027-04-12T01:30:00Z"' in page for page in how)  # after the last date of any verdict


# --- they open from the disk ----------------------------------------------------------------------------

def test_every_link_between_them_works_from_the_folder(made):
    """The style sheet, the scripts, the fonts and every page that was made, with the place on it. What is left leads to
    pages of the site that were not made: another day, another flight, the list of cancelled flights."""
    for path in sorted(made.rglob("*.html")):
        page = path.read_text(encoding="utf-8")
        for link in re.findall(r'(?:href|src)="([^"]+)"', page):
            link = html.unescape(link)
            if link.startswith("https://"):
                continue
            file, _, place = link.partition("#")
            target = (path.parent / file).resolve() if file else path
            if not target.exists():
                assert re.fullmatch(r"(?:\.\./)?(?:day/|flight/|cancellations\.html).*", file), (path, link)
                assert path != made / "index.html"
            elif place and not place.startswith(":~:"):
                assert f'id="{place}"' in target.read_text(encoding="utf-8"), (path, link)
    sheet = (made / "style.css").read_text(encoding="utf-8")
    assert all((made / font).is_file() for font in re.findall(r'url\("([^"]+)"\)', sheet))


# --- the index -----------------------------------------------------------------------------------------

def page(tool, kind: str, state: str, body: str, foot: str = "The foot.", **kw):
    return tool.Page(kind, state, f"LY 1: {state}", f"{state}/{kind}.html",
                     f"<main>{body}</main>\n<footer><p>{foot}</p></footer>", **kw)


def read(index: str) -> list[tuple]:
    """The index as a reader meets it: ("#", heading), then ("##", a group's heading), or ("new" or "old", the
    paragraph, the line under it). The last two sections, what is on no page and the list of pages, are left out."""
    out = []
    for heading, body in re.findall(r"<h2>(.*?)</h2>\n(.*?)</section>", index, re.S)[:-2]:
        out.append(("#", html.unescape(heading)))
        fold = body.find("<details>")
        for m in re.finditer(r'<h3>(.*?)</h3>|<div class="read">\n(.*?)\n<p class="note">(.*?)</p>\n</div>', body,
                             re.S):
            out.append(("##", html.unescape(m[1])) if m[1] else
                       ("old" if 0 <= fold < m.start() else "new", text(m[2]), text(m[3])))
    return out


def one(tool, half: str = "delays"):
    return tool.verdict(half, tool.MADE[half][tool.PASS])


def test_the_index_gives_each_paragraph_once_under_its_place(tool):
    """By hand: two states of one page, today's site beside them. A paragraph in both stands once; two that differ only
    in a figure, a date or a name, whatever ending the name takes, are one; what was read further up, or is on today's
    site, is cut to "…", and a paragraph of nothing else is folded away; a heading that is not today's is to be read."""
    how = "How this works"
    today = ["<main><h2>One</h2><p>As ever. It counts 5 flights. It reads about 3%.</p></main>"]
    pages = [page(tool, how, "first", "<h1>Title</h1><h2>One</h2><p>As ever. It reads under 1%.</p>"
                                      "<p>New here. It counts 7 flights. As ever. So there. It counts 1 flights.</p>"
                                      "<ul><li><b>On</b> 3 May 2027.</li></ul>"),
             page(tool, how, "second", "<h1>Title</h1><h2>One</h2><p>New here. But not this.</p>"
                                       "<p>So there. New here.</p><ul><li><b>On</b> 12 June 2027.</li></ul>"
                                       "<h2>Two</h2><p>1 flight.</p>"
                                       '<p>Of <span class="d">LOT</span>&#x27;s.</p><p>2 flights.</p>'
                                       '<p>Of <span class="d">Swiss Air. S</span>&#x27;.</p>'
                                       '<p>Of <span class="d">Arkia</span>&#x27;s own.</p><p>17</p>')]
    every = {"first": (), "second": (one(tool),)}
    first_, second = "While both are undecided. See it on a page", "Once one or both are decided. See it on a page"
    both = "In every state. See it on a page"
    assert read(tool.index(pages, today, "", every)) == [
        ("#", "How this works: at the top"), ("new", "Title", both),
        ("#", "How this works: One"),
        ("new", "New here. … So there. …", first_), ("new", "… But not this.", second),
        ("new", "On 3 May 2027.", both),  # after both, as on each page
        ("old", "As ever. It reads under 1%.", first_), ("old", "So there. New here.", second),
        ("#", "How this works: Two"), ("new", "Two", f"A new heading. {second}"),
        ("new", "1 flight.", second), ("new", "2 flights.", second), ("new", "Of LOT's.", second),
        ("new", "Of Arkia's own.", second),
        ("#", "The foot of every page"), ("new", "The foot.", "On every page. See it on a page")]


def test_the_test_goes_by_half_and_result_and_the_lines_by_chance_and_version(tool, made):
    """A group's paragraphs are in their page's order, the verdict's own first."""
    index = read((made / "index.html").read_text(encoding="utf-8"))
    groups, place = {}, None
    for kind, first_, *_ in index:
        if kind == "#":
            place = first_
        elif kind == "##":
            groups.setdefault(place, {})[first_] = []
        elif kind == "new" and place in groups:
            [*_, last] = groups[place].values()
            last.append(first_)
    assert set(groups) == {"How this works: The test of the new version",
                           "A flight page: what each chance was worked out from"}
    test, lines = (groups[place] for place in sorted(groups, reverse=True))
    assert list(test) == ["What is tested", "Delays, undecided", "Delays, passed", "Delays, passed by the nearer total",
                          "Delays, not passed", "Cancellations, undecided", "Cancellations, passed",
                          "Cancellations, not passed", "Under the last table"]
    starts = {group: own[0].split(".")[0] for group, own in test.items()}
    assert starts == {
        "What is tested": "This site began with a simple first version, whose numbers were a starting choice",
        "Delays, undecided": "Delays: not decided yet",
        "Delays, passed": "Delays: the new version passed, on 27 March 2027",
        "Delays, passed by the nearer total": "The total: passed, by being nearer",
        "Delays, not passed": "Delays: the new version did not pass, on 27 March 2027",
        "Cancellations, undecided": "Cancellations: not decided yet",
        "Cancellations, passed": "Cancellations: the new version passed, on 4 April 2027",
        "Cancellations, not passed": "Cancellations: the new version did not pass, on 4 April 2027",
        "Under the last table": "How to read it"}
    results = [t.split(".")[0] for t in test["Delays, passed"]]
    assert results[2:5] == ["The total: passed", "The average error: passed", "The highest chances: passed"]
    over_the_table = [next(n for n, t in enumerate(test["Delays, passed"]) if start in t) for start in (
        "The highest chances", "The new version was ahead", "The weather stayed", "It didn't help",
        "It made no difference", "Delays: the chances given")]
    assert over_the_table == sorted(over_the_table)  # as on the page
    assert [t.split(".")[0] for t in test["Delays, not passed"]][1:4] == [
        "The total: not passed", "The average error: not passed", "The highest chances: not passed"]
    # the first version's cancellation lines are today's own, so they are folded away, and the index says so
    assert list(lines) == ["Cancellation, from the new version", "Cancellation, still from the first version",
                           "Delay, from the new version", "Delay, still from the first version"]
    assert [group for group, own in lines.items() if not own] == ["Cancellation, still from the first version"]
    note = "still from the first version Today's words with “Cancellation:” in front. They are folded away"
    assert note in text((made / "index.html").read_text(encoding="utf-8"))
    assert all(t.startswith(group.split(",")[0]) for group, own in lines.items() for t in own)
    folded = [t for kind, t, *_ in index if kind == "old"]
    assert any(re.match("Cancellation: Worked out mostly from .* has no flights so far", t) for t in folded)


def test_a_chances_openings_stand_before_its_steps_and_its_ends_after_them(made):
    index = read((made / "index.html").read_text(encoding="utf-8"))
    start = index.index(("#", "How this works: How a flight's chance is worked out")) + 1
    own = [t for kind, t, *_ in index[start:] if kind == "new"][:30]
    kinds = ["opens" if "The two chances are" in t or "Both chances come from the new" in t or "still comes from" in t
             or "don't use the weather" in t else "ends" if "a bad storm counts" in t or "take this one's place" in t
             else "steps" for t in own]
    assert [kind for kind, _ in itertools.groupby(kinds)] == ["opens", "steps", "ends"]
    assert (kinds.count("opens"), kinds.count("ends")) == (6, 4)


def test_several_pages_in_one_order(tool):
    """By hand. Each page's own order; what may come second first, and what ends a page last; one that a page has twice
    by its second place; and of two pages that disagree, the first."""
    assert tool.merged([["a", "b", "c", "z"], ["a", "b", "d", "z"], ["a", "x", "c", "y"]]) == list("abxcdzy")
    assert tool.merged([["a", "b", "w", "e"], ["a", "c", "w", "d", "b", "w", "e"], ["a", "c", "w", "d", "f"]]) == list(
        "acdbwef")
    assert tool.merged([["a", "b", "c"], ["a", "c", "b"]]) == ["a", "b", "c"]
    assert tool.merged([]) == []


def verdicts_of(tool, half: str) -> list:
    """Every way the half's three parts, its lead and its weather can come out."""
    of = tool.MADE[half]
    errors = [(made_.errors, False) for made_ in (of[tool.PASS], of[tool.FAIL])] + [
        (made_.close, True) for made_ in (of[tool.PASS], of[tool.FAIL])] + [((0.05, 0.05), True)]
    return [tool.verdict(half, of[total]._replace(tenth=of[tenth].tenth, errors=pair, close=pair), luck, kept)
            for total, tenth, (pair, luck), kept in itertools.product(of, (tool.PASS, tool.FAIL), errors,
                                                                      (True, False, None))]


def test_a_note_holds_however_the_test_comes_out(tool):
    """Each paragraph of "How this works" stands where its note says and nowhere else, in the script's own states and in
    every way one half can come out, alone and beside the other. No paragraph turns up there that the states lack."""
    model, every = tool.Model(*a_model()), tool.states() | tool.BESIDE
    today = {tool.form(b.text) for b in tool.blocks(model.how(None))}

    def on_the_page(verdicts) -> set[str]:
        return {tool.form(b.text) for b in tool.blocks(model.how(tool.facts(model, verdicts)))} - today
    states = {name: on_the_page(verdicts) for name, verdicts in every.items()}
    notes = {told_: tool.when({name for name, own in states.items() if told_ in own}, every)
             for told_ in set().union(*states.values())}
    delays, cancellations = (verdicts_of(tool, half) for half in HALVES)
    assert len(delays) == len(cancellations) == 90
    wider = [(v,) for v in (*delays, *cancellations)] + [
        (v, cancellations[7 * n % 90]) for n, v in enumerate(delays)]
    wrong, rules = set(), dict(tool.RULES)
    for verdicts, own in [*((every[name], own) for name, own in states.items()),
                          *((verdicts, on_the_page(verdicts)) for verdicts in wider)]:
        pair = [next((v for v in verdicts if v.half == half), None) for half in HALVES]
        assert own <= set(notes), own - set(notes)
        wrong |= {(note, told_) for told_, note in notes.items() if bool(rules[note](*pair)) != (told_ in own)}
    assert wrong == set()


def test_each_paragraph_says_when_it_stands(tool, made):
    """Of the explainer and the front page, for every one of them, by hand for some; a line of a flight page by whose
    history leads; and no two rules hold in the same states, so that none can be said in another's place."""
    index, place, stands = read((made / "index.html").read_text(encoding="utf-8")), "", {}
    for kind, first_, *rest in index:
        if kind == "#":
            place = first_
        elif kind != "##" and not place.startswith("A flight page"):
            assert not rest[0].startswith(("See ", "A new heading. See ")), first_
            stands[first_] = rest[0].partition(". See")[0]
        elif kind == "new":
            assert re.match("(?:When|With no flight ahead, when|On a day with a storm, when) .*[.] See [A-Z0-9]{2,3} ",
                            rest[0])
    for start, said in {
            "Four signs being tested": "A new heading. In every state",
            "For now, both chances": "While both are undecided",
            "Delays: not decided yet.": "While the delays are undecided",
            "The total: passed. The new version's chances add up to 1,156 delayed": "When the delays' total fits",
            "The average error: passed.": "When the average error passes in one test or both",
            "The average error: not passed.": "When the average error fails in one test or both",
            "… Of the 2,290 flights with the new version's": "When the cancellations' highest chances pass",
            "The new version was ahead": "When the new version leads by what could be luck in one test or both",
            "The first version was ahead": "When the first version leads by what could be luck in one test or both",
            "Delays: the new version did not pass": "When the delays did not pass",
            "Cancellations: the chances given": "Once the cancellations are decided",
            "The chance of a delay is worked out in steps.": "When the delays passed",
            "The chance of a delay comes from the first version.": "When only the cancellations passed",
            "Both chances come from the new version": "When both passed",
            "One more thing comes from": "Unless both left the weather out",
            "One more thing came from": "When both left the weather out",
            "What bad weather means here.": "When a chance uses the weather",
            "On average error, the two came out level.": "When the two versions are level in one test or both",
            "The weather stayed": "When one test or both kept the weather",
            "The weather was left out.": "When the weather made the average error worse in one test or both",
            "Where the one flight in ten ends": "When a count of the highest chances is not whole",
            "The chances on this site are estimates": "On every page",
            "Flight data: Israel Airports Authority, published on data.gov.il. Weather":
                "On a flight page with a chance that used the weather"}.items():
        assert {when for told_, when in stands.items() if told_.startswith(start)} == {said}, start
    every = tool.states() | tool.BESIDE
    halves = {name: [next((v for v in verdicts if v.half == half), None) for half in HALVES]
              for name, verdicts in every.items()}
    hold = [frozenset(name for name, pair in halves.items() if rule(*pair)) for _, rule in tool.RULES]
    assert all(hold) and len(set(hold)) == len(hold) == len({said for said, _ in tool.RULES})
    used = {folder: 'data-weather="' in page_ for folder, page_ in pages_of(made).items()}
    assert used == {folder: "Weather data by Open-Meteo.com." in text(page_[page_.index("<footer>"):])
                    for folder, page_ in pages_of(made).items()}


def test_the_index_opens_a_page_that_shows_the_paragraph(tool):
    """A hidden one is told from a page that shows it, when there is one. A line kept hidden for when its flight has
    left is passed over: the pages with no flight ahead show its form."""
    flight_ = "A flight page"
    pages = [page(tool, flight_, "first", '<div class="support"><p class="s-line" hidden>Not yet.</p>'
                                          '<p class="worked" hidden>None ahead.</p>'
                                          '<div hidden><p>Only here.</p></div></div>'),
             page(tool, flight_, "second", '<div class="support"><p class="s-line">Not yet.</p></div>')]
    index = tool.index(pages, [], "", {"first": (), "second": ()})
    assert read(index)[:3] == [("#", "A flight page: the other lines under the chances"),
                               ("new", "Not yet.", "See LY 1"), ("new", "Only here.", "See LY 1")]
    assert 'href="second/A%20flight%20page.html#:~:text=Not%20yet."' in index
    assert index.count('href="first/A%20flight%20page.html"') == 2  # under the paragraph, and in the list of pages
    assert "Only%20here" not in index


def test_a_table_stands_in_the_index_as_a_table(tool):
    table = ("<table><thead><tr><th>The chance given</th><th>flights</th></tr></thead>"
             "<tbody><tr><td>{}</td><td>{}</td></tr></tbody></table>")
    pages = [page(tool, "How this works", "first", table.format("under 1%", "1,204") + table.format("under 1%", "9"))]
    index = tool.index(pages, [], "", {"first": ()})
    assert index.count("<table>") == 1
    assert ("<tr><th>The chance given</th><th>flights</th></tr>\n<tr><td>under 1%</td><td>1,204</td></tr>") in index


def test_the_index_names_what_is_approved_and_on_no_page(tool, made, shown):
    index = (made / "index.html").read_text(encoding="utf-8")
    [last] = re.findall(r'<section id="not-shown">\n<h2>Approved, and on no page here</h2>\n(.*?)</section>', index,
                        re.S)
    lines = [text(item) for item in re.findall(r"<li>(.*?)</li>", last)]
    assert len(lines) == 3 and "W-how-26" in lines[2] and "not built" in lines[2]
    for line, form in zip(lines, NEVER):
        assert re.search(pattern(form), line) and "(W-page-10). An airline with one flight never leads" in line


def words_of(page: str) -> Counter:
    """The words in a page's main column and foot, its scripts left out."""
    body = re.sub(r"<script\b.*?</script>", " ", page[page.index("<main>"):], flags=re.S)
    return Counter(re.findall(r"[^\W\d_]+", text(body)))


def test_the_index_leaves_no_word_of_a_page_out_and_repeats_no_sentence(tool, made):
    """The blocks of a page hold all its words. Under each place the index has as many paragraphs as the pages have
    forms there, but for a line kept hidden for when its flight has left, each a page's own; and of what is to be read
    no sentence stands twice."""
    forms, texts = {}, {}
    for name, page_ in pages_of(made).items():
        blocks, file = tool.blocks(page_), name.partition("/")[2]
        kind = {"index.html": tool.FRONT, HOW: tool.HOW}.get(file, tool.FLIGHT)
        assert sum((Counter(re.findall(r"[^\W\d_]+", b.text)) for b in blocks), Counter()) >= words_of(page_), name
        for b in blocks:
            if (b.hidden and "worked" in b.within) or ("h2" in b.within and kind != tool.FLIGHT):  # a place's own name
                continue
            forms.setdefault(tool.place(kind, b), set()).add(tool.form(b.text))
            texts.setdefault(tool.place(kind, b), set()).update(map(tool.clean, b.pieces))
    given, black = {}, Counter()
    for kind, first_, *rest in read((made / "index.html").read_text(encoding="utf-8")):
        if kind == "#":
            place = first_
            given[place] = 0
        elif kind != "##" and not rest[0].startswith("A new heading"):
            given[place] += 1
            pieces = [first_] if first_ in texts[place] else [  # a table is one piece, and may hold a "…" of the site's
                piece for run_ in first_.split("…") if run_.strip() for piece in tool.sentences(run_.strip())]
            assert set(pieces) <= texts[place], first_
            if kind == "new":
                black.update(map(tool.key, pieces))
    assert given == {place: len(own) for place, own in forms.items()}
    assert len(black) > 100 and [sentence for sentence, n in black.items() if n > 1] == []


def test_the_index_says_at_its_top_that_the_figures_are_invented(made):
    index = (made / "index.html").read_text(encoding="utf-8")
    assert "<title>Made-up pages" in index and '<meta name="viewport"' in index and "noindex" in index
    assert text(index[index.index("<h1>"):]).startswith("Made-up pages Take every figure here as invented.")
    assert "10 Nov at 02:00" in text(index)  # which list the real flights are from


# --- the folder it writes ---------------------------------------------------------------------------------

def test_nothing_is_written_outside_the_folder(tool, made, tmp_path, monkeypatch, capsys, israeli_machine):
    """And on a machine in Israel, from another folder, it is the same bytes."""
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    code, out = run(tool, tmp_path, out="new/pages")
    assert code == 0
    assert {p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if out not in (p, *p.parents)} == {
        "here", "model", "model/flights.parquet", "new"}
    files = [{p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()} for root in (made, out)]
    assert files[0] == files[1]
    # what it prints holds how much it made, and no figure of a page
    assert capsys.readouterr().out == (f"84 states, 54 flight pages, every page through the upload check -> "
                                       f"{out}/index.html\n")


def test_no_made_up_page_can_be_uploaded_by_hand(made):
    """scripts/publish.sh refuses a folder without the site build's marker. Neither the folder nor any state's in it has
    one."""
    script = (SCRIPT.parent / "publish.sh").read_text(encoding="utf-8")
    assert f'if [ ! -f "$SITE/{build.MARKER}" ]; then\n' in script
    assert [path.name for path in made.rglob("*") if path.name.startswith(".")] == []


@pytest.mark.parametrize("what", ["a file in it", "a file in its place"])
def test_a_folder_in_use_is_refused(tool, tmp_path, capsys, what):
    out = tmp_path / "pages"
    kept = out if what == "a file in its place" else out / "kept.txt"
    kept.parent.mkdir(exist_ok=True)
    kept.write_text("mine", encoding="utf-8")
    code, _ = run(tool, tmp_path)
    assert code == 2 and "is not a new or empty folder" in capsys.readouterr().err
    assert kept.read_text(encoding="utf-8") == "mine" and [p for p in out.rglob("*")] == [kept] * (kept != out)


def test_no_model_is_refused(tool, tmp_path, capsys):
    assert tool.main(["--model", str(tmp_path), "--out", str(tmp_path / "pages")]) == 2
    assert f"no model under {tmp_path}" in capsys.readouterr().err and list(tmp_path.iterdir()) == []


def test_a_page_the_upload_check_refuses_fails_the_run(tool, tmp_path, monkeypatch, capsys):
    """Each fault named by its page, and the pages are left there to be looked at."""
    model = tool.Model(*a_model())
    how = model.how(tool.facts(model, ()))
    pages = [tool.Page(tool.HOW, "both undecided", "S", "01-s/how-it-works.html", how.replace("CC BY 4.0", "the odds")
                       .replace("https://creativecommons.org/licenses/by/4.0/", "#"))]
    monkeypatch.setattr(tool, "every_page", lambda model: (pages, []))
    code, out = run(tool, tmp_path)
    told = capsys.readouterr()
    assert code == 1 and (out / "01-s/how-it-works.html").exists()
    assert told.err == "01-s/how-it-works.html: missing the link to the weather's licence\n"
    assert told.out.startswith("1 states, 0 flight pages, NOT every page through the upload check")
