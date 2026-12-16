"""The stored first result and the frozen call (docs/nightly-record.md, section 3, "Copy, then run" and "What the
function reads afterwards"; section 4, "So the function checks"; "The frozen record").

The stored result is read only when its key holds exactly one version and no delete marker, the object read is that
version, and its metadata carries the night's three labels, its note one the bucket holds; with no result, the night
stops when the gate's marker says one was stored. It is copied where the frozen code looks for it;
`timeline.record.main` is then called with the model and out folders and nothing else, in the work folder, and its exit
code and files are read back. The real `main` runs here unpatched; every other `main` is a stand-in. Every text is made
up.
"""
import hashlib
import os
import re
import shutil
from pathlib import Path

import pytest

from recorder.bucket import MemoryRecordBucket, retain_until
from recorder.frozen import PROGRESS, RESULT, Ran, RecordError, Stored, StoredResultError, call, read_stored
from recorder.frozen import LABELS
from recorder.notes import GATE_MARKER, NIGHTS, RESULT_KEY, note_key
from recorder_helpers import (BUILD, COMMIT, GATE_AT, NOW, fake_record, model_dir,  # noqa: F401  (model_dir: a fixture)
                              result_text)
from timeline.record import TAG, main

BESIDE = f"{RESULT_KEY}.bak"  # a hand's key that starts with the result's, so a listing by prefix holds it too
TEXT = b'{\n  "made_up": true\n}\n'  # tonight's progress.json, in the stand-ins
STORED = b'{\n  "made_up": "stored"\n}\n'  # a stored first result, in the stand-ins
NOTE = note_key(NOW)  # the note of the night that stored it
LABELLED = {"note": NOTE, "model-build-id": BUILD, "commit": COMMIT}  # the metadata the night stores it with


def stored_once(text: bytes = STORED, metadata: dict[str, str] | None = None) -> MemoryRecordBucket:
    """A record bucket holding one stored result as the night writes it: its note first (v1), then the result (v2),
    locked, its metadata the night's labels unless `metadata` is given; its calls cleared."""
    bucket = MemoryRecordBucket()
    bucket.put_locked(NOTE, b'{"made_up": "note"}', retain_until(NOW))
    bucket.put_locked(RESULT_KEY, text, retain_until(NOW), LABELLED if metadata is None else metadata)
    bucket.ops.clear()
    return bucket


@pytest.fixture
def folders(tmp_path) -> tuple[Path, Path, Path]:
    """The model folder, the out folder and the work folder of a call, the work folder made."""
    work = tmp_path.resolve() / "work"
    work.mkdir()
    return work / "model", work / "out", work


# --- the stored result ---------------------------------------------------------------------------------------------

def test_no_version_means_no_result():
    bucket = MemoryRecordBucket()
    assert read_stored(bucket) is None
    assert bucket.ops == [("versions", RESULT_KEY), ("versions", GATE_MARKER)]


def test_one_version_is_read_and_its_id_checked():
    bucket = stored_once()
    found = read_stored(bucket)
    assert found == Stored(STORED, "v2")
    assert found.sha256 == hashlib.sha256(STORED).hexdigest()
    assert bucket.ops == [("versions", RESULT_KEY), ("read_current", RESULT_KEY), ("versions", NOTE)]


# --- check one: the gate's marker without a result -----------------------------------------------------------------

REMOVED = (f"{RESULT_KEY} has no version and no delete marker, but a version of {GATE_MARKER} is listed: unless the "
           "marker was put there by hand, the gate's email was accepted, so a result was stored, and the key now holds "
           "none: it was removed; the night stops before the frozen code runs")


def test_the_gates_marker_with_no_result_stops():
    """The result's one version deleted for good, as the console deletes it, after the gate's email: the key lists
    nothing, as before the gate, and the marker tells the two apart."""
    bucket = stored_once()
    bucket.put_new(GATE_MARKER, b'{"made_up": "marker"}')
    bucket.hand_delete_version(RESULT_KEY, "v2")
    bucket.ops.clear()
    with pytest.raises(StoredResultError) as raised:
        read_stored(bucket)
    assert str(raised.value) == REMOVED
    assert bucket.ops == [("versions", RESULT_KEY), ("versions", GATE_MARKER)]


def test_a_marker_deleted_by_hand_still_stops():
    """A plain delete puts a delete marker on top of the gate's marker, and a read of the current object then finds
    none; its version is still listed, so the removal is still seen. (The night's emails read the current object,
    src/recorder/handler.py, _due: there an absent marker means one more email, here a new "first" result.)"""
    bucket = MemoryRecordBucket()
    bucket.put_new(GATE_MARKER, b'{"made_up": "marker"}')
    bucket.hand_delete(GATE_MARKER)
    with pytest.raises(StoredResultError) as raised:
        read_stored(bucket)
    assert str(raised.value) == REMOVED


def test_a_marker_deleted_for_good_is_no_marker():
    """The limit, stated: a marker whose every version was deleted for good is no marker, and a delete marker left at
    its key is none either."""
    bucket = MemoryRecordBucket()
    bucket.put_new(GATE_MARKER, b'{"made_up": "marker"}')
    bucket.hand_delete(GATE_MARKER)
    bucket.hand_delete_version(GATE_MARKER, "v1")
    assert bucket.versions(GATE_MARKER) == ((), ("v2",))
    assert read_stored(bucket) is None


# --- check two: the night's labels ---------------------------------------------------------------------------------

def test_the_labels_are_the_ones_the_night_stores():
    """The three names the night stores the result with (src/recorder/handler.py), lower case as S3 gives them back."""
    assert LABELS == ("note", "model-build-id", "commit")
    assert all(label == label.lower() for label in LABELS)


def without(*labels: str) -> dict[str, str]:
    return {label: value for label, value in LABELLED.items() if label not in labels}


@pytest.mark.parametrize("metadata, named", [
    ({}, "note, model-build-id, commit"),
    (without("note"), "note"),
    (without("model-build-id"), "model-build-id"),
    (without("commit"), "commit"),
    (LABELLED | {"note": ""}, "note"),
    (LABELLED | {"model-build-id": ""}, "model-build-id"),
    (LABELLED | {"commit": ""}, "commit"),
    (without("note", "commit"), "note, commit"),
], ids=["none", "no note", "no build id", "no commit", "an empty note", "an empty build id", "an empty commit",
        "two missing"])
def test_a_result_without_the_nights_labels_stops(metadata, named):
    bucket = stored_once(metadata=metadata)
    with pytest.raises(StoredResultError) as raised:
        read_stored(bucket)
    assert str(raised.value) == (
        f"{RESULT_KEY} version v2 has no {named} in its metadata, where the night stores its result with note, "
        "model-build-id and commit, each a non-empty text: something other than the night put this version there; "
        "the night stops before the frozen code runs")
    assert bucket.ops == [("versions", RESULT_KEY), ("read_current", RESULT_KEY)]  # no note looked for


def test_a_label_that_is_not_text_stops():
    """S3 gives every metadata value as text; the stand-in can hold another."""
    bucket = stored_once(metadata=LABELLED | {"commit": 7})
    with pytest.raises(StoredResultError, match=re.escape("has no commit in its metadata")):
        read_stored(bucket)


NO_NOTE = (f"{RESULT_KEY} version v2 names the note {{note}}, which is no key under {NIGHTS} that the bucket holds: "
           "either something other than the night put this version there, or its note was deleted for good; the night "
           "stops before the frozen code runs")


@pytest.mark.parametrize("note", [
    note_key(NOW.replace(second=32)),  # under the nights, and never written
    NOTE[:-len(".json")],  # the start of a note's key: a listing by prefix would find the note
    GATE_MARKER,  # a key the bucket holds, outside the nights
    RESULT_KEY,  # the result's own key
    NIGHTS,  # the nights' prefix itself
], ids=["a note never written", "a prefix of a note", "the gate's marker", "the result itself", "the prefix itself"])
def test_a_note_label_naming_no_note_the_bucket_holds_stops(note):
    bucket = stored_once(metadata=LABELLED | {"note": note})
    bucket.put_new(GATE_MARKER, b'{"made_up": "marker"}')
    bucket.ops.clear()
    with pytest.raises(StoredResultError) as raised:
        read_stored(bucket)
    assert str(raised.value) == NO_NOTE.format(note=repr(note))
    assert bucket.ops[:2] == [("versions", RESULT_KEY), ("read_current", RESULT_KEY)]


def test_the_nights_own_result_whose_note_was_deleted_for_good_stops():
    """The function's own result, locked, its note's one version deleted for good: the message does not call it a
    hand's, since it is the night's."""
    bucket = stored_once()
    bucket.hand_delete_version(NOTE, "v1")
    assert bucket.history[RESULT_KEY][0].lock is not None  # the night's own, locked
    with pytest.raises(StoredResultError) as raised:
        read_stored(bucket)
    assert str(raised.value) == NO_NOTE.format(note=repr(NOTE))
    assert "or its note was deleted for good" in str(raised.value)


def test_a_note_deleted_by_hand_still_holds_its_version():
    """A plain delete puts a marker on top of the note; its locked version is still in the bucket, so the result's
    note is still held. What the night checks is the result's labels, not the notes."""
    bucket = stored_once()
    bucket.hand_delete(NOTE)
    assert read_stored(bucket) == Stored(STORED, "v2")


def test_a_hand_upload_before_the_gate_stops():
    bucket = MemoryRecordBucket()
    bucket.hand_put(RESULT_KEY, STORED)
    with pytest.raises(StoredResultError, match=re.escape("has no note, model-build-id, commit in its metadata")):
        read_stored(bucket)


def test_a_hand_upload_with_labels_copied_on_purpose_passes():
    """The limit, stated: the labels prove the night's hand only against a hand that does not copy them."""
    bucket = MemoryRecordBucket()
    bucket.put_locked(NOTE, b'{"made_up": "note"}', retain_until(NOW))
    bucket.hand_put(RESULT_KEY, STORED, LABELLED)
    assert read_stored(bucket) == Stored(STORED, "v2")


def _hand_put_over(bucket: MemoryRecordBucket) -> None:
    bucket.put_locked(RESULT_KEY, STORED, retain_until(NOW), LABELLED)
    bucket.hand_put(RESULT_KEY, b"by hand")


def _hand_delete_of(bucket: MemoryRecordBucket) -> None:
    bucket.put_locked(RESULT_KEY, STORED, retain_until(NOW), LABELLED)
    bucket.hand_delete(RESULT_KEY)


def _hand_delete_never_written(bucket: MemoryRecordBucket) -> None:
    bucket.hand_delete(RESULT_KEY)


@pytest.mark.parametrize("hand, counts", [
    (_hand_put_over, "2 versions and 0 delete markers"),
    (_hand_delete_of, "1 version and 1 delete marker"),
    (_hand_delete_never_written, "0 versions and 1 delete marker"),
], ids=["a hand_put over a stored result", "a hand_delete of it", "a hand_delete of a key never written"])
def test_more_than_one_version_or_a_delete_marker_stops(hand, counts):
    bucket = MemoryRecordBucket()
    hand(bucket)
    bucket.ops.clear()
    with pytest.raises(StoredResultError, match=re.escape(f"{RESULT_KEY} has {counts}")):
        read_stored(bucket)
    assert bucket.ops == [("versions", RESULT_KEY)]  # no read_current


@pytest.mark.parametrize("hand, said", [
    (lambda bucket: bucket.hand_put(RESULT_KEY, b"by hand"), "version v3, not the listed v2"),
    (lambda bucket: bucket.hand_delete(RESULT_KEY), "no current object"),
], ids=["a hand_put between the listing and the read", "a hand_delete between the listing and the read"])
def test_a_current_object_not_the_listed_version_stops(hand, said):
    bucket = stored_once()
    bucket.hooks[("read_current", RESULT_KEY)] = lambda: hand(bucket)
    with pytest.raises(StoredResultError, match=re.escape(said)):
        read_stored(bucket)
    assert bucket.ops == [("versions", RESULT_KEY), ("read_current", RESULT_KEY)]
    assert bucket.hooks == {}  # the hand acted


def test_a_key_beside_the_result_is_not_a_version_of_it():
    bucket = stored_once()
    bucket.hand_put(BESIDE, b"by hand")
    bucket.hand_put(BESIDE, b"by hand, again")
    bucket.hand_delete(BESIDE)
    assert read_stored(bucket) == Stored(STORED, "v2")


# --- the frozen call -----------------------------------------------------------------------------------------------

def test_the_call_passes_exactly_model_and_out(folders):
    model, out, work = folders
    calls = []
    call(fake_record(TEXT, calls=calls), model, out, work, None)
    assert [argv for argv, _, _ in calls] == [["--model", str(model), "--out", str(out)]]


def test_relative_folders_name_the_same_place(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    (root / "work").mkdir()
    monkeypatch.chdir(root)
    calls = []
    ran = call(fake_record(TEXT, calls=calls), Path("work/model"), Path("work/out"), Path("work"), STORED)
    [(argv, cwd, found)] = calls
    assert argv == ["--model", str(root / "work/model"), "--out", str(root / "work/out")]
    assert cwd == root / "work"
    assert found == STORED  # the frozen code met the stored result
    assert (root / "work/out/record-v1/result.json").read_bytes() == STORED
    assert ran == Ran(0, TEXT, STORED, False)


def test_the_call_runs_in_the_work_folder_and_restores_the_current_folder(folders, tmp_path, monkeypatch):
    model, out, work = folders
    elsewhere = tmp_path.resolve() / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    calls = []
    call(fake_record(TEXT, calls=calls), model, out, work, None)
    assert [cwd for _, cwd, _ in calls] == [work]
    assert Path.cwd() == elsewhere

    def broken(argv: list[str]) -> int:
        calls.append(Path.cwd())
        raise ValueError("the frozen code stopped")

    with pytest.raises(ValueError, match="the frozen code stopped"):
        call(broken, model, out, work, None)
    assert calls[-1] == work
    assert Path.cwd() == elsewhere

    # a process left in a folder that has since been removed goes back to the work folder's parent
    gone = tmp_path.resolve() / "gone"
    gone.mkdir()
    os.chdir(gone)
    shutil.rmtree(gone)
    call(fake_record(TEXT), model, out, work, None)
    assert Path.cwd() == work.parent


def test_the_stored_result_is_placed_where_the_frozen_code_reads_it(folders):
    model, out, work = folders
    calls = []
    ran = call(fake_record(TEXT, result=b"not placed", calls=calls), model, out, work, STORED)
    assert [found for _, _, found in calls] == [STORED]  # there before the frozen code ran
    assert (out / TAG / RESULT).read_bytes() == STORED
    assert ran.wrote_result is False
    assert ran.result == STORED
    assert ran.progress == TEXT


@pytest.mark.parametrize("code", [0, 1, 2, 3, None, True])
def test_exit_0_and_1_are_answers_and_any_other_fails(folders, code):
    if code in (0, 1) and code is not True:
        assert call(fake_record(TEXT, code=code), *folders, None) == Ran(code, TEXT, None, False)
    else:
        with pytest.raises(RecordError, match=re.escape(f"timeline.record returned {code!r}, not 0 or 1")):
            call(fake_record(TEXT, code=code), *folders, None)


def test_a_system_exit_from_the_frozen_code_is_a_record_error(folders, tmp_path, monkeypatch):
    elsewhere = tmp_path.resolve() / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    def parser_error(argv: list[str]) -> int:
        raise SystemExit(2)  # how argparse ends on a bad argument

    with pytest.raises(RecordError, match=re.escape("timeline.record ended with SystemExit(2)")):
        call(parser_error, *folders, None)
    assert Path.cwd() == elsewhere


def _writes_nothing(argv: list[str]) -> int:
    return 0


@pytest.mark.parametrize("record_main, said", [
    (_writes_nothing, f"wrote no {TAG}/{PROGRESS}"),
    (fake_record(b"not json"), "JSONDecodeError"),
    (fake_record(b"\xff"), "UnicodeDecodeError"),
], ids=["no file", "not json", "not UTF-8"])
def test_a_missing_or_unreadable_progress_fails(folders, record_main, said):
    with pytest.raises(RecordError, match=re.escape(said)) as raised:
        call(record_main, *folders, None)
    message = str(raised.value)
    assert "not json" not in message and "xff" not in message and "0xff" not in message
    assert raised.value.__cause__ is None and raised.value.__suppress_context__  # nor in the chained error


def test_a_result_written_tonight_must_be_tonights_progress(folders):
    with pytest.raises(RecordError, match=f"not the same bytes as its {PROGRESS}"):
        call(fake_record(TEXT, result=TEXT + b" "), *folders, None)
    shutil.rmtree(folders[1])
    assert call(fake_record(TEXT, result=TEXT), *folders, None) == Ran(0, TEXT, TEXT, True)


def test_no_record_error_names_the_text(folders):
    holding = result_text(None, {})  # a progress holding "row_cancelled": 217
    assert b'"row_cancelled": 217' in holding
    messages = []
    for record_main in (fake_record(b'{"row_cancelled": 217,'), fake_record(holding, result=result_text(GATE_AT, {}))):
        shutil.rmtree(folders[1], ignore_errors=True)
        with pytest.raises(RecordError) as raised:
            call(record_main, *folders, None)
        messages.append(str(raised.value))
    assert len(messages) == 2
    for message in messages:
        assert "row_cancelled" not in message and "217" not in message


def test_the_real_frozen_code_through_the_call(model_dir, tmp_path):
    root = tmp_path.resolve()
    assert main(["--model", str(model_dir), "--out", str(root / "direct")]) == 0
    assert not (root / "direct" / TAG / RESULT).exists()  # no test model reaches the gate
    direct = (root / "direct" / TAG / PROGRESS).read_bytes()

    def night(name: str, stored: bytes | None) -> Ran:
        work = root / name
        work.mkdir()
        return call(main, model_dir, work / "out", work, stored)

    assert night("none", None) == Ran(0, direct, None, False)
    assert night("same", direct) == Ran(0, direct, direct, False)
    assert night("differs", direct + b" ") == Ran(1, direct, direct + b" ", False)
    assert (root / "differs" / "out" / TAG / RESULT).read_bytes() == direct + b" "  # kept as it is
