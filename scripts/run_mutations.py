"""The mutation check in parts at once: scripts/mutation_check.py's own entries, each run by its `main` unchanged, in
throwaway copies of the checkout. CI runs the check whole, one entry after another, and keeps the last word. Run from
the repository root:

    .venv/bin/python scripts/run_mutations.py                               # every entry, four at a time
    .venv/bin/python scripts/run_mutations.py src/model/rules.py            # the entries that break these files
    .venv/bin/python scripts/run_mutations.py --names "words: " "site: "    # those whose name contains one of these

The checkout is never edited, so other work can go on in it meanwhile. Each copy is a detached git worktree in a
temporary folder, with the uncommitted changes laid over it as they stand when the run starts. The copies are removed at
the end, after a Ctrl-C or an error too, and nothing else is.

What it does, in order:

1. Looks for each chosen entry's text; a stale entry stops the run before any copy is made.
2. Runs the entries' test files unbroken, in the copies. A test that fails without a break would make every break
   "caught", so a failure here stops the run.
3. Runs the entries, each in a process of its own: one that dies takes only its own verdict with it.
4. Runs alone, one after another, the "runner: " entries, whose tests hold one-second limits; then, again, every entry
   that ran past the time limit beside others (a busy machine can do that, and mutation_check counts it as caught)
   and every LOST one, whose process ended without a verdict.

It prints each entry that was not caught, where every entry's own line is kept, and the totals. Exit 0 only when every
chosen entry was caught. One that runs past the limit alone too is not caught here, though mutation_check counts it.
"""
import argparse
import contextlib
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
from pathlib import Path

import mutation_check
from run_suite import ENDINGS, Children, on_signals, run_file

ROOT = Path(__file__).resolve().parent.parent
ALONE = "runner: "
# mutation_check over the entry named on the command line, run in a copy, so that the copy's files are the ones broken.
CHILD = """
import sys
sys.path.insert(0, "scripts")
import mutation_check
mutation_check.MUTATIONS = {name: mutation_check.MUTATIONS[name] for name in sys.argv[1:]}
sys.exit(mutation_check.main([]))
"""


def choose(files: list[str], names: list[str]) -> list[str]:
    """The entries that break one of `files` or whose name contains one of `names`; with neither, every entry."""
    return [entry for entry, ((broken, _), _, _) in mutation_check.MUTATIONS.items()
            if not (files or names) or broken in files or any(name in entry for name in names)]


def stale(entry: str) -> bool:
    """Whether the entry's text to break is not in its file exactly once, as mutation_check asks."""
    (broken, _), old, _ = mutation_check.MUTATIONS[entry]
    path = ROOT / broken
    return not path.is_file() or path.read_text().count(old) != 1


def git(*args: str) -> str:
    """git's answer from the checkout. It takes no lock it can do without: someone may be committing meanwhile."""
    return subprocess.run(["git", "--no-optional-locks", *args], cwd=ROOT, check=True, capture_output=True,
                          text=True).stdout


@contextlib.contextmanager
def signals_held():
    """A Ctrl-C waits until this is done, then counts: git stopped half way through adding a worktree leaves one it can
    neither use nor remove. Only before any thread is started, since a thread would take the signal."""
    before = signal.pthread_sigmask(signal.SIG_BLOCK, ENDINGS)
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


def make_copy(copy: Path, commit: str) -> None:
    """The checkout as it stands, at `copy`: a detached worktree of `commit`, and over it every file changed since, new
    or gone. (--no-renames: a renamed file is one gone and one new.)"""
    with signals_held():
        git("worktree", "add", "--quiet", "--detach", str(copy), commit)
    changed = git("diff", "--name-only", "--no-renames", "-z", commit)
    new = git("ls-files", "--others", "--exclude-standard", "-z")
    for name in filter(None, (changed + new).split("\0")):
        if (ROOT / name).is_file():
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, copy / name)
        else:
            (copy / name).unlink(missing_ok=True)


def remove_copies(copies: list[Path], tmp: Path) -> None:
    """Remove the worktrees this run made, and its temporary folder. A Ctrl-C is ignored meanwhile."""
    on_signals(signal.SIG_IGN)
    for copy in copies:
        if copy.exists():
            try:
                git("worktree", "remove", "--force", str(copy))
            except subprocess.CalledProcessError as error:
                print(f"git could not remove the copy {copy}: {error.stderr.strip()}")
    shutil.rmtree(tmp, ignore_errors=True)
    on_signals(signal.default_int_handler)


def judge(children: Children, copy: Path, entry: str) -> str:
    """mutation_check's own line on `entry`, run in `copy`; a line that begins LOST where it gave none."""
    broken = copy / mutation_check.MUTATIONS[entry][0][0]
    whole = broken.read_text()
    ran = children.run([sys.executable, "-c", CHILD, entry], cwd=copy)
    if broken.read_text() != whole:  # it died with its break in place, which would fail the next entry's tests for it
        mutation_check._write(broken, whole)
    line = next(iter(ran.stdout.splitlines()), "")
    if line.partition(" ")[0] in ("CAUGHT", "MISSED", "ERROR", "STALE", "TIMEOUT") and entry in line:
        return line
    return f"LOST {entry}: its process gave no verdict (exit {ran.returncode}): {mutation_check._telling_line(ran)}"


def run_entries(chosen: list[str], copies: list[Path], tmp: Path) -> dict[str, str] | None:
    """Each entry's line, in the order chosen; None when the tests do not pass unbroken."""
    free = queue.SimpleQueue()
    for copy in copies:
        free.put(copy)

    def in_a_copy(work, item):  # as many threads as copies, so one is always free
        copy = free.get()
        try:
            return work(copy, item)
        finally:
            free.put(copy)

    with ThreadPoolExecutor(len(copies)) as pool, Children() as children:  # left in turn: the children end first
        def unbroken(copy: Path, file: str):
            return run_file(children, file, tmp, copy)

        def broken(copy: Path, entry: str):
            return judge(children, copy, entry)

        def alone(entry: str) -> str:
            return pool.submit(in_a_copy, broken, entry).result()

        tests = sorted({test.partition("::")[0] for entry in chosen for test in mutation_check.MUTATIONS[entry][0][1]})
        failed = [ran for ran in pool.map(in_a_copy, repeat(unbroken), tests) if not ran.ok]
        if failed:
            print(*failed, sep="\n")
            print("no entry was tried, since these do not pass unbroken: " + ", ".join(ran.file for ran in failed))
            return None

        beside = [entry for entry in chosen if not entry.startswith(ALONE)]
        lines = dict(zip(beside, pool.map(in_a_copy, repeat(broken), beside)))
        for entry in [entry for entry in chosen if entry.startswith(ALONE)]:
            lines[entry] = alone(entry)
        again = [entry for entry in chosen if lines[entry].startswith("LOST ")
                 or lines[entry].startswith("TIMEOUT ") and entry in beside]
        for entry in again:
            print(f"run again alone: {lines[entry]}")
            lines[entry] = alone(entry)
    return {entry: lines[entry] for entry in chosen}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="The mutation check in parts at once.")
    parser.add_argument("--workers", type=int, default=4, help="how many entries run at once, each in a copy (4)")
    parser.add_argument("--names", nargs="*", default=[], metavar="N", help="entries whose name contains one of these")
    parser.add_argument("files", nargs="*", help="src/a.py scripts/b.sh ...: the entries that break these files")
    args = parser.parse_args(argv)
    chosen = choose(args.files, args.names)
    for unknown in [f for f in args.files if not choose([f], [])] + [n for n in args.names if not choose([], [n])]:
        print(f"no entry for {unknown}")
    if not chosen:
        print("nothing to run")
        return 1
    if out_of_date := [entry for entry in chosen if stale(entry)]:
        print("STALE, the text to break is not in its file exactly once (update scripts/mutation_check.py): "
              + ", ".join(out_of_date))
        return 1

    on_signals(signal.default_int_handler)
    began = time.monotonic()
    tmp = Path(tempfile.mkdtemp(prefix="run-mutations-"))
    copies = [tmp / f"copy{n}" for n in range(min(args.workers, len(chosen)))]
    try:
        commit = git("rev-parse", "HEAD").strip()
        for copy in copies:
            make_copy(copy, commit)
        lines = run_entries(chosen, copies, tmp)
    finally:
        remove_copies(copies, tmp)
    if lines is None:
        return 1

    missed = [line for entry, line in lines.items() if line != f"CAUGHT {entry}"]
    for line in missed:
        print(line + (" by mutation_check, not here: it was running alone" if line.startswith("TIMEOUT ") else ""))
    handle, kept = tempfile.mkstemp(prefix="run-mutations-", suffix=".txt")
    with os.fdopen(handle, "w") as every_line:
        every_line.write("\n".join(lines.values()) + "\n")
    print(f"every entry's line: {kept}")
    print(f"{len(chosen)} entries: {len(chosen) - len(missed)} CAUGHT, {len(missed)} not, "
          f"in {time.monotonic() - began:.0f} s")
    return 1 if missed else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit("stopped before the end: this run says nothing about the entries, and its copies are removed")
