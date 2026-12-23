"""The mutation check in parts at once (`scripts/run_mutations.py`): what counts as caught, what is run again alone, and
that the checkout and git's list of worktrees are left as they were, whatever ends the run.

But for the choice of entries, each test runs the script itself over a made-up git repository with one rule and one test
file, never over this one's 1,500 entries. Its scripts/mutation_check.py is the real one with other entries, so the
lines the script reads are the real ones, and with a stand-in for `run_limited` (BUSY) that does what a busy or a dying
machine does when the break's own words ask for it, so no test here waits for a time limit. A wait has a limit only so
that a broken script cannot hang the suite.
"""
import importlib
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPTS = ROOT / "scripts"
LIMIT = 100  # seconds, for what takes a few

RULE = "LIMIT = 5\nMORE = 1\n"  # MORE has no test
TEST = "import rule\n\n\ndef test_limit():\n    assert rule.LIMIT == 5\n"
# Added to the end of the real mutation_check. An entry's break ends in a comment with the entry's name; LOG is a folder
# outside the repository: a file for each entry that has been tried, and "order", what was started and ended when.
BUSY = '''

LOG = Path({log!r})
MUTATIONS = {entries!r}
really_run = run_limited


def run_limited(args, limit, **popen):
    entry = (ROOT / "src" / "rule.py").read_text().partition("  # ")[2].partition("\\n")[0]
    tried = (LOG / entry.replace(": ", "-")).exists()
    (LOG / entry.replace(": ", "-")).touch()
    with open(LOG / "order", "a") as order:
        order.write(f"start {{entry}}\\n")
    if "dies" in entry and not (tried and "once" in entry):
        os.kill(os.getpid(), signal.SIGKILL)  # the break stays in place
    hangs = "hangs" in entry and not (tried and "once" in entry)
    run = None if hangs else really_run(args, limit, **popen)
    with open(LOG / "order", "a") as order:
        order.write(f"end {{entry}}\\n")
    return run
'''


def breaks(name: str, old: str = "LIMIT = 5", new: str = "LIMIT = 6") -> tuple:
    return ("src/rule.py", ["tests/test_rule.py"]), old, f"{new}  # {name}"


class Repo:
    """A made-up git repository in `tmp`, with a folder for the script's temporary files and one for the log."""

    def __init__(self, tmp: Path):
        self.path, self.temp, self.log = tmp / "repo", tmp / "temp", tmp / "log"
        for folder in (self.path / "scripts", self.path / "src", self.path / "tests", self.temp, self.log):
            folder.mkdir(parents=True)
        # none of this machine's git settings and hooks; the script's temporary files where the test can see them
        self.env = os.environ | {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "TMPDIR": str(self.temp)}
        for name in ("run_suite.py", "run_mutations.py"):
            shutil.copy2(SCRIPTS / name, self.path / "scripts")
        self.write("pyproject.toml", '[tool.pytest.ini_options]\npythonpath = ["src"]\naddopts = "-q"\n')
        self.write(".gitignore", "__pycache__/\n")
        self.write("src/rule.py", RULE)
        self.write("tests/test_rule.py", TEST)
        self.entries()
        self.git("init", "--quiet")
        # each worktree git makes runs this hook, in the worktree: "made" lists them, and says which one is to fail
        hook = self.path / ".git" / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f'#!/bin/sh\npwd >> "{self.log}/made"\n! [ -e "{self.log}/fail-$(basename "$PWD")" ]\n')
        hook.chmod(0o755)

    def write(self, name: str, text: str) -> None:
        (self.path / name).write_text(text)

    def entries(self, **named: tuple) -> None:
        text = (SCRIPTS / "mutation_check.py").read_text()
        self.write("scripts/mutation_check.py", text + BUSY.format(log=str(self.log), entries=named))

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=self.path,
                              env=self.env, check=True, capture_output=True, text=True).stdout

    def commit(self) -> None:
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "all")

    def state(self) -> tuple:
        """Every file byte for byte, with its mode, but for git's own and Python's cached bytecode; and what git says of
        the checkout and of its worktrees."""
        files = {path: (path.read_bytes(), path.stat().st_mode) for path in self.path.rglob("*")
                 if path.is_file() and not {".git", "__pycache__"} & set(path.parts)}
        return files, self.git("status", "--porcelain"), self.git("worktree", "list"), self.git("rev-parse", "HEAD")

    def made(self) -> list[str]:
        """The worktrees git made, by name."""
        made = self.log / "made"
        return [Path(line).name for line in made.read_text().splitlines()] if made.exists() else []

    def start(self, *args: str) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "scripts/run_mutations.py", *args], cwd=self.path, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def run(self, *args: str) -> tuple[int, list[str]]:
        """The script's exit code and the lines it printed. However it ended, the checkout and git's worktrees are as
        they were, and no copy is left."""
        before = self.state()
        with self.start(*args) as process:
            try:
                stdout, self.stderr = process.communicate(timeout=LIMIT)
            finally:
                process.kill()
        assert self.state() == before
        assert [path for path in self.temp.iterdir() if path.is_dir()] == []
        return process.returncode, stdout.splitlines()


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path)


def test_every_entry_caught_passes_and_the_uncommitted_changes_are_what_is_tested(repo):
    """The commit holds another rule and another test. What is tested has a changed file, a new one, one deleted and one
    renamed: the tests ask for each, so they pass only on the checkout as it stands."""
    repo.write("src/rule.py", "LIMIT = 4\n")
    repo.write("tests/test_rule.py", "def test_limit():\n    assert False\n")
    repo.write("src/gone.py", "")
    repo.write("src/old_name.py", "NAME = 'a file git sees as renamed'\n")
    repo.commit()
    repo.write("src/rule.py", RULE)
    repo.write("src/new.py", "")
    repo.write("tests/test_rule.py", TEST + "\n\ndef test_files():\n    from importlib.util import find_spec\n"
                                            "    names = ['new', 'new_name', 'gone', 'old_name']\n"
                                            "    there = [name for name in names if find_spec(name)]\n"
                                            "    assert there == ['new', 'new_name']\n")
    (repo.path / "src" / "gone.py").unlink()
    repo.git("mv", "src/old_name.py", "src/new_name.py")
    repo.entries(one=breaks("one"), two=breaks("two"), three=breaks("three"))
    code, lines = repo.run()
    assert (code, repo.stderr) == (0, ""), lines
    kept, = repo.temp.iterdir()
    assert lines[0] == f"every entry's line: {kept}"
    assert kept.read_text().splitlines() == ["CAUGHT one", "CAUGHT two", "CAUGHT three"]
    assert re.fullmatch(r"3 entries: 3 CAUGHT, 0 not, in \d+ s", lines[1])
    assert repo.made() == ["copy0", "copy1", "copy2"]  # four at once if there were as many entries


def test_what_is_not_caught_fails_and_what_a_busy_machine_spoiled_is_run_again_alone(repo):
    entries = ["caught", "missed", "hangs once", "hangs", "dies once", "dies", "runner: one", "runner: two hangs"]
    repo.entries(**{name: breaks(name) for name in entries} | {"missed": breaks("missed", "MORE = 1", "MORE = 2")})
    repo.commit()
    code, lines = repo.run("--workers", "2")
    assert code == 1
    limit = "pytest ran past the 120 s limit and was killed; counted as caught"
    lost = "its process gave no verdict (exit -9): (no output)"
    assert lines[:-2] == [
        f"run again alone: TIMEOUT hangs once: {limit}",
        f"run again alone: TIMEOUT hangs: {limit}",
        f"run again alone: LOST dies once: {lost}",
        f"run again alone: LOST dies: {lost}",
        # what stays: noticed by no test, past the limit alone too, no verdict twice
        "MISSED missed",
        f"TIMEOUT hangs: {limit} by mutation_check, not here: it was running alone",
        f"LOST dies: {lost}",
        f"TIMEOUT runner: two hangs: {limit} by mutation_check, not here: it was running alone",
    ]
    assert re.fullmatch(r"8 entries: 4 CAUGHT, 4 not, in \d+ s", lines[-1])
    kept = Path(lines[-2].removeprefix("every entry's line: ")).read_text().splitlines()
    verdicts = ["CAUGHT", "MISSED", "CAUGHT", "TIMEOUT", "CAUGHT", "LOST", "CAUGHT", "TIMEOUT"]
    assert [line.split(" ")[0] for line in kept] == verdicts
    # alone: nothing else starts before it has ended, the "runner: " entries first, once every part is done
    order = (repo.log / "order").read_text().splitlines()
    assert order[-11:] == ["start runner: one", "end runner: one", "start runner: two hangs", "end runner: two hangs",
                           "start hangs once", "end hangs once", "start hangs", "end hangs",
                           "start dies once", "end dies once", "start dies"]
    assert {line for line in order[:-11] if line.startswith("start")} == {f"start {name}" for name in entries[:6]}


def test_an_entry_that_died_leaves_no_break_behind_for_the_next_one(repo):
    """Both run in the one copy. With the first one's break still in place the test would fail for it, and the second,
    which no test notices, would read as caught."""
    repo.entries(**{"dies once": breaks("dies once"), "missed": breaks("missed", "MORE = 1", "MORE = 2")})
    repo.commit()
    code, lines = repo.run("--workers", "1")
    assert (code, lines[1]) == (1, "MISSED missed")
    assert repo.made() == ["copy0"]


def test_tests_that_fail_unbroken_stop_the_run(repo):
    repo.write("tests/test_rule.py", TEST.replace("5", "7"))
    repo.entries(one=breaks("one"))
    repo.commit()
    code, lines = repo.run()
    assert code == 1
    assert lines[0] == "--- tests/test_rule.py (exit 1)"
    assert lines[-1] == "no entry was tried, since these do not pass unbroken: tests/test_rule.py"
    assert not (repo.log / "order").exists()


@pytest.mark.parametrize("entry", [
    breaks("old", old="LIMIT = 4"),  # not there
    breaks("old", old=" = "),  # there twice
    (("src/moved.py", ["tests/test_rule.py"]), "LIMIT = 5", "LIMIT = 6"),
], ids=["no such text", "text found twice", "no such file"])
def test_a_stale_entry_stops_the_run_before_any_copy_is_made(repo, entry):
    repo.entries(one=breaks("one"), old=entry)
    repo.commit()
    code, lines = repo.run()
    assert (code, lines) == (1, ["STALE, the text to break is not in its file exactly once (update"
                                 " scripts/mutation_check.py): old"])
    assert repo.made() == []


def test_nothing_chosen_is_an_error(repo):
    repo.entries(one=breaks("one"))
    repo.commit()
    assert repo.run("src/other.py", "--names", "two") == (1, ["no entry for src/other.py", "no entry for two",
                                                              "nothing to run"])
    assert repo.made() == []


def test_an_error_half_way_removes_the_copies_too(repo):
    """git made the second worktree, then failed (its hook did)."""
    repo.entries(one=breaks("one"), two=breaks("two"))
    repo.commit()
    (repo.log / "fail-copy1").touch()
    code, lines = repo.run()
    assert (code, lines) == (1, [])
    assert "CalledProcessError" in repo.stderr
    assert repo.made() == ["copy0", "copy1"]


def gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def wait_until(true) -> None:
    end = time.monotonic() + LIMIT
    while not true():
        assert time.monotonic() < end
        time.sleep(0.02)


@pytest.mark.parametrize("ending", [signal.SIGINT, signal.SIGTERM], ids=["Ctrl-C", "stopped from outside"])
def test_a_run_cut_short_leaves_nothing_behind(repo, ending):
    """Neither a copy nor a process: pytest, which mutation_check starts in a session of its own, ends too."""
    pid = repo.log / "pid"
    repo.write("tests/test_rule.py", "import os, time\nimport rule\n\n\ndef test_limit():\n    if rule.LIMIT == 6:\n"
                                     f"        with open({str(pid)!r} + '.part', 'w') as part:\n"
                                     "            part.write(str(os.getpid()))\n"
                                     f"        os.replace({str(pid)!r} + '.part', {str(pid)!r})\n"
                                     "        time.sleep(600)\n")
    repo.entries(one=breaks("one"), two=breaks("two", new="LIMIT = 7"))
    repo.commit()
    before = repo.state()
    process = repo.start()
    try:
        wait_until(pid.exists)
        assert repo.state()[2] != before[2]  # the copies are there
        process.send_signal(ending)
        stdout, stderr = process.communicate(timeout=LIMIT)
        assert (process.returncode, stdout) == (1, "")
        assert stderr == "stopped before the end: this run says nothing about the entries, and its copies are removed\n"
        wait_until(lambda: gone(int(pid.read_text())))
        assert repo.state() == before
        assert list(repo.temp.iterdir()) == []
    finally:
        process.kill()
        if pid.exists() and not gone(int(pid.read_text())):
            os.kill(int(pid.read_text()), signal.SIGKILL)


@pytest.fixture
def script(monkeypatch):
    """The script over the real mutation_check, read and not run."""
    monkeypatch.syspath_prepend(SCRIPTS)
    yield importlib.import_module("run_mutations")
    for name in ("mutation_check", "run_suite", "run_mutations"):
        sys.modules.pop(name, None)


def test_with_no_file_and_no_name_every_entry_is_chosen(script):
    assert script.choose([], []) == list(script.mutation_check.MUTATIONS)
    assert len(script.choose([], [])) > 1400


def test_files_and_names_choose_their_entries(script):
    entries = script.mutation_check.MUTATIONS
    of_rules = [name for name, ((broken, _), _, _) in entries.items() if broken == "src/model/rules.py"]
    runner = [name for name in entries if "runner: " in name]
    assert of_rules and runner
    assert script.choose(["src/model/rules.py"], []) == of_rules
    assert script.choose([], ["runner: "]) == runner
    assert set(script.choose(["src/model/rules.py"], ["runner: "])) == {*of_rules, *runner}
