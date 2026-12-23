"""The one-time tool for the past nights' weather (scripts/past_weather.py; docs/forecast-model.md, "Bad weather: the
one new factor", "The source"): what it says without the go, the pace, a refusal, a night that failed, running it again,
and the upload. Nothing here calls the service or AWS: the calls go to a made-up get on a made-up clock, and the bucket
is in memory. The model is a real build of three made-up boards, one each night at 01:15 UTC."""
from __future__ import annotations

import http.client
import importlib.util
import json
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

import model.build
from model_helpers import row, write_receipt, write_snapshot
from nightly.bucket import MemoryBucket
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
    for night, asked in zip(folder.weathers(), ASKED):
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
    assert "Stopped before 2026-10-30: one run makes at most 9 calls. Run the same command again tomorrow" in said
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
    assert "Refused on the night of 2026-10-28, asking for LHR: HTTP 400: This run is not kept any more\n" in said
    assert "--since 2026-10-29" in said


def test_a_refusal_keeps_the_nights_before_it(fetch, tmp_path):
    service = Service({4: Reply(200, "text/html", b"<html>")})
    code, said = fetch(service, "--go")
    assert code == 1 and len(service.calls) == 4 and Folder(tmp_path / "inputs").weather_runs() == RUNS[:1]
    assert "Refused on the night of 2026-10-29, asking for TLV: HTTP 200, not JSON but 'text/html'\n" in said
    assert "--since 2026-10-30" in said


@pytest.mark.parametrize("fault, why", [
    (TimeoutError("timed out"), "TimeoutError: timed out"), (http.client.IncompleteRead(b""), "IncompleteRead: "),
    (Reply(503, JSON, b"{}"), "HTTP 503"), (Reply(301, "text/html", b""), "HTTP 301"),
    (Reply(200, JSON, NULLS.encode()), "its reply holds no weather")])
def test_a_fault_loses_its_airport_alone(fetch, tmp_path, fault, why):
    service = Service({"ATH": fault})
    code, said = fetch(service, "--go")
    assert code == 0 and service.asked() == every()
    assert [night.arrived for night in Folder(tmp_path / "inputs").weathers()] == [
        ("TLV", "LHR"), ("TLV", "LHR", "VIE"), ("TLV", "VIE")]
    assert f"2026-10-29: written. 3 of 4 airports answered. The first that did not: ATH ({why}" in said


def test_a_failed_night_is_not_written_and_is_asked_for_again(fetch, tmp_path):
    service = Service({4: TimeoutError("timed out")})  # Ben Gurion, on the second night
    code, said = fetch(service, "--go")
    assert code == 1 and service.asked() == every()  # the nights after it are asked for all the same
    assert Folder(tmp_path / "inputs").weather_runs() == [RUNS[0], RUNS[2]]
    assert len(files(tmp_path)) == 2
    assert ("2026-10-29: NOT written. 3 of 4 airports answered. The first that did not: TLV (TimeoutError: timed out)\n"
            in said)
    assert said.endswith("Nights written: 2. Failed: 1 (2026-10-29).\n"
                         "Run the same command again: it asks for the failed nights alone.\n")
    service = Service()
    assert fetch(service, "--go")[0] == 0 and service.asked() == every((1,))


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


def test_without_the_go_nothing_is_uploaded(upload, here):
    first = weather_key(RUNS[0])
    bucket = MemoryBucket(objects={first: b"the night's own", "state/published.json": b"{}"})
    assert upload(bucket) == (0, ("Weather files here: 3. In the bucket already: 1. To upload: 2.\n"
                                  "Nothing was uploaded. Add --go to upload them. They stay in the bucket for good.\n"))
    assert bucket.ops == [("list", "weather/")] and len(bucket.objects) == 2


def test_an_upload_never_replaces_a_file(upload, here):
    first, second, third = here
    bucket = MemoryBucket(objects={first: b"the night's own"})
    assert upload(bucket, "--go") == (0, ("Weather files here: 3. In the bucket already: 1. To upload: 2.\n"
                                          "Uploaded: 2.\n"))
    assert bucket.objects == {first: b"the night's own", second: here[second], third: here[third]}
    assert bucket.ops == [("list", "weather/"), ("put_new", second), ("put_new", third)]
    assert upload(bucket, "--go")[1].endswith("To upload: 0.\nUploaded: 0.\n")


def test_a_file_the_night_wrote_meanwhile_is_left_alone(upload, here):
    second = weather_key(RUNS[1])
    bucket = MemoryBucket()
    bucket.hooks["put_new", second] = lambda: bucket.force(second, b"the night's own")
    code, said = upload(bucket, "--go")
    assert code == 0 and bucket.objects == here | {second: b"the night's own"}
    assert said.endswith("Uploaded: 2. Written there by a night meanwhile, and left as they are: 1.\n")


def test_a_file_that_cannot_be_read_stops_the_upload_before_it_starts(upload, here, tmp_path):
    """No role can delete a stored file, and one that cannot be read would stop every night after it."""
    third = weather_key(RUNS[2])
    for body in (b"cut short", here[weather_key(RUNS[0])]):  # the second: another night's file under this name
        (tmp_path / "inputs" / third).write_bytes(body)
        bucket = MemoryBucket()
        code, said = upload(bucket, "--go")
        assert code == 2 and third in said and bucket.objects == {}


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
