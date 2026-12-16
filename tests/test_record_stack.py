"""Pin the nightly record's stack (docs/nightly-record.md, sections 1, 4, 7, 8 and 10).

cfn-lint checks that record-stack/template.yaml is valid; it does not catch a permission, a lock, a size or a schedule
quietly changed, so the design's settings are asserted here: the permissions table by Sid, nothing that deletes,
bypasses retention or changes the bucket, the bucket locked, versioned, kept and never expired, the start after the
model's last possible end, the layer's DuckDB and tzdata pins, the folder's own samconfig.toml, and the frozen record
imported with the system's zone data switched off.
"""
import importlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from cfnlint.decode import decode, decode_str

from recorder.notes import RESULT_KEY
from test_publish_stack import start_seconds
from timeline.record import TAG

ROOT = Path(__file__).parent.parent
STACK = ROOT / "record-stack"
TEMPLATE = STACK / "template.yaml"
LAYER = STACK / "layer" / "requirements.txt"
MODEL_STACK = ROOT / "model-stack"
PUBLISH_STACK = ROOT / "publish-stack"
DEV = ROOT / "requirements-dev.txt"

ARCHIVE = "flights-archive-archivebucket-onpwo5ns74tw"  # the collector's locked bucket: never a parameter's value
OTHER_BUCKETS = ("archivebucket", "sitebucket", "statebucket", "cloudfront")  # in no statement, in any case
# Nothing in the role deletes an object or a version, bypasses retention or changes the bucket (section 7).
FORBIDDEN = {"*", "s3:*", "s3:BypassGovernanceRetention", "s3:PutLifecycleConfiguration", "s3:PutObjectLegalHold",
             "s3:GetObjectVersion"}
FORBIDDEN_PREFIXES = ("s3:Delete", "s3:PutBucket")
# The design's table (section 7), one statement for each row and resource: Sid -> (Action, Resource).
PERMISSIONS = {
    "ReadTheModel": (
        "s3:GetObject",
        [{"Fn::Sub": "arn:aws:s3:::${ModelBucketName}/latest.json"},
         {"Fn::Sub": "arn:aws:s3:::${ModelBucketName}/models/*"}]),
    "WriteTheRecord": (["s3:PutObject", "s3:PutObjectRetention"], {"Fn::Sub": "${RecordBucket.Arn}/record-v1/*"}),
    "ReadTheResult": ("s3:GetObject", {"Fn::Sub": "${RecordBucket.Arn}/record-v1/result.json"}),
    "KeepTheMarkers": (["s3:GetObject", "s3:PutObject"], {"Fn::Sub": "${RecordBucket.Arn}/state/*"}),
    "WriteTheDryRuns": ("s3:PutObject", {"Fn::Sub": "${RecordBucket.Arn}/dry-run/*"}),
    "ListTheRecord": ("s3:ListBucket", {"Fn::GetAtt": ["RecordBucket", "Arn"]}),
    "ListTheVersions": ("s3:ListBucketVersions", {"Fn::GetAtt": ["RecordBucket", "Arn"]}),
    "UseTheTopic": (["sns:Publish", "sns:GetTopicAttributes"], {"Ref": "RecordTopic"}),
}


@pytest.fixture(scope="module")
def template():
    body, matches = decode(str(TEMPLATE))
    assert not matches, matches
    return body


@pytest.fixture(scope="module")
def resources(template):
    return template["Resources"]


@pytest.fixture(scope="module")
def function(resources):
    return resources["RecordFunction"]["Properties"]


@pytest.fixture(scope="module")
def statements(function):
    [policy] = function["Policies"]
    return policy["Statement"]


@pytest.fixture(scope="module")
def by_sid(statements):
    return {statement["Sid"]: statement for statement in statements}


def listed(value):
    return value if isinstance(value, list) else [value]


def actions(statement):
    return set(listed(statement["Action"]))


def resource_texts(statement):
    """Each resource as text: a !Sub's string, a !GetAtt as ${Name.Attribute}, a !Ref as ${Name}, anything else as it
    prints."""
    texts = []
    for resource in listed(statement["Resource"]):
        if isinstance(resource, str):
            texts.append(resource)
        elif "Fn::Sub" in resource:
            texts.append(resource["Fn::Sub"] if isinstance(resource["Fn::Sub"], str) else resource["Fn::Sub"][0])
        elif "Fn::GetAtt" in resource:
            texts.append("${" + ".".join(listed(resource["Fn::GetAtt"])) + "}")
        elif "Ref" in resource:
            texts.append("${" + resource["Ref"] + "}")
        else:
            texts.append(repr(resource))
    return texts


def keys(node):
    """Every mapping key in a decoded template, at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from keys(value)
    elif isinstance(node, list):
        for value in node:
            yield from keys(value)


def requirement_lines(path):
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]


def pins(path, package):
    return [line for line in requirement_lines(path) if package in line.lower()]


def starts_after_the_models_end(record_text, model_text):
    """Whether the record starts at or after the model's start plus its timeout, read from the two templates."""
    record, record_matches = decode_str(record_text)
    model, model_matches = decode_str(model_text)
    assert not record_matches and not model_matches, (record_matches, model_matches)
    model_function = model["Resources"]["ModelFunction"]["Properties"]
    return (start_seconds(record["Resources"]["RecordFunction"]["Properties"])
            >= start_seconds(model_function) + model_function["Timeout"])


def test_only_the_five_expected_resources(template, resources):
    # No Globals section, nor any other: one would merge settings into the function that its own properties never show
    assert set(template) == {"AWSTemplateFormatVersion", "Transform", "Description", "Parameters", "Resources",
                             "Outputs"}
    assert template["Transform"] == "AWS::Serverless-2016-10-31"
    assert "docs/nightly-record.md" in template["Description"]
    assert "separate" in template["Description"].lower()
    assert {name: r["Type"] for name, r in resources.items()} == {
        "RecordBucket": "AWS::S3::Bucket",
        "RecordTopic": "AWS::SNS::Topic",
        "DuckDBLayer": "AWS::Serverless::LayerVersion",
        "RecordFunction": "AWS::Serverless::Function",
        "RecordLogs": "AWS::Logs::LogGroup",
    }


def test_no_statement_names_another_bucket_or_cloudfront(template, function, statements):
    """The function's hold is the model bucket, its own bucket and its own topic: never the collector's archive, the
    site bucket, the publisher's state bucket or CloudFront (section 7)."""
    policies = json.dumps(function["Policies"]).lower()
    for name in OTHER_BUCKETS:
        assert name not in policies, name
    for statement in statements:
        for text in resource_texts(statement):
            assert text != "*" and not text.startswith("arn:aws:s3:::*"), (statement["Sid"], text)
    params = template["Parameters"]
    assert [name for name in params if "bucket" in name.lower()] == ["ModelBucketName"]
    for name in OTHER_BUCKETS:
        assert name not in json.dumps(params).lower(), name
    model = params["ModelBucketName"]["AllowedPattern"]
    assert model == "^flights-archive-model-modelbucket-[a-z0-9]+$"
    assert re.fullmatch(model, "flights-archive-model-modelbucket-0p4dvw1b3qv7")  # the live model bucket's name
    assert not re.fullmatch(model, ARCHIVE)
    assert not re.fullmatch(model, "flights-archive-site-sitebucket-abc")


def test_the_permissions_are_the_designs(function, statements):
    [policy] = function["Policies"]
    assert set(policy) == {"Statement"}
    assert "Role" not in function  # a role of its own would replace these policies
    assert [s["Sid"] for s in statements] == list(PERMISSIONS)
    for statement in statements:
        action, resource = PERMISSIONS[statement["Sid"]]
        assert statement["Effect"] == "Allow", statement["Sid"]
        assert statement["Action"] == action, statement["Sid"]
        assert statement["Resource"] == resource, statement["Sid"]
        assert set(statement) == {"Sid", "Effect", "Action", "Resource"}, statement["Sid"]


def test_nothing_deletes_bypasses_or_changes_the_bucket(statements):
    """No delete of an object or a version, no bypass of retention, no change to the bucket's settings, and no read
    of an older version: the stored result is read as the current object (section 7). A wildcard in an action could
    grant any of these, so none is allowed."""
    for statement in statements:
        for action in actions(statement):
            assert action not in FORBIDDEN, (statement["Sid"], action)
            assert not action.startswith(FORBIDDEN_PREFIXES), (statement["Sid"], action)
            assert "*" not in action, (statement["Sid"], action)


def test_the_record_prefix_is_the_tags(by_sid):
    """The locked writes go under the frozen code's version, and the one read of the record is its result's key."""
    assert resource_texts(by_sid["WriteTheRecord"]) == ["${RecordBucket.Arn}/" + f"{TAG}/*"]
    assert resource_texts(by_sid["ReadTheResult"]) == ["${RecordBucket.Arn}/" + RESULT_KEY]


def test_the_bucket_is_locked_versioned_private_kept_and_never_expires(resources):
    """Object Lock and versioning on, as the archive's bucket; no default retention, since each put under record-v1/
    sets its own and the markers and dry runs stay unlocked (section 4); all four public-access blocks; kept when the
    stack is deleted or the bucket replaced; no rule expires anything in it (section 7)."""
    bucket = resources["RecordBucket"]
    assert bucket["DeletionPolicy"] == "Retain"
    assert bucket["UpdateReplacePolicy"] == "Retain"
    props = bucket["Properties"]
    assert props["ObjectLockEnabled"] is True
    assert props["VersioningConfiguration"] == {"Status": "Enabled"}
    assert props["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True, "RestrictPublicBuckets": True}
    assert props["OwnershipControls"] == {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}
    assert props["BucketEncryption"] == {
        "ServerSideEncryptionConfiguration": [{"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}
    for absent in ("ObjectLockConfiguration", "LifecycleConfiguration"):
        assert absent not in props, absent
    assert set(props) == {"ObjectLockEnabled", "VersioningConfiguration", "PublicAccessBlockConfiguration",
                          "OwnershipControls", "BucketEncryption"}


def test_the_topic_emails_one_address(resources):
    """The pattern of the collector's and the publisher's topics: one email subscription, its address a deploy
    parameter (section 6)."""
    assert resources["RecordTopic"]["Properties"] == {
        "Subscription": [{"Protocol": "email", "Endpoint": {"Ref": "AlertEmail"}}]}


def test_no_import_and_no_export(template):
    """No stack depends on this one, and this one depends on none (section 7)."""
    assert "Fn::ImportValue" not in set(keys(template))
    for name, output in template["Outputs"].items():
        assert "Export" not in output, name


def test_the_outputs_name_the_bucket_the_function_and_the_topic(template):
    assert template["Outputs"] == {
        "RecordBucketName": {"Value": {"Ref": "RecordBucket"}},
        "RecordFunctionName": {"Value": {"Ref": "RecordFunction"}},
        "RecordTopicArn": {"Value": {"Ref": "RecordTopic"}},
    }


def test_this_start_is_after_the_models_last_possible_end(function):
    """02:20 UTC, at or after the model's 01:40 start plus its 900 s timeout (section 1). A longer model timeout fails
    this test until the schedule moves."""
    assert list(function["Events"]) == ["Nightly"]
    assert function["Events"]["Nightly"]["Type"] == "ScheduleV2"
    assert function["Events"]["Nightly"]["Properties"]["ScheduleExpression"] == "cron(20 2 * * ? *)"
    record, model = TEMPLATE.read_text(), (MODEL_STACK / "template.yaml").read_text()
    assert starts_after_the_models_end(record, model)
    assert model.count("      Timeout: 900\n") == 1
    assert not starts_after_the_models_end(record, model.replace("      Timeout: 900\n", "      Timeout: 2700\n"))
    with pytest.raises(ValueError, match="single integers"):
        starts_after_the_models_end(record.replace("cron(20 2 * * ? *)", "cron(20 2,14 * * ? *)"), model)


def test_the_schedule_starts_switched_off(template, function):
    param = template["Parameters"]["ScheduleState"]
    assert param["Default"] == "DISABLED" and sorted(param["AllowedValues"]) == ["DISABLED", "ENABLED"]
    assert function["Events"]["Nightly"]["Properties"]["State"] == {"Ref": "ScheduleState"}


def test_no_retries_and_a_short_event_age(function):
    """A failed night fails again the same way: the next night is the retry. A late copy of a night's event is dropped
    within the minute (section 1)."""
    assert function["EventInvokeConfig"] == {"MaximumRetryAttempts": 0, "MaximumEventAgeInSeconds": 60}
    assert function["Events"]["Nightly"]["Properties"]["RetryPolicy"] == {"MaximumRetryAttempts": 0}


def test_the_sizes(function):
    """Section 8: 3,008 MB, the default 512 MB /tmp and a 900 s timeout, on arm64; one run at a time (section 1)."""
    assert function["MemorySize"] == 3008
    assert function["EphemeralStorage"] == {"Size": 512}
    assert function["Timeout"] == 900
    assert function["Architectures"] == ["arm64"]
    assert function["Runtime"] == "python3.13"
    assert function["Handler"] == "recorder.handler.handler"
    assert function["CodeUri"] == "../src/"
    assert (STACK / function["CodeUri"]).resolve() == (ROOT / "src").resolve()
    module, name = function["Handler"].rsplit(".", 1)
    assert callable(getattr(importlib.import_module(module), name))
    assert function["ReservedConcurrentExecutions"] == 1


def test_the_runtime_changes_only_on_a_deploy(function):
    assert function["RuntimeManagementConfig"] == {"UpdateRuntimeOn": "FunctionUpdate"}


def test_logs_go_to_a_group_created_first(resources, function):
    assert function["LoggingConfig"]["LogGroup"] == {"Ref": "RecordLogs"}
    assert function["LoggingConfig"].get("LogFormat", "Text") == "Text"
    logs = resources["RecordLogs"]["Properties"]
    assert logs["LogGroupName"] == {"Fn::Sub": "/${AWS::StackName}/record"}
    assert logs["RetentionInDays"] == 30


def test_the_addresses_are_secrets_and_the_commit_a_commit(template, function):
    """The ping address and the email address are typed at the deploy prompt, never in a file; the commit is
    `git rev-parse HEAD`, as the handler checks it."""
    params = template["Parameters"]
    for name in ("HealthcheckUrl", "AlertEmail"):
        assert params[name].get("NoEcho") is True, name
        assert "Default" not in params[name], name
    assert params["HealthcheckUrl"]["MinLength"] == 20
    email = params["AlertEmail"]["AllowedPattern"]
    assert email == r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    assert re.fullmatch(email, "owner@example.invalid")
    assert not re.fullmatch(email, "owner") and not re.fullmatch(email, "own er@example.invalid")
    commit = params["Commit"]["AllowedPattern"]
    assert commit == "^[0-9a-f]{40}$"
    assert re.fullmatch(commit, "0123456789abcdef" * 2 + "01234567")
    assert not re.fullmatch(commit, "0123456789ABCDEF" * 2 + "01234567")
    assert not re.fullmatch(commit, "0123456789abcdef" * 2 + "0123456")
    assert [name for name, param in params.items() if "Default" in param] == ["ScheduleState"]


def test_the_function_reads_zone_data_from_its_layer(function):
    """PYTHONTZPATH="" makes zoneinfo skip the image's zone data and read the tzdata package (section 10)."""
    assert function["Environment"]["Variables"].get("PYTHONTZPATH") == ""


def test_the_environment_names_every_setting(template, function):
    """Every setting recorder.handler reads, each from a parameter or a resource of this stack."""
    assert set(template["Parameters"]) == {"ModelBucketName", "HealthcheckUrl", "AlertEmail", "Commit", "ScheduleState"}
    variables = function["Environment"]["Variables"]
    assert variables == {
        "MODEL_BUCKET": {"Ref": "ModelBucketName"},
        "RECORD_BUCKET": {"Ref": "RecordBucket"},
        "TOPIC_ARN": {"Ref": "RecordTopic"},
        "HEALTHCHECK_URL": {"Ref": "HealthcheckUrl"},
        "COMMIT": {"Ref": "Commit"},
        "PYTHONTZPATH": "",
    }
    from recorder import handler
    assert {*handler.SETTINGS, "HEALTHCHECK_URL"} <= set(variables)


def test_the_layer_is_duckdb_and_tzdata_for_python_3_13_on_arm64(resources, function):
    layer = resources["DuckDBLayer"]
    assert layer["Properties"]["ContentUri"] == "layer/"
    assert layer["Properties"]["CompatibleRuntimes"] == ["python3.13"]
    assert layer["Properties"]["CompatibleArchitectures"] == ["arm64"]
    assert layer["Metadata"] == {"BuildMethod": "python3.13", "BuildArchitecture": "arm64"}
    assert function["Layers"] == [{"Ref": "DuckDBLayer"}]
    assert [line.split("==")[0] for line in requirement_lines(LAYER)] == ["duckdb", "tzdata"]


def test_the_duckdb_pins_are_one():
    """The model fingerprint includes DuckDB's version (section 10): all three layers and CI install the same DuckDB."""
    record = pins(LAYER, "duckdb")
    assert len(record) == 1 and record[0].startswith("duckdb==")
    assert (record == pins(PUBLISH_STACK / "layer" / "requirements.txt", "duckdb")
            == pins(MODEL_STACK / "layer" / "requirements.txt", "duckdb") == pins(DEV, "duckdb"))


def test_tzdata_is_pinned_and_equal():
    """The zone data changes only by a deploy, and CI tests the release the layer ships; the model's layer carries
    none (section 10)."""
    layer = pins(LAYER, "tzdata")
    assert len(layer) == 1 and re.fullmatch(r"tzdata==\d+(\.\d+)*", layer[0]), layer
    assert layer == pins(PUBLISH_STACK / "layer" / "requirements.txt", "tzdata") == pins(DEV, "tzdata")


def test_the_folders_samconfig_names_the_record_stack():
    """A bare sam command typed in record-stack/ follows this file: it must aim at the record stack, in this project's
    region and profile, never another of the project's stacks."""
    config = tomllib.loads((STACK / "samconfig.toml").read_text())
    assert config == {
        "version": 0.1,
        "default": {
            "global": {"parameters": {
                "stack_name": "flights-archive-record", "region": "il-central-1", "profile": "flights-sam"}},
            "build": {"parameters": {"use_container": False}},
            "deploy": {"parameters": {
                "capabilities": "CAPABILITY_IAM", "confirm_changeset": True, "resolve_s3": True}},
        },
    }
    for folder, name in ((MODEL_STACK, "flights-archive-model"), (PUBLISH_STACK, "flights-archive-publish"),
                         (ROOT, "flights-archive")):
        other = tomllib.loads((folder / "samconfig.toml").read_text())
        assert other["default"]["global"]["parameters"]["stack_name"] == name, folder


def test_the_record_imports_with_zone_data_from_the_tzdata_package(tmp_path):
    """The frozen module reads zone data when it is imported (section 10). With PYTHONTZPATH="" zoneinfo has no system
    path, so it comes from the tzdata package alone: the re-test's start of tests/test_record.py, the next Israel
    midnight in UTC."""
    code = ("import zoneinfo\n"
            "from datetime import datetime\n"
            "import timeline.record\n"
            "print(zoneinfo.TZPATH)\n"
            "print(timeline.record.retest_start(datetime(2027, 1, 10, 23, 0)))\n")
    env = {**os.environ, "PYTHONTZPATH": "", "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    run = subprocess.run([sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True, text=True,
                         timeout=60)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["()", "2027-01-11 22:00:00"]
