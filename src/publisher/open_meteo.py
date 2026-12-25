"""The weather service, Open-Meteo (docs/forecast-model.md, "Where it runs"): one forecast run asked for at each
airport, one call at a time, inside fixed limits. The one module of src/publisher/ that calls out; the import guard in
tests/test_publisher_handler.py names it.

One at a time is the service's own limit for one address, by its public code (RateLimiter.swift, `concurrencyLimit` and
`concurrencyLimitHard`, read 2026-12-25): 1 request runs, and an address with more than 5 running or waiting is refused.
So several at once would gain nothing. On 2026-12-25 this module asked for 8 at once: 5 arrived and 3 were refused ("Too
many concurrent requests").

A refusal stops the calls for the night, and nothing is ever asked twice: the service said no, and that is not worked
around. A fault of one call (no answer in time, a broken connection, a redirect, a server's error) loses that airport
alone. A call that outlasts its CALL_S holds back the ones after it, since the next would run beside it. After TOTAL_S
nothing starts and nothing is waited for. Whatever happens, what had arrived is given back.

Nothing here reads the weather in a reply: that is weather.hours_of's.
"""
from __future__ import annotations

import http.client
import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime
from typing import Callable, NamedTuple, Sequence

HOST = "single-runs-api.open-meteo.com"
USER_AGENT = "flights-archive"  # it names no person, address or email
TOTAL_S, CALL_S = 300, 10  # seconds for the whole fetch (about 80 airports, some 2 s each), seconds for one call
REFUSED_S = 0.2  # seconds for the body of a refusal: it holds only the reason, which is not worth a wait
MAX_BYTES = 1024 * 1024  # a reply is a few KB; one past this is not a forecast
PIECE_BYTES = 64 * 1024
SHOWN = 200  # the characters of the service's own words, or of an error's, that a reason holds

FAULTS = (OSError, http.client.HTTPException)  # what a call raises when the network or the service fails it

NOT_ASKED = "not asked: the service had refused a call"
LATE = f"no reply within the {TOTAL_S} s of the whole fetch"


class Reply(NamedTuple):
    status: int
    content_type: str
    body: bytes


class Fetched(NamedTuple):
    """Every place asked for is in `replies` or in `missing`, in the order given."""
    replies: dict[str, str]  # each airport's reply, as the text that arrived
    refused: str | None  # why the service refused, when it did
    missing: dict[str, str]  # why each other airport has no reply


def url(position: tuple[float, float], run: datetime) -> str:
    """The address of one run's forecast at one position (latitude, longitude). `run` is in UTC."""
    latitude, longitude = position
    query = urllib.parse.urlencode({
        "latitude": latitude, "longitude": longitude, "run": f"{run:%Y-%m-%dT%H:%M}",
        "hourly": "wind_gusts_10m,visibility,snowfall", "models": "ecmwf_ifs", "forecast_days": 5}, safe=":,")
    return f"https://{HOST}/v1/forecast?{query}"


def refusal(reply: Reply) -> str | None:
    """Why the reply is a refusal, with the service's own reason when it gives one; None when it is not one. A refusal
    is any status from 400 to 499, or a 200 that is not JSON by its content type (a firewall's page)."""
    if 400 <= reply.status <= 499:
        why = f"HTTP {reply.status}"
    elif reply.status == 200 and reply.content_type.split(";")[0].strip().lower() != "application/json":
        why = f"HTTP 200, not JSON but {reply.content_type[:SHOWN]!r}"
    else:
        return None
    try:
        doc = json.loads(reply.body)
    except (ValueError, RecursionError):  # not JSON, or nested past what Python can follow
        return why
    said = doc.get("reason") if isinstance(doc, dict) else None
    if not isinstance(said, str) or not said:
        return why
    # JSON can hold half a character ("\ud800"), which no UTF-8 file or log can: it becomes "?"
    return f"{why}: {said[:SHOWN]}".encode("utf-8", errors="replace").decode("utf-8")


# Built by hand from these two alone, so no redirect is followed, no proxy is used, and every status comes back as a
# reply. Plain HTTP is for the tests' server on 127.0.0.1: get() takes nothing but HTTPS.
_OPENER = urllib.request.OpenerDirector()
_OPENER.add_handler(urllib.request.HTTPSHandler())
_OPENER.add_handler(urllib.request.HTTPHandler())


def get(url: str, timeout: float) -> Reply:
    """One call to the service, whatever status it answers with. One of FAULTS when no whole reply of at most MAX_BYTES
    arrives in time; a ValueError, and no call, for any other host."""
    if not url.startswith(f"https://{HOST}/"):
        raise ValueError(f"{url} is not an address of {HOST}")
    return _read(url, timeout)


def _read(url: str, timeout: float) -> Reply:
    """get(), of any host. The call has one deadline, `timeout` from its start, and REFUSED_S for the body once the
    first lines say no. It is checked after each piece of the body, so a slow drip ends there. It does not cover the
    connection and the headers, where `timeout` limits each wait and not their sum, nor a drip inside the line of a
    chunked reply that gives a chunk's size, nor one last wait for a server that falls silent: a call can outlast
    `timeout`, and a silent refusal REFUSED_S. fetch()'s TOTAL_S holds all the same."""
    ends = time.monotonic() + timeout
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with _OPENER.open(request, timeout=timeout) as response:
        reply = Reply(response.status, response.headers.get("Content-Type", ""), b"")
        refused = refusal(reply) is not None  # by its first lines: that must stop the calls, whatever its body does
        if refused:
            ends = min(ends, time.monotonic() + REFUSED_S)
        try:
            return reply._replace(body=_body(response, ends))
        except FAULTS:
            if refused:
                return reply
            raise


def _body(response: http.client.HTTPResponse, ends: float) -> bytes:
    body = b""
    while piece := response.read1(PIECE_BYTES):
        body += piece
        if len(body) > MAX_BYTES:
            raise http.client.HTTPException(f"a reply larger than {MAX_BYTES} bytes")
        if time.monotonic() >= ends:
            raise TimeoutError("the reply had not ended by its deadline")
    if response.length:  # the bytes announced that never came: read1 does not raise for them
        raise http.client.IncompleteRead(body, response.length)
    return body


def fetch(run: datetime, places: Sequence[tuple[str, tuple[float, float]]], get: Callable[[str, float], Reply] = get,
          clock: Callable[[], float] = time.monotonic) -> Fetched:
    """The run's forecast at each place (a code and its position), called one by one in the order given."""
    start = clock()
    refusals: list[str] = []  # the reason of the one refusal, once there is one

    def call(position: tuple[float, float]) -> tuple[str | None, str]:
        """In the pool's thread: a reply's text, or None and why there is none."""
        if refusals:
            return None, NOT_ASKED
        seconds = TOTAL_S - (clock() - start)
        if seconds <= 0:
            return None, LATE
        try:
            reply = get(url(position, run), min(CALL_S, seconds))
        except FAULTS as err:
            return None, f"{type(err).__name__}: {str(err)[:SHOWN]}"
        why = refusal(reply)
        if why is not None:
            refusals.append(why)
            return None, why
        if reply.status != 200:
            return None, f"HTTP {reply.status}"
        return reply.body.decode("utf-8", errors="replace"), ""

    # One thread, so that no two calls ever run at the same moment; and a thread, so that a call that hangs can be left
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        calls = [(code, pool.submit(call, position)) for code, position in places]
        wait([future for _, future in calls], timeout=TOTAL_S)
        replies, missing = {}, {}
        for code, future in calls:
            text, why = future.result() if future.done() else (None, LATE)
            if text is None:
                missing[code] = why
            else:
                replies[code] = text
        return Fetched(replies, refusals[0] if refusals else None, missing)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)  # a call that hangs ends by itself, and its answer goes nowhere
