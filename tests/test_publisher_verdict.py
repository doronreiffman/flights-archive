"""Decision night (docs/forecast-model.md, "Decision night" and "What it must not give away";
docs/forecast-model-plan.md, Task 13): the night a half's test has closed takes its verdict, stores it once before the
first page goes up, shows what it says that same night, and emails the owner once; what each stop on the way leaves, and
that the next run mends it; and that nothing is said of a half before then.

Whole nights through handler.run, on in-memory buckets, with the real build on made-up models. A model here is the
tables `load` returns, handed to the night in place of the parquet files, except in the one test that goes from the raw
lists to a verdict. The bar is lowered to eight delayed (cancelled) flights and no days, except where the test is of the
real one. Nothing here calls the weather service."""
from __future__ import annotations

import ast
import functools
import gzip
import json
import logging
import re
import traceback
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import model.build
import timeline.build
from counting_helpers import board
from model_helpers import cut_archive, row, write_receipt, write_snapshot
from nightly.bucket import ConditionFailed, MemoryBucket
from publisher import forecast_files, handler, notes
from publisher.bucket import MemorySiteBucket
from publisher.forecast_files import WeatherFailed, fetch_inputs, told_key
from publisher.handler import StageError
from publisher_helpers import ADDRESS, BUILD, COMMIT, NOW, OFF, STATE_BUCKET, config, model_bucket, small_model
from test_forecast_build import CANCELLED, ON
from test_forecast_files import changed
from test_forecast_free_rules import verdict as made_up
from test_forecast_pooled import AIRPORT
from test_forecast_trial import MISFITS, NOON, archive, cancelled, chance_file, other
from test_publisher_forecast import CHANCES, PLACES, RUN, Service, bad, never, places  # noqa: F401  (a fixture)
from test_publisher_handler import (NOTE, SECOND, STATE, SUMMARY_KEYS, World, next_build, prime_state, site_writes,
                                    state_doc)
from test_timeline_check import A_PASS, A_START, NO_PASS, NO_START
from test_timeline_flights import first, flight, then
from timeline import airports, blend, chances, check, forecast, inputs, pooled, sentences, trial, words
from timeline.chances import InputError, Three
from timeline.inputs import chances_key, verdict_key, weather_body, weather_key
from timeline.recipe import HALVES, LIMITS, Recipe
from timeline.trial import Scored
from timeline.weather import Flag

MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
LAST = datetime(2026, 12, 11, 1, 30)  # the newest list of a night at NOW
START = datetime(2026, 12, 1, 22)  # a made-up start of the test: 2 December, 00:00 in Israel
STARTED = Recipe(ON.weights, LIMITS, START)
DUE = datetime(2026, 12, 7, 6)  # when the first scored flight is due, the last a day later: all closed by LAST
WRITTEN = datetime(2026, 12, 6, 2, 0, 5)  # when their chances were stored: the last night before their 24-hour points
OLD = chances_key(WRITTEN)
DELAYS, CANCELLATIONS = (verdict_key(half) for half in HALVES)
TOLD = {half: f"state/told-forecast-v1-{half}.json" for half in HALVES}
WEATHER = "weather/20261210T1200Z.json.gz"  # the run a night with LAST reads
LH100 = "flight/LH100-D.html"  # the one page with a day ahead
LATER = lambda: NOW + 5 * MINUTE  # noqa: E731  (a second run of the same night)
NEWER = "89abcdef" * 5  # a commit deployed after COMMIT
build = functools.partial(timeline.build.build, check_sentences=False, recipe=STARTED)

# A half's chance from the blend, the model and the model without its weather number, for a flight that was delayed (or
# cancelled) and for one that was not.
KEPT = Three(0.5, 0.75, 0.625), Three(0.5, 0.25, 0.375)  # passes, with the weather
DROPPED = Three(0.5, 0.625, 0.75), Three(0.5, 0.375, 0.25)  # passes, without it
FAILS = Three(0.5, 0.25, 0.125), Three(0.5, 0.75, 0.875)
FAILS_DROPPED = Three(0.5, 0.125, 0.25), Three(0.5, 0.875, 0.75)


# --- a made-up model and its stored chances ------------------------------------------------------------------------

def made_model(late: int = 8, on_time: int = 8, cancelled: int = 8,
               last: datetime = LAST, due: datetime = DUE) -> tuple[list[dict], list[dict], list[dict]]:
    """LH 100's 14 flights of 24 to 30 November, first listed before the start, two of them an hour late and two
    cancelled, so that there is a chance to give; `on_time` flights of LOT, `late` of El Al, an hour late each, and
    `cancelled` of Israir, all first listed on the 4th and due a few minutes apart from `due` and a day later in
    turn, in that order; and LH 100 again 30 hours after LAST. The newest list is from `last`."""
    table, obs = [], []

    def add(fid: str, sched: datetime, since: datetime, **kw) -> dict:
        f = flight(fid, sched + 2 * HOUR, airport="ATH", city_en="ATHENS", first_seen_at=since,
                   canceled_at_first_sight=False, **kw)  # Israel time, UTC+2
        table.append(f)
        obs.append(first(f, observed_at=since) | {"sched_utc": sched, "est_utc": sched})
        return obs[-1]

    def an_hour_late(sched: datetime, yes: bool) -> dict:
        return {"est_local_final": sched + 2 * HOUR + timedelta(minutes=60 if yes else 0)}

    for n in range(14):
        sched = datetime(2026, 11, 24, 6) + n * 12 * HOUR
        ended = CANCELLED if n in (3, 10) else an_hour_late(sched, n in (5, 8))
        add(f"past {n}", sched, sched - 60 * HOUR, airline="LH", flight_no="100", **ended)
    listed = datetime(2026, 12, 4, 12)
    for place, (airline, many) in enumerate((("LO", on_time), ("LY", late), ("IZ", cancelled))):
        for n in range(many):
            sched = due + n % 2 * DAY + (3 * n + place) * MINUTE
            how = CANCELLED if airline == "IZ" else an_hour_late(sched, airline == "LY")
            seen = add(f"{airline} {n}", sched, listed, airline=airline, flight_no=str(200 + n), **how)
            if airline == "IZ":
                obs.append(then(seen, sched - 10 * HOUR, status="CANCELED"))
    add("ahead", LAST + 30 * HOUR, listed, airline="LH", flight_no="100", outcome="open", last_seen_at=last)
    return table, obs, board((datetime(2026, 11, 20), last))


def old_chances(delays: tuple[Three, Three] = KEPT, cancellations: tuple[Three, Three] = KEPT) -> bytes:
    """The chance file of the night before the scored flights' 24-hour points."""
    ids = [f"{airline} {n}" for airline in ("LY", "LO", "IZ") for n in range(8)]
    return chance_file(WRITTEN, {fid: delays[not fid.startswith("LY")] for fid in ids},
                       {fid: cancellations[not fid.startswith("IZ")] for fid in ids}, recipe=STARTED)


@pytest.fixture
def bars(monkeypatch):
    """Lowers a half's bar to so many flights and no days; the other half's stays."""
    def lower(**counts: int) -> None:
        for half, count in counts.items():
            monkeypatch.setitem(trial.NEED, half, (0, count))
    return lower


@pytest.fixture
def lists(monkeypatch):
    """Hands the night these tables in place of the ones it downloaded."""
    def hand(tables: tuple) -> None:
        for module in (timeline.build, forecast_files):
            monkeypatch.setattr(module, "load", lambda model_dir: tables)
    return hand


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory) -> Path:
    return small_model(tmp_path_factory.mktemp("small"))


@pytest.fixture
def world(tmp_path, model_dir, lists) -> World:
    """The night at NOW, with the scored flights' chances stored; the bar is the real one until a test lowers it."""
    lists(made_model())
    return World(config(tmp_path), model_bucket(model_dir), MemorySiteBucket(),
                 MemoryBucket(STATE_BUCKET, {OLD: old_chances()}))


def night(world: World, fetch=None, build=build, recipe: Recipe = STARTED, **kw) -> dict:
    return world.night(build, fetch=fetch or Service(), recipe=recipe, **kw)


def ended(summary: dict) -> tuple[str, str, str]:
    """What the summary says of the two halves and of the email."""
    return tuple(summary["forecast"][name] for name in (*HALVES, "verdict_email"))


def subjects(world: World) -> list[str]:
    return [subject.removeprefix("Will It Fly?: the new ") for subject, _ in world.mails]


def figures_in(page: bytes, block: str) -> list[str]:
    """The chances a page shows in its first `block`, the cancellation first."""
    part = page.decode()[page.decode().index(block):]
    return [figure.split("<")[0] for figure in part[:part.index("</div>")].split('<b class="n">')[1:]]


# --- the order of the night ----------------------------------------------------------------------------------------

def test_the_order_of_a_decision_night(world, bars):  # noqa: F811
    bars(delays=8, cancellations=8)
    ops = world.state.ops = world.site.ops = []  # one list for both buckets, the build and the emails

    def building(*args):
        ops.append(("build", ""))
        return build(*args)

    def mailer(subject: str, body: str) -> None:
        ops.append(("email", subject))
        world.mails.append((subject, body))

    summary = night(world, build=building, mailer=mailer)
    assert summary["action"] == "published" and list(summary) == SUMMARY_KEYS
    assert ended(summary) == ("passed", "passed", "sent: delays; sent: cancellations")
    puts = [i for i, (op, _) in enumerate(ops) if op == "put"]
    assert len(puts) == summary["files"]["total"] > 10
    assert ops[:puts[0]] == [
        ("read", STATE), ("read", DELAYS), ("read", CANCELLATIONS), ("read", WEATHER), ("put_new", WEATHER),
        ("list", "weather/"), ("list", "chances/"), *(op for op in ops if op[0] == "download"), ("build", ""),
        ("list", ""), ("put_new", CHANCES), ("put_new", DELAYS), ("put_new", CANCELLATIONS)]
    assert ops[puts[-1]:] == [
        ("put", "index.html"), ("list", ""), ("put_new", NOTE), ("put_new", STATE),
        ("email", "Will It Fly?: the new delay chance passed its test"), ("put_new", TOLD["delays"]),
        ("email", "Will It Fly?: the new cancellation chance passed its test"), ("put_new", TOLD["cancellations"])]
    assert world.pings[-1] == (ADDRESS, json.dumps(summary))
    for half, key in zip(HALVES, (DELAYS, CANCELLATIONS)):
        stored = trial.read_verdict(world.state.objects[key])
        assert (stored.half, stored.board_time, stored.happened, stored.passed) == (half, LAST, 8, True)
        assert (stored.model_build, stored.commit) == (BUILD, COMMIT)
        assert json.loads(world.state.objects[TOLD[half]]) == {"format": 1, "verdict": key}
        assert told_key(half) == TOLD[half]
    # what was sent is the email on the verdict as stored
    both = {half: trial.read_verdict(world.state.objects[verdict_key(half)]) for half in HALVES}
    assert world.mails == [notes.verdict_email(both["delays"], both["cancellations"], DELAYS),
                           notes.verdict_email(both["cancellations"], both["delays"], CANCELLATIONS)]


# --- the table of stops --------------------------------------------------------------------------------------------

def no_send(world: World):
    """A mailer whose first send fails."""
    left = [RuntimeError("stopped here")]

    def mailer(subject: str, body: str) -> None:
        if left:
            raise left.pop()
        world.mails.append((subject, body))
    return mailer


STOPS = {  # the last thing done -> (where the next step fails, what is stored by then, the emails sent in both runs)
    "the build": (("site", "list", ""), {WEATHER}, 1),
    "the chance file": (("state", "put_new", DELAYS), {WEATHER, CHANCES}, 1),
    "the verdict": ("clock", {WEATHER, CHANCES, DELAYS}, 1),
    "the upload": (("state", "put_new", STATE), {WEATHER, CHANCES, DELAYS, NOTE}, 1),
    "the state": ("mailer", {WEATHER, CHANCES, DELAYS, NOTE, STATE}, 1),
    "the email": (("state", "put_new", TOLD["delays"]), {WEATHER, CHANCES, DELAYS, NOTE, STATE}, 2),
    "the marker": (None, {WEATHER, CHANCES, DELAYS, NOTE, STATE, TOLD["delays"]}, 1)}


def a_day_later(world: World, lists, newest: datetime = LAST + DAY) -> datetime:
    """The next scheduled night: another build, its newest list from `newest`, and since then a deploy of other code.
    Returns its time."""
    lists(made_model(last=newest))
    next_build(world.models)
    world.cfg = replace(world.cfg, commit=NEWER)
    return NOW + DAY


@pytest.mark.parametrize("mended_by", ["a second run", "the next night"])
@pytest.mark.parametrize("after", STOPS)
def test_each_stop_around_a_verdict(world, bars, lists, after, mended_by):  # noqa: F811
    bars(delays=8)
    where, stored, emails = STOPS[after]
    times, mailer = [NOW] * 4, no_send(world) if where == "mailer" else None
    if where == "clock":  # its third reading is the upload's start, before the first page
        times[2] = NOW.replace(tzinfo=None)

        def reading():
            now = times.pop(0)
            if now.tzinfo is None:
                raise RuntimeError("stopped here")
            return now
    else:
        reading = lambda: NOW  # noqa: E731
        if isinstance(where, tuple):
            bucket, op, key = where
            getattr(world, bucket).fail[(op, key)] = [RuntimeError("stopped here")]

    if after in ("the state", "the marker"):  # a failed send fails no night
        assert night(world, clock=reading, mailer=mailer)["action"] == "published"
    else:
        with pytest.raises(RuntimeError, match="stopped here"):
            night(world, clock=reading)
        assert world.pings[-1] == (f"{ADDRESS}/fail", "RuntimeError: stopped here")
    assert set(world.state.objects) == {OLD, *stored}
    assert bool(world.site.objects) == (NOTE in stored)
    before = world.state.objects.get(DELAYS)

    newer, clock = mended_by == "the next night", LATER
    if newer:
        clock = lambda now=a_day_later(world, lists): now  # noqa: E731
    second = night(world, clock=clock)
    assert second["action"] == ("published" if newer or STATE not in stored else "unchanged")
    assert ended(second) == ("passed", "not decided", "none" if after == "the marker" else "sent: delays")
    assert len(world.mails) == emails and len(set(world.mails)) == 1
    verdict = world.state.objects[DELAYS]
    assert before in (None, verdict)  # its bytes never change
    # it says which night took it, and so does its email, whichever night sends that
    taken_by = (SECOND, NEWER, LAST + DAY) if newer and before is None else (BUILD, COMMIT, LAST)
    v = trial.read_verdict(verdict)
    assert (v.model_build, v.commit, v.board_time) == taken_by and v.happened == 8
    assert world.mails[-1] == notes.verdict_email(v, None, DELAYS)
    assert [key for key in world.state.objects if key.startswith("chances/verdicts/")] == [DELAYS]
    assert world.site.objects["index.html"] and TOLD["delays"] in world.state.objects
    published = (CHANCES in stored) + (second["action"] == "published")  # the runs that stored a chance file
    assert len([key for key in world.state.objects if key.startswith("chances/2")]) == 1 + published

    # and once all is done, nothing more
    objects, emailed = dict(world.state.objects), list(world.mails)
    third = night(world, never, clock=clock)
    assert (third["action"], *ended(third)) == ("unchanged", "passed", "not decided", "none")
    assert (world.state.objects, world.mails) == (objects, emailed)


def test_a_retried_email_names_the_build_its_verdict_was_taken_on(world, bars, lists):  # noqa: F811
    """The send is refused, and the next night, with a newer build of the same lists and another commit, sends it. No
    page reads which build a verdict came from: the two nights' pages are the same bytes."""
    bars(delays=8)
    assert ended(night(world, mailer=no_send(world)))[2] == "failed: RuntimeError"
    pages, verdict = dict(world.site.objects), world.state.objects[DELAYS]
    summary = night(world, clock=lambda now=a_day_later(world, lists, newest=LAST): now)
    assert (summary["action"], summary["model_build_id"], summary["commit"]) == ("published", SECOND, NEWER)
    assert ended(summary)[2] == "sent: delays" and world.site.objects == pages
    assert world.state.objects[DELAYS] == verdict
    [(subject, text)] = world.mails
    assert subject == "Will It Fly?: the new delay chance passed its test"
    assert "The verdict is from the night of 11 December 2026." in text
    assert text.endswith(f"Verdict file {DELAYS}, model build {BUILD}, commit {COMMIT}. docs/forecast-model.md, "
                         "\"Decision night\".")
    assert SECOND not in text and NEWER not in text


def test_a_marker_already_there_is_no_fault(world, bars):  # noqa: F811
    """Another run told the owner meanwhile: what this night would write stands."""
    bars(delays=8)
    world.state.hooks[("put_new", TOLD["delays"])] = lambda: world.state.force(TOLD["delays"], b"another run's")
    summary = night(world)
    assert summary["action"] == "published" and ended(summary)[2] == "sent: delays"
    assert world.pings[-1] == (ADDRESS, json.dumps(summary))
    assert world.state.objects[TOLD["delays"]] == b"another run's"
    assert ended(night(world, clock=LATER))[2] == "none"


def test_two_verdicts_on_one_night_go_their_own_ways(world, bars, caplog):  # noqa: F811
    """A stop between the two stores one, and the next run follows it and takes the other. One half's failed send, or a
    marker that cannot be written, never keeps the other's email back."""
    bars(delays=8, cancellations=8)
    world.state.fail[("put_new", CANCELLATIONS)] = [RuntimeError("stopped between the two")]
    with pytest.raises(RuntimeError, match="between the two"):
        night(world)
    first_one = world.state.objects[DELAYS]
    assert CANCELLATIONS not in world.state.objects and world.site.objects == {} and world.mails == []

    # the delays' marker fails, which the night says at its end; the cancellations' email has gone out all the same
    world.state.fail[("put_new", TOLD["delays"])] = [RuntimeError("no marker for the delays")]
    with pytest.raises(RuntimeError, match="no marker for the delays"):
        night(world, clock=LATER)
    assert world.state.objects[DELAYS] == first_one and CANCELLATIONS in world.state.objects
    assert subjects(world) == ["delay chance passed its test", "cancellation chance passed its test"]
    assert STATE in world.state.objects and TOLD["cancellations"] in world.state.objects
    assert TOLD["delays"] not in world.state.objects
    [line] = [message for message in caplog.messages if "marker not written" in message]
    assert "delays" in line and "no marker for the delays" in line

    summary = night(world, clock=LATER)
    assert (summary["action"], *ended(summary)) == ("unchanged", "passed", "passed", "sent: delays")
    assert subjects(world)[2:] == ["delay chance passed its test"]


def test_one_halfs_failed_send_leaves_the_others(world, bars):  # noqa: F811
    bars(delays=8, cancellations=8)
    summary = night(world, mailer=no_send(world))
    assert ended(summary) == ("passed", "passed", "failed: RuntimeError; sent: cancellations")
    assert subjects(world) == ["cancellation chance passed its test"]
    assert set(TOLD.values()) & set(world.state.objects) == {TOLD["cancellations"]}
    assert ended(night(world, clock=LATER)) == ("passed", "passed", "sent: delays")


def test_an_email_that_waits_and_tonights_go_in_the_halves_order(world, bars):  # noqa: F811
    """So a summary that says one failed and one was sent says which."""
    bars(delays=8)
    stored(world.state, "cancellations", passed=False)
    summary = night(world, mailer=no_send(world))
    assert ended(summary) == ("passed", "failed", "failed: RuntimeError; sent: cancellations")
    assert subjects(world) == ["cancellation chance did not pass its test"]


def test_a_marker_that_fails_on_a_third_night_without_weather(world, bars, caplog):  # noqa: F811
    """Two faults at one night's end: the night fails with the marker's, and the log and its figures have both."""
    bars(delays=8)
    for run_ in (datetime(2026, 12, 8, 12), datetime(2026, 12, 9, 12)):
        world.state.force(weather_key(run_), bad(run_))
    world.state.fail[("put_new", TOLD["delays"])] = [RuntimeError("no marker")]
    caplog.set_level(logging.INFO)
    with pytest.raises(RuntimeError, match="no marker"):
        night(world, Service(*PLACES))
    [figures] = [json.loads(message) for message in caplog.messages if message.startswith("{")]
    assert figures["forecast"]["weather_failed_in_a_row"] == 3 and ended(figures)[2] == "sent: delays"


# --- the email -----------------------------------------------------------------------------------------------------

def test_what_speaks_of_the_owners_email_says_there_are_two_kinds():
    template = (Path(__file__).parent.parent / "publish-stack" / "template.yaml").read_text(encoding="utf-8")
    prompt, topic = template.index("  AlertEmail:"), template.index("  PublishTopic:")
    for said in (handler.__doc__, notes.__doc__, template[prompt:prompt + 400], template[topic - 500:topic]):
        assert "two kinds of email" in " ".join(said.replace("#", " ").split()).lower()


def stored(state: MemoryBucket, half: str, **changes) -> bytes:
    """A made-up verdict put in the bucket; its bytes."""
    body = trial.body(made_up(half, **changes))
    state.force(verdict_key(half), body)
    return body


def follows_a_verdict(root: Path, patch: pytest.MonkeyPatch) -> World:
    """A published night whose pages change with its stored files, for the tests of the scripts that build a site again
    from them: made_model in place of every downloaded one while `patch` lasts, and a stored pass of the delays, by
    which every flight page gives the new version's chance of a delay and its line."""
    for module in (timeline.build, forecast_files):
        patch.setattr(module, "load", lambda model_dir: made_model())
    for code, position in PLACES.items():
        patch.setitem(airports.POSITIONS, code, position)
    world = World(config(root), model_bucket(small_model(root)), MemorySiteBucket(),
                  MemoryBucket(STATE_BUCKET, {OLD: old_chances()}))
    stored(world.state, "delays")
    assert night(world)["action"] == "published" and b"<b>Delay:</b> Worked out" in world.site.objects[LH100]
    return world


def test_an_unchanged_run_sends_a_waiting_verdicts_email(world):  # noqa: F811
    prime_state(world.state)
    body = stored(world.state, "cancellations", passed=False, error_lower=False)
    stored(world.state, "delays")
    world.state.force(TOLD["delays"], b"{}")  # this one was told
    before = dict(world.state.objects)
    summary = night(world, never, build=never)
    assert (summary["action"], *ended(summary)) == ("unchanged", "passed", "failed", "sent: cancellations")
    assert summary["forecast"]["weather"] is None and list(summary) == SUMMARY_KEYS
    assert world.mails == [notes.verdict_email(trial.read_verdict(body), made_up("delays"), CANCELLATIONS)]
    assert world.site.ops == []
    assert world.state.ops == [("read", STATE), ("read", DELAYS), ("read", CANCELLATIONS), ("read", TOLD["delays"]),
                               ("read", TOLD["cancellations"]), ("put_new", TOLD["cancellations"])]
    assert {key: value for key, value in world.state.objects.items() if key != TOLD["cancellations"]} == before
    assert world.pings[-1] == (ADDRESS, json.dumps(summary))


def test_an_unchanged_run_tells_of_both_verdicts_though_a_marker_fails(world):  # noqa: F811
    """As on a night that publishes: both emails go out, and the marker the bucket refused fails the run at its end."""
    prime_state(world.state)
    stored(world.state, "delays")
    stored(world.state, "cancellations", passed=False)
    world.state.fail[("put_new", TOLD["delays"])] = [RuntimeError("no marker")]
    with pytest.raises(RuntimeError, match="no marker"):
        night(world, never, build=never)
    assert world.pings[-1] == (f"{ADDRESS}/fail", "RuntimeError: no marker")
    assert subjects(world) == ["delay chance passed its test", "cancellation chance did not pass its test"]
    assert set(TOLD.values()) & set(world.state.objects) == {TOLD["cancellations"]}

    summary = night(world, never, build=never)
    assert (summary["action"], *ended(summary)) == ("unchanged", "passed", "failed", "sent: delays")
    assert subjects(world)[2:] == ["delay chance passed its test"]


@pytest.mark.parametrize("recipe, reads", [(ON, []), (STARTED, [("read", DELAYS), ("read", CANCELLATIONS)])],
                         ids=["no start", "a start"])
def test_the_verdicts_are_read_only_once_there_is_a_start(world, recipe, reads):  # noqa: F811
    prime_state(world.state)
    if recipe is ON:  # a stored verdict that no night without a start may follow, or even read
        world.state.force(DELAYS, b"not a verdict")
    summary = night(world, never, build=never, recipe=recipe)
    assert world.state.ops == [("read", STATE), *reads] and world.mails == []
    assert ended(summary) == ("not decided", "not decided", "none")


@pytest.mark.parametrize("mode", ["publish", "dry_run"])
def test_with_no_start_nothing_is_scored(world, bars, monkeypatch, mode):  # noqa: F811
    """A rehearsal: the chances are stored, and the test's one function is never asked."""
    bars(delays=1, cancellations=1)
    monkeypatch.setattr(trial, "decide", never)
    summary = night(world, build=functools.partial(build, recipe=ON), recipe=ON, mode=mode)
    assert ended(summary) == ("not decided", "not decided", "none") and world.mails == []


def test_a_failed_send_does_not_fail_the_night(world, bars, caplog):  # noqa: F811
    def refused(subject: str, body: str) -> None:
        raise ConnectionError("SNS refused the message")

    bars(delays=8)
    summary = night(world, mailer=refused)
    assert summary["action"] == "published" and ended(summary)[2] == "failed: ConnectionError"
    assert "the email on the verdict on delays failed: SNS refused the message" in caplog.text
    assert TOLD["delays"] not in world.state.objects and state_doc(world.state)["model_build_id"] == BUILD
    assert world.pings[-1] == (ADDRESS, json.dumps(summary))
    assert ended(night(world, mailer=refused, clock=LATER))[2] == "failed: ConnectionError"  # and on an unchanged run
    assert TOLD["delays"] not in world.state.objects
    assert ended(night(world, clock=LATER))[2] == "sent: delays"


@pytest.mark.parametrize("mode", ["publish", "dry_run"])
@pytest.mark.parametrize("when", ["tonight's", "one that waits"])
def test_a_fault_in_the_emails_words_stops_the_night_before_the_upload(world, bars, monkeypatch, mode,  # noqa: F811
                                                                       when):
    def broken(*args):
        raise KeyError("a fault in the words")

    if when == "tonight's":
        bars(delays=8)
    else:
        stored(world.state, "delays")
    monkeypatch.setattr(notes, "verdict_email", broken)
    before = set(world.state.objects)
    with pytest.raises(KeyError, match="a fault in the words"):
        night(world, mode=mode)
    assert world.site.ops == [] and world.mails == []
    assert set(world.state.objects) - before <= {WEATHER}  # no chance file and no verdict either


# --- the verdict that stands ---------------------------------------------------------------------------------------

def test_a_dry_run_on_decision_night_shows_the_verdict_and_stores_nothing(world, bars):  # noqa: F811
    bars(delays=8, cancellations=8)
    summary = night(world, never, mode="dry_run")
    assert (summary["action"], *ended(summary)) == ("dry_run", "passed", "passed", "none")
    assert set(world.state.objects) == {OLD, summary["dry_run"]} and world.mails == []
    assert site_writes(world.site) == []


def test_a_verdict_of_the_wrong_name_or_form_stops_the_night(world):  # noqa: F811
    unnamed = [made_up("delays", **missing) for missing in ({"model_build": None}, {"commit": None},
                                                            {"model_build": ""}, {"commit": ""})]
    for body in (b"not a verdict", trial.body(made_up("cancellations")), trial.body(made_up("delays", version="v0")),
                 *map(trial.body, unnamed)):
        world.state.force(DELAYS, body)
        for primed in (False, True):
            if primed:
                prime_state(world.state)
            with pytest.raises(InputError, match="the stored verdict of forecast-v1 on delays") as stop:
                night(world, never, build=never)
            assert (str(stop.value) == "the stored verdict of forecast-v1 on delays does not say which model build and "
                    "commit it was taken on") == (body in map(trial.body, unnamed))
        del world.state.objects[STATE]
    assert world.site.ops == [] and world.mails == []


def test_a_verdict_stored_meanwhile_stops_the_night(world, bars):  # noqa: F811
    """Another run's stands: this night, whose pages follow its own, never reaches the site, and the next one follows
    the stored one."""
    bars(delays=8)
    theirs = trial.body(made_up("delays", passed=False))
    world.state.hooks[("put_new", DELAYS)] = lambda: world.state.force(DELAYS, theirs)
    with pytest.raises(ConditionFailed, match=DELAYS):
        night(world)
    assert site_writes(world.site) == [] and world.mails == [] and world.state.objects[DELAYS] == theirs
    assert ended(night(world, clock=LATER)) == ("failed", "not decided", "sent: delays")
    assert world.state.objects[DELAYS] == theirs


@pytest.mark.parametrize("change", ["the chance file", "the model"])
def test_a_second_run_the_same_day_keeps_the_stored_verdict(world, bars, lists, change):  # noqa: F811
    bars(delays=8)
    assert ended(night(world))[0] == "passed"
    body = world.state.objects[DELAYS]
    if change == "the chance file":
        world.state.force(OLD, old_chances(delays=FAILS))
    else:  # one flight that was late is on time after all: eight no longer were
        lists(made_model(late=7, on_time=9))
    fresh = World(replace(world.cfg, work_dir=world.work.parent / "fresh"), world.models, MemorySiteBucket(),
                  MemoryBucket(STATE_BUCKET, {OLD: world.state.objects[OLD]}))
    assert ended(night(fresh))[0] == ("failed" if change == "the chance file" else "not decided")

    prime_state(world.state, code="0" * 64)  # as after a deploy: the same model, built and published again
    second = night(world, clock=LATER)
    assert (second["action"], *ended(second)) == ("published", "passed", "not decided", "none")
    assert world.state.objects[DELAYS] == body and world.state.ops.count(("put_new", DELAYS)) == 1
    assert len(world.mails) == 1


CANCEL, DELAY = Three(0.11, 0.22, 0.33), Three(0.44, 0.55, 0.66)  # every chance of the page in the next test


@pytest.mark.parametrize("given, figure", [(KEPT, "model"), (DROPPED, "plain"), (FAILS, "blend"),
                                           (FAILS_DROPPED, "blend")],
                         ids=["a pass", "a pass without the weather", "a fail", "a fail without the weather"])
@pytest.mark.parametrize("half", HALVES)
def test_the_site_follows_the_verdict_that_night(world, bars, monkeypatch, half, given, figure):  # noqa: F811
    bars(**{half: 8})
    world.state.force(OLD, old_chances(**{half: given}))
    real = forecast.work_out

    def told_apart(*args) -> forecast.Result:
        result = real(*args)
        return replace(result, days={fid: replace(day, cancel=dict.fromkeys(day.cancel, CANCEL), delay=DELAY)
                                     for fid, day in result.days.items()})

    monkeypatch.setattr(forecast, "work_out", told_apart)
    monkeypatch.setattr(chances, "next_chance", lambda half, *args: CANCEL if half == "cancellations" else DELAY)
    slots = dict.fromkeys(HALVES, "blend") | {half: figure}
    shown = [f"{getattr(CANCEL, slots['cancellations']):.0%}", f"{getattr(DELAY, slots['delays']):.0%}"]
    summary = night(world)
    page = world.site.objects[LH100]
    assert figures_in(page, '<div class="pair"') == figures_in(page, '<div class="none-ahead"') == shown
    assert ended(summary)[HALVES.index(half)] == ("failed" if figure == "blend" else "passed")
    # and the next night, which reads the stored one, shows the same
    prime_state(world.state, code="0" * 64)
    world.site.objects.clear()
    night(world, clock=LATER)
    assert world.site.objects[LH100] == page


def test_the_nights_own_files_change_none_of_its_pages(world, bars, tmp_path):  # noqa: F811
    """What a hand upload fetches later holds the chance file and the verdict that the night stored after its pages were
    built."""
    bars(delays=8, cancellations=8)
    night(world)
    assert [item.key for item in fetch_inputs(world.state, tmp_path / "inputs", STARTED)] == [
        WEATHER, OLD, CHANCES, CANCELLATIONS, DELAYS]
    again = build(tmp_path, tmp_path / "site", tmp_path / "inputs")
    made = {p.relative_to(tmp_path / "site").as_posix(): p.read_bytes() for p in (tmp_path / "site").rglob("*")
            if p.is_file() and p.name != timeline.build.MARKER}
    assert made == world.site.objects
    assert again.forecast.taken == () and set(again.forecast.verdicts) == set(HALVES)


def files(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("closing", [HALVES[:1], HALVES[1:], HALVES])
def test_a_build_by_hand_takes_no_verdict(world, bars, lists, model_dir, tmp_path, monkeypatch, capsys,  # noqa: F811
                                          closing):
    """Its site would show a result that no stored file holds and no email told of. The message is the same whichever
    half it was, and says nothing of how the test went. Once the night has stored the verdict, a build follows it."""
    monkeypatch.setattr(sentences, "check", lambda readings: None)  # no made-up model clears sentence 5's floor
    bars(**dict.fromkeys(closing, 8))

    def by_hand(inputs_dir: Path) -> tuple[int, str, str]:
        fetch_inputs(world.state, inputs_dir, STARTED)
        code = timeline.build.main(["--model", str(model_dir), "--inputs", str(inputs_dir), "--out", str(out)],
                                   recipe=STARTED)
        return code, *capsys.readouterr()

    out = tmp_path / "by-hand"
    timeline.build.write_site({"index.html": "the site before"}, out)
    before = files(out)
    code, printed, said = by_hand(tmp_path / "that-night")
    assert (code, printed) == (2, "")
    assert said == ("A half's test would be decided by this build, and only the nightly function takes a verdict: it "
                    "stores it before any page shows it. Nothing was written. Build from the last published build "
                    "instead: scripts/fetch_published.py fetches its model and stored files.\n")
    assert files(out) == before and not list(tmp_path.glob("by-hand.*"))

    assert ended(night(world))[:2] == tuple("passed" if half in closing else "not decided" for half in HALVES)
    a_day_later(world, lists)
    code, printed, said = by_hand(tmp_path / "the-night-after")
    assert (code, said) == (0, "") and "flight pages" in printed
    assert b"<b>Delay:</b> Worked out" in files(out)[LH100]  # a pass is followed: each chance has its own line


def test_the_table_goes_on_growing_after_the_verdict(world, bars, lists):  # noqa: F811
    """The night of the 10th decides both halves on the flights of the 7th, which in Israel run past midnight into the
    8th: a verdict on one day's flights has no standard error. The night of the 11th follows the stored verdicts, and
    its tables hold the flights of a day later as well."""
    bars(delays=4, cancellations=4)
    results, due = [], datetime(2026, 12, 7, 21, 50)

    def building(*args):
        results.append(build(*args))
        return results[-1]

    lists(made_model(last=LAST - DAY, due=due))
    night(world, build=building, clock=lambda: NOW - DAY)
    lists(made_model(due=due))
    next_build(world.models)
    night(world, build=building)
    deciding, after = (built.forecast for built in results)
    assert (deciding.taken, after.taken) == (HALVES, ())
    assert {half: (v.flights, v.happened) for half, v in after.verdicts.items()} == {
        "delays": (8, 4), "cancellations": (12, 4)}
    assert [{half: found.flights for half, found in result.tables.items()} for result in (deciding, after)] == [
        {"delays": 8, "cancellations": 12}, {"delays": 16, "cancellations": 24}]


def test_both_halves_go_on_being_stored_after_a_verdict(world):  # noqa: F811
    """The blend's chance after a pass and the model's after a fail, for the table that goes on."""
    stored(world.state, "delays")
    stored(world.state, "cancellations", passed=False, weather_kept=False)
    night(world)
    rows = chances.read(world.state.objects[CHANCES]).rows
    assert list(rows) == ["ahead"]
    for three in (*rows["ahead"]["cancel"].values(), rows["ahead"]["delay"]):
        assert None not in three


# --- the end of the weather ----------------------------------------------------------------------------------------

def test_the_fetch_ends_when_both_halves_dropped_the_weather(world, bars):  # noqa: F811
    """From the night after: the night that takes the second of the two verdicts has fetched its run already."""
    bars(delays=8, cancellations=8)
    world.state.force(OLD, old_chances(DROPPED, FAILS_DROPPED))
    for run_ in (datetime(2026, 12, 8, 12), datetime(2026, 12, 9, 12)):
        world.state.force(weather_key(run_), bad(run_))
    summary = night(world)
    assert ended(summary)[:2] == ("passed", "failed") and summary["forecast"]["weather"]["source"] == "fetched"

    # two failed nights, a good one gone, and none tonight: a fetch that has ended can fail no more
    del world.state.objects[WEATHER]
    for mode in ("dry_run", "publish"):
        prime_state(world.state, code="0" * 64)
        world.state.ops.clear()
        summary = night(world, never, clock=LATER, mode=mode)
        assert summary["forecast"]["weather"] == {"run": None, "source": "ended", "asked": 0, "arrived": 0,
                                                  "refused": None, "no_position": []}
        assert summary["forecast"]["weather_failed_in_a_row"] == 0
        assert ("read", WEATHER) not in world.state.ops and WEATHER not in world.state.objects


@pytest.mark.parametrize("dropped", [("delays",), ("cancellations",), ()])
@pytest.mark.parametrize("decided", [HALVES, HALVES[:1], HALVES[1:]])
def test_the_fetch_goes_on_while_a_half_may_use_it(world, decided, dropped):  # noqa: F811
    for half in decided:
        stored(world.state, half, weather_kept=half not in dropped)
        world.state.force(TOLD[half], b"{}")
    service = Service()
    summary = night(world, service)
    assert len(service.calls) == 1 and summary["forecast"]["weather"]["source"] == "fetched"


def test_a_failed_weather_night_still_fails_after_one_verdict(world):  # noqa: F811
    stored(world.state, "delays", weather_kept=False)
    for run_ in (datetime(2026, 12, 8, 12), datetime(2026, 12, 9, 12)):
        world.state.force(weather_key(run_), bad(run_))
    with pytest.raises(WeatherFailed):
        night(world, Service(*PLACES))


# --- a site of another stage of the test ---------------------------------------------------------------------------

PASSED, FAILED = {"passed": True}, {"passed": False}
DROPPED_BOTH = {"passed": True, "weather_kept": False}, {"passed": False, "weather_kept": False}


def handed(recipe: Recipe, **shown: dict):
    """The night's own build, whose site another then takes the place of: built from the same lists by `recipe`, with
    the verdicts `shown`, by half, and no other stored file. A whole site, and the wording check has nothing against
    it."""
    def building(model_dir: Path, out_dir: Path, inputs_dir: Path | None, **own) -> timeline.build.Built:
        built = build(model_dir, out_dir, inputs_dir, **own)
        others = out_dir.parent / "others"
        for half, changes in shown.items():
            (others / verdict_key(half)).parent.mkdir(parents=True, exist_ok=True)
            (others / verdict_key(half)).write_bytes(trial.body(made_up(half, **changes)))
        others.mkdir(exist_ok=True)
        build(model_dir, out_dir, others, recipe=recipe)
        handler._check_wording(out_dir)
        return built
    return building


OTHERS = {  # the night's recipe and stored verdicts, the site's, and what is wrong with it
    "built before the start": (STARTED, {}, ON, {}, NO_START),
    "built with the recipe off": (STARTED, {"delays": PASSED}, OFF, {}, NO_START),
    "a start before its time": (ON, {}, STARTED, {}, A_START),
    "a start and the recipe off": (OFF, {}, STARTED, {"delays": PASSED}, A_START),
    "the delays' pass left out": (STARTED, {"delays": PASSED}, STARTED, {}, NO_PASS),
    "the cancellations' pass taken for a fail": (STARTED, {"cancellations": PASSED, "delays": FAILED}, STARTED,
                                                 {"cancellations": FAILED, "delays": FAILED}, NO_PASS),
    "a pass of an undecided half": (STARTED, {}, STARTED, {"cancellations": PASSED}, A_PASS),
    "a pass of a failed half": (STARTED, {"delays": FAILED}, STARTED, {"delays": PASSED}, A_PASS)}


@pytest.mark.parametrize("mode", ["publish", "dry_run"])
@pytest.mark.parametrize("which", OTHERS)
def test_a_site_of_another_stage_stops_the_night(world, which, mode):  # noqa: F811
    recipe, known, made_by, shown, wrong = OTHERS[which]
    for half, changes in known.items():
        stored(world.state, half, **changes)
    before = set(world.state.objects)
    with pytest.raises(StageError) as stop:
        night(world, build=functools.partial(handed(made_by, **shown), recipe=recipe), recipe=recipe, mode=mode)
    assert str(stop.value) == f"{wrong}; the public site stays as it was"
    assert world.pings == [(f"{ADDRESS}/start", ""), (f"{ADDRESS}/fail", f"StageError: {stop.value}")]
    assert world.site.ops == [] and world.mails == []  # not even listed
    assert set(world.state.objects) - before <= {WEATHER}  # no chance file, no list of a dry run, no marker


UNFOLLOWED = "the build left out a verdict stored before it, or holds another in its place"
MISSES = {  # the half whose verdict is stored, what it says, and the one in the build's folder instead, if any
    "a pass missed": ("delays", PASSED, None),
    "a fail missed": ("cancellations", FAILED, None),
    "a pass with another's figures": ("delays", PASSED, {"flights": 21701})}


@pytest.mark.parametrize("mode", ["publish", "dry_run"])
@pytest.mark.parametrize("told", [True, False], ids=["its email accepted", "its email waiting"])
@pytest.mark.parametrize("which", MISSES)
def test_a_build_that_does_not_follow_a_stored_verdict_stops_the_night(world, which, told, mode):  # noqa: F811
    """A stored verdict stands. The test does not close again, so nothing in such a build tells of the fault: its pages
    and its own verdicts agree. The next run, whose build follows the verdict as it was stored, goes through."""
    half, says, instead = MISSES[which]
    body = stored(world.state, half, **says)
    if told:
        world.state.force(TOLD[half], b"{}")
    before = set(world.state.objects)

    def building(model_dir: Path, out_dir: Path, inputs_dir: Path) -> timeline.build.Built:
        (inputs_dir / verdict_key(half)).unlink()
        if instead:
            (inputs_dir / verdict_key(half)).write_bytes(trial.body(made_up(half, **says | instead)))
        built = build(model_dir, out_dir, inputs_dir)
        handler._check_stage(out_dir, STARTED, built.forecast.verdicts)
        handler._check_wording(out_dir)
        return built

    with pytest.raises(StageError) as stop:
        night(world, build=building, mode=mode)
    assert str(stop.value) == f"{UNFOLLOWED}; the public site stays as it was"
    assert world.pings[-1] == (f"{ADDRESS}/fail", f"StageError: {stop.value}")
    assert world.site.ops == [] and world.mails == [] and set(world.state.objects) - before <= {WEATHER}

    summary = night(world, mode=mode, clock=LATER)
    assert summary["action"] == {"publish": "published", "dry_run": "dry_run"}[mode]
    assert summary["forecast"][half] == ("passed" if says["passed"] else "failed")
    assert summary["forecast"]["verdict_email"] == ("none" if told or mode == "dry_run" else f"sent: {half}")
    assert world.state.objects[verdict_key(half)] == body


def test_tonights_pass_missing_from_the_site_is_not_stored(world, bars):  # noqa: F811
    """The next run takes the verdict again, and its site shows it."""
    bars(delays=8)
    with pytest.raises(StageError, match=NO_PASS):
        night(world, build=handed(STARTED))
    assert set(world.state.objects) == {OLD, WEATHER} and world.site.ops == [] and world.mails == []
    assert ended(night(world, clock=LATER)) == ("passed", "not decided", "sent: delays")


def test_a_heading_that_changed_is_told_as_a_missing_start(world):  # noqa: F811
    """Every page of such a site also lacks a line by the wording check, which would name ten of them and not the
    cause."""
    def building(*args):
        built = build(*args)
        page = args[1] / "how-it-works.html"
        text = page.read_text(encoding="utf-8")
        assert text.count(f"<h2>{words.THE_TEST}</h2>") == 1
        page.write_text(text.replace(f"<h2>{words.THE_TEST}</h2>", "<h2>The new version's test</h2>"), encoding="utf-8")
        return built

    with pytest.raises(StageError, match=NO_START):
        night(world, build=building)


GOOD = {  # the night's recipe and stored verdicts, and the stage its site shows: a start, a half passed
    "the recipe off": (OFF, {}, (False, False)),
    "weights and no start": (ON, {}, (False, False)),
    "a start still to come": (Recipe(ON.weights, LIMITS, datetime(2026, 12, 11, 22)), {}, (True, False)),
    "a start and nothing decided": (STARTED, {}, (True, False)),
    "the delays passed": (STARTED, {"delays": PASSED}, (True, True)),
    "the cancellations passed": (STARTED, {"cancellations": PASSED}, (True, True)),
    "the delays failed": (STARTED, {"delays": FAILED}, (True, False)),
    "the cancellations failed": (STARTED, {"cancellations": FAILED}, (True, False)),
    "one of each": (STARTED, {"delays": FAILED, "cancellations": PASSED}, (True, True)),
    "both passed": (STARTED, {"delays": PASSED, "cancellations": PASSED}, (True, True)),
    "both failed": (STARTED, {"delays": FAILED, "cancellations": FAILED}, (True, False)),
    "the fetch over": (STARTED, dict(zip(HALVES, DROPPED_BOTH)), (True, True)),
    "the fetch over and no pass": (STARTED, dict.fromkeys(HALVES, DROPPED_BOTH[1]), (True, False))}


@pytest.mark.parametrize("mode", ["publish", "dry_run"])
@pytest.mark.parametrize("which", GOOD)
def test_a_site_of_the_nights_own_stage_goes_through(world, which, mode):  # noqa: F811
    recipe, known, stage = GOOD[which]
    for half, changes in known.items():
        stored(world.state, half, **changes)
    shown = []

    def building(*args):
        built = build(*args, recipe=recipe)
        shown.append(check._stage(args[1]))
        return built

    summary = night(world, build=building, recipe=recipe, mode=mode)
    assert summary["action"] == {"publish": "published", "dry_run": "dry_run"}[mode] and shown == [stage]
    assert bool(world.site.objects) == (mode == "publish")


@pytest.mark.parametrize("given, stage", [((KEPT, KEPT), (True, True)), ((KEPT, FAILS), (True, True)),
                                          ((FAILS, DROPPED), (True, True)), ((FAILS, FAILS), (True, False)),
                                          ((FAILS_DROPPED, FAILS_DROPPED), (True, False))],
                         ids=["both pass", "the delays pass", "the cancellations pass", "both fail",
                              "both fail and the fetch ends"])
def test_a_decision_nights_own_site_goes_through_and_so_does_the_next(world, bars, lists, given, stage):  # noqa: F811
    bars(delays=8, cancellations=8)
    world.state.force(OLD, old_chances(*given))
    shown = []

    def building(*args):
        built = build(*args)
        shown.append(check._stage(args[1]))
        return built

    assert night(world, build=building)["action"] == "published"
    assert night(world, build=building, clock=lambda now=a_day_later(world, lists): now)["action"] == "published"
    assert shown == [stage, stage]


# --- nothing before decision night ---------------------------------------------------------------------------------

SPRING = datetime(2027, 2, 11, 1, 30)  # the newest list of a night 71 days after the start


def long_model(late: int, cancelled: int) -> tuple[tuple, bytes]:
    """The tables of a test in its eleventh week, and its one chance file, of the night the start came: LH 100's flights
    of before the start; `late` flights of El Al, twenty numbers a day from the third day, and `cancelled` of Israir,
    four a day from the sixteenth; and a hundred of LOT's that flew on time. The model does better than the blend."""
    table, obs, _ = made_model(0, 0, 0)
    table, obs = [f for f in table if f["flight_id"] != "ahead"], [o for o in obs if o["flight_id"] != "ahead"]
    scored: dict[str, dict[str, Three]] = {half: {} for half in HALVES}
    for airline, many, a_day, day in (("LY", late, 20, 2), ("LO", 100, 2, 3), ("IZ", cancelled, 4, 15)):
        for n in range(many):
            fid = f"{airline} {n}"
            sched = START + (day + n // a_day) * DAY + 8 * HOUR + n % a_day * MINUTE + 30 * MINUTE * (airline == "LO")
            sched += HOUR * (airline == "IZ")
            how = CANCELLED if airline == "IZ" else {
                "est_local_final": sched + 2 * HOUR + timedelta(minutes=60 if airline == "LY" else 0)}
            f = flight(fid, sched + 2 * HOUR, airline=airline, flight_no=str(300 + n % a_day), airport="ATH",
                       city_en="ATHENS", first_seen_at=START, canceled_at_first_sight=False, **how)
            table.append(f)
            obs.append(first(f, observed_at=START) | {"sched_utc": sched, "est_utc": sched})
            if airline == "IZ":
                obs.append(then(obs[-1], sched - 10 * HOUR, status="CANCELED"))
            scored["delays"][fid] = KEPT[airline != "LY"]
            scored["cancellations"][fid] = KEPT[airline != "IZ"]
    file = chance_file(START + 4 * HOUR, *scored.values(), recipe=STARTED)
    return (table, obs, board((datetime(2026, 11, 20), SPRING))), file


def test_nothing_is_said_before_decision_night(world, lists, tmp_path, caplog):  # noqa: F811
    """By the real bars, one delayed and one cancelled flight short of them: the night says of the test only that
    neither half is decided. Its pages are those of a night on which no flight is scored, and but for the lines that
    come with the start, those of a rehearsal; its log, ping and summary are the rehearsal's too. One flight more of
    each, and both are decided."""
    caplog.set_level(logging.INFO)

    def the_night(name: str, late: int, cancelled: int, recipe: Recipe,
                  scored: bool = True) -> tuple[World, dict, dict]:
        tables, file = long_model(late, cancelled)
        lists(tables)
        own = World(replace(world.cfg, work_dir=tmp_path / name), world.models, MemorySiteBucket(),
                    MemoryBucket(STATE_BUCKET, {chances_key(START + 4 * HOUR): file} if scored else {}))
        results = []

        def building(*args):
            results.append(build(*args, recipe=recipe))
            return results[-1]

        caplog.clear()
        summary = night(own, build=building, recipe=recipe, clock=lambda: NOW + (SPRING - LAST))
        # one line in the log, and it is the ping: whatever is told is in the summary
        assert caplog.messages == [json.dumps(summary)]
        assert own.pings == [(f"{ADDRESS}/start", ""), (ADDRESS, json.dumps(summary))]
        measured = ("seconds", "memory_mb", "tmp_mb")
        return own, {key: value for key, value in summary.items() if key not in measured}, results[0].forecast

    short, said, result = the_night("one short", 999, 199, STARTED)
    rehearsal, rehearsed, _ = the_night("a rehearsal", 999, 199, ON)
    unscored, unsaid, _ = the_night("none scored", 999, 199, STARTED, scored=False)
    assert short.site.objects == unscored.site.objects and said == unsaid
    was, now = (f"<p>{words.estimates(started)} <a".encode() for started in (False, True))
    pages, before = dict(short.site.objects), dict(rehearsal.site.objects)
    how_this_works = pages.pop("how-it-works.html").decode()
    assert before.pop("how-it-works.html") and len(pages) > 80
    assert pages == {key: page.replace(was, now) for key, page in before.items()}
    assert how_this_works.count(": not decided yet.</b> The test needs at least ") == 2
    assert "The test took in" not in how_this_works and "<table" not in how_this_works
    assert said | {"bytes": 0} == rehearsed | {"bytes": 0}  # the start's own lines are a few bytes more
    assert short.mails == rehearsal.mails == []
    assert ended(said) == ("not decided", "not decided", "none")
    assert (result.verdicts, result.taken, result.tables) == ({}, (), {})
    assert not [key for key in short.state.objects if "verdict" in key or "told" in key]

    full, said, result = the_night("enough", 1000, 200, STARTED)
    assert ended(said) == ("passed", "passed", "sent: delays; sent: cancellations")
    assert {half: v.happened for half, v in result.verdicts.items()} == {"delays": 1000, "cancellations": 200}
    assert {half: t.flights for half, t in result.tables.items()} == {"delays": 1100, "cancellations": 1300}
    # and even then the summary gives how each half ended, and no figure of either
    assert set(said["forecast"]) == {"weather", "weather_failed_in_a_row", "chances", *HALVES, "verdict_email"}


# --- what an error says --------------------------------------------------------------------------------------------

RECIPE_FILES = (pooled, chances, trial, forecast, inputs)  # those that see a cancellation figure
FIGURE = re.compile(r"217|61[.]?5")  # in every made-up record, chance and file below, and in none of the errors
MANY = blend.Tally(flights=2170, cancelled=217, flew=1953, delayed=217, cancelled_days=(), last_cancelled=None)
LY1 = ("LY", "1", "D")


def a_day(hours: float, chance: float = 0.615) -> chances.Day:
    ahead = chances.DayAhead("a day", LY1, "LY", "ATH", LAST + hours * HOUR, True, False)
    return chances.Day(ahead, {24: Three(chance, chance, chance)}, Three(chance, chance, chance), Flag("no", ()))


def every_error(folder: Path) -> list:
    """Calls that between them raise every error the five files can, each on input that holds the figures."""
    table, obs, snaps, _ = archive(*(cancelled(f"f{n}", NOON + n * MINUTE, -3, flight_no=str(n)) for n in range(3)))
    now = chances.moment(table, obs, snaps)._replace(blended=blend.Records({LY1: MANY}, {"LY": MANY}, AIRPORT, {}))
    counts = {half: {LY1: pooled.Count(217, 2170)} for half in HALVES}
    airlines = {"delays": {("LY", "D"): pooled.Count(217, 615)}, "cancellations": {("LY", ""): pooled.Count(217, 615)}}
    records = pooled.Records(counts, airlines, AIRPORT, LAST)
    figures = {half: pooled.Figures(level=2.17, yes=1.0, no=0.615, on=True) for half in HALVES}

    def file(**changes) -> bytes:
        return chances.body([a_day(30)], **{
            "written": WRITTEN, "build_id": "a build", "board_time": LAST, "commit": "a commit", "run": None,
            "blended": now.blended, "pooled_": records, "figures": figures, "recipe": STARTED} | changes)

    def rows(**changes) -> bytes:
        [(fid, kept)] = json.loads(gzip.decompress(file()))["rows"].items()
        return changed(file(), rows={fid: kept | changes})

    def put(key: str, body: bytes) -> inputs.Folder:
        path = folder / str(len(list(folder.iterdir()))) / key
        path.parent.mkdir(parents=True)
        path.write_bytes(body)
        return inputs.Folder(path.parents[key.count("/")])

    v = made_up("cancellations")
    late = Scored(("D", "ATH", LAST, "f"), "LY", LAST.date(), LAST, 1, 0.217, 0.615, 0.615)
    weather = weather_body(RUN, ["TLV"], {}, "217 calls, 61.5 a minute")
    return [
        lambda: pooled.raw("both", records, LY1, "LY", 24, STARTED.weights["delays"]),
        lambda: chances.night(now, [a_day(-30).ahead], lambda run: None, STARTED),
        lambda: file(figures={"cancellations": figures["delays"]._replace(level=float("inf"))}),
        *(functools.partial(chances.read, body) for body in (
            b"217 of 615", changed(file(), "version"), changed(file(), written="217"), changed(file(), format=217),
            changed(file(), rows=[217, 61.5]), rows(delay=[0.217, 0.615]), rows(delay=[0.217, "61.5", None]))),
        lambda: trial.closes_at("both", [late] * 217, [], START),
        lambda: trial.take("cancellations", [late] * 217, LAST - DAY, START, LAST),
        lambda: trial.body(replace(v, close=NOW)), lambda: trial.body(replace(v, se=float("nan"))),
        lambda: trial.decide("cancellations", now, put(chances_key(WRITTEN + MINUTE), file()), START),
        lambda: trial.decide("cancellations", now, put(CANCELLATIONS, trial.body(replace(v, half="delays"))), START),
        *(functools.partial(trial.stored_verdict, "cancellations", body) for body in (
            b"217 of 61.5", *map(other, MISFITS.values()), other({"gaps": [61.5, "217"]}), other({"flights": 61.5}))),
        lambda: inputs.parse_key("weather/notes.txt"),
        *(functools.partial(inputs.read_weather, body) for body in (changed(weather, format=217),
                                                                    changed(weather, "asked"))),
        lambda: put(weather_key(RUN), b"217 of 61.5").weather(RUN),
        lambda: put(weather_key(RUN + DAY), weather).weather(RUN + DAY)]


def test_no_error_text_carries_a_cancellation_figure(tmp_path):
    """A failed night sends its reason out of AWS. Every `raise` of the files that see a cancellation figure is reached
    here, the ones another error takes the place of too, so that one added without a case fails this test."""
    raises = {(Path(module.__file__).name, node.lineno) for module in RECIPE_FILES
              for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8")))
              if isinstance(node, ast.Raise)}
    reached = set()
    for call in every_error(tmp_path):
        with pytest.raises((InputError, ValueError)) as stop:
            call()
        assert not FIGURE.search(str(stop.value)), str(stop.value)
        error = stop.value
        while error is not None:
            last = traceback.extract_tb(error.__traceback__)[-1]
            reached.add((Path(last.filename).name, last.lineno))
            error = error.__context__
    assert raises - reached == set() and len(raises) > 25


# --- from the lists to a verdict -----------------------------------------------------------------------------------

def test_two_nights_from_a_stored_chance_to_a_verdict(tmp_path, bars):  # noqa: F811
    """The whole way, on parquet tables built from raw lists: the night of the 7th stores its chances, and the night of
    the 11th scores the flights of the 8th by them and takes both verdicts. The verdicts' errors are the ones worked out
    here from the first night's file. The last flight of each airline leaves after Israel's midnight: a verdict on one
    day's flights has no standard error."""
    bars(delays=6, cancellations=5)
    listed, night_one = datetime(2026, 12, 4, 6), datetime(2026, 12, 7, 1, 30)
    past = [dict(airline="LH", flight_no="100", sched_local=f"2026-12-0{n % 3 + 1}T{10 + n}:00:00", airport="ATH",
                 city_en="ATHENS") for n in range(9)]  # before the start, so that there is a chance to give
    due = [dict(airline=airline, flight_no=str(200 + n), airport="ATH", city_en="ATHENS",
                sched_local=f"2026-12-08T{9 + n:02}:{minute}:00" if n < 5 else f"2026-12-09T00:{minute}:00")
           for airline, minute in (("LO", "05"), ("LY", "20"), ("IZ", "40")) for n in range(6)]
    ahead = dict(airline="LH", flight_no="100", sched_local="2026-12-12T12:00:00", airport="ATH", city_en="ATHENS")

    def as_it_ended(f: dict) -> dict:
        late = f["airline"] == "LY" or f in past[:2]
        cancelled = f in past[4:6] or f["airline"] == "IZ" and f["flight_no"] != "200"
        at = datetime.fromisoformat(f["sched_local"]) + timedelta(minutes=75 if late else 0)
        return f | {"est_local": f"{at:%Y-%m-%dT%H:%M:%S}", "status": "CANCELED" if cancelled else "DEPARTED"}

    raw, receipts = tmp_path / "raw", tmp_path / "receipts"

    def store(when: datetime, flights: list[dict], *again: datetime) -> None:
        """A list, seen again at each time in `again`."""
        name = write_snapshot(raw, when, [row(**f) for f in flights])
        write_receipt(receipts, name, rows=len(flights))
        for later in again:
            write_receipt(receipts, name, action="unchanged", when=later, rows=len(flights))

    store(datetime(2026, 11, 28, 6), past, datetime(2026, 12, 3, 6))
    store(listed, [*map(as_it_ended, past), *due], datetime(2026, 12, 6, 12))
    store(night_one, due, datetime(2026, 12, 7, 23))
    store(datetime(2026, 12, 9, 0), [*map(as_it_ended, due), ahead], datetime(2026, 12, 9, 6))
    store(LAST, [ahead])

    world = World(config(tmp_path), None, MemorySiteBucket(), MemoryBucket(STATE_BUCKET))
    first_build = "20261207T014015Z-1a2b3c4d"
    for build_id, moment, now in ((first_build, night_one, NOW - 4 * DAY), (BUILD, LAST, NOW)):
        folder = tmp_path / build_id
        cut = cut_archive(raw, receipts, moment, folder)  # the lists as they stood that night
        model.build.build(cut[0], folder / "model", cut[1])
        world.models = model_bucket(folder / "model", build_id)
        summary = night(world, clock=lambda now=now: now)
        if build_id == first_build:
            assert ended(summary) == ("not decided", "not decided", "none") and world.mails == []
    assert ended(summary)[2] == "sent: delays; sent: cancellations" and len(world.mails) == 2

    rows = json.loads(gzip.decompress(world.state.objects["chances/20261207T020015Z.json.gz"]))["rows"].values()
    assert len(rows) == 18
    flew = [r for r in rows if r["number"][0] != "IZ" or r["number"][1] == "200"]
    for half, scored, happened, given in (
            ("delays", flew, lambda r: r["number"][0] == "LY", lambda r: r["delay"]),
            ("cancellations", rows, lambda r: r not in flew, lambda r: r["cancel"]["24"])):
        v = trial.read_verdict(world.state.objects[verdict_key(half)])
        assert (v.flights, v.happened, v.board_time) == (len(scored), sum(map(happened, scored)), LAST)
        blend, *with_and_without = (sum((happened(r) - given(r)[n]) ** 2 for r in scored) / len(scored)
                                    for n in range(3))
        assert v.errors[1] == pytest.approx(blend) and v.weather == pytest.approx(with_and_without)
        assert ended(summary)[HALVES.index(half)] == ("passed" if v.passed else "failed")
    assert (len(flew), v.close) == (13, datetime(2026, 12, 8, 22, 40))  # the fifth cancelled flight's time
