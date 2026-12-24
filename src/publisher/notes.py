"""What the night keeps in its private state bucket, and the emails it sends (docs/nightly-site.md, section 5, the state
file and "The dated note"; section 8, "The email"; "My calls", 9 and 10; docs/forecast-model.md, "Decision night").

- `state/published.json`, written last on a good night but for a verdict's marker: the build published, the site
  code's fingerprint, the board time, the file count, the airlines waiting for a spoken name and those already emailed
  about. The first is written with `put_new`, every later one replaced only while it is the object just read
  (If-Match). A state this code did not write (not JSON, not an object, another format, a field missing, or one of
  another type than `state_body` writes) is a StateError, before anything is uploaded.
- `published/<UTC time>.json`, the dated note of each publish: written once with `put_new` (If-None-Match), never
  overwritten, never deleted. Its times are in the form timeline.record's --first-upload takes.
- `dry-run/<UTC time>.json`: a dry run's every file with its size, SHA-256 and content type, for the proof script; and,
  with the forecast's recipe on, each stored weather, chance or verdict file it was built from.
- Two kinds of email, beside the drill's. One when the waiting list gains a code; a code is recorded as emailed only
  after its email was accepted, and one that leaves the list and comes back emails again. The other once for each half's
  verdict on the forecast's new version, which asks nothing; what remembers that it went is a marker file
  (publisher.forecast_files), not the state.

Every time written here is timezone-aware UTC, to the second. The model's times are naive UTC: the caller marks them
with `.replace(tzinfo=timezone.utc)` before they reach this module, which refuses a naive time rather than guess its
zone.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Iterable, Sequence

from nightly.bucket import Bucket
from timeline import names, words

if TYPE_CHECKING:  # the nightly record's function imports this module too, and needs none of the trial
    from timeline.trial import Verdict

FORMAT = 1  # of the state file, the dated note and the dry run's file; a later format adds fields
STATE_KEY = "state/published.json"
NOTES = "published/"  # the dated notes, one per publish, written once
DRY_RUNS = "dry-run/"
KEY_TIME = "%Y%m%dT%H%M%SZ"  # a note's or a dry run's key, to the second
Z_TIME = "%Y-%m-%dT%H:%M:%SZ"  # --first-upload's form: "a UTC time ending in Z"
STATE_FIELDS = ("format", "model_build_id", "site_code_sha256", "board_time", "files", "names_waiting",
                "names_emailed")
NOTE_FIELDS = ("format", "published_at", "upload_began_at", "model_build_id", "board_time", "model_fingerprint",
               "site_code_sha256", "commit", "files", "bytes", "file_list_sha256")
FILE_FIELDS = ("key", "size", "sha256", "content_type")  # each file of a dry run, as publisher.site.SiteFile holds it
INPUT_FIELDS = FILE_FIELDS[:3]  # each stored file it was built from, as publisher.forecast_files.Item holds it


class StateError(Exception):
    """The state file is not one this code wrote: not JSON, not an object, another format, a field missing, or a field
    of another type than `state_body` writes."""


# --- times ---------------------------------------------------------------------------------------------------------

def utc_z(moment: datetime) -> str:
    """`moment` as "2026-12-11T02:03:12Z", to the second, the form timeline.record's --first-upload takes. ValueError
    unless `moment` is timezone-aware UTC: a naive time's zone is unknown, and an offset is not the form."""
    if moment.utcoffset() != timedelta(0):
        raise ValueError(f"{moment!r} is not a timezone-aware UTC time")
    return moment.strftime(Z_TIME)


def parse_z(text: str) -> datetime:
    """The aware UTC time `utc_z` wrote as `text`; ValueError for any other form. strptime alone would take unpadded
    fields ("2026-1-5T2:3:4Z"), so the time must also write back as `text`."""
    moment = datetime.strptime(text, Z_TIME).replace(tzinfo=timezone.utc)
    if utc_z(moment) != text:
        raise ValueError(f"{text!r} is not a UTC time in the form 2026-12-11T02:03:12Z")
    return moment


def _dumps(doc: dict) -> bytes:
    return json.dumps(doc, sort_keys=True, indent=2).encode()


# --- the state -----------------------------------------------------------------------------------------------------

def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)  # JSON's true is a bool, and True == 1


def _codes(value) -> bool:
    return isinstance(value, list) and all(isinstance(code, str) for code in value)


def _wrong_types(doc: dict) -> list[str]:
    """What is wrong with each field of a state, every field present, that is not of the type `state_body` writes. A
    field of another type need not raise where it is used: a string in names_emailed would be read letter by letter,
    and the airline it names emailed again. Checked at the read, such a state fails the night by name before the
    build, with the site as it was (docs/nightly-site-plan.md, Review Focus 3)."""
    wrong = [f"{field} is not a whole number" for field in ("format", "files") if not _whole(doc[field])]
    wrong += [f"{field} is not a string" for field in ("model_build_id", "site_code_sha256")
              if not isinstance(doc[field], str)]
    wrong += [f"{field} is not a list of airline codes" for field in ("names_waiting", "names_emailed")
              if not _codes(doc[field])]
    try:
        parse_z(doc["board_time"])
    except (TypeError, ValueError):
        wrong.append("board_time is not a UTC time such as 2026-12-10T07:46:45Z")
    return wrong


def read_state(state: Bucket) -> tuple[dict, str] | None:
    """The state file and its ETag, or None when there is none (the first night). StateError when it is not JSON, not
    a JSON object, of another format, lacks a field, or holds one of another type than `state_body` writes."""
    found = state.read(STATE_KEY)
    if found is None:
        return None
    raw, etag = found
    where = f"{STATE_KEY} in {state.name}"
    try:
        doc = json.loads(raw)
    except ValueError as err:  # not JSON, or not UTF-8
        raise StateError(f"{where} is not JSON: {err}") from err
    if not isinstance(doc, dict):
        raise StateError(f"{where} is not a JSON object")
    if doc.get("format") != FORMAT:
        raise StateError(f"{where} is of format {doc.get('format')!r}; this code reads and writes format {FORMAT}")
    missing = [field for field in STATE_FIELDS if field not in doc]
    if missing:
        raise StateError(f"{where} has no {', '.join(missing)}")
    wrong = _wrong_types(doc)
    if wrong:
        raise StateError(f"{where}: {'; '.join(wrong)}")
    return doc, etag


def state_body(model_build_id: str, site_code_sha256: str, board_time: datetime, files: int, names_waiting: list[str],
               names_emailed: list[str]) -> bytes:
    """The state file's bytes: JSON, keys sorted, the board time via `utc_z`."""
    return _dumps({"format": FORMAT, "model_build_id": model_build_id, "site_code_sha256": site_code_sha256,
                   "board_time": utc_z(board_time), "files": files, "names_waiting": list(names_waiting),
                   "names_emailed": list(names_emailed)})


def write_state(state: Bucket, body: bytes, etag: str | None) -> None:
    """The first state written new (`etag` None); a later one only while the state is still the object read with
    `etag`. ConditionFailed, from the bucket, when either condition fails."""
    if etag is None:
        state.put_new(STATE_KEY, body)
    else:
        state.replace(STATE_KEY, body, etag)


# --- the dated note ------------------------------------------------------------------------------------------------

def note_key(published_at: datetime) -> str:
    """"published/20261211T020312Z.json": the publish time in UTC, to the second."""
    utc_z(published_at)
    return NOTES + f"{published_at.strftime(KEY_TIME)}.json"


def note_body(published_at: datetime, upload_began_at: datetime, model_build_id: str, board_time: datetime,
              model_fingerprint: str, site_code_sha256: str, commit: str, files: int, bytes_: int,
              file_list_sha256: str) -> bytes:
    """The dated note's bytes: exactly NOTE_FIELDS, the times via `utc_z`. `published_at` is the moment the listing
    after the upload matched the build; `commit` is the one the function was deployed from."""
    return _dumps({"format": FORMAT, "published_at": utc_z(published_at), "upload_began_at": utc_z(upload_began_at),
                   "model_build_id": model_build_id, "board_time": utc_z(board_time),
                   "model_fingerprint": model_fingerprint, "site_code_sha256": site_code_sha256, "commit": commit,
                   "files": files, "bytes": bytes_, "file_list_sha256": file_list_sha256})


def write_note(state: Bucket, key: str, body: bytes) -> None:
    """The note written once: ConditionFailed, from the bucket, when the key is already there. It is never read,
    replaced or deleted."""
    state.put_new(key, body)


# --- the dry run ---------------------------------------------------------------------------------------------------

def dry_run_key(ran_at: datetime) -> str:
    """"dry-run/20261211T020312Z.json": the dry run's time in UTC, to the second."""
    utc_z(ran_at)
    return DRY_RUNS + f"{ran_at.strftime(KEY_TIME)}.json"


def dry_run_body(ran_at: datetime, model_build_id: str, model_fingerprint: str, site_code_sha256: str, commit: str,
                 board_time: datetime, files: Iterable[tuple[str, int, str, str]], file_list_sha256: str,
                 inputs: Iterable[tuple[str, int, str]] | None = None) -> bytes:
    """What a dry run built, for the proof script to compare with its own build: the build's fields, and every file
    as {"key", "size", "sha256", "content_type"}, in the order given. `inputs`, the stored files it was built from
    (publisher.forecast_files.Item), go in as {"key", "size", "sha256"}, an empty list too; None, for a build that reads
    none, leaves the field out."""
    doc = {"format": FORMAT, "ran_at": utc_z(ran_at), "model_build_id": model_build_id,
           "model_fingerprint": model_fingerprint, "site_code_sha256": site_code_sha256, "commit": commit,
           "board_time": utc_z(board_time), "file_list_sha256": file_list_sha256,
           "files": [dict(zip(FILE_FIELDS, file)) for file in files]}
    if inputs is not None:
        doc["inputs"] = [dict(zip(INPUT_FIELDS, item)) for item in inputs]
    return _dumps(doc)


# --- the email -----------------------------------------------------------------------------------------------------

def new_codes(waiting: Iterable[str], emailed: Iterable[str]) -> list[str]:
    """The codes waiting for a name tonight that no email has named yet, sorted."""
    return sorted(set(waiting) - set(emailed))


def emailed_after(waiting: Iterable[str], emailed: Iterable[str], sent: Iterable[str]) -> list[str]:
    """The codes the state records as emailed after tonight, sorted: those emailed before that still wait, and those
    whose email tonight was accepted. A code that left the list is dropped, so it emails again if it comes back."""
    return sorted((set(emailed) & set(waiting)) | set(sent))


def _flights(n: int) -> str:
    return f"{n:,} {'flight' if n == 1 else 'flights'}"


def email(new: Sequence[tuple[str, str, int, str]], waiting: Sequence[tuple[str, str, int, str]], board_time: datetime,
          model_build_id: str) -> tuple[str, str]:
    """The subject and body of the email that an airline needs a spoken name. `new` and `waiting` are rows of
    timeline.names.waiting(): (code, published name, counted flights, why); `new` the airlines no email has named
    yet, `waiting` the whole standing list. ValueError when `new` is empty: an email means "act"."""
    if not new:
        raise ValueError("no new airline: an email that names none asks nothing")
    if len(new) == 1:
        subject = "Will It Fly?: an airline needs a spoken name"
        opening = "The nightly site publish found an airline that now needs a spoken name:"
    else:
        subject = f"Will It Fly?: {len(new)} airlines need spoken names"
        opening = f"The nightly site publish found {len(new)} airlines that now need spoken names:"
    blocks = [f"{code}  {published}\n"
              f"  {_flights(counted)} with a known result; why: {why}.\n"
              f'  Until a name is added, a page that needs one says "{names.fallback(published)}".'
              for code, published, counted, why in new]
    standing = ", ".join(f"{code} ({published})" for code, published, _counted, _why in waiting)
    body = "\n\n".join([
        opening,
        *blocks,
        f"Every airline waiting for a name tonight: {standing}.",
        "What to do: add each name to SPOKEN_NAMES in src/timeline/names.py, read the pages it changes in a build on "
        "the Mac, then deploy with sh scripts/deploy_publish.sh ENABLED. The site keeps publishing meanwhile.",
        f'Board time {utc_z(board_time)}, model build {model_build_id}. docs/nightly-site.md, "The email".',
    ])
    return subject, body


# Each half as the verdict's email names it: "the new delay chance", "the chance of a delay".
HALF = {"delays": ("delay", "a delay"), "cancellations": ("cancellation", "being cancelled")}


def verdict_email(v: Verdict, other: Verdict | None, key: str) -> tuple[str, str]:
    """The subject and body of the email on a half's stored verdict; `other` is the other half's, None while it is
    undecided, and `key` the verdict's file. The words are the owner's (docs/forecast-model-words.md, "W-email"). They
    hold no count and no score. A later night sends the email when the first send failed, so it never says "tonight",
    and the model build and the commit are the verdict's own, not the sending night's."""
    [beside] = HALF.keys() - {v.half}
    (name, event), (other_name, _) = HALF[v.half], HALF[beside]
    result = "passed" if v.passed else "did not pass"

    def part(passed: bool) -> str:
        return "passed" if passed else "not passed"

    total = "passed, by being nearer than the first version's" if v.total == "nearer" else part(v.total == "fits")
    results = (f"The total: {total}. The average error: {part(v.error_lower)}. The highest chances: "
               f"{part(v.tenth_holds)}. The weather: {'stayed in' if v.weather_kept else 'left out'}.")
    if v.ahead == "level":
        results += " The two were level on average error."
    elif v.luck:
        leader = "new" if v.ahead == "model" else "first"
        results += f" The {leader} version's lead in average error could still be luck."

    if other is None:
        beside_it = f"The {other_name} chance is not decided yet."
    else:
        beside_it = f"The new {other_name} chance {'has passed' if other.passed else 'did not pass'} its test."
    if v.passed:
        changed = f"the chance of {event} on every flight page now comes from the new version. {beside_it}"
    else:
        changed = (f'"How this works" gives the result. The chance of {event} on the flight pages still comes from the '
                   f"first version. {beside_it} This version is finished. A new one needs a new tag, a new start and "
                   'the same bar (docs/forecast-model.md, "Trying again without fishing").')

    night = words.il_time(v.board_time)
    subject = (f"Will It Fly?: the new {name} chance {result} its test"
               + (", by the nearer total" if v.passed and v.total == "nearer" else ""))
    return subject, "\n\n".join([
        f"The test of the new {name} chance is decided: it {result}. The verdict is from the night of "
        f"{night.day} {night:%B %Y}. It is stored once and does not change.",
        results,
        f"What changed: {changed}",
        'Nothing waits for you. The figures and the table are on "How this works", under "The test of the new '
        'version".',
        f'Verdict file {key}, model build {v.model_build}, commit {v.commit}. docs/forecast-model.md, "Decision '
        'night".',
    ])


def drill_email(now: datetime) -> tuple[str, str]:
    """The drill's test email: it proves the address still gets the function's emails, and asks nothing."""
    return ("Will It Fly?: test email from the nightly site publish",
            f"A drill of the nightly site publish, {utc_z(now)}. This email only proves that the address still gets "
            f"the function's emails: nothing waits for you. docs/nightly-site.md, \"The email\".")
