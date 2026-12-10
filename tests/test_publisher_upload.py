"""The upload: what changes, the guards before the first file moves, the order that leaves no dead link, and the
listing after the last file (docs/nightly-site.md, section 4, "Upload")."""
import re
import threading
from pathlib import Path

import pytest

from nightly.bucket import Item
from publisher.bucket import MemorySiteBucket
from publisher.site import site_files
from publisher.upload import (BUCKET_PREFIX, MAX_DELETIONS, UPLOAD_WORKERS, GuardError, ListingMismatch, Plan, guard,
                              plan, upload, verify)

NAME = "flights-archive-site-sitebucket-abc123"
SITE = {"index.html": b"<p>front</p>", "day/2026-12-10.html": b"<p>a day</p>", "style.css": b"body{}",
        "search.js": b"let a;", "fonts/a.woff2": b"wOF2\x00\x01", "fonts/LICENSE.txt": b"licence\r\n"}


def make_site(tmp_path: Path, files: dict[str, bytes] = SITE) -> Path:
    folder = tmp_path / "site"
    for key, body in files.items():
        path = folder / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    return folder


def puts(bucket: MemorySiteBucket) -> list[str]:
    return [key for op, key in bucket.ops if op == "put"]


def deletes(bucket: MemorySiteBucket) -> list[str]:
    return [key for op, key in bucket.ops if op == "delete"]


def test_the_numbers():
    assert BUCKET_PREFIX == "flights-archive-site-sitebucket-"
    assert MAX_DELETIONS == 25  # the owner's number
    assert UPLOAD_WORKERS == 8


def test_plan_sorts_new_replaced_and_deleted(tmp_path):
    files = site_files(make_site(tmp_path))
    by_key = {f.key: f for f in files}
    # given out of order; style.css is the same size as tonight's, and is sent all the same: every page changes nightly
    listing = [Item("style.css", 6), Item("old/b.html", 1), Item("index.html", 3), Item("gone.html", 4),
               Item("search.js", 99)]
    the_plan = plan(list(reversed(files)), listing)
    assert the_plan.new == tuple(by_key[k] for k in ("day/2026-12-10.html", "fonts/LICENSE.txt", "fonts/a.woff2"))
    assert the_plan.replaced == tuple(by_key[k] for k in ("index.html", "search.js", "style.css"))
    assert the_plan.deleted == ("gone.html", "old/b.html")
    assert the_plan.counts() == {"total": 6, "new": 3, "replaced": 3, "deleted": 2}

    # an empty bucket: everything new; a bucket that holds the build: everything replaced
    assert plan(files, []) == Plan(new=tuple(files), replaced=(), deleted=())
    assert plan(files, [Item(f.key, f.size) for f in files]).counts() == {"total": 6, "new": 0, "replaced": 6,
                                                                          "deleted": 0}


@pytest.mark.parametrize("name, passes", [
    ("flights-archive-archivebucket-onpwo5ns74tw", False),  # the archive: write-once, and never the site's
    ("", False),
    (str(None), False),  # an unset name, read as text
    ("flights-archive-site-sitebucket-", False),  # the prefix alone
    (NAME, True),
])
def test_the_bucket_name_guard(name, passes):
    empty = Plan(new=(), replaced=(), deleted=())
    if passes:
        guard(name, empty)
    else:
        with pytest.raises(GuardError, match=re.escape(repr(name)) + ".*" + re.escape(BUCKET_PREFIX)):
            guard(name, empty)


def test_25_deletions_pass_and_26_stop():
    keys = tuple(f"old/{letter}.html" for letter in "abcdefghijklmnopqrstuvwxyz")
    guard(NAME, Plan(new=(), replaced=(), deleted=keys[:25]))
    with pytest.raises(GuardError) as raised:
        guard(NAME, Plan(new=(), replaced=(), deleted=keys))
    message = str(raised.value)
    assert re.search(r"\b26\b", message) and re.search(r"\b25\b", message)  # the count and the limit
    assert all(key in message for key in keys[:10])  # the first ten named
    assert keys[10] not in message and keys[25] not in message

    # the limit is the caller's to give; the name is checked first
    guard(NAME, Plan(new=(), replaced=(), deleted=keys), max_deletions=26)
    with pytest.raises(GuardError, match="old/a.html"):
        guard(NAME, Plan(new=(), replaced=(), deleted=keys[:1]), max_deletions=0)
    with pytest.raises(GuardError, match=BUCKET_PREFIX):
        guard("flights-archive-archivebucket-onpwo5ns74tw", Plan(new=(), replaced=(), deleted=keys))


def test_new_files_then_replaced_then_the_front_page_then_deletions(tmp_path):
    folder = make_site(tmp_path)
    files = site_files(folder)
    bucket = MemorySiteBucket(NAME, {"index.html": b"old front", "style.css": b"old", "search.js": b"old",
                                     "day/2026-12-10.html": b"old day", "gone.html": b"gone", "old/b.html": b"b"})
    the_plan = plan(files, bucket.list())
    bucket.ops.clear()
    upload(bucket, folder, the_plan)

    new = {f.key for f in the_plan.new}
    replaced = {f.key for f in the_plan.replaced}
    assert new == {"fonts/LICENSE.txt", "fonts/a.woff2"}
    assert replaced == {"index.html", "style.css", "search.js", "day/2026-12-10.html"}
    last_new = max(i for i, (op, key) in enumerate(bucket.ops) if op == "put" and key in new)
    first_replaced = min(i for i, (op, key) in enumerate(bucket.ops) if op == "put" and key in replaced)
    assert last_new < first_replaced  # every new file before any replaced one
    assert puts(bucket)[-1] == "index.html"  # the front page the last upload
    last_put = max(i for i, (op, _) in enumerate(bucket.ops) if op == "put")
    first_delete = min(i for i, (op, _) in enumerate(bucket.ops) if op == "delete")
    assert last_put < first_delete  # every deletion after every upload
    assert deletes(bucket) == ["gone.html", "old/b.html"]  # one at a time, in key order
    assert sorted(puts(bucket)) == sorted(SITE)  # each file once
    assert len(bucket.ops) == len(SITE) + 2
    assert bucket.objects == SITE


def test_an_empty_bucket_gets_every_file_with_the_front_page_last(tmp_path):
    """A bucket emptied by a takedown (the plan's Review Focus 5)."""
    folder = make_site(tmp_path)
    bucket = MemorySiteBucket(NAME)
    the_plan = plan(site_files(folder), bucket.list())
    assert the_plan.counts() == {"total": 6, "new": 6, "replaced": 0, "deleted": 0}
    bucket.ops.clear()
    upload(bucket, folder, the_plan)
    assert sorted(puts(bucket)) == sorted(SITE)  # each file once: the front page is not sent with the new files
    assert puts(bucket)[-1] == "index.html"
    assert deletes(bucket) == []
    assert bucket.objects == SITE


def test_a_key_the_build_does_not_make_is_deleted_after_every_upload(tmp_path):
    """A file placed by hand (the plan's Review Focus 5): it goes, after every upload, and counts toward the 25."""
    folder = make_site(tmp_path)
    bucket = MemorySiteBucket(NAME, {"favicon.ico": b"\x00\x00\x01\x00", "index.html": b"old front"})
    the_plan = plan(site_files(folder), bucket.list())
    assert the_plan.deleted == ("favicon.ico",)
    with pytest.raises(GuardError, match="favicon.ico"):
        guard(NAME, the_plan, max_deletions=0)
    bucket.ops.clear()
    upload(bucket, folder, the_plan)
    assert bucket.ops[-1] == ("delete", "favicon.ico")
    assert deletes(bucket) == ["favicon.ico"]
    assert bucket.objects == SITE


def test_each_file_goes_with_its_type_and_max_age_300(tmp_path):
    folder = make_site(tmp_path)
    bucket = MemorySiteBucket(NAME, {"style.css": b"old"})
    upload(bucket, folder, plan(site_files(folder), bucket.list()))
    html, css, js, txt = (f"text/{kind}; charset=utf-8" for kind in ("html", "css", "javascript", "plain"))
    assert bucket.headers == {
        "index.html": (html, "max-age=300"),
        "day/2026-12-10.html": (html, "max-age=300"),
        "style.css": (css, "max-age=300"),
        "search.js": (js, "max-age=300"),
        "fonts/a.woff2": ("font/woff2", "max-age=300"),
        "fonts/LICENSE.txt": (txt, "max-age=300"),
    }


def test_a_failed_upload_stops_before_the_next_phase_and_deletes_nothing(tmp_path):
    folder = make_site(tmp_path)
    bucket = MemorySiteBucket(NAME, {"index.html": b"old front", "style.css": b"old", "gone.html": b"gone"})
    the_plan = plan(site_files(folder), bucket.list())
    bucket.fail[("put", "search.js")] = [OSError("search.js: reset")]
    bucket.fail[("put", "fonts/a.woff2")] = [OSError("fonts/a.woff2: reset")]
    bucket.ops.clear()
    with pytest.raises(OSError, match="fonts/a.woff2: reset"):  # the first error, in key order
        upload(bucket, folder, the_plan)
    assert ("put", "style.css") not in bucket.ops  # no replaced file
    assert ("put", "index.html") not in bucket.ops  # no front page
    assert deletes(bucket) == []
    assert bucket.objects["gone.html"] == b"gone"
    # the phase waited for all its files before it raised: every new file was tried
    assert sorted(puts(bucket)) == ["day/2026-12-10.html", "fonts/LICENSE.txt", "fonts/a.woff2", "search.js"]


def test_uploads_run_at_once(tmp_path):
    """Two puts that each wait for the other: one at a time, the barrier breaks after its timeout and the upload
    raises, rather than hanging."""
    folder = make_site(tmp_path, {"index.html": b"front", "a.html": b"a", "b.html": b"b"})
    bucket = MemorySiteBucket(NAME)
    both = threading.Barrier(2, timeout=5)
    for key in ("a.html", "b.html"):
        bucket.hooks[("put", key)] = both.wait
    upload(bucket, folder, plan(site_files(folder), bucket.list()), workers=2)
    assert sorted(bucket.objects) == ["a.html", "b.html", "index.html"]


def test_the_listing_after_must_be_the_build(tmp_path):
    files = site_files(make_site(tmp_path))

    verify(MemorySiteBucket(NAME, SITE), files)  # an equal bucket passes

    missing = MemorySiteBucket(NAME, {k: v for k, v in SITE.items() if k != "search.js"})
    with pytest.raises(ListingMismatch, match="search.js"):
        verify(missing, files)
    assert missing.ops == [("list", "")]  # it lists the bucket again

    with pytest.raises(ListingMismatch, match="favicon.ico"):
        verify(MemorySiteBucket(NAME, SITE | {"favicon.ico": b"\x00"}), files)

    with pytest.raises(ListingMismatch, match="style.css"):
        verify(MemorySiteBucket(NAME, SITE | {"style.css": b"body{ }"}), files)

    # up to ten keys named, and the count
    many = MemorySiteBucket(NAME, SITE | {f"x{n:02}.html": b"x" for n in range(12)})
    with pytest.raises(ListingMismatch) as raised:
        verify(many, files)
    message = str(raised.value)
    assert re.search(r"\b12\b", message)
    assert all(f"x{n:02}.html" in message for n in range(10))
    assert "x10.html" not in message and "x11.html" not in message


def test_a_plan_is_frozen():
    with pytest.raises(AttributeError):
        Plan(new=(), replaced=(), deleted=()).deleted = ("index.html",)
