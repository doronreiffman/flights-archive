"""The S3 calls the nightly publish makes on the site bucket, and an in-memory bucket that answers as S3 does, for the
tests (docs/nightly-site.md, section 4, "Upload").

Each file goes with the content type and the cache header its caller gives; publisher.site holds both.
"""
from __future__ import annotations

import threading
from typing import Callable, Protocol

from nightly.bucket import Item


class SiteBucket(Protocol):
    name: str

    def list(self) -> list[Item]: ...  # every object, in key order
    def put(self, key: str, body: bytes, content_type: str, cache_control: str) -> None: ...
    def delete(self, key: str) -> None: ...


class S3SiteBucket:
    """The protocol on a boto3 S3 client."""

    def __init__(self, client, name: str):
        self.client = client
        self.name = name

    def list(self) -> list[Item]:
        args = {"Bucket": self.name}
        items = []
        while True:
            page = self.client.list_objects_v2(**args)
            items += [Item(obj["Key"], obj["Size"]) for obj in page.get("Contents", [])]
            if not page.get("IsTruncated"):
                break
            args["ContinuationToken"] = page["NextContinuationToken"]
        return sorted(items)

    def put(self, key: str, body: bytes, content_type: str, cache_control: str) -> None:
        self.client.put_object(Bucket=self.name, Key=key, Body=body,
                               ContentType=content_type,
                               CacheControl=cache_control,
                               ChecksumAlgorithm="SHA256")

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.name, Key=key)


class MemorySiteBucket:
    """The protocol in memory, for tests. It records what each call sends, and lets a test fail a call or run
    something just before one. Uploads run at once, so one lock guards every change. A hook runs outside it: a hook
    that waits for another upload (a test's barrier) would otherwise hold that upload up, and the two would wait for
    each other."""

    def __init__(self, name: str = "flights-archive-site-sitebucket-test", objects: dict[str, bytes] | None = None):
        self.name = name
        self.objects: dict[str, bytes] = dict(objects or {})
        self.headers: dict[str, tuple[str, str]] = {}  # (content type, cache control) of each key put and not deleted
        self.ops: list[tuple[str, str]] = []  # (operation, key, or "" for a listing) for each call, in order
        self.fail: dict[tuple[str, str], list[BaseException]] = {}  # each call raises, and removes, the first
        self.hooks: dict[tuple[str, str], Callable[[], None]] = {}  # called once, then removed, before the call
        self._lock = threading.Lock()

    def _call(self, op: str, key: str) -> None:
        with self._lock:
            self.ops.append((op, key))
            hook = self.hooks.pop((op, key), None)
        if hook is not None:
            hook()
        with self._lock:
            errors = self.fail.get((op, key))
            if errors:
                raise errors.pop(0)

    def list(self) -> list[Item]:
        self._call("list", "")
        with self._lock:
            return [Item(key, len(self.objects[key])) for key in sorted(self.objects)]

    def put(self, key: str, body: bytes, content_type: str, cache_control: str) -> None:
        self._call("put", key)
        with self._lock:
            self.objects[key] = body
            self.headers[key] = (content_type, cache_control)

    def delete(self, key: str) -> None:
        self._call("delete", key)
        with self._lock:
            self.objects.pop(key, None)
            self.headers.pop(key, None)
