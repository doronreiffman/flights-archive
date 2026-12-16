"""The record's keys, the night's note, the code's fingerprints and the three emails (docs/nightly-record.md, section
4, the keys, "The night's note" and the archive facts; section 5, the marker and "What the email asks"; section 6,
"How" and "Once"; section 9, the drill's email).

Every key under the record's version is read from the frozen code's TAG; the note holds the frozen code's text byte
for byte and what it was computed from; no email carries a count. Every figure in these tests is made up.
"""
from __future__ import annotations

import dataclasses
import hashlib
import importlib.metadata
import json
import platform
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

import timeline.rates
import timeline.record
from model.build import TABLES as BUILT_TABLES
from nightly.archive import RAW, Listing
from nightly.bucket import Item
from publisher.site import code_fingerprint
from publisher.source import TABLES, ModelError
from recorder import notes
from recorder_helpers import ARCHIVE, GATE_AT, NOW, manifest, result_text
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)

ROOT = Path(__file__).resolve().parents[1]
BUILD = "20261217T014015Z-1a2b3c4d"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
BUCKET = "flights-archive-record-recordbucket-test"
NOTE = "record-v1/nights/20261217T022031Z.json"
TABLE_BYTES = {table: f"{table}, made up".encode() for table in BUILT_TABLES}  # all five a build makes
MODEL = {"build_id": BUILD, "model_fingerprint": "a" * 64, "tables": {table: "b" * 64 for table in TABLES},
         "archive": ARCHIVE}
CODE = {"commit": COMMIT, "recorder_sha256": "c" * 64, "frozen_sha256": {"src/timeline/record.py": "d" * 64},
        "duckdb": "1.5.6", "python": "3.13.5", "tzdata": "2026.5"}
ASCII = result_text(None, {})
NON_ASCII = '{\n  "note": "café, מבוטל"\n}\n'.encode()
COUNT = re.compile(r"(?<![A-Za-z0-9])217(?![A-Za-z0-9])")  # the made-up count, not a digit run that holds it


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def edited(change) -> bytes:
    """A made-up gate text with S1 passed, `change` applied to its JSON."""
    doc = json.loads(result_text(GATE_AT, {"S1": True}))
    change(doc)
    return json.dumps(doc, sort_keys=True, indent=2).encode()


# --- the keys ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("machine", ["plain", "israeli"])
def test_the_keys(machine, request):
    """Review Focus 5: on the owner's Mac, whose zone is Asia/Jerusalem, a note's key is still the UTC instant."""
    if machine == "israeli":
        request.getfixturevalue("israeli_machine")
    assert notes.RESULT_KEY == "record-v1/result.json"
    assert notes.NIGHTS == "record-v1/nights/"
    assert notes.GATE_MARKER == "state/told-gate.json"
    assert notes.note_key(NOW) == "record-v1/nights/20261217T022031Z.json"
    assert notes.note_key(NOW.replace(microsecond=999_999)) == "record-v1/nights/20261217T022031Z.json"
    with pytest.raises(ValueError):
        notes.note_key(NOW.replace(tzinfo=None))  # naive: its zone is unknown
    with pytest.raises(ValueError):
        notes.note_key(NOW.astimezone(timezone(timedelta(hours=2))))  # the same instant, +02:00: not the form
    assert notes.differs_marker(b"abc") == "state/told-differs-ba7816bf8f01.json"  # SHA-256 of "abc" begins so


def test_the_keys_follow_the_tag():
    assert notes.NIGHTS.startswith(f"{timeline.record.TAG}/")
    assert notes.RESULT_KEY.startswith(f"{timeline.record.TAG}/")


# --- the night's note ----------------------------------------------------------------------------------------------

def test_the_note_holds_the_text_byte_for_byte_and_exactly_its_fields():
    body = notes.note_body("night", NOW, 1, ASCII, MODEL, CODE, None)
    doc = json.loads(body)
    assert len(notes.NOTE_FIELDS) == 9 and sorted(doc) == sorted(notes.NOTE_FIELDS)
    assert body == json.dumps(doc, sort_keys=True, indent=2).encode()  # keys sorted, indent 2
    assert doc == {"format": 1, "mode": "night", "ran_at": "2026-12-17T02:20:31Z", "exit_code": 1,
                   "progress": ASCII.decode("utf-8"), "progress_sha256": sha256(ASCII), "model": MODEL,
                   "code": CODE, "stored_result": None}

    for progress in (ASCII, NON_ASCII):
        doc = json.loads(notes.note_body("night", NOW, 0, progress, MODEL, CODE, None))
        assert doc["progress"].encode("utf-8") == progress
        assert doc["progress_sha256"] == sha256(progress)

    doc = json.loads(notes.note_body("dry_run", NOW, 0, ASCII, MODEL, CODE, ("e" * 64, "v7")))
    assert doc["mode"] == "dry_run"
    assert doc["stored_result"] == {"key": "record-v1/result.json", "sha256": "e" * 64, "version_id": "v7"}

    bad = b'{"row_cancelled": 217, "note": "\xff"}'
    where = bad.index(b"\xff")
    with pytest.raises(ValueError) as caught:
        notes.note_body("night", NOW, 0, bad, MODEL, CODE, None)
    message = str(caught.value)
    assert f"position {where}" in message
    for part in ("row_cancelled", "217", "note", "0xff", "\\xff"):
        assert part not in message
    assert caught.value.__cause__ is None and caught.value.__suppress_context__  # the decoder's message not shown

    with pytest.raises(ValueError):
        notes.note_body("publish", NOW, 0, ASCII, MODEL, CODE, None)
    with pytest.raises(ValueError):
        notes.note_body("night", NOW.replace(tzinfo=None), 0, ASCII, MODEL, CODE, None)


def test_the_marker_body():
    body = notes.marker_body(NOW, NOTE)
    assert json.loads(body) == {"format": 1, "told_at": "2026-12-17T02:20:31Z", "note": NOTE}
    assert body == json.dumps(json.loads(body), sort_keys=True, indent=2).encode()
    with pytest.raises(ValueError):
        notes.marker_body(NOW.replace(tzinfo=None), NOTE)


# --- the model -----------------------------------------------------------------------------------------------------

def test_the_model_facts_are_the_manifests():
    doc = json.loads(manifest(BUILD, TABLE_BYTES))
    doc["archive"]["raw"]["prefix"] = "raw/"  # a field beside the four is not copied
    facts = notes.model_facts(doc)
    assert sorted(facts) == ["archive", "build_id", "model_fingerprint", "tables"]
    assert facts["build_id"] == BUILD
    assert facts["model_fingerprint"] == doc["code"]["model_fingerprint"]
    assert set(BUILT_TABLES) > set(TABLES)  # the manifest names five tables; the three read are kept
    assert facts["tables"] == {table: sha256(TABLE_BYTES[table]) for table in ("flights", "observations", "snapshots")}
    assert facts["archive"] == ARCHIVE
    assert {listing: sorted(fields) for listing, fields in facts["archive"].items()} == {
        "receipts": sorted(notes.ARCHIVE_FIELDS), "raw": sorted(notes.ARCHIVE_FIELDS)}
    assert "bucket" not in json.dumps(facts) and doc["archive"]["bucket"] not in json.dumps(facts)


def test_the_archive_fields_are_the_model_functions():
    """The model function writes each listing's archive facts as nightly.archive.Listing.summary() gives them
    (nightly.output.manifest): the fields the note copies, and the helpers' made-up facts, are exactly its keys."""
    summary = Listing(RAW, (Item("raw/date=2026-12-17/013003Z-9a8b7c6d5e4f/page-000.json.gz", 12),)).summary()
    assert set(notes.ARCHIVE_FIELDS) == set(summary)
    assert {listing: set(facts) for listing, facts in ARCHIVE.items()} == {listing: set(summary)
                                                                           for listing in notes.LISTINGS}


@pytest.mark.parametrize("drop, named", [
    (lambda doc: doc.pop("archive"), "archive"),
    (lambda doc: doc["archive"].pop("raw"), "archive.raw"),
    (lambda doc: doc["archive"]["receipts"].pop("newest_key"), "archive.receipts.newest_key"),
])
def test_a_manifest_without_archive_facts_is_refused(drop, named):
    """A note without the archive's facts cannot be recounted (the plan, "Design and code", 7)."""
    doc = json.loads(manifest(BUILD, TABLE_BYTES))
    drop(doc)
    with pytest.raises(ModelError, match=re.escape(f"the manifest has no {named},")):
        notes.model_facts(doc)


# --- the code ------------------------------------------------------------------------------------------------------

def test_the_code_facts(monkeypatch):
    facts = notes.code_facts(COMMIT)
    assert sorted(facts) == ["commit", "duckdb", "frozen_sha256", "python", "recorder_sha256", "tzdata"]
    assert facts["commit"] == COMMIT
    assert facts["frozen_sha256"] == {
        f"src/timeline/{name}": sha256((ROOT / "src" / "timeline" / name).read_bytes())
        for name in ("load.py", "counting.py", "rates.py", "record.py")}
    assert facts["recorder_sha256"] == code_fingerprint([ROOT / "src" / "recorder"]) == notes.RECORDER_SHA256
    assert facts["duckdb"] == duckdb.__version__
    assert facts["python"] == platform.python_version()
    assert facts["tzdata"] == importlib.metadata.version("tzdata")

    real = importlib.metadata.version

    def absent(name):
        if name == "tzdata":
            raise importlib.metadata.PackageNotFoundError(name)
        return real(name)

    monkeypatch.setattr(importlib.metadata, "version", absent)
    assert notes.code_facts(COMMIT)["tzdata"] is None


# --- the result text, read -----------------------------------------------------------------------------------------

def test_the_made_up_text_is_in_the_frozen_form():
    """The helper's text has the fields timeline.record writes (its Result, and rates' Lift and Scores), and this
    module's signs are the frozen code's, in order: read here, in a test, never by src/recorder/."""
    text = result_text(GATE_AT, {})
    doc = json.loads(text)
    assert text.endswith(b"}\n") and text == (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode()
    assert sorted(doc) == sorted(field.name for field in dataclasses.fields(timeline.record.Result))
    assert tuple(doc["signs"]) == notes.SIGNS == timeline.record.SIGNS
    for sign in doc["signs"].values():
        assert sorted(sign["lift"]) == sorted(field.name for field in dataclasses.fields(timeline.rates.Lift))
        assert sorted(sign["scores"]) == sorted(field.name for field in dataclasses.fields(timeline.rates.Scores))


def test_gate_of():
    assert notes.gate_of(None) == "not reached"
    assert notes.gate_of(result_text(None, {"S1": True})) == "not reached"
    assert notes.gate_of(result_text(GATE_AT, {"S1": True})) == GATE_AT
    for text in (b"not json", b"\xff", b"[]", b"{}", json.dumps({"gate_at": 217}).encode()):
        with pytest.raises(ValueError) as caught:
            notes.gate_of(text)
        assert not COUNT.search(str(caught.value))


# --- the emails ----------------------------------------------------------------------------------------------------

def test_the_gate_email_says_each_sign_and_where_the_result_is():
    subject, body = notes.gate_email(result_text(GATE_AT, {"S1": True, "S4": True}), BUCKET, "v7", NOTE, BUILD)
    assert subject == "Will It Fly?: the record's gate is reached"
    assert body == (
        "The nightly record has reached the gate of the sign test. The gate: 2027-01-16T22:00:00Z.\n"
        "\n"
        "S1: passed. S2: did not pass. S3: did not pass. S4: passed.\n"
        "\n"
        "The first result is stored once, locked, and is never replaced: record-v1/result.json, version v7, in the "
        "bucket flights-archive-record-recordbucket-test. To read it:\n"
        "aws s3api get-object --bucket flights-archive-record-recordbucket-test --key record-v1/result.json "
        "--version-id v7 --profile flights-sam --region il-central-1 result.json\n"
        "\n"
        'What waits for you: the result goes on "How this works", either way. A sign that passed opens two '
        "follow-ons: its split on the site, then the re-test's start (docs/nightly-record.md, \"The re-test: left to "
        'a named follow-on").\n'
        "\n"
        "Sent by the night whose note is record-v1/nights/20261217T022031Z.json, model build "
        "20261217T014015Z-1a2b3c4d; the result's own metadata names the night that stored it. docs/nightly-record.md, "
        '"The gate, and how the owner hears".'
    )
    for part in ("S1: passed. S2: did not pass. S3: did not pass. S4: passed.", "record-v1/result.json, version v7",
                 "aws s3api get-object --bucket flights-archive-record-recordbucket-test --key record-v1/result.json "
                 "--version-id v7 --profile flights-sam --region il-central-1 result.json", "the re-test's start"):
        assert part in body

    _, body = notes.gate_email(result_text(GATE_AT, {}), BUCKET, "v7", NOTE, BUILD)
    assert "S1: did not pass. S2: did not pass. S3: did not pass. S4: did not pass." in body
    assert ('What waits for you: the result goes on "How this works", either way. No sign passed, so there is no '
            "split to show and no re-test to start.\n") in body
    assert "the re-test's start" not in body and "follow-on" not in body


AIRLINES = tuple(f"A{n}" for n in range(8))
DAYS = tuple(date(2026, 11, 16) + timedelta(days=n) for n in range(40))


def made_up(flights: int, cancelled_every: int) -> list[timeline.rates.Counted]:
    """Made-up flights as the frozen rates count them: every `cancelled_every`-th one cancelled, spread over eight
    airlines and forty days."""
    return [timeline.rates.Counted(int(n % cancelled_every == 0), AIRLINES[n % len(AIRLINES)], DAYS[n * 7 % len(DAYS)])
            for n in range(flights)]


def test_the_gate_email_reads_the_frozen_codes_own_text(tmp_path):
    """The parser held to the frozen code's output, not only to the hand-written result_text: a text written by
    timeline.record.write from a timeline.record.Result whose signs are rates.lift's and rates.scores' answers on
    made-up flights. Two signs pass; two clear the floor and do not, so reading clears_floor shows. The frozen
    functions are called unchanged, and only what they return or write is read."""
    strong = (made_up(120, 3), made_up(2400, 50))  # a rate about 17 times the rest's
    weak = (made_up(980, 49), made_up(2400, 50))  # about the rest's rate
    signs = {sign: (timeline.rates.lift(*sets), timeline.rates.scores(*sets))
             for sign, sets in zip(timeline.record.SIGNS, (strong, weak, weak, strong))}
    assert {sign: (lift.passes, lift.clears_floor) for sign, (lift, _) in signs.items()} == {
        "S1": (True, True), "S2": (False, True), "S3": (False, True), "S4": (True, True)}
    result = timeline.record.Result(start=datetime(2026, 11, 15, 22), gate_at=datetime(2027, 1, 16, 22),
                                    row_cancelled=217, days=61.5, signs=signs)
    path = tmp_path / "result.json"
    timeline.record.write(result, path, once=True)
    text = path.read_bytes()
    assert tuple(json.loads(text)["signs"]) == notes.SIGNS

    assert notes.gate_of(text) == GATE_AT
    _, body = notes.gate_email(text, BUCKET, "v7", NOTE, BUILD)
    assert body.startswith(f"The nightly record has reached the gate of the sign test. The gate: {GATE_AT}.\n\n"
                           "S1: passed. S2: did not pass. S3: did not pass. S4: passed.\n")
    assert not COUNT.search(body) and "61.5" not in body


@pytest.mark.parametrize("result", [
    result_text(None, {"S1": True}),  # the gate not reached
    edited(lambda doc: doc.pop("gate_at")),
    edited(lambda doc: doc.update(gate_at=217)),
    edited(lambda doc: doc.pop("signs")),
    edited(lambda doc: doc["signs"].pop("S3")),
    edited(lambda doc: doc["signs"]["S2"].pop("lift")),
    edited(lambda doc: doc["signs"]["S2"]["lift"].pop("passes")),
    edited(lambda doc: doc["signs"]["S4"]["lift"].update(passes=1)),
    edited(lambda doc: doc["signs"]["S4"]["lift"].update(passes="true")),
    b"[]",
    b"not json",
])
def test_the_gate_email_refuses_a_result_without_its_gate_or_signs(result):
    with pytest.raises(ValueError) as caught:
        notes.gate_email(result, BUCKET, "v7", NOTE, BUILD)
    assert not COUNT.search(str(caught.value)) and "row_cancelled" not in str(caught.value)


def test_the_differs_email_says_what_waits():
    progress = result_text(GATE_AT, {"S2": True}, row_cancelled=231)
    short = sha256(progress)[:12]
    subject, body = notes.differs_email(progress, "v7", NOTE, BUILD, COMMIT)
    assert subject == "Will It Fly?: a later run of the record differs from the stored result"
    assert body == (
        "Tonight's run of the frozen sign test differs from the first stored result. The stored result stands and is "
        "not replaced: record-v1/result.json, version v7.\n"
        "\n"
        'Tonight\'s text is the "progress" field of tonight\'s note, record-v1/nights/20261217T022031Z.json. The '
        "stored result is the object above.\n"
        "\n"
        "What waits for you: find the cause, which is one of two kinds: the stated limits of reading the full model, "
        'or a housekeeping change (docs/flight-lookup.md, "When a later run differs"). Then write the cause beside the '
        "result where it is published.\n"
        "\n"
        f"This email comes once for each differing text; this one's SHA-256 begins {short}. Model build "
        "20261217T014015Z-1a2b3c4d, commit 0123456789abcdef0123456789abcdef01234567. docs/nightly-record.md, "
        '"A later run that differs".'
    )
    for part in ("record-v1/result.json", "version v7", NOTE, "find the cause", short):
        assert part in body
    assert notes.differs_marker(progress) == f"state/told-differs-{short}.json"  # the email and its marker agree


def test_the_emails_carry_no_count():
    result = result_text(GATE_AT, {"S1": True, "S4": True}, row_cancelled=217, days=61.5)
    assert COUNT.search(result.decode()) and b"61.5" in result and b"row_cancelled" in result  # the text holds them
    for subject, body in (notes.gate_email(result, BUCKET, "v7", NOTE, BUILD),
                          notes.differs_email(result, "v7", NOTE, BUILD, COMMIT)):
        for words in (subject, body):
            assert "row_cancelled" not in words and "lift" not in words and "61.5" not in words
            assert not COUNT.search(words)


def test_the_drill_email_asks_nothing():
    subject, body = notes.drill_email(NOW)
    assert subject == "Will It Fly?: test email from the nightly record"
    assert body == ("A drill of the nightly record, 2026-12-17T02:20:31Z. This email only proves that the address "
                    "still gets the function's emails: nothing waits for you. docs/nightly-record.md, \"Alerts and "
                    "the summary\".")
    assert "What waits" not in body and "result.json" not in body
    with pytest.raises(ValueError):
        notes.drill_email(NOW.replace(tzinfo=None))


def test_the_subjects_fit_sns():
    """SNS's Publish takes a Subject of "UTF-8 text with no line breaks or control characters, and less than 100
    characters long" (botocore's model of the SNS API, PublishInput's Subject)."""
    result = result_text(GATE_AT, {"S1": True})
    subjects = [notes.gate_email(result, BUCKET, "v7", NOTE, BUILD)[0],
                notes.differs_email(result, "v7", NOTE, BUILD, COMMIT)[0], notes.drill_email(NOW)[0]]
    assert len(set(subjects)) == 3
    for subject in subjects:
        assert len(subject) < 100
        assert subject.isprintable()  # no line break and no other control character
