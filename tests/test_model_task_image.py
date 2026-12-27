"""Pin the image of the nightly model build (docs/nightly-container.md, section 2): its recipe, its two pins, what
Docker may see of the checkout, CI's job that builds and checks it, and the monthly pull request for a newer base.

The files are read as text and nothing is built here: CI's second job does that. No version of the base image is written
out, so that Dependabot's pull request, which moves its patch number and its digest, passes these tests.
"""
import ast
import json
import re
import subprocess
from pathlib import Path

import yaml  # cfn-lint brings it

ROOT = Path(__file__).parent.parent
FOLDER = ROOT / "model-task-stack"
RECIPE = FOLDER / "Dockerfile"
CI = ROOT / ".github" / "workflows" / "ci.yml"


def instructions():
    """The recipe's lines as (instruction, the rest), comments left out."""
    lines = [line for line in RECIPE.read_text().splitlines() if line.strip() and not line.startswith("#")]
    return [(name.upper(), rest) for name, rest in (line.split(maxsplit=1) for line in lines)]


def every(name):
    return [rest for instruction, rest in instructions() if instruction == name]


def lines_of(path):
    """A file's lines without its comments and empty lines."""
    return [line for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]


def tracked(*folders):
    listing = subprocess.run(["git", "ls-files", *folders], cwd=ROOT, check=True, capture_output=True, text=True)
    return listing.stdout.splitlines()


def test_the_base_is_pinned_by_version_and_digest():
    """By its digest too, so that the name can never come to mean other bytes; on Python 3.13, as the Mac and CI are."""
    [base] = every("FROM")
    assert re.fullmatch(r"python:3\.13\.\d+-slim-trixie@sha256:[0-9a-f]{64}", base)


def test_only_the_builds_code_goes_in():
    assert every("COPY") == ["model-task-stack/requirements.txt /opt/requirements.txt",
                             "src/model /app/model", "src/nightly /app/nightly"]
    assert every("ADD") == []


def test_it_runs_the_module_as_a_plain_user():
    """In the list form Docker starts Python itself; in the other it starts a shell, and ECS's SIGTERM would reach the
    shell and not the build."""
    names = [name for name, _ in instructions()]
    assert every("USER") == ["nightly"]
    assert names.index("USER") > max(place for place, name in enumerate(names) if name == "RUN")
    assert every("WORKDIR") == ["/app"]  # where `python -m` looks for the package
    [entry] = every("ENTRYPOINT")
    assert entry.startswith("[") and json.loads(entry) == ["python", "-m", "nightly.task"]


def test_no_line_needs_buildkit():
    """The Mac has Docker's older builder alone, and CI's newer one would take these without a word."""
    assert re.findall(r"#\s*syntax|--mount|--chmod|<<", RECIPE.read_text(), re.IGNORECASE) == []


def test_the_pins_are_what_the_mac_and_ci_install():
    [duckdb] = [line for line in lines_of(ROOT / "requirements-dev.txt") if line.startswith("duckdb==")]
    [boto3] = [line for line in lines_of(ROOT / "src" / "requirements.txt") if line.startswith("boto3==")]
    assert lines_of(FOLDER / "requirements.txt") == [duckdb, boto3]
    [run] = every("RUN")
    assert "pip install --no-cache-dir -r /opt/requirements.txt " in run  # the pins, and no package beside them


def test_docker_sees_the_builds_code_alone():
    """In this order: the last line that matches a file decides. At the root, where the older builder looks for it."""
    assert lines_of(ROOT / ".dockerignore") == ["*", "!src/model", "!src/nightly", "!model-task-stack/requirements.txt",
                                                "**/__pycache__", "**/*.pyc", "**/.DS_Store"]


def imported(source):
    """The first name of each module `source` imports, inside a function too; `from . import x` stays in its package."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add(node.module.split(".")[0])
    return names


def test_the_build_imports_only_what_the_image_holds():
    """A third folder of src/ would import on the Mac, in CI's tests and in the function, and fail in the image alone.
    Both folders are asked for by name somewhere, so neither is in the image for nothing."""
    ours = {path.split("/")[1] for path in tracked("src") if path.count("/") > 1}
    held = {rest.split()[0].removeprefix("src/") for rest in every("COPY") if rest.startswith("src/")}
    code = [path for path in tracked("src/nightly", "src/model") if path.endswith(".py")]
    named = set().union(*(imported((ROOT / path).read_text(encoding="utf-8")) for path in code))
    assert named & ours == held


def test_ci_builds_and_checks_the_image_on_arm64():
    """On the processor the task runs on, so nothing is emulated. CI reads the repository and pushes nothing."""
    text = CI.read_text()
    workflow = yaml.safe_load(text)
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["image"] == {
        "runs-on": "ubuntu-24.04-arm",
        "steps": [{"uses": "actions/checkout@v4"},
                  {"run": "docker build -f model-task-stack/Dockerfile -t flights-archive-model-task ."},
                  {"run": "sh scripts/image_check.sh flights-archive-model-task"}]}
    assert re.findall(r"docker push|\baws", text, re.IGNORECASE) == []


def test_dependabot_moves_the_base_image_once_a_month():
    """Patch releases and rebuilt images only: 3.13 is what the Mac, CI and the functions run."""
    assert yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text()) == {
        "version": 2,
        "updates": [{
            "package-ecosystem": "docker",
            "directory": "/model-task-stack",
            "schedule": {"interval": "monthly"},
            "ignore": [{"dependency-name": "python",
                        "update-types": ["version-update:semver-minor", "version-update:semver-major"]}]}]}
