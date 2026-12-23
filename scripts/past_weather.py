"""The past nights' weather, fetched once and uploaded once, by hand (docs/forecast-model.md, "Bad weather: the one new
factor"). The nightly job keeps each night's weather forecast from its first night on; this asks for the nights before
it, by the same start time, so that what is learned from them is what the job would have had. Run from the repository
root:

    PYTHONPATH=src .venv/bin/python scripts/past_weather.py fetch --model DIR --out DIR [--since YYYY-MM-DD] [--go]
    PYTHONPATH=src .venv/bin/python scripts/past_weather.py upload --from DIR --state-bucket <StateBucketName> [--go]

Without --go each says what it would do and does nothing.

fetch asks Open-Meteo for every night from 28 October 2026 (or --since) to the model's last board that has no file in
--out yet, for the airports a flight was ahead for on that night's 01:30 UTC list: one call at a time, a call every
0.75 s, which keeps under the service's limits (docs/forecast-model.md, "Cost"). A night's file is written whole, and
only when the night did not fail, so the same command run again asks for the missing nights alone. Ctrl-C is safe at any
moment. A call to a slow server can last longer than its 10 s; the pace counts the calls' starts, so nothing hurries
after it.

Two things end a run early, so that nobody goes on calling a service that has said no or fallen silent. A refusal ends
it at once and nothing is asked again: its reason is printed, and only "that run is not kept" lets the owner go on the
same day, with --since. Three failed nights in a row end it too. A night fails as soon as Ben Gurion, always the first
call, has no weather, and its other airports are then not asked for: a service that never answers gets three calls.

upload puts each file the publisher's private bucket does not have there, as profile flights-sam, which must be
arn:aws:iam::137953273942:user/doron-admin. It never replaces one. No role can delete them, so it first reads every
file here, and refuses a bucket without the state the publisher writes every night.

Exit 0 when nothing is left to do, or without --go; 1 when a fetch left nights out (a refusal, failed nights, the day's
limit); 2 when it cannot start, or an error of this Mac or of AWS stopped it; 130 when stopped with Ctrl-C.
"""
from __future__ import annotations

import argparse
import http.client
import math
import sys
import time
from collections.abc import Callable, Collection, Iterator
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from botocore.exceptions import BotoCoreError, ClientError, ParamValidationError

from nightly.bucket import Bucket, ConditionFailed
from publisher import open_meteo
from publisher.notes import STATE_KEY
from timeline import counting, weather
from timeline.airports import POSITIONS
from timeline.inputs import WEATHER, Folder, InputError, Weather, asked, read_weather, weather_body, weather_key
from timeline.load import load

# scripts/nightly_check.py holds the identity check. It is imported from there, the script's own folder put on the
# path, so that one check of who is asking guards every script that opens a bucket.
SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.append(str(SCRIPTS))
from nightly_check import Refused, open_bucket  # noqa: E402

FIRST = date(2026, 10, 28)  # the first night with a list to read: the archive starts on 27 October, 18:04 UTC
PACE_S = 0.75  # seconds from one call's start to the next one's
DAY_CALLS = 9000  # the most calls of one run: the free service takes under 10,000 a day
LOST_NIGHTS = 3  # failed nights in a row that end a run, as they set off the nightly job's alarm


class Night(NamedTuple):
    date: date
    run: datetime  # naive UTC
    airports: tuple[str, ...]  # those to ask for, Ben Gurion first


# --- the files that are here -------------------------------------------------------------------------

def night_files(folder: Folder) -> Iterator[Weather]:
    """Every weather file in the folder, oldest first, each read as it is asked for. Refused, naming the file and what
    to do, at one that is empty, damaged or another night's."""
    for run in folder.weather_runs():
        try:
            night = folder.weather(run)
        except InputError as err:
            raise Refused(f"{err}. Delete {folder.path / weather_key(run)} and fetch again.") from None
        yield night


# --- what there is to ask for ------------------------------------------------------------------------

def missing(table: list[dict], obs: list[dict], last: datetime, since: date,
            on_disk: Collection[datetime]) -> tuple[list[Night], list[str]]:
    """The nights from FIRST, or `since` when it is later, to that of the list of `last`, whose runs are not in
    `on_disk`; and the airports left out of them because the table of positions has none for them."""
    first = max(FIRST, since)
    nights, unplaced = [], set()
    for n in range((last.date() - first).days + 1):
        night = first + timedelta(days=n)
        run = weather.run_of(night)
        if run in on_disk:
            continue
        codes = asked(table, obs, datetime.combine(night, weather.BOARD))
        nights.append(Night(night, run, tuple(code for code in codes if code in POSITIONS)))
        unplaced.update(code for code in codes if code not in POSITIONS)
    return nights, sorted(unplaced)


def outlook(nights: list[Night], unplaced: list[str], on_disk: int) -> list[str]:
    """What a run would ask for, as printed before it starts."""
    there = f"Already on disk: {on_disk}."
    if not nights:
        return [f"Nights to ask for: 0. {there}"]
    calls = sum(len(night.airports) for night in nights)
    minutes = math.ceil(calls * PACE_S / 60)
    lines = [f"Nights to ask for: {len(nights)}, from {nights[0].date} to {nights[-1].date}. {there}",
             f"Calls: {calls:,}, one every {PACE_S} s: about {minutes} minute{'' if minutes == 1 else 's'}."]
    if calls > DAY_CALLS:
        lines.append(f"One run makes at most {DAY_CALLS:,} calls, so this takes more than one day.")
    if unplaced:
        lines.append(f"No position, so not asked for: {', '.join(unplaced)}.")
    return lines


# --- asking ------------------------------------------------------------------------------------------

class Pace:
    """Lets a call start once PACE_S has passed since the last one did."""

    def __init__(self, clock: Callable[[], float], sleep: Callable[[float], None]) -> None:
        self.clock, self.sleep = clock, sleep
        self.free = -math.inf  # when the next call may start

    def wait(self) -> None:
        while (now := self.clock()) < self.free:
            self.sleep(self.free - now)
        self.free = now + PACE_S


class Asked(NamedTuple):
    """One night's answers."""
    replies: dict[str, str]  # by airport, as the text that arrived
    faults: dict[str, str]  # by airport asked for, why it has none
    refused: tuple[str, str] | None  # the airport whose call was refused, and why


def ask(night: Night, get: Callable[[str, float], open_meteo.Reply], pace: Pace) -> Asked:
    """The night's run at each of its airports, one call at a time, up to a refusal. Without Ben Gurion's weather the
    night has failed, whatever the others would say, so they are not asked for."""
    replies, faults = {}, {}
    for code in night.airports:
        pace.wait()
        try:
            reply = get(open_meteo.url(POSITIONS[code], night.run), open_meteo.CALL_S)
        except (OSError, http.client.HTTPException) as err:
            faults[code] = f"{type(err).__name__}: {str(err)[:open_meteo.SHOWN]}"
        else:
            why = open_meteo.refusal(reply)
            if why is not None:
                return Asked(replies, faults, (code, why))
            if reply.status == 200:
                replies[code] = reply.body.decode("utf-8", errors="replace")
            else:
                faults[code] = f"HTTP {reply.status}"
        if code == weather.HOME and code not in read_weather(_body(night, replies)).arrived:
            break
    return Asked(replies, faults, None)


def _body(night: Night, replies: dict[str, str]) -> bytes:
    return weather_body(night.run, night.airports, replies, None)


def save(folder: Path, run: datetime, body: bytes) -> None:
    """The run's weather file, whole or not at all. Until it is whole its name starts with a dot, and nothing that
    reads the folder takes such a file for a stored one."""
    path = folder / weather_key(run)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.part")
    try:
        part.write_bytes(body)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)


def _outcome(night: Night, found: Asked, read: Weather) -> str:
    """The line for one night: whether its file was written, and the first airport with no weather."""
    lost = [code for code in night.airports if code not in read.arrived]
    line = f"{night.date}: {'NOT written' if read.failed else 'written'}."
    why = found.faults.get(lost[0], "its reply holds no weather") if lost else ""
    if weather.HOME in lost:
        return f"{line} No weather for Ben Gurion ({why}), so the other airports were not asked for."
    line += f" {len(read.arrived)} of {len(night.airports)} airports answered."
    return line + (f" The first that did not: {lost[0]} ({why})" if lost else "")


def fetch(folder: Path, nights: list[Night], get: Callable[[str, float], open_meteo.Reply],
          pace: Pace) -> int:
    """Ask for each night and write its file, a line printed for each; returns the exit code."""
    calls, written = 0, 0
    failed: list[date] = []
    silent: list[bool] = []  # of the failed nights since the last one written, whether a call had no answer

    def so_far() -> str:
        return f"Nights written: {written}." + (f" Failed: {len(failed)} ({', '.join(map(str, failed))})."
                                                if failed else "")

    for night in nights:
        if calls + len(night.airports) > DAY_CALLS:
            print(f"{so_far()}\nStopped before {night.date}: one run makes at most {DAY_CALLS:,} calls. Run the same "
                  "command again tomorrow for the rest.")
            return 1
        found = ask(night, get, pace)
        calls += len(found.replies) + len(found.faults)
        following = night.date + timedelta(days=1)
        if found.refused is not None:
            code, why = found.refused
            print(f"{so_far()}\nRefused on the night of {night.date}, asking for {code}: {why}\n"
                  "Nothing was written for that night.\n"
                  "If the reason says that this run is not kept, go on with the next night: the same command with "
                  f"--since {following}\n"
                  "For any other reason stop here, and ask for nothing more today.")
            return 1
        body = _body(night, found.replies)
        read = read_weather(body)
        if read.failed:
            failed.append(night.date)
            silent.append(bool(found.faults))
        else:
            save(folder, night.run, body)
            written += 1
            silent.clear()
        print(_outcome(night, found, read), flush=True)
        if len(silent) == LOST_NIGHTS:
            print(f"{so_far()}\nStopped: {LOST_NIGHTS} nights in a row failed. "
                  + ("The service is not answering.\nAsk for nothing more today, and tell the session." if any(silent)
                     else "The service answers, but its replies hold no weather: these runs may no longer be kept.\n"
                          f"Tell the session. The way on is the same command with --since {following}"))
            return 1
    if failed:
        print(f"{so_far()}\nIf these nights failed last time too, stop and tell the session. Otherwise run the same "
              "command once more: it asks for them alone.")
        return 1
    print(f"{so_far()} Every night asked for has its file.")
    return 0


# --- the upload --------------------------------------------------------------------------------------

def _aws(err: Exception) -> str:
    """An AWS error as the start of one plain line."""
    return f"Stopped by an AWS error: {' '.join(str(err).split()).rstrip('.')}."


def upload(folder: Folder, runs: list[datetime], bucket: Bucket, go: bool) -> int:
    """The file of each of `runs` that the bucket does not have, put there once; returns the exit code."""
    if bucket.read(STATE_KEY) is None:
        raise Refused(f"{bucket.name} holds no {STATE_KEY}, so it is not the publisher's private bucket. Nothing was "
                      "uploaded. Use the publish stack's StateBucketName output.")
    stored = {item.key for item in bucket.list(WEATHER)}
    new = [key for key in map(weather_key, runs) if key not in stored]
    print(f"Bucket: {bucket.name}.\n"
          f"Weather files here: {len(runs)}. In the bucket already: {len(runs) - len(new)}. To upload: {len(new)}.")
    if not go:
        print("Nothing was uploaded. Add --go to upload them. They stay in the bucket for good.")
        return 0
    raced = 0
    for key in new:
        try:
            bucket.put_new(key, (folder.path / key).read_bytes())
        except ConditionFailed:
            raced += 1
        except (BotoCoreError, ClientError) as err:
            raise Refused(f"{_aws(err)} Some files may be up already: the same command sends the rest.") from err
    print(f"Uploaded: {len(new) - raced}."
          + (f" Written there by a night meanwhile, and left as they are: {raced}." if raced else ""))
    return 0


# --- the command -------------------------------------------------------------------------------------

def main(argv: list[str], get: Callable[[str, float], open_meteo.Reply] = open_meteo.get,
         clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
         opener: Callable[[str], Bucket] = open_bucket) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    asking = commands.add_parser("fetch", help="ask for the past nights' weather")
    asking.add_argument("--model", type=Path, required=True, help="the model folder")
    asking.add_argument("--out", type=Path, required=True, help="the folder that holds weather/")
    asking.add_argument("--since", type=date.fromisoformat, default=FIRST, metavar="YYYY-MM-DD",
                        help="leave out the nights before this one")
    asking.add_argument("--go", action="store_true", help="do it, not only say it")
    sending = commands.add_parser("upload", help="upload the fetched files")
    sending.add_argument("--from", dest="folder", type=Path, required=True, help="the folder that holds weather/")
    sending.add_argument("--state-bucket", required=True, help="the publish stack's StateBucketName output")
    sending.add_argument("--go", action="store_true", help="do it, not only say it")
    args = parser.parse_args(argv)
    try:
        if args.command == "upload":
            folder = Folder(args.folder)
            runs = [night.run for night in night_files(folder)]  # before any AWS call
            if not runs:
                raise Refused(f"No weather file in {args.folder}.")
            return upload(folder, runs, opener(args.state_bucket), args.go)
        if not (args.model / "flights.parquet").exists():
            raise Refused(f"No model in {args.model}.")
        if weather.HOME not in POSITIONS:
            raise Refused("Ben Gurion has no position in src/timeline/airports.py, so every night would fail. "
                          "Nothing done.")
        on_disk = [night.run for night in night_files(Folder(args.out))]
        table, obs, snaps = load(args.model)
        nights, unplaced = missing(table, obs, counting.last_sighting(snaps), args.since, on_disk)
        print("\n".join(outlook(nights, unplaced, len(on_disk))), flush=True)
        if not nights:
            return 0
        if not args.go:
            print("Nothing was asked for. Add --go to start.")
            return 0
        (args.out / WEATHER).mkdir(parents=True, exist_ok=True)  # a folder that cannot be made costs no call
        return fetch(args.out, nights, get, Pace(clock, sleep))
    except (Refused, InputError) as why:
        print(why, file=sys.stderr)
        return 2
    except OSError as err:
        print(f"Stopped by an error on this Mac: {err}. No file is half-written: mend it and run the same command "
              "again.", file=sys.stderr)
        return 2
    except ParamValidationError:  # boto3's check of the one thing given to it by hand, before it sends anything
        print(f"{args.state_bucket!r} is not a bucket's name. Use the publish stack's StateBucketName output as it is, "
              "without s3://. Nothing was uploaded.", file=sys.stderr)
        return 2
    except (BotoCoreError, ClientError) as err:
        print(f"{_aws(err)} Nothing was uploaded. Mend it and run the same command again.", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nStopped. Every file written is whole. Run the same command again for the rest.")
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
