"""The pages from made-up verdicts (scripts/verdict_pages.py; docs/forecast-model.md, "What the traveller reads"): every
state is there and passes the upload check as a whole folder, the pages are the site's own, they open from the disk, the
index gives each paragraph once, and nothing is written outside the folder asked for. A made-up model; all times are
naive UTC."""
from __future__ import annotations

import dataclasses
import html
import importlib.util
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
from timeline import build, check, forecast, words
from timeline.recipe import HALVES

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "verdict_pages.py"
HOW = "how-it-works.html"
STATIC = {"style.css", "search.js", "fromhere.js", *(f"fonts/{name}" for name in build.FONT_FILES)}
BAD = "Bad weather is expected"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("verdict_pages_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def a_model(ahead: int = 6) -> tuple[list[dict], list[dict], list[dict]]:
    """busy_model with `ahead` more flights ahead of LAST each way, at Athens, each of a number that has flown once."""
    table, obs, snaps = busy_model()
    for i in range(ahead):
        for n, direction in enumerate("DA"):
            for sched, outcome in ((LAST - (100 + i) * HOUR, "departed" if direction == "D" else "landed"),
                                   (LAST + (20 + 3 * i + n) * HOUR, "open")):
                f = flight(f"{direction}{i} {outcome}", sched + 2 * HOUR, airline="AE", flight_no=str(700 + 2 * i + n),
                           direction=direction, airport="ATH", city_en="ATHENS", outcome=outcome,
                           first_seen_at=sched - 70 * HOUR)
                table.append(f)
                obs.append(first(f, observed_at=f["first_seen_at"]) | {"sched_utc": sched, "est_utc": sched})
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


def test_three_states_beside_them_have_what_no_other_has(tool):
    """A weather kept by one half of two that passed, both ways round, and two versions level with each other."""
    first_, second, level = tool.BESIDE.values()
    assert slots(first_) == ("model", "plain") and slots(second) == ("plain", "model")
    assert not {("model", "plain"), ("plain", "model")} & {slots(verdicts) for verdicts in tool.states().values()}
    assert [(v.ahead, v.passed, v.errors[0] == v.errors[1], v.weather[0] == v.weather[1]) for v in level] == [
        ("level", False, True, True)]
    assert all(v.ahead != "level" for verdicts in tool.states().values() for v in verdicts)


def test_every_state_is_a_whole_folder_that_passes_the_upload_check(tool, made):
    states = tool.states() | tool.BESIDE
    folders = sorted(p.name for p in made.iterdir() if p.is_dir() and p.name != "fonts")
    assert len(folders) == len(states) == 76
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
            assert ("Chance its next flight is cancelled:" in page) == (name == tool.NONE_AHEAD)
            assert ("Chance it's cancelled:" in page) == (name != tool.NONE_AHEAD)
        top = shown[tool.LATE].partition("Worked out")[0]
        assert re.search(r"· expected \d\d:\d\d · UPCOMING · DELAYED", top) and "Chance it's delayed" not in top


def test_the_storms_stand_at_every_place_the_words_have(tool, made):
    lines = [re.search(rf"{BAD} (.*?) ?\. (?:Its|Both)", check.shown_text(pages[tool.STORM]))[1]
             for pair, pages in flight_pages(tool, made).items() if "model" in pair]
    assert {re.sub("in .* around the time", "in … around the time", line) for line in lines} == {
        "at Ben Gurion around this flight's time", "in … around the time this flight is due to land there",
        "in … around the time this flight is due to leave there",
        "at both ends of this flight, Ben Gurion and Athens"}


def test_the_page_with_the_most_unread_lines_is_taken(tool, monkeypatch):
    """By hand, for two states and two situations: the most lines no page before it has; of two alike, the one whose
    lines fewer pages have; no page twice in one state."""
    monkeypatch.setattr(tool, "SITUATIONS", (tool.CALM, tool.NOT_KNOWN))

    def chosen(**lines: set[str]) -> dict[str, list[tuple[str, str]]]:
        model = SimpleNamespace(by_page=lines, fits=lambda page, situation, way: True,
                                forms=lambda page, situation, verdicts: lines[page])
        return {state: [(c.page, c.situation) for c in own]
                for state, own in tool.choose(model, {"first": (), "second": ()}).items()}
    assert chosen(a={"common"}, b={"common", "often"}, c={"often"}, d={"rare"}) == {
        "first": [("b", tool.CALM), ("d", tool.NOT_KNOWN)], "second": [("a", tool.CALM), ("b", tool.NOT_KNOWN)]}
    assert chosen(a={"common"}, b={"common"}, c={"rare"}) == {
        "first": [("c", tool.CALM), ("a", tool.NOT_KNOWN)], "second": [("a", tool.CALM), ("b", tool.NOT_KNOWN)]}


def test_a_model_without_a_page_for_a_situation_is_refused(tool, tmp_path, capsys):
    code, out = run(tool, tmp_path, lambda: a_model(ahead=0))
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

def page(tool, kind: str, state: str, body: str, foot: str = "The foot."):
    return tool.Page(kind, state, state, f"{state}/{kind}.html",
                     f"<main>{body}</main>\n<footer><p>{foot}</p></footer>")


def read(index: str) -> list[tuple]:
    """The index as a reader meets it: ("#", heading), then ("new" or "old", the paragraph with its grey sentences in
    brackets, the line under it)."""
    out = []
    for heading, body in re.findall(r"<h2>(.*?)</h2>\n(.*?)</section>", index, re.S)[:-1]:  # the last lists the pages
        out.append(("#", html.unescape(heading)))
        fold = body.find("<details>")
        for m in re.finditer(r'<div class="read">\n(.*?)\n<p class="note">(.*?)</p>\n</div>', body, re.S):
            told = re.sub(r'<span class="seen">(.*?)</span>', r"[\1]", m[1])
            out.append(("old" if 0 <= fold < m.start() else "new", text(told), text(m[2])))
    return out


def test_the_index_gives_each_paragraph_once_under_its_place(tool):
    """By hand: two states of one page, today's site beside them. A paragraph in both stands once; two that differ only
    in a figure, a date or a name are one; a sentence read further up, or on today's site, is grey."""
    how = "How this works"
    today = ["<main><h2>One</h2><p>As ever. It counts 5 flights.</p></main>"]
    pages = [page(tool, how, "first", "<h1>Title</h1><h2>One</h2><p>As ever. It counts 7 flights.</p>"
                                      "<p>New here. It counts 7 flights.</p><ul><li><b>On</b> 3 May 2027.</li></ul>"),
             page(tool, how, "second", "<h1>Title</h1><h2>One</h2><p>New here. But not this.</p>"
                                       "<ul><li><b>On</b> 12 June 2027.</li></ul><h2>Two</h2><p>1 flight.</p>"
                                       '<p>Of <span class="d">LOT</span>&#x27;s.</p><p>2 flights.</p>'
                                       '<p>Of <span class="d">Swiss Air. S</span>&#x27; own.</p>'
                                       '<p>Of <span class="d">Arkia</span>&#x27;s own.</p><p>17</p>')]
    assert read(tool.index(pages, today, "")) == [
        ("#", "How this works: at the top"),
        ("new", "Title", "On 2 of 2 pages. Open first"),
        ("#", "How this works: One"),
        ("new", "New here. [It counts 7 flights.]", "On 1 of 2 pages. Open first"),
        ("new", "On 3 May 2027.", "On 2 of 2 pages. Open first"),
        ("new", "[New here.] But not this.", "On 1 of 2 pages. Open second"),
        ("old", "As ever. It counts 7 flights.", "On 1 of 2 pages. Open first"),
        ("#", "How this works: Two"),
        ("new", "1 flight.", "On 1 of 2 pages. Open second"),
        ("new", "Of LOT's.", "On 1 of 2 pages. Open second"),
        ("new", "2 flights.", "On 1 of 2 pages. Open second"),
        ("new", "Of Swiss Air. S' own.", "On 1 of 2 pages. Open second"),
        ("#", "The foot of every page"),
        ("new", "The foot.", "On 2 of 2 pages. Open first")]


def test_the_index_opens_a_page_that_shows_the_paragraph(tool):
    """A hidden one is told from a page that shows it, when there is one; else the line under it says it is hidden."""
    flight_ = "A flight page"
    pages = [page(tool, flight_, "first", '<div class="support"><p class="worked" hidden>None ahead.</p>'
                                          '<div hidden><p>Only here.</p></div></div>'),
             page(tool, flight_, "second", '<div class="support"><p class="worked">None ahead.</p></div>')]
    index = tool.index(pages, [], "")
    assert read(index)[:4] == [
        ("#", "A flight page: what each chance was worked out from"),
        ("new", "None ahead.", "On 2 of 2 pages. Open second"),
        ("#", "A flight page: the other lines under the chances"),
        ("new", "Only here.", "On 1 of 2 pages. Hidden there until the page's own script shows it. Open first")]
    assert 'href="second/A%20flight%20page.html#:~:text=None%20ahead."' in index
    assert 'href="first/A%20flight%20page.html"' in index


def test_a_table_stands_in_the_index_as_a_table(tool):
    table = ("<table><thead><tr><th>The chance given</th><th>flights</th></tr></thead>"
             "<tbody><tr><td>{}</td><td>{}</td></tr></tbody></table>")
    pages = [page(tool, "How this works", "first", table.format("under 1%", "1,204") + table.format("under 1%", "9"))]
    index = tool.index(pages, [], "")
    assert index.count("<table>") == 1
    assert ("<tr><th>The chance given</th><th>flights</th></tr>\n<tr><td>under 1%</td><td>1,204</td></tr>") in index


def words_of(page: str) -> Counter:
    """The words in a page's main column and foot, its scripts left out."""
    body = re.sub(r"<script\b.*?</script>", " ", page[page.index("<main>"):], flags=re.S)
    return Counter(re.findall(r"[^\W\d_]+", text(body)))


def test_the_index_leaves_no_word_of_a_page_out_and_repeats_no_paragraph(tool, made):
    """The blocks of a page hold all its words. Under each place the index has as many paragraphs as the pages have
    forms there, each a page's own, and in black no sentence stands twice."""
    kinds = {"index.html": tool.FRONT, HOW: tool.HOW}
    forms, texts = {}, {}
    for name, page_ in pages_of(made).items():
        blocks = tool.blocks(page_)
        kind = kinds.get(name.partition("/")[2], tool.FLIGHT)
        assert sum((Counter(re.findall(r"[^\W\d_]+", b.text)) for b in blocks), Counter()) >= words_of(page_), name
        for b in blocks:
            where = tool.place(kind, b)
            forms.setdefault(where, set())
            if "h2" not in b.within or kind == tool.FLIGHT:  # else it is the place's name
                forms[where].add(tool.form(b.text))
                texts.setdefault(where, set()).add(tool.clean(b.text))
    given, black = {}, Counter()
    for kind, *rest in read((made / "index.html").read_text(encoding="utf-8")):
        if kind == "#":
            [place] = rest
            given[place] = []
            continue
        given[place].append(re.sub(r"[\[\]]", "", rest[0]))
        if kind == "new":
            black.update(tool.form(sentence) for piece in re.split(r"\[.*?\]", rest[0]) if piece.strip()
                         for sentence in tool.sentences(piece.strip()))
    assert {where: len(own) for where, own in given.items()} == {where: len(own) for where, own in forms.items()}
    assert all(set(own) <= texts.get(where, set()) for where, own in given.items())
    assert len(black) > 100 and [s for s, n in black.items() if n > 1] == []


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
    assert capsys.readouterr().out == (f"76 states, 54 flight pages, every page through the upload check -> "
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
    pages = [tool.Page(tool.HOW, "S", "S", "01-s/how-it-works.html", how.replace("CC BY 4.0", "the odds")
                       .replace("https://creativecommons.org/licenses/by/4.0/", "#"))]
    monkeypatch.setattr(tool, "every_page", lambda model: (pages, []))
    code, out = run(tool, tmp_path)
    told = capsys.readouterr()
    assert code == 1 and (out / "01-s/how-it-works.html").exists()
    assert told.err == "01-s/how-it-works.html: missing the link to the weather's licence\n"
    assert told.out.startswith("1 states, 0 flight pages, NOT every page through the upload check")
