"""scripts/deploy_publish.sh, run against a fake `aws` and a fake `sam` that record their calls instead of touching
AWS (docs/nightly-site.md, "Deploy and prove"). Each fake appends its name, the folder it ran in and its arguments,
tab-separated, to a log. The fake `aws` answers the identity check, and each stack's output by the stack's name."""
import os
import shutil
import signal
import stat
import subprocess
from pathlib import Path

import pytest

from test_deploy_nightly import GIT, clean_env, drained, echo_on, wait_for

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "deploy_publish.sh"
SAMCONFIG = (ROOT / "publish-stack" / "samconfig.toml").read_text()
OURS = "arn:aws:iam::137953273942:user/doron-admin"
ADDRESS = "https://hc-ping.com/abc"
EMAIL = "owner@example.invalid"
TYPED = f"{ADDRESS}\n{EMAIL}\n"
MODEL_BUCKET = "flights-archive-model-modelbucket-abc123"
SITE_BUCKET = "flights-archive-site-sitebucket-abc123"
ARCHIVE_BUCKET = "flights-archive-archivebucket-onpwo5ns74tw"
PING_PROMPT = "healthchecks.io ping address for the site publish check:"
EMAIL_PROMPT = "email address for the site publish's emails:"
IDENTITY = ["aws", "sts", "get-caller-identity", "--profile", "flights-sam", "--query", "Arn", "--output", "text"]
BUILD = ["sam", "build", "--template-file", "template.yaml", "--build-dir", ".aws-sam/build"]


def output(stack, key):
    return ["aws", "cloudformation", "describe-stacks", "--stack-name", stack, "--profile", "flights-sam",
            "--region", "il-central-1", "--query", f"Stacks[0].Outputs[?OutputKey=='{key}'].OutputValue",
            "--output", "text"]


MODEL = output("flights-archive-model", "ModelBucketName")
SITE = output("flights-archive-site", "SiteBucketName")
CHECKS = [IDENTITY, MODEL, SITE]


def deploy(state, commit):
    return ["sam", "deploy", "--template-file", ".aws-sam/build/template.yaml", "--stack-name",
            "flights-archive-publish", "--profile", "flights-sam", "--region", "il-central-1", "--capabilities",
            "CAPABILITY_IAM", "--resolve-s3", "--confirm-changeset", "--parameter-overrides",
            f"ModelBucketName={MODEL_BUCKET}", f"SiteBucketName={SITE_BUCKET}", f"HealthcheckUrl={ADDRESS}",
            f"AlertEmail={EMAIL}", f"Commit={commit}", f"ScheduleState={state}"]


def checkout(root, samconfig=SAMCONFIG, committed=True):
    """A copy at `root` of what the script reads (itself, publish-stack/samconfig.toml) with a tracked README.md and a
    .gitignore that ignores ignored/, committed unless not `committed`, when it is no git checkout at all. The script
    deploys only from a clean tree, and this repository's own tree is not clean while the mutation check edits a
    file, so every test runs the script from a copy. Returns the copied script."""
    (root / "scripts").mkdir(parents=True)
    (root / "publish-stack").mkdir()
    script = root / "scripts" / "deploy_publish.sh"
    shutil.copy(SCRIPT, script)
    (root / "publish-stack" / "samconfig.toml").write_text(samconfig)
    (root / "README.md").write_text("a tracked file\n")
    (root / ".gitignore").write_text("ignored/\n")
    if committed:
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "copy"]):
            subprocess.run([*GIT, *step], cwd=root, check=True, env=clean_env(), capture_output=True)
    return script


def head(root):
    return subprocess.run([*GIT, "rev-parse", "HEAD"], cwd=root, check=True, env=clean_env(), capture_output=True,
                          text=True).stdout.strip()


def fakes(tmp_path, arn=OURS, model=MODEL_BUCKET, site=SITE_BUCKET, on_identity=""):
    """A fake `aws` and `sam` in tmp_path/bin; returns the environment that puts them first and the log's path. The
    fake `aws` answers describe-stacks by the value after --stack-name. At a terminal, the fake `sam` also notes in
    tmp_path/echo.log whether the terminal echoes what is typed."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    echo_log = tmp_path / "echo.log"
    aws = (f'case "$1" in\n'
           f'  sts) {on_identity}echo "{arn}";;\n'
           '  cloudformation)\n'
           '    stack=; previous=\n'
           '    for argument in "$@"; do\n'
           '      if [ "$previous" = --stack-name ]; then stack=$argument; fi\n'
           '      previous=$argument\n'
           '    done\n'
           f'    case "$stack" in\n'
           f'      flights-archive-model) echo "{model}";;\n'
           f'      flights-archive-site) echo "{site}";;\n'
           '    esac;;\n'
           'esac\n')
    echoes = (f"if [ -t 0 ]; then if stty -a | tr ' ' '\\n' | grep -qx echo; then echo on; else echo off; fi"
              f" >> '{echo_log}'; fi\n")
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


def run_deploy(tmp_path, *arguments, arn=OURS, model=MODEL_BUCKET, site=SITE_BUCKET, typed=TYPED, cwd=None,
               script=None, on_identity=""):
    """The script as the owner runs it, from a committed copy's root unless told otherwise, both addresses on stdin.
    `on_identity` is shell the fake `aws` runs at the identity check, before the prompts."""
    script = script or checkout(tmp_path / "repo")
    env, log = fakes(tmp_path, arn, model, site, on_identity)
    done = subprocess.run(["sh", str(script), *arguments], env=env, input=typed, capture_output=True, text=True,
                          cwd=cwd or script.parent.parent, timeout=60)
    return done, read_calls(log)


def calls_only(calls):
    return [call for _, call in calls]


def refused(done):
    return done.returncode == 1 and done.stderr.rstrip().endswith("nothing deployed")


@pytest.mark.parametrize("state", ["DISABLED", "ENABLED"])
def test_checks_then_builds_then_deploys(tmp_path, state):
    done, calls = run_deploy(tmp_path, state)
    assert done.returncode == 0, done.stderr
    assert calls_only(calls) == [*CHECKS, BUILD, deploy(state, head(tmp_path / "repo"))]
    assert [folder for folder, call in calls if call[0] == "sam"] == [
        (tmp_path / "repo" / "publish-stack").resolve()] * 2
    assert PING_PROMPT in done.stderr and EMAIL_PROMPT in done.stderr


def test_the_commit_passed_is_heads(tmp_path):
    """The dated note names the deployed code by the commit the stack is given: the copy's HEAD as it is now."""
    script = checkout(tmp_path / "repo")
    root = script.parent.parent
    first = head(root)
    (root / "README.md").write_text("a second commit\n")
    subprocess.run([*GIT, "commit", "-q", "-am", "second"], cwd=root, check=True, env=clean_env(), capture_output=True)
    second = head(root)
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert done.returncode == 0, done.stderr
    passed = [argument for call in calls_only(calls) if call[:2] == ["sam", "deploy"] for argument in call
              if argument.startswith("Commit=")]
    assert second != first
    assert passed == [f"Commit={second}"]


def test_no_argument_deploys_nothing(tmp_path):
    """The state is always given: with a default, a redeploy that left it out would switch a live schedule off."""
    done, calls = run_deploy(tmp_path)
    assert refused(done) and "DISABLED or ENABLED" in done.stderr
    assert calls == []


@pytest.mark.parametrize("arguments", [["enabled"], ["--stack-name", "flights-archive"], ["ENABLED", "extra"], [""]])
def test_an_unknown_argument_deploys_nothing(tmp_path, arguments):
    done, calls = run_deploy(tmp_path, *arguments)
    assert refused(done)
    assert calls == []


def test_another_account_deploys_nothing(tmp_path):
    done, calls = run_deploy(tmp_path, "DISABLED", arn="arn:aws:iam::999999999999:user/someone")
    assert refused(done)
    assert calls_only(calls) == [IDENTITY]


def test_a_samconfig_naming_another_stack_deploys_nothing(tmp_path):
    """The folder's samconfig.toml is what a sam command typed there follows: one aimed at the model's stack is
    refused before anything runs."""
    script = checkout(tmp_path / "repo", samconfig=SAMCONFIG.replace('stack_name = "flights-archive-publish"',
                                                                     'stack_name = "flights-archive-model"'))
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert refused(done) and "samconfig.toml" in done.stderr
    assert calls == []


@pytest.mark.parametrize("change", ["a changed file", "a staged file", "a new file"])
def test_changes_no_commit_holds_deploy_nothing(tmp_path, change):
    """Changed, staged or new files stop it before any AWS call (what git ignores is not checked): the commit passed to
    the stack names the deployed code only when the tree is the commit."""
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
    """A file changed after the first check (here at the identity check) stops the deploy before the build: the
    prompts wait on a person, and the commit read after them must still be the tree."""
    script = checkout(tmp_path / "repo")
    done, calls = run_deploy(tmp_path, "DISABLED", script=script,
                             on_identity=f"echo changed >> '{script.parent.parent / 'README.md'}'; ")
    assert refused(done) and "git status --porcelain" in done.stderr
    assert calls_only(calls) == CHECKS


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
        assert calls_only(calls) == [*CHECKS, BUILD, deploy("DISABLED", head(script.parent.parent))]


def test_an_ignored_file_is_not_a_change(tmp_path):
    """sam build's own folder, publish-stack/.aws-sam, is ignored by git: what git ignores does not stop a deploy."""
    script = checkout(tmp_path / "repo")
    (script.parent.parent / "ignored").mkdir()
    (script.parent.parent / "ignored" / "file").write_text("ignored\n")
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert done.returncode == 0, done.stderr
    assert calls_only(calls) == [*CHECKS, BUILD, deploy("DISABLED", head(script.parent.parent))]


def test_outside_a_git_checkout_deploys_nothing(tmp_path):
    script = checkout(tmp_path / "repo", committed=False)
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert refused(done) and "not a git checkout" in done.stderr
    assert calls == []


@pytest.mark.parametrize("bucket", [ARCHIVE_BUCKET, "None", "", "flights-archive-site-sitebucket-"],
                         ids=["the archive's", "None", "empty", "the prefix alone"])
def test_a_site_bucket_output_outside_its_prefix_deploys_nothing(tmp_path, bucket):
    """The function writes and deletes in the site bucket: only a bucket of the site's stack is taken."""
    done, calls = run_deploy(tmp_path, "DISABLED", site=bucket)
    assert refused(done) and "SiteBucketName" in done.stderr
    assert calls_only(calls) == CHECKS
    assert PING_PROMPT not in done.stderr


@pytest.mark.parametrize("bucket", [ARCHIVE_BUCKET, SITE_BUCKET, "None", "", "flights-archive-model-modelbucket-"],
                         ids=["the archive's", "the site's", "None", "empty", "the prefix alone"])
def test_a_model_bucket_output_outside_its_prefix_deploys_nothing(tmp_path, bucket):
    done, calls = run_deploy(tmp_path, "DISABLED", model=bucket)
    assert refused(done) and "ModelBucketName" in done.stderr
    assert calls_only(calls) == [IDENTITY, MODEL]
    assert PING_PROMPT not in done.stderr


@pytest.mark.parametrize("typed", ["\n", "", "https://healthchecks.io/projects/x\n", "https://hc-ping.com/\n",
                                   "https://hc-ping.com/ab c\n", "https://hc-ping.com/ab\tc\n"],
                         ids=["an empty line", "no line at all", "the project's page", "the bare address",
                              "a space inside", "a tab inside"])
def test_a_wrong_ping_address_deploys_nothing(tmp_path, typed):
    """Refused before the email address is asked for."""
    done, calls = run_deploy(tmp_path, "DISABLED", typed=typed + (f"{EMAIL}\n" if typed else ""))
    assert refused(done)
    assert calls_only(calls) == CHECKS
    assert EMAIL_PROMPT not in done.stderr
    if typed.strip():
        assert typed.strip() not in done.stdout + done.stderr


@pytest.mark.parametrize("email", ["\n", "", "owner.example.invalid\n", "owner@exam ple.invalid\n"],
                         ids=["an empty line", "no line at all", "no @", "a space inside"])
def test_a_wrong_email_address_deploys_nothing(tmp_path, email):
    done, calls = run_deploy(tmp_path, "DISABLED", typed=f"{ADDRESS}\n{email}")
    assert refused(done)
    assert calls_only(calls) == CHECKS
    if email.strip():
        assert email.strip() not in done.stdout + done.stderr


def test_neither_address_is_printed(tmp_path):
    done, calls = run_deploy(tmp_path, "DISABLED")
    assert done.returncode == 0, done.stderr
    for shown in (done.stdout, done.stderr):
        assert ADDRESS not in shown and "hc-ping.com/abc" not in shown
        assert EMAIL not in shown and "example.invalid" not in shown


def test_it_runs_from_anywhere(tmp_path):
    """From a folder outside any checkout: the script works in its own repository, wherever it is started."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    script = checkout(tmp_path / "repo")
    done, calls = run_deploy(tmp_path, "DISABLED", cwd=elsewhere, script=script)
    assert done.returncode == 0, done.stderr
    folder = (script.parent.parent / "publish-stack").resolve()
    assert [(where, call[:2]) for where, call in calls if call[0] == "sam"] == [
        (folder, ["sam", "build"]), (folder, ["sam", "deploy"])]


# At a terminal. The tests above give the addresses on a pipe, where nothing is ever echoed; at the owner's terminal
# the echo is the one place the ping address could show. These run the script with a pseudo-terminal as its standard
# input, with test_deploy_nightly's helpers.

def run_at_a_terminal(tmp_path, interrupt=False):
    """The script at a pseudo-terminal: each address typed once its prompt shows, or an interrupt sent at the first
    prompt instead."""
    script = checkout(tmp_path / "repo")
    env, log = fakes(tmp_path)
    terminal, script_end = os.openpty()
    try:
        assert echo_on(script_end)  # a new terminal echoes: without the script's stty, the address would show
        with subprocess.Popen(["sh", str(script), "DISABLED"], stdin=script_end, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env, cwd=script.parent.parent) as process:
            try:
                wait_for(process.stderr, PING_PROMPT)
                if interrupt:
                    process.send_signal(signal.SIGINT)
                else:
                    os.write(terminal, (ADDRESS + "\n").encode())
                    wait_for(process.stderr, EMAIL_PROMPT)
                    os.write(terminal, (EMAIL + "\n").encode())
                process.wait(timeout=30)
                echoed = drained(terminal)
                restored = echo_on(script_end)
            finally:
                if process.poll() is None:
                    process.kill()
        return process.returncode, echoed, restored, read_calls(log), head(script.parent.parent)
    finally:
        os.close(terminal)
        os.close(script_end)


def test_at_a_terminal_the_ping_address_is_not_echoed_and_echo_comes_back(tmp_path):
    code, echoed, restored, calls, commit = run_at_a_terminal(tmp_path)
    assert code == 0
    assert b"hc-ping.com" not in echoed
    assert EMAIL.encode() in echoed  # the email address is read with echo on
    assert restored
    assert calls_only(calls) == [*CHECKS, BUILD, deploy("DISABLED", commit)]
    # back on before sam runs: sam deploy asks for confirmation before it applies the change set
    assert (tmp_path / "echo.log").read_text().split() == ["on", "on"]


def test_an_interrupt_at_the_prompt_turns_echo_back_on_and_deploys_nothing(tmp_path):
    code, _, restored, calls, _ = run_at_a_terminal(tmp_path, interrupt=True)
    assert code != 0
    assert restored
    assert calls_only(calls) == CHECKS
