"""The built site folder read into the file list the upload sends, each file typed as scripts/publish.sh types it, and
the fingerprint of the code that builds the site (docs/nightly-site.md, section 4, "Upload"; section 10, "Packaging and
time-zone data").

Every file in the build must be one of the five types publish.sh sends, or the top-level marker, which is not sent
(the design: "A new type stops the night until its content type is decided"). Every key must follow the file-name rule,
and the build must hold its front page. site_files names every file that breaks a rule, all in one SiteError.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable, NamedTuple

import timeline
from timeline.build import MARKER

# The five types publish.sh sends, each with the content type it sets; a test holds the two equal. A suffix matches
# only as written: .HTML is not .html.
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}
CACHE_CONTROL = "max-age=300"  # publish.sh's, sent with every file
FRONT_PAGE = "index.html"
# The file-name rule: parts of ASCII letters, digits, ".", "_" and "-", each starting with a letter or a digit, joined
# by "/". Used with fullmatch.
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*")


class SiteFile(NamedTuple):
    key: str
    size: int
    sha256: str
    content_type: str


class SiteError(Exception):
    """The built folder holds a file the upload cannot send, or no front page."""


def site_files(folder: Path) -> list[SiteFile]:
    """Every file under `folder` but the top-level marker, in key order, with its size, SHA-256 and content type.
    SiteError naming every file of an unknown type or outside the file-name rule, and a missing front page, at once."""
    paths = {path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file()}
    paths.pop(MARKER, None)
    problems = [f"{key!r} is of a type publish.sh does not send" for key in paths if Path(key).suffix not in TYPES]
    problems += [f"{key!r} is outside the file-name rule" for key in paths if not KEY.fullmatch(key)]
    if FRONT_PAGE not in paths:
        problems.append(f"no {FRONT_PAGE}")
    if problems:
        raise SiteError(f"{folder}: " + "; ".join(sorted(problems)))
    files = []
    for key in sorted(paths):
        data = paths[key].read_bytes()
        files.append(SiteFile(key, len(data), hashlib.sha256(data).hexdigest(), TYPES[Path(key).suffix]))
    return files


def list_sha256(files: Iterable[SiteFile]) -> str:
    """SHA-256 of the file list: one line per file, in key order, its key, size, SHA-256 and content type."""
    lines = "".join(f"{f.key}\t{f.size}\t{f.sha256}\t{f.content_type}\n" for f in sorted(files))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


def code_fingerprint(folders: Iterable[Path]) -> str:
    """SHA-256 over every file under the folders, each keyed by the folder's name and its path below it, skipping
    cached bytecode (__pycache__) and any name that starts with ".". Sorted by key, each adds its key, a NUL byte and
    the SHA-256 of its bytes."""
    entries = {}
    for folder in folders:
        for path in folder.rglob("*"):
            relative = path.relative_to(folder)
            if not path.is_file() or any(part == "__pycache__" or part.startswith(".") for part in relative.parts):
                continue
            entries[f"{folder.name}/{relative.as_posix()}"] = path
    h = hashlib.sha256()
    for key in sorted(entries):
        h.update(key.encode("utf-8") + b"\0" + hashlib.sha256(entries[key].read_bytes()).digest())
    return h.hexdigest()


# The site's code: the timeline package (its static files and fonts included) and this package.
SITE_CODE_SHA256 = code_fingerprint([Path(timeline.__file__).parent, Path(__file__).parent])
