"""Pin the two stacks of the nightly model build as a container task (docs/nightly-container.md, sections 1, 4 and 5).

cfn-lint checks that model-task-stack/base.yaml and template.yaml are valid; it does not catch a permission, a size or
a schedule quietly changed, nor two rules AWS applies only on deploy day (the pattern of the image store's tagged rule,
the route that must wait for its gateway). The design's settings are asserted here, with the folder's own samconfig.toml
and the line of CI that lints every template.
"""
import json
import re
import subprocess
import tomllib
from pathlib import Path

import pytest
import yaml  # cfn-lint brings it
from cfnlint.decode import decode

from nightly.task import HARD_STOP_AFTER, LIMIT_SECONDS
from test_model_stack import PERMISSIONS
from test_publish_stack import keys, resource_texts, start_seconds

ROOT = Path(__file__).parent.parent
STACK = ROOT / "model-task-stack"
REPOSITORY = "flights-archive-model-task"  # the image store's name, which the task's stack is told and cannot look up
DIGEST = "@sha256:" + "0123456789abcdef" * 4
LOG_CALLS = ["logs:CreateLogStream", "logs:PutLogEvents"]


def read(path):
    body, matches = decode(str(path))
    assert not matches, matches
    return body


@pytest.fixture(scope="module")
def base():
    return read(STACK / "base.yaml")


@pytest.fixture(scope="module")
def template():
    return read(STACK / "template.yaml")


@pytest.fixture(scope="module")
def resources(template):
    return template["Resources"]


@pytest.fixture(scope="module")
def task(resources):
    return resources["TaskDefinition"]["Properties"]


@pytest.fixture(scope="module")
def container(task):
    [container] = task["ContainerDefinitions"]
    return container


@pytest.fixture(scope="module")
def schedule(resources):
    return resources["NightlySchedule"]["Properties"]


def types(template):
    return {name: resource["Type"] for name, resource in template["Resources"].items()}


def statements(role):
    """The statements of a role's one policy. A role with a second policy, a managed one or a name of its own fails
    here."""
    assert set(role["Properties"]) == {"AssumeRolePolicyDocument", "Policies"}
    [policy] = role["Properties"]["Policies"]
    return policy["PolicyDocument"]["Statement"]


def trust(role):
    [statement] = role["Properties"]["AssumeRolePolicyDocument"]["Statement"]
    return statement


def trusts(service, this_account_only):
    statement = {"Effect": "Allow", "Principal": {"Service": service}, "Action": "sts:AssumeRole"}
    if this_account_only:
        statement["Condition"] = {"StringEquals": {"aws:SourceAccount": {"Ref": "AWS::AccountId"}}}
    return statement


def settings(container):
    return {setting["Name"]: setting["Value"] for setting in container["Environment"]}


def nightly_start(properties):
    """The start of a schedule in seconds after midnight UTC, its properties handed over as start_seconds reads them."""
    return start_seconds({"Events": {"Nightly": {"Properties": properties}}})


def test_only_the_expected_resources(base, template):
    parts = {"AWSTemplateFormatVersion", "Description", "Resources", "Outputs"}  # no Transform: nothing here is SAM's
    assert set(base) == parts and set(template) == parts | {"Parameters"}
    for body in (base, template):
        assert "docs/nightly-container.md" in body["Description"]
    assert types(base) == {"Images": "AWS::ECR::Repository", "TrialBucket": "AWS::S3::Bucket"}
    assert types(template) == {
        "Cluster": "AWS::ECS::Cluster",
        "Vpc": "AWS::EC2::VPC",
        "SubnetA": "AWS::EC2::Subnet",
        "SubnetB": "AWS::EC2::Subnet",
        "Gateway": "AWS::EC2::InternetGateway",
        "GatewayAttachment": "AWS::EC2::VPCGatewayAttachment",
        "Routes": "AWS::EC2::RouteTable",
        "WayOut": "AWS::EC2::Route",
        "RoutesA": "AWS::EC2::SubnetRouteTableAssociation",
        "RoutesB": "AWS::EC2::SubnetRouteTableAssociation",
        "Firewall": "AWS::EC2::SecurityGroup",
        "NightlyLogs": "AWS::Logs::LogGroup",
        "TaskRole": "AWS::IAM::Role",
        "ExecutionRole": "AWS::IAM::Role",
        "TaskDefinition": "AWS::ECS::TaskDefinition",
        "ScheduleRole": "AWS::IAM::Role",
        "NightlySchedule": "AWS::Scheduler::Schedule",
        "StoppedTasks": "AWS::Events::Rule",
        "StoppedTasksMayWrite": "AWS::Logs::ResourcePolicy",
    }


def test_the_images_cannot_be_replaced_and_five_are_kept(base):
    """A pushed tag keeps its image. ECR refuses a tagged rule without a list of tags and an untagged one with one."""
    images = base["Resources"]["Images"]["Properties"]
    assert set(images) == {"RepositoryName", "ImageTagMutability", "LifecyclePolicy"}
    assert images["RepositoryName"] == REPOSITORY
    assert images["ImageTagMutability"] == "IMMUTABLE"
    rules = json.loads(images["LifecyclePolicy"]["LifecyclePolicyText"])["rules"]
    assert len({rule["rulePriority"] for rule in rules}) == len(rules) == 2  # ECR wants each priority once
    assert all(rule["action"] == {"type": "expire"} for rule in rules)
    selections = {rule["selection"]["tagStatus"]: rule["selection"] for rule in rules}
    assert selections == {
        "tagged": {"tagStatus": "tagged", "tagPatternList": ["*"], "countType": "imageCountMoreThan", "countNumber": 5},
        "untagged": {"tagStatus": "untagged", "countType": "sinceImagePushed", "countUnit": "days", "countNumber": 1}}


def test_the_trial_bucket_is_private_and_empties_itself(base):
    assert base["Resources"]["TrialBucket"]["Properties"] == {
        "OwnershipControls": {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]},
        "PublicAccessBlockConfiguration": {
            "BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True,
            "RestrictPublicBuckets": True},
        "BucketEncryption": {
            "ServerSideEncryptionConfiguration": [{"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]},
        "LifecycleConfiguration": {"Rules": [{
            "Id": "empty-the-trial-bucket",
            "Status": "Enabled",
            "ExpirationInDays": 7,
            "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}]}}


def test_the_parameters_take_only_what_is_meant(template):
    """CloudFormation refuses a value outside its pattern: a model bucket that is neither the live one nor the trial's,
    and an image named by a tag, from another store or from another region."""
    params = template["Parameters"]
    assert set(params) == {"ArchiveBucketName", "ModelBucketName", "ImageUri", "ScheduleState"}
    assert {param["Type"] for param in params.values()} == {"String"}
    bucket, image = params["ModelBucketName"]["AllowedPattern"], params["ImageUri"]["AllowedPattern"]
    assert bucket == "^flights-archive-(model-modelbucket|model-task-base-trialbucket)-[a-z0-9]+$"
    store = f"123456789012.dkr.ecr.il-central-1.amazonaws.com/{REPOSITORY}"
    assert re.fullmatch(image, store + DIGEST)
    for wrong in (store, f"{store}:latest", store + DIGEST[:-1], f"{store}-2{DIGEST}", f"python{DIGEST}",
                  store.replace("il-central-1", "us-east-1") + DIGEST, store.replace(".", "-") + DIGEST):
        assert not re.fullmatch(image, wrong), wrong


def test_the_sizes(task, container):
    """Section 4: 2 processors and 4 GB on arm64, and the 20 GiB disk every task gets when none is asked for."""
    assert set(task) == {"Family", "Cpu", "Memory", "RuntimePlatform", "RequiresCompatibilities", "NetworkMode",
                         "TaskRoleArn", "ExecutionRoleArn", "ContainerDefinitions"}  # no EphemeralStorage
    assert task["Cpu"] == "2048" and task["Memory"] == "4096"
    assert task["RuntimePlatform"] == {"CpuArchitecture": "ARM64", "OperatingSystemFamily": "LINUX"}
    assert task["RequiresCompatibilities"] == ["FARGATE"]
    assert task["NetworkMode"] == "awsvpc"  # the only one Fargate takes
    assert container["StopTimeout"] == 120  # the most Fargate allows; 30 s would cut a stop during the copy short


def test_the_task_is_the_image_it_is_told(task, container):
    """No command and no entry point: the image's own program runs, as scripts/image_check.sh proved it."""
    assert task["Family"] == {"Ref": "AWS::StackName"}
    assert set(container) == {"Name", "Image", "StopTimeout", "Environment", "Secrets", "LogConfiguration"}
    assert container["Name"] == "nightly"
    assert container["Image"] == {"Ref": "ImageUri"}


def test_the_task_may_do_what_the_function_may(resources, task):
    """tests/test_model_stack.py holds the function to PERMISSIONS, so the two are equal while both exist. The function
    names a bucket of its own stack and the task one it is told, so both are written the task's way first."""
    told = "arn:aws:s3:::${ModelBucketName}"
    text = json.dumps(PERMISSIONS)
    text = text.replace('{"Fn::GetAtt": ["ModelBucket", "Arn"]}', json.dumps({"Fn::Sub": told}))
    expected = json.loads(text.replace("${ModelBucket.Arn}", told))
    role = resources["TaskRole"]
    assert task["TaskRoleArn"] == {"Fn::GetAtt": ["TaskRole", "Arn"]}
    assert trust(role) == trusts("ecs-tasks.amazonaws.com", this_account_only=True)
    assert len(expected) == len(statements(role)) == 6
    for statement in statements(role):
        action, resource, condition = expected[statement["Sid"]]
        assert statement == {"Sid": statement["Sid"], "Effect": "Allow", "Action": action, "Resource": resource} | (
            {"Condition": condition} if condition else {})
        for text in resource_texts(statement):
            assert re.match(r"arn:aws:s3:::\$\{(ArchiveBucketName|ModelBucketName)\}(/|$)", text), text
    # The live bucket's name is in the parameter's pattern alone: until the switch nothing here can reach it.
    assert "model-modelbucket" not in json.dumps(resources).lower()


def test_the_execution_role_is_held_to_one_of_each(resources, task, container):
    """What AWS's agent may do before our code starts: one image store, one log group, one parameter. The login is on
    everything because ECR takes no other resource for it."""
    role = resources["ExecutionRole"]
    assert task["ExecutionRoleArn"] == {"Fn::GetAtt": ["ExecutionRole", "Arn"]}
    assert trust(role) == trusts("ecs-tasks.amazonaws.com", this_account_only=False)
    [secret] = container["Secrets"]
    assert statements(role) == [
        {"Sid": "LogInToTheImageStore", "Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*"},
        {"Sid": "FetchTheImage", "Effect": "Allow",
         "Action": ["ecr:BatchCheckLayerAvailability", "ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage"],
         "Resource": {"Fn::Sub": "arn:aws:ecr:${AWS::Region}:${AWS::AccountId}:repository/" + REPOSITORY}},
        {"Sid": "WriteTheLog", "Effect": "Allow", "Action": LOG_CALLS,
         "Resource": {"Fn::GetAtt": ["NightlyLogs", "Arn"]}},
        {"Sid": "ReadThePingAddress", "Effect": "Allow", "Action": "ssm:GetParameters",
         "Resource": secret["ValueFrom"]}]


def test_the_log_is_the_stacks_own(resources, container):
    """Made by the stack under its own name and kept 30 days; a stream's name then ends with the task's id."""
    assert resources["NightlyLogs"]["Properties"] == {
        "LogGroupName": {"Fn::Sub": "/${AWS::StackName}/nightly"}, "RetentionInDays": 30}
    assert container["LogConfiguration"] == {
        "LogDriver": "awslogs",
        "Options": {"awslogs-group": {"Ref": "NightlyLogs"}, "awslogs-region": {"Ref": "AWS::Region"},
                    "awslogs-stream-prefix": "task"}}


def test_the_schedule_starts_this_task_on_this_cluster_alone(resources, schedule):
    assert set(schedule["Target"]) == {"Arn", "RoleArn", "RetryPolicy", "EcsParameters"}
    assert schedule["Target"]["Arn"] == {"Fn::GetAtt": ["Cluster", "Arn"]}
    assert schedule["Target"]["RoleArn"] == {"Fn::GetAtt": ["ScheduleRole", "Arn"]}
    assert schedule["Target"]["EcsParameters"] == {
        "TaskDefinitionArn": {"Ref": "TaskDefinition"},
        "LaunchType": "FARGATE",
        "TaskCount": 1,
        "NetworkConfiguration": {"AwsvpcConfiguration": {
            "Subnets": [{"Ref": "SubnetA"}, {"Ref": "SubnetB"}],
            "SecurityGroups": [{"Fn::GetAtt": ["Firewall", "GroupId"]}],
            "AssignPublicIp": "ENABLED"}}}  # without one the task cannot reach the image store
    role = resources["ScheduleRole"]
    assert trust(role) == trusts("scheduler.amazonaws.com", this_account_only=True)
    assert statements(role) == [
        {"Sid": "StartTheTask", "Effect": "Allow", "Action": "ecs:RunTask",
         "Resource": {"Fn::Sub": "arn:aws:ecs:${AWS::Region}:${AWS::AccountId}:task-definition/${AWS::StackName}:*"},
         "Condition": {"ArnEquals": {"ecs:cluster": {"Fn::GetAtt": ["Cluster", "Arn"]}}}},
        {"Sid": "HandOnItsTwoRoles", "Effect": "Allow", "Action": "iam:PassRole",
         "Resource": [{"Fn::GetAtt": ["TaskRole", "Arn"]}, {"Fn::GetAtt": ["ExecutionRole", "Arn"]}],
         "Condition": {"StringEquals": {"iam:PassedToService": "ecs-tasks.amazonaws.com"}}}]


def test_the_schedule_retries_the_start_only(schedule):
    """A refused start is tried twice more within 5 minutes; a build that failed waits for the next night."""
    assert schedule["Target"]["RetryPolicy"] == {"MaximumRetryAttempts": 2, "MaximumEventAgeInSeconds": 300}


def test_runs_daily_at_01_40_utc(schedule):
    """Ten minutes after the 01:30 board is stored. OFF is a word here: unquoted, YAML reads it as false."""
    assert set(schedule) == {"ScheduleExpression", "FlexibleTimeWindow", "State", "Target"}  # no time zone: UTC
    assert schedule["ScheduleExpression"] == "cron(40 1 * * ? *)"
    assert schedule["FlexibleTimeWindow"] == {"Mode": "OFF"}


def test_the_schedule_starts_switched_off(template, schedule):
    param = template["Parameters"]["ScheduleState"]
    assert param["Default"] == "DISABLED" and sorted(param["AllowedValues"]) == ["DISABLED", "ENABLED"]
    assert schedule["State"] == {"Ref": "ScheduleState"}


def test_the_way_out_waits_for_the_gateway(resources):
    """AWS refuses a route by a gateway that is not attached yet. Both subnets, in two zones, use that one route."""
    assert resources["WayOut"]["DependsOn"] == "GatewayAttachment"
    assert resources["WayOut"]["Properties"] == {
        "RouteTableId": {"Ref": "Routes"}, "DestinationCidrBlock": "0.0.0.0/0", "GatewayId": {"Ref": "Gateway"}}
    vpc = {"Ref": "Vpc"}
    assert resources["GatewayAttachment"]["Properties"] == {"VpcId": vpc, "InternetGatewayId": {"Ref": "Gateway"}}
    assert resources["Vpc"]["Properties"] == {"CidrBlock": "10.37.0.0/24"}
    assert resources["Routes"]["Properties"] == {"VpcId": vpc}
    for place, (letter, block) in enumerate([("A", "10.37.0.0/28"), ("B", "10.37.0.16/28")]):
        assert resources[f"Subnet{letter}"]["Properties"] == {
            "VpcId": vpc, "CidrBlock": block, "AvailabilityZone": {"Fn::Select": [place, {"Fn::GetAZs": ""}]}}
        assert resources[f"Routes{letter}"]["Properties"] == {
            "SubnetId": {"Ref": f"Subnet{letter}"}, "RouteTableId": {"Ref": "Routes"}}


def test_nothing_can_reach_the_task(template, resources):
    """A public address does not make the task reachable: no rule lets anything in, and one lets HTTPS out."""
    assert "SecurityGroupIngress" not in set(keys(template))
    assert not [name for name, kind in types(template).items() if kind.startswith("AWS::EC2::SecurityGroup")
                and name != "Firewall"]  # a rule can be a resource of its own too
    firewall = resources["Firewall"]["Properties"]
    assert firewall["VpcId"] == {"Ref": "Vpc"}
    [rule] = firewall["SecurityGroupEgress"]
    assert rule == {"IpProtocol": "tcp", "FromPort": 443, "ToPort": 443, "CidrIp": "0.0.0.0/0"}


def test_the_ping_address_is_in_no_setting(template, container):
    """ECS reads it from its encrypted parameter at the start, so no template, no setting and no deploy output holds
    it."""
    assert "HEALTHCHECK_URL" not in settings(container)
    assert container["Secrets"] == [{
        "Name": "HEALTHCHECK_URL",
        "ValueFrom": {"Fn::Sub": "arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:parameter/flights-archive-model-task/"
                                 "healthcheck-url"}}]
    assert not [name for name in template["Parameters"] if re.search("health|ping|url", name, re.IGNORECASE)]


def test_the_environment(container):
    """Without the region every S3 call would go to the wrong one."""
    assert len(container["Environment"]) == 4
    assert settings(container) == {
        "ARCHIVE_BUCKET": {"Ref": "ArchiveBucketName"},
        "MODEL_BUCKET": {"Ref": "ModelBucketName"},
        "AWS_DEFAULT_REGION": {"Ref": "AWS::Region"},
        "LIMIT_SECONDS": "1080"}


def test_the_limit_is_the_modules(container):
    assert settings(container)["LIMIT_SECONDS"] == str(LIMIT_SECONDS)


def test_the_two_later_jobs_start_after_the_hard_stop(schedule, container):
    """The site publish and the record read the pointer at 02:00 and 02:20, so a night that cannot make 02:00 must have
    failed aloud by then (section 5, "Why 18 minutes")."""
    publish = read(ROOT / "publish-stack" / "template.yaml")["Resources"]["PublishFunction"]["Properties"]
    record = read(ROOT / "record-stack" / "template.yaml")["Resources"]["RecordFunction"]["Properties"]
    later = [start_seconds(publish), start_seconds(record)]
    assert later == [2 * 3600, 2 * 3600 + 20 * 60]

    def ends(limit):
        return nightly_start(schedule) + limit + HARD_STOP_AFTER

    assert ends(int(settings(container)["LIMIT_SECONDS"])) <= min(later)
    assert ends(1200) > min(later)


def test_a_stopped_task_is_written_to_the_tasks_log(resources):
    """AWS shows why a task stopped for one hour only; the rule keeps it 30 days beside the task's own lines.
    EventBridge writes to a log group by that group's policy, and AWS says not to give such a target a role."""
    rule = resources["StoppedTasks"]["Properties"]
    assert set(rule) == {"EventPattern", "Targets"}
    assert rule["EventPattern"] == {
        "source": ["aws.ecs"], "detail-type": ["ECS Task State Change"],
        "detail": {"clusterArn": [{"Fn::GetAtt": ["Cluster", "Arn"]}], "lastStatus": ["STOPPED"]}}
    [target] = rule["Targets"]
    assert target == {
        "Id": "the-tasks-log",
        "Arn": {"Fn::Sub": "arn:aws:logs:${AWS::Region}:${AWS::AccountId}:log-group:${NightlyLogs}"}}
    policy = resources["StoppedTasksMayWrite"]["Properties"]
    assert policy["PolicyName"] == {"Fn::Sub": "${AWS::StackName}-stopped-tasks"}
    [statement] = json.loads(policy["PolicyDocument"]["Fn::Sub"])["Statement"]
    assert statement == {
        "Effect": "Allow",
        "Principal": {"Service": ["events.amazonaws.com", "delivery.logs.amazonaws.com"]},
        "Action": LOG_CALLS,
        "Resource": "${NightlyLogs.Arn}"}


def test_the_outputs(base, template):
    """What scripts read: nothing is exported, so no stack is tied to another."""
    assert base["Outputs"] == {
        "RepositoryUri": {"Value": {"Fn::GetAtt": ["Images", "RepositoryUri"]}},
        "TrialBucketName": {"Value": {"Ref": "TrialBucket"}}}
    assert template["Outputs"] == {
        "ClusterName": {"Value": {"Ref": "Cluster"}},
        "TaskDefinitionArn": {"Value": {"Ref": "TaskDefinition"}},
        "SubnetIds": {"Value": {"Fn::Join": [",", [{"Ref": "SubnetA"}, {"Ref": "SubnetB"}]]}},
        "SecurityGroupId": {"Value": {"Fn::GetAtt": ["Firewall", "GroupId"]}},
        "LogGroupName": {"Value": {"Ref": "NightlyLogs"}},
        "ModelBucketName": {"Value": {"Ref": "ModelBucketName"}}}
    assert "Fn::ImportValue" not in set(keys(base)) | set(keys(template))


def test_the_folders_samconfig_names_the_task_stack():
    """A bare sam command typed in model-task-stack/ follows this file: it must aim at the task's stack, in this
    project's region and profile, never the live function's."""
    config = tomllib.loads((STACK / "samconfig.toml").read_text())
    assert config == {
        "version": 0.1,
        "default": {
            "global": {"parameters": {
                "stack_name": "flights-archive-model-task", "region": "il-central-1", "profile": "flights-sam"}},
            "build": {"parameters": {"use_container": False}},
            "deploy": {"parameters": {
                "capabilities": "CAPABILITY_IAM", "confirm_changeset": True, "resolve_s3": True}},
        },
    }


def test_ci_lints_every_template():
    """git is asked for the templates, new files included: a search of the folder would find the copies SAM's build
    leaves under .aws-sam/. A template is a .yaml file with Resources at its top level."""
    listing = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "*.yaml"], cwd=ROOT,
                             check=True, capture_output=True, text=True)
    templates = [name for name in listing.stdout.splitlines()
                 if re.search(r"^Resources:", (ROOT / name).read_text(encoding="utf-8"), re.MULTILINE)]
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    runs = [step["run"] for step in workflow["jobs"]["test"]["steps"] if "run" in step]
    [line] = [run for run in runs if run.startswith("cfn-lint ")]
    options, _, linted = line.partition(" -- ")
    assert options == "cfn-lint --regions il-central-1"
    assert sorted(linted.split()) == sorted(templates)
