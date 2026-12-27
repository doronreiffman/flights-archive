"""scripts/run_task.sh, run against a fake `aws` that records its calls (docs/nightly-container.md, section 6).

The fake holds AWS's replies as AWS documents them and answers a call with what its own --query finds in them, printed
as the real one's --output text prints it, so that what the script asks for, and not only what it does with an answer,
decides the result. Its calls and the script's own lines land in one file, in the order they happened.

No test can reach the real `aws`, whatever breaks: the script's PATH holds the fake and nothing else, and its
environment holds no AWS settings, keys or home folder of this machine's.
"""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_deploy_nightly import IDENTITY, OURS
from test_model_task_stack import STACK, read

SCRIPT = Path(__file__).parent.parent / "scripts" / "run_task.sh"
NAME = "flights-archive-model-task"
BUCKET = "flights-archive-model-task-base-trialbucket-abc123"
OUTPUTS = {"ClusterName": f"{NAME}-Cluster-AbC", "SubnetIds": "subnet-a,subnet-b", "SecurityGroupId": "sg-1",
           "TaskDefinitionArn": f"arn:aws:ecs:il-central-1:137953273942:task-definition/{NAME}:7",
           "LogGroupName": f"/{NAME}/nightly", "ModelBucketName": BUCKET}
TASK_ID = "0123456789abcdef0123456789abcdef"
TASK = f"arn:aws:ecs:il-central-1:137953273942:task/{OUTPUTS['ClusterName']}/{TASK_ID}"
ENDED = {"taskArn": TASK, "lastStatus": "STOPPED", "createdAt": "2026-12-28T10:00:00+02:00",
         "pullStartedAt": "2026-12-28T10:00:11+02:00", "pullStoppedAt": "2026-12-28T10:00:19+02:00",
         "startedAt": "2026-12-28T10:00:21+02:00", "stoppedAt": "2026-12-28T10:03:00+02:00",
         "stoppedReason": "Essential container in task exited",
         # The second is what AWS adds to a task by itself when an account's threat detection is on.
         "containers": [{"name": "aws-guardduty-agent", "exitCode": 137, "reason": "not ours"},
                        {"name": "nightly", "exitCode": 0}]}

WHERE = ["--profile", "flights-sam", "--region", "il-central-1"]
STACK_READ = ["aws", "cloudformation", "describe-stacks", "--stack-name", NAME, *WHERE,
              "--query", "Stacks[0].Outputs[].[OutputKey,OutputValue]", "--output", "text"]
THE_TASK = ["--cluster", OUTPUTS["ClusterName"], "--tasks", TASK, *WHERE]
RUNNING = ["aws", "ecs", "wait", "tasks-running", *THE_TASK]
STOPPED = ["aws", "ecs", "wait", "tasks-stopped", *THE_TASK]
OURS_IN_IT = "containers[?name=='nightly']"
DESCRIBED = ["aws", "ecs", "describe-tasks", *THE_TASK, "--query",
             "tasks[0].[['created at',createdAt],['fetch began',pullStartedAt],['fetch ended',pullStoppedAt],"
             "['started at',startedAt],['stopped at',stoppedAt],['task says',stoppedReason],"
             f"['container',{OURS_IN_IT}.reason|[0]],['exit code',{OURS_IN_IT}.exitCode|[0]]]", "--output", "text"]


def start(*override):
    """The whole `aws ecs run-task` call."""
    return ["aws", "ecs", "run-task", "--cluster", OUTPUTS["ClusterName"],
            "--task-definition", OUTPUTS["TaskDefinitionArn"], "--launch-type", "FARGATE", "--count", "1",
            "--network-configuration",
            "awsvpcConfiguration={subnets=[subnet-a,subnet-b],securityGroups=[sg-1],assignPublicIp=ENABLED}",
            *override, *WHERE, "--query", "[tasks[0].taskArn,failures[0].reason]", "--output", "text"]


FAKE = """#!{python} -IB
import json, sys, time
from pathlib import Path

try:
    folder, call = Path(__file__).parent, sys.argv[1:]
    print(json.dumps(["aws", *call]), flush=True, file=open(folder / "transcript", "a"))
    answers = json.loads((folder / "answers.json").read_text())
    code, reply = answers[call[2] if call[1] == "wait" else call[1]].pop(0)  # a call too many: a traceback, exit 1
    (folder / "answers.json").write_text(json.dumps(answers))
    if reply == "until Ctrl-C":
        time.sleep(30)
except KeyboardInterrupt:  # as the real one ends
    sys.exit(130)
if isinstance(reply, dict):
    import jmespath
    found = jmespath.search(call[call.index("--query") + 1], reply)
    rows = found if isinstance(found, list) and any(isinstance(row, list) for row in found) else [found]
    for row in rows:
        print("\\t".join(map(str, row)) if isinstance(row, list) else row)
elif reply:
    print(reply, file=sys.stderr)
sys.exit(code)
"""


def prepare(tmp_path, answers):
    """The fake `aws` on a good day, but for the kinds of call in `answers`: each is a list of (exit code, reply), used
    in turn. Returns what starts the script: its environment, its folder and the file its lines go to."""
    good = {"get-caller-identity": [(0, {"Arn": OURS})],
            "describe-stacks": [(0, {"Stacks": [{"Outputs": [{"OutputKey": key, "OutputValue": value}
                                                             for key, value in OUTPUTS.items()]}]})],
            "run-task": [(0, {"tasks": [{"taskArn": TASK}], "failures": []})],
            "tasks-running": [(0, "")], "tasks-stopped": [(0, "")],
            "describe-tasks": [(0, {"tasks": [ENDED], "failures": []})]}
    (tmp_path / "answers.json").write_text(json.dumps(good | answers))
    aws = tmp_path / "aws"
    aws.write_text(FAKE.format(python=sys.executable))
    aws.chmod(0o755)
    env = {"PATH": str(tmp_path), "HOME": str(tmp_path), "TMPDIR": str(tmp_path), "AWS_CONFIG_FILE": os.devnull,
           "AWS_SHARED_CREDENTIALS_FILE": os.devnull, "AWS_EC2_METADATA_DISABLED": "true"}
    return {"env": env, "cwd": tmp_path, "stdout": open(tmp_path / "transcript", "a"), "stderr": subprocess.PIPE,
            "text": True}


def transcript(tmp_path):
    """What happened, in order: a call as a list, a line the script printed as text."""
    lines = (tmp_path / "transcript").read_text().splitlines()
    return [json.loads(line) if line.startswith('["aws"') else line for line in lines]


def run(tmp_path, *arguments, **answers):
    """The script as the owner runs it; returns what it did, the calls, and its own lines among them."""
    answers = {kind.replace("_", "-"): replies for kind, replies in answers.items()}
    done = subprocess.run(["/bin/sh", str(SCRIPT), *arguments], **prepare(tmp_path, answers), timeout=60)
    happened = transcript(tmp_path)
    return done, [entry for entry in happened if isinstance(entry, list)], happened


def task(**changes):
    """The reply that describes the stopped task, with these of its fields changed; None takes one out."""
    changed = {key: value for key, value in (ENDED | changes).items() if value is not None}
    return [(0, {"tasks": [changed], "failures": []})]


NO_ANSWER = "Could not connect to the endpoint URL"
GAVE_UP = (255, "Waiter failed: Max attempts exceeded")
ENDS_FIRST = (255, "Waiter TasksRunning failed: Waiter encountered a terminal failure state")
LOOKS = [IDENTITY, STACK_READ]


def test_a_plain_run(tmp_path):
    """Every call and every line, in order. The program's own container is the one described, whatever else AWS put in
    the task."""
    done, _, happened = run(tmp_path)
    assert (done.returncode, done.stderr) == (0, "")
    assert happened == [
        *LOOKS,
        f"the bucket this run writes to: {BUCKET}",
        start(),
        f"task {TASK_ID} was started; this shows its log:",
        f"  aws logs tail /{NAME}/nightly --log-stream-name-prefix task/nightly/{TASK_ID} --since 1d"
        " --profile flights-sam --region il-central-1",
        RUNNING,
        "the task is running",
        STOPPED,
        DESCRIBED,
        "created at\t2026-12-28T10:00:00+02:00",
        "fetch began\t2026-12-28T10:00:11+02:00",
        "fetch ended\t2026-12-28T10:00:19+02:00",
        "started at\t2026-12-28T10:00:21+02:00",
        "stopped at\t2026-12-28T10:03:00+02:00",
        "task says\tEssential container in task exited",
        "container\tNone",
        "exit code\t0"]


def test_the_drill(tmp_path):
    """The drill's own exit code, 1, is what it should be: the script ends with 0."""
    done, calls, happened = run(tmp_path, "--drill",
                                describe_tasks=task(containers=[{"name": "nightly", "exitCode": 1}]))
    assert calls == [*LOOKS, start("--overrides", '{"containerOverrides":[{"name":"nightly","command":["--drill"]}]}'),
                     RUNNING, STOPPED, DESCRIBED]
    assert done.returncode == 0 and happened[-1] == "exit code\t1"


def test_a_short_limit(tmp_path):
    done, calls, _ = run(tmp_path, "--limit", "90")
    assert done.returncode == 0, done.stderr
    assert calls[2] == start("--overrides", '{"containerOverrides":[{"name":"nightly","environment":'
                                            '[{"name":"LIMIT_SECONDS","value":"90"}]}]}')


def test_an_accepted_call_that_started_nothing(tmp_path):
    """AWS can take the call, answer without an error and start nothing: the reason is in the reply alone."""
    done, calls, _ = run(tmp_path, run_task=[(0, {"tasks": [], "failures": [{"arn": "x", "reason": "RESOURCE:ENI"}]})])
    assert done.returncode == 1
    assert done.stderr == "AWS took the call and started nothing: RESOURCE:ENI; no task was started\n"
    assert calls == [*LOOKS, start()]


def test_another_account_starts_nothing(tmp_path):
    done, calls, _ = run(tmp_path, get_caller_identity=[(0, {"Arn": "arn:aws:iam::999999999999:user/someone"})])
    assert done.returncode == 1 and done.stderr.endswith("; no task was started\n")
    assert calls == [IDENTITY]


@pytest.mark.parametrize("arguments", [["--limit"], ["--limit", ""], ["--limit", "0"], ["--limit", "9m"],
                                       ["--limit", "-9"], ["--limit", "90", "--drill"], ["--drill", "--limit", "90"],
                                       ["--limit", "--drill"], ["--build"], [""]], ids=" ".join)
def test_any_other_argument_starts_nothing(tmp_path, arguments):
    done, calls, _ = run(tmp_path, *arguments)
    assert done.returncode == 1
    assert done.stderr.startswith("give nothing, --drill, or --limit") and "no task was started" in done.stderr
    assert calls == []


def test_no_stack_yet(tmp_path):
    """In AWS's own words, which are not shown: nothing is wrong yet."""
    error = ("aws: [ERROR]: An error occurred (ValidationError) when calling the DescribeStacks operation: Stack with"
             f" id {NAME} does not exist")
    done, calls, _ = run(tmp_path, describe_stacks=[(254, error)])
    assert (done.returncode, done.stderr) == (1, f"there is no stack {NAME} yet; no task was started\n")
    assert calls == LOOKS


def test_a_stack_without_an_output_starts_nothing(tmp_path):
    """A first deploy that failed leaves a stack with no outputs at all."""
    done, calls, _ = run(tmp_path, describe_stacks=[(0, {"Stacks": [{"StackStatus": "ROLLBACK_COMPLETE"}]})])
    assert (done.returncode, done.stderr) == (
        1, f"the stack {NAME} has no output ModelBucketName; no task was started\n")
    assert calls == LOOKS


@pytest.mark.parametrize("kind, replies, said", [
    ("get-caller-identity", [(255, NO_ANSWER)], "no task was started"),
    ("describe-stacks", [(255, NO_ANSWER)], f"the stack {NAME} could not be read; no task was started"),
    ("run-task", [(254, NO_ANSWER)], "no task was started, unless"),
    ("tasks-stopped", [GAVE_UP, (255, NO_ANSWER)], "the task was started, but was not seen to stop"),
    ("describe-tasks", [(255, NO_ANSWER)], "the task was started and has stopped, but"),
    ("describe-tasks", [(0, {"tasks": [], "failures": [{"reason": "MISSING"}]})],
     "the task was started and has stopped, but")],
    ids=["the identity", "the stack", "the start", "the wait for the end", "its description", "an empty description"])
def test_a_failed_call_says_whether_a_task_was_started(tmp_path, kind, replies, said):
    """AWS's own words, when it gave any, then the script's in the last line, and no call after."""
    done, calls, _ = run(tmp_path, **{kind: replies})
    *theirs, ours = done.stderr.splitlines()
    assert done.returncode == 1 and said in ours
    assert theirs == ([NO_ANSWER] if replies[-1][0] else [])
    assert kind in calls[-1]


def test_a_wait_that_gives_up_is_asked_once_more(tmp_path):
    """The wait for the end gives up after 10 minutes, and a run may take 19."""
    done, calls, _ = run(tmp_path, tasks_stopped=[GAVE_UP, (0, "")])
    assert (done.returncode, done.stderr) == (0, "")
    assert calls == [*LOOKS, start(), RUNNING, STOPPED, STOPPED, DESCRIBED]


@pytest.mark.parametrize("answers, seen", [([(0, "")], True), ([ENDS_FIRST, (0, "")], True),
                                           ([ENDS_FIRST, ENDS_FIRST], False)],
                         ids=["at once", "a task AWS does not show yet", "a task that has already stopped"])
def test_it_says_when_the_task_is_running(tmp_path, answers, seen):
    """Before the wait for its end, since the owner stops a task by hand some time after this line. Right after a start
    AWS may not show the task yet, which ends the wait at once, as a stopped task does: so it is asked twice, and a
    task never seen running goes on to its reason."""
    done, _, happened = run(tmp_path, tasks_running=answers)
    assert (done.returncode, done.stderr) == (0, "")
    waits = happened.index(RUNNING), happened.index(STOPPED)
    assert happened[slice(*waits)] == [RUNNING] * len(answers) + [
        "the task is running" if seen else "the task was not seen running: it has stopped already, or AWS does not show"
        " it yet; the ECS console shows which"]
    assert happened[-1] == "exit code\t0"


@pytest.mark.parametrize("arguments", [[], ["--drill"], ["--limit", "90"]], ids=["plain", "the drill", "a limit"])
def test_the_bucket_is_named_first(tmp_path, arguments):
    """Before the start, and before anything else the script says."""
    _, _, happened = run(tmp_path, *arguments)
    first = next(entry for entry in happened if isinstance(entry, str))
    assert first == f"the bucket this run writes to: {BUCKET}"
    assert [call[2] for call in happened[:happened.index(first)]] == ["get-caller-identity", "describe-stacks"]


def test_a_task_whose_container_never_ran(tmp_path):
    """Accepted, then stopped before its program began: no exit code, no start, and the reason is all there is."""
    reason = "CannotPullContainerError: pull image manifest has been retried 5 time(s)"
    done, _, happened = run(tmp_path, tasks_running=[ENDS_FIRST, ENDS_FIRST], describe_tasks=task(
        pullStoppedAt=None, startedAt=None, stoppedReason=reason, containers=[{"name": "nightly"}]))
    assert done.returncode == 1
    assert f"task says\t{reason}" in happened and happened[-1] == "exit code\tNone"
    assert done.stderr == "the task was started, but its container never ran: the reason is above\n"


@pytest.mark.parametrize("changes", [
    {"containers": [{"name": "nightly", "exitCode": 137,
                     "reason": "OutOfMemoryError: container killed due to memory usage"}]},
    {"containers": [{"name": "nightly"}], "stoppedReason": "a fault of the machine"},
    {"startedAt": None}], ids=["out of memory", "no exit code", "ended before AWS noted its start"])
def test_a_task_that_ran_is_a_run_whatever_its_end(tmp_path, changes):
    """Its program began, so AWS gave a start or an exit code. The container's own reason is shown beside the task's."""
    done, _, happened = run(tmp_path, describe_tasks=task(**changes))
    [ours] = [part for part in (ENDED | changes)["containers"] if part["name"] == "nightly"]
    assert (done.returncode, done.stderr) == (0, "")
    assert happened[-2:] == [f"container\t{ours.get('reason')}", f"exit code\t{ours.get('exitCode')}"]


@pytest.mark.parametrize("call, said_of_it", [
    (start(), "Ctrl-C during the start: a task may have been started; the ECS console shows it\n"),
    (RUNNING, "the task was started; Ctrl-C does not stop it\n"),
    (STOPPED, "the task was started; Ctrl-C does not stop it\n"),
    (DESCRIBED, "the task was started; Ctrl-C does not stop it\n")],
    ids=["the start", "the wait for running", "the wait for the end", "the description"])
def test_ctrl_c_ends_the_script_and_says_whether_a_task_was_started(tmp_path, call, said_of_it):
    """From the start on. AWS may have taken the call that Ctrl-C cuts off, so there the script cannot know; after it,
    the real `aws` ends with an exit code, which alone would only move the script on to its next call."""
    kind = call[3] if call[2] == "wait" else call[2]
    script = subprocess.Popen(["/bin/sh", str(SCRIPT)], start_new_session=True, **prepare(tmp_path, {
        kind: [(0, "until Ctrl-C"), (0, "")]}))
    try:
        deadline = time.monotonic() + 30
        while call not in transcript(tmp_path) and script.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        os.killpg(script.pid, signal.SIGINT)
        _, said = script.communicate(timeout=30)
    finally:
        if script.poll() is None:
            os.killpg(script.pid, signal.SIGKILL)
            script.wait()
    assert (script.returncode, said) == (1, said_of_it)
    assert transcript(tmp_path)[-1] == call


def test_what_it_names_is_in_the_template():
    """The outputs it reads, the container it overrides, its log's name, and the schedule's own way to start it."""
    template = read(STACK / "template.yaml")
    outputs = {key: output["Value"] for key, output in template["Outputs"].items()}
    target = template["Resources"]["NightlySchedule"]["Properties"]["Target"]["EcsParameters"]
    network = target["NetworkConfiguration"]["AwsvpcConfiguration"]
    [container] = template["Resources"]["TaskDefinition"]["Properties"]["ContainerDefinitions"]
    assert set(outputs) == set(OUTPUTS)
    assert outputs["SubnetIds"] == {"Fn::Join": [",", network["Subnets"]]}
    assert [outputs["SecurityGroupId"]] == network["SecurityGroups"]
    assert (target["LaunchType"], target["TaskCount"], network["AssignPublicIp"]) == ("FARGATE", 1, "ENABLED")
    assert (container["Name"], container["LogConfiguration"]["Options"]["awslogs-stream-prefix"]) == ("nightly", "task")
