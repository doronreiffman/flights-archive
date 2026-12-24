"""The upload check run on the real site before every upload (docs/publishing.md; docs/site-redesign.md,
"Anti-goals", "Footer (every page)" and "Tests and checks")."""
import html
import inspect
import re
import subprocess
import sys
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path

import pytest

from model.report import ATTRIBUTION
from publisher_helpers import OFF
from test_blend import AP  # the design's airport: the total, the rows and the delays, each with a range
from test_timeline_views import (BOTH, FAIL, LOT, NEAR, NEW, NOV_LAST, PASS, STARTED, STATES, VOID, decided, every_page,
                                 how, how_facts, lo155, lo155_late, made_up, page_of, records_of)
from timeline import check, counting, display, record, views, words
from timeline.recipe import LIVE
from timeline.weather import Flag
from timeline.words import ESTIMATES, PLACEHOLDER, SOURCE_SHORT, UNOFFICIAL

SRC = Path(__file__).parent.parent / "src"
FOOTER = f"<footer><p>{SOURCE_SHORT} {UNOFFICIAL}</p><p>{ESTIMATES}</p></footer>"


def make(tmp_path, files):
    site = tmp_path / "site"
    for name, text in files.items():
        path = site / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return site


def run_cli(site):
    return subprocess.run([sys.executable, "-m", "timeline.check", str(site)], capture_output=True, text=True,
                          env={"PYTHONPATH": str(SRC)})


# --- banned phrases --------------------------------------------------------------------------------

@pytest.mark.parametrize("html", [
    "<p>Cancelled at 10:00</p>",
    "<p>cancelled <b>at</b> 10:00</p>",
    "<p>cancelled\n    at 10:00</p>",
    "<p>cancelled&nbsp;at 10:00</p>",
    "<p>took&#32;off</p>",
    "<td>Operated</td> <td>by</td>",
])
def test_a_banned_phrase_is_found_through_case_markup_line_breaks_and_entities(tmp_path, html):
    site = make(tmp_path, {"index.html": "<p>ok</p>", "day/2026-10-28.html": html})
    hits = check.scan(site)
    assert [h[0] for h in hits] == ["day/2026-10-28.html"]


@pytest.mark.parametrize("text, phrase", [("<p>20 Minutes late</p>", "minutes late"),
                                          ("<p>2 hours\n <b>late</b></p>", "hours late")])
def test_minutes_late_and_hours_late_are_banned(tmp_path, text, phrase):
    site = make(tmp_path, {"index.html": text})
    assert check.scan(site) == [("index.html", phrase)]


def test_text_in_attributes_is_scanned(tmp_path):
    site = make(tmp_path, {"index.html": '<span title="Cancelled at 10:00">x</span>'})
    assert check.scan(site) == [("index.html", "cancelled at")]


def test_a_comparison_and_an_arrow_in_a_script_cannot_hide_a_phrase(tmp_path):
    script = 'if (q.length < 2) return ""; return "Shows flights delayed by the board"; const run = (x) => x;'
    site = make(tmp_path, {"index.html": "<p>ok</p>", "search.js": script})
    assert check.scan(site) == [("search.js", "delayed by")]


def test_markup_inside_a_script_string_cannot_hide_a_phrase(tmp_path):
    site = make(tmp_path, {"index.html": "<p>ok</p>", "search.js": 'el.innerHTML = "Cancelled <b>at</b> " + t;'})
    assert check.scan(site) == [("search.js", "cancelled at")]


def test_scripts_and_styles_are_scanned_too(tmp_path):
    site = make(tmp_path, {"index.html": "<p>ok</p>", "search.js": "show('delayed by an hour')", "style.css": "p{}"})
    assert check.scan(site) == [("search.js", "delayed by")]


# --- the built-by placeholder ----------------------------------------------------------------------

@pytest.mark.parametrize("name, text", [
    ("index.html", f"<p>Built by {html.escape(PLACEHOLDER)}</p>"),
    ("day/x.html", f'<meta name="description" content="Built by {html.escape(PLACEHOLDER)}.">'),
    ("how-it-works.html", "<p>Built by [owner&#x27;s\n  wording]</p>"),
    ("search.js", f'const by = "{PLACEHOLDER}";'),
])
def test_the_built_by_placeholder_is_refused_anywhere(tmp_path, name, text):
    site = make(tmp_path, {"index.html": "<p>ok</p>", name: text})
    assert check.scan(site) == [(name, "built-by placeholder")]


def real_pages(tmp_path, monkeypatch, built_by):
    for module in (words, check):
        monkeypatch.setattr(module, "BUILT_BY", built_by)
    updated = datetime(2026, 11, 17, 7, 46)
    summary = display.Summary(figures=counting.Figures(total=AP.total, rows=tuple(AP.rows.items())), unknown=285,
                              unknown_gap=240, unknown_no_final=45, late_after=15, late_holds=0, late_unplaced=0,
                              late_before=0, first_record=date(2026, 10, 27))
    return make(tmp_path, {"index.html": views.layout("Flights", "<p>ok</p>", "", updated, front=True),
                           "how-it-works.html": views.how_it_works_page(summary, AP, ATTRIBUTION, [], record.TAG,
                                                                        record.COUNTING_START, updated)})


def test_pages_from_the_real_layout_trip_only_the_placeholder(tmp_path, monkeypatch):
    """The real footer meets the notices; until the owner writes the built-by line it holds the placeholder."""
    site = real_pages(tmp_path, monkeypatch, PLACEHOLDER)
    assert check.scan(site) == [("how-it-works.html", "built-by placeholder"), ("index.html", "built-by placeholder")]
    assert check.missing_notices(site) == []


def test_pages_from_the_real_layout_pass_once_the_built_by_line_is_written(tmp_path, monkeypatch):
    site = real_pages(tmp_path, monkeypatch, "Sam Example, who's learning. I'd like to hear from you")
    assert check.scan(site) == []
    assert check.missing_notices(site) == []


# --- we, our, us -----------------------------------------------------------------------------------

@pytest.mark.parametrize("name, text, word", [
    ("day/x.html", "<p>We list flights</p>", "we"),
    ("index.html", "<p>Our list</p>", "our"),
    ("index.html", "<p>Tell US</p>", "us"),
    ("index.html", "<p>first seen by <b>us</b></p>", "us"),
    ("how-it-works.html", "<p>I and we</p>", "we"),
    ("search.js", 'const MORE = " more: ask us";', "us"),
    ("search.js", 'if (a < b) x = "ask us"; const f = (y) => y;', "us"),
    ("style.css", "/* our colours */ p{}", "our"),
])
def test_we_our_and_us_are_found_as_whole_words_in_any_case_in_any_file(tmp_path, name, text, word):
    site = make(tmp_path, {"index.html": "<p>ok</p>", name: text})
    assert check.scan(site) == [(name, word)]


HEADLINE = "So far, 20 of 951 flights with a known outcome were listed as cancelled."
NOT_PRONOUNS = ("were", "hours", "status", "BUS", "AUSTRIAN AIRLINES", "at least 23 hours", HEADLINE, "Ourense", "WEST")


def test_words_that_only_contain_a_pronoun_pass(tmp_path):
    text = " ".join(NOT_PRONOUNS)
    site = make(tmp_path, {"index.html": f"<p>{text}</p>", "search.js": f'const t = "{text}";'})
    assert check.scan(site) == []


def test_the_whole_word_matcher_does_not_find_our_in_hours(tmp_path):
    site = make(tmp_path, {"index.html": "<p>24 hours</p>"})
    assert check.scan(site) == []


# --- I ---------------------------------------------------------------------------------------------

def test_i_is_refused_outside_how_it_works(tmp_path):
    site = make(tmp_path, {"index.html": "<p>I built this</p>", "day/x.html": "<p>I&#x27;m here</p>",
                           "how-it-works.html": "<p>I built a small program.</p>"})
    assert check.scan(site) == [("day/x.html", "I"), ("index.html", "I")]


def test_lower_case_i_and_i_inside_words_pass(tmp_path):
    site = make(tmp_path, {"index.html": "<p>i, Incomplete, AIR INDIA, LY 001 Is</p>"})
    assert check.scan(site) == []


def test_i_is_allowed_in_the_built_by_line(tmp_path, monkeypatch):
    built_by = "Sam Example.\n  I write code & I'm learning"  # escaped on the page, its line break collapsed
    monkeypatch.setattr(check, "BUILT_BY", built_by)
    line = f"<p>Built by {html.escape(built_by)}</p>"
    site = make(tmp_path, {"index.html": line, "day/x.html": line + "<p>I</p>"})
    assert check.scan(site) == [("day/x.html", "I")]


def test_an_empty_built_by_line_removes_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(check, "BUILT_BY", "")
    site = make(tmp_path, {"index.html": "<p>Is it</p>"})
    assert check.scan(site) == []


# --- data-collection words -------------------------------------------------------------------------

@pytest.mark.parametrize("text, word", [("board", "board"), ("Boards", "boards"), ("SNAPSHOT", "snapshot"),
                                        ("snapshots", "snapshots"), ("stored", "stored"), ("Observed", "observed"),
                                        ("receipt", "receipt"), ("receipts", "receipts")])
def test_data_collection_words_are_refused_outside_how_it_works(tmp_path, text, word):
    site = make(tmp_path, {"index.html": "<p>ok</p>", "day/x.html": f"<p>the {text}.</p>",
                           "how-it-works.html": f"<p>the {text}.</p>"})
    assert check.scan(site) == [("day/x.html", word)]


def test_words_that_only_contain_a_data_word_pass(tmp_path):
    site = make(tmp_path, {"index.html": "<p>boarding, keyboard, restored, unobserved, earliest record, records</p>"})
    assert check.scan(site) == []


def test_how_it_works_may_say_i_and_name_the_collection(tmp_path):
    page = f"<p>I built a program that checks the board and stored each snapshot.</p><p>{ATTRIBUTION}</p>"
    site = make(tmp_path, {"index.html": "<p>ok</p>", "how-it-works.html": page})
    assert check.scan(site) == []


def test_only_the_top_level_how_it_works_page_is_exempt(tmp_path):
    site = make(tmp_path, {"index.html": "<p>ok</p>", "day/how-it-works.html": "<p>I saw the board</p>"})
    assert check.scan(site) == [("day/how-it-works.html", "I"), ("day/how-it-works.html", "board")]


# --- the airport's data (Review Focus 1, ruling 19) ------------------------------------------------

DATA_PAGE = ('<h1><span class="d">US 1, from Our Town to Tel Aviv</span></h1>'
             '<p><span class="d">US-BANGLA AIRLINES</span> · <span class="d">BOARD AIR</span> '
             '<span lang="he" dir="rtl"><span class="d">I WE</span></span></p>'
             '<script type="application/json" id="flights-data">[{"p": ["board", "us"], "t": "WE 1, I"}]</script>')


def test_the_word_rules_skip_the_airports_data(tmp_path):
    site = make(tmp_path, {"index.html": DATA_PAGE})
    assert check.scan(site) == []


def test_the_same_names_outside_the_data_are_found(tmp_path):
    page = '<p class="d">US-BANGLA AIRLINES</p><span class="x">BOARD AIR</span><script>const t = "I WE";</script>'
    site = make(tmp_path, {"index.html": page})
    assert check.scan(site) == [("index.html", "us"), ("index.html", "we"), ("index.html", "I"),
                                ("index.html", "board")]


def test_the_phrase_rules_still_read_the_airports_data(tmp_path):
    page = ('<span class="d">TOOK OFF AIR</span>'
            '<script type="application/json" id="flights-data">[{"t": "LY 1, delayed by"}]</script>')
    site = make(tmp_path, {"index.html": page})
    assert check.scan(site) == [("index.html", "delayed by"), ("index.html", "took off")]


def test_the_word_rules_skip_the_title_and_the_phrase_rules_read_it(tmp_path):
    """A flight page's <title> is its page_title: the airport's data with a few fixed words."""
    site = make(tmp_path, {"index.html": "<title>WE 12, Tel Aviv to US</title><p>ok</p>",
                           "day/x.html": "<title>LY 1, delayed by WE</title><p>ok</p>"})
    assert check.scan(site) == [("day/x.html", "delayed by")]


def test_a_data_span_with_markup_inside_is_read(tmp_path):
    site = make(tmp_path, {"index.html": '<span class="d">US <b>1</b></span>'})
    assert check.scan(site) == [("index.html", "us")]


# --- the whole site --------------------------------------------------------------------------------

def test_a_clean_site_passes_and_the_cli_exits_zero(tmp_path):
    site = make(tmp_path, {"index.html": f"<p>{HEADLINE}</p>" + FOOTER,
                           "how-it-works.html": f"<p>I check the board.</p><p>{ATTRIBUTION}</p>" + FOOTER,
                           "style.css": "p{}"})
    assert check.scan(site) == []
    assert check.missing_notices(site) == []
    if LIVE.start is not None:  # the command holds a site to the live recipe
        site = make(tmp_path / "started", {"index.html": f"<p>{HEADLINE}</p>" + NEW_FOOTER,
                                           "how-it-works.html": NOT_DECIDED})
    done = run_cli(site)
    assert done.returncode == 0, done.stderr


def test_the_cli_names_file_and_phrase_and_exits_one(tmp_path):
    site = make(tmp_path, {"index.html": "<p>ok</p>" + FOOTER, "day/x.html": "<p>pause in our collection</p>" + FOOTER})
    done = run_cli(site)
    assert done.returncode == 1
    assert "day/x.html" in done.stderr and "pause in our collection" in done.stderr


@pytest.mark.parametrize("files", [{}, {"style.css": "p{}"}])
def test_a_site_with_no_pages_fails_rather_than_passing_empty(tmp_path, files):
    site = make(tmp_path, files)
    site.mkdir(exist_ok=True)
    with pytest.raises(check.NoPages):
        check.scan(site)
    with pytest.raises(check.NoPages):
        check.missing_notices(site)
    assert run_cli(site).returncode == 2
    assert run_cli(tmp_path / "missing").returncode == 2


def test_main_returns_zero_one_or_two_and_names_hits(tmp_path, capsys):
    clean = make(tmp_path / "a", {"index.html": "<p>ok</p>" + FOOTER})
    dirty = make(tmp_path / "b", {"index.html": "<p>delayed by 5 min</p>" + FOOTER})
    words = make(tmp_path / "c", {"index.html": "<p>We stored it</p>" + FOOTER})
    assert check.main([str(clean)], recipe=OFF) == 0
    assert check.main([str(dirty)], recipe=OFF) == 1 and "index.html: 'delayed by'" in capsys.readouterr().err
    assert check.main([str(words)], recipe=OFF) == 1
    assert capsys.readouterr().err.splitlines() == ["index.html: 'we'", "index.html: 'stored'"]
    assert check.main([str(tmp_path / "missing")]) == 2 and "no HTML pages" in capsys.readouterr().err


# --- notices ---------------------------------------------------------------------------------------

def test_a_page_without_the_source_or_the_unofficial_line_is_named(tmp_path):
    site = make(tmp_path, {"index.html": "<p>ok</p>" + FOOTER,
                           "day/a.html": f"<footer><p>{SOURCE_SHORT}</p><p>{ESTIMATES}</p></footer>",
                           "day/b.html": f"<footer><p>{UNOFFICIAL}</p><p>{ESTIMATES}</p></footer>",
                           "style.css": "p{}"})
    assert check.missing_notices(site) == [("day/a.html", "unofficial line"), ("day/b.html", "source line")]


def test_the_footers_second_line_is_required_on_every_page(tmp_path):
    bare = f"<footer><p>{SOURCE_SHORT} {UNOFFICIAL}</p></footer>"
    site = make(tmp_path, {"index.html": bare, "day/a.html": bare, "how-it-works.html": f"<p>{ATTRIBUTION}</p>" + bare,
                           "ok.html": FOOTER})
    assert check.missing_notices(site) == [("day/a.html", "estimates line"), ("how-it-works.html", "estimates line"),
                                           ("index.html", "estimates line")]


def test_the_full_attribution_is_required_on_how_it_works_only(tmp_path):
    site = make(tmp_path, {"index.html": "<p>ok</p>" + FOOTER, "day/a.html": FOOTER,
                           "how-it-works.html": "<p>How this works</p>" + FOOTER})
    assert check.missing_notices(site) == [("how-it-works.html", "full source line")]
    (site / "how-it-works.html").write_text(f"<p>{ATTRIBUTION}</p>" + FOOTER, encoding="utf-8")
    assert check.missing_notices(site) == []


def test_the_full_attribution_does_not_stand_in_for_the_footer_lines(tmp_path):
    site = make(tmp_path, {"how-it-works.html": f"<p>{ATTRIBUTION}</p>"})
    assert check.missing_notices(site) == [("how-it-works.html", "source line"),
                                           ("how-it-works.html", "unofficial line"),
                                           ("how-it-works.html", "estimates line")]


def test_a_page_with_the_old_footer_does_not_pass(tmp_path):
    old = "Unofficial; not affiliated with the Israel Airports Authority."
    site = make(tmp_path, {"index.html": f"<footer><p>{SOURCE_SHORT}</p><p>{old}</p><p>{ESTIMATES}</p></footer>"})
    assert check.missing_notices(site) == [("index.html", "unofficial line")]


def test_the_2026_10_30_unofficial_line_fails(tmp_path):
    old = ("Unofficial; not affiliated with or endorsed by the Israel Airports Authority, data.gov.il or the State "
           "of Israel.")
    site = make(tmp_path, {"index.html": f"<footer><p>{SOURCE_SHORT} {old}</p><p>{ESTIMATES}</p></footer>"})
    assert check.missing_notices(site) == [("index.html", "unofficial line")]


def test_the_notices_count_when_markup_or_a_line_break_splits_them(tmp_path):
    split = UNOFFICIAL.replace("approved by", "approved\n  <b>by</b>")
    source = SOURCE_SHORT.replace("published on", "published\n<a href='x'>on</a>")
    site = make(tmp_path, {"index.html": f"<p>{source}</p><p>{split}</p><p>{ESTIMATES}</p>"})
    assert check.missing_notices(site) == []


def test_the_cli_fails_on_a_missing_notice_and_names_it(tmp_path, capsys):
    site = make(tmp_path, {"index.html": f"<footer><p>{SOURCE_SHORT}</p><p>{ESTIMATES}</p></footer>"})
    assert check.main([str(site)]) == 1
    assert "index.html: missing the unofficial line" in capsys.readouterr().err


# --- odds words, percent signs, the worked-out line (docs/flight-lookup.md, "Tests and checks") ------------------

REFUSED_ODDS = ("odds", "probability", "likely", "unlikely", "risk", "forecast", "forecasts", "predict", "predicts",
                "prediction", "risks", "risky", "predicted", "probable", "forecasting")


def test_chance_and_chances_pass_on_a_travellers_page(tmp_path):
    site = make(tmp_path, {"index.html": "<p>Chance it's cancelled</p><p>The chances on this site</p>"})
    assert check.scan(site) == []


@pytest.mark.parametrize("word", REFUSED_ODDS)
def test_the_other_odds_words_are_still_refused(tmp_path, word):
    site = make(tmp_path, {"index.html": f"<p>A {word.upper()} here.</p>", "how-it-works.html": f"<p>A {word}.</p>"})
    assert check.scan(site) == [("index.html", word)]


def test_how_it_works_stays_exempt_from_the_odds_words(tmp_path):
    site = make(tmp_path, {"how-it-works.html": "<p>Odds, likely, a forecast, risk and a chance.</p>"})
    assert check.scan(site) == []


def test_words_that_only_contain_an_odds_word_pass(tmp_path):
    site = make(tmp_path, {"index.html": "<p>A brisk walk, Chancery Lane, a riskless day, predictable, oddsmaker?</p>"})
    assert check.scan(site) == []


def test_an_odds_word_inside_an_airlines_data_span_passes(tmp_path):
    site = make(tmp_path, {"index.html": '<p><span class="d">RISKY AIR</span></p>'})
    assert check.scan(site) == []


def test_a_percent_sign_passes(tmp_path):
    site = make(tmp_path, {"index.html": "<p>about 1.7%</p>", "day/x.html": "<p>2&#37;</p>",
                           "style.css": "p { width: 100%; }"})
    assert check.scan(site) == []


@pytest.mark.parametrize("headline", ["Chance it's cancelled", "Chance its next flight is cancelled",
                                      "Chance it's delayed an hour or more"])
def test_a_chance_on_a_flight_page_needs_the_worked_out_line(tmp_path, headline):
    site = make(tmp_path, {"flight/a.html": f"<p>{headline}: about 15%</p>" + FOOTER})
    assert check.missing_notices(site) == [("flight/a.html", "worked-out line")]


@pytest.mark.parametrize("line", ["Worked out from this flight's record.", "Worked out mostly from the airline."])
def test_a_flight_page_with_the_worked_out_line_passes(tmp_path, line):
    site = make(tmp_path, {"flight/a.html": f"<p>Chance it's cancelled: about 15%</p><p>{line}</p>" + FOOTER})
    assert check.missing_notices(site) == []


def test_a_later_days_chances_beside_one_line_pass(tmp_path):
    page = ("<p>Chance it's cancelled: about 15%</p><p>Worked out from this flight's record.</p>"
            "<p>Tomorrow: chance it's cancelled: under 1%</p>")
    site = make(tmp_path, {"flight/a.html": page + FOOTER})
    assert check.missing_notices(site) == []


def test_the_front_pages_column_head_needs_no_worked_out_line(tmp_path):
    site = make(tmp_path, {"index.html": "<th>Chance it's cancelled</th>" + FOOTER})
    assert check.missing_notices(site) == []


def test_a_flight_page_without_a_chance_needs_no_line(tmp_path):
    site = make(tmp_path, {"flight/a.html": "<p>Nothing to say yet.</p>" + FOOTER})
    assert check.missing_notices(site) == []


def test_the_partner_line_is_not_the_worked_out_line(tmp_path):
    partner = "LY 9255 is also sold as LO 155, so the numbers here are worked out from LOT's history."
    site = make(tmp_path, {"flight/a.html": f"<p>Chance it's cancelled: under 1%</p><p>{partner}</p>" + FOOTER})
    assert check.missing_notices(site) == [("flight/a.html", "worked-out line")]


@pytest.mark.parametrize("line", ["Worked a lot out.", "Worked out by hand."])
def test_only_a_worked_out_line_counts(tmp_path, line):
    site = make(tmp_path, {"flight/a.html": f"<p>Chance it's cancelled: about 15%</p><p>{line}</p>" + FOOTER})
    assert check.missing_notices(site) == [("flight/a.html", "worked-out line")]


def test_lines_near_a_banned_phrase_pass(tmp_path):
    site = make(tmp_path, {"index.html": "<p>CANCELLED</p><p>Cancelled with at least 21 hours' notice.</p>",
                           "day/x.html": "<p>LH 695 (LH 0691A: cancelled)</p><p>to Athens</p>"})
    assert check.scan(site) == []


def test_a_whole_odds_word_inside_an_airlines_data_span_passes(tmp_path):
    site = make(tmp_path, {"index.html": '<p><span class="d">RISK AIR</span> <span class="d">ODDS AIRLINES</span></p>'})
    assert check.scan(site) == []


# --- once the new version's test has a start (docs/forecast-model-words.md, "W-check") ----------------------------

NEW_FOOTER = FOOTER.replace(ESTIMATES, words.estimates(True))
CREDIT = f'<a href="{words.WEATHER_URL}">{words.WEATHER_CREDIT}</a>'
CREDITED = NEW_FOOTER.replace(SOURCE_SHORT, f"{SOURCE_SHORT} {CREDIT}")
TODAYS, NOT_DECIDED = how(), how(facts=how_facts())  # "How this works" before the start, and from it
DELAY_PASSED = how(facts=how_facts(made_up("delays", PASS)))
CANCELLED_CHANCE, DELAYED_CHANCE = "<p>Chance it's cancelled: 2%</p>", "<p>Chance it's delayed an hour or more: 5%</p>"
ONE_LINE = "<p>Worked out from this flight's history.</p>"
CANCELLATION_LINE = "<p><b>Cancellation:</b> Worked out from this flight's history.</p>"
DELAY_LINE = "<p><b>Delay:</b> Worked out mostly from LOT's arrivals.</p>"
NO_CANCELLATION_LINE = ("flight/a.html", '"Cancellation: Worked out from" line')
NO_DELAY_LINE = ("flight/a.html", '"Delay: Worked out from" line')
BAD_WEATHER = ("<p>Bad weather is expected at Ben Gurion around this flight's time. Its chance of a delay is higher "
               f"because of that. {CREDIT}</p>")


def found(tmp_path, explainer: str | None, page: str = "", name: str = "flight/a.html") -> tuple[list, list]:
    """What the check says of a site of this "How this works" (none when None) and one other page: the texts it
    refuses, and the lines it misses."""
    folder = tmp_path / str(len(list(tmp_path.iterdir())))
    site = make(folder, {name: page} | ({} if explainer is None else {"how-it-works.html": explainer}))
    return check.scan(site), check.missing_notices(site)


@pytest.mark.parametrize("explainer", [
    TODAYS, None, TODAYS.replace("</main>", f"<h2>News</h2><p>{words.THE_TEST}</p></main>"),
    TODAYS.replace("</main>", f"<h2>See “{words.THE_TEST}”</h2></main>")],
    ids=["today's page", "no such page", "a mention", "a heading that mentions it"])
def test_without_the_tests_own_heading_todays_rules_hold(tmp_path, explainer):
    """Today's site passes, the footer of after the start does not, and one line serves both chances."""
    chances_ = CANCELLED_CHANCE + DELAYED_CHANCE
    assert found(tmp_path, explainer, chances_ + ONE_LINE + FOOTER) == ([], [])
    assert found(tmp_path, explainer, chances_ + ONE_LINE + NEW_FOOTER) == ([], [("flight/a.html", "estimates line")])
    assert found(tmp_path, explainer, chances_ + FOOTER) == ([], [("flight/a.html", "worked-out line")])


@pytest.mark.parametrize("text, said", [
    ('<div class="chances" data-weather="no"></div>', "data-weather= (no half has passed)"),
    ('<div class="chances" data-weather="yes"></div>', "data-weather= (no half has passed)"),
    ("<p>Bad weather\n is <b>expected</b> in Athens</p>", "Bad weather is expected (no half has passed)"),
    ("<p><b>Cancellation:</b> Worked out from its history.</p>", "Cancellation: Worked out (no half has passed)"),
    ("<p><b>Delay:</b> Worked out mostly from its history.</p>", "Delay: Worked out (no half has passed)")])
def test_until_a_half_passes_nothing_new_goes_up(tmp_path, text, said):
    """Before the start, from the start, and with both halves failed; on any page, "How this works" too."""
    both_failed = how(facts=how_facts(made_up("delays", FAIL), made_up("cancellations", FAIL)))
    for explainer, footer in ((TODAYS, FOOTER), (NOT_DECIDED, CREDITED), (both_failed, CREDITED)):
        for name in ("flight/a.html", "index.html", "day/x.html"):
            assert found(tmp_path, explainer, text + footer, name)[0] == [(name, said)]
        itself = explainer.replace("</main>", f"{text}</main>")
        assert found(tmp_path, itself, footer)[0] == [("how-it-works.html", said)]
    # once one has, none of them is refused
    assert found(tmp_path, DELAY_PASSED, text + CREDITED)[0] == []


def test_words_near_the_new_ones_pass_before_them(tmp_path):
    page = "<p>if bad weather is expected</p><p>Cancellation: worked out</p><p>The delay: Worked out</p>"
    assert found(tmp_path, TODAYS, page + FOOTER) == found(tmp_path, NOT_DECIDED, page + NEW_FOOTER) == ([], [])


def test_from_the_start_every_page_needs_the_new_footer(tmp_path):
    """The start is read before any page is, those that come before "How this works" in order too."""
    for name in ("cancellations.html", "flight/a.html", "index.html"):
        assert found(tmp_path, NOT_DECIDED, "<p>ok</p>" + NEW_FOOTER, name) == ([], [])
        assert found(tmp_path, NOT_DECIDED, "<p>ok</p>" + FOOTER, name) == ([], [(name, "estimates line")])
    old = NOT_DECIDED.replace(words.estimates(True), ESTIMATES)
    assert found(tmp_path, old, NEW_FOOTER) == ([], [("how-it-works.html", "estimates line")])


def test_the_start_is_read_through_the_headings_own_markup(tmp_path):
    marked = NOT_DECIDED.replace(f"<h2>{words.THE_TEST}</h2>", f'<h2 id="test">\n{words.THE_TEST}\n</h2>')
    assert marked != NOT_DECIDED
    assert found(tmp_path, marked, NEW_FOOTER) == ([], [])


# --- a line for each chance ---

@pytest.mark.parametrize("verdicts", [
    (), (made_up("delays", FAIL),), (made_up("cancellations", FAIL),),
    (made_up("delays", FAIL), made_up("cancellations", FAIL))], ids=["none", "delays", "cancellations", "both"])
def test_until_a_half_passes_one_line_is_enough_and_a_lead_word_is_refused(tmp_path, verdicts):
    explainer, chances_ = how(facts=how_facts(*verdicts)), CANCELLED_CHANCE + DELAYED_CHANCE
    assert found(tmp_path, explainer, chances_ + ONE_LINE + NEW_FOOTER) == ([], [])
    assert found(tmp_path, explainer, chances_ + NEW_FOOTER) == ([], [("flight/a.html", "worked-out line")])
    assert found(tmp_path, explainer, chances_ + CANCELLATION_LINE + DELAY_LINE + NEW_FOOTER) == (
        [("flight/a.html", "Cancellation: Worked out (no half has passed)"),
         ("flight/a.html", "Delay: Worked out (no half has passed)")], [])


def test_only_a_verdicts_own_line_is_a_pass(tmp_path):
    """The other sentences that tell of a pass, and one that says so of no half."""
    said = ("<p>Both chances come from the new version, which passed its test.</p><p>If the new version passed, this "
            "page would say so.</p><p>Delays: the new version did not pass, on 27 March 2027.</p>")
    explainer = NOT_DECIDED.replace("</main>", f"{said}</main>")
    assert found(tmp_path, explainer, CANCELLED_CHANCE + DELAYED_CHANCE + ONE_LINE + NEW_FOOTER) == ([], [])


@pytest.mark.parametrize("verdicts", [
    (made_up("delays", PASS),), (made_up("cancellations", PASS),),
    (made_up("delays", FAIL), made_up("cancellations", NEAR)),
    (made_up("delays", PASS), made_up("cancellations", PASS))],
    ids=["the delay", "the cancellation", "the cancellation, the delay failed", "both"])
def test_once_a_half_has_passed_each_chance_needs_its_own_line(tmp_path, verdicts):
    explainer, both = how(facts=how_facts(*verdicts)), CANCELLED_CHANCE + DELAYED_CHANCE

    def missed(page: str) -> list:
        refused, missing = found(tmp_path, explainer, page + NEW_FOOTER)
        assert refused == []
        return missing
    assert missed(both + CANCELLATION_LINE + DELAY_LINE) == []
    assert missed(both + CANCELLATION_LINE) == [NO_DELAY_LINE] and missed(both + DELAY_LINE) == [NO_CANCELLATION_LINE]
    assert missed(both) == missed(both + ONE_LINE) == [NO_CANCELLATION_LINE, NO_DELAY_LINE]
    # a line with no chance of its kind, as beside days already late, and a page that shows no chance
    assert missed(CANCELLED_CHANCE + CANCELLATION_LINE + DELAY_LINE) == []
    assert missed(CANCELLED_CHANCE + CANCELLATION_LINE) == missed(DELAYED_CHANCE + DELAY_LINE) == missed("") == []


def test_the_chances_are_read_in_any_case_and_the_lines_with_their_capitals(tmp_path):
    def missed(page: str, name: str = "flight/a.html") -> list:
        return found(tmp_path, DELAY_PASSED, page + NEW_FOOTER, name)[1]
    for headline in ("CHANCE IT'S DELAYED", "tomorrow: chance it&#x27;s <b>delayed</b>",
                     "Chance its next flight is delayed"):
        assert missed(f"<p>{headline}</p>") == [NO_DELAY_LINE], headline
    assert missed("<p>Chance its next flight is cancelled</p>") == [NO_CANCELLATION_LINE]
    for line in ("delay: worked out from", "Delay: worked out from", "Delay: Worked out by hand",
                 "Delay Worked out from", "Its chance of a delay: Worked out from"):
        assert missed(f"{DELAYED_CHANCE}<p>{line} its history.</p>") == [NO_DELAY_LINE], line
    # the front page's table heads owe no line
    assert missed(f"<th>Chance it's cancelled</th>{DELAYED_CHANCE}", "index.html") == []


# --- the line that a reader sees ---

def lo155_page(passed=(), fs=None, started: bool = True) -> str:
    """The real page of LO 155, with days ahead unless `fs` says, when these halves have passed."""
    fs = lo155() if fs is None else fs
    return page_of(*fs, updated=NOV_LAST, records=records_of(fs, NOV_LAST, LO=LOT), recipe=NEW, started=started,
                   change=decided(passed))


def without(page: str, *leads: str, hidden: bool = False) -> str:
    """The page with its shown (or its hidden) "Worked out from" lines of these lead words taken out, one each; "" is
    the one line of before a pass."""
    for lead in leads:
        start = f"<b>{lead}</b> Worked out" if lead else "Worked out"
        page, cut = re.subn(rf'<p class="worked[^>"]*"{" hidden" if hidden else ""}>{start}.*?</p>\n', "", page)
        assert cut == 1, lead
    return page


@pytest.mark.parametrize("passed", [("delays",), ("cancellations",), BOTH],
                         ids=["the delay", "the cancellation", "both"])
def test_a_hidden_line_does_not_stand_in_for_the_one_a_reader_sees(tmp_path, passed):
    """A page with a day ahead also carries the lines for once every day has passed, hidden. They are no lines yet."""
    explainer, page = how(facts=how_facts(*(made_up(half, PASS) for half in passed))), lo155_page(passed)
    cancellation, delay = ("flight/a.html", 'visible "Cancellation: Worked out from" line'), (
        "flight/a.html", 'visible "Delay: Worked out from" line')
    assert found(tmp_path, explainer, page) == ([], [])
    assert found(tmp_path, explainer, without(page, "Cancellation:")) == ([], [cancellation])
    assert found(tmp_path, explainer, without(page, "Delay:")) == ([], [delay])
    none = without(page, "Cancellation:", "Delay:")
    assert found(tmp_path, explainer, none) == ([], [cancellation, delay])
    # gone in both forms, a line is named once
    assert found(tmp_path, explainer, without(none, "Cancellation:", "Delay:", hidden=True)) == (
        [], [NO_CANCELLATION_LINE, NO_DELAY_LINE])


@pytest.mark.parametrize("explainer, started", [(TODAYS, False), (NOT_DECIDED, True)], ids=["today", "from the start"])
def test_nor_does_it_before_a_pass(tmp_path, explainer, started):
    page = lo155_page(started=started)
    assert found(tmp_path, explainer, page) == ([], [])
    assert found(tmp_path, explainer, without(page, "")) == ([], [("flight/a.html", "visible worked-out line")])


def test_with_no_flight_ahead_the_lines_are_the_ones_shown(tmp_path):
    fs = lo155(ahead=())
    page, todays = lo155_page(BOTH, fs), lo155_page(fs=fs, started=False)
    assert " hidden" not in page + todays
    assert found(tmp_path, DELAY_PASSED, page) == found(tmp_path, TODAYS, todays) == ([], [])
    assert found(tmp_path, DELAY_PASSED, without(page, "Delay:")) == ([], [NO_DELAY_LINE])
    assert found(tmp_path, TODAYS, without(todays, "")) == ([], [("flight/a.html", "worked-out line")])


def test_a_page_whose_only_day_ahead_is_late_already_needs_no_delay_line_shown(tmp_path):
    """It shows the cancellation chance alone. The delay's, of once the day has passed, is hidden with its line."""
    page = lo155_page(BOTH, [f for f in lo155_late(17) if f["flight_id"] not in ("lo1118", "lo1119")])
    assert page.count('<section class="day"') - page.count('<div class="chances"') > 1 == page.count("data-sched=")
    assert page.count("<b>Delay:</b>") == page.count('none-ahead" hidden><b>Delay:</b>') == 1
    assert found(tmp_path, DELAY_PASSED, page) == ([], [])
    assert found(tmp_path, DELAY_PASSED, without(page, "Cancellation:")) == (
        [], [("flight/a.html", 'visible "Cancellation: Worked out from" line')])


class Reader(HTMLParser):
    """The text a page shows without scripts, by its elements, however they are nested; and what is hidden."""
    def __init__(self, page: str):
        super().__init__()
        self.open, self.shown, self.kinds = [], [], set()  # each open element's tag, and whether it is hidden
        self.feed(page)
        assert self.open == []

    def handle_starttag(self, tag, attrs):
        inside, own = any(hidden for _, hidden in self.open), "hidden" in dict(attrs)
        if own:
            assert not inside, f"hidden inside hidden: {tag} {attrs}"
            self.kinds.add((tag, dict(attrs).get("class")))
        self.shown.append(" ")
        if tag not in VOID:
            self.open.append((tag, own))

    def handle_endtag(self, tag):
        assert self.open.pop()[0] == tag
        self.shown.append(" ")

    def handle_data(self, data):
        if not any(hidden for _, hidden in self.open):
            self.shown.append(data)


def test_what_the_check_takes_for_shown_is_what_a_parser_finds(tmp_path):
    """On every flight page the views tests build and on those with a line for each chance: no hidden element ends early
    or takes a shown one with it. A new kind of hidden element is to be looked at here."""
    pages = [page for page in every_page().values() if '<div id="now">' in page]
    pages += [lo155_page(passed, fs) for passed in ((), ("delays",), BOTH)
              for fs in (lo155(), lo155_late(17), lo155_late(17, 18, 19), lo155(ahead=()))]
    kinds = set()
    for page in pages:
        reader = Reader(page)
        kinds |= reader.kinds
        assert check.shown_text(page).split() == "".join(reader.shown).split()
    assert len(pages) > 25 and kinds == {
        ("div", "pair"), ("div", "none-ahead"), ("p", "worked none-ahead"), ("p", "worked upper none-ahead"),
        ("p", "passed"), ("p", None), ("p", "more")}


def test_only_the_hidden_attribute_hides(tmp_path):
    for tag in ('<p class="hidden">', '<p class="a hidden">', '<p aria-hidden="true">', '<p data-hidden>'):
        assert check.shown_text(f"{tag}seen</p>").split() == ["seen"], tag
    for tag in ("<p hidden>", '<p hidden class="a">', '<p class="a"\n hidden>'):
        assert check.shown_text(f"<i>{tag}un<b>seen</b></p></i><p>seen</p>").split() == ["seen"], tag


# --- the weather's credit and its line ---

@pytest.mark.parametrize("flag", ["yes", "no"])
def test_a_page_whose_chance_used_the_weather_needs_the_credit(tmp_path, flag):
    """The words and the link, whether or not the page mentions the weather."""
    page = f'<div class="chances" data-weather="{flag}"></div>'
    missing = [("flight/a.html", "weather credit (0 of 1)")]
    assert found(tmp_path, DELAY_PASSED, page + CREDITED) == ([], [])
    assert found(tmp_path, DELAY_PASSED, page + NEW_FOOTER) == ([], missing)
    for half in (words.WEATHER_CREDIT, CREDIT.replace(words.WEATHER_URL, "https://example.com/")):
        assert found(tmp_path, DELAY_PASSED, page + CREDITED.replace(CREDIT, half)) == ([], missing)
    assert found(tmp_path, DELAY_PASSED, page + CREDITED.replace(words.WEATHER_CREDIT, "Weather data")) == ([], missing)


def test_each_bad_weather_line_needs_a_credit_beside_the_footers(tmp_path):
    marked = '<div class="chances" data-weather="yes">'
    bare = BAD_WEATHER.replace(f" {CREDIT}", "")
    assert bare != BAD_WEATHER
    for lines, page, given in ((1, bare, 1), (2, BAD_WEATHER + bare, 2)):
        assert found(tmp_path, DELAY_PASSED, marked + BAD_WEATHER * lines + CREDITED) == ([], [])
        assert found(tmp_path, DELAY_PASSED, marked + page + CREDITED) == (
            [], [("flight/a.html", f"weather credit ({given} of {lines + 1})")])
        assert found(tmp_path, DELAY_PASSED, marked + BAD_WEATHER * lines + NEW_FOOTER) == (
            [], [("flight/a.html", f"weather credit ({lines} of {lines + 1})")])


def test_a_bad_weather_line_needs_its_mark_and_its_second_sentence(tmp_path):
    marked = '<div class="chances" data-weather="yes">'
    no_mark = [("flight/a.html", 'data-weather="yes" that goes with "Bad weather is expected"')]
    assert found(tmp_path, DELAY_PASSED, BAD_WEATHER + CREDITED) == ([], no_mark)
    assert found(tmp_path, DELAY_PASSED, marked.replace("yes", "no") + BAD_WEATHER + CREDITED) == ([], no_mark)
    alone = BAD_WEATHER.replace("higher because of that", "higher")
    assert found(tmp_path, DELAY_PASSED, marked + alone + CREDITED) == (
        [], [("flight/a.html", '"higher because of that" that goes with "Bad weather is expected"')])


def test_bad_weather_is_read_with_its_capital(tmp_path):
    """"How this works" says "if bad weather is expected" and "whether bad weather is expected"."""
    assert "bad weather is expected" in check.plain(check.strip_tags(DELAY_PASSED))
    assert found(tmp_path, DELAY_PASSED, "<p>if bad weather is expected</p>" + NEW_FOOTER) == ([], [])


@pytest.mark.parametrize("over", [False, True], ids=["the fetch runs", "the fetch is over"])
def test_how_this_works_needs_the_credit_the_licence_and_the_line_on_the_change(tmp_path, over):
    verdicts = [made_up(half, FAIL, kept=False) for half in ("delays", "cancellations")] if over else []
    page = how(facts=how_facts(*verdicts))
    said = "This site changed the data" if over else "This site changes the data"
    assert page.count(said) == 1 and found(tmp_path, page, NEW_FOOTER) == ([], [])
    for text, which in (("Weather data by Open-Meteo.com", "weather credit (0 of 1)"),
                        ('href="https://open-meteo.com/"', "weather credit (0 of 1)"),
                        ('href="https://creativecommons.org/licenses/by/4.0/"', "link to the weather's licence"),
                        (said, '"This site changes the data" line')):
        assert found(tmp_path, page.replace(text, ""), NEW_FOOTER) == ([], [("how-it-works.html", which)]), text
    # no other page owes them
    assert found(tmp_path, page, "<p>ok</p>" + NEW_FOOTER, "index.html") == ([], [])


def test_the_word_rules_stand_after_a_pass(tmp_path):
    """W-check-6: "forecast" is refused on a traveller's page as before, and so is the rest."""
    page = "<p>The forecast: Cancelled at 10:00, observed by us</p>" + NEW_FOOTER
    assert found(tmp_path, DELAY_PASSED, page) == (
        [("flight/a.html", word) for word in ("cancelled at", "us", "observed", "forecast")], [])


# --- the pages themselves ---

def test_the_73_pages_pass(tmp_path):
    """"How this works" in every state of the test (tests/test_timeline_views.py), each as a site of its own."""
    assert len(STATES) == 73
    for name, verdicts in STATES.items():
        page = how(facts=how_facts(*verdicts))
        assert found(tmp_path, page, NEW_FOOTER) == ([], []), name


def test_a_flight_page_of_every_state_passes(tmp_path):
    """The real page of a flight with three days ahead: bad weather on two of them, or not known; one day already late,
    or all three; none ahead. Its lines and its credits are the ones its own "How this works" calls for. A flight page
    changes only with which halves passed and whether the weather was kept, so one state of each is enough."""
    flags = {"lo1117": Flag("yes", ("TLV", "WAW")), "lo1118": Flag("yes", ("WAW",)), "lo1119": Flag("no", ())}
    states = {(tuple(sorted(v.half for v in verdicts if v.passed)),
               any(v.passed and v.weather_kept for v in verdicts)): verdicts for verdicts in STATES.values()}
    assert len(states) == 7  # no pass; and with the weather and without it, either half's and both
    for n, ((passed, used), verdicts) in enumerate(states.items()):
        pages = [page_of(*fs, updated=NOV_LAST, records=records_of(fs, NOV_LAST, LO=LOT), recipe=NEW, started=True,
                         change=decided(passed, kept=used, flags=given))
                 for fs in (lo155(), lo155_late(17), lo155_late(17, 18, 19), lo155(ahead=())) for given in (flags, {})]
        assert pages[0].count("Bad weather is expected") == 2 * used and pages[0].count(CREDIT) == 3 * used
        site = make(tmp_path / str(n), {f"flight/{i}.html": page for i, page in enumerate(pages)} | {
            "how-it-works.html": how(facts=how_facts(*verdicts))})
        assert check.scan(site) == [] and check.missing_notices(site) == [], (passed, used)


def test_the_cli_names_the_page_and_the_line(tmp_path, capsys):
    page = f'<div data-weather="no">{CANCELLED_CHANCE}{DELAYED_CHANCE}</div>{CANCELLATION_LINE}{NEW_FOOTER}'
    site = make(tmp_path, {"flight/a.html": page, "how-it-works.html": DELAY_PASSED})
    assert check.main([str(site)], recipe=STARTED) == 1
    assert capsys.readouterr().err.splitlines() == [
        'flight/a.html: missing the "Delay: Worked out from" line',
        "flight/a.html: missing the weather credit (0 of 1)"]
    (site / "how-it-works.html").write_text(TODAYS, encoding="utf-8")
    assert check.main([str(site)]) == 1
    assert "flight/a.html: 'Cancellation: Worked out (no half has passed)'" in capsys.readouterr().err


# --- a site of another stage of the test ---------------------------------------------------------------------------

NO_START = "the built site shows no start of the new version's test, though the recipe has one"
A_START = "the built site shows a start of the new version's test, though the recipe has none"
NO_PASS = "the built site shows no pass of the new version, though a half has passed"
A_PASS = "the built site shows a pass of the new version, though no half has passed"


@pytest.mark.parametrize("explainer, footer, recipe, other, wrong", [
    (TODAYS, FOOTER, OFF, STARTED, NO_START), (TODAYS, FOOTER, NEW, STARTED, NO_START),
    (NOT_DECIDED, NEW_FOOTER, STARTED, OFF, A_START), (DELAY_PASSED, NEW_FOOTER, STARTED, NEW, A_START)],
    ids=["today's", "a rehearsal's", "from the start", "after a pass"])
def test_the_command_refuses_a_whole_site_of_another_start_than_the_recipes(tmp_path, capsys, explainer, footer, recipe,
                                                                            other, wrong):
    """The site has no fault of its own, and by its own recipe it goes up. The command knows of no verdict, so it takes
    the pages' word on a pass."""
    site = make(tmp_path, {"index.html": "<p>ok</p>" + footer, "how-it-works.html": explainer})
    assert check.main([str(site)], recipe=recipe) == 0 and capsys.readouterr().err == ""
    assert check.main([str(site)], recipe=other) == 1
    assert capsys.readouterr().err.splitlines() == [f"{wrong}: build it again"]


def test_the_command_goes_by_the_live_recipe():
    assert inspect.signature(check.main).parameters["recipe"].default is LIVE


def test_every_two_stages_are_told_apart_and_nothing_else_is_said(tmp_path):
    """Each half's pass, with the other undecided, failed or passed too: the words are the same for all, with no figure
    and no half named."""
    passes = [(made_up(half, PASS), *beside) for half, other in (BOTH, BOTH[::-1])
              for beside in ((), (made_up(other, FAIL),), (made_up(other, PASS),))]
    before = [(), *((made_up(half, FAIL),) for half in BOTH), tuple(made_up(half, FAIL) for half in BOTH)]
    nights = [(OFF, (), "no start"), (NEW, (), "no start"), *((STARTED, verdicts, "a start") for verdicts in before),
              *((STARTED, verdicts, "a pass") for verdicts in passes)]
    wrong = {("no start", "a start"): NO_START, ("no start", "a pass"): NO_START, ("a start", "no start"): A_START,
             ("a pass", "no start"): A_START, ("a start", "a pass"): NO_PASS, ("a pass", "a start"): A_PASS}
    for n, (made_by, shown, stage) in enumerate(nights):
        site = make(tmp_path / str(n), {"how-it-works.html": how(facts=how_facts(*shown) if made_by.start else None)})
        for recipe, known, tonights in nights:
            said = check.wrong_stage(site, recipe, {v.half: v for v in known})
            assert said == wrong.get((stage, tonights)), (shown, known)
    for said in wrong.values():
        assert not re.search(r"\d|delay|cancel", said, re.I)
