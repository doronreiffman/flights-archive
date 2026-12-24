"""Check a built site before upload (docs/site-redesign.md, "Anti-goals" and "Footer (every page)"): no wording
that claims more than the airport's list showed, no voice of an institution, no data-collection words outside
how-it-works.html, not the built-by placeholder, and the source line, the unofficial line (docs/terms.md, clauses
6 and 8) and the estimates line on every page, with the full attribution on how-it-works.html; and, once the test of
the new version of the chances has a start, what its pages must hold and may not say yet.

    PYTHONPATH=src .venv/bin/python -m timeline.check site

Runs before every upload (scripts/publish.sh). Phrases (BANNED, the placeholder) are looked for in each file as
written (attributes, a script's `<` comparisons) and with tags stripped (markup inside a page or a script string),
a phrase in either counting; entities are unescaped and whitespace collapsed in both, so an entity or a line break
cannot hide one either. Words ("we", "our", "us"; "I"; "board" and the like) are matched whole, in the page's text
with tags stripped, after the airport's data and the page titles that carry it are blanked out (DATA): an airline
named "US-BANGLA AIRLINES" must not stop an upload. Attributes hold the airport's codes in addresses and anchors,
so they are not read for words; a script or a style sheet has no attributes and is also read as written. A page
built before a footer change lacks the current wording and fails.

Rules for chances (docs/flight-lookup.md, "Tests and checks"): "chance" and "chances" and a percent sign are
allowed; every other odds word (odds, probability, likely, risk, forecast, predict and their forms) is refused
outside how-it-works.html, after the airport's data (DATA) is skipped; and a page under flight/ whose text holds a
chance headline ("Chance it's cancelled", "Chance its next flight is delayed an hour or more" and the like, CHANCE)
must hold a "Worked out from" line: one serves both chances until a half of the forecast model passes its test, and
from then on each kind of chance needs its own, "Cancellation: Worked out from" or "Delay: Worked out from". A page
with a day ahead also holds, hidden, the chances and the lines for once every day has passed (fromhere.js). So this is
asked twice, of the whole page and of what it shows without scripts: a hidden line does not stand in for a shown one.

Rules for the forecast model's pages (docs/forecast-model-words.md, "W-check"). How far its test has come is read from
how-it-works.html, before any page is checked: the test has a start when that page has the section "The test of the new
version", and a half has passed when a verdict there says "the new version passed".
- Without a start, or without that page, every page needs the estimates line of before the test. With one, every page
  needs the new one, and how-it-works.html the weather's credit, the link to its licence and "This site changes the
  data" ("changed", once the weather is fetched no more).
- Until a half has passed, no page may hold a lead word before its line, "Cancellation: Worked out" or "Delay: Worked
  out", or the weather, data-weather= or "Bad weather is expected".
- The build marks each day whose chances used the weather, data-weather="yes" or "no". A page with a mark needs the
  credit, its words and its link, and once more for each "Bad weather is expected" on it. That line needs a mark of
  "yes" and "higher because of that" on its page.

These rules take the site's own word for its stage, so a whole site of another stage would pass them. This command
therefore also refuses a site that shows a start when the live recipe (timeline.recipe) has none, or none when it has
one; it cannot know the verdicts, so it says nothing of a pass. The nightly publish, which knows them, asks both
(`wrong_stage`). Neither compares the start's date, and a pass is not told by half: a site that shows one half's goes
through on a night that knows only the other's.

Exit 0 clean, 1 on a hit, a missing line or a site of another stage, 2 when there are no pages to check.
"""
import html
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from model.report import ATTRIBUTION
from timeline.recipe import LIVE, Recipe
from timeline.trial import Verdict
from timeline.words import (BUILT_BY, LEAD_WORDS, LICENCE_URL, PLACEHOLDER, SOURCE_SHORT, THE_TEST, UNOFFICIAL,
                            WEATHER_CREDIT, WEATHER_URL, estimates)

BANNED = ("cancelled at", "canceled at", "delayed by", "operated by", "took off", "minutes late", "hours late",
          "pause in our collection")
# The text types scripts/publish.sh uploads. It also sends the four fonts (.woff2) and their licence (.txt), which are
# not read here: tests pin them (tests/test_timeline_style.py, tests/test_timeline_build.py).
SCANNED = {".html", ".css", ".js"}
EXPLAINER = "how-it-works.html"  # the one page that may say "I" and name how the data is collected
NOTICES = {"source line": SOURCE_SHORT, "unofficial line": UNOFFICIAL}  # every page, and the estimates line of its time
EXPLAINER_NOTICES = {"full source line": ATTRIBUTION}  # on EXPLAINER only

PRONOUNS = re.compile(r"\b(?:we|our|us)\b", re.I)  # every file
I_WORD = re.compile(r"\bI\b")  # pages other than EXPLAINER, outside the built-by line
# pages other than EXPLAINER, the built-by line included
COLLECTION = re.compile(r"\b(?:board|boards|snapshot|snapshots|stored|observed|receipt|receipts)\b", re.I)
# pages other than EXPLAINER, after the DATA mask; "chance" and "chances" are allowed (docs/flight-lookup.md, "Tests
# and checks")
ODDS_WORDS = re.compile(r"\b(?:odds|probability|probable|likely|unlikely|risks?|risky"
                        r"|forecasts?|forecasting|predicts?|predicted|prediction)\b", re.I)
# a flight page's chance headline, read on flatten(strip_tags(page)), and its kind: it needs a "Worked out from" line
CHANCE = re.compile(r"\bchance (?:it's|its next flight is) (cancelled|delayed)\b")
# the line's own start, case kept: the partner line's "...worked out from LOT's history." must not count
WORKED_OUT = re.compile(r"\bWorked out (?:mostly )?from\b")
FLIGHT_DIR = "flight/"
# an element with the attribute `hidden`, to its closing tag. It would end early at an element of the same tag inside
# it, as the front page's search box has; a flight page has none (tests/test_timeline_check.py reads them all)
HIDDEN = re.compile(r"<(\w+)\b[^>]*\shidden(?=[\s>])[^>]*>.*?</\1>", re.S)

# The forecast model's pages. Its test's section, by the heading alone: a page that mentions the section has no start.
TEST_HEADING = re.compile(rf"<h2(?: [^>]*)?> ?{THE_TEST} ?</h2>")
# a verdict's own line, not "the new version, which passed its test"
PASSED = re.compile(r"\b(?:Delays|Cancellations): the new version passed\b")
LEADS = {"cancelled": LEAD_WORDS["cancellations"], "delayed": LEAD_WORDS["delays"]}  # by CHANCE's kind
MARK, MARK_YES = "data-weather=", 'data-weather="yes"'  # what a day's chances used; an attribute, so read as written
BAD_WEATHER = "Bad weather is expected"  # with its capital: EXPLAINER says "if bad weather is expected"
RAISED = "higher because of that"
CREDIT, CREDIT_LINK = WEATHER_CREDIT.removesuffix("."), f'href="{WEATHER_URL}"'  # inside a sentence it has no full stop
LICENCE_LINK = f'href="{LICENCE_URL}"'
CHANGES = ("This site changes the data", "This site changed the data")  # while the weather is fetched, and after

# The airport's data, which the word rules skip: views.d()'s spans (escaped, so no "<" inside), the front page's
# search data (every "<" escaped) and each page's <title> (escaped; a flight page's title is the airline code, number
# and city with a few fixed words). A span with markup inside, or any other element, is read like the site's text.
DATA = re.compile(r'<span class="d">[^<]*</span>'
                  r'|<script type="application/json" id="flights-data">[^<]*</script>'
                  r'|<title>[^<]*</title>')


class NoPages(Exception):
    """The folder has no HTML pages, so a clean scan would prove nothing."""


def plain(text: str) -> str:
    """Text with entities unescaped and whitespace collapsed; case kept, for the "I" rule."""
    return re.sub(r"\s+", " ", html.unescape(text))


def flatten(text: str) -> str:
    return plain(text).lower()


def strip_tags(text: str) -> str:
    return re.sub(r"<[^>]*>", " ", text)


def shown_text(page: str) -> str:
    """A flight page's text as it shows without scripts, plain."""
    return plain(strip_tags(HIDDEN.sub(" ", page)))


def _without_built_by(text: str) -> str:
    """The text with every copy of the built-by line's wording taken out ("I" is allowed there). The page escapes
    the wording and the text being read is unescaped, so only its whitespace is collapsed here."""
    built_by = re.sub(r"\s+", " ", BUILT_BY).strip()
    return text.replace(built_by, " ") if built_by else text


def _found(pattern: re.Pattern, texts: list[str]) -> list[str]:
    return sorted({m.group(0).lower() for text in texts for m in pattern.finditer(text)})


def _word_hits(name: str, raw: str) -> list[str]:
    masked = DATA.sub(" ", raw)
    text = plain(strip_tags(masked))
    texts = [text] if name.endswith(".html") else [text, plain(masked)]
    hits = _found(PRONOUNS, texts)
    if name.endswith(".html") and name != EXPLAINER:
        hits += ["I"] if I_WORD.search(_without_built_by(text)) else []
        hits += _found(COLLECTION, texts)
        hits += _found(ODDS_WORDS, texts)
    return hits


class Stage(NamedTuple):
    """How far the forecast model's test has come."""
    started: bool
    passed: bool  # at least one half


def _stage(site: Path) -> Stage:
    """The site's stage as its EXPLAINER tells it; without that page, no start."""
    page = Path(site) / EXPLAINER
    raw = page.read_text(encoding="utf-8") if page.is_file() else ""
    started = TEST_HEADING.search(plain(raw)) is not None
    return Stage(started, started and PASSED.search(plain(strip_tags(raw))) is not None)


def wrong_stage(site: Path, recipe: Recipe, verdicts: Mapping[str, Verdict] | None = None) -> str | None:
    """What is wrong when the site shows another stage than the one it should be at; None when nothing is. There is a
    start when the `recipe` has one, and a half has passed when one of `verdicts`, all that stand, is a pass; without
    them nothing is said of a pass. A failed night sends these words out of AWS, so they hold no figure and name no
    half."""
    shown, started = _stage(site), recipe.start is not None
    if shown.started != started:
        return ("the built site shows no start of the new version's test, though the recipe has one" if started else
                "the built site shows a start of the new version's test, though the recipe has none")
    if verdicts is None:
        return None
    passed = any(verdict.passed for verdict in verdicts.values())
    if shown.passed != passed:
        return ("the built site shows no pass of the new version, though a half has passed" if passed else
                "the built site shows a pass of the new version, though no half has passed")
    return None


def _too_early(raw: str, stage: Stage) -> list[str]:
    """What a page holds that none may before a half has passed: the weather, and a chance's own line."""
    if stage.passed:
        return []
    text = plain(strip_tags(raw))
    early = [MARK] if MARK in raw else []
    early += [what for what in (BAD_WEATHER, *(f"{lead} Worked out" for lead in LEADS.values())) if what in text]
    return [f"{what} (no half has passed)" for what in early]


def scan(site: Path) -> list[tuple[str, str]]:
    files = sorted(p for p in Path(site).rglob("*") if p.is_file() and p.suffix in SCANNED)
    if not any(p.suffix == ".html" for p in files):
        raise NoPages(f"no HTML pages under {site}")
    hits, stage = [], _stage(site)
    for path in files:
        name, raw = path.relative_to(site).as_posix(), path.read_text(encoding="utf-8")
        versions = (flatten(raw), flatten(strip_tags(raw)))
        hits += [(name, phrase) for phrase in BANNED if any(phrase in v for v in versions)]
        if any(flatten(PLACEHOLDER) in v for v in versions):
            hits.append((name, "built-by placeholder"))
        hits += [(name, word) for word in _word_hits(name, raw)]
        if path.suffix == ".html":
            hits += [(name, what) for what in _too_early(raw, stage)]
    return hits


def _worked_out(text: str, stage: Stage) -> list[str]:
    """The "Worked out from" lines the chances in a flight page's text need and it lacks. `text` keeps its capitals."""
    kinds = set(CHANCE.findall(text.lower()))
    if not stage.passed:
        return ["worked-out line"] if kinds and not WORKED_OUT.search(text) else []
    return [f'"{lead} Worked out from" line' for kind, lead in LEADS.items()
            if kind in kinds and not re.search(rf"\b{lead} {WORKED_OUT.pattern}", text)]


def _weather(name: str, raw: str, text: str) -> list[str]:
    """What a page lacks of the lines that go with the weather, once the test has a start. `text` keeps its capitals."""
    missing, lines = [], text.count(BAD_WEATHER)
    owed = lines + 1 if lines or MARK in raw or name == EXPLAINER else 0  # one beside each line, and the page's own
    given = min(text.count(CREDIT), raw.count(CREDIT_LINK))
    if given < owed:
        missing.append(f"weather credit ({given} of {owed})")
    if lines and MARK_YES not in raw:
        missing.append(f'{MARK_YES} that goes with "{BAD_WEATHER}"')
    if lines and RAISED not in text:
        missing.append(f'"{RAISED}" that goes with "{BAD_WEATHER}"')
    if name == EXPLAINER and LICENCE_LINK not in raw:
        missing.append("link to the weather's licence")
    if name == EXPLAINER and not any(line in text for line in CHANGES):
        missing.append(f'"{CHANGES[0]}" line')
    return missing


def missing_notices(site: Path) -> list[tuple[str, str]]:
    pages = sorted(p for p in Path(site).rglob("*.html") if p.is_file())
    if not pages:
        raise NoPages(f"no HTML pages under {site}")
    missing, stage = [], _stage(site)
    notices = NOTICES | {"estimates line": estimates(stage.started)}
    for path in pages:
        name = path.relative_to(site).as_posix()
        raw = path.read_text(encoding="utf-8")
        text = plain(strip_tags(raw))
        wanted = notices | (EXPLAINER_NOTICES if name == EXPLAINER else {})
        lacking = [which for which, notice in wanted.items() if flatten(notice) not in text.lower()]
        if name.startswith(FLIGHT_DIR):
            lines = _worked_out(text, stage)
            lacking += lines + [f"visible {line}" for line in _worked_out(shown_text(raw), stage) if line not in lines]
        if stage.started:
            lacking += _weather(name, raw, text)
        missing += [(name, which) for which in lacking]
    return missing


def lacks(which: str) -> str:
    """A line of missing_notices as this command and the nightly publish (src/publisher/handler.py) both word it."""
    return f"missing the {which}"


def main(argv: list[str], *, recipe: Recipe = LIVE) -> int:
    site = Path(argv[0])
    try:
        hits = scan(site)
        missing = missing_notices(site)
    except NoPages as err:
        print(err, file=sys.stderr)
        return 2
    wrong = wrong_stage(site, recipe)
    if wrong:
        print(f"{wrong}: build it again", file=sys.stderr)
    for name, phrase in hits:
        print(f"{name}: {phrase!r}", file=sys.stderr)
    for name, which in missing:
        print(f"{name}: {lacks(which)}", file=sys.stderr)
    return 1 if hits or missing or wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
