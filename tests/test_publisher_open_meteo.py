"""The one module that calls the weather service (src/publisher/open_meteo.py; docs/forecast-model.md, "Where it
runs"): the address, one call at a time, what a refusal is and that it stops the calls, what loses one airport alone,
the 300 seconds of the whole fetch, and get() against a server on 127.0.0.1. Nothing here calls the service: fetch() is
given a made-up get, and get() itself is only ever run with its own reader replaced."""
from __future__ import annotations

import http.client
import json
import threading
import time
import urllib.error
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from publisher import open_meteo
from publisher.open_meteo import Fetched, Reply, fetch, refusal
from test_timeline_words import israeli_machine  # noqa: F401  (a fixture: run as on the owner's Mac)

RUN = datetime(2026, 12, 10, 12)  # naive UTC
PLACES = [("TLV", (32.0, 34.9)), ("ATH", (38.0, 24.0)), ("LHR", (51.5, -0.5))]  # made-up positions
BODY = '{"utc_offset_seconds": 0, "hourly": {}}'
JSON = "application/json; charset=utf-8"
GOOD = Reply(200, JSON, BODY.encode())
HANG_S = 30  # how long a call that hangs would last: a test that waited for it fails, however busy the machine


def answering(answers: dict, calls: list, places=PLACES):
    """A made-up get: each airport's answer from `answers` (a Reply, an error to raise, or a function that gives
    either; a good reply when it has none), with its code and its time limit added to `calls`."""
    codes = {open_meteo.url(position, RUN): code for code, position in places}

    def get(url: str, timeout: float) -> Reply:
        calls.append((codes[url], timeout))
        answer = answers.get(codes[url], GOOD)
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        return answer
    return get


class Clock:
    """A made-up clock: it stands still until a test moves it."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# --- the address -----------------------------------------------------------------------------------------------------

def test_the_address(israeli_machine):
    assert open_meteo.url((32.0, 34.9), RUN) == (
        "https://single-runs-api.open-meteo.com/v1/forecast?latitude=32.0&longitude=34.9&run=2026-12-10T12:00"
        "&hourly=wind_gusts_10m,visibility,snowfall&models=ecmwf_ifs&forecast_days=5")


def test_the_airports_are_called_in_the_order_given():
    calls = []
    found = fetch(RUN, PLACES, answering({}, calls), Clock())
    assert [code for code, _ in calls] == ["TLV", "ATH", "LHR"]  # Ben Gurion first: the caller puts it there
    assert found == Fetched({"TLV": BODY, "ATH": BODY, "LHR": BODY}, None, {})


def test_never_two_calls_at_once():
    places = [(f"A{i:02}", (float(i), 0.0)) for i in range(16)]
    counting, two, inside, most = threading.Lock(), threading.Event(), 0, 0

    def get(url: str, timeout: float) -> Reply:
        nonlocal inside, most
        with counting:
            inside += 1
            most = max(most, inside)
            if inside > 1:
                two.set()
        two.wait(0.02)  # time for another call to come in beside this one, if any would
        with counting:
            inside -= 1
        return GOOD
    assert len(fetch(RUN, places, get).replies) == 16
    assert most == 1


# --- a refusal -------------------------------------------------------------------------------------------------------

HTML = Reply(200, "text/html", b"<html>Security Violation</html>")


@pytest.mark.parametrize("refused", [
    *(Reply(status, JSON, b'{"error": true, "reason": "Daily API request limit exceeded."}')
      for status in (400, 401, 403, 404, 429, 499)), HTML], ids=lambda reply: f"{reply.status} {reply.content_type}")
def test_a_refusal_stops_the_calls(refused):
    calls = []
    found = fetch(RUN, PLACES, answering({"ATH": refused}, calls), Clock())
    assert [code for code, _ in calls] == ["TLV", "ATH"]  # the refused one asked once, the third never
    assert found.replies == {"TLV": BODY}
    assert found.refused.startswith(f"HTTP {refused.status}")
    assert found.missing == {"ATH": found.refused, "LHR": open_meteo.NOT_ASKED}


@pytest.mark.parametrize("reply, why", [
    (Reply(429, JSON, b'{"error": true, "reason": "Daily limit exceeded."}'), "HTTP 429: Daily limit exceeded."),
    (Reply(400, JSON, json.dumps({"reason": "x" * 500}).encode()), "HTTP 400: " + "x" * 200),
    (Reply(403, "text/html", b"<html>Security Violation</html>"), "HTTP 403"),
    (Reply(403, "", b"\xff\xfe"), "HTTP 403"),
    (Reply(400, JSON, b'["reason"]'), "HTTP 400"),
    (Reply(400, JSON, b'{"reason": 7}'), "HTTP 400"),
    (Reply(400, JSON, b'{"reason": ""}'), "HTTP 400"),
    (Reply(403, JSON, b"[" * 200_000), "HTTP 403"),  # nested past what json.loads can follow
    (Reply(400, JSON, b'{"reason": "a\\ud800b"}'), "HTTP 400: a?b"),  # half a character: no UTF-8 file could hold it
    (HTML, "HTTP 200, not JSON but 'text/html'"),
    (Reply(200, "", BODY.encode()), "HTTP 200, not JSON but ''"),
    (Reply(200, "text/plain", b'{"reason": "Paused."}'), "HTTP 200, not JSON but 'text/plain': Paused."),
    (Reply(200, "x" * 500, b""), f"HTTP 200, not JSON but '{'x' * 200}'"),
    (GOOD, None),
    (Reply(200, "Application/JSON", b""), None),
    (Reply(200, JSON, b"<html>"), None),  # by its content type alone: the reader of the hours finds none in it
    (Reply(302, "text/html", b""), None),
    (Reply(399, "text/html", b""), None),
    (Reply(500, "text/html", b""), None),
])
def test_what_a_refusal_is_and_the_reason_it_gives(reply, why):
    assert refusal(reply) == why


# --- one airport lost ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer, why", [
    (TimeoutError("timed out"), "TimeoutError: timed out"),
    (urllib.error.URLError("no route"), "URLError: <urlopen error no route>"),
    (ConnectionResetError("reset"), "ConnectionResetError: reset"),
    (http.client.IncompleteRead(b"12", 5), "IncompleteRead: IncompleteRead(2 bytes read, 5 more expected)"),
    (Reply(302, "text/html", b""), "HTTP 302"),
    (Reply(500, "text/html", b"<html>"), "HTTP 500"),
    (Reply(503, JSON, b'{"reason": "Overloaded."}'), "HTTP 503"),
], ids=lambda value: value if isinstance(value, str) else "")
def test_a_timeout_a_broken_connection_and_a_500_lose_one_airport(answer, why):
    calls = []
    found = fetch(RUN, PLACES, answering({"ATH": answer}, calls), Clock())
    assert [code for code, _ in calls] == ["TLV", "ATH", "LHR"]  # asked once each
    assert found == Fetched({"TLV": BODY, "LHR": BODY}, None, {"ATH": why})


def test_an_errors_text_is_cut():
    junk = http.client.BadStatusLine("x" * 60_000)
    found = fetch(RUN, PLACES[:1], answering({"TLV": junk}, []), Clock())
    assert found.missing == {"TLV": "BadStatusLine: " + "x" * 200}


def test_an_empty_body_is_kept_as_it_came():
    found = fetch(RUN, PLACES[:1], answering({"TLV": Reply(200, JSON, b"")}, []), Clock())
    assert found == Fetched({"TLV": ""}, None, {})


def test_a_byte_that_is_not_utf_8_ends_nothing():
    found = fetch(RUN, PLACES[:1], answering({"TLV": Reply(200, JSON, b'{"a": "\xff"}')}, []), Clock())
    assert found == Fetched({"TLV": '{"a": "\ufffd"}'}, None, {})


def test_a_fault_of_the_code_is_no_lost_airport():
    with pytest.raises(KeyError):
        fetch(RUN, PLACES, answering({"ATH": KeyError("x")}, []), Clock())


# --- the 300 seconds -------------------------------------------------------------------------------------------------

def test_90_airports_at_2_5_seconds_each_all_arrive():
    places = [(f"A{i:02}", (float(i), 0.0)) for i in range(90)]
    clock, calls = Clock(), []

    def answer() -> Reply:
        clock.now += 2.5
        return GOOD
    found = fetch(RUN, places, answering({code: answer for code, _ in places}, calls, places), clock)
    assert found == Fetched({code: BODY for code, _ in places}, None, {})
    assert calls == [(code, 10) for code, _ in places]  # the last one begun at 222.5 s, with its whole 10 s


def test_the_300_seconds():
    clock, calls = Clock(), []

    def slow() -> Reply:
        clock.now += 295
        return GOOD

    def no_answer() -> Reply:
        clock.now += 5
        raise TimeoutError("timed out")
    found = fetch(RUN, PLACES, answering({"TLV": slow, "ATH": no_answer}, calls), clock)
    assert calls == [("TLV", 10), ("ATH", 5)]  # begun at 0 s and at 295 s; at 300 s nothing starts
    assert found == Fetched({"TLV": BODY}, None, {"ATH": "TimeoutError: timed out", "LHR": open_meteo.LATE})


def test_a_call_that_hangs_is_left_at_the_end_and_none_runs_beside_it(monkeypatch):
    monkeypatch.setattr(open_meteo, "TOTAL_S", 1)  # on the real clock
    monkeypatch.setattr(open_meteo, "CALL_S", 0.1)  # long past when the fetch ends: LHR is not begun even then
    calls, let_go, ended, threads = [], threading.Event(), [], []

    def hang() -> Reply:
        threads.append(threading.current_thread())
        let_go.wait(HANG_S)
        ended.append("ATH")
        return GOOD
    try:
        found = fetch(RUN, PLACES, answering({"ATH": hang}, calls))
        assert ended == []
    finally:
        let_go.set()
    assert found == Fetched({"TLV": BODY}, None, {"ATH": open_meteo.LATE, "LHR": open_meteo.LATE})
    threads[0].join(HANG_S)
    assert [code for code, _ in calls] == ["TLV", "ATH"]  # LHR neither beside the call that hung nor after it


def test_the_fetch_ends_when_nothing_answers(monkeypatch):
    monkeypatch.setattr(open_meteo, "TOTAL_S", 0.2)  # on the real clock: nothing ends to wake the fetch
    let_go, ended = threading.Event(), []

    def hang() -> Reply:
        let_go.wait(HANG_S)
        ended.append("a call")
        return GOOD
    try:
        found = fetch(RUN, PLACES, answering(dict.fromkeys(("TLV", "ATH", "LHR"), hang), []))
        assert ended == []
    finally:
        let_go.set()
    assert found == Fetched({}, None, dict.fromkeys(("TLV", "ATH", "LHR"), open_meteo.LATE))


# --- get(), against a server on 127.0.0.1 ----------------------------------------------------------------------------

DRIPS, DRIP_S = 300, 0.05  # a drip lasts 15 s in all, unless the reader hangs up
CHUNK = f"{len(BODY):x}\r\n{BODY}\r\n".encode()
CHUNKED = {"/chunked": CHUNK * 2 + b"0\r\n\r\n", "/chunked-cut-short": CHUNK}  # the second has no last chunk


@pytest.fixture
def server():
    """A server on 127.0.0.1: its address, and what it saw: each request's path and headers, and a drip read whole."""
    seen = {"paths": [], "headers": {}, "drips": 0}
    let_go = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        wbufsize = -1  # headers and body leave in one write, so a busy machine cannot part a refusal from its reason

        def do_GET(self):
            seen["paths"].append(self.path)
            seen["headers"] = dict(self.headers.items())
            status = {"/moved": 302, "/down": 503}.get(self.path, 403 if self.path.startswith("/refused") else 200)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            if self.path == "/moved":
                self.send_header("Location", "/ok")
            drip = self.path.endswith("drip")
            if self.path in CHUNKED:
                self.send_header("Transfer-Encoding", "chunked")
            else:
                self.send_header("Content-Length", str(
                    DRIPS if drip else 100 if self.path.endswith("cut-short") else len(BODY)))
            self.end_headers()
            if drip:
                for _ in range(DRIPS):
                    self.wfile.write(b" ")
                    self.wfile.flush()
                    let_go.wait(DRIP_S)
                seen["drips"] += 1
            else:
                self.wfile.write(CHUNKED.get(self.path, BODY.encode()))

        def log_message(self, *args):
            pass

    class QuietServer(ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            pass  # the drip's reader hangs up on purpose; don't print the broken pipe

    httpd = QuietServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True).start()  # 0.02 s: a quick shutdown
    yield f"http://127.0.0.1:{httpd.server_port}", seen
    let_go.set()
    httpd.shutdown()
    httpd.server_close()


def test_get_refuses_another_host_and_a_redirect(server, monkeypatch):
    base, seen = server
    moved = open_meteo._read(f"{base}/moved", HANG_S)
    assert moved.status == 302 and seen["paths"] == ["/moved"]  # a reply like another, and not followed
    asked = []
    monkeypatch.setattr(open_meteo, "_read", lambda url, timeout: asked.append((url, timeout)) or GOOD)
    for url in (f"{base}/ok", "https://example.org/v1/forecast", f"http://{open_meteo.HOST}/v1/forecast",
                f"https://{open_meteo.HOST}.example.org/v1/forecast", f"https://{open_meteo.HOST}@example.org/",
                f"https://{open_meteo.HOST}:8443/v1/forecast"):
        with pytest.raises(ValueError, match="is not an address of single-runs-api.open-meteo.com"):
            open_meteo.get(url, 7)
    assert asked == []
    address = open_meteo.url((32.0, 34.9), RUN)
    assert open_meteo.get(address, 7) == GOOD and asked == [(address, 7)]


def test_every_status_comes_back_as_a_reply(server):
    base, _ = server
    assert open_meteo._read(f"{base}/ok", HANG_S) == Reply(200, "application/json", BODY.encode())
    assert open_meteo._read(f"{base}/down", HANG_S) == Reply(503, "application/json", BODY.encode())
    assert open_meteo._read(f"{base}/refused", HANG_S) == Reply(403, "application/json", BODY.encode())
    assert open_meteo._read(f"{base}/chunked", HANG_S) == Reply(200, "application/json", BODY.encode() * 2)


def test_a_slow_drip_ends_at_its_deadline(server):
    base, seen = server
    began = time.monotonic()
    with pytest.raises(OSError):  # TimeoutError; a URLError when the machine is too busy to connect in a second
        open_meteo._read(f"{base}/drip", 1)
    assert time.monotonic() - began >= 1
    assert seen["drips"] == 0  # its reader left before the end


def test_a_reply_cut_short_or_too_large_is_none(server, monkeypatch):
    base, _ = server
    for path in ("/cut-short", "/chunked-cut-short"):
        with pytest.raises(http.client.IncompleteRead):
            open_meteo._read(f"{base}{path}", HANG_S)
    monkeypatch.setattr(open_meteo, "MAX_BYTES", len(BODY))
    assert open_meteo._read(f"{base}/ok", HANG_S).body == BODY.encode()
    monkeypatch.setattr(open_meteo, "MAX_BYTES", len(BODY) - 1)
    with pytest.raises(http.client.HTTPException, match="larger than"):
        open_meteo._read(f"{base}/ok", HANG_S)


def test_a_refusal_whose_body_breaks_is_still_a_refusal(server):
    base, _ = server
    assert refusal(open_meteo._read(f"{base}/refused-cut-short", HANG_S)) == "HTTP 403"


def test_a_refusal_whose_body_drips_is_not_waited_for(server):
    base, _ = server
    # left within moments: read on, as its 30 s allow, the body would be there whole after 15 s
    assert open_meteo._read(f"{base}/refused-drip", HANG_S) == Reply(403, "application/json", b"")


def test_the_user_agent_names_nobody(server):
    base, seen = server
    open_meteo._read(f"{base}/ok", HANG_S)
    assert seen["headers"] == {"User-Agent": "flights-archive", "Accept": "application/json",
                               "Accept-Encoding": "identity", "Host": base.removeprefix("http://"),
                               "Connection": "close"}
