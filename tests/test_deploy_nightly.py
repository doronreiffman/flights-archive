"""scripts/deploy_nightly.sh, run against a fake `aws` and a fake `sam` that record their calls instead of touching
AWS (docs/nightly-model.md, section 5: "Two ways a deploy could reach the collector, both closed by the deploy
script"). Each fake appends its name, the folder it ran in and its arguments, tab-separated, to a log."""
import os
import select
import shutil
import signal
import stat
import subprocess
import termios
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "deploy_nightly.sh"
SAMCONFIG = (ROOT / "model-stack" / "samconfig.toml").read_text()
GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "core.hooksPath=/dev/null", "-c", "init.defaultBranch=main"]
OURS = "arn:aws:iam::137953273942:user/doron-admin"
ADDRESS = "https://hc-ping.com/abc"
PROMPT = "healthchecks.io ping address for the model check:"
IDENTITY = ["aws", "sts", "get-caller-identity", "--profile", "flights-sam", "--query", "Arn", "--output", "text"]
BUILD = ["sam", "build", "--template-file", "template.yaml", "--build-dir", ".aws-sam/build"]


def parameter(stack, key):
    """The one question the scripts ask about a secret parameter: whether the stack has its key, never its value."""
    return ["aws", "cloudformation", "describe-stacks", "--stack-name", stack, "--profile", "flights-sam",
            "--region", "il-central-1", "--query", f"Stacks[0].Parameters[?ParameterKey=='{key}'].ParameterKey",
            "--output", "text"]


CHECKS = [IDENTITY, parameter("flights-archive-model", "HealthcheckUrl")]


def deploy(state, kept=()):
    """The whole `sam deploy` call; a parameter in `kept` is left out of it, not passed empty."""
    overrides = ["ArchiveBucketName=flights-archive-archivebucket-onpwo5ns74tw", f"HealthcheckUrl={ADDRESS}",
                 f"ScheduleState={state}"]
    return ["sam", "deploy", "--template-file", ".aws-sam/build/template.yaml", "--stack-name", "flights-archive-model",
            "--profile", "flights-sam", "--region", "il-central-1", "--capabilities", "CAPABILITY_IAM", "--resolve-s3",
            "--confirm-changeset", "--parameter-overrides",
            *[override for override in overrides if override.split("=")[0] not in kept]]


def offered(prompt):
    """`prompt` as it reads when there is a value to keep."""
    return prompt.removesuffix(":") + " (Enter keeps the current one):"


# What the fake `aws` says of the deployed stack's own parameters, as shell; $stack and $query are the call's.

def stack_with(*keys):
    """A deployed stack that has these parameters: a query for one key answers that key, or an empty line."""
    return (f"found=; for key in {' '.join(keys)}; do\n"
            "      case \"$query\" in \"Stacks[0].Parameters[?ParameterKey=='$key'].ParameterKey\") found=$key;; esac\n"
            "    done; echo \"$found\"")


AWS_ERROR = "An error occurred"
NO_STACK = (f'echo "{AWS_ERROR} (ValidationError) when calling the DescribeStacks operation: Stack with id $stack does'
            ' not exist" >&2; exit 254')
# A call that fails counts as nothing to keep whatever it printed first: this one prints the key.
FAILING = stack_with("HealthcheckUrl", "AlertEmail") + f'; echo "{AWS_ERROR} (Throttling): Rate exceeded" >&2; exit 254'
NOTHING_TO_KEEP = pytest.mark.parametrize("deployed", [NO_STACK, stack_with(), "echo None", FAILING],
                                          ids=["no stack yet", "a stack without the parameter",
                                               "a stack with no parameters at all", "a call that fails"])


def checkout(root, samconfig=SAMCONFIG, committed=True):
    """A copy at `root` of what the script reads (itself, model-stack/samconfig.toml) with a tracked README.md and a
    .gitignore that ignores ignored/, committed unless not `committed`, when it is no git checkout at all. The script
    deploys only from a clean tree, and this repository's own tree is not clean while the mutation check edits a
    file, so every test runs the script from a copy. Returns the copied script."""
    (root / "scripts").mkdir(parents=True)
    (root / "model-stack").mkdir()
    script = root / "scripts" / "deploy_nightly.sh"
    shutil.copy(SCRIPT, script)
    (root / "model-stack" / "samconfig.toml").write_text(samconfig)
    (root / "README.md").write_text("a tracked file\n")
    (root / ".gitignore").write_text("ignored/\n")
    if committed:
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "copy"]):
            subprocess.run([*GIT, *step], cwd=root, check=True, env=clean_env(), capture_output=True)
    return script


def stack_folder(script):
    return (script.parent.parent / "model-stack").resolve()


def clean_env():
    """The environment without git's own variables, which would point git at another repository, and without the
    machine's and the user's git settings, so that only a test's own settings reach git."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return dict(env, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def fakes(tmp_path, arn=OURS, on_identity="", deployed=NO_STACK):
    """A fake `aws` and `sam` in tmp_path/bin; returns the environment that puts them first and the log's path.
    `deployed` is what the fake `aws` says of the stack's own parameters. At a terminal, the fake `sam` also notes in
    tmp_path/echo.log whether the terminal echoes what is typed."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    echo_log = tmp_path / "echo.log"
    echoes = (f"if [ -t 0 ]; then if stty -a | tr ' ' '\\n' | grep -qx echo; then echo on; else echo off; fi"
              f" >> '{echo_log}'; fi\n")
    aws = (f'case "$1" in\n'
           f'  sts) {on_identity}echo "{arn}";;\n'
           '  cloudformation)\n'
           '    stack=; query=; previous=\n'
           '    for argument in "$@"; do\n'
           '      case "$previous" in --stack-name) stack=$argument;; --query) query=$argument;; esac\n'
           '      previous=$argument\n'
           '    done\n'
           f'    {deployed};;\n'
           'esac\n')
    for name, answer in [("aws", aws), ("sam", echoes)]:
        fake = bin_dir / name
        fake.write_text("#!/bin/sh\n"
                        f"printf '%s\\t' {name} \"$(pwd -P)\" \"$@\" >> '{log}'; echo >> '{log}'\n" + answer)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    # git looks no higher than tmp_path, so a copy left uncommitted is no checkout wherever tmp_path is
    return dict(clean_env(), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                GIT_CEILING_DIRECTORIES=str(tmp_path)), log


def read_calls(log):
    """Each call as (folder it ran in, [name, *arguments])."""
    if not log.exists():
        return []
    calls = []
    for line in log.read_text().splitlines():
        name, folder, *arguments = line.split("\t")[:-1]
        calls.append((Path(folder).resolve(), [name, *arguments]))
    return calls


def run_deploy(tmp_path, *arguments, arn=OURS, typed=ADDRESS + "\n", cwd=None, script=None, on_identity="",
               deployed=NO_STACK):
    """The script as the owner runs it, from a committed copy's root unless told otherwise, the address on stdin.
    `on_identity` is shell the fake `aws` runs at the identity check, before the prompt; `deployed` is what it says of
    the stack's own parameters: by default there is no stack yet."""
    script = script or checkout(tmp_path / "repo")
    env, log = fakes(tmp_path, arn, on_identity, deployed)
    done = subprocess.run(["sh", str(script), *arguments], env=env, input=typed, capture_output=True, text=True,
                          cwd=cwd or script.parent.parent, timeout=60)
    return done, read_calls(log)


def refused(done):
    return done.returncode == 1 and done.stderr.rstrip().endswith("nothing deployed")


@pytest.mark.parametrize("state", ["DISABLED", "ENABLED"])
def test_checks_then_builds_then_deploys(tmp_path, state):
    done, calls = run_deploy(tmp_path, state)
    assert done.returncode == 0, done.stderr
    assert [call for _, call in calls] == [*CHECKS, BUILD, deploy(state)]
    assert [folder for folder, call in calls if call[0] == "sam"] == [(tmp_path / "repo" / "model-stack").resolve()] * 2
    assert PROMPT in done.stderr


def test_no_argument_deploys_nothing(tmp_path):
    """The state is always given: with a default, a redeploy that left it out would switch a live schedule off."""
    done, calls = run_deploy(tmp_path)
    assert refused(done) and "DISABLED or ENABLED" in done.stderr
    assert calls == []


def test_another_account_deploys_nothing(tmp_path):
    done, calls = run_deploy(tmp_path, "DISABLED", arn="arn:aws:iam::999999999999:user/someone")
    assert refused(done)
    assert [call for _, call in calls] == [IDENTITY]


@pytest.mark.parametrize("arguments", [["enabled"], ["--stack-name", "flights-archive"], ["ENABLED", "extra"], [""]])
def test_an_unknown_argument_deploys_nothing(tmp_path, arguments):
    done, calls = run_deploy(tmp_path, *arguments)
    assert refused(done)
    assert calls == []


def test_a_samconfig_naming_another_stack_deploys_nothing(tmp_path):
    """The folder's samconfig.toml is what a sam command typed there follows: one aimed at the collector's stack is
    refused before anything runs, wherever the script's copy sits."""
    script = checkout(tmp_path / "repo", samconfig=SAMCONFIG.replace('stack_name = "flights-archive-model"',
                                                                     'stack_name = "flights-archive"'))
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert refused(done) and "samconfig.toml" in done.stderr
    assert calls == []


@pytest.mark.parametrize("change", ["a changed file", "a staged file", "a new file"])
def test_changes_no_commit_holds_deploy_nothing(tmp_path, change):
    """Changed, staged or new files stop it before any AWS call (what git ignores is not checked)."""
    script = checkout(tmp_path / "repo")
    root = script.parent.parent
    if change == "a changed file":
        (root / "README.md").write_text("changed\n")
    else:
        (root / "new.txt").write_text("new\n")
        if change == "a staged file":
            subprocess.run([*GIT, "add", "new.txt"], cwd=root, check=True, env=clean_env())
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert refused(done) and "git status --porcelain" in done.stderr
    assert calls == []


def test_a_change_made_after_the_first_check_deploys_nothing(tmp_path):
    """A file changed after the first check (here at the identity check) stops the deploy before the build. The test
    at a terminal below changes it while the prompt itself waits."""
    script = checkout(tmp_path / "repo")
    done, calls = run_deploy(tmp_path, "DISABLED", script=script,
                             on_identity=f"echo changed >> '{script.parent.parent / 'README.md'}'; ")
    assert refused(done) and "git status --porcelain" in done.stderr
    assert [call for _, call in calls] == CHECKS


def test_a_new_file_counts_whatever_git_is_set_to_show(tmp_path):
    """git status hides new files when status.showUntrackedFiles is no: the check counts them all the same."""
    script = checkout(tmp_path / "repo")
    root = script.parent.parent
    subprocess.run([*GIT, "config", "status.showUntrackedFiles", "no"], cwd=root, check=True, env=clean_env())
    (root / "new.txt").write_text("new\n")
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert refused(done)
    assert calls == []


@pytest.mark.parametrize("dirty", ["the script's", "the starting folder's"])
def test_the_tree_checked_is_the_scripts_own(tmp_path, dirty):
    """Started from inside another checkout, the script checks its own: its own changes stop it, the other's do not."""
    script = checkout(tmp_path / "repo")
    other = checkout(tmp_path / "other").parent.parent
    ((script.parent.parent if dirty == "the script's" else other) / "README.md").write_text("changed\n")
    done, calls = run_deploy(tmp_path, "DISABLED", script=script, cwd=other)
    if dirty == "the script's":
        assert refused(done)
        assert calls == []
    else:
        assert done.returncode == 0, done.stderr
        assert [call for _, call in calls] == [*CHECKS, BUILD, deploy("DISABLED")]


def test_an_ignored_file_is_not_a_change(tmp_path):
    """sam build's own folder, model-stack/.aws-sam, is ignored by git: what git ignores does not stop a deploy."""
    script = checkout(tmp_path / "repo")
    (script.parent.parent / "ignored").mkdir()
    (script.parent.parent / "ignored" / "file").write_text("ignored\n")
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert done.returncode == 0, done.stderr
    assert [call for _, call in calls] == [*CHECKS, BUILD, deploy("DISABLED")]


def test_outside_a_git_checkout_deploys_nothing(tmp_path):
    script = checkout(tmp_path / "repo", committed=False)
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert refused(done) and "not a git checkout" in done.stderr
    assert calls == []


@pytest.mark.parametrize("typed", ["\n", "", "https://healthchecks.io/projects/x\n", "https://hc-ping.com/\n"],
                         ids=["an empty line", "no line at all", "the project's page", "the bare address"])
def test_a_wrong_address_deploys_nothing(tmp_path, typed):
    done, calls = run_deploy(tmp_path, "DISABLED", typed=typed)
    assert refused(done)
    assert [call for _, call in calls] == CHECKS
    if typed.strip():
        assert typed.strip() not in done.stdout + done.stderr


def test_the_address_is_never_printed(tmp_path):
    done, calls = run_deploy(tmp_path, "DISABLED")
    assert done.returncode == 0, done.stderr
    assert ADDRESS not in done.stdout and ADDRESS not in done.stderr
    assert "hc-ping.com/abc" not in done.stdout + done.stderr


def test_it_runs_from_anywhere(tmp_path):
    """From a folder outside any checkout: the script works in its own repository, wherever it is started."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    script = checkout(tmp_path / "repo")
    done, calls = run_deploy(tmp_path, "DISABLED", cwd=elsewhere, script=script)
    assert done.returncode == 0, done.stderr
    assert [(folder, call[:2]) for folder, call in calls if call[0] == "sam"] == [
        (stack_folder(script), ["sam", "build"]), (stack_folder(script), ["sam", "deploy"])]


# Enter at the prompt keeps the address the deployed stack has: the parameter is left out of the deploy, and sam then
# has CloudFormation use the stack's previous value. On a stack that does not have it there is nothing to keep.

@pytest.mark.parametrize("typed", ["\n", "  \n"], ids=["an empty line", "only spaces"])
def test_enter_keeps_the_address_the_stack_has(tmp_path, typed):
    done, calls = run_deploy(tmp_path, "ENABLED", typed=typed, deployed=stack_with("HealthcheckUrl"))
    assert done.returncode == 0, done.stderr
    assert [call for _, call in calls] == [*CHECKS, BUILD, deploy("ENABLED", kept=["HealthcheckUrl"])]
    assert offered(PROMPT) in done.stderr
    assert "keeping the current ping address" in done.stderr
    assert not [argument for _, call in calls for argument in call if "ParameterValue" in argument]


@pytest.mark.parametrize("typed", [ADDRESS + "\n", ADDRESS], ids=["a line", "a last line without a newline"])
@pytest.mark.parametrize("deployed", [stack_with("HealthcheckUrl"), NO_STACK], ids=["one to keep", "no stack yet"])
def test_a_typed_address_is_the_one_deployed(tmp_path, typed, deployed):
    done, calls = run_deploy(tmp_path, "ENABLED", typed=typed, deployed=deployed)
    assert done.returncode == 0, done.stderr
    assert [call for _, call in calls] == [*CHECKS, BUILD, deploy("ENABLED")]
    assert "keeping" not in done.stderr
    assert "hc-ping.com/abc" not in done.stdout + done.stderr


@pytest.mark.parametrize("typed", ["https://healthchecks.io/projects/x\n", "https://hc-ping.com/\n"],
                         ids=["the project's page", "the bare address"])
def test_a_wrong_address_is_refused_with_one_to_keep_too(tmp_path, typed):
    done, calls = run_deploy(tmp_path, "DISABLED", typed=typed, deployed=stack_with("HealthcheckUrl"))
    assert refused(done)
    assert [call for _, call in calls] == CHECKS
    assert typed.strip() not in done.stdout + done.stderr


@NOTHING_TO_KEEP
def test_enter_with_nothing_to_keep_deploys_nothing(tmp_path, deployed):
    done, calls = run_deploy(tmp_path, "DISABLED", typed="\n", deployed=deployed)
    assert refused(done)
    assert [call for _, call in calls] == CHECKS
    assert PROMPT in done.stderr and "Enter keeps" not in done.stderr
    assert "no ping address typed" in done.stderr


@NOTHING_TO_KEEP
def test_a_typed_address_deploys_when_there_is_nothing_to_keep(tmp_path, deployed):
    """The question about the stack never ends the script, and aws's error for a stack not there yet is not shown."""
    done, calls = run_deploy(tmp_path, "DISABLED", deployed=deployed)
    assert done.returncode == 0, done.stderr
    assert [call for _, call in calls] == [*CHECKS, BUILD, deploy("DISABLED")]
    assert AWS_ERROR not in done.stdout + done.stderr


@pytest.mark.parametrize("typed", ["", "  "], ids=["no line at all", "spaces without a newline"])
def test_the_end_of_input_is_not_enter(tmp_path, typed):
    """Input that ends before a line is entered, as at Ctrl-D, keeps nothing even when there is an address to keep."""
    done, calls = run_deploy(tmp_path, "DISABLED", typed=typed, deployed=stack_with("HealthcheckUrl"))
    assert refused(done)
    assert [call for _, call in calls] == CHECKS
    assert offered(PROMPT) in done.stderr and "keeping" not in done.stderr


# At a terminal. The tests above give the address on a pipe, where nothing is ever echoed; at the owner's terminal the
# echo is the one place it could show. These run the script with a pseudo-terminal as its standard input.

def echo_on(fd):
    return bool(termios.tcgetattr(fd)[3] & termios.ECHO)


def wait_for(stream, text, seconds=20):
    """Read `stream` until `text` has appeared; what was read so far."""
    seen = b""
    deadline = time.monotonic() + seconds
    while text.encode() not in seen:
        left = deadline - time.monotonic()
        assert left > 0, f"no {text!r} within {seconds} s: {seen!r}"
        ready, _, _ = select.select([stream], [], [], left)
        if ready:
            chunk = os.read(stream.fileno(), 4096)
            assert chunk, f"the script closed its output before {text!r}: {seen!r}"
            seen += chunk
    return seen


def drained(fd):
    """What the terminal has sent back so far: its echo."""
    out = b""
    while select.select([fd], [], [], 0.2)[0]:
        try:
            chunk = os.read(fd, 4096)
        except OSError:  # a read may raise OSError once the other end is closed: treated as the end of output
            break
        if not chunk:
            break
        out += chunk
    return out


def run_at_a_terminal(tmp_path, interrupt=False, change=False, prompt=PROMPT, typed=ADDRESS + "\n",
                      deployed=NO_STACK):
    """The script at a pseudo-terminal: `typed` sent once `prompt` shows, or an interrupt sent there instead; with
    `change`, a tracked file is changed while the prompt waits, before the address is typed."""
    script = checkout(tmp_path / "repo")
    env, log = fakes(tmp_path, deployed=deployed)
    terminal, script_end = os.openpty()
    try:
        assert echo_on(script_end)  # a new terminal echoes: without the script's stty, the address would show
        with subprocess.Popen(["sh", str(script), "DISABLED"], stdin=script_end, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env, cwd=script.parent.parent) as process:
            try:
                wait_for(process.stderr, prompt)
                if change:
                    (script.parent.parent / "README.md").write_text("changed while the prompt waited\n")
                if interrupt:
                    process.send_signal(signal.SIGINT)
                else:
                    os.write(terminal, typed.encode())
                process.wait(timeout=30)
                echoed = drained(terminal)
                restored = echo_on(script_end)
            finally:
                if process.poll() is None:
                    process.kill()
        return process.returncode, echoed, restored, read_calls(log)
    finally:
        os.close(terminal)
        os.close(script_end)


def test_at_a_terminal_the_address_is_not_echoed_and_echo_comes_back(tmp_path):
    code, echoed, restored, calls = run_at_a_terminal(tmp_path)
    assert code == 0
    assert b"hc-ping.com" not in echoed
    assert restored
    assert [call for _, call in calls] == [*CHECKS, BUILD, deploy("DISABLED")]
    # back on before sam runs: sam deploy asks for confirmation before it applies the change set
    assert (tmp_path / "echo.log").read_text().split() == ["on", "on"]


def test_an_interrupt_at_the_prompt_turns_echo_back_on_and_deploys_nothing(tmp_path):
    code, _, restored, calls = run_at_a_terminal(tmp_path, interrupt=True)
    assert code != 0
    assert restored
    assert [call for _, call in calls] == CHECKS


def test_a_change_made_while_the_prompt_waits_deploys_nothing(tmp_path):
    """The prompt waits on a person, the longest pause in the script: a file changed then stops the deploy before the
    build, and echo still comes back on."""
    code, _, restored, calls = run_at_a_terminal(tmp_path, change=True)
    assert code == 1
    assert restored
    assert [call for _, call in calls] == CHECKS


def test_at_a_terminal_enter_keeps_the_address_and_echo_comes_back(tmp_path):
    code, _, restored, calls = run_at_a_terminal(tmp_path, prompt=offered(PROMPT), typed="\n",
                                                 deployed=stack_with("HealthcheckUrl"))
    assert code == 0
    assert restored
    assert [call for _, call in calls] == [*CHECKS, BUILD, deploy("DISABLED", kept=["HealthcheckUrl"])]
    assert (tmp_path / "echo.log").read_text().split() == ["on", "on"]


def test_at_a_terminal_ctrl_d_is_not_enter(tmp_path):
    code, _, restored, calls = run_at_a_terminal(tmp_path, prompt=offered(PROMPT), typed="\x04",
                                                 deployed=stack_with("HealthcheckUrl"))
    assert code == 1
    assert restored
    assert [call for _, call in calls] == CHECKS
