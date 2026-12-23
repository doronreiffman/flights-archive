"""The weather service, Open-Meteo (docs/forecast-model.md, "Where it runs"): one forecast run asked for at each
airport, several calls at once, inside fixed limits. The one module of src/publisher/ that calls out; the import guard
in tests/test_publisher_handler.py names it.

A refusal stops the calls for the night, and nothing is ever asked twice: the service said no, and that is not worked
around. A fault of one call (no answer in time, a broken connection, a redirect, a server's error) loses that airport
alone. After TOTAL_S nothing starts and nothing is waited for. Whatever happens, what had arrived is given back.

Nothing here reads the weather in a reply: that is weather.hours_of's.
"""
from __future__ import annotations

import http.client
import json
import time
import urllib.parse
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
from typing import Callable, NamedTuple, Sequence

HOST = "single-runs-api.open-meteo.com"
USER_AGENT = "flights-archive"  # it names no person, address or email
TOTAL_S, CALL_S, WORKERS = 90, 10, 8  # seconds for the whole fetch, seconds for one call, calls at once
MAX_BYTES = 1024 * 1024  # a reply is a few KB; one past this is not a forecast
PIECE_BYTES = 64 * 1024
SHOWN = 200  # the characters of the service's own words a reason holds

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
    except ValueError:  # not JSON
        return why
    said = doc.get("reason") if isinstance(doc, dict) else None
    return f"{why}: {said[:SHOWN]}" if isinstance(said, str) and said else why


# Built by hand from these two alone, so no redirect is followed, no proxy is used, and every status comes back as a
# reply. Plain HTTP is for the tests' server on 127.0.0.1: get() takes nothing but HTTPS.
_OPENER = urllib.request.OpenerDirector()
_OPENER.add_handler(urllib.request.HTTPSHandler())
_OPENER.add_handler(urllib.request.HTTPHandler())


def get(url: str, timeout: float) -> Reply:
    """One call to the service, whatever status it answers with. An OSError or an HTTPException when no whole reply of
    at most MAX_BYTES arrives in time; a ValueError, and no call, for any other host."""
    if not url.startswith(f"https://{HOST}/"):
        raise ValueError(f"{url} is not an address of {HOST}")
    return _read(url, timeout)


def _read(url: str, timeout: float) -> Reply:
    """get(), of any host. `timeout` limits each wait for the server, and the pieces of the body together: a slow drip
    ends at the deadline, and a server that falls silent just before it, one wait later."""
    ends = time.monotonic() + timeout
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with _OPENER.open(request, timeout=timeout) as response:
        reply = Reply(response.status, response.headers.get("Content-Type", ""), b"")
        try:
            return reply._replace(body=_body(response, ends))
        except (OSError, http.client.HTTPException):
            if refusal(reply) is None:
                raise
            return reply  # its first lines already say no: that must stop the calls, whatever became of the rest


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
          clock: Callable[[], float] = time.monotonic, workers: int = WORKERS) -> Fetched:
    """The run's forecast at each place (a code and its position), called in the order given."""
    start = clock()
    refusals: list[str] = []  # filled by the pool's threads, the first one first

    def left() -> float:
        return TOTAL_S - (clock() - start)

    def call(position: tuple[float, float]) -> tuple[str | None, str]:
        """In a thread of the pool: a reply's text, or None and why there is none."""
        if refusals:
            return None, NOT_ASKED
        seconds = left()
        if seconds <= 0:
            return None, LATE
        try:
            reply = get(url(position, run), min(CALL_S, seconds))
        except (OSError, http.client.HTTPException) as err:
            return None, f"{type(err).__name__}: {err}"
        why = refusal(reply)
        if why is not None:
            refusals.append(why)
            return None, why
        if reply.status != 200:
            return None, f"HTTP {reply.status}"
        return reply.body.decode("utf-8", errors="replace"), ""

    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        calls = [(code, pool.submit(call, position)) for code, position in places]
        waiting = {future for _, future in calls}
        while waiting and (seconds := left()) > 0:
            waiting = wait(waiting, timeout=seconds, return_when=FIRST_COMPLETED).not_done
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
