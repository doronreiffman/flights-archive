"""The site bucket's S3 calls, and the in-memory bucket the publisher's tests use (docs/nightly-site.md, section 4,
"Upload")."""
import threading

import boto3
import pytest
from botocore.stub import Stubber

from nightly.bucket import Item
from publisher.bucket import MemorySiteBucket, S3SiteBucket
from publisher.site import CACHE_CONTROL, TYPES

NAME = "flights-archive-site-sitebucket-abc123"


@pytest.fixture
def s3():
    client = boto3.client("s3", region_name="il-central-1",
                          aws_access_key_id="test", aws_secret_access_key="test")
    with Stubber(client) as stub:
        yield S3SiteBucket(client, NAME), stub
        stub.assert_no_pending_responses()


def test_list_reads_every_page(s3):
    bucket, stub = s3
    assert bucket.name == NAME
    stub.add_response("list_objects_v2",
                      {"Contents": [{"Key": "day/2026-12-10.html", "Size": 3}, {"Key": "index.html", "Size": 4}],
                       "IsTruncated": True, "NextContinuationToken": "t"},
                      {"Bucket": NAME})
    stub.add_response("list_objects_v2", {"Contents": [{"Key": "style.css", "Size": 2}], "IsTruncated": False},
                      {"Bucket": NAME, "ContinuationToken": "t"})
    assert bucket.list() == [Item("day/2026-12-10.html", 3), Item("index.html", 4), Item("style.css", 2)]


def test_an_empty_bucket_lists_nothing(s3):
    bucket, stub = s3
    stub.add_response("list_objects_v2", {"IsTruncated": False, "KeyCount": 0}, {"Bucket": NAME})
    assert bucket.list() == []


def test_put_sends_the_type_and_the_cache_header(s3):
    bucket, stub = s3
    stub.add_response("put_object", {}, {"Bucket": NAME, "Key": "index.html", "Body": b"<p>front</p>",
                                         "ContentType": "text/html; charset=utf-8", "CacheControl": "max-age=300",
                                         "ChecksumAlgorithm": "SHA256"})
    bucket.put("index.html", b"<p>front</p>", TYPES[".html"], CACHE_CONTROL)


def test_delete_names_one_key(s3):
    bucket, stub = s3
    stub.add_response("delete_object", {}, {"Bucket": NAME, "Key": "day/2026-12-01.html"})
    bucket.delete("day/2026-12-01.html")


def test_the_memory_bucket_records_what_it_is_sent():
    given = {"index.html": b"old front", "gone.html": b"gone"}
    bucket = MemorySiteBucket(objects=given)
    assert bucket.name == "flights-archive-site-sitebucket-test"
    assert MemorySiteBucket("another").objects == {}

    # every object in key order, with its size; each put keeps its body and its two headers; a delete drops both
    assert bucket.list() == [Item("gone.html", 4), Item("index.html", 9)]
    bucket.put("style.css", b"body{}", "text/css; charset=utf-8", "max-age=300")
    bucket.put("index.html", b"front", "text/html; charset=utf-8", "max-age=300")
    bucket.put("gone.html", b"again", "text/html; charset=utf-8", "max-age=300")
    bucket.delete("gone.html")
    bucket.delete("gone.html")  # a missing key is deleted without an error, as S3 does
    assert bucket.objects == {"index.html": b"front", "style.css": b"body{}"}
    assert bucket.headers == {"style.css": ("text/css; charset=utf-8", "max-age=300"),
                              "index.html": ("text/html; charset=utf-8", "max-age=300")}
    assert "style.css" not in given  # the bucket keeps its own copy of what it was given
    assert bucket.list() == [Item("index.html", 5), Item("style.css", 6)]

    # every call, in order; a listing names no key
    assert bucket.ops == [("list", ""), ("put", "style.css"), ("put", "index.html"), ("put", "gone.html"),
                          ("delete", "gone.html"), ("delete", "gone.html"), ("list", "")]

    # a fail list raises once per call, first to last, and then lets the call through; a failed put changes nothing
    bucket.ops.clear()
    bucket.fail[("put", "search.js")] = [OSError("reset")]
    with pytest.raises(OSError, match="reset"):
        bucket.put("search.js", b"let a;", "text/javascript; charset=utf-8", "max-age=300")
    assert "search.js" not in bucket.objects and "search.js" not in bucket.headers
    bucket.put("search.js", b"let a;", "text/javascript; charset=utf-8", "max-age=300")
    assert bucket.objects["search.js"] == b"let a;"
    assert bucket.ops == [("put", "search.js")] * 2

    # a hook runs once, before its call, and is then removed
    seen = []
    bucket.hooks[("delete", "style.css")] = lambda: seen.append(sorted(bucket.objects))
    bucket.delete("style.css")
    bucket.put("style.css", b"body{}", "text/css; charset=utf-8", "max-age=300")
    bucket.delete("style.css")
    assert seen == [["index.html", "search.js", "style.css"]] and bucket.hooks == {}


def test_two_puts_reach_their_hooks_at_once():
    """Uploads run at once (the plan's UPLOAD_WORKERS, docs/nightly-site-plan.md, "What this plan decided"; the design
    leaves it to the plan): a hook runs outside the bucket's lock, so a put whose hook waits for another put does not
    hold that put up. Under the lock, the barrier breaks after its timeout."""
    bucket = MemorySiteBucket()
    both = threading.Barrier(2, timeout=5)
    keys = ("a.html", "b.html")
    for key in keys:
        bucket.hooks[("put", key)] = both.wait
    errors = []

    def put(key):
        try:
            bucket.put(key, b"x", "text/html; charset=utf-8", "max-age=300")
        except BaseException as err:  # noqa: BLE001 - reported by the assertion below
            errors.append(err)

    threads = [threading.Thread(target=put, args=(key,)) for key in keys]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)
    assert errors == []
    assert sorted(bucket.objects) == list(keys)
