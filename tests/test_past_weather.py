"""The one-time tool for the past nights' weather (scripts/past_weather.py; docs/forecast-model.md, "Bad weather: the
one new factor", "The source"): what it says without the go, the pace, a refusal, a night that failed, running it again,
and the upload. Nothing here calls the service or AWS: the calls go to a made-up get on a made-up clock, and the bucket
is in memory. The model is a real build of three made-up boards, one each night at 01:15 UTC."""
from __future__ import annotations

import http.client
import importlib.util
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import boto3
import pytest
from botocore.exceptions import ClientError, ProfileNotFound

import model.build
from model_helpers import row, write_receipt, write_snapshot
from nightly.bucket import MemoryBucket, S3Bucket
from publisher.notes import STATE_KEY
from publisher.open_meteo import HOST, Reply
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)
from timeline import airports
from timeline.inputs import Folder, weather_body, weather_key

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "past_weather.py"
PLACES = {"TLV": (32.0, 35.0), "ATH": (38.0, 24.0), "LHR": (51.5, -0.5), "VIE": (48.0, 16.5)}  # made-up positions
NIGHTS = [date(2026, 10, 28), date(2026, 10, 29), date(2026, 10, 30)]
RUNS = [datetime(2026, 10, 27, 12), datetime(2026, 10, 28, 12), datetime(2026, 10, 29, 12)]
ASKED = [("TLV", "ATH", "LHR"), ("TLV", "ATH", "LHR", "VIE"), ("TLV", "ATH", "VIE")]  # ZZZ has no position
JSON = "application/json; charset=utf-8"
GOOD = json.dumps({
    "utc_offset_seconds": 0, "hourly_units": {"wind_gusts_10m": "km/h", "visibility": "m", "snowfall": "cm"},
    "hourly": {"time": ["2026-10-28T10:00"], "wind_gusts_10m": [27.0], "visibility": [12980.0], "snowfall": [0]}})
NULLS = GOOD.replace("[27.0]", "[null]")
SILENCE = TimeoutError("timed out")
EMPTY = Reply(200, JSON, NULLS.encode())
DAY = timedelta(days=1)
NOT_KEPT = Reply(400, JSON, b'{"error": true, "reason": "This run is not kept any more"}')


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("past_weather_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def model_dir(tmp_path_factory) -> Path:
    """Three boards. LHR's flight is off the list by the third night's 01:30, VIE's and ZZZ's come on the second."""
    root = tmp_path_factory.mktemp("past-weather")
    athens = row(sched_local="2026-10-31T10:00:00", airport="ATH", flight_no="541")
    london = row(sched_local="2026-10-29T10:00:00", airport="LHR", flight_no="315")
    vienna = row(sched_local="2026-10-31T12:00:00", airport="VIE", flight_no="361")
    nowhere = row(sched_local="2026-10-31T13:00:00", airport="ZZZ", flight_no="999")
    for night, rows in zip(NIGHTS, ([athens, london], [athens, london, vienna, nowhere], [athens, vienna, nowhere])):
        at = datetime(night.year, night.month, night.day, 1, 15)
        write_receipt(root / "receipts", write_snapshot(root / "raw", at, rows), rows=len(rows))
    model.build.build(root / "raw", root / "model", root / "receipts")
    return root / "model"


@pytest.fixture(autouse=True)
def placed(monkeypatch):
    for code, place in PLACES.items():
        monkeypatch.setitem(airports.POSITIONS, code, place)


class Service:
    """A made-up service on a made-up clock. Each call is kept as (its start, the airport, the run) and lasts `lasts`
    seconds; `answers` holds what a call gets by its number, counted from 1, or by its airport: a Reply, or an error
    to raise. Anything else gets a good reply."""

    def __init__(self, answers: dict | None = None, lasts: float = 0.125) -> None:
        self.answers, self.lasts = answers or {}, lasts
        self.now = 1000.0
        self.calls: list[tuple[float, str, datetime]] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds > 0
        self.now += seconds

    def get(self, url: str, timeout: float) -> Reply:
        parts = urlsplit(url)
        asked = {name: values[0] for name, values in parse_qs(parts.query).items()}
        assert parts.hostname == HOST and timeout == 10
        code = next(code for code, place in PLACES.items()
                    if place == (float(asked["latitude"]), float(asked["longitude"])))
        self.calls.append((self.now, code, datetime.fromisoformat(asked["run"])))
        self.now += self.lasts
        answer = self.answers.get(len(self.calls), self.answers.get(code, Reply(200, JSON, GOOD.encode())))
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def asked(self) -> list[tuple[str, datetime]]:
        return [(code, run) for _, code, run in self.calls]


def every(nights=(0, 1, 2)) -> list[tuple[str, datetime]]:
    """The calls of these nights, in order."""
    return [(code, RUNS[n]) for n in nights for code in ASKED[n]]


@pytest.fixture
def fetch(tool, model_dir, tmp_path, capsys):
    """The command `fetch` into tmp_path/inputs, by a Service: its exit code and what it printed."""
    def run(service: Service, *more: str) -> tuple[int, str]:
        code = tool.main(["fetch", "--model", str(model_dir), "--out", str(tmp_path / "inputs"), *more],
                         get=service.get, clock=service.clock, sleep=service.sleep)
        out, err = capsys.readouterr()
        return code, out + err
    return run


@pytest.fixture
def ask_nights(tool, tmp_path, capsys):
    """fetch() itself, for `n` nights in a row of the same three airports: its exit code and what it printed."""
    def run(service: Service, n: int) -> tuple[int, str]:
        nights = [tool.Night(NIGHTS[0] + i * DAY, RUNS[0] + i * DAY, ASKED[0]) for i in range(n)]
        code = tool.fetch(tmp_path / "inputs", nights, service.get, tool.Pace(service.clock, service.sleep))
        return code, capsys.readouterr().out
    return run


def files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


# --- without the go --------------------------------------------------------------------------------------------------

def test_without_the_go_it_says_what_it_would_ask_and_asks_nothing(fetch, tmp_path):
    service = Service()
    assert fetch(service) == (0, (
        "Nights to ask for: 3, from 2026-10-28 to 2026-10-30. Already on disk: 0.\n"
        "Calls: 10, one every 0.75 s: about 1 minute.\n"
        "No position, so not asked for: ZZZ.\n"
        "Nothing was asked for. Add --go to start.\n"))
    assert service.calls == [] and not (tmp_path / "inputs").exists()


def test_the_time_is_given_in_whole_minutes_rounded_up(tool):
    night = tool.Night(NIGHTS[0], RUNS[0], tuple(f"A{i:02}" for i in range(80)))
    assert "Calls: 80, one every 0.75 s: about 1 minute." in tool.outlook([night], [], 0)
    assert "Calls: 3,520, one every 0.75 s: about 44 minutes." in tool.outlook([night] * 44, [], 0)
    assert "Calls: 3,600, one every 0.75 s: about 45 minutes." in tool.outlook([night] * 45, [], 0)
    more = "One run makes at most 9,000 calls, so this takes more than one day."
    assert more not in tool.outlook([night] * 112, [], 0) and more in tool.outlook([night] * 113, [], 0)


# --- with it ---------------------------------------------------------------------------------------------------------

def test_each_past_night_gets_its_file(fetch, tmp_path, israeli_machine):  # noqa: F811
    service = Service()
    code, said = fetch(service, "--go")
    assert code == 0
    assert service.asked() == every()  # Ben Gurion first, and the airports as the list stood that night
    folder = Folder(tmp_path / "inputs")
    assert folder.weather_runs() == RUNS
    for run, asked in zip(RUNS, ASKED):
        night = folder.weather(run)
        assert night.asked == night.arrived == asked and night.refused is None and not night.failed
    assert (tmp_path / "inputs" / weather_key(RUNS[0])).read_bytes() == weather_body(
        RUNS[0], ASKED[0], dict.fromkeys(ASKED[0], GOOD), None)  # the text that arrived
    assert said.count("ZZZ") == 1
    assert said.endswith("2026-10-28: written. 3 of 3 airports answered.\n"
                         "2026-10-29: written. 4 of 4 airports answered.\n"
                         "2026-10-30: written. 3 of 3 airports answered.\n"
                         "Nights written: 3. Every night asked for has its file.\n")


@pytest.mark.parametrize("lasts", [0, 0.125, 0.75, 2.5])
def test_no_two_calls_start_closer_than_the_pace(tool, fetch, lasts):
    service = Service(lasts=lasts)
    fetch(service, "--go")
    starts = [start for start, _, _ in service.calls]
    assert starts[0] == 1000 and len(starts) == 10
    assert {b - a for a, b in zip(starts, starts[1:])} == {max(0.75, lasts)}  # never closer, and no slower than that
    assert tool.PACE_S == 0.75


def test_a_sleep_that_ends_early_is_slept_again(tool):
    service = Service(lasts=0)
    pace = tool.Pace(service.clock, lambda seconds: service.sleep(min(seconds, 0.5)))
    starts = []
    for _ in range(3):
        pace.wait()
        starts.append(service.now)
    assert starts == [1000, 1000.75, 1001.5]


def test_no_call_past_the_days_limit(tool, fetch, tmp_path, monkeypatch):
    """A night is asked for whole or not at all, so the run ends before the one that would pass the limit."""
    assert tool.DAY_CALLS == 9000
    monkeypatch.setattr(tool, "DAY_CALLS", 9)
    service = Service()
    code, said = fetch(service, "--go")
    assert code == 1 and service.asked() == every((0, 1))
    assert said.endswith("Nights written: 2.\nStopped before 2026-10-30: one run makes at most 9 calls. Run the same "
                         "command again tomorrow for the rest.\n")
    monkeypatch.setattr(tool, "DAY_CALLS", 3)
    service = Service()
    code, said = fetch(service, "--go")
    assert code == 0 and service.asked() == every((2,))  # exactly the limit
    assert Folder(tmp_path / "inputs").weather_runs() == RUNS


def test_a_night_on_disk_is_not_asked_for_again(fetch, tmp_path):
    fetch(Service(), "--go")
    before = files(tmp_path / "inputs")
    (tmp_path / "inputs" / weather_key(RUNS[1])).unlink()
    service = Service()
    code, said = fetch(service, "--go")
    assert code == 0 and service.asked() == every((1,)) and files(tmp_path / "inputs") == before
    assert said.startswith("Nights to ask for: 1, from 2026-10-29 to 2026-10-29. Already on disk: 2.\n")
    service = Service()
    assert fetch(service, "--go") == (0, "Nights to ask for: 0. Already on disk: 3.\n") and service.calls == []


def test_since_leaves_out_the_nights_before_it(fetch, tmp_path):
    service = Service()
    code, said = fetch(service, "--since", "2026-10-29", "--go")
    assert code == 0 and service.asked() == every((1, 2)) and Folder(tmp_path / "inputs").weather_runs() == RUNS[1:]
    assert said.startswith("Nights to ask for: 2, from 2026-10-29 to 2026-10-30.")
    service = Service()
    fetch(service, "--since", "2026-10-01", "--go")  # there is no list from before the first night
    assert service.asked() == every((0,))
    assert fetch(service, "--since", "2026-10-31")[1] == "Nights to ask for: 0. Already on disk: 3.\n"
    with pytest.raises(SystemExit) as stop:
        fetch(service, "--since", "yesterday")
    assert stop.value.code == 2


# --- a refusal, and a fault ------------------------------------------------------------------------------------------

def test_a_refusal_ends_the_run_and_its_reason_is_shown(fetch, tmp_path):
    service = Service({3: NOT_KEPT})
    code, said = fetch(service, "--go")
    assert code == 1 and service.asked() == every()[:3]
    assert files(tmp_path) == {}
    assert said.endswith(
        "Nights written: 0.\n"
        "Refused on the night of 2026-10-28, asking for LHR: HTTP 400: This run is not kept any more\n"
        "Nothing was written for that night.\n"
        "If the reason says that this run is not kept, go on with the next night: the same command with "
        "--since 2026-10-29\n"
        "For any other reason stop here, and ask for nothing more today.\n")


def test_a_refusal_keeps_the_nights_before_it(fetch, tmp_path):
    service = Service({4: Reply(200, "text/html", b"<html>")})
    code, said = fetch(service, "--go")
    assert code == 1 and len(service.calls) == 4 and Folder(tmp_path / "inputs").weather_runs() == RUNS[:1]
    assert "Refused on the night of 2026-10-29, asking for TLV: HTTP 200, not JSON but 'text/html'\n" in said
    assert "--since 2026-10-30" in said


def test_a_refusal_and_the_days_limit_name_the_nights_that_failed_before(tool, ask_nights, monkeypatch):
    code, said = ask_nights(Service({1: SILENCE, 5: NOT_KEPT}), 5)  # the first night's first call, the third's
    assert code == 1 and "\nNights written: 1. Failed: 1 (2026-10-28).\nRefused on the night of 2026-10-30" in said
    monkeypatch.setattr(tool, "DAY_CALLS", 5)
    code, said = ask_nights(Service({1: SILENCE}), 5)  # 1 call and 3, and a third night would make 7
    assert code == 1 and "\nNights written: 1. Failed: 1 (2026-10-28).\nStopped before 2026-10-30" in said


@pytest.mark.parametrize("fault, why", [
    (TimeoutError("timed out"), "TimeoutError: timed out"), (http.client.IncompleteRead(b""), "IncompleteRead: "),
    (Reply(503, JSON, b"{}"), "HTTP 503"), (Reply(301, "text/html", b""), "HTTP 301"),
    (Reply(200, JSON, NULLS.encode()), "its reply holds no weather")])
def test_a_fault_loses_its_airport_alone(fetch, tmp_path, fault, why):
    service = Service({"ATH": fault})
    code, said = fetch(service, "--go")
    assert code == 0 and service.asked() == every()
    assert [Folder(tmp_path / "inputs").weather(run).arrived for run in RUNS] == [
        ("TLV", "LHR"), ("TLV", "LHR", "VIE"), ("TLV", "VIE")]
    assert f"2026-10-29: written. 3 of 4 airports answered. The first that did not: ATH ({why}" in said


@pytest.mark.parametrize("lost, why", [
    (SILENCE, "TimeoutError: timed out"), (Reply(503, JSON, b"{}"), "HTTP 503"), (EMPTY, "its reply holds no weather"),
    (Reply(200, JSON, b"[]"), "its reply holds no weather")])
def test_a_night_without_ben_gurion_is_left_at_once_and_asked_for_again(fetch, tmp_path, lost, why):
    service = Service({4: lost})  # Ben Gurion, on the second night
    code, said = fetch(service, "--go")
    assert code == 1 and service.asked() == [*every((0,)), ("TLV", RUNS[1]), *every((2,))]
    assert Folder(tmp_path / "inputs").weather_runs() == [RUNS[0], RUNS[2]]
    assert len(files(tmp_path)) == 2
    assert said.endswith(
        "2026-10-28: written. 3 of 3 airports answered.\n"
        f"2026-10-29: NOT written. No weather for Ben Gurion ({why}), so the other airports were not asked for.\n"
        "2026-10-30: written. 3 of 3 airports answered.\n"
        "Nights written: 2. Failed: 1 (2026-10-29).\n"
        "If these nights failed last time too, stop and tell the session. Otherwise run the same command once more: it "
        "asks for them alone.\n")
    service = Service()
    assert fetch(service, "--go")[0] == 0 and service.asked() == every((1,))


def test_a_night_without_most_airports_is_not_written(ask_nights, tmp_path):
    code, said = ask_nights(Service({"ATH": SILENCE, "LHR": EMPTY}), 1)
    assert code == 1 and files(tmp_path) == {}
    assert ("2026-10-28: NOT written. 1 of 3 airports answered. The first that did not: ATH (TimeoutError: timed out)\n"
            in said)


def test_the_run_ends_when_nobody_answers(tool, ask_nights, tmp_path):
    assert tool.LOST_NIGHTS == 3
    service = Service({"TLV": SILENCE}, lasts=10)
    code, said = ask_nights(service, 44)
    assert code == 1 and [code for _, code, _ in service.calls] == ["TLV"] * 3 and files(tmp_path) == {}
    assert said.endswith("Nights written: 0. Failed: 3 (2026-10-28, 2026-10-29, 2026-10-30).\n"
                         "Stopped: 3 nights in a row failed. The service is not answering.\n"
                         "Ask for nothing more today, and tell the session.\n")


@pytest.mark.parametrize("answers", [{"ATH": SILENCE, "LHR": SILENCE}, {1: EMPTY, 2: SILENCE, 3: EMPTY},
                                     {"TLV": Reply(503, JSON, b"{}")}])
def test_one_call_unanswered_in_the_three_nights_is_the_service_not_answering(ask_nights, answers):
    code, said = ask_nights(Service(answers), 44)
    assert code == 1 and "Failed: 3 (" in said and "The service is not answering." in said and "--since" not in said


def test_runs_with_no_weather_in_them_are_said_to_be_gone(ask_nights, tmp_path):
    service = Service({"TLV": EMPTY})
    code, said = ask_nights(service, 44)
    assert code == 1 and len(service.calls) == 3 and files(tmp_path) == {}
    assert said.endswith("Nights written: 0. Failed: 3 (2026-10-28, 2026-10-29, 2026-10-30).\n"
                         "Stopped: 3 nights in a row failed. The service answers, but its replies hold no weather: "
                         "these runs may no longer be kept.\n"
                         "Tell the session. The way on is the same command with --since 2026-10-31\n")


def test_nights_that_fail_apart_do_not_end_the_run(ask_nights, tmp_path):
    """Two in a row, one that is good, and two more."""
    service = Service({1: SILENCE, 2: SILENCE, 6: SILENCE, 7: SILENCE})
    code, said = ask_nights(service, 6)
    assert code == 1 and len(Folder(tmp_path / "inputs").weather_runs()) == 2
    assert "Nights written: 2. Failed: 4 (2026-10-28, 2026-10-29, 2026-10-31, 2026-11-01).\nIf these nights" in said


def test_ctrl_c_leaves_nothing_half_written(tool, fetch, tmp_path, monkeypatch):
    code, said = fetch(Service({5: KeyboardInterrupt()}), "--go")
    assert code == 130 and Folder(tmp_path / "inputs").weather_runs() == RUNS[:1] and len(files(tmp_path)) == 1
    assert said.endswith("Stopped. Every file written is whole. Run the same command again for the rest.\n")

    write = Path.write_bytes

    def cut(path: Path, body: bytes) -> int:
        write(path, body[:10])
        raise KeyboardInterrupt
    monkeypatch.setattr(Path, "write_bytes", cut)
    assert fetch(Service(), "--go")[0] == 130
    monkeypatch.undo()
    assert len(files(tmp_path)) == 1


def test_what_a_killed_run_leaves_is_no_weather_file(tool, tmp_path, monkeypatch):
    """A kill leaves the unfinished file behind, under a name that no reader of the folder takes for a stored one."""
    monkeypatch.setattr(Path, "replace", lambda *_: None)
    monkeypatch.setattr(Path, "unlink", lambda *_, **__: None)
    tool.save(tmp_path, RUNS[0], b"body")
    assert len(files(tmp_path)) == 1 and Folder(tmp_path).weather_runs() == []


# --- what it cannot start with ---------------------------------------------------------------------------------------

def test_no_model_and_no_position_for_ben_gurion_are_refused(tool, fetch, tmp_path, monkeypatch, capsys):
    assert tool.main(["fetch", "--model", str(tmp_path / "none"), "--out", str(tmp_path / "inputs")]) == 2
    assert capsys.readouterr().err == f"No model in {tmp_path / 'none'}.\n"
    monkeypatch.delitem(airports.POSITIONS, "TLV")
    service = Service()
    code, said = fetch(service, "--go")
    assert code == 2 and service.calls == []
    assert said == "Ben Gurion has no position in src/timeline/airports.py, so every night would fail. Nothing done.\n"


def test_a_strange_file_among_the_weather_is_named(fetch, tmp_path):
    (tmp_path / "inputs" / "weather").mkdir(parents=True)
    (tmp_path / "inputs" / "weather" / "notes.txt").write_text("x")
    code, said = fetch(Service(), "--go")
    assert code == 2 and "weather/notes.txt" in said


def test_the_output_folder_is_made_before_the_first_call(tool, model_dir, tmp_path, capsys):
    (tmp_path / "inputs").write_text("a file, not a folder")
    service = Service()
    code = tool.main(["fetch", "--model", str(model_dir), "--out", str(tmp_path / "inputs"), "--go"],
                     get=service.get, clock=service.clock, sleep=service.sleep)
    err = capsys.readouterr().err
    assert code == 2 and service.calls == []
    assert err.startswith("Stopped by an error on this Mac: ") and str(tmp_path) in err and err.count("\n") == 1
    assert err.endswith(". No file is half-written: mend it and run the same command again.\n")


@pytest.mark.parametrize("body", [b"", b"cut short", weather_body(RUNS[1], ["TLV"], {}, None)],
                         ids=["empty", "damaged", "another night's"])
@pytest.mark.parametrize("command", ["fetch", "upload"])
def test_a_night_file_that_cannot_be_read_is_named_with_what_to_do(fetch, upload, here, tmp_path, command, body):
    """Before the first call and the first put: no role can delete a stored file, and one that cannot be read would
    stop every night after it."""
    path = tmp_path / "inputs" / weather_key(RUNS[2])
    path.write_bytes(body)
    bucket, service = state(), Service()
    code, said = fetch(service, "--go") if command == "fetch" else upload(bucket, "--go")
    assert code == 2 and service.calls == [] and list(bucket.objects) == [STATE_KEY]
    assert said.endswith(f"Delete {path} and fetch again.\n") and said.count("\n") == 1


# --- the upload ------------------------------------------------------------------------------------------------------

@pytest.fixture
def here(tmp_path) -> dict[str, bytes]:
    """Three nights' files in tmp_path/inputs, by their keys."""
    bodies = {weather_key(run): weather_body(run, asked, dict.fromkeys(asked, GOOD), None)
              for run, asked in zip(RUNS, ASKED)}
    for key, body in bodies.items():
        (tmp_path / "inputs" / key).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "inputs" / key).write_bytes(body)
    (tmp_path / "inputs" / "weather" / ".DS_Store").write_bytes(b"x")
    return bodies


@pytest.fixture
def upload(tool, tmp_path, capsys):
    """The command `upload` from tmp_path/inputs to a bucket in memory: its exit code and what it printed."""
    def run(bucket: MemoryBucket, *more: str) -> tuple[int, str]:
        def opener(name: str) -> MemoryBucket:
            assert name == bucket.name
            return bucket
        code = tool.main(["upload", "--from", str(tmp_path / "inputs"), "--state-bucket", bucket.name, *more],
                         opener=opener)
        out, err = capsys.readouterr()
        return code, out + err
    return run


def state(**objects: bytes) -> MemoryBucket:
    """The publisher's private bucket, with the state it writes every night."""
    return MemoryBucket("the-state-bucket", {STATE_KEY: b"{}"} | objects)


HERE = "Bucket: the-state-bucket.\nWeather files here: 3. In the bucket already: "


def test_without_the_go_nothing_is_uploaded(upload, here):
    bucket = state(**{weather_key(RUNS[0]): b"the night's own"})
    assert upload(bucket) == (0, (HERE + "1. To upload: 2.\n"
                                  "Nothing was uploaded. Add --go to upload them. They stay in the bucket for good.\n"))
    assert bucket.ops == [("read", STATE_KEY), ("list", "weather/")] and len(bucket.objects) == 2


def test_an_upload_never_replaces_a_file(upload, here):
    first, second, third = here
    bucket = state(**{first: b"the night's own"})
    assert upload(bucket, "--go") == (0, HERE + "1. To upload: 2.\nUploaded: 2.\n")
    assert bucket.objects == {STATE_KEY: b"{}", first: b"the night's own", second: here[second], third: here[third]}
    assert bucket.ops[2:] == [("put_new", second), ("put_new", third)]
    assert upload(bucket, "--go")[1].endswith("To upload: 0.\nUploaded: 0.\n")


def test_a_file_the_night_wrote_meanwhile_is_left_alone(upload, here):
    second = weather_key(RUNS[1])
    bucket = state()
    bucket.hooks["put_new", second] = lambda: bucket.force(second, b"the night's own")
    code, said = upload(bucket, "--go")
    assert code == 0 and bucket.objects == here | {second: b"the night's own", STATE_KEY: b"{}"}
    assert said.endswith("Uploaded: 2. Written there by a night meanwhile, and left as they are: 1.\n")


@pytest.mark.parametrize("go", [(), ("--go",)])
def test_a_bucket_that_is_not_the_publishers_is_refused(upload, here, go):
    """The site's own bucket, say: a wrong name pasted must not leave files where no role can delete them."""
    bucket = MemoryBucket("another-bucket", {"index.html": b"x"})
    assert upload(bucket, *go) == (2, ("another-bucket holds no state/published.json, so it is not the publisher's "
                                       "private bucket. Nothing was uploaded. Use the publish stack's "
                                       "StateBucketName output.\n"))
    assert list(bucket.objects) == ["index.html"]


@pytest.mark.parametrize("name", ["s3://the-state-bucket", "the-state-bucket/", ""])
def test_what_is_no_buckets_name_is_said_in_one_line(tool, here, tmp_path, capsys, name):
    """By boto3's own check of a name, made before it sends anything. The address is this machine's, where nothing
    listens, so that no test reaches AWS whatever that check does."""
    def opener(name: str) -> S3Bucket:
        return S3Bucket(boto3.client("s3", region_name="il-central-1", endpoint_url="http://127.0.0.1:9",
                                     aws_access_key_id="x", aws_secret_access_key="x"), name)
    given = ["upload", "--from", str(tmp_path / "inputs"), "--state-bucket", name, "--go"]
    assert tool.main(given, opener=opener) == 2
    out, err = capsys.readouterr()
    assert out == "" and err == (f"{name!r} is not a bucket's name. Use the publish stack's StateBucketName output as "
                                 "it is, without s3://. Nothing was uploaded.\n")


def test_an_aws_error_is_one_plain_line(tool, upload, here, tmp_path, capsys):
    refused = ClientError({"Error": {"Code": "AccessDenied", "Message": "Access Denied"}}, "PutObject")
    said = ("Stopped by an AWS error: An error occurred (AccessDenied) when calling the PutObject operation: Access "
            "Denied. ")
    before = "Nothing was uploaded. Mend it and run the same command again.\n"
    bucket = state()
    bucket.fail["read", STATE_KEY] = [refused]
    assert upload(bucket, "--go") == (2, said + before)
    bucket = state()
    bucket.fail["put_new", weather_key(RUNS[1])] = [refused]
    code, out = upload(bucket, "--go")
    assert code == 2 and out == HERE + "0. To upload: 3.\n" + said + (
        "Some files may be up already: the same command sends the rest.\n")
    assert upload(bucket, "--go")[1].endswith("In the bucket already: 1. To upload: 2.\nUploaded: 2.\n")

    def opener(name: str):
        raise ProfileNotFound(profile="flights-sam")
    given = ["upload", "--from", str(tmp_path / "inputs"), "--state-bucket", "b"]
    assert tool.main(given, opener=opener) == 2
    said = "Stopped by an AWS error: The config profile (flights-sam) could not be found. "
    assert capsys.readouterr().err == said + before


def test_nothing_to_upload_and_another_identity_are_refused(tool, upload, here, tmp_path, capsys):
    def opener(name: str):
        raise tool.Refused("AWS identity someone else: nothing read")
    given = ["upload", "--state-bucket", "b", "--go", "--from"]
    assert tool.main([*given, str(tmp_path / "inputs")], opener=opener) == 2
    assert capsys.readouterr().err == "AWS identity someone else: nothing read\n"
    assert tool.main([*given, str(tmp_path)], opener=lambda name: pytest.fail("the bucket was opened")) == 2
    assert capsys.readouterr().err == f"No weather file in {tmp_path}.\n"


def test_the_bucket_is_opened_by_the_checks_own_identity_check(tool):
    import inspect

    import nightly_check
    assert inspect.signature(tool.main).parameters["opener"].default is nightly_check.open_bucket
    assert tool.Refused is nightly_check.Refused
