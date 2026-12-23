"""The suite in parts at once (`scripts/run_suite.py`): what makes a file fail, the totals, the coverage put together,
the order, and Ctrl-C. Each test runs the script itself over a made-up repository with a few tiny test files, never over
this one's. Nothing here is timed: a wait has a limit only so that a broken script cannot hang the suite.
"""
import importlib.util
import json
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
SCRIPT = ROOT / "scripts" / "run_suite.py"
LIMIT = 100  # seconds, for what takes one or two

GOOD = "def test_a():\n    pass\n\n\ndef test_b():\n    pass\n"
FAILS = "def test_c():\n    pass\n\n\ndef test_d():\n    assert 'apples' == 'pears'\n"
KILLED = "import os, signal\n\n\ndef test_e():\n    os.kill(os.getpid(), signal.SIGKILL)\n"
LEAVES = "import os\n\n\ndef test_f():\n    os._exit(0)\n"  # the whole process gone with pytest's exit for "all passed"
EMPTY = "HELPER = 'no test here'\n"
SKIPPED_WHOLE = "import pytest\n\npytest.skip('no Node here', allow_module_level=True)\n"
SKIPPED_EACH = "import pytest\n\n\n@pytest.mark.skip\ndef test_g():\n    pass\n"


@pytest.fixture
def repo(tmp_path):
    """A made-up repository: the script, pytest's settings as this repository has them, and no tests yet."""
    path = tmp_path / "repo"
    (path / "scripts").mkdir(parents=True)
    (path / "tests").mkdir()
    (path / "src").mkdir()
    (tmp_path / "temp").mkdir()
    shutil.copy2(SCRIPT, path / "scripts")
    (path / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["src"]\naddopts = "-q"\n')
    return path


def write(repo: Path, **files: str) -> None:
    for name, text in files.items():
        (repo / "tests" / f"test_{name}.py").write_text(text)


def environment(repo: Path) -> dict:
    """Its temporary files go to a folder of the test's own, so that what is left behind shows."""
    return os.environ | {"TMPDIR": str(repo.parent / "temp")}


def run(repo: Path, *args: str, start: tuple = ()) -> tuple[int, list[str]]:
    """The script's exit code and the lines it printed."""
    ran = subprocess.run([*start, sys.executable, "scripts/run_suite.py", *args], cwd=repo, env=environment(repo),
                         capture_output=True, text=True, timeout=LIMIT)
    assert ran.stderr == ""
    assert list((repo.parent / "temp").iterdir()) == []
    return ran.returncode, ran.stdout.splitlines()


def test_every_file_passes_and_the_totals_add_up(repo):
    """A file skipped as a whole (as the Node tests are without Node) and one whose tests are all skipped both pass.
    Test files are those pytest itself would find, by either form of name, each once."""
    write(repo, good=GOOD, whole=SKIPPED_WHOLE, each=SKIPPED_EACH, both_test="def test_h():\n    pass\n")
    (repo / "tests" / "deeper").mkdir()
    (repo / "tests" / "deeper" / "more_test.py").write_text("def test_i():\n    pass\n")
    code, lines = run(repo)
    assert code == 0
    assert re.fullmatch(r"5 files: 4 passed, 2 skipped in \d+ s", lines[0])
    assert lines[1:] == ["every file passed"]


@pytest.mark.parametrize("text, code, shown", [
    (FAILS, 1, "assert 'apples' == 'pears'"),
    (KILLED, -9, None),
    (LEAVES, 0, None),
    (EMPTY, 5, "no tests ran in"),
], ids=["a test fails", "killed", "gone with exit 0", "no test in it"])
def test_one_bad_file_fails_the_run_and_is_shown(repo, text, code, shown):
    write(repo, good=GOOD, bad=text)
    failed, lines = run(repo)
    assert failed == 1
    assert lines[0] == f"--- tests/test_bad.py (exit {code})"
    assert shown is None or any(shown in line for line in lines)
    assert lines[-1] == "FAILED: tests/test_bad.py"
    assert not any(line.startswith("--- tests/test_good.py") for line in lines)


def test_a_file_that_is_not_there_fails(repo):
    write(repo, good=GOOD)
    code, lines = run(repo, "tests/test_good.py", "tests/test_gone.py")
    assert code == 1
    assert "ERROR: file or directory not found: tests/test_gone.py" in lines
    assert lines[-1] == "FAILED: tests/test_gone.py"


def test_a_run_where_everything_is_skipped_does_not_pass(repo):
    write(repo, whole=SKIPPED_WHOLE)
    code, lines = run(repo)
    assert (code, lines[-1]) == (1, "NOT PASSED: no test ran")


@pytest.mark.parametrize("workers", ["0", "-1"])
def test_fewer_than_one_worker_is_refused(repo, workers):
    write(repo, good=GOOD)
    assert run(repo, "--workers", workers) == (2, ["nothing was run: --workers must be 1 or more"])


def test_only_the_files_named_run(repo):
    write(repo, good=GOOD, bad=FAILS)
    code, lines = run(repo, "tests/test_good.py")
    assert code == 0
    assert lines[0].startswith("1 files: 2 passed in ")


def test_the_parts_coverage_is_put_together_and_fails_under_the_limit(repo):
    """Each file runs half of the package: together all of it, one alone less than the limit."""
    (repo / "src" / "collector").mkdir()
    (repo / "src" / "collector" / "__init__.py").write_text(
        "def one():\n    a = 1\n    b = 2\n    return a + b\n\n\ndef two():\n    a = 3\n    b = 4\n    return a + b\n")
    write(repo, one="import collector\n\n\ndef test_one():\n    assert collector.one() == 3\n",
          two="import collector\n\n\ndef test_two():\n    assert collector.two() == 7\n")
    code, lines = run(repo, "--cov")
    assert (code, lines[-1]) == (0, "every file passed")
    code, lines = run(repo, "--cov", "tests/test_one.py")
    assert (code, lines[-1]) == (1, "NOT PASSED: the coverage is under 95%")
    assert any(re.match(r"src/collector/__init__.py +8 +3 +62%", line) for line in lines)


def test_it_measures_what_ci_measures():
    """One place holds the packages and the limit, CI's own command; the script's are held equal to it here."""
    spec = importlib.util.spec_from_file_location("run_suite_under_test", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    command, = re.findall(r"- run: (pytest .*)", (ROOT / ".github" / "workflows" / "ci.yml").read_text())
    asked = [f"--cov={package}" for package in script.PACKAGES] + [f"--cov-fail-under={script.LEAST_COVERAGE}"]
    assert command.split() == ["pytest", *asked]


def test_the_slowest_of_the_last_run_go_first(repo):
    """By the times kept from the last run; a file with none goes by its size. Each run keeps its own times."""
    for name in ("quick", "slow", "new"):
        write(repo, **{name: "def test_it():\n    with open('order', 'a') as order:\n"
                             f"        order.write('{name} ')\n"})
    times = repo / ".pytest_cache" / "suite-times.json"
    times.parent.mkdir()
    times.write_text(json.dumps({"tests/test_quick.py": 0, "tests/test_slow.py": 1000, "tests/test_other.py": 7}))
    assert run(repo, "--workers", "1")[0] == 0
    assert (repo / "order").read_text().split() == ["slow", "new", "quick"]
    kept = json.loads(times.read_text())
    assert kept.keys() == {"tests/test_quick.py", "tests/test_slow.py", "tests/test_new.py", "tests/test_other.py"}
    assert kept["tests/test_slow.py"] < 1000 and kept["tests/test_other.py"] == 7
    assert os.listdir(times.parent) == [times.name]


def test_each_file_can_be_stopped_with_ctrl_c_though_the_run_was_started_ignoring_it(repo):
    """As a shell's background job is. The project's Ctrl-C tests fail in a process that inherits that."""
    write(repo, ctrl_c="import signal\n\n\ndef test_it():\n"
                       "    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler\n")
    code, lines = run(repo, start=("sh", "-c", 'trap "" INT; exec "$@"', "sh"))
    assert code == 0, lines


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


def test_ctrl_c_ends_the_run_and_every_file_it_has_going(repo):
    """The signal goes to the script alone: its files are in sessions of their own, so it has to pass it on. The test
    that is waiting ends as at any Ctrl-C, its clean-up done, not killed."""
    pid = repo.parent / "pid"
    write(repo, waits="import os, time\n\n\ndef test_it():\n"
                      f"    with open({str(pid)!r} + '.part', 'w') as part:\n        part.write(str(os.getpid()))\n"
                      f"    os.replace({str(pid)!r} + '.part', {str(pid)!r})\n    try:\n        time.sleep(600)\n"
                      f"    finally:\n        open({str(pid)!r} + '.cleaned', 'w').close()\n")
    process = subprocess.Popen([sys.executable, "scripts/run_suite.py"], cwd=repo, env=environment(repo),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        wait_until(pid.exists)
        process.send_signal(signal.SIGINT)
        stdout, stderr = process.communicate(timeout=LIMIT)
        assert (process.returncode, stdout) == (1, "")
        assert stderr == "stopped before the end: this run says nothing about the tests\n"
        wait_until(lambda: gone(int(pid.read_text())))
        assert pid.with_name("pid.cleaned").exists()
        assert list((repo.parent / "temp").iterdir()) == []
    finally:
        process.kill()
        if pid.exists() and not gone(int(pid.read_text())):
            os.kill(int(pid.read_text()), signal.SIGKILL)
