"""The built folder read into the file list the upload sends, each file typed as scripts/publish.sh types it, and the
site code's fingerprint (docs/nightly-site.md, section 4, "Upload"; section 10, "Packaging and time-zone data")."""
import hashlib
import re
from pathlib import Path

import pytest

from publisher.site import (CACHE_CONTROL, KEY, SITE_CODE_SHA256, TYPES, SiteError, SiteFile, code_fingerprint,
                            list_sha256, site_files)
from publisher_helpers import quiet_build, small_model
from timeline.build import MARKER

ROOT = Path(__file__).parent.parent
PUBLISH = ROOT / "scripts" / "publish.sh"
SITE = {"index.html": b"<p>front</p>", "day/2026-12-10.html": b"<p>a day</p>", "style.css": b"body{}",
        "search.js": b"let a;", "fonts/a.woff2": b"wOF2\x00\x01", "fonts/LICENSE.txt": b"licence\r\n"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write(folder: Path, files: dict[str, bytes]) -> None:
    for key, body in files.items():
        path = folder / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)


def make_site(tmp_path: Path, extra: dict[str, bytes] | None = None) -> Path:
    folder = tmp_path / "site"
    write(folder, SITE | {MARKER: b"Made by timeline.build; replaced whole on every build.\n"} | (extra or {}))
    return folder


def test_the_types_are_publish_shs():
    script = PUBLISH.read_text()
    uploads = re.findall(r"^upload '\*(\.[^']+)' '([^']+)'$", script, re.MULTILINE)
    assert len(uploads) == 5
    assert dict(uploads) == TYPES
    assert re.findall(r"--cache-control '([^']+)'", script) == [CACHE_CONTROL]


def test_site_files_lists_every_file_but_the_marker(tmp_path):
    def entry(key, content_type):
        return SiteFile(key, len(SITE[key]), sha(SITE[key]), content_type)

    assert site_files(make_site(tmp_path)) == [
        entry("day/2026-12-10.html", "text/html; charset=utf-8"),
        entry("fonts/LICENSE.txt", "text/plain; charset=utf-8"),
        entry("fonts/a.woff2", "font/woff2"),
        entry("index.html", "text/html; charset=utf-8"),
        entry("search.js", "text/javascript; charset=utf-8"),
        entry("style.css", "text/css; charset=utf-8"),
    ]


def test_every_key_of_a_real_build_passes(tmp_path):
    """A real build of a small model (as tests/test_timeline_build.py's make_site builds one): every file but the
    marker is listed, and every key passes the file-name rule (Deviations 1: moved here from Task 4)."""
    folder = tmp_path / "site"
    quiet_build(small_model(tmp_path / "small"), folder)
    on_disk = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    assert MARKER in on_disk and "index.html" in on_disk and any(key.startswith("flight/") for key in on_disk)
    files = site_files(folder)
    assert [file.key for file in files] == [key for key in on_disk if key != MARKER]
    assert [file.key for file in files if not KEY.fullmatch(file.key)] == []


@pytest.mark.parametrize("name", ["favicon.ico", "notes", "x.json", "x.HTML"])
def test_an_unknown_type_stops(tmp_path, name):
    with pytest.raises(SiteError) as stopped:
        site_files(make_site(tmp_path, {name: b"x"}))
    assert name in str(stopped.value)


@pytest.mark.parametrize("name", ["a b.html", "über.html", "day/.hidden.html", "x[1].html"])
def test_a_key_outside_the_rule_stops(tmp_path, name):
    with pytest.raises(SiteError) as stopped:
        site_files(make_site(tmp_path, {name: b"<p>x</p>"}))
    assert name in str(stopped.value)


def test_every_problem_is_named_at_once(tmp_path):
    folder = make_site(tmp_path, {"favicon.ico": b"x", "x.json": b"{}", "a b.html": b"<p>x</p>"})
    (folder / "index.html").unlink()
    with pytest.raises(SiteError) as stopped:
        site_files(folder)
    for named in ("favicon.ico", "x.json", "a b.html", "index.html"):
        assert named in str(stopped.value)


def test_a_folder_without_the_front_page_stops(tmp_path):
    folder = make_site(tmp_path)
    (folder / "index.html").unlink()
    (folder / "day" / "index.html").write_bytes(b"<p>not the front page</p>")
    with pytest.raises(SiteError, match="index.html"):
        site_files(folder)


def test_the_list_digest_covers_every_field():
    files = [SiteFile("index.html", 3, "a" * 64, "text/html; charset=utf-8"),
             SiteFile("style.css", 5, "b" * 64, "text/css; charset=utf-8")]
    digest = list_sha256(files)
    lines = "".join(f"{f.key}\t{f.size}\t{f.sha256}\t{f.content_type}\n" for f in files)
    assert digest == hashlib.sha256(lines.encode("utf-8")).hexdigest()
    assert list_sha256(reversed(files)) == digest
    for field, value in [("key", "index.htm"), ("size", 4), ("sha256", "c" * 64),
                         ("content_type", "text/plain; charset=utf-8")]:
        assert list_sha256([files[0]._replace(**{field: value}), files[1]]) != digest, field


def test_the_site_code_fingerprint(tmp_path):
    one, two = tmp_path / "timeline", tmp_path / "publisher"
    code = {one / "build.py": b"x = 1\n", one / "static" / "search.js": b"let a;",
            one / "static" / "fonts" / "a.woff2": b"wOF2\x00\x01", two / "site.py": b"y = 2\n"}
    for path, body in code.items():
        write(path.parent, {path.name: body})
    first = code_fingerprint([one, two])
    assert code_fingerprint([two, one]) == first  # sorted by key, whatever the folders' order

    # one byte of any file, of any type, changes it
    for path, body in code.items():
        path.write_bytes(body[:-1] + bytes([body[-1] ^ 1]))
        assert code_fingerprint([one, two]) != first, path.name
        path.write_bytes(body)
    assert code_fingerprint([one, two]) == first

    # cached bytecode and dot-files do not
    write(one / "__pycache__", {"x.pyc": b"\x00bytecode"})
    write(one / "static", {".DS_Store": b"finder"})
    write(two, {".DS_Store": b"finder"})
    assert code_fingerprint([one, two]) == first

    # each file adds its key below the folders' parent, a NUL byte and the SHA-256 of its bytes, in key order
    lone = tmp_path / "lone" / "timeline"
    write(lone, {"b.py": b"b", "static/a.js": b"a"})
    want = hashlib.sha256(b"timeline/b.py\0" + hashlib.sha256(b"b").digest()
                          + b"timeline/static/a.js\0" + hashlib.sha256(b"a").digest()).hexdigest()
    assert code_fingerprint([lone]) == want

    assert SITE_CODE_SHA256 == code_fingerprint([ROOT / "src/timeline", ROOT / "src/publisher"])
