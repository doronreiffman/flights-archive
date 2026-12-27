"""scripts/image_check.sh, run against a fake `docker` that records its calls (docs/nightly-container.md, section 2).

The fake's image is a folder: a run whose program is `find` looks through it with this machine's own, so that what the
script asks for, and not only what it does with an answer, decides the result.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from test_deploy_nightly import GIT, clean_env

SCRIPT = Path(__file__).parent.parent / "scripts" / "image_check.sh"
IMAGE = "flights-archive-model-task"
LINE = "alert drill: nothing was read or written"
RUN = ["run", "--rm", "--network", "none"]
DRILL = [*RUN, "-e", "ARCHIVE_BUCKET=drill-archive", "-e", "MODEL_BUCKET=drill-models", IMAGE, "--drill"]


def checkout(root):
    """A small committed checkout at `root` with the script in it. One tracked file is of a folder the image leaves out,
    and one file of src/nightly is not tracked."""
    for name in ("src/model/__init__.py", "src/model/build.py", "src/nightly/__init__.py", "src/nightly/task.py",
                 "src/timeline/build.py"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("")
    (root / "scripts").mkdir()
    shutil.copy(SCRIPT, root / "scripts")
    for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "copy"]):
        subprocess.run([*GIT, *step], cwd=root, check=True, env=clean_env(), capture_output=True)
    (root / "src" / "nightly" / "untracked.py").write_text("")


def image(root, app):
    """What a good image holds under /app: the tracked files, and one that Python compiled."""
    for folder in ("model", "nightly"):
        shutil.copytree(root / "src" / folder, app / folder)
    (app / "nightly" / "untracked.py").unlink()
    (app / "nightly" / "__pycache__").mkdir()
    (app / "nightly" / "__pycache__" / "task.cpython-313.pyc").write_text("")


def run_check(tmp_path, *arguments, machine="arm64", user="1000", drill=f"nightly.handler.DrillError: {LINE}",
              drill_exit=1, drill_stream=1, change=lambda app: None):
    """The script on a good image, but for what the keywords change; returns what it did and docker's calls."""
    root, app, bin_dir, log = (tmp_path / name for name in ("repo", "app", "bin", "calls.log"))
    checkout(root)
    image(root, app)
    change(app)
    bin_dir.mkdir()
    fake = bin_dir / "docker"
    fake.write_text(f"""#!/bin/sh
printf '%s\\t' "$@" >> '{log}'; echo >> '{log}'
case "$*" in
  *no-such-image*) echo "Error: No such image" >&2; exit 125 ;;
  "image inspect "*) echo '{machine}' ;;
  *"--entrypoint id "*) echo '{user}' ;;
  *"--entrypoint find "*)
    while [ "$#" -gt 0 ] && [ "$1" != /app ]; do shift; done
    shift
    find '{app}' "$@" | sed 's|^{app}/|/app/|' ;;
  *) echo '{drill}' >&{drill_stream}; exit {drill_exit} ;;
esac
""")
    fake.chmod(0o755)
    env = dict(clean_env(), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    done = subprocess.run(["sh", str(root / "scripts" / "image_check.sh"), *arguments], env=env, cwd=tmp_path,
                          capture_output=True, text=True, timeout=60)
    calls = [line.split("\t")[:-1] for line in log.read_text().splitlines()] if log.exists() else []
    return done, calls


def test_a_good_image_passes(tmp_path):
    """No run of the image has a network, and the drill gets two made-up bucket names and nothing else."""
    done, calls = run_check(tmp_path, IMAGE)
    assert (done.returncode, done.stderr) == (0, "")
    assert calls[0] == ["image", "inspect", "--format", "{{.Architecture}}", IMAGE]
    assert calls[1] == [*RUN, "--entrypoint", "id", IMAGE, "-u"]
    assert [call[:4] for call in calls[1:]] == [RUN] * 3
    assert calls[-1] == DRILL


@pytest.mark.parametrize("wrong, said", [
    ({"machine": "amd64"}, "built for amd64, not arm64"),
    ({"user": "0"}, 'its user id is "0", not a number above 0'),
    ({"user": "uid=0(root) gid=0(root)"}, 'its user id is "uid=0(root) gid=0(root)", not a number above 0'),
    ({"user": ""}, 'its user id is "", not a number above 0'),
    ({"change": lambda app: (app / "nightly" / "untracked.py").write_text("")},
     "too many: /app/nightly/untracked.py\nmissing: none"),
    ({"change": lambda app: (app / "nightly" / "notes.txt").write_text("")},
     "too many: /app/nightly/notes.txt\nmissing: none"),
    ({"change": lambda app: (app / "model" / "build.py").unlink()}, "too many: none\nmissing: /app/model/build.py"),
    ({"drill_exit": 0}, "the drill ended with exit 0, not 1"),
    ({"drill": "No module named nightly.task", "drill_stream": 2},  # as Python says it, on standard error
     f'the drill did not say "{LINE}" (exit 1):\nNo module named nightly.task'),
], ids=["another processor", "root", "a user id that is no number", "no user id", "a file too many",
        "a file too many, not Python's", "a file missing", "a drill that exits 0", "a drill without its line"])
def test_a_wrong_image_is_named_and_refused(tmp_path, wrong, said):
    done, _ = run_check(tmp_path, IMAGE, **wrong)
    assert (done.returncode, done.stdout) == (1, "")
    assert done.stderr.startswith(f"{IMAGE}: ") and said in done.stderr


def test_an_image_docker_cannot_read_is_refused(tmp_path):
    """No such image, or no Docker running: docker's own words, and exit 1 whatever its own exit was."""
    done, calls = run_check(tmp_path, "no-such-image")
    assert done.returncode == 1 and "Error: No such image" in done.stderr
    assert len(calls) == 1


@pytest.mark.parametrize("arguments", [[], [IMAGE, "extra"]], ids=["none", "two"])
def test_any_other_number_of_arguments_is_refused(tmp_path, arguments):
    done, calls = run_check(tmp_path, *arguments)
    assert done.returncode == 1 and "give one image" in done.stderr
    assert calls == []
