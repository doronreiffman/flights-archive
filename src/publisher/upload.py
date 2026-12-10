"""The upload: what changes, the guards before the first file moves, the order that leaves no dead link, and the
listing after the last file (docs/nightly-site.md, section 4, "Upload").

Every file of the build is sent every night: each page carries the board time, so each page changes. A file the
bucket does not have yet is new, one it has is replaced, and a key the build does not make is deleted.

The order: the new files first (no live page links to them yet), then the replaced ones (every link in them already
resolves), the front page alone and last, then the deletions. A phase starts only once the one before has finished
without an error, so a failed upload deletes nothing. A night killed mid-upload leaves a mix of two nights' pages,
every one whole, and the next night sends everything again.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from nightly.bucket import Item
from publisher.bucket import SiteBucket
from publisher.site import CACHE_CONTROL, FRONT_PAGE, SiteFile

BUCKET_PREFIX = "flights-archive-site-sitebucket-"  # as in scripts/publish.sh
MAX_DELETIONS = 25  # the owner's number: a deploy that renames many files is published once by hand with publish.sh
UPLOAD_WORKERS = 8  # a starting value, looked at again against the first publish's upload seconds
NAMED = 10  # keys named in a guard's or a listing's error


class GuardError(Exception):
    """Not the site bucket, or more deletions than the limit: the night stops before the first file moves."""


class ListingMismatch(Exception):
    """The bucket listed after the last file differs from the build, by name or size."""


@dataclass(frozen=True)
class Plan:
    new: tuple[SiteFile, ...]  # files the bucket does not have yet, in key order
    replaced: tuple[SiteFile, ...]  # files the bucket has, in key order
    deleted: tuple[str, ...]  # keys the build does not make, in key order

    def counts(self) -> dict[str, int]:
        return {"total": len(self.new) + len(self.replaced), "new": len(self.new),
                "replaced": len(self.replaced), "deleted": len(self.deleted)}


def plan(files: list[SiteFile], listing: list[Item]) -> Plan:
    """What the build changes in the bucket. Every file goes, whether or not its size changed."""
    there = {item.key for item in listing}
    built = sorted(files, key=lambda file: file.key)
    return Plan(new=tuple(file for file in built if file.key not in there),
                replaced=tuple(file for file in built if file.key in there),
                deleted=tuple(sorted(there - {file.key for file in built})))


def _named(keys: list[str] | tuple[str, ...]) -> str:
    more = len(keys) - NAMED
    return ", ".join(keys[:NAMED]) + (f" and {more} more" if more > 0 else "")


def guard(bucket_name: str, plan: Plan, max_deletions: int = MAX_DELETIONS) -> None:
    """GuardError unless `bucket_name` is a site bucket's, and when the plan deletes more than `max_deletions` keys.
    The name is checked first."""
    if not (bucket_name.startswith(BUCKET_PREFIX) and len(bucket_name) > len(BUCKET_PREFIX)):
        raise GuardError(f"{bucket_name!r} is not a site bucket: its name must start with {BUCKET_PREFIX!r} "
                         "and go on after it")
    if len(plan.deleted) > max_deletions:
        raise GuardError(f"the upload would delete {len(plan.deleted)} files, more than the {max_deletions} allowed: "
                         + _named(plan.deleted))


def _at_once(put: Callable[[SiteFile], None], files: list[SiteFile], workers: int) -> None:
    """Put every file, `workers` at a time. Once all have finished, raise the first error, in key order."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(put, file) for file in files]
    for future in futures:  # the pool has waited for every one as the `with` closed
        future.result()


def upload(site: SiteBucket, folder: Path, plan: Plan, workers: int = UPLOAD_WORKERS) -> None:
    """Send the plan's files from `folder` and delete its keys, in four phases, each finished before the next."""

    def put(file: SiteFile) -> None:
        site.put(file.key, (folder / file.key).read_bytes(), file.content_type, CACHE_CONTROL)

    new = [file for file in plan.new if file.key != FRONT_PAGE]
    replaced = [file for file in plan.replaced if file.key != FRONT_PAGE]
    front = [file for file in plan.new + plan.replaced if file.key == FRONT_PAGE]
    _at_once(put, new, workers)  # 1. no live page links to these yet
    _at_once(put, replaced, workers)  # 2. every link in these already resolves
    _at_once(put, front, 1)  # 3. the front page, alone and last
    for key in plan.deleted:  # 4. one at a time, after every upload
        site.delete(key)


def verify(site: SiteBucket, files: list[SiteFile]) -> None:
    """List the bucket again: ListingMismatch unless it holds exactly the build's keys, each at the build's size."""
    built = {file.key: file.size for file in files}
    listed = {item.key: item.size for item in site.list()}
    missing = sorted(built.keys() - listed.keys())
    extra = sorted(listed.keys() - built.keys())
    resized = sorted(key for key in built.keys() & listed.keys() if listed[key] != built[key])
    differences = sorted([f"{key} missing" for key in missing] + [f"{key} not in the build" for key in extra]
                         + [f"{key} {listed[key]} bytes, the build's {built[key]}" for key in resized])
    if differences:
        raise ListingMismatch(f"the bucket after the upload differs from the build in {len(differences)} keys: "
                              + _named(differences))
