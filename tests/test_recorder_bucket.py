"""The record bucket's calls (docs/nightly-record.md, section 4): the versions at exactly one key, the current object
with its version id, a write-once locked put; and the in-memory bucket the night's tests run on. Every text is made
up."""
import hashlib
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import ClientError
from botocore.response import StreamingBody
from botocore.stub import Stubber
from cfnlint.decode import decode

from collector.store import S3Store
from nightly.bucket import ConditionFailed, Item, S3Bucket
from recorder.bucket import (LOCK_DAYS, LOCK_MODE, MemoryRecordBucket, S3RecordBucket, Version, Versions,
                             retain_until)

TEMPLATE = Path(__file__).parent.parent / "template.yaml"
KEY = "record-v1/result.json"
BESIDE = "record-v1/result.json.bak"  # a hand's key that starts with KEY, so a listing by KEY's prefix holds it too
NOTE = "record-v1/nights/20261217T022031Z.json"
UNTIL = datetime(2036, 12, 14, 2, 20, 31, tzinfo=timezone.utc)


@pytest.fixture
def s3():
    client = boto3.client("s3", region_name="il-central-1",
                          aws_access_key_id="test", aws_secret_access_key="test")
    with Stubber(client) as stub:
        yield S3RecordBucket(client, "b"), stub
        stub.assert_no_pending_responses()


def body(data: bytes) -> StreamingBody:
    return StreamingBody(io.BytesIO(data), len(data))


def test_versions_reads_every_page_and_only_its_key(s3):
    """The key's history: v1 an object, v2 a delete marker, v3 an object on top. The second page also holds a
    version and a delete marker of a key beside it, which are not the key's."""
    bucket, stub = s3
    stub.add_response("list_object_versions",
                      {"Versions": [{"Key": KEY, "VersionId": "v3", "IsLatest": True}],
                       "DeleteMarkers": [{"Key": KEY, "VersionId": "v2", "IsLatest": False}],
                       "IsTruncated": True, "NextKeyMarker": KEY, "NextVersionIdMarker": "v2"},
                      {"Bucket": "b", "Prefix": KEY})
    stub.add_response("list_object_versions",
                      {"Versions": [{"Key": KEY, "VersionId": "v1", "IsLatest": False},
                                    {"Key": BESIDE, "VersionId": "b2", "IsLatest": True}],
                       "DeleteMarkers": [{"Key": BESIDE, "VersionId": "b1", "IsLatest": False}],
                       "IsTruncated": False},
                      {"Bucket": "b", "Prefix": KEY, "KeyMarker": KEY, "VersionIdMarker": "v2"})
    assert bucket.versions(KEY) == Versions(("v3", "v1"), ("v2",))


def test_versions_of_a_key_never_written_is_empty(s3):
    bucket, stub = s3
    stub.add_response("list_object_versions", {"IsTruncated": False, "Name": "b", "Prefix": KEY},
                      {"Bucket": "b", "Prefix": KEY})
    assert bucket.versions(KEY) == Versions((), ())


def test_read_current_gives_the_body_and_its_version_id(s3):
    """No version id is asked for: the current version is read with s3:GetObject alone (design, section 7)."""
    bucket, stub = s3
    stub.add_response("get_object", {"Body": body(b'{"made": "up"}'), "VersionId": "v3"},
                      {"Bucket": "b", "Key": KEY, "ChecksumMode": "ENABLED"})
    assert bucket.read_current(KEY) == (b'{"made": "up"}', "v3")


@pytest.mark.parametrize("code", ["NoSuchKey", "404"])
def test_read_current_of_no_current_object_is_none(s3, code):
    """A key never written, or one whose current version is a delete marker: "Amazon S3 behaves as if the object was
    deleted" (botocore's S3 model, GetObject)."""
    bucket, stub = s3
    stub.add_client_error("get_object", service_error_code=code, http_status_code=404,
                          expected_params={"Bucket": "b", "Key": KEY, "ChecksumMode": "ENABLED"})
    assert bucket.read_current(KEY) is None


def test_read_current_does_not_hide_other_errors(s3):
    bucket, stub = s3
    stub.add_client_error("get_object", service_error_code="AccessDenied", http_status_code=403)
    with pytest.raises(ClientError, match="AccessDenied"):
        bucket.read_current(KEY)


def test_put_locked_sends_the_condition_the_lock_and_the_checksum(s3):
    bucket, stub = s3
    sent = {"Bucket": "b", "Key": NOTE, "Body": b'{"made": "up"}', "ContentType": "application/json",
            "IfNoneMatch": "*", "ObjectLockMode": "GOVERNANCE", "ObjectLockRetainUntilDate": UNTIL,
            "ChecksumAlgorithm": "SHA256"}
    named = {"note": NOTE, "model-build-id": "20261217T014003Z-1a2b3c4d", "commit": "0123abcd"}
    stub.add_response("put_object", {"VersionId": "n1"}, sent)
    stub.add_response("put_object", {"VersionId": "r1"}, sent | {"Key": KEY, "Metadata": named})
    assert bucket.put_locked(NOTE, b'{"made": "up"}', UNTIL) == "n1"
    assert bucket.put_locked(KEY, b'{"made": "up"}', UNTIL, named) == "r1"


@pytest.mark.parametrize("code, status", [("PreconditionFailed", 412), ("ConditionalRequestConflict", 409)])
def test_a_refused_locked_put_is_condition_failed(s3, code, status):
    bucket, stub = s3
    stub.add_client_error("put_object", service_error_code=code, http_status_code=status)
    with pytest.raises(ConditionFailed, match=KEY) as refused:
        bucket.put_locked(KEY, b"{}", UNTIL)
    assert isinstance(refused.value.__cause__, ClientError)


def test_other_locked_put_errors_are_not_hidden(s3):
    bucket, stub = s3
    stub.add_client_error("put_object", service_error_code="AccessDenied", http_status_code=403)
    with pytest.raises(ClientError, match="AccessDenied"):
        bucket.put_locked(KEY, b"{}", UNTIL)


def test_put_new_is_the_model_functions():
    """Every write in this bucket carries the model function's put condition, If-None-Match (design, section 4)."""
    assert S3RecordBucket.put_new is S3Bucket.put_new


def test_retain_until_is_3650_days_on():
    now = datetime(2026, 12, 17, 2, 20, 31, tzinfo=timezone.utc)
    assert retain_until(now) == datetime(2036, 12, 14, 2, 20, 31, tzinfo=timezone.utc)
    for wrong in (now.replace(tzinfo=None), now.astimezone(timezone(timedelta(hours=2)))):
        with pytest.raises(ValueError, match="UTC"):
            retain_until(wrong)


def test_the_lock_is_the_archives():
    """The archive's own mode and length (design, section 4, "The lock")."""
    template, matches = decode(str(TEMPLATE))
    assert not matches, matches
    assert LOCK_DAYS == template["Parameters"]["RetentionDays"]["Default"]
    assert LOCK_MODE == S3Store(None, "b", 1).lock_mode


def test_the_memory_bucket_answers_as_a_versioned_locked_bucket():
    bucket = MemoryRecordBucket()
    assert bucket.name == "flights-archive-record-recordbucket-test"
    assert MemoryRecordBucket("other").name == "other"

    # nothing written: no versions and no current object
    assert bucket.versions(KEY) == Versions((), ())
    assert bucket.read_current(KEY) is None

    # a locked put keeps its lock and metadata; a second write to the key is refused, and nothing changes
    assert bucket.put_locked(KEY, b"first", UNTIL, {"note": NOTE}) == "v1"
    with pytest.raises(ConditionFailed, match=KEY):
        bucket.put_new(KEY, b"second")
    with pytest.raises(ConditionFailed, match=KEY):
        bucket.put_locked(KEY, b"second", UNTIL)
    assert bucket.history[KEY] == [Version("v1", b"first", ("GOVERNANCE", UNTIL), {"note": NOTE})]
    assert bucket.versions(KEY) == Versions(("v1",), ())
    assert bucket.read_current(KEY) == (b"first", "v1")

    # a hand's plain upload: a new version on top, with no lock; the locked one stays beneath
    bucket.hand_put(KEY, b"by hand")
    assert bucket.versions(KEY) == Versions(("v2", "v1"), ())
    assert bucket.read_current(KEY) == (b"by hand", "v2")
    assert bucket.history[KEY][-1] == Version("v2", b"by hand", None, {})

    # a hand's plain delete: a delete marker on top; no current object, so a conditional put succeeds again
    bucket.hand_delete(KEY)
    assert bucket.versions(KEY) == Versions(("v2", "v1"), ("v3",))
    assert bucket.read_current(KEY) is None
    bucket.put_new(KEY, b"after the marker")
    assert bucket.read_current(KEY) == (b"after the marker", "v4")
    assert bucket.history[KEY][-1] == Version("v4", b"after the marker", None, {})

    # a delete of a key never written puts a marker there too ("If bucket versioning is enabled, the operation inserts
    # a delete marker", botocore's S3 model, DeleteObject), and a locked put over a marker writes
    bucket.hand_delete(NOTE)
    assert bucket.versions(NOTE) == Versions((), ("v5",))
    assert bucket.read_current(NOTE) is None
    assert bucket.put_locked(NOTE, b"night", UNTIL) == "v6"
    assert bucket.history[NOTE] == [Version("v5", None, None, {}), Version("v6", b"night", ("GOVERNANCE", UNTIL), {})]

    # list and read see the current objects only; read gives the ETag S3 gives an SSE-S3 object put in one part,
    # the MD5 of its body (botocore's S3 model, Object.ETag)
    bucket.hand_put("state/told-gate.json", b"{}")
    bucket.hand_delete("state/told-gate.json")
    assert bucket.list("record-v1/") == [Item(NOTE, 5), Item(KEY, 16)]
    assert bucket.list("state/") == []
    assert bucket.read(NOTE) == (b"night", '"' + hashlib.md5(b"night").hexdigest() + '"')
    assert bucket.read("state/told-gate.json") is None

    # every call the code made, in order; a hand's upload and delete are not among them
    assert bucket.ops == [("versions", KEY), ("read_current", KEY), ("put_locked", KEY), ("put_new", KEY),
                          ("put_locked", KEY), ("versions", KEY), ("read_current", KEY),
                          ("versions", KEY), ("read_current", KEY),
                          ("versions", KEY), ("read_current", KEY), ("put_new", KEY), ("read_current", KEY),
                          ("versions", NOTE), ("read_current", NOTE), ("put_locked", NOTE),
                          ("list", "record-v1/"), ("list", "state/"), ("read", NOTE), ("read", "state/told-gate.json")]

    # a fail list raises once per call, first to last, writes nothing, and then lets the call through
    bucket.ops.clear()
    other = "record-v1/nights/20261218T022031Z.json"
    bucket.fail[("put_locked", other)] = [OSError("reset"), OSError("again")]
    with pytest.raises(OSError, match="reset"):
        bucket.put_locked(other, b"x", UNTIL)
    with pytest.raises(OSError, match="again"):
        bucket.put_locked(other, b"x", UNTIL)
    assert other not in bucket.history
    assert bucket.put_locked(other, b"x", UNTIL) == "v9"
    assert bucket.ops == [("put_locked", other)] * 3

    # a hook runs once, before its call: here a hand writes between the listing and the read
    runs = []

    def a_hand_writes():
        runs.append("hook")
        bucket.hand_put(KEY, b"raced")

    bucket.hooks[("read_current", KEY)] = a_hand_writes
    assert bucket.read_current(KEY) == (b"raced", "v10")
    assert bucket.read_current(KEY) == (b"raced", "v10")
    assert runs == ["hook"] and bucket.hooks == {}
