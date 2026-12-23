"""The whole test suite in parts at once: each test file in a pytest process of its own, a few at a time, the slowest
first. CI runs the suite whole, in one process, and keeps the last word. Run from the repository root:

    .venv/bin/python scripts/run_suite.py                       # every test file, four at a time
    .venv/bin/python scripts/run_suite.py --cov                 # and the coverage CI measures, its parts put together
    .venv/bin/python scripts/run_suite.py tests/test_core.py    # only these files

The slowest are known by the last run's times, kept in .pytest_cache/ (git ignores it); a file with no time yet goes by
its size. It prints the output of each file that failed, the totals, and one last line.

Exit 0 only when every file passed, at least one test ran and, with --cov, the coverage is no less than CI's limit. A
file passes when pytest ended well and said what it ran or skipped: one that crashed, was killed or holds no test fails.
"""
import argparse
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from pytest import ExitCode

ROOT = Path(__file__).resolve().parent.parent
TIMES = ROOT / ".pytest_cache" / "suite-times.json"
BYTES_A_SECOND = 10_000  # how much of a test file runs in a second, roughly: only for a file with no time yet
# What CI measures and the least it accepts: tests/test_run_suite.py holds both equal to .github/workflows/ci.yml.
PACKAGES = ("collector", "model", "nightly", "timeline", "publisher", "recorder")
LEAST_COVERAGE = 95
# pytest's last line under -q: "12 passed, 1 skipped in 0.34s"; "no tests ran in 0.01s" where it collected nothing.
SUMMARY = re.compile(r"^\d+ \w+(?:, \d+ \w+)* in [\d.]+s", re.MULTILINE)
ENDINGS = (signal.SIGINT, signal.SIGTERM)  # Ctrl-C, and a stop from outside (a time limit)
GRACE_SECONDS = 30  # how long a process has to end by itself once told to, before it is killed


def on_signals(action) -> None:
    """Answer each of ENDINGS with `action`. With signal.default_int_handler they both end the run as Ctrl-C does,
    through its clean-up. That is set even where Ctrl-C arrives ignored, as in a shell's background job: a process
    started from here would inherit it, and the tests that press Ctrl-C fail under it."""
    for ending in ENDINGS:
        signal.signal(ending, action)


class Children:
    """The processes a run has going. Each is in a session of its own, so the terminal's Ctrl-C reaches only the run,
    which passes it on once; when an error or a Ctrl-C ends the `with`, every one of them is ended before it is left."""

    def __init__(self):
        self.lock = threading.Lock()
        self.going: set[subprocess.Popen] = set()
        self.ending = False

    def run(self, args: list[str], **popen) -> subprocess.CompletedProcess:
        """Run `args` to its end. Call it from a pool's threads only: Python gives a Ctrl-C to the main thread, which
        it could otherwise stop between starting a process and noting it."""
        with self.lock:
            if self.ending:
                raise RuntimeError("the run is ending: nothing more is started")
            process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                       errors="replace", start_new_session=True, **popen)
            self.going.add(process)
        stdout, stderr = process.communicate()
        with self.lock:
            self.going.discard(process)
        return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)

    def __enter__(self) -> "Children":
        return self

    def __exit__(self, kind, error, trace) -> None:
        if kind is None:
            return
        on_signals(signal.SIG_IGN)  # a second Ctrl-C would cut the clean-up short; GRACE_SECONDS is its longest
        with self.lock:
            self.ending = True
            going = list(self.going)
        for process in going:
            process.send_signal(signal.SIGINT)
        last = time.monotonic() + GRACE_SECONDS
        for process in going:
            try:
                process.wait(max(0, last - time.monotonic()))
            except subprocess.TimeoutExpired:
                with contextlib.suppress(ProcessLookupError, PermissionError):  # it ended just now
                    os.killpg(process.pid, signal.SIGKILL)


@dataclass(frozen=True)
class Ran:
    """How one pytest process ended, and which tests it was given."""
    tests: str
    code: int
    output: str
    seconds: float

    @property
    def counts(self) -> Counter:
        """What pytest's last line says it ran: passed 12, skipped 1. Empty where it never printed one."""
        last = (SUMMARY.findall(self.output) or [""])[-1]
        return Counter({word.rstrip("s"): int(n) for n, word in re.findall(r"(\d+) ([a-z]+)", last)})

    @property
    def ok(self) -> bool:
        """An exit of 0 alone proves nothing (a test can end the whole process with it), and a file skipped as a whole
        ends as an empty one does, with "no tests collected": what tells them apart is what pytest says it ran."""
        ran = any(self.counts[word] for word in ("passed", "skipped", "xfailed", "xpassed"))
        return self.code in (ExitCode.OK, ExitCode.NO_TESTS_COLLECTED) and ran

    def __str__(self) -> str:
        return f"--- {self.tests} (exit {self.code})\n{self.output}"


def run_tests(children: Children, tests: list[str], tmp: Path, root: Path = ROOT, measure: bool = False) -> Ran:
    """Run `tests` in one pytest process from `root`, its own temporary files, and with `measure` its coverage, in a
    folder in `tmp`."""
    folder = Path(tempfile.mkdtemp(dir=tmp))
    # -o addopts=: the project's own -q and this one would together hide the last line
    args = [sys.executable, "-m", "pytest", "-o", "addopts=", "-q", "--color=no", "-p", "no:cacheprovider",
            "--basetemp", str(folder / "t"), *tests]
    if measure:
        args += [*(f"--cov={package}" for package in PACKAGES), "--cov-report="]
    began = time.monotonic()
    ran = children.run(args, cwd=root, env=os.environ | {"COVERAGE_FILE": str(folder / ".coverage")})
    return Ran(" ".join(tests), ran.returncode, ran.stdout + ran.stderr, time.monotonic() - began)


def covered(tmp: Path) -> bool:
    """Put the files' measurements together and print what they leave out: True at LEAST_COVERAGE or more."""
    parts = sorted(str(part) for part in tmp.glob("*/.coverage"))
    fine = True
    for args in (["combine", "-q", *parts], ["report", "--skip-covered", f"--fail-under={LEAST_COVERAGE}"]):
        ran = subprocess.run([sys.executable, "-m", "coverage", *args], cwd=ROOT, capture_output=True, text=True,
                             env=os.environ | {"COVERAGE_FILE": str(tmp / ".coverage")})
        if said := (ran.stdout + ran.stderr).strip():
            print(said)
        fine = fine and ran.returncode == 0
    return fine


def test_files() -> list[str]:
    """Every test file, by the names pytest itself looks for (its default python_files)."""
    found = (path for name in ("test_*.py", "*_test.py") for path in (ROOT / "tests").rglob(name))
    return sorted({str(path.relative_to(ROOT)) for path in found})


def slowest_first(files: list[str], times: dict[str, float]) -> list[str]:
    """`files` by the last run's times; one with none by its size, and one that is not there last (pytest names it)."""
    def seconds(file: str) -> float:
        path = ROOT / file
        return times.get(file, path.stat().st_size / BYTES_A_SECOND if path.is_file() else 0)
    return sorted(files, key=seconds, reverse=True)


def keep(times: dict[str, float]) -> None:
    """Written aside, then renamed: a run cut short, or another at the same time, never leaves half a file."""
    TIMES.parent.mkdir(exist_ok=True)
    aside = TIMES.with_suffix(f".{os.getpid()}")
    aside.write_text(json.dumps(times, indent=0, sort_keys=True))
    aside.replace(TIMES)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="The test suite in parts at once.")
    parser.add_argument("--cov", action="store_true", help=f"measure the coverage and fail under {LEAST_COVERAGE}%%")
    parser.add_argument("--workers", type=int, default=4, help="how many test files run at once (4)")
    parser.add_argument("files", nargs="*", help="tests/test_x.py ...; without any, every test file")
    args = parser.parse_args(argv)
    if args.workers < 1:
        print("nothing was run: --workers must be 1 or more")
        return 2
    times = json.loads(TIMES.read_text()) if TIMES.exists() else {}
    files = slowest_first(list(dict.fromkeys(args.files)) or test_files(), times)
    on_signals(signal.default_int_handler)
    began = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="run-suite-", ignore_cleanup_errors=True) as folder:
        tmp, failed, total = Path(folder), [], Counter()
        with ThreadPoolExecutor(args.workers) as pool, Children() as children:  # left in turn: the children end first
            for ran in pool.map(lambda file: run_tests(children, [file], tmp, measure=args.cov), files):
                times[ran.tests] = round(ran.seconds, 1)
                total += ran.counts
                if not ran.ok:
                    failed.append(ran.tests)
                    print(ran)
        keep(times)
        fully = covered(tmp) if args.cov else True
    print(f"{len(files)} files: " + ", ".join(f"{n} {word}" for word, n in sorted(total.items()))
          + f" in {time.monotonic() - began:.0f} s")
    if failed:
        print("FAILED: " + ", ".join(failed))
    elif not total["passed"]:
        print("NOT PASSED: no test ran")
    elif not fully:
        print(f"NOT PASSED: the coverage is under {LEAST_COVERAGE}%")
    else:
        print("every file passed")
        return 0
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit("stopped before the end: this run says nothing about the tests")
