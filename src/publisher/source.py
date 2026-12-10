"""Reading the model (docs/nightly-site.md, section 2, "Reading the model").

The reading rule is the model's (docs/nightly-model.md, section 4, "Output and readers"): latest.json read once, then
exactly the keys it names fetched, each checked by size and SHA-256; the bucket is never listed. Of the five tables a
build makes, only the three timeline.load.load() reads are fetched.

A model built by other model code is refused: the site's code and the frozen counting rule belong to one version of
the model. The manifest carries model.stage.fingerprint() as the build computed it (the model's source and the DuckDB
version), and the caller passes its own.

The function has no list permission on the model bucket, so S3 answers a missing latest.json with 403, not 404
(docs/nightly-site.md, section 5); either one means there is no model to publish.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from botocore.exceptions import ClientError

from nightly import output
from nightly.bucket import Bucket

TABLES = ("flights", "observations", "snapshots")  # the three timeline.load.load() reads
FIELDS = ("key", "bytes", "sha256")  # what the manifest gives for each table
NO_MODEL = "no model to publish"
SHOWN = 12  # the hex characters of a fingerprint an error names


class ModelError(Exception):
    """No model to publish, or one this function must not publish."""


def read_pointer(models: Bucket) -> dict:
    """The manifest latest.json holds, from one read. ModelError when it is missing (no such key, or a 403 without a
    list permission), is not a JSON object, or names no build id; any other error is raised as it is."""
    try:
        found = output.read_pointer(models)
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") != "AccessDenied":
            raise
        raise ModelError(f"{output.POINTER} in {models.name} answered 403: missing, or not readable; the function has "
                         f"no list permission there; {NO_MODEL}") from err
    except ValueError as err:  # not JSON, or not a JSON object
        raise ModelError(f"{models.name}: {err}") from err
    if found is None:
        raise ModelError(f"no {output.POINTER} in {models.name}: {NO_MODEL}")
    manifest, _etag = found
    try:
        output.pointer_build_id(manifest)
    except ValueError as err:
        raise ModelError(f"{output.POINTER} in {models.name}: {err}") from err
    return manifest


def check_code(manifest: dict, own: str) -> None:
    """ModelError unless the manifest's code.model_fingerprint is `own`, the fingerprint of the model code in this
    function's package."""
    code = manifest.get("code")
    theirs = code.get("model_fingerprint") if isinstance(code, dict) else None
    if theirs is None:
        raise ModelError(f"model {manifest.get('build_id')} names no code.model_fingerprint, so the model code that "
                         f"built it is unknown (this function's {own[:SHOWN]})")
    if theirs != own:
        raise ModelError(f"model {manifest.get('build_id')} was built by other model code or another DuckDB: "
                         f"fingerprint {str(theirs)[:SHOWN]}, this function's {own[:SHOWN]}; a deploy that changes "
                         f"src/model/ or DuckDB is followed by one of this stack the same day, the model's first "
                         f"(docs/nightly-site.md, section 2)")


def _entry(manifest: dict, table: str) -> tuple[str, int, str]:
    """The table's key, bytes and SHA-256 as the manifest gives them; ModelError naming the table when its entry or a
    field is missing."""
    tables = manifest.get("tables")
    entry = tables.get(table) if isinstance(tables, dict) else None
    if not isinstance(entry, dict):
        raise ModelError(f"the manifest names no {table} table")
    missing = [field for field in FIELDS if field not in entry]
    if missing:
        raise ModelError(f"the manifest's {table} table has no {', '.join(missing)}")
    return entry["key"], entry["bytes"], entry["sha256"]


def fetch_tables(models: Bucket, manifest: dict, dest: Path) -> None:
    """Each of TABLES downloaded from the key the manifest names to dest/<table>.parquet (dest made if missing), and
    checked against the manifest's bytes and SHA-256. ModelError naming the table when the manifest lacks its entry or
    one of the entry's fields (all three checked before the first download), or when the file's size or SHA-256
    differs."""
    entries = {table: _entry(manifest, table) for table in TABLES}
    dest.mkdir(parents=True, exist_ok=True)
    for table, (key, size, sha256) in entries.items():
        path = dest / f"{table}.parquet"
        models.download(key, path)
        got = path.stat().st_size
        if got != size:
            raise ModelError(f"{table}: {key} is {got} bytes, the manifest says {size}")
        with path.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        if digest != sha256:
            raise ModelError(f"{table}: {key} has SHA-256 {digest}, the manifest says {sha256}")
