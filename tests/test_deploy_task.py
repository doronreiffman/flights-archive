"""scripts/deploy_task.sh, run against a fake `aws`, `sam` and `docker` (docs/nightly-container-plan.md, decisions 2 to
6). Each fake appends its name, the folder it ran in and its arguments, tab-separated, to a log, and keeps a small
account in a folder: the stacks and their outputs, the images by tag, the saved ping address. So the script reads back
what its own calls made. The script's PATH is one folder that holds the fakes and the few ordinary tools it needs:
whatever breaks, it cannot find the real three."""
import os
import shlex
import shutil
import signal
import subprocess
from pathlib import Path

import pytest

from test_deploy_nightly import GIT, clean_env, drained, echo_on, wait_for

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "deploy_task.sh"
SAMCONFIG = (ROOT / "model-task-stack" / "samconfig.toml").read_text()
TOOLS = ["cat", "cp", "dirname", "expr", "git", "grep", "mkdir", "rm", "sh", "stty",
         "tr"]  # the script's and the fakes'
OURS = "arn:aws:iam::137953273942:user/doron-admin"
MODEL, BASE, TASK = "flights-archive-model", "flights-archive-model-task-base", "flights-archive-model-task"
LIVE_BUCKET = "flights-archive-model-modelbucket-abc123"
TRIAL_BUCKET = "flights-archive-model-task-base-trialbucket-def456"
ARCHIVE_BUCKET = "flights-archive-archivebucket-onpwo5ns74tw"
REGISTRY = "137953273942.dkr.ecr.il-central-1.amazonaws.com"
REPOSITORY = f"{REGISTRY}/flights-archive-model-task"
BASE_OUTPUTS = {"RepositoryUri": REPOSITORY, "TrialBucketName": TRIAL_BUCKET}
DIGEST = "sha256:" + "0123456789abcdef" * 4
TOKEN = "a-made-up-token"
ADDRESS = "https://hc-ping.com/abc"
SAVED = "https://hc-ping.com/saved"
PARAMETER = "/flights-archive-model-task/healthcheck-url"
PROMPT = "healthchecks.io ping address for the model task check:"
OFFERED = "healthchecks.io ping address for the model task check (Enter keeps the current one):"
THE_TASK_ONLY = "the task's stack was not deployed; the image store's stack stands"
# What an interrupt at a sam deploy says, and a sam deploy that fails: CloudFormation may go on without either.
SEE_AWS = "may have changed: see the CloudFormation console"
STORE_IN_DOUBT = f"the task's stack was not deployed; the image store's stack {SEE_AWS}"
TASK_IN_DOUBT = f"the image store's stack stands; the task's stack {SEE_AWS}"
COLIMA = "start Colima first (colima start)"
GOES_ON = "a no leaves it as it is and this deploy goes on"
AWS_ERROR = "An error occurred"

# The calls, whole.
OURSELVES = ["--profile", "flights-sam", "--region", "il-central-1"]
IDENTITY = ["aws", "sts", "get-caller-identity", "--profile", "flights-sam", "--query", "Arn", "--output", "text"]
ENGINE = ["docker", "version", "--format", "{{.Server.Arch}}"]
TOKEN_CALL = ["aws", "ecr", "get-login-password", *OURSELVES]
LOGIN = ["docker", "login", "--username", "AWS", "--password-stdin", REGISTRY]
LOGOUT = ["docker", "logout", REGISTRY]
SAVED_ONE = ["aws", "ssm", "describe-parameters", "--parameter-filters", f"Key=Name,Option=Equals,Values={PARAMETER}",
             *OURSELVES, "--query", "Parameters[].Name", "--output", "text"]
SAVE = ["aws", "ssm", "put-parameter", "--name", PARAMETER, "--type", "SecureString", "--overwrite", "--value",
        "file:///dev/stdin", *OURSELVES]
DEPLOY_BASE = ["sam", "deploy", "--template-file", "base.yaml", "--stack-name", BASE, *OURSELVES,
               "--confirm-changeset", "--no-fail-on-empty-changeset"]


def output(stack, key):
    return ["aws", "cloudformation", "describe-stacks", "--stack-name", stack, *OURSELVES,
            "--query", f"Stacks[0].[StackStatus, Outputs[?OutputKey=='{key}'].OutputValue | [0]]",
            "--output", "text"]


def images(commit):
    return ["aws", "ecr", "list-images", "--repository-name", "flights-archive-model-task", "--filter",
            "tagStatus=TAGGED", *OURSELVES, "--query", f"imageIds[?imageTag=='{commit}'].imageDigest",
            "--output", "text"]


def made(commit):
    """The calls that build, check and push the commit's image, and read its digest back."""
    image = f"{REPOSITORY}:{commit}"
    return [["docker", "build", "-f", "model-task-stack/Dockerfile", "-t", image, "."], ["image_check.sh", image],
            TOKEN_CALL, LOGIN, ["docker", "push", image], images(commit)]


def deploy(state, bucket, digest=DIGEST):
    return ["sam", "deploy", "--template-file", "template.yaml", "--stack-name", TASK, *OURSELVES,
            "--capabilities", "CAPABILITY_IAM", "--resolve-s3", "--confirm-changeset", "--no-fail-on-empty-changeset",
            "--parameter-overrides", f"ArchiveBucketName={ARCHIVE_BUCKET}", f"ModelBucketName={bucket}",
            f"ImageUri={REPOSITORY}@{digest}", f"ScheduleState={state}"]


# The calls before the prompt at the first deploy, on the trial bucket.
FIRST_LOOK = [IDENTITY, output(BASE, "RepositoryUri"), ENGINE, output(TASK, "ModelBucketName"), SAVED_ONE]


def later_look(commit):
    """The same calls once everything stands and the commit's image is in the store, still on the trial bucket."""
    return [IDENTITY, output(BASE, "RepositoryUri"), images(commit), output(TASK, "ModelBucketName"),
            output(BASE, "TrialBucketName"), SAVED_ONE]


BASE_AGAIN = [DEPLOY_BASE, output(BASE, "RepositoryUri"), output(BASE, "TrialBucketName")]

# What each fake does when a test does not say otherwise. $account is the made-up account's folder.
AWS = """
  "aws sts get-caller-identity "*) echo "$ARN" ;;
  "aws cloudformation describe-stacks "*)
    if [ ! -d "$account/stacks/$4" ]; then
      echo "aws: [ERROR]: An error occurred (ValidationError) when calling the DescribeStacks operation: Stack with id \
$4 does not exist" >&2
      exit 254
    fi
    for argument in "$@"; do case "$argument" in "Stacks[0]"*) key=${argument#*"OutputKey=='"} ;; esac; done
    key=${key%%"'"*} status=CREATE_COMPLETE value=None
    if [ -f "$account/stacks/$4/StackStatus" ]; then status=$(cat "$account/stacks/$4/StackStatus"); fi
    if [ -f "$account/stacks/$4/$key" ]; then value=$(cat "$account/stacks/$4/$key"); fi
    printf '%s\t%s\n' "$status" "$value" ;;
  "aws ecr list-images "*)
    for argument in "$@"; do case "$argument" in "imageIds"*) tag=${argument#*"imageTag=='"} ;; esac; done
    tag=${tag%%"'"*}
    if [ -f "$account/images/$tag" ]; then cat "$account/images/$tag"; fi ;;
  "aws ecr get-login-password "*) echo "$TOKEN" ;;
  "aws ssm describe-parameters "*) if [ -f "$account/address" ]; then echo "$PARAMETER"; fi ;;
  "aws ssm put-parameter "*)
    for argument in "$@"; do case "$argument" in file://*) cat "${argument#file://}" > "$account/address" ;; esac; done
    echo '{"Version": 1, "Tier": "Standard"}' ;;
"""
BASE_DEPLOYED = ('rm -rf "$account/stacks/$BASE"; mkdir -p "$account/stacks"; '
                 'cp -R "$account/base" "$account/stacks/$BASE"')
SAM = f"""
  "sam deploy --template-file base.yaml "*) {BASE_DEPLOYED} ;;
  "sam deploy "*) ;;
"""
PUSHED = 'mkdir -p "$account/images"; echo "$DIGEST" > "$account/images/${2##*:}"'
DOCKER = f"""
  "docker version "*) echo arm64 ;;
  "docker login "*) cat > "$account/login"; echo "Login Succeeded" ;;
  "docker push "*) {PUSHED} ;;
  "docker build "* | "docker logout "*) ;;
"""
# At a terminal, the fake `sam` also notes whether the terminal echoes what is typed.
ECHOES = """if [ -t 0 ]; then
  if stty -a | tr ' ' '\\n' | grep -qx echo; then echo on; else echo off; fi >> "$account/echo.log"
fi
"""
IMAGE_CHECK = """#!/bin/sh
printf '%s\\t' image_check.sh "$(pwd -P)" "$@" >> "$CALLS"; echo >> "$CALLS"
exit "$IMAGE_CHECK_EXIT"
"""


def git(root, *step):
    return subprocess.run([*GIT, *step], cwd=root, check=True, env=clean_env(), capture_output=True, text=True).stdout


def checkout(root, samconfig=SAMCONFIG, committed=True):
    """A copy at `root` of what the script reads (itself, model-task-stack/samconfig.toml), with a stand-in for
    scripts/image_check.sh, a tracked README.md and a .gitignore that ignores ignored/; committed unless not
    `committed`, when it is no git checkout at all. Every test runs the script from such a copy: it deploys only from a
    clean tree, and this repository's is not clean while the mutation check edits a file. Returns the copied script."""
    (root / "scripts").mkdir(parents=True)
    (root / "model-task-stack").mkdir()
    script = root / "scripts" / "deploy_task.sh"
    shutil.copy(SCRIPT, script)
    (root / "scripts" / "image_check.sh").write_text(IMAGE_CHECK)
    (root / "model-task-stack" / "samconfig.toml").write_text(samconfig)
    (root / "README.md").write_text("a tracked file\n")
    (root / ".gitignore").write_text("ignored/\n")
    if committed:
        for step in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "copy"]):
            git(root, *step)
    return script


def fakes(tmp_path, commit, stacks, image, saved, instead, arn, check_exit):
    """The made-up account in tmp_path/account and the PATH's one folder in tmp_path/bin; returns the script's
    environment. `instead` maps the beginning of a call to the shell the fake runs in place of its usual answer."""
    account, bin_dir = tmp_path / "account", tmp_path / "bin"
    for name, outputs in [("base", BASE_OUTPUTS), *((f"stacks/{stack}", found) for stack, found in stacks.items())]:
        (account / name).mkdir(parents=True)
        for key, value in outputs.items():
            (account / name / key).write_text(value + "\n")
    if image:
        (account / "images").mkdir()
        (account / "images" / commit).write_text(image + "\n")
    if saved:
        (account / "address").write_text(SAVED)
    bin_dir.mkdir()
    for tool in TOOLS:
        (bin_dir / tool).symlink_to(shutil.which(tool))
    for name, extra, answers in [("aws", "", AWS), ("sam", ECHOES, SAM), ("docker", "", DOCKER)]:
        told = "".join(f'  "{start}"*) {shell} ;;\n' for start, shell in instead.items() if start.startswith(name))
        (bin_dir / name).write_text(
            "#!/bin/sh\n"
            f"printf '%s\\t' {name} \"$(pwd -P)\" \"$@\" >> \"$CALLS\"; echo >> \"$CALLS\"\n"
            f"{extra}"
            f'case "{name} $* " in\n{told}{answers.strip(chr(10))}\n'
            f'  *) echo "the fake {name} does not know this call: $*" >&2; exit 99 ;;\nesac\n')
        (bin_dir / name).chmod(0o755)
    # git looks no higher than tmp_path, so a copy left uncommitted is no checkout wherever tmp_path is
    return dict(clean_env(), PATH=str(bin_dir), GIT_CEILING_DIRECTORIES=str(tmp_path),
                CALLS=str(tmp_path / "calls.log"), account=str(account), ARN=arn, TOKEN=TOKEN, DIGEST=DIGEST,
                PARAMETER=PARAMETER, BASE=BASE, IMAGE_CHECK_EXIT=str(check_exit))


class Run:
    """What one run did: its exit code and output, the calls in their order, and the account it left."""

    def __init__(self, tmp_path, code, out, err, commit):
        self.code, self.out, self.err, self.commit = code, out, err, commit
        self.said = out + err
        self.account = tmp_path / "account"
        log = tmp_path / "calls.log"
        lines = [line.split("\t")[:-1] for line in log.read_text().splitlines()] if log.exists() else []
        self.calls = [[name, *arguments] for name, _, *arguments in lines]
        self.folders = [(name, Path(folder)) for name, folder, *_ in lines]

    def refused(self, ending="nothing deployed"):
        return self.code == 1 and self.err.rstrip().endswith("; " + ending)

    def saved_address(self):
        address = self.account / "address"
        return address.read_text() if address.exists() else None


def later(bucket=TRIAL_BUCKET):
    """Every stack stands, the task's on `bucket`."""
    return {MODEL: {"ModelBucketName": LIVE_BUCKET}, BASE: BASE_OUTPUTS, TASK: {"ModelBucketName": bucket}}


FIRST = {MODEL: {"ModelBucketName": LIVE_BUCKET}}  # before the first deploy only the live model's stack stands
DECLINED = {"StackStatus": "REVIEW_IN_PROGRESS"}  # a stack whose first change set was answered no: it holds nothing


def run_deploy(tmp_path, *words, typed=ADDRESS + "\n", stacks=FIRST, image=None, saved=False, instead={}, arn=OURS,
               check_exit=0, script=None, cwd=None):
    """The script as the owner runs it, from a committed copy's root unless told otherwise, what is typed on stdin."""
    script = script or checkout(tmp_path / "repo")
    root = script.parent.parent
    commit = git(root, "rev-parse", "HEAD").strip() if (root / ".git").exists() else None
    env = fakes(tmp_path, commit, stacks, image, saved, instead, arn, check_exit)
    done = subprocess.run(["sh", str(script), *words], env=env, input=typed, capture_output=True, text=True,
                          cwd=cwd or root, timeout=60)
    return Run(tmp_path, done.returncode, done.stdout, done.stderr, commit)


def run_later(tmp_path, *words, **given):
    """A later deploy: every stack stands, the commit's image is in the store, a saved address is kept with Enter."""
    return run_deploy(tmp_path, *words, **{"stacks": later(), "image": DIGEST, "saved": True, "typed": "\n", **given})


@pytest.mark.parametrize("state", ["DISABLED", "ENABLED"])
def test_a_first_deploy_in_its_order(tmp_path, state):
    run = run_deploy(tmp_path, state, "TRIAL")
    assert run.code == 0, run.err
    assert run.calls == [*FIRST_LOOK, *BASE_AGAIN, *made(run.commit), SAVE, deploy(state, TRIAL_BUCKET),
                         LOGOUT]
    root = (tmp_path / "repo").resolve()
    assert [folder for name, folder in run.folders if name == "sam"] == [root / "model-task-stack"] * 2
    assert run.folders[run.calls.index(made(run.commit)[0])] == ("docker", root)
    assert PROMPT in run.err
    assert GOES_ON not in run.err  # a first deploy that is declined stops
    assert f"commit {run.commit}, image {DIGEST}, bucket {TRIAL_BUCKET}" in run.out.splitlines()
    assert AWS_ERROR not in run.said  # AWS says of both new stacks that they do not exist, as it always will here


def test_an_image_already_there_is_not_built(tmp_path):
    """The next deploy of a commit needs no Docker: not to build, and not to be running."""
    run = run_later(tmp_path, "ENABLED", "TRIAL")
    assert run.code == 0, run.err
    assert run.calls == [*later_look(run.commit), *BASE_AGAIN, deploy("ENABLED", TRIAL_BUCKET)]
    assert not [call for call in run.calls if call[0] == "docker"]


@pytest.mark.parametrize("words", [[], ["ENABLED"], ["LIVE"], ["enabled", "LIVE"], ["ENABLED", "live"],
                                   ["LIVE", "ENABLED"], ["ENABLED", ""], ["ENABLED", "LIVE", "extra"],
                                   ["--stack-name", "flights-archive"]], ids=" ".join)
def test_both_words_are_always_given(tmp_path, words):
    """With a default for either, a deploy that left it out could switch a live schedule off, or send the live job back
    to the trial bucket."""
    run = run_deploy(tmp_path, *words)
    assert run.refused() and "DISABLED or ENABLED" in run.err and "TRIAL or LIVE" in run.err
    assert run.calls == []


def test_live_takes_the_live_bucket(tmp_path):
    run = run_later(tmp_path, "ENABLED", "LIVE", stacks=later(LIVE_BUCKET))
    assert run.code == 0, run.err
    assert run.calls == [IDENTITY, output(BASE, "RepositoryUri"), images(run.commit), output(MODEL, "ModelBucketName"),
                         output(TASK, "ModelBucketName"), SAVED_ONE, DEPLOY_BASE, output(BASE, "RepositoryUri"),
                         deploy("ENABLED", LIVE_BUCKET)]


@pytest.mark.parametrize("bucket", [ARCHIVE_BUCKET, TRIAL_BUCKET, "flights-archive-model-modelbucket-", None],
                         ids=["the archive", "the trial's", "the bare prefix", "no such stack"])
def test_live_refuses_any_other_bucket(tmp_path, bucket):
    stacks = later()
    stacks[MODEL] = {"ModelBucketName": bucket}
    if bucket is None:
        del stacks[MODEL]
    run = run_later(tmp_path, "ENABLED", "LIVE", stacks=stacks, typed="LIVE\n\n")
    assert run.refused() and "flights-archive-model-modelbucket-*" in run.err
    assert run.calls[-1] == output(MODEL, "ModelBucketName")


def test_trial_takes_the_trial_bucket(tmp_path):
    run = run_later(tmp_path, "DISABLED", "TRIAL")
    assert run.code == 0, run.err
    assert run.calls[-1] == deploy("DISABLED", TRIAL_BUCKET)


@pytest.mark.parametrize("wrong", [{"TrialBucketName": LIVE_BUCKET}, {"TrialBucketName": ARCHIVE_BUCKET},
                                   {"RepositoryUri": REPOSITORY.replace("137953273942", "999999999999")},
                                   {"RepositoryUri": f"{REGISTRY}/another"}],
                         ids=["the live bucket", "the archive", "another account's store", "another store"])
def test_the_base_stacks_outputs_are_checked(tmp_path, wrong):
    """What the image store's stack gives once it is deployed. It stands by then, and the refusal says so."""
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={"sam deploy --template-file base.yaml": "; ".join(
        [BASE_DEPLOYED, *(f'echo {value} > "$account/stacks/$BASE/{key}"' for key, value in wrong.items())])})
    assert run.refused(THE_TASK_ONLY) and next(iter(wrong.values())) in run.err
    assert run.calls[-1] == output(BASE, next(iter(wrong)))


CHANGES = pytest.mark.parametrize("word, now, then, meaning", [
    ("LIVE", TRIAL_BUCKET, LIVE_BUCKET, "the site will read this task's model"),
    ("TRIAL", LIVE_BUCKET, TRIAL_BUCKET, "the site will no longer read this task's model")],
    ids=["to LIVE", "to TRIAL"])


@CHANGES
def test_a_change_of_bucket_is_asked_twice(tmp_path, word, now, then, meaning):
    run = run_later(tmp_path, "ENABLED", word, stacks=later(now), typed=f"{word}\n\n")
    assert run.code == 0, run.err
    assert run.calls[-1] == deploy("ENABLED", then)
    assert f"from {now} to {then}" in run.err and meaning in run.err
    assert f"type {word} again to go on" in run.err


@CHANGES
@pytest.mark.parametrize("typed", ["\n", "", "yes\n", "another\n"], ids=["Enter", "no line at all", "yes", "the other"])
def test_a_change_of_bucket_not_confirmed_deploys_nothing(tmp_path, word, now, then, meaning, typed):
    other = "TRIAL\n" if word == "LIVE" else "LIVE\n"
    run = run_later(tmp_path, "ENABLED", word, stacks=later(now), typed=other if typed == "another\n" else typed)
    assert run.refused() and f"from {now} to {then}" in run.err
    assert run.calls[-1][:3] == ["aws", "cloudformation", "describe-stacks"]  # nothing after the question


@pytest.mark.parametrize("stacks", [FIRST, {**FIRST, TASK: DECLINED}],
                         ids=["no stack yet", "a declined first deploy"])
@pytest.mark.parametrize("typed", ["LIVE\n", "\n", "TRIAL\n", "yes\n", ""],
                         ids=["LIVE", "Enter", "the other", "yes", "no line at all"])
def test_a_first_live_deploy_is_asked_twice(tmp_path, typed, stacks):
    """No task is proven before its first deploy, and one wrong word would give it the bucket the site reads."""
    run = run_deploy(tmp_path, "DISABLED", "LIVE", stacks=stacks, typed=typed + ADDRESS + "\n" if typed else "")
    assert (f"this first deploy gives the task the live bucket, {LIVE_BUCKET}, and the site will read this task's "
            "model\ntype LIVE again to go on: ") in run.err
    assert "moves the task from" not in run.err  # there is no bucket it comes from
    look = [IDENTITY, output(BASE, "RepositoryUri"), ENGINE, output(MODEL, "ModelBucketName"),
            output(TASK, "ModelBucketName")]
    if typed == "LIVE\n":
        assert run.code == 0, run.err
        assert run.calls == [*look, SAVED_ONE, *BASE_AGAIN[:2], *made(run.commit), SAVE,
                             deploy("DISABLED", LIVE_BUCKET), LOGOUT]
    else:
        assert run.refused() and "LIVE was not typed again" in run.err
        assert run.calls == look  # nothing after the question


@pytest.mark.parametrize("word, stacks", [("LIVE", later(LIVE_BUCKET)), ("TRIAL", later(TRIAL_BUCKET)),
                                          ("TRIAL", FIRST)],
                         ids=["LIVE as deployed", "TRIAL as deployed", "a first TRIAL"])
def test_no_change_of_bucket_asks_nothing_more(tmp_path, word, stacks):
    run = run_deploy(tmp_path, "ENABLED", word, stacks=stacks)
    assert run.code == 0, run.err
    assert "again to go on" not in run.err


FAILURES = {"throttled": f'echo "{AWS_ERROR} (Throttling) when calling the DescribeStacks operation: Rate '
                         'exceeded" >&2; exit 254',
            "no network": 'echo "Could not connect to the endpoint URL" >&2; exit 255',
            "no permission": f'echo "{AWS_ERROR} (AccessDenied) when calling the DescribeStacks operation: not '
                             'authorized" >&2; exit 254'}


@pytest.mark.parametrize("failure", FAILURES)
@pytest.mark.parametrize("stack", [BASE, TASK])
def test_a_failed_read_of_the_stack_deploys_nothing(tmp_path, stack, failure):
    """Taken for "no such stack", a failed read would skip the question that keeps a live task off the trial bucket."""
    run = run_later(tmp_path, "ENABLED", "TRIAL", stacks=later(LIVE_BUCKET), typed="TRIAL\n\n",
                    instead={f"aws cloudformation describe-stacks --stack-name {stack} ": FAILURES[failure]})
    assert run.refused() and f"the stack {stack} could not be read" in run.err
    assert run.calls[-1][:5] == output(stack, "")[:5] and "sam" not in dict(run.folders)
    assert FAILURES[failure].split('"')[1] in run.err  # AWS's own words


@pytest.mark.parametrize("answer", [r"printf 'ROLLBACK_COMPLETE\tNone\n'", r"printf 'CREATE_COMPLETE\tNone\n'",
                                    "echo None", ":"],
                         ids=["a failed first deploy", "not this output", "no status", "nothing"])
@pytest.mark.parametrize("stack", [BASE, TASK])
def test_a_stack_without_its_output_deploys_nothing(tmp_path, stack, answer):
    """A first deploy that failed leaves such a stack, which AWS will not update: not one to go on from, and not no
    stack either. An answer without a status is no better."""
    run = run_later(tmp_path, "ENABLED", "TRIAL",
                    instead={f"aws cloudformation describe-stacks --stack-name {stack} ": answer})
    assert run.refused() and f"the stack {stack} is there" in run.err and "but has no output" in run.err
    assert "sam" not in dict(run.folders)


def test_docker_not_running_deploys_nothing(tmp_path):
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={
        "docker version": 'echo "Cannot connect to the Docker daemon" >&2; exit 1'})
    assert run.refused() and COLIMA in run.err
    assert run.calls == [IDENTITY, output(BASE, "RepositoryUri"), ENGINE]


@pytest.mark.parametrize("machine", ["amd64", ""], ids=["amd64", "none named"])
def test_an_engine_of_another_processor_deploys_nothing(tmp_path, machine):
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={"docker version": f"echo {machine}"})
    assert run.refused() and "arm64" in run.err and COLIMA in run.err
    assert run.calls == [IDENTITY, output(BASE, "RepositoryUri"), ENGINE]


def test_an_image_that_fails_its_check_is_not_pushed(tmp_path):
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", check_exit=1)
    assert run.refused(THE_TASK_ONLY)
    assert run.calls == [*FIRST_LOOK, *BASE_AGAIN, *made(run.commit)[:2]]


def test_a_declined_first_base_stack_deploys_nothing(tmp_path):
    """sam deploy ends with exit 0 when its question is answered no; the stack it leaves is only its name."""
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={"sam deploy --template-file base.yaml":
        'mkdir -p "$account/stacks/$BASE"; echo REVIEW_IN_PROGRESS > "$account/stacks/$BASE/StackStatus"'})
    assert run.refused() and "was declined; run this again to start over" in run.err
    assert run.calls == [*FIRST_LOOK, *BASE_AGAIN[:2]]


@pytest.mark.parametrize("asked", ["RepositoryUri", "TrialBucketName"])
def test_a_failed_read_after_the_first_deploy_says_what_stands(tmp_path, asked):
    """The image store's stack stands by then, whichever of its two outputs could not be read."""
    answer = ('if [ ! -d "$account/stacks/$BASE" ]; then echo "Stack with id $BASE does not exist" >&2; exit 254; fi; '
              f'case "$*" in *{asked}*) echo "Rate exceeded" >&2; exit 254 ;; esac; '
              f"printf 'CREATE_COMPLETE\\t{REPOSITORY}\\n'")
    run = run_deploy(tmp_path, "DISABLED", "TRIAL",
                     instead={f"aws cloudformation describe-stacks --stack-name {BASE} ": answer})
    assert run.refused(THE_TASK_ONLY) and f"the stack {BASE} could not be read" in run.err
    assert run.calls[-1] == output(BASE, asked)


def test_a_no_to_a_later_change_of_the_store_goes_on(tmp_path):
    """sam ends with exit 0 at a no, as it does with nothing to change, so the script cannot tell the two apart. The
    owner is told before the question."""
    run = run_later(tmp_path, "ENABLED", "TRIAL", instead={
        "sam deploy --template-file base.yaml": 'echo "Deploy this changeset? [y/N]: " >&2'})
    assert run.code == 0, run.err
    assert run.calls == [*later_look(run.commit), *BASE_AGAIN, deploy("ENABLED", TRIAL_BUCKET)]
    assert run.err.index(GOES_ON) < run.err.index("Ctrl-C stops it") < run.err.index("Deploy this changeset?")


@pytest.mark.parametrize("stack", [BASE, TASK])
def test_a_declined_first_deploy_does_not_block_the_next(tmp_path, stack):
    """The image store's stack, or the task's once the image was pushed: a declined one counts as not there."""
    if stack == BASE:
        run = run_deploy(tmp_path, "DISABLED", "TRIAL", stacks={**FIRST, BASE: DECLINED})
        look, image = FIRST_LOOK, [*made(run.commit), SAVE]
    else:
        run = run_later(tmp_path, "DISABLED", "TRIAL", stacks={**later(), TASK: DECLINED})
        look, image = [IDENTITY, output(BASE, "RepositoryUri"), images(run.commit), output(TASK, "ModelBucketName"),
                       SAVED_ONE], []
    assert run.code == 0, run.err
    assert [call for call in run.calls if call != LOGOUT] == [*look, *BASE_AGAIN, *image,
                                                              deploy("DISABLED", TRIAL_BUCKET)]


def changes(root):
    """What may happen to the checkout while the script waits, as shell for a fake to run."""
    return {"a changed file": f"echo changed >> {shlex.quote(str(root / 'README.md'))}",
            "a new commit": shlex.join([*GIT, "-C", str(root), "commit", "-q", "--allow-empty", "-m", "another"])}


@pytest.mark.parametrize("change", ["a changed file", "a new commit"])
def test_a_change_made_while_the_first_deploy_waits_builds_nothing(tmp_path, change):
    """The image store's deploy waits on a person too, and what is pushed keeps the commit's name for good."""
    script = checkout(tmp_path / "repo")
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script, instead={
        "sam deploy --template-file base.yaml": f"{BASE_DEPLOYED}; {changes(script.parent.parent)[change]}"})
    assert run.refused(THE_TASK_ONLY)
    assert ("git status --porcelain" if change == "a changed file" else f"no longer at commit {run.commit}") in run.err
    assert run.calls == [*FIRST_LOOK, *BASE_AGAIN]


@pytest.mark.parametrize("change", ["a changed file", "a new commit"])
def test_a_change_made_during_the_push_does_not_reach_the_task(tmp_path, change):
    """Its template is read only at the last deploy, after a build and a push that take their time."""
    script = checkout(tmp_path / "repo")
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script, instead={
        "docker push": f"{PUSHED}; {changes(script.parent.parent)[change]}"})
    assert run.refused(THE_TASK_ONLY)
    assert ("git status --porcelain" if change == "a changed file" else f"no longer at commit {run.commit}") in run.err
    assert run.calls == [*FIRST_LOOK, *BASE_AGAIN, *made(run.commit), SAVE, LOGOUT]
    assert f"commit {run.commit}, image" not in run.out  # the line for the record


@pytest.mark.parametrize("failing, ending", [
    ("aws sts get-caller-identity", "nothing deployed"), ("sam deploy --template-file base.yaml", STORE_IN_DOUBT),
    ("docker build", THE_TASK_ONLY), ("aws ecr get-login-password", THE_TASK_ONLY), ("docker login", THE_TASK_ONLY),
    ("docker push", THE_TASK_ONLY), ("aws ssm put-parameter", THE_TASK_ONLY),
    ("sam deploy --template-file template.yaml", TASK_IN_DOUBT)])
def test_a_command_that_fails_ends_it_and_says_what_stands(tmp_path, failing, ending):
    """A sam deploy can fail while its change set goes on, or leave a stack behind: no more is claimed than is known."""
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={failing: "exit 1"})
    assert run.refused(ending)
    assert [call for call in run.calls if call != LOGOUT][-1][:len(failing.split())] == failing.split()


@pytest.mark.parametrize("on_push", [False, True], ids=["before the build", "after the push"])
def test_a_store_that_cannot_be_read_ends_it(tmp_path, on_push):
    """After the push the same question reads the digest back."""
    failing = f'if [ -e "$account/login" ] || {str(not on_push).lower()}; then echo "Rate exceeded" >&2; exit 254; fi'
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", stacks=later(), instead={"aws ecr list-images": failing})
    assert run.refused(THE_TASK_ONLY if on_push else "nothing deployed") and "could not be read" in run.err
    assert [call for call in run.calls if call != LOGOUT][-1] == images(run.commit)


# The login to the image store: a token good for 12 hours, which Docker keeps in its settings until it is logged out.

def test_the_token_is_on_no_command_line_and_never_printed(tmp_path):
    run = run_deploy(tmp_path, "DISABLED", "TRIAL")
    assert run.code == 0, run.err
    assert (run.account / "login").read_text() == TOKEN
    assert not [argument for call in run.calls for argument in call if TOKEN in argument]
    assert TOKEN not in run.said


@pytest.mark.parametrize("instead", [
    {"docker push": "exit 1"}, {"docker push": "kill -TERM $PPID"}, {"docker login": "exit 1"},
    {"sam deploy --template-file template.yaml": "exit 1"}],
    ids=["a failed push", "a stop during the push", "a failed login", "a failed deploy after it"])
def test_docker_is_logged_out_after_a_failed_push(tmp_path, instead):
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead=instead)
    assert run.code == 1
    assert run.calls[-1] == LOGOUT and run.calls.count(LOGOUT) == 1


def test_nothing_interrupts_the_logout(tmp_path):
    """A second Ctrl-C while the script leaves: the logout still ends, or the login would stay in Docker's settings."""
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={
        "docker push": "exit 1",
        "docker logout": 'for key in HUP INT QUIT TERM; do kill -$key $PPID $$; done; echo done > "$account/logout"'})
    assert run.refused(THE_TASK_ONLY)
    assert (run.account / "logout").exists()
    assert "Docker may still hold the login" not in run.err


def test_a_failed_token_logs_in_nowhere(tmp_path):
    """A token call that printed something before it failed is still no token."""
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={"aws ecr get-login-password": f"echo {TOKEN}; exit 254"})
    assert run.refused(THE_TASK_ONLY)
    assert run.calls[-1] == TOKEN_CALL
    assert TOKEN not in run.said


def test_a_failed_logout_is_said(tmp_path):
    """Everything is deployed by then, so it is no failure; but the login would otherwise stay behind in silence."""
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={"docker logout": "exit 1"})
    assert run.code == 0, run.err
    assert f"docker logout {REGISTRY}" in run.err


# The image is named by the digest the store gives, so that a night runs the very bytes that were checked.

def test_the_task_names_the_image_by_its_digest(tmp_path):
    run = run_deploy(tmp_path, "DISABLED", "TRIAL")
    assert run.code == 0, run.err
    named = [argument for argument in run.calls[-2] if argument.startswith("ImageUri=")]
    assert named == [f"ImageUri={REPOSITORY}@{DIGEST}"]


@pytest.mark.parametrize("digest", ["", "None", DIGEST[:-1], DIGEST + "0", DIGEST[:-1] + "g", DIGEST.replace(":", "-")],
                         ids=["none", "None", "too short", "too long", "not hexadecimal", "no sha256:"])
def test_a_digest_that_is_none_deploys_nothing(tmp_path, digest):
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", instead={
        "docker push": f'mkdir -p "$account/images"; echo "{digest}" > "$account/images/${{2##*:}}"'})
    assert run.refused(THE_TASK_ONLY)
    assert run.calls == [*FIRST_LOOK, *BASE_AGAIN, *made(run.commit), LOGOUT]


# The ping address: a parameter of its own, encrypted, written only when one was typed.

def test_the_parameter_is_written_only_when_typed(tmp_path):
    run = run_later(tmp_path, "ENABLED", "TRIAL", typed=ADDRESS + "\n")
    assert run.code == 0, run.err
    assert run.calls == [*later_look(run.commit), *BASE_AGAIN, SAVE, deploy("ENABLED", TRIAL_BUCKET)]
    assert run.saved_address() == ADDRESS  # over the one kept, to the last character
    assert OFFERED in run.err and "keeping" not in run.err


@pytest.mark.parametrize("typed", ["\n", "  \n"], ids=["an empty line", "only spaces"])
def test_enter_keeps_the_address(tmp_path, typed):
    run = run_later(tmp_path, "ENABLED", "TRIAL", typed=typed)
    assert run.code == 0, run.err
    assert SAVE not in run.calls and run.saved_address() == SAVED
    assert OFFERED in run.err and "keeping the current ping address" in run.err


@pytest.mark.parametrize("answer", [":", "echo None", f"echo {PARAMETER}-old",
                                    f'echo {PARAMETER}; echo "{AWS_ERROR} (Throttling): Rate exceeded" >&2; exit 254'],
                         ids=["none", "None", "another parameter", "a call that fails"])
@pytest.mark.parametrize("typed", ["\n", ADDRESS + "\n"], ids=["Enter", "an address"])
def test_enter_with_nothing_to_keep_deploys_nothing(tmp_path, answer, typed):
    """And an address typed there goes on: the question about the saved one never ends the script."""
    run = run_later(tmp_path, "ENABLED", "TRIAL", typed=typed, instead={"aws ssm describe-parameters": answer})
    assert PROMPT in run.err and "Enter keeps" not in run.err
    if typed == "\n":
        assert run.refused() and "no ping address typed" in run.err
        assert run.calls == later_look(run.commit)
    else:
        assert run.code == 0, run.err
        assert run.saved_address() == ADDRESS


@pytest.mark.parametrize("typed", ["", "  "], ids=["no line at all", "spaces without a newline"])
def test_the_end_of_input_is_not_enter(tmp_path, typed):
    """Input that ends before a line is entered, as at Ctrl-D, keeps nothing even when there is an address to keep."""
    run = run_later(tmp_path, "ENABLED", "TRIAL", typed=typed)
    assert run.refused() and OFFERED in run.err and "keeping" not in run.err
    assert run.calls == later_look(run.commit)


@pytest.mark.parametrize("saved", [False, True], ids=["none to keep", "one to keep"])
@pytest.mark.parametrize("typed", ["https://healthchecks.io/projects/x\n", "https://hc-ping.com/\n"],
                         ids=["the project's page", "the bare address"])
def test_a_wrong_address_deploys_nothing(tmp_path, typed, saved):
    run = run_later(tmp_path, "ENABLED", "TRIAL", typed=typed, saved=saved)
    assert run.refused()
    assert run.calls == later_look(run.commit)
    assert typed.strip() not in run.said


@pytest.mark.parametrize("typed", [ADDRESS + "\n", ADDRESS], ids=["a line", "a last line without a newline"])
def test_the_address_is_never_printed(tmp_path, typed):
    """Nor is it on a command line, where any program on the Mac could read it: aws gets it on its standard input."""
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", typed=typed)
    assert run.code == 0, run.err
    assert run.saved_address() == ADDRESS
    assert "hc-ping.com/abc" not in run.said
    assert not [argument for call in run.calls for argument in call if "hc-ping.com" in argument]


# What deploy_nightly.sh's tests hold of the account, the samconfig and the tree, by the same names.

def test_another_account_deploys_nothing(tmp_path):
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", arn="arn:aws:iam::999999999999:user/someone")
    assert run.refused()
    assert run.calls == [IDENTITY]


def test_a_samconfig_naming_another_stack_deploys_nothing(tmp_path):
    """The folder's samconfig.toml is what a sam command typed there follows."""
    script = checkout(tmp_path / "repo", samconfig=SAMCONFIG.replace(f'stack_name = "{TASK}"',
                                                                     f'stack_name = "{MODEL}"'))
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script)
    assert run.refused() and "samconfig.toml" in run.err
    assert run.calls == []


@pytest.mark.parametrize("change", ["a changed file", "a staged file", "a new file"])
def test_changes_no_commit_holds_deploy_nothing(tmp_path, change):
    script = checkout(tmp_path / "repo")
    root = script.parent.parent
    if change == "a changed file":
        (root / "README.md").write_text("changed\n")
    else:
        (root / "new.txt").write_text("new\n")
        if change == "a staged file":
            git(root, "add", "new.txt")
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script)
    assert run.refused() and "git status --porcelain" in run.err
    assert run.calls == []


def test_a_change_made_after_the_first_check_deploys_nothing(tmp_path):
    script = checkout(tmp_path / "repo")
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script, instead={
        "aws sts": f"echo changed >> '{script.parent.parent / 'README.md'}'; echo \"$ARN\""})
    assert run.refused() and "git status --porcelain" in run.err
    assert run.calls == FIRST_LOOK


def test_a_new_file_counts_whatever_git_is_set_to_show(tmp_path):
    """git status hides new files when status.showUntrackedFiles is no: the check counts them all the same."""
    script = checkout(tmp_path / "repo")
    root = script.parent.parent
    git(root, "config", "status.showUntrackedFiles", "no")
    (root / "new.txt").write_text("new\n")
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script)
    assert run.refused()
    assert run.calls == []


@pytest.mark.parametrize("dirty", ["the script's", "the starting folder's"])
def test_the_tree_checked_is_the_scripts_own(tmp_path, dirty):
    """Started from inside another checkout, the script checks its own: its own changes stop it, the other's do not."""
    script = checkout(tmp_path / "repo")
    other = checkout(tmp_path / "other").parent.parent
    ((script.parent.parent if dirty == "the script's" else other) / "README.md").write_text("changed\n")
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script, cwd=other)
    if dirty == "the script's":
        assert run.refused()
        assert run.calls == []
    else:
        assert run.code == 0, run.err


def test_an_ignored_file_is_not_a_change(tmp_path):
    script = checkout(tmp_path / "repo")
    (script.parent.parent / "ignored").mkdir()
    (script.parent.parent / "ignored" / "file").write_text("ignored\n")
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script)
    assert run.code == 0, run.err


def test_outside_a_git_checkout_deploys_nothing(tmp_path):
    script = checkout(tmp_path / "repo", committed=False)
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", script=script)
    assert run.refused() and "not a git checkout" in run.err
    assert run.calls == []


def test_it_runs_from_anywhere(tmp_path):
    """From a folder outside any checkout: the script works in its own repository, wherever it is started."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    run = run_deploy(tmp_path, "DISABLED", "TRIAL", cwd=elsewhere)
    assert run.code == 0, run.err
    root = (tmp_path / "repo").resolve()
    assert {folder for name, folder in run.folders if name == "sam"} == {root / "model-task-stack"}
    assert run.folders[run.calls.index(made(run.commit)[0])] == ("docker", root)


# At a terminal. The tests above give what is typed on a pipe, where nothing is ever echoed; these run the script with
# a pseudo-terminal as its standard input.

def run_at_a_terminal(tmp_path, meanwhile=None, interrupt=None, at=None, prompt=PROMPT, typed=ADDRESS + "\n", **given):
    """The script at a pseudo-terminal: `typed` is sent once `prompt` shows; `meanwhile` is called with the copy's root
    before that, while the prompt waits. The signal `interrupt` is sent after it, once `at` shows if that is given: to
    the script and to whatever it runs, as a key at a terminal does. Returns the run, what the terminal echoed, and
    whether it echoes again at the end."""
    script = checkout(tmp_path / "repo")
    root = script.parent.parent
    commit = git(root, "rev-parse", "HEAD").strip()
    env = fakes(tmp_path, commit, **{"stacks": FIRST, "image": None, "saved": False, "instead": {}, "arn": OURS,
                                     "check_exit": 0, **given})
    terminal, script_end = os.openpty()
    try:
        assert echo_on(script_end)  # a new terminal echoes: without the script's stty, the address would show
        with subprocess.Popen(["sh", str(script), "DISABLED", "TRIAL"], stdin=script_end, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env, cwd=root, process_group=0) as process:
            try:
                before = wait_for(process.stderr, prompt)
                if meanwhile:
                    meanwhile(root)
                os.write(terminal, typed.encode())
                if interrupt:
                    before += wait_for(process.stderr, at) if at else b""
                    os.killpg(process.pid, interrupt)
                process.wait(timeout=30)
                echoed = drained(terminal)
                restored = echo_on(script_end)
                out, err = process.stdout.read(), before + process.stderr.read()
            finally:
                if process.poll() is None:
                    process.kill()
        return Run(tmp_path, process.returncode, out.decode(), err.decode(), commit), echoed, restored
    finally:
        os.close(terminal)
        os.close(script_end)


def test_at_a_terminal_the_address_is_not_echoed_and_echo_comes_back(tmp_path):
    run, echoed, restored = run_at_a_terminal(tmp_path)
    assert run.code == 0, run.err
    assert b"hc-ping.com" not in echoed
    assert restored
    assert run.saved_address() == ADDRESS
    # back on before sam runs: each sam deploy asks for confirmation before it applies its change set
    assert (run.account / "echo.log").read_text().split() == ["on", "on"]


KEYS = pytest.mark.parametrize("key", [signal.SIGINT, signal.SIGQUIT], ids=["Ctrl-C", "Ctrl-backslash"])
# A command that asks and waits, and that ends as sam and docker do when Ctrl-C reaches them too.
WAITS = "trap 'exit 1' INT QUIT; echo 'waiting here' >&2; read -r answer"


@KEYS
def test_an_interrupt_at_the_prompt_turns_echo_back_on_and_deploys_nothing(tmp_path, key):
    run, _, restored = run_at_a_terminal(tmp_path, typed="", interrupt=key)
    assert run.refused() and "interrupted; " in run.err
    assert restored
    assert run.calls == FIRST_LOOK


@KEYS
def test_an_interrupt_during_the_push_says_what_stands(tmp_path, key):
    run, _, restored = run_at_a_terminal(tmp_path, interrupt=key, at="waiting here", instead={"docker push": WAITS})
    assert run.refused(THE_TASK_ONLY) and "interrupted; " in run.err
    assert restored
    assert run.calls == [*FIRST_LOOK, *BASE_AGAIN, *made(run.commit)[:-1], LOGOUT]


@pytest.mark.parametrize("template, ending", [("base.yaml", STORE_IN_DOUBT), ("template.yaml", TASK_IN_DOUBT)])
def test_an_interrupt_at_a_change_set_claims_no_more_than_is_known(tmp_path, template, ending):
    """After a yes, CloudFormation goes on with a change set whatever becomes of the script."""
    run, _, restored = run_at_a_terminal(tmp_path, interrupt=signal.SIGINT, at="waiting here",
                                         instead={f"sam deploy --template-file {template}": WAITS})
    assert run.code == 1 and run.err.rstrip().splitlines()[-1] == f"interrupted; {ending}"
    assert "nothing deployed" not in run.err and "failed" not in run.err
    assert restored
    ran = [call for call in run.calls if call != LOGOUT]
    assert ran[-1][:4] == ["sam", "deploy", "--template-file", template]
    assert (run.calls[-1] == LOGOUT) == (template == "template.yaml")


def test_a_change_made_while_the_prompt_waits_deploys_nothing(tmp_path):
    run, _, restored = run_at_a_terminal(tmp_path, meanwhile=lambda root: (root / "README.md").write_text("changed\n"))
    assert run.refused() and "git status --porcelain" in run.err
    assert restored
    assert run.calls == FIRST_LOOK


def test_a_commit_made_while_the_prompt_waits_deploys_nothing(tmp_path):
    """It leaves the tree clean, but the image would be another commit's than the one looked for in the store."""
    run, _, restored = run_at_a_terminal(
        tmp_path, meanwhile=lambda root: git(root, "commit", "-q", "--allow-empty", "-m", "another"))
    assert run.refused() and "commit" in run.err
    assert restored
    assert run.calls == FIRST_LOOK


def test_at_a_terminal_enter_keeps_the_address_and_echo_comes_back(tmp_path):
    run, _, restored = run_at_a_terminal(tmp_path, prompt=OFFERED, typed="\n", saved=True)
    assert run.code == 0, run.err
    assert restored
    assert run.saved_address() == SAVED
    assert (run.account / "echo.log").read_text().split() == ["on", "on"]


def test_at_a_terminal_ctrl_d_is_not_enter(tmp_path):
    run, _, restored = run_at_a_terminal(tmp_path, prompt=OFFERED, typed="\x04", saved=True)
    assert run.refused()
    assert restored
    assert run.calls == FIRST_LOOK
