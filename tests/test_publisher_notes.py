"""The state between nights, the dated note of each publish, the dry run's file list and the emails
(docs/nightly-site.md, section 5, the state file and "The dated note"; section 8, "The email"; "My calls", 9 and 10; and
for a verdict's, docs/forecast-model-words.md, "W-email").

Every time written is UTC in the form timeline.record's --first-upload takes ("2026-12-11T02:03:12Z"); a note is written
once and never overwritten; the state is replaced only while it is the object just read; an email goes out only when
the waiting list gains a code.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import pytest

from nightly.bucket import ConditionFailed, MemoryBucket
from publisher import notes
from publisher.forecast_files import Item
from publisher.site import SiteFile
from test_forecast_free_rules import verdict
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)

UTC = timezone.utc
PUBLISHED = datetime(2026, 12, 11, 2, 3, 12, tzinfo=UTC)
BEGAN = datetime(2026, 12, 11, 2, 2, 41, tzinfo=UTC)
BOARD = datetime(2026, 12, 10, 7, 46, 45, tzinfo=UTC)
BUILD = "20261210T074913Z-6beddde9"
MODEL_FP = "a" * 64
SITE_FP = "b" * 64
COMMIT = "c" * 40
LIST_SHA = "d" * 64
FZ = ("FZ", "FLYDUBAI", 42, "a grouping airline")
AC = ("AC", "AIR CANADA", 1, "a grouping airline")
QF = ("QF", "QANTAS AIRWAYS", 1194, "100 or more flights and a grouping airline")  # a count made up past 1,000


def state_doc(**changes) -> dict:
    """A state file as this code writes it, with `changes` applied."""
    doc = json.loads(notes.state_body(BUILD, SITE_FP, BOARD, 1321, ["FZ"], ["AC"]))
    doc.update(changes)
    return doc


def body(doc) -> bytes:
    return json.dumps(doc).encode()


# --- times ---------------------------------------------------------------------------------------------------------

def test_times_are_written_in_the_first_upload_form():
    assert notes.utc_z(PUBLISHED) == "2026-12-11T02:03:12Z"
    assert notes.parse_z("2026-12-11T02:03:12Z") == PUBLISHED
    assert notes.parse_z("2026-12-11T02:03:12Z").utcoffset() == timedelta(0)
    assert notes.utc_z(PUBLISHED.replace(microsecond=999_999)) == "2026-12-11T02:03:12Z"  # to the second
    with pytest.raises(ValueError):
        notes.utc_z(datetime(2026, 12, 11, 2, 3, 12))  # naive
    with pytest.raises(ValueError):
        notes.utc_z(datetime(2026, 12, 11, 4, 3, 12, tzinfo=timezone(timedelta(hours=2))))  # the same instant, +02:00
    for text in ("2026-12-11T02:03:12+00:00", "2026-12-11T02:03:12", "2026-12-11", "2026-1-5T2:3:4Z",
                 "2026-12-11T02:03:12.5Z"):
        with pytest.raises(ValueError):
            notes.parse_z(text)


def test_the_note_reads_utc_on_an_israeli_machine(israeli_machine):
    assert notes.utc_z(PUBLISHED) == "2026-12-11T02:03:12Z"
    assert notes.parse_z("2026-12-11T02:03:12Z") == PUBLISHED
    assert notes.note_key(PUBLISHED) == "published/20261211T020312Z.json"
    assert notes.dry_run_key(PUBLISHED) == "dry-run/20261211T020312Z.json"
    doc = json.loads(notes.note_body(PUBLISHED, BEGAN, BUILD, BOARD, MODEL_FP, SITE_FP, COMMIT, 1321, 39040922,
                                     LIST_SHA))
    assert (doc["published_at"], doc["upload_began_at"], doc["board_time"]) == (
        "2026-12-11T02:03:12Z", "2026-12-11T02:02:41Z", "2026-12-10T07:46:45Z")


@pytest.mark.parametrize("write", [
    lambda t: notes.note_key(t),
    lambda t: notes.dry_run_key(t),
    lambda t: notes.state_body(BUILD, SITE_FP, t, 1321, [], []),
    lambda t: notes.note_body(t, BEGAN, BUILD, BOARD, MODEL_FP, SITE_FP, COMMIT, 1, 1, LIST_SHA),
    lambda t: notes.note_body(PUBLISHED, t, BUILD, BOARD, MODEL_FP, SITE_FP, COMMIT, 1, 1, LIST_SHA),
    lambda t: notes.note_body(PUBLISHED, BEGAN, BUILD, t, MODEL_FP, SITE_FP, COMMIT, 1, 1, LIST_SHA),
    lambda t: notes.dry_run_body(t, BUILD, MODEL_FP, SITE_FP, COMMIT, BOARD, [], LIST_SHA),
    lambda t: notes.dry_run_body(PUBLISHED, BUILD, MODEL_FP, SITE_FP, COMMIT, t, [], LIST_SHA),
    lambda t: notes.email([FZ], [FZ], t, BUILD),
    lambda t: notes.drill_email(t),
], ids=["note key", "dry-run key", "state board time", "note published", "note began", "note board time",
        "dry run ran at", "dry run board time", "email board time", "drill"])
def test_a_naive_time_is_never_written(write):
    """The model's times arrive naive UTC; the caller marks them, so a time of unknown zone is refused, not guessed."""
    with pytest.raises(ValueError):
        write(datetime(2026, 12, 11, 2, 3, 12))


# --- the dated note ------------------------------------------------------------------------------------------------

def test_the_note_holds_exactly_its_fields():
    doc = json.loads(notes.note_body(PUBLISHED, BEGAN, BUILD, BOARD, MODEL_FP, SITE_FP, COMMIT, 1321, 39040922,
                                     LIST_SHA))
    assert doc == {
        "format": 1,
        "published_at": "2026-12-11T02:03:12Z",
        "upload_began_at": "2026-12-11T02:02:41Z",
        "model_build_id": BUILD,
        "board_time": "2026-12-10T07:46:45Z",
        "model_fingerprint": MODEL_FP,
        "site_code_sha256": SITE_FP,
        "commit": COMMIT,
        "files": 1321,
        "bytes": 39040922,
        "file_list_sha256": LIST_SHA,
    }
    assert sorted(notes.NOTE_FIELDS) == sorted(doc)
    assert notes.NOTES == "published/" and notes.FORMAT == 1


def test_a_second_note_with_the_same_key_raises_and_the_first_stays():
    state = MemoryBucket("flights-archive-publish-statebucket-x")
    key = notes.note_key(PUBLISHED)
    first = notes.note_body(PUBLISHED, BEGAN, BUILD, BOARD, MODEL_FP, SITE_FP, COMMIT, 1321, 39040922, LIST_SHA)
    notes.write_note(state, key, first)
    assert state.ops == [("put_new", key)]
    second = notes.note_body(PUBLISHED, BEGAN, "20261211T014003Z-00000000", BOARD, MODEL_FP, SITE_FP, COMMIT, 1, 1,
                             LIST_SHA)
    with pytest.raises(ConditionFailed):
        notes.write_note(state, key, second)
    assert state.objects == {key: first}
    assert state.ops == [("put_new", key), ("put_new", key)]  # never a read, a replace or a delete


# --- the state -----------------------------------------------------------------------------------------------------

def test_the_state_holds_its_fields_as_json_with_sorted_keys():
    raw = notes.state_body(BUILD, SITE_FP, BOARD, 1321, ["FZ", "JU"], ["FZ"])
    doc = json.loads(raw)
    assert doc == {"format": 1, "model_build_id": BUILD, "site_code_sha256": SITE_FP,
                   "board_time": "2026-12-10T07:46:45Z", "files": 1321, "names_waiting": ["FZ", "JU"],
                   "names_emailed": ["FZ"]}
    assert sorted(notes.STATE_FIELDS) == sorted(doc)
    assert raw == json.dumps(doc, sort_keys=True, indent=2).encode()


def test_the_first_state_is_written_once_and_later_ones_replace_it():
    state = MemoryBucket("flights-archive-publish-statebucket-x")
    assert notes.read_state(state) is None  # the first night
    first = notes.state_body(BUILD, SITE_FP, BOARD, 1321, ["FZ"], [])
    notes.write_state(state, first, None)
    assert state.ops[-1] == ("put_new", notes.STATE_KEY) and notes.STATE_KEY == "state/published.json"
    with pytest.raises(ConditionFailed):  # a second first night, racing the first
        notes.write_state(state, first, None)

    doc, etag = notes.read_state(state)
    assert doc == json.loads(first)
    second = notes.state_body("20261211T014003Z-1a2b3c4d", SITE_FP, BOARD, 1322, ["FZ"], ["FZ"])
    notes.write_state(state, second, etag)
    assert state.ops[-1] == ("replace", notes.STATE_KEY)
    assert notes.read_state(state)[0] == json.loads(second)

    with pytest.raises(ConditionFailed):  # the etag read before the second write is stale now
        notes.write_state(state, first, etag)
    assert state.objects[notes.STATE_KEY] == second


@pytest.mark.parametrize("raw", [
    pytest.param(b"not json", id="not JSON"),
    pytest.param(b"\x80", id="not UTF-8"),
    pytest.param(body([state_doc()]), id="a list"),
    pytest.param(body(state_doc(format=2)), id="format 2"),
    pytest.param(body({k: v for k, v in state_doc().items() if k != "format"}), id="no format"),
    *[pytest.param(body({k: v for k, v in state_doc().items() if k != field}), id=f"no {field}")
      for field in notes.STATE_FIELDS if field != "format"],
    # a field of the wrong type, as a hand edit might leave it: each would pass a check of the fields' names alone
    pytest.param(body(state_doc(format=True)), id="format true"),  # True == 1 in Python
    pytest.param(body(state_doc(format=1.0)), id="format 1.0"),
    pytest.param(body(state_doc(files="x")), id="files a string"),
    pytest.param(body(state_doc(files=True)), id="files true"),
    pytest.param(body(state_doc(model_build_id=7)), id="build id a number"),
    pytest.param(body(state_doc(site_code_sha256=None)), id="site code null"),
    pytest.param(body(state_doc(board_time=None)), id="board time null"),
    pytest.param(body(state_doc(board_time="2026-12-10T07:46:45+00:00")), id="board time with an offset"),
    pytest.param(body(state_doc(board_time="2026-12-10T7:46:45Z")), id="board time unpadded"),
    pytest.param(body(state_doc(names_emailed=None)), id="names_emailed null"),
    pytest.param(body(state_doc(names_emailed="AC")), id="names_emailed a string"),
    pytest.param(body(state_doc(names_waiting=["FZ", 1])), id="names_waiting with a number"),
    pytest.param(body(state_doc(names_waiting={"FZ": 1})), id="names_waiting an object"),
])
def test_an_unreadable_state_is_refused(raw):
    state = MemoryBucket("flights-archive-publish-statebucket-x", {notes.STATE_KEY: raw})
    with pytest.raises(notes.StateError, match="state/published.json"):
        notes.read_state(state)


# --- the dry run ---------------------------------------------------------------------------------------------------

def test_the_dry_run_file_lists_every_file():
    files = [SiteFile("index.html", 9000, "1" * 64, "text/html; charset=utf-8"),
             ("style.css", 120, "2" * 64, "text/css; charset=utf-8"),  # any 4-tuple of key, size, sha256, type
             SiteFile("flights/ly-1.html", 4000, "3" * 64, "text/html; charset=utf-8")]
    doc = json.loads(notes.dry_run_body(PUBLISHED, BUILD, MODEL_FP, SITE_FP, COMMIT, BOARD, files, LIST_SHA))
    assert doc == {
        "format": 1,
        "ran_at": "2026-12-11T02:03:12Z",
        "model_build_id": BUILD,
        "model_fingerprint": MODEL_FP,
        "site_code_sha256": SITE_FP,
        "commit": COMMIT,
        "board_time": "2026-12-10T07:46:45Z",
        "file_list_sha256": LIST_SHA,
        "files": [
            {"key": "index.html", "size": 9000, "sha256": "1" * 64, "content_type": "text/html; charset=utf-8"},
            {"key": "style.css", "size": 120, "sha256": "2" * 64, "content_type": "text/css; charset=utf-8"},
            {"key": "flights/ly-1.html", "size": 4000, "sha256": "3" * 64,
             "content_type": "text/html; charset=utf-8"},
        ],
    }
    assert notes.dry_run_key(PUBLISHED) == "dry-run/20261211T020312Z.json" and notes.DRY_RUNS == "dry-run/"


def test_the_dry_run_file_names_the_inputs_it_read():
    """The proof script builds from the files named here (docs/forecast-model.md, "Where it runs"). No field at all
    means a site built without any, as every dry run was before the forecast model; an empty list, that none was
    stored yet."""
    def doc(**given) -> dict:
        return json.loads(notes.dry_run_body(PUBLISHED, BUILD, MODEL_FP, SITE_FP, COMMIT, BOARD, [], LIST_SHA, **given))

    items = [Item("weather/20261209T1200Z.json.gz", 4321, "5" * 64),
             Item("chances/20261210T020105Z.json.gz", 99, "6" * 64)]
    assert doc(inputs=items) == doc() | {"inputs": [
        {"key": "weather/20261209T1200Z.json.gz", "size": 4321, "sha256": "5" * 64},
        {"key": "chances/20261210T020105Z.json.gz", "size": 99, "sha256": "6" * 64}]}
    assert doc(inputs=[]) == doc() | {"inputs": []}
    assert "inputs" not in doc() and doc(inputs=None) == doc() and doc()["format"] == 1


# --- the email -----------------------------------------------------------------------------------------------------

def test_a_new_code_is_new_once():
    assert notes.new_codes(["AC", "FZ"], ["AC"]) == ["FZ"]
    assert notes.new_codes(["AC"], ["AC"]) == []
    assert notes.new_codes(["FZ", "AC"], []) == ["AC", "FZ"]
    assert notes.new_codes([], ["AC"]) == []


def test_a_code_that_returns_emails_again():
    emailed = notes.emailed_after(["FZ"], ["AC", "FZ"], [])  # AC got its name, or fell off the list
    assert emailed == ["FZ"]
    assert notes.new_codes(["AC", "FZ"], emailed) == ["AC"]  # AC is back: it emails again
    assert notes.emailed_after(["AC", "FZ"], ["FZ"], ["AC"]) == ["AC", "FZ"]
    assert notes.emailed_after(["AC", "FZ"], ["FZ"], []) == ["FZ"]  # a send that failed records nothing


def test_the_email_says_what_waits_and_what_to_do():
    subject, text = notes.email([FZ], [AC, FZ], BOARD, BUILD)
    assert subject == "Will It Fly?: an airline needs a spoken name"
    assert text == (
        "The nightly site publish found an airline that now needs a spoken name:\n"
        "\n"
        "FZ  FLYDUBAI\n"
        "  42 flights with a known result; why: a grouping airline.\n"
        '  Until a name is added, a page that needs one says "Flydubai".\n'
        "\n"
        "Every airline waiting for a name tonight: AC (AIR CANADA), FZ (FLYDUBAI).\n"
        "\n"
        "What to do: add each name to SPOKEN_NAMES in src/timeline/names.py, read the pages it changes in a build on "
        "the Mac, then deploy with sh scripts/deploy_publish.sh ENABLED. The site keeps publishing meanwhile.\n"
        "\n"
        'Board time 2026-12-10T07:46:45Z, model build 20261210T074913Z-6beddde9. docs/nightly-site.md, "The email".'
    )
    for part in ("FZ  FLYDUBAI", "42 flights with a known result; why: a grouping airline.", 'says "Flydubai"',
                 "AC (AIR CANADA), FZ (FLYDUBAI)", "src/timeline/names.py", "2026-12-10T07:46:45Z"):
        assert part in text

    subject, text = notes.email([AC, QF], [AC, FZ, QF], BOARD, BUILD)
    assert subject == "Will It Fly?: 2 airlines need spoken names"
    assert text.startswith("The nightly site publish found 2 airlines that now need spoken names:\n\nAC  AIR CANADA\n"
                           "  1 flight with a known result; why: a grouping airline.\n"
                           '  Until a name is added, a page that needs one says "Air Canada".\n'
                           "\n"
                           "QF  QANTAS AIRWAYS\n"
                           "  1,194 flights with a known result; why: 100 or more flights and a grouping airline.\n"
                           '  Until a name is added, a page that needs one says "Qantas Airways".\n'
                           "\n"
                           "Every airline waiting for a name tonight: AC (AIR CANADA), FZ (FLYDUBAI), "
                           "QF (QANTAS AIRWAYS).\n")


def test_an_email_with_nothing_new_is_refused():
    """An email means "act" (docs/nightly-site.md, "My calls", 9): one naming no new airline would ask nothing."""
    with pytest.raises(ValueError):
        notes.email([], [FZ], BOARD, BUILD)


def test_the_drill_email_asks_nothing():
    subject, text = notes.drill_email(PUBLISHED)
    assert subject == "Will It Fly?: test email from the nightly site publish"
    assert text == ("A drill of the nightly site publish, 2026-12-11T02:03:12Z. This email only proves that the "
                    "address still gets the function's emails: nothing waits for you. docs/nightly-site.md, "
                    "\"The email\".")
    assert "What to do" not in text and "names.py" not in text


# --- the email on a verdict ----------------------------------------------------------------------------------------

KEYS = {half: f"chances/verdicts/forecast-v1-{half}.json" for half in ("delays", "cancellations")}
TAKEN_ON = {"model_build": BUILD, "commit": COMMIT}


def on(half: str, other=None, **changes) -> tuple[str, list[str]]:
    """The email on a made-up verdict, all of it passed and with the weather unless `changes` say otherwise: the subject
    and the body's five paragraphs."""
    subject, text = notes.verdict_email(verdict(half, **TAKEN_ON | changes), other, KEYS[half])
    parts = text.split("\n\n")
    assert len(parts) == 5 and "\n" not in "".join(parts)
    # what SNS takes for a subject (its Publish call): under 100 characters, with no line break
    assert len(subject) < 100 and "\n" not in subject
    return subject, parts


FAILED = dict(passed=False, error_lower=False, tenth_holds=False, total="neither", weather_kept=False, ahead="blend")


def test_the_email_on_a_pass():
    subject, text = notes.verdict_email(verdict("delays", **TAKEN_ON), None, KEYS["delays"])
    assert subject == "Will It Fly?: the new delay chance passed its test"
    assert text == (
        "The test of the new delay chance is decided: it passed. The verdict is from the night of 27 March 2027. It is "
        "stored once and does not change.\n"
        "\n"
        "The total: passed. The average error: passed. The highest chances: passed. The weather: stayed in.\n"
        "\n"
        "What changed: the chance of a delay on every flight page now comes from the new version. The cancellation "
        "chance is not decided yet.\n"
        "\n"
        "Nothing waits for you. The figures and the table are on \"How this works\", under \"The test of the new "
        "version\".\n"
        "\n"
        "Verdict file chances/verdicts/forecast-v1-delays.json, model build 20261210T074913Z-6beddde9, commit "
        "cccccccccccccccccccccccccccccccccccccccc. docs/forecast-model.md, \"Decision night\".")


def test_the_email_on_a_pass_by_the_nearer_total():
    subject, parts = on("cancellations", verdict("delays", **FAILED), total="nearer")
    assert subject == "Will It Fly?: the new cancellation chance passed its test, by the nearer total"
    assert parts == [
        "The test of the new cancellation chance is decided: it passed. The verdict is from the night of 27 March 2027. "
        "It is stored once and does not change.",
        "The total: passed, by being nearer than the first version's. The average error: passed. The highest chances: "
        "passed. The weather: stayed in.",
        "What changed: the chance of being cancelled on every flight page now comes from the new version. The new delay "
        "chance did not pass its test.",
        "Nothing waits for you. The figures and the table are on \"How this works\", under \"The test of the new "
        "version\".",
        f"Verdict file chances/verdicts/forecast-v1-cancellations.json, model build {BUILD}, commit {COMMIT}. "
        "docs/forecast-model.md, \"Decision night\"."]


def test_the_email_on_a_fail():
    subject, parts = on("delays", verdict("cancellations"), **FAILED)
    assert subject == "Will It Fly?: the new delay chance did not pass its test"
    assert parts == [
        "The test of the new delay chance is decided: it did not pass. The verdict is from the night of 27 March 2027. "
        "It is stored once and does not change.",
        "The total: not passed. The average error: not passed. The highest chances: not passed. The weather: left out.",
        "What changed: \"How this works\" gives the result. The chance of a delay on the flight pages still comes from "
        "the first version. The new cancellation chance has passed its test. This version is finished. A new one needs "
        "a new tag, a new start and the same bar (docs/forecast-model.md, \"Trying again without fishing\").",
        "Nothing waits for you. The figures and the table are on \"How this works\", under \"The test of the new "
        "version\".",
        f"Verdict file chances/verdicts/forecast-v1-delays.json, model build {BUILD}, commit {COMMIT}. "
        "docs/forecast-model.md, \"Decision night\"."]
    # a fail by one part alone, though its total was the nearer one: the subject says only that it did not pass
    subject, parts = on("cancellations", passed=False, total="nearer", tenth_holds=False)
    assert subject == "Will It Fly?: the new cancellation chance did not pass its test"
    assert parts[1] == ("The total: passed, by being nearer than the first version's. The average error: passed. The "
                        "highest chances: not passed. The weather: stayed in.")
    assert parts[2].startswith("What changed: \"How this works\" gives the result. The chance of being cancelled on the "
                               "flight pages still comes from the first version. The delay chance is not decided yet. "
                               "This version is finished.")


@pytest.mark.parametrize("half, name", [("delays", "delay"), ("cancellations", "cancellation")])
@pytest.mark.parametrize("passed", [True, False])
def test_the_email_says_how_the_other_half_is_doing(half, name, passed):
    [other_half] = KEYS.keys() - {half}
    other_name = {"delays": "delay", "cancellations": "cancellation"}[other_half]
    for other, words in ((None, f" The {other_name} chance is not decided yet."),
                         (verdict(other_half), f" The new {other_name} chance has passed its test."),
                         (verdict(other_half, passed=False), f" The new {other_name} chance did not pass its test.")):
        parts = on(half, other, passed=passed)[1]
        assert parts[2].count(words) == 1 and sum(part.count(other_name + " chance") for part in parts) == 1


@pytest.mark.parametrize("ahead, luck, said", [
    ("model", True, " The new version's lead in average error could still be luck."),
    ("blend", True, " The first version's lead in average error could still be luck."),
    ("level", True, " The two were level on average error."),
    ("level", False, " The two were level on average error."),  # level by the errors, whatever the range says
    ("model", False, ""), ("blend", False, "")])
def test_the_email_says_when_the_lead_could_be_luck(ahead, luck, said):
    results = on("delays", ahead=ahead, luck=luck)[1][1]
    assert results == ("The total: passed. The average error: passed. The highest chances: passed. The weather: stayed "
                       "in." + said)


def test_the_verdicts_night_is_israels(israeli_machine):
    """The night's newest list is from 01:30 UTC: the same day in Israel. One from after 22:00 UTC is of the next."""
    assert "the night of 27 March 2027." in on("delays")[1][0]
    assert "the night of 1 April 2027." in on("delays", board_time=datetime(2027, 3, 31, 21, 30))[1][0]


@pytest.mark.parametrize("half", KEYS)
def test_the_verdict_email_holds_no_count_and_no_score(half):
    """The only digits are those of the day, the version, the build and the commit."""
    [other_half] = KEYS.keys() - {half}
    for changes in ({}, FAILED, {"total": "nearer", "luck": True}, FAILED | {"luck": True}):
        for other in (None, verdict(other_half), verdict(other_half, **FAILED)):
            subject, parts = on(half, other, **changes)
            text = " ".join([subject, *parts])
            for allowed in ("27 March 2027", KEYS[half], BUILD, COMMIT):
                text = text.replace(allowed, "")
            assert not re.search(r"\d", text) and "tonight" not in text.lower()
