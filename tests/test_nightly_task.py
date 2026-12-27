"""The nightly build as a program of its own (src/nightly/task.py; docs/nightly-container.md, sections 3 and 5): its
limit and the reason in the failure ping, the task's id and memory from ECS, the S3 client, and the program whole.

No test here may end the test run: an unanswered SIGTERM or a real hard stop would, and the mutation check would then
report an error, or count a catch that no test made. So harmless signal handlers are in place before any Stop is
entered, `faulthandler` is a recorder but in the child program's test, and every stand-in build ends by itself."""
from __future__ import annotations

import ast
import dataclasses
import inspect
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import boto3
import duckdb
import pytest

import model.build
import nightly.handler
from nightly import task
from nightly.archive import DOWNLOAD_WORKERS
from nightly.bucket import MemoryBucket
from nightly.handler import Config, run
from nightly.task import Reporter, Stop, Stopped, fetch_json, limit_seconds, main, s3_buckets, this_task
from nightly_helpers import NOW, RUNTIME, archive_bucket, fake_build, small_archive

HC = "https://hc-ping.com/abc"
SRC = Path(task.__file__).resolve().parent.parent
METADATA = "http://169.254.170.2/v4/abc"
TASK_ID = "0123456789abcdef0123456789abcdef"
REPLY = {"TaskARN": f"arn:aws:ecs:il-central-1:111122223333:task/c/{TASK_ID}", "Limits": {"CPU": 2, "Memory": 4096}}
SIGNALS = (signal.SIGALRM, signal.SIGTERM)
BUCKETS = {"ARCHIVE_BUCKET": "flights-archive-archive", "MODEL_BUCKET": "flights-archive-model"}


class Recorder:
    """Stands in for `faulthandler`: the real hard stop would end the test run with it."""

    def __init__(self):
        self.calls = []

    def dump_traceback_later(self, timeout, **kwargs):
        self.calls.append((timeout, kwargs))

    def cancel_dump_traceback_later(self):
        self.calls.append("cancelled")


def harmless(number, frame):
    pass


@pytest.fixture(autouse=True)
def hard_stop(monkeypatch) -> Recorder:
    recorder = Recorder()
    monkeypatch.setattr(task, "faulthandler", recorder)
    before = {number: signal.signal(number, harmless) for number in SIGNALS}
    yield recorder
    signal.setitimer(signal.ITIMER_REAL, 0)
    for number, handler in before.items():
        signal.signal(number, handler)


@pytest.fixture(autouse=True)
def own_home(monkeypatch, tmp_path):
    """DuckDB's extensions live under HOME: a run() that really looks for them finds none of this machine's own."""
    monkeypatch.setenv("HOME", str(tmp_path))


@pytest.fixture
def archive(tmp_path) -> MemoryBucket:
    return archive_bucket(*small_archive(tmp_path / "source"))


@pytest.fixture
def models() -> MemoryBucket:
    return MemoryBucket("flights-archive-model")


@pytest.fixture
def server():
    """A server on this machine: its address, and each request it saw as (method, path, body). It answers a write to S3
    (a PUT) a second late, and everything else at once, with REPLY."""
    seen, closing = [], threading.Event()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # as S3's: botocore sends a write's body once told to continue

        def answer(self):
            seen.append((self.command, self.path, self.rfile.read(int(self.headers.get("Content-Length", 0)))))
            body = json.dumps(REPLY).encode()
            if self.command == "PUT":
                closing.wait(1)
                body = b""
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_PUT = answer

        def log_message(self, *args):
            pass

    class QuietServer(ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            pass  # a stopped call hangs up on purpose; don't print the broken pipe

    httpd = QuietServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True).start()  # 0.02 s: a quick shutdown
    yield f"http://127.0.0.1:{httpd.server_port}", seen
    closing.set()
    httpd.shutdown()
    httpd.server_close()


def own_settings(folder: Path) -> dict[str, str]:
    """The settings that keep boto3 off this machine's own AWS accounts and DuckDB off its home folder."""
    return {"HOME": str(folder), "AWS_CONFIG_FILE": str(folder / "aws-config"),
            "AWS_SHARED_CREDENTIALS_FILE": str(folder / "aws-credentials"), "AWS_EC2_METADATA_DISABLED": "true"}


@pytest.fixture
def made_up_aws(monkeypatch, tmp_path):
    """No AWS setting of this machine's reaches a client made in the test, nor one of the test's a later client."""
    for name in [name for name in os.environ if name.startswith("AWS_")]:
        monkeypatch.delenv(name)
    for name, value in own_settings(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "made-up")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "made-up")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "il-central-1")
    monkeypatch.setattr(boto3, "DEFAULT_SESSION", None)  # an earlier test's session may hold the machine's settings


def slow_build(after: Callable[[], None] = lambda: None) -> Callable[..., dict[str, int]]:
    """A stand-in build of 5 s in short steps, then a good one, so that a stop that never comes fails an assertion.
    `after` is called as it ends, however it ends."""
    def build(**kwargs):
        try:
            for _ in range(100):
                time.sleep(0.05)
            return fake_build([])(**kwargs)
        finally:
            after()
    return build


def broken_build(**kwargs):
    raise ValueError("stop")


def pinger(pings: list, during: dict[str, Callable[[], None]] | None = None) -> Callable[[str, str], None]:
    """Collects the pings; `during` holds what happens while the ping to an address is under way."""
    def ping(url, message):
        pings.append((url, message))
        (during or {}).get(url, lambda: None)()
    return ping


def night(tmp_path: Path, stop: Stop, ping, archive, models, build) -> dict:
    """The proven run() under `stop`, reported as main() has it reported."""
    cfg = Config(archive_bucket=archive.name, model_bucket=models.name, healthcheck_url=HC, work_dir=tmp_path / "work")
    with stop:
        return run(cfg, archive, models, RUNTIME, lambda: NOW, Reporter(stop, ping), build=build,
                   extensions=lambda: [])


def sigterm() -> None:
    signal.raise_signal(signal.SIGTERM)


# the settings, and what ECS tells the task

def test_the_constants():
    assert (task.LIMIT_SECONDS, task.HARD_STOP_AFTER) == (1080, 60)


def test_limit_seconds():
    assert limit_seconds({}) == 1080 and limit_seconds({"LIMIT_SECONDS": "90"}) == 90
    for text in ("0", "-5", "18m", ""):
        with pytest.raises(ValueError, match="LIMIT_SECONDS"):
            limit_seconds({"LIMIT_SECONDS": text})


def test_the_tasks_id_and_memory_come_from_the_metadata_address():
    asked = []

    def fetch(url, timeout):
        asked.append((url, timeout))
        return REPLY

    assert this_task({"ECS_CONTAINER_METADATA_URI_V4": METADATA}, fetch) == (TASK_ID, 4096)
    assert asked == [(f"{METADATA}/task", 5)]


def _no_answer(url, timeout):
    raise OSError("timed out")


@pytest.mark.parametrize("fetch, has_id, memory", [
    (_no_answer, False, 0),
    (lambda url, timeout: json.loads("<html>"), False, 0),
    (lambda url, timeout: {"Limits": REPLY["Limits"]}, False, 4096),
    (lambda url, timeout: REPLY | {"TaskARN": 7}, False, 4096),
    (lambda url, timeout: REPLY | {"TaskARN": ""}, False, 4096),
    (lambda url, timeout: REPLY | {"TaskARN": REPLY["TaskARN"].removesuffix(TASK_ID)}, False, 4096),
    (lambda url, timeout: REPLY | {"TaskARN": REPLY["TaskARN"] + "-old"}, False, 4096),
    (lambda url, timeout: {"TaskARN": REPLY["TaskARN"]}, True, 0),
], ids=["no answer", "not JSON", "no TaskARN", "a TaskARN that is not text", "an empty TaskARN",
        "a TaskARN that ends in /", "a TaskARN whose end is not hexadecimal", "no Limits"])
def test_a_metadata_address_that_fails_never_stops_the_night(caplog, fetch, has_id, memory):
    task_id, memory_mb = this_task({"ECS_CONTAINER_METADATA_URI_V4": METADATA}, fetch)
    assert len(task_id) == 32 and int(task_id, 16) and (task_id == TASK_ID) == has_id
    assert memory_mb == memory
    assert [record.levelname for record in caplog.records] == ["WARNING"]


def test_outside_ecs_the_id_is_random():
    asked = []
    first, second = (this_task({}, lambda *args: asked.append(args)) for _ in range(2))
    assert first[0] != second[0] and first[1] == second[1] == 0 and asked == []


def test_fetch_json_reads_a_local_address(server):
    base, seen = server
    assert fetch_json(f"{base}/v4/abc/task", 5) == REPLY
    assert seen == [("GET", "/v4/abc/task", b"")]


# the limit, and a stop from outside

def test_the_limit_stops_a_build_and_says_so(tmp_path, archive, models):
    pings = []
    with pytest.raises(Stopped):
        night(tmp_path, Stop(0.3), pinger(pings), archive, models, slow_build())
    assert pings == [(f"{HC}/start", ""), (f"{HC}/fail", "Stopped: stopped at the 0.005-minute limit")]
    assert models.objects == {}


def test_a_duckdb_statement_is_stopped(tmp_path, archive, models):
    """DuckDB puts its own error in place of ours, so the reason is the reporter's to add. The limit starts here once
    the statement is about to run: one that ends before gives another message."""
    def build(**kwargs):
        con = duckdb.connect(config={"memory_limit": "500MB", "threads": 2, "temp_directory": str(tmp_path / "temp")})
        try:
            signal.setitimer(signal.ITIMER_REAL, 0.3)
            con.execute("COPY (SELECT hash(range) h, range r FROM range(10000000) ORDER BY h) "
                        f"TO '{tmp_path / 'sorted.parquet'}' (FORMAT PARQUET)")
        finally:
            con.close()
        return fake_build([])(**kwargs)

    pings = []
    with pytest.raises(RuntimeError):
        night(tmp_path, Stop(600), pinger(pings), archive, models, build)
    assert pings[1:] == [(f"{HC}/fail", "stopped at the 10-minute limit: RuntimeError: Query interrupted")]


def test_sigterm_is_a_failure_with_its_reason(tmp_path, archive, models):
    def build(**kwargs):
        sigterm()
        return fake_build([])(**kwargs)

    pings = []
    with pytest.raises(Stopped):
        night(tmp_path, Stop(600), pinger(pings), archive, models, build)
    assert pings == [(f"{HC}/start", ""), (f"{HC}/fail", "Stopped: stopped by ECS (SIGTERM)")]
    assert models.objects == {}


@pytest.mark.parametrize("limit, during, build, error, words", [
    (0.3, {f"{HC}/fail": sigterm}, slow_build(), Stopped, "stopped at the 0.005-minute limit"),
    (0.3, {}, slow_build(sigterm), Stopped, "stopped at the 0.005-minute limit"),
    (600, {f"{HC}/fail": sigterm}, broken_build, ValueError, "stop"),
], ids=["inside the failure ping", "as the stopped build ends", "inside an ordinary failure's ping"])
def test_only_the_first_stop_counts(tmp_path, archive, models, limit, during, build, error, words):
    """And none counts once a failure is being reported: the night ends with that failure, in its own words."""
    pings = []
    with pytest.raises(error, match=f"^{words}$"):
        night(tmp_path, Stop(limit), pinger(pings, during), archive, models, build)
    assert pings == [(f"{HC}/start", ""), (f"{HC}/fail", f"{error.__name__}: {words}")]


def test_a_stop_after_the_success_ping_changes_nothing(tmp_path, archive, models):
    pings = []
    summary = night(tmp_path, Stop(600), pinger(pings, {HC: sigterm}), archive, models, fake_build([]))
    assert summary["action"] == "built"
    assert pings == [(f"{HC}/start", ""), (HC, json.dumps(summary))]


def test_a_success_ping_is_never_given_a_reason(tmp_path, archive, models):
    """A stop can be lost on its way out of a library that drops errors, as logging does: a night that then succeeds
    still sends its summary, and nothing in front."""
    def build(**kwargs):
        try:
            sigterm()
        except Stopped:
            pass
        return fake_build([])(**kwargs)

    pings = []
    summary = night(tmp_path, Stop(600), pinger(pings), archive, models, build)
    assert pings[1:] == [(HC, json.dumps(summary))]


def test_a_stop_during_the_start_ping_ends_the_night(tmp_path, archive, models):
    """No /fail then: run() reports only what comes after its start ping. A start with no end sends an email within the
    hour."""
    pings = []
    with pytest.raises(Stopped, match="SIGTERM"):
        night(tmp_path, Stop(600), pinger(pings, {f"{HC}/start": sigterm}), archive, models, fake_build([]))
    assert archive.ops == [] and pings == [(f"{HC}/start", "")]


def test_a_stop_during_the_copy_is_still_reported(tmp_path, models):
    class SlowBucket(MemoryBucket):
        def download(self, key, path):
            time.sleep(0.05)
            super().download(key, path)

    archive = SlowBucket("flights-archive-archive", {f"raw/{n:03}": b"a board" for n in range(200)})
    pings = []
    with pytest.raises(Stopped):
        night(tmp_path, Stop(0.2), pinger(pings), archive, models, fake_build([]))
    assert [url for url, _ in pings] == [f"{HC}/start", f"{HC}/fail"]
    assert "stopped at the 0.00333333-minute limit" in pings[1][1]
    assert "download" in {op for op, _ in archive.ops}


def test_a_stop_inside_an_s3_call_is_not_retried_away(server, made_up_aws, monkeypatch):
    """The server answers after a second, and the stop comes at half of one: a call that tries again gets its answer,
    and the night would go on past its limit."""
    base, seen = server
    monkeypatch.setenv("AWS_ENDPOINT_URL_S3", base)
    _, models = s3_buckets(Config("the-archive", "the-models"))
    with Stop(0.5) as stop:
        stop.armed = True
        with pytest.raises(Exception, match="stopped at the 0.00833333-minute limit"):
            models.put_new("latest.json", b"{}")
    assert seen == [("PUT", "/the-models/latest.json", b"{}")]


def test_an_ordinary_failure_keeps_its_own_words(tmp_path, archive, models):
    pings = []
    with pytest.raises(ValueError):
        night(tmp_path, Stop(600), pinger(pings), archive, models, broken_build)
    assert pings == [(f"{HC}/start", ""), (f"{HC}/fail", "ValueError: stop")]


def test_leaving_puts_signals_and_timers_back(hard_stop):
    with Stop(1080):
        assert harmless not in [signal.getsignal(number) for number in SIGNALS]
        assert 0 < signal.getitimer(signal.ITIMER_REAL)[0] <= 1080
        assert hard_stop.calls == [(1140, {"exit": True, "file": 2})]
    assert [signal.getsignal(number) for number in SIGNALS] == [harmless, harmless]
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)
    assert hard_stop.calls[1:] == ["cancelled"]


def child(tmp_path: Path, *args: str, timeout: float, **env: str) -> subprocess.CompletedProcess:
    """Python in a process of its own, with this repository's code and none of this machine's settings: the tests'
    network guard does not reach it."""
    env |= own_settings(tmp_path) | {"PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([sys.executable, *args], cwd=tmp_path, env=env, capture_output=True, text=True,
                          timeout=timeout)


def test_the_hard_stop_ends_a_program_that_answers_nothing(tmp_path):
    ran = child(tmp_path, "-c", "import signal, time\n"
                                "from nightly.task import Stop\n"
                                "signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGALRM})\n"
                                "with Stop(0.5, hard_after=0.5):\n"
                                "    time.sleep(10)\n", timeout=20)
    assert ran.returncode == 1
    assert "Timeout (" in ran.stderr and "most recent call first" in ran.stderr


# the S3 client

def test_the_two_buckets_come_in_their_order(made_up_aws):
    archive, models = s3_buckets(Config("the-archive", "the-models"))
    assert (archive.name, models.name) == ("the-archive", "the-models")
    assert archive.client is models.client
    assert archive.client.meta.config.max_pool_connections == DOWNLOAD_WORKERS


# the program

def moved(tmp_path: Path, **kw) -> Callable[..., dict]:
    """The proven run(), its work folder under tmp_path; `kw` adds arguments main() does not give."""
    def run_there(cfg, *args, **kwargs):
        return run(dataclasses.replace(cfg, work_dir=tmp_path / "work"), *args, **kwargs, **kw)
    return run_there


def test_main_builds_and_returns_0(tmp_path, capsys, archive, models):
    def fetch(url, timeout):
        time.sleep(0.2)  # the summary's figures are in tenths of a second, and this build can take less than one
        return REPLY

    handlers = list(logging.getLogger().handlers)
    code = main([], BUCKETS | {"ECS_CONTAINER_METADATA_URI_V4": METADATA}, run=moved(tmp_path),
                buckets=lambda cfg: (archive, models), fetch=fetch)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines[0] == f"task {TASK_ID}, 4096 MB, limit 1080 s"
    [summary] = [json.loads(line) for line in lines if line.startswith("{")]
    assert summary["action"] == "built" and summary["rows"]["flights"] == 3
    assert summary["build_id"].endswith("-01234567") and summary["memory_mb"]["size"] == 4096
    assert 0 < summary["seconds_left"] < 1080
    assert f"models/{summary['build_id']}/flights.parquet" in models.objects
    assert logging.getLogger().handlers == handlers


def test_main_drill(tmp_path, capsys, archive, models):
    assert main(["--drill"], BUCKETS, run=moved(tmp_path), buckets=lambda cfg: (archive, models)) == 1
    assert "alert drill: nothing was read or written" in capsys.readouterr().out
    assert archive.ops == [] and models.ops == []


def test_main_failure(tmp_path, capsys, archive, models):
    def build(**kwargs):
        raise ValueError("a broken build")

    assert main([], BUCKETS, run=moved(tmp_path, build=build), buckets=lambda cfg: (archive, models)) == 1
    out = capsys.readouterr().out
    assert "Traceback" in out and "ValueError: a broken build" in out


def test_main_refuses_an_unknown_argument(capsys):
    called = []
    with pytest.raises(SystemExit) as end:
        main(["--dril"], BUCKETS, run=lambda *args, **kwargs: called.append("run"),
             buckets=lambda cfg: called.append("buckets"))
    assert end.value.code == 2 and called == []
    assert "--dril" in capsys.readouterr().err


def test_main_stops_a_build_at_its_limit_and_says_so(tmp_path, server, archive, models):
    base, seen = server
    env = BUCKETS | {"LIMIT_SECONDS": "1", "HEALTHCHECK_URL": f"{base}/abc"}
    code = main([], env, run=moved(tmp_path, build=slow_build()), buckets=lambda cfg: (archive, models))
    assert code == 1
    assert [(method, path) for method, path, _ in seen] == [("POST", "/abc/start"), ("POST", "/abc/fail")]
    assert "stopped at the 0.0166667-minute limit" in seen[1][2].decode()


def test_a_stop_before_the_build_is_not_lost(tmp_path, server, archive, models):
    """The stop is answered before anything is asked of ECS or S3: one that comes that early ends the night after its
    start ping, and nothing is read."""
    base, seen = server

    def fetch(url, timeout):
        sigterm()
        return REPLY

    env = BUCKETS | {"HEALTHCHECK_URL": f"{base}/abc", "ECS_CONTAINER_METADATA_URI_V4": METADATA}
    code = main([], env, run=moved(tmp_path, build=fake_build([])), buckets=lambda cfg: (archive, models), fetch=fetch)
    assert code == 1 and seen == [("POST", "/abc/start", b"")]
    assert archive.ops == [] and models.ops == []


def test_it_runs_as_a_program(tmp_path):
    ran = child(tmp_path, "-m", "nightly.task", "--drill", timeout=60, ARCHIVE_BUCKET="drill-archive",
                MODEL_BUCKET="drill-models")
    assert ran.returncode == 1
    assert "alert drill: nothing was read or written" in ran.stdout and ran.stderr == ""


# the task runs what the nights so far proved

def reaches_into_a_module(source: str) -> list[str]:
    """Each place in `source` that sets an attribute of something it imports, or names setattr."""
    tree = ast.parse(source)
    imported = {(alias.asname or alias.name).split(".")[0] for node in ast.walk(tree)
                if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    found = [node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == "setattr"]
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            root = node.value
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name) and root.id in imported:
                found.append(ast.unparse(node))
    return found


def test_the_task_calls_the_proven_run_and_build():
    assert inspect.signature(main).parameters["run"].default is nightly.handler.run
    assert inspect.signature(nightly.handler.run).parameters["build"].default is model.build.build
    assert reaches_into_a_module("import model.build\nmodel.build.build = 1") == ["model.build.build"]
    assert reaches_into_a_module("from nightly import handler\nsetattr(handler, 'run', 1)") == ["setattr"]
    assert reaches_into_a_module(Path(task.__file__).read_text(encoding="utf-8")) == []
