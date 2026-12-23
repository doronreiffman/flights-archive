"""Pin the nightly site publish's stack (docs/nightly-site.md, sections 1, 5, 6, 8 and 10).

cfn-lint checks that publish-stack/template.yaml is valid; it does not catch a permission, a size or a schedule quietly
changed, so the design's settings are asserted here: the permissions table by Sid, the state bucket kept and never
expired, the start after the model's last possible end, the layer's DuckDB and tzdata pins, the folder's own
samconfig.toml, and Israel time read from the tzdata package with the system's zone data switched off.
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

ROOT = Path(__file__).parent.parent
STACK = ROOT / "publish-stack"
TEMPLATE = STACK / "template.yaml"
LAYER = STACK / "layer" / "requirements.txt"
MODEL_STACK = ROOT / "model-stack"
DEV = ROOT / "requirements-dev.txt"

ARCHIVE = "flights-archive-archivebucket-onpwo5ns74tw"  # the collector's locked bucket: never a parameter's value
DELETES = {"s3:*", "*"}  # with any action starting s3:Delete
# The design's table (section 5), with the dry runs put only (the owner's call, 2026-12-10): Sid -> (Action, Resource).
PERMISSIONS = {
    "ReadTheModel": (
        "s3:GetObject",
        [{"Fn::Sub": "arn:aws:s3:::${ModelBucketName}/latest.json"},
         {"Fn::Sub": "arn:aws:s3:::${ModelBucketName}/models/*"}]),
    "WriteTheSite": (["s3:PutObject", "s3:DeleteObject"], {"Fn::Sub": "arn:aws:s3:::${SiteBucketName}/*"}),
    "ListTheSite": ("s3:ListBucket", {"Fn::Sub": "arn:aws:s3:::${SiteBucketName}"}),
    "KeepTheState": (["s3:GetObject", "s3:PutObject"], {"Fn::Sub": "${StateBucket.Arn}/state/*"}),
    "WriteTheDryRuns": ("s3:PutObject", {"Fn::Sub": "${StateBucket.Arn}/dry-run/*"}),
    "WriteTheNotes": ("s3:PutObject", {"Fn::Sub": "${StateBucket.Arn}/published/*"}),
    # the forecast model's stored files (docs/forecast-model.md, "Where it runs"): read back every night, never deleted
    "KeepTheForecast": (
        ["s3:GetObject", "s3:PutObject"],
        [{"Fn::Sub": "${StateBucket.Arn}/weather/*"}, {"Fn::Sub": "${StateBucket.Arn}/chances/*"}]),
    "ListTheState": ("s3:ListBucket", {"Fn::GetAtt": ["StateBucket", "Arn"]}),
    "SendTheEmail": ("sns:Publish", {"Ref": "PublishTopic"}),
}
CRON = re.compile(r"cron\((\d+) (\d+) \* \* \? \*\)")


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
    return resources["PublishFunction"]["Properties"]


@pytest.fixture(scope="module")
def statements(function):
    [policy] = function["Policies"]
    return policy["Statement"]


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


def grants(statements, name):
    """(action, resource) for every statement whose resources name `name`."""
    return {(action, text) for s in statements for text in resource_texts(s) if name in text for action in actions(s)}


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


def start_seconds(function):
    """The nightly event's start in seconds after midnight UTC, from cron(M H * * ? *) with single integers; ValueError
    for any other schedule, which this test cannot hold against the model's end."""
    props = function["Events"]["Nightly"]["Properties"]
    if "ScheduleExpressionTimezone" in props:
        raise ValueError(f"a schedule in {props['ScheduleExpressionTimezone']}, not UTC")
    match = CRON.fullmatch(props["ScheduleExpression"])
    if not match:
        raise ValueError(f"not cron(M H * * ? *) with single integers: {props['ScheduleExpression']}")
    minute, hour = (int(group) for group in match.groups())
    return hour * 3600 + minute * 60


def starts_after_the_models_end(publish_text, model_text):
    """Whether the publish starts at or after the model's start plus its timeout, read from the two templates."""
    publish, publish_matches = decode_str(publish_text)
    model, model_matches = decode_str(model_text)
    assert not publish_matches and not model_matches, (publish_matches, model_matches)
    model_function = model["Resources"]["ModelFunction"]["Properties"]
    return (start_seconds(publish["Resources"]["PublishFunction"]["Properties"])
            >= start_seconds(model_function) + model_function["Timeout"])


def test_only_the_five_expected_resources(template, resources):
    assert template["Transform"] == "AWS::Serverless-2016-10-31"
    assert "docs/nightly-site.md" in template["Description"]
    assert "separate" in template["Description"].lower()
    assert {name: r["Type"] for name, r in resources.items()} == {
        "StateBucket": "AWS::S3::Bucket",
        "PublishTopic": "AWS::SNS::Topic",
        "DuckDBLayer": "AWS::Serverless::LayerVersion",
        "PublishFunction": "AWS::Serverless::Function",
        "PublishLogs": "AWS::Logs::LogGroup",
    }


def test_no_statement_names_the_archive_or_cloudfront(template, function, statements):
    """The function's hold is the model, site and state buckets and its topic: never the collector's archive, and never
    CloudFront, whose cache the hand upload clears and this night does not (section 5)."""
    policies = json.dumps(function["Policies"]).lower()
    assert "archivebucket" not in policies
    assert "cloudfront" not in policies
    for statement in statements:
        for text in resource_texts(statement):
            assert text != "*" and not text.startswith("arn:aws:s3:::*"), (statement["Sid"], text)
    assert not [name for name in template["Parameters"] if "archive" in name.lower()]
    assert "archivebucket" not in json.dumps(template["Parameters"]).lower()


def test_the_bucket_parameters_take_only_the_model_and_site_buckets(template):
    """CloudFormation refuses a name outside each pattern, so neither parameter can be given the archive."""
    params = template["Parameters"]
    model, site = params["ModelBucketName"]["AllowedPattern"], params["SiteBucketName"]["AllowedPattern"]
    assert model == "^flights-archive-model-modelbucket-[a-z0-9]+$"
    assert site == "^flights-archive-site-sitebucket-[a-z0-9]+$"
    assert re.fullmatch(model, "flights-archive-model-modelbucket-0p4dvw1b3qv7")  # the live model bucket's name
    assert not re.fullmatch(model, ARCHIVE) and not re.fullmatch(site, ARCHIVE)
    assert not re.fullmatch(model, "flights-archive-site-sitebucket-abc")
    from publisher import upload
    assert re.fullmatch(site, upload.BUCKET_PREFIX + "abc123")  # the upload's own guard agrees


def test_the_site_bucket_is_put_delete_and_list(statements):
    assert grants(statements, "${SiteBucketName}") == {
        ("s3:PutObject", "arn:aws:s3:::${SiteBucketName}/*"),
        ("s3:DeleteObject", "arn:aws:s3:::${SiteBucketName}/*"),
        ("s3:ListBucket", "arn:aws:s3:::${SiteBucketName}"),
    }


def test_the_model_bucket_is_read_only_on_the_pointer_and_the_builds(statements):
    """Read latest.json once and the keys it names; never list (a missing pointer then answers 403, no model)."""
    assert grants(statements, "${ModelBucketName}") == {
        ("s3:GetObject", "arn:aws:s3:::${ModelBucketName}/latest.json"),
        ("s3:GetObject", "arn:aws:s3:::${ModelBucketName}/models/*"),
    }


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


def test_the_notes_are_put_only_and_nothing_deletes_from_the_state_bucket(statements):
    """The dated notes are written once and kept: the role can put one, never read it back or delete it (section 5)."""
    notes = [s for s in statements if any("/published/" in text for text in resource_texts(s))]
    assert notes, "the function must write the dated notes"
    for statement in notes:
        assert actions(statement) == {"s3:PutObject"}, statement["Sid"]
    state = [s for s in statements if any("StateBucket" in text for text in resource_texts(s))]
    assert len(state) == 5
    for statement in state:
        assert not {a for a in actions(statement) if a.startswith("s3:Delete") or a in DELETES}, statement["Sid"]


def test_the_state_bucket_is_private_kept_and_never_expires(resources):
    """All four public-access blocks; kept when the stack is deleted or the bucket replaced; no rule expires a note."""
    bucket = resources["StateBucket"]
    assert bucket["DeletionPolicy"] == "Retain"
    assert bucket["UpdateReplacePolicy"] == "Retain"
    props = bucket["Properties"]
    assert props["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True, "BlockPublicPolicy": True, "IgnorePublicAcls": True, "RestrictPublicBuckets": True}
    assert props["OwnershipControls"] == {"Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]}
    assert props["BucketEncryption"] == {
        "ServerSideEncryptionConfiguration": [{"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}
    for absent in ("LifecycleConfiguration", "VersioningConfiguration", "ObjectLockEnabled", "ObjectLockConfiguration"):
        assert absent not in props, absent
    assert set(props) == {"PublicAccessBlockConfiguration", "OwnershipControls", "BucketEncryption"}


def test_the_topic_emails_one_address(resources):
    """The collector's AlertTopic pattern: one email subscription, its address a deploy parameter (section 8)."""
    assert resources["PublishTopic"]["Properties"] == {
        "Subscription": [{"Protocol": "email", "Endpoint": {"Ref": "AlertEmail"}}]}


def test_no_import_and_no_export(template):
    """No stack depends on this one, and this one depends on none (section 5)."""
    assert "Fn::ImportValue" not in set(keys(template))
    for name, output in template["Outputs"].items():
        assert "Export" not in output, name


def test_the_outputs_name_the_bucket_the_function_and_the_topic(template):
    assert template["Outputs"] == {
        "StateBucketName": {"Value": {"Ref": "StateBucket"}},
        "PublishFunctionName": {"Value": {"Ref": "PublishFunction"}},
        "PublishTopicArn": {"Value": {"Ref": "PublishTopic"}},
    }


def test_this_start_is_after_the_models_last_possible_end(function):
    """02:00 UTC, at or after the model's 01:40 start plus its 900 s timeout (section 1). A longer model timeout fails
    this test until the schedule moves."""
    assert list(function["Events"]) == ["Nightly"]
    assert function["Events"]["Nightly"]["Type"] == "ScheduleV2"
    assert function["Events"]["Nightly"]["Properties"]["ScheduleExpression"] == "cron(0 2 * * ? *)"
    publish, model = TEMPLATE.read_text(), (MODEL_STACK / "template.yaml").read_text()
    assert starts_after_the_models_end(publish, model)
    assert model.count("      Timeout: 900\n") == 1
    assert not starts_after_the_models_end(publish, model.replace("      Timeout: 900\n", "      Timeout: 1500\n"))
    with pytest.raises(ValueError, match="single integers"):
        starts_after_the_models_end(publish.replace("cron(0 2 * * ? *)", "cron(0 2,14 * * ? *)"), model)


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
    """Section 6: 3,008 MB, the default 512 MB /tmp and a 900 s timeout, on arm64; one run at a time (section 1)."""
    assert function["MemorySize"] == 3008
    assert function["EphemeralStorage"] == {"Size": 512}
    assert function["Timeout"] == 900
    assert function["Architectures"] == ["arm64"]
    assert function["Runtime"] == "python3.13"
    assert function["Handler"] == "publisher.handler.handler"
    assert function["CodeUri"] == "../src/"
    assert (STACK / function["CodeUri"]).resolve() == (ROOT / "src").resolve()
    module, name = function["Handler"].rsplit(".", 1)
    assert callable(getattr(importlib.import_module(module), name))
    assert function["ReservedConcurrentExecutions"] == 1


def test_the_runtime_changes_only_on_a_deploy(function):
    assert function["RuntimeManagementConfig"] == {"UpdateRuntimeOn": "FunctionUpdate"}


def test_logs_go_to_a_group_created_first(resources, function):
    assert function["LoggingConfig"]["LogGroup"] == {"Ref": "PublishLogs"}
    assert function["LoggingConfig"].get("LogFormat", "Text") == "Text"
    logs = resources["PublishLogs"]["Properties"]
    assert logs["LogGroupName"] == {"Fn::Sub": "/${AWS::StackName}/publish"}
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
    """Every setting publisher.handler reads, each from a parameter or a resource of this stack."""
    assert set(template["Parameters"]) == {
        "ModelBucketName", "SiteBucketName", "HealthcheckUrl", "AlertEmail", "Commit", "ScheduleState"}
    variables = function["Environment"]["Variables"]
    assert variables == {
        "MODEL_BUCKET": {"Ref": "ModelBucketName"},
        "SITE_BUCKET": {"Ref": "SiteBucketName"},
        "STATE_BUCKET": {"Ref": "StateBucket"},
        "TOPIC_ARN": {"Ref": "PublishTopic"},
        "HEALTHCHECK_URL": {"Ref": "HealthcheckUrl"},
        "COMMIT": {"Ref": "Commit"},
        "PYTHONTZPATH": "",
    }
    from publisher import handler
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
    """The model fingerprint includes DuckDB's version (section 10): both layers and CI install the same DuckDB."""
    publish = pins(LAYER, "duckdb")
    assert len(publish) == 1 and publish[0].startswith("duckdb==")
    assert publish == pins(MODEL_STACK / "layer" / "requirements.txt", "duckdb") == pins(DEV, "duckdb")


def test_tzdata_is_pinned_and_equal():
    """The zone data changes only by a deploy, and CI tests the release the layer ships."""
    layer = pins(LAYER, "tzdata")
    assert len(layer) == 1 and re.fullmatch(r"tzdata==\d+(\.\d+)*", layer[0]), layer
    assert layer == pins(DEV, "tzdata")


def test_the_folders_samconfig_names_the_publish_stack():
    """A bare sam command typed in publish-stack/ follows this file: it must aim at the publish stack, in this
    project's region and profile, never the model's or the collector's."""
    config = tomllib.loads((STACK / "samconfig.toml").read_text())
    assert config == {
        "version": 0.1,
        "default": {
            "global": {"parameters": {
                "stack_name": "flights-archive-publish", "region": "il-central-1", "profile": "flights-sam"}},
            "build": {"parameters": {"use_container": False}},
            "deploy": {"parameters": {
                "capabilities": "CAPABILITY_IAM", "confirm_changeset": True, "resolve_s3": True}},
        },
    }
    model = tomllib.loads((MODEL_STACK / "samconfig.toml").read_text())
    assert model["default"]["global"]["parameters"]["stack_name"] == "flights-archive-model"
    root = tomllib.loads((ROOT / "samconfig.toml").read_text())
    assert root["default"]["global"]["parameters"]["stack_name"] == "flights-archive"


def test_the_site_reads_israel_time_from_the_tzdata_package(tmp_path):
    """With PYTHONTZPATH="" zoneinfo has no system path, so Israel time comes from the tzdata package alone: both
    sides of the 2026-10-25 fall-back hour, as this Mac's own zone data gave them on 2026-12-10."""
    code = ("import zoneinfo\n"
            "from datetime import datetime\n"
            "from timeline.words import il_time\n"
            "print(zoneinfo.TZPATH)\n"
            "print(il_time(datetime(2026, 10, 24, 22, 0)))\n"
            "print(il_time(datetime(2026, 10, 25, 0, 0)))\n")
    env = {**os.environ, "PYTHONTZPATH": "", "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
    run = subprocess.run([sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True, text=True,
                         timeout=60)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["()", "2026-10-25 01:00:00+03:00", "2026-10-25 02:00:00+02:00"]
