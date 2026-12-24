"""scripts/deploy_publish.sh, run against a fake `aws` and a fake `sam` that record their calls instead of touching
AWS (docs/nightly-site.md, "Deploy and prove"). Each fake appends its name, the folder it ran in and its arguments,
tab-separated, to a log. The fake `aws` answers the identity check, each stack's output by the stack's name, and
which secret parameters the script's own stack has. Each test runs the script from a copy that holds made-up files under
the names of the forecast model's recipe, with no start unless told otherwise."""
import os
import shlex
import shutil
import signal
import stat
import subprocess
from pathlib import Path

import pytest

from test_deploy_nightly import (AWS_ERROR, GIT, NO_STACK, NOTHING_TO_KEEP, clean_env, drained, echo_on, offered,
                                 parameter, stack_with, wait_for)
from test_forecast_recipe import HELD
from timeline.recipe import LIVE, TAG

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
RECIPE = "src/timeline/recipe.py"
FREE = ("src/timeline/views.py", "src/publisher/open_meteo.py")  # outside the recipe: a page's words, the weather fetch
NO_START = "START: datetime | None = None"
A_START = "START: datetime | None = datetime(2027, 1, 31, 22)"  # made up


def output(stack, key):
    return ["aws", "cloudformation", "describe-stacks", "--stack-name", stack, "--profile", "flights-sam",
            "--region", "il-central-1", "--query", f"Stacks[0].Outputs[?OutputKey=='{key}'].OutputValue",
            "--output", "text"]


MODEL = output("flights-archive-model", "ModelBucketName")
SITE = output("flights-archive-site", "SiteBucketName")
BUCKETS_READ = [IDENTITY, MODEL, SITE]
CHECKS = [*BUCKETS_READ, parameter("flights-archive-publish", "HealthcheckUrl"),
          parameter("flights-archive-publish", "AlertEmail")]


def deploy(state, commit, kept=()):
    """The whole `sam deploy` call; a parameter in `kept` is left out of it, not passed empty."""
    overrides = [f"ModelBucketName={MODEL_BUCKET}", f"SiteBucketName={SITE_BUCKET}", f"HealthcheckUrl={ADDRESS}",
                 f"AlertEmail={EMAIL}", f"Commit={commit}", f"ScheduleState={state}"]
    return ["sam", "deploy", "--template-file", ".aws-sam/build/template.yaml", "--stack-name",
            "flights-archive-publish", "--profile", "flights-sam", "--region", "il-central-1", "--capabilities",
            "CAPABILITY_IAM", "--resolve-s3", "--confirm-changeset", "--parameter-overrides",
            *[override for override in overrides if override.split("=")[0] not in kept]]


def git(root, *step):
    subprocess.run([*GIT, *step], cwd=root, check=True, env=clean_env(), capture_output=True)


def checkout(root, samconfig=SAMCONFIG, committed=True, start=NO_START, tagged=False):
    """A copy at `root` of what the script reads (itself, publish-stack/samconfig.toml) with a made-up file for each of
    the recipe's nine and for two outside it, a tracked README.md and a .gitignore that ignores ignored/. `start` is
    the recipe's START line. Committed unless not `committed`, when it is no git checkout at all, and then, if `tagged`,
    given the recipe's tag (annotated, as record-v1 is). The script deploys only from a clean tree, and this
    repository's own tree is not clean while the mutation check edits a file, so every test runs the script from a
    copy. Returns the copied script."""
    (root / "scripts").mkdir(parents=True)
    (root / "publish-stack").mkdir()
    script = root / "scripts" / "deploy_publish.sh"
    shutil.copy(SCRIPT, script)
    (root / "publish-stack" / "samconfig.toml").write_text(samconfig)
    for name in (*HELD, *FREE):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(f"# made up: {name}\n" + (f"{start}\n" if name == RECIPE else ""))
    (root / "README.md").write_text("a tracked file\n")
    (root / ".gitignore").write_text("ignored/\n")
    if committed:
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "copy"]):
            git(root, *step)
        if tagged:
            git(root, "tag", "-a", TAG, "-m", "the recipe")
    return script


def commit_change(root, name):
    """A line added to `name` in the copy at `root`, committed: the tree stays clean."""
    with open(root / name, "a") as file:
        file.write("# a change after the tag\n")
    git(root, "commit", "-q", "-am", f"change {name}")


def head(root):
    return subprocess.run([*GIT, "rev-parse", "HEAD"], cwd=root, check=True, env=clean_env(), capture_output=True,
                          text=True).stdout.strip()


def fakes(tmp_path, arn=OURS, model=MODEL_BUCKET, site=SITE_BUCKET, on_identity="", deployed=NO_STACK):
    """A fake `aws` and `sam` in tmp_path/bin; returns the environment that puts them first and the log's path. The
    fake `aws` answers describe-stacks by the value after --stack-name: a bucket name for the model's and the site's
    stacks, `deployed` for any other, the script's own. At a terminal, the fake `sam` also notes in tmp_path/echo.log
    whether the terminal echoes what is typed."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    echo_log = tmp_path / "echo.log"
    aws = (f'case "$1" in\n'
           f'  sts) {on_identity}echo "{arn}";;\n'
           '  cloudformation)\n'
           '    stack=; query=; previous=\n'
           '    for argument in "$@"; do\n'
           '      case "$previous" in --stack-name) stack=$argument;; --query) query=$argument;; esac\n'
           '      previous=$argument\n'
           '    done\n'
           f'    case "$stack" in\n'
           f'      flights-archive-model) echo "{model}";;\n'
           f'      flights-archive-site) echo "{site}";;\n'
           f'      *) {deployed};;\n'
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
               script=None, on_identity="", deployed=NO_STACK):
    """The script as the owner runs it, from a committed copy's root unless told otherwise, both addresses on stdin.
    `on_identity` is shell the fake `aws` runs at the identity check, before the prompts; `deployed` is what it says of
    the stack's own parameters: by default there is no stack yet."""
    script = script or checkout(tmp_path / "repo")
    env, log = fakes(tmp_path, arn, model, site, on_identity, deployed)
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


# The recipe's guard (docs/forecast-model.md, "The freeze"): once the recipe has a start, its nine files must be as the
# tag holds them, before any AWS call and again before the commit is read; a tag that cannot be read stops it too. The
# script's own reason is asserted: git's "fatal: bad revision 'refs/tags/forecast-v1'" names the tag as well.
RECIPE_REASON = f"differs from tag {TAG}, or the tag cannot be read here"


def refused_for_the_recipe(done):
    return refused(done) and RECIPE_REASON in done.stderr and '"The freeze"' in done.stderr


@pytest.mark.parametrize("tagged", [False, True], ids=["no tag", "a tag the files differ from"])
def test_without_a_start_the_recipe_is_not_checked(tmp_path, tagged):
    script = checkout(tmp_path / "repo", tagged=tagged)
    root = script.parent.parent
    commit_change(root, "src/timeline/pooled.py")
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert done.returncode == 0, done.stderr
    assert calls_only(calls) == [*CHECKS, BUILD, deploy("DISABLED", head(root))]


@pytest.mark.parametrize("name", HELD)
def test_a_recipe_file_that_differs_from_the_tag_deploys_nothing(tmp_path, name):
    """A change committed after the tag: the tree is clean, so only the recipe's guard stops it, before any AWS call."""
    script = checkout(tmp_path / "repo", start=A_START, tagged=True)
    commit_change(script.parent.parent, name)
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert refused_for_the_recipe(done)
    assert calls == []


@pytest.mark.parametrize("name", FREE)
def test_a_change_outside_the_recipe_deploys(tmp_path, name):
    """With a start and the nine files as tagged it deploys, whatever else changed since the tag."""
    script = checkout(tmp_path / "repo", start=A_START, tagged=True)
    root = script.parent.parent
    commit_change(root, name)
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert done.returncode == 0, done.stderr
    assert calls_only(calls) == [*CHECKS, BUILD, deploy("DISABLED", head(root))]


def test_with_a_start_and_no_tag_nothing_deploys(tmp_path):
    """A clone without tags cannot show the files are the tag's: refused, naming the tag."""
    done, calls = run_deploy(tmp_path, "DISABLED", script=checkout(tmp_path / "repo", start=A_START))
    assert refused_for_the_recipe(done)
    assert calls == []


def test_a_branch_named_like_the_tag_is_not_the_tag(tmp_path):
    """Only refs/tags/ is read: a branch of the tag's name at HEAD would always match."""
    script = checkout(tmp_path / "repo", start=A_START)
    git(script.parent.parent, "branch", TAG)
    done, calls = run_deploy(tmp_path, "DISABLED", script=script)
    assert refused_for_the_recipe(done)
    assert calls == []


@pytest.mark.parametrize("line", ["START = None", f"{NO_START}  # not yet", f"    {NO_START}", f"# {NO_START}", ""],
                         ids=["no annotation", "a comment after it", "indented", "commented out", "no line at all"])
def test_any_other_start_line_is_checked(tmp_path, line):
    """Only the exact line says there is no start: read in any other form, the recipe is held to the tag, which is not
    there."""
    done, calls = run_deploy(tmp_path, "DISABLED", script=checkout(tmp_path / "repo", start=line))
    assert refused_for_the_recipe(done)
    assert calls == []


def test_a_recipe_file_changed_while_the_prompts_wait_deploys_nothing(tmp_path):
    """A change committed at the identity check leaves the tree clean, so the clean-tree check passes again: the
    recipe's guard, run again before the commit is read, stops it before any sam call."""
    script = checkout(tmp_path / "repo", start=A_START, tagged=True)
    root = script.parent.parent
    before = head(root)
    commit = shlex.join([*GIT, "-C", str(root), "commit", "-q", "-am", "a change while the prompts wait"])
    done, calls = run_deploy(tmp_path, "DISABLED", script=script,
                             on_identity=f"echo '# changed' >> '{root / 'src/timeline/trial.py'}'; {commit} >&2; ")
    assert refused_for_the_recipe(done)
    assert calls_only(calls) == CHECKS
    assert head(root) != before  # the change was committed


def test_a_start_set_while_the_prompts_wait_is_read(tmp_path):
    """The second check reads the START line again: a start committed after the first one, with no tag, is refused."""
    script = checkout(tmp_path / "repo")
    root = script.parent.parent
    before = head(root)
    commit = shlex.join([*GIT, "-C", str(root), "commit", "-q", "-am", "a start while the prompts wait"])
    done, calls = run_deploy(tmp_path, "DISABLED", script=script,
                             on_identity=f"echo '{A_START}' > '{root / RECIPE}'; {commit} >&2; ")
    assert refused_for_the_recipe(done)
    assert calls_only(calls) == CHECKS
    assert head(root) != before  # the start was committed


def test_the_scripts_list_is_the_tests_list():
    """The files the script compares with the tag are the ones tests/test_forecast_recipe.py holds."""
    listed = SCRIPT.read_text().split(" -- \\\n")[1].split("; then")[0]
    assert listed.replace("\\\n", " ").split() == list(HELD)


def test_the_recipes_own_line_says_whether_it_has_a_start():
    """The script goes by the text of src/timeline/recipe.py: its exact line stands there while there is no start, and
    is gone once there is one."""
    assert (NO_START in (ROOT / RECIPE).read_text().splitlines()) == (LIVE.start is None)


@pytest.mark.parametrize("bucket", [ARCHIVE_BUCKET, "None", "", "flights-archive-site-sitebucket-"],
                         ids=["the archive's", "None", "empty", "the prefix alone"])
def test_a_site_bucket_output_outside_its_prefix_deploys_nothing(tmp_path, bucket):
    """The function writes and deletes in the site bucket: only a bucket of the site's stack is taken."""
    done, calls = run_deploy(tmp_path, "DISABLED", site=bucket)
    assert refused(done) and "SiteBucketName" in done.stderr
    assert calls_only(calls) == BUCKETS_READ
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


# Enter at a prompt keeps the address the deployed stack has: the parameter is left out of the deploy, and sam then has
# CloudFormation use the stack's previous value. An address the stack does not have cannot be kept.

KEEPING = {"HealthcheckUrl": "keeping the current ping address", "AlertEmail": "keeping the current email address"}


@pytest.mark.parametrize("typed, kept", [
    ("\n\n", ["HealthcheckUrl", "AlertEmail"]), ("  \n \n", ["HealthcheckUrl", "AlertEmail"]),
    (f"\n{EMAIL}\n", ["HealthcheckUrl"]), (f"{ADDRESS}\n\n", ["AlertEmail"])],
    ids=["both", "both, only spaces typed", "the ping address", "the email address"])
def test_enter_keeps_an_address_the_stack_has(tmp_path, typed, kept):
    done, calls = run_deploy(tmp_path, "ENABLED", typed=typed, deployed=stack_with("HealthcheckUrl", "AlertEmail"))
    assert done.returncode == 0, done.stderr
    assert calls_only(calls) == [*CHECKS, BUILD, deploy("ENABLED", head(tmp_path / "repo"), kept)]
    assert offered(PING_PROMPT) in done.stderr and offered(EMAIL_PROMPT) in done.stderr
    assert [key for key, line in KEEPING.items() if line in done.stderr] == kept
    assert not [argument for _, call in calls for argument in call if "ParameterValue" in argument]


@pytest.mark.parametrize("typed", [TYPED, TYPED.rstrip("\n")], ids=["two lines", "a last line without a newline"])
@pytest.mark.parametrize("deployed", [stack_with("HealthcheckUrl", "AlertEmail"), NO_STACK],
                         ids=["both to keep", "no stack yet"])
def test_typed_addresses_are_the_ones_deployed(tmp_path, typed, deployed):
    done, calls = run_deploy(tmp_path, "ENABLED", typed=typed, deployed=deployed)
    assert done.returncode == 0, done.stderr
    assert calls_only(calls) == [*CHECKS, BUILD, deploy("ENABLED", head(tmp_path / "repo"))]
    assert "keeping" not in done.stderr
    assert "hc-ping.com/abc" not in done.stdout + done.stderr and EMAIL not in done.stdout + done.stderr


@pytest.mark.parametrize("wrong, typed", [("https://hc-ping.com/", "https://hc-ping.com/\n\n"),
                                          ("owner.example.invalid", "\nowner.example.invalid\n")],
                         ids=["the ping address", "the email address"])
def test_a_wrong_address_is_refused_with_one_to_keep_too(tmp_path, wrong, typed):
    done, calls = run_deploy(tmp_path, "DISABLED", typed=typed, deployed=stack_with("HealthcheckUrl", "AlertEmail"))
    assert refused(done)
    assert calls_only(calls) == CHECKS
    assert wrong not in done.stdout + done.stderr


@NOTHING_TO_KEEP
@pytest.mark.parametrize("typed", ["\n", f"{ADDRESS}\n\n"], ids=["the ping address", "the email address"])
def test_enter_with_nothing_to_keep_deploys_nothing(tmp_path, typed, deployed):
    done, calls = run_deploy(tmp_path, "DISABLED", typed=typed, deployed=deployed)
    assert refused(done)
    assert calls_only(calls) == CHECKS
    assert PING_PROMPT in done.stderr and "Enter keeps" not in done.stderr
    assert (EMAIL_PROMPT in done.stderr) == (typed != "\n")
    assert f"no {'ping' if typed == '\n' else 'email'} address typed" in done.stderr


@NOTHING_TO_KEEP
def test_typed_addresses_deploy_when_there_is_nothing_to_keep(tmp_path, deployed):
    """The questions about the stack never end the script, and aws's error for a stack not there yet is not shown."""
    done, calls = run_deploy(tmp_path, "DISABLED", deployed=deployed)
    assert done.returncode == 0, done.stderr
    assert calls_only(calls) == [*CHECKS, BUILD, deploy("DISABLED", head(tmp_path / "repo"))]
    assert AWS_ERROR not in done.stdout + done.stderr


@pytest.mark.parametrize("has, typed, prompts", [
    ("HealthcheckUrl", "\n\n", [offered(PING_PROMPT), EMAIL_PROMPT]),
    ("AlertEmail", f"{ADDRESS}\n\n", [PING_PROMPT, offered(EMAIL_PROMPT)])])
def test_each_address_is_kept_on_its_own_account(tmp_path, has, typed, prompts):
    """A stack that has one of the two parameters offers Enter at that prompt only."""
    done, calls = run_deploy(tmp_path, "DISABLED", typed=typed, deployed=stack_with(has))
    assert all(prompt in done.stderr for prompt in prompts)
    if has == "HealthcheckUrl":
        assert refused(done)
        assert calls_only(calls) == CHECKS
    else:
        assert done.returncode == 0, done.stderr
        assert calls_only(calls) == [*CHECKS, BUILD, deploy("DISABLED", head(tmp_path / "repo"), [has])]


@pytest.mark.parametrize("typed", ["", "  ", "\n", "\n  "],
                         ids=["at the ping address", "at the ping address, after spaces", "at the email address",
                              "at the email address, after spaces"])
def test_the_end_of_input_is_not_enter(tmp_path, typed):
    """Input that ends before a line is entered, as at Ctrl-D, keeps nothing even when there is an address to keep."""
    done, calls = run_deploy(tmp_path, "DISABLED", typed=typed, deployed=stack_with("HealthcheckUrl", "AlertEmail"))
    assert refused(done)
    assert calls_only(calls) == CHECKS
    assert (offered(EMAIL_PROMPT) in done.stderr) == ("\n" in typed)
    assert KEEPING["AlertEmail"] not in done.stderr


def test_a_ping_address_without_a_newline_is_taken(tmp_path):
    """Input that ends right after the ping address: that address counts, and the email address is the one missing."""
    done, calls = run_deploy(tmp_path, "DISABLED", typed=ADDRESS)
    assert refused(done) and "the email address is not of the form" in done.stderr
    assert calls_only(calls) == CHECKS


# At a terminal. The tests above give the addresses on a pipe, where nothing is ever echoed; at the owner's terminal
# the echo is the one place the ping address could show. These run the script with a pseudo-terminal as its standard
# input, with test_deploy_nightly's helpers.

def run_at_a_terminal(tmp_path, interrupt=False, typed=(ADDRESS + "\n", EMAIL + "\n"), to_keep=False):
    """The script at a pseudo-terminal: each of `typed` sent once its prompt shows, or an interrupt sent at the first
    prompt instead. With `to_keep`, the deployed stack has both addresses and the prompts offer Enter."""
    prompts = [offered(prompt) if to_keep else prompt for prompt in (PING_PROMPT, EMAIL_PROMPT)]
    deployed = stack_with("HealthcheckUrl", "AlertEmail") if to_keep else NO_STACK
    script = checkout(tmp_path / "repo")
    env, log = fakes(tmp_path, deployed=deployed)
    terminal, script_end = os.openpty()
    try:
        assert echo_on(script_end)  # a new terminal echoes: without the script's stty, the address would show
        with subprocess.Popen(["sh", str(script), "DISABLED"], stdin=script_end, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env, cwd=script.parent.parent) as process:
            try:
                if interrupt:
                    wait_for(process.stderr, prompts[0])
                    process.send_signal(signal.SIGINT)
                else:
                    for prompt, keys in zip(prompts, typed):
                        wait_for(process.stderr, prompt)
                        os.write(terminal, keys.encode())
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


def test_at_a_terminal_enter_keeps_both_addresses_and_echo_comes_back(tmp_path):
    code, _, restored, calls, commit = run_at_a_terminal(tmp_path, typed=("\n", "\n"), to_keep=True)
    assert code == 0
    assert restored
    assert calls_only(calls) == [*CHECKS, BUILD, deploy("DISABLED", commit, ["HealthcheckUrl", "AlertEmail"])]
    assert (tmp_path / "echo.log").read_text().split() == ["on", "on"]


@pytest.mark.parametrize("typed", [("\x04",), ("\n", "\x04")], ids=["the ping address", "the email address"])
def test_at_a_terminal_ctrl_d_is_not_enter(tmp_path, typed):
    code, _, restored, calls, _ = run_at_a_terminal(tmp_path, typed=typed, to_keep=True)
    assert code == 1
    assert restored
    assert calls_only(calls) == CHECKS
