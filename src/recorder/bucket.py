"""The S3 calls the nightly record makes on its own bucket, and an in-memory bucket that answers as a versioned, locked
S3 bucket does, for the tests (docs/nightly-record.md, section 4).

Every write is conditional: `put_new` is the model function's, `If-None-Match: *`; `put_locked` sends the same condition
with the archive's lock. A lock does not stop a person's plain upload or delete from putting a new version or a delete
marker on top, and either fools a read of the current object alone. So the night lists the versions at the result's
exact key, and reads the current object with the version id and the metadata S3 returns with it.
"""
from __future__ import annotations

import hashlib
import itertools
from datetime import datetime, timedelta
from typing import Callable, NamedTuple, Protocol

from botocore.exceptions import ClientError

from nightly.bucket import CONDITION_CODES, MISSING_CODES, ConditionFailed, Item, S3Bucket

# The archive's own lock, mode and length (template.yaml, RetentionDays; src/collector/store.py, S3Store).
LOCK_MODE = "GOVERNANCE"
LOCK_DAYS = 3650


class Versions(NamedTuple):
    """The version ids at exactly one key, in the order listed: its objects, and its delete markers."""
    versions: tuple[str, ...]
    delete_markers: tuple[str, ...]


class Current(NamedTuple):
    """The current object at a key, all from one read: its bytes, its version id, and its user metadata (S3 gives the
    names in lower case; empty when it has none)."""
    body: bytes
    version_id: str
    metadata: dict[str, str]


class RecordBucket(Protocol):
    name: str

    def versions(self, key: str) -> Versions: ...
    def read_current(self, key: str) -> Current | None: ...  # None: no current object, or a delete marker on top
    def put_new(self, key: str, body: bytes) -> None: ...  # write-once, unlocked: ConditionFailed when refused
    def put_locked(self, key: str, body: bytes, retain_until: datetime,
                   metadata: dict[str, str] | None = None) -> str: ...  # write-once and locked; the new version id


def retain_until(now: datetime) -> datetime:
    """The date a lock set at `now` holds to: LOCK_DAYS on. ValueError unless `now` is timezone-aware UTC."""
    if now.utcoffset() != timedelta(0):
        raise ValueError(f"{now!r} is not a timezone-aware UTC time")
    return now + timedelta(days=LOCK_DAYS)


def _code(err: ClientError) -> str | None:
    return err.response.get("Error", {}).get("Code")


def _ids_at(key: str, entries: list[dict]) -> list[str]:
    """The version ids of the entries at exactly `key`: a listing by prefix also holds every key that begins with it."""
    return [entry["VersionId"] for entry in entries if entry["Key"] == key]


class S3RecordBucket(S3Bucket):
    """The protocol on a boto3 S3 client: the model function's S3Bucket, its put_new as it is, and three calls more."""

    def versions(self, key: str) -> Versions:
        args = {"Bucket": self.name, "Prefix": key}
        versions, markers = [], []
        while True:
            page = self.client.list_object_versions(**args)
            versions += _ids_at(key, page.get("Versions", []))
            markers += _ids_at(key, page.get("DeleteMarkers", []))
            if not page.get("IsTruncated"):
                break
            args["KeyMarker"] = page["NextKeyMarker"]
            args["VersionIdMarker"] = page["NextVersionIdMarker"]
        return Versions(tuple(versions), tuple(markers))

    def read_current(self, key: str) -> Current | None:
        try:
            obj = self.client.get_object(Bucket=self.name, Key=key, ChecksumMode="ENABLED")
        except ClientError as err:
            if _code(err) in MISSING_CODES:
                return None
            raise
        # The metadata comes in the reply's x-amz-meta- headers (botocore's S3 model, GetObject's output, Metadata)
        return Current(obj["Body"].read(), obj["VersionId"], dict(obj.get("Metadata", {})))

    def put_locked(self, key: str, body: bytes, retain_until: datetime,
                   metadata: dict[str, str] | None = None) -> str:
        named = {} if metadata is None else {"Metadata": metadata}
        try:
            reply = self.client.put_object(Bucket=self.name, Key=key, Body=body, ContentType="application/json",
                                           IfNoneMatch="*", ObjectLockMode=LOCK_MODE,
                                           ObjectLockRetainUntilDate=retain_until, ChecksumAlgorithm="SHA256",
                                           **named)
        except ClientError as err:
            if _code(err) in CONDITION_CODES:
                raise ConditionFailed(f"{key}: {_code(err)}") from err
            raise
        return reply["VersionId"]


class Version(NamedTuple):
    version_id: str
    body: bytes | None  # None: a delete marker
    lock: tuple[str, datetime] | None  # (mode, retain until), or None: not locked
    metadata: dict[str, str]


class MemoryRecordBucket:
    """The protocol in memory, for tests: each key's history of versions and delete markers, with each version's lock
    and metadata. It refuses what S3 refuses, lets a test fail a call or run something just before one, and lets a
    test act as a person would, with a plain upload or a plain delete."""

    def __init__(self, name: str = "flights-archive-record-recordbucket-test"):
        self.name = name
        self.history: dict[str, list[Version]] = {}  # each key's versions and delete markers, oldest first
        self.ops: list[tuple[str, str]] = []  # (operation, key or prefix) for each call, in order
        self.fail: dict[tuple[str, str], list[BaseException]] = {}  # each call raises, and removes, the first
        self.hooks: dict[tuple[str, str], Callable[[], None]] = {}  # called once, then removed, before the call
        self._ids = itertools.count(1)  # one counter for every key: "v1", "v2", ...

    def _call(self, op: str, key: str) -> None:
        self.ops.append((op, key))
        hook = self.hooks.pop((op, key), None)
        if hook is not None:
            hook()
        errors = self.fail.get((op, key))
        if errors:
            raise errors.pop(0)

    def _add(self, key: str, body: bytes | None, lock: tuple[str, datetime] | None = None,
             metadata: dict[str, str] | None = None) -> str:
        version_id = f"v{next(self._ids)}"
        self.history.setdefault(key, []).append(Version(version_id, body, lock, dict(metadata or {})))
        return version_id

    def _current(self, key: str) -> Version | None:
        """The key's newest entry, or None when it has none or the newest is a delete marker: what a read without a
        version id finds."""
        entries = self.history.get(key, [])
        return entries[-1] if entries and entries[-1].body is not None else None

    def _put(self, op: str, key: str, body: bytes, lock: tuple[str, datetime] | None,
             metadata: dict[str, str] | None) -> str:
        self._call(op, key)
        # S3 on If-None-Match in a versioned bucket (design, section 4): "if there's no current object version with the
        # same name, or if the current object version is a delete marker, the write operation succeeds. Otherwise, it
        # results in a failed write operation with a 412 Precondition Failed response."
        if self._current(key) is not None:
            raise ConditionFailed(f"{key}: PreconditionFailed")
        return self._add(key, body, lock, metadata)

    def versions(self, key: str) -> Versions:
        self._call("versions", key)
        newest_first = self.history.get(key, [])[::-1]
        return Versions(tuple(v.version_id for v in newest_first if v.body is not None),
                        tuple(v.version_id for v in newest_first if v.body is None))

    def read_current(self, key: str) -> Current | None:
        self._call("read_current", key)
        current = self._current(key)
        return None if current is None else Current(current.body, current.version_id, dict(current.metadata))

    def put_new(self, key: str, body: bytes) -> None:
        self._put("put_new", key, body, None, None)

    def put_locked(self, key: str, body: bytes, retain_until: datetime,
                   metadata: dict[str, str] | None = None) -> str:
        return self._put("put_locked", key, body, (LOCK_MODE, retain_until), metadata)

    def hand_put(self, key: str, body: bytes, metadata: dict[str, str] | None = None) -> None:
        """A person's plain upload: a new version on top, with no condition and no lock, and the metadata given, as
        `aws s3api put-object --metadata` sends it. Not in `ops`."""
        self._add(key, body, None, metadata)

    def hand_delete(self, key: str) -> None:
        """A person's plain delete: a delete marker on top, on a key never written too ("If bucket versioning is
        enabled, the operation inserts a delete marker", botocore's S3 model, DeleteObject). Not in `ops`."""
        self._add(key, None)

    def hand_delete_version(self, key: str, version_id: str) -> None:
        """A person's delete of one version, or one delete marker, for good, as the console's delete sends it with the
        governance bypass by default: it goes, lock or no lock, and no delete marker is added ("To permanently delete
        an object in a versioned bucket, you must include the object's versionId", botocore's S3 model,
        DeleteObject). A key left with nothing is gone. KeyError when the key has no such version. Not in `ops`."""
        entries = self.history.get(key, [])
        kept = [entry for entry in entries if entry.version_id != version_id]
        if len(kept) == len(entries):
            raise KeyError(f"{key} has no version {version_id}")
        if kept:
            self.history[key] = kept
        else:
            del self.history[key]

    def list(self, prefix: str) -> list[Item]:
        """The current objects under the prefix, in key order, as nightly.bucket.Bucket lists them."""
        self._call("list", prefix)
        current = {key: self._current(key) for key in self.history if key.startswith(prefix)}
        return [Item(key, len(version.body)) for key, version in sorted(current.items()) if version is not None]

    def read(self, key: str) -> tuple[bytes, str] | None:
        """The current object's body and ETag, as nightly.bucket.Bucket reads them; None when there is none. The ETag
        is S3's for an object put in one part under SSE-S3, the MD5 of its body (botocore's S3 model, Object.ETag)."""
        self._call("read", key)
        current = self._current(key)
        if current is None:
            return None
        return current.body, f'"{hashlib.md5(current.body).hexdigest()}"'
