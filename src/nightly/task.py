"""The nightly model build as a program of its own, run in a container: python -m nightly.task

It does what handler() does for Lambda (docs/nightly-container.md, sections 3 and 5): reads the environment, makes one
S3 client and calls run() unchanged. What Lambda gave and a container does not, it keeps itself: an id and the memory
size, read from the address ECS gives every task; a log, sent to standard output; and a time limit, since ECS has none.
At the limit, or when ECS stops the task, an error is raised in the build, and run() reports it as it does any other.
If that cannot run, a hard stop a minute later ends the program.

Exit 0 when the night succeeded, 1 on any error, 2 for an argument it does not know.

  --drill  fail on purpose before reading anything, to prove the alert
"""
from __future__ import annotations

import argparse
import faulthandler
import json
import logging
import os
import re
import signal
import sys
import time
import urllib.request
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

import boto3
import botocore.config

from nightly import handler
from nightly.archive import DOWNLOAD_WORKERS
from nightly.bucket import Bucket, S3Bucket
from nightly.handler import Config, Runtime

log = logging.getLogger()  # its level is set where run() is, in handler.py

LIMIT_SECONDS = 1080  # a build that cannot make the site publish at 02:00 fails aloud (section 5, "Why 18 minutes")
HARD_STOP_AFTER = 60  # seconds past the limit: room to close DuckDB and send the failure ping
METADATA_SECONDS = 5


class Stopped(Exception):
    """The limit was reached, or ECS stopped the task. An Exception, since run() reports nothing else."""


class Stop:
    """A context manager: while its block runs, the limit (SIGALRM) and a stop by ECS (SIGTERM) are answered, and the
    hard stop is set. The first of the two gives `reason` and, once `armed`, raises Stopped in the main thread; later
    ones do nothing, so the failure's report is never cut short. The hard stop is a thread of faulthandler's own: it
    writes where every thread stands to standard error and ends the program with exit 1, even when Python cannot run a
    signal handler (a hang inside a library)."""

    def __init__(self, limit: float, hard_after: float = HARD_STOP_AFTER):
        self.limit = limit
        self.hard_after = hard_after
        self.reason: str | None = None
        self.armed = False
        self._reasons = {signal.SIGALRM: f"stopped at the {limit / 60:g}-minute limit",
                         signal.SIGTERM: "stopped by ECS (SIGTERM)"}

    def _answer(self, number, frame) -> None:
        if self.reason is not None:
            return
        self.reason = self._reasons[number]
        if self.armed:
            raise Stopped(self.reason)

    def __enter__(self) -> Stop:
        self._before = {number: signal.signal(number, self._answer) for number in self._reasons}
        faulthandler.dump_traceback_later(self.limit + self.hard_after, exit=True, file=2)
        signal.setitimer(signal.ITIMER_REAL, self.limit)
        return self

    def __exit__(self, *exc) -> None:
        signal.setitimer(signal.ITIMER_REAL, 0)
        faulthandler.cancel_dump_traceback_later()
        for number, before in self._before.items():
            signal.signal(number, before)


class Reporter:
    """The ping function run() is given. A stop is raised only between the start ping and the next one, the stretch
    whose errors run() reports: a stop that came during the start ping is raised after it, and one during or after the
    last ping changes nothing. A failure ping gets the stop's reason in front unless it already holds it: DuckDB puts
    its own error, "Query interrupted", in place of ours."""

    def __init__(self, stop: Stop, ping: Callable[[str, str], None] = handler.ping):
        self.stop = stop
        self.ping = ping
        self.started = False

    def __call__(self, url: str, message: str) -> None:
        if not self.started:
            self.started = True
            self.ping(url, message)
            self.stop.armed = True
            if self.stop.reason is not None:
                raise Stopped(self.stop.reason)
            return
        self.stop.armed = False
        if url.endswith("/fail") and self.stop.reason is not None and self.stop.reason not in message:
            message = f"{self.stop.reason}: {message}"
        self.ping(url, message)


def limit_seconds(env: dict[str, str]) -> int:
    """LIMIT_SECONDS from the environment, 1080 when it is not set; ValueError for anything but a whole number of 1 or
    more."""
    text = env.get("LIMIT_SECONDS")
    if text is None:
        return LIMIT_SECONDS
    if not text.isdecimal() or int(text) < 1:
        raise ValueError(f"LIMIT_SECONDS is {text!r}: it must be a whole number of seconds, 1 or more")
    return int(text)


def fetch_json(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(url, timeout=timeout) as reply:
        return json.load(reply)


def this_task(env: dict[str, str], fetch: Callable[[str, float], dict]) -> tuple[str, int]:
    """The task's own id, which its log stream's name carries too, and its memory in MB, from the address ECS gives
    every task. Outside ECS, a random id and 0. A part that cannot be read is logged and gets the same: neither is
    worth a night."""
    task_id, memory_mb = uuid.uuid4().hex, 0
    address = env.get("ECS_CONTAINER_METADATA_URI_V4")
    if not address:
        return task_id, memory_mb
    try:
        reply = fetch(f"{address}/task", METADATA_SECONDS)
    except Exception as err:  # noqa: BLE001 - the address, the network or the reply
        log.warning("the task's metadata could not be read: %s: %s", type(err).__name__, err)
        return task_id, memory_mb
    try:
        last = reply["TaskARN"].rsplit("/", 1)[-1]
        if not re.fullmatch("[0-9a-fA-F]+", last):  # a build's id ends in the first characters of this one
            raise ValueError(f"TaskARN ends in {last!r}, which is not hexadecimal")
        task_id = last
    except Exception as err:  # noqa: BLE001 - missing, not text, or no id at its end
        log.warning("no task id in the task's metadata, a random one is used: %s: %s", type(err).__name__, err)
    try:
        memory_mb = int(reply["Limits"]["Memory"])
    except Exception as err:  # noqa: BLE001 - missing, or not a number
        log.warning("no memory size in the task's metadata: %s: %s", type(err).__name__, err)
    return task_id, memory_mb


def s3_buckets(cfg: Config) -> tuple[Bucket, Bucket]:
    """The archive's bucket, then the models', on one client made as handler() makes it."""
    # The retry mode is boto3's default today, written out: in "standard" mode botocore takes a stop raised inside a
    # call for a network error, tries again, and the stop is lost.
    client = boto3.client("s3", config=botocore.config.Config(max_pool_connections=DOWNLOAD_WORKERS,
                                                              retries={"mode": "legacy"}))
    return S3Bucket(client, cfg.archive_bucket), S3Bucket(client, cfg.model_bucket)


def main(argv: list[str], env: dict[str, str], *, run: Callable[..., dict] = handler.run,
         buckets: Callable[[Config], tuple[Bucket, Bucket]] = s3_buckets,
         fetch: Callable[[str, float], dict] = fetch_json) -> int:
    """One night; 0 when it succeeded, 1 on any error, which is logged with its traceback."""
    began = time.monotonic()
    parser = argparse.ArgumentParser(prog="python -m nightly.task", description="One night's model build.",
                                     allow_abbrev=False)
    parser.add_argument("--drill", action="store_true",
                        help="fail on purpose before reading anything, to prove the alert")
    args = parser.parse_args(argv)
    output = logging.StreamHandler(sys.stdout)  # a plain program's logger has no handler, and drops the summary
    log.addHandler(output)
    try:
        limit = limit_seconds(env)
        with Stop(limit) as stop:  # from here on, so that a stop during the lines before run() is not lost
            task_id, memory_mb = this_task(env, fetch)
            log.info("task %s, %d MB, limit %d s", task_id, memory_mb, limit)
            cfg = Config.from_env(env)
            archive, models = buckets(cfg)
            runtime = Runtime(task_id, memory_mb, lambda: limit - (time.monotonic() - began))
            run(cfg, archive, models, runtime, clock=lambda: datetime.now(timezone.utc), pinger=Reporter(stop),
                mode="drill" if args.drill else "build")
        return 0
    except Exception:  # noqa: BLE001 - the exit code is how ECS learns of it, whatever it is
        log.exception("the night failed")
        return 1
    finally:
        log.removeHandler(output)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], dict(os.environ)))
