"""The stored first result and the frozen call (docs/nightly-record.md, section 3, "Copy, then run" and "What the
function reads afterwards"; section 4, "So the function checks"; "The frozen record").

The stored result is read only when its key holds exactly one version and no delete marker, and the object read is
that version. It is copied where the frozen code looks for it; `timeline.record.main` is then called with the model
and out folders and nothing else, in the work folder, and its exit code and files are read back. The real `main` runs
here unpatched; every other `main` is a stand-in. Every text is made up.
"""
import hashlib
import os
import re
import shutil
from pathlib import Path

import pytest

from recorder.bucket import MemoryRecordBucket, retain_until
from recorder.frozen import PROGRESS, RESULT, Ran, RecordError, Stored, StoredResultError, call, read_stored
from recorder.notes import RESULT_KEY
from recorder_helpers import GATE_AT, NOW, fake_record, model_dir, result_text  # noqa: F401  (model_dir: a fixture)
from timeline.record import TAG, main

BESIDE = f"{RESULT_KEY}.bak"  # a hand's key that starts with the result's, so a listing by prefix holds it too
TEXT = b'{\n  "made_up": true\n}\n'  # tonight's progress.json, in the stand-ins
STORED = b'{\n  "made_up": "stored"\n}\n'  # a stored first result, in the stand-ins


def stored_once(text: bytes = STORED) -> MemoryRecordBucket:
    """A record bucket holding one stored result, as the night writes it, with its calls cleared."""
    bucket = MemoryRecordBucket()
    bucket.put_locked(RESULT_KEY, text, retain_until(NOW))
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
    assert bucket.ops == [("versions", RESULT_KEY)]


def test_one_version_is_read_and_its_id_checked():
    bucket = stored_once()
    found = read_stored(bucket)
    assert found == Stored(STORED, "v1")
    assert found.sha256 == hashlib.sha256(STORED).hexdigest()
    assert bucket.ops == [("versions", RESULT_KEY), ("read_current", RESULT_KEY)]


def _hand_put_over(bucket: MemoryRecordBucket) -> None:
    bucket.put_locked(RESULT_KEY, STORED, retain_until(NOW))
    bucket.hand_put(RESULT_KEY, b"by hand")


def _hand_delete_of(bucket: MemoryRecordBucket) -> None:
    bucket.put_locked(RESULT_KEY, STORED, retain_until(NOW))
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
    (lambda bucket: bucket.hand_put(RESULT_KEY, b"by hand"), "version v2, not the listed v1"),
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
    assert read_stored(bucket) == Stored(STORED, "v1")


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
