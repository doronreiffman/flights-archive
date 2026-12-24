"""scripts/publish.sh, run against a fake `aws` that records its calls instead of touching AWS (docs/publishing.md)."""
import os
import stat
import subprocess
import sys
from pathlib import Path

import shutil

import pytest

from test_timeline_views import how, how_facts
from timeline.build import MARKER, write_site
from timeline.recipe import LIVE
from timeline.words import SOURCE_SHORT, UNOFFICIAL, estimates

SCRIPT = Path(__file__).parent.parent / "scripts" / "publish.sh"
OURS = "arn:aws:iam::137953273942:user/doron-admin"
SITE_BUCKET = "flights-archive-site-sitebucket-abc123"
ARCHIVE_BUCKET = "flights-archive-archivebucket-onpwo5ns74tw"
AWS_FLAGS = ["--profile", "flights-sam", "--region", "il-central-1"]
# One allowlisted sync per file type, each with its content type set: the pages, the sheet, the scripts, the four
# fonts and their licence.
UPLOADS = [("*.html", "text/html; charset=utf-8"), ("*.css", "text/css; charset=utf-8"),
           ("*.js", "text/javascript; charset=utf-8"), ("*.woff2", "font/woff2"), ("*.txt", "text/plain; charset=utf-8")]

OLD_MARKER = "Made by timeline.build; replaced whole on every build.\n"  # as a build before the second folder wrote it


def make_site(tmp_path, page="<p>So far, 2 of 40 flights with a known outcome were listed as cancelled.</p>",
              marker=OLD_MARKER + "inputs: 47 files\n", name="site"):
    """A small site that the upload check passes by the live recipe, whether that has a start or none."""
    started = LIVE.start is not None
    site = tmp_path / name
    (site / "day").mkdir(parents=True)
    footer = f"<footer><p>{SOURCE_SHORT} {UNOFFICIAL}</p><p>{estimates(started)}</p></footer>"
    (site / "how-it-works.html").write_text(how(facts=how_facts() if started else None), encoding="utf-8")
    (site / "index.html").write_text("<p>index</p>" + footer)
    (site / "day" / "2026-10-28.html").write_text(page + footer)
    (site / "style.css").write_text("p{}")
    (site / "search.js").write_text("// search")
    (site / "fonts").mkdir()
    (site / "fonts" / "sans-cond-400.woff2").write_bytes(b"wOF2\x00\x01\xff\xfe")  # not UTF-8: the check must skip it
    (site / "fonts" / "LICENSE.txt").write_bytes(b"Copyright \xc2\xa9 IBM Corp.\r\n")
    (site / ".DS_Store").write_text("finder")
    if marker is not None:
        (site / ".timeline-site").write_text(marker)
    return site


def run_publish(tmp_path, site, arn=OURS, bucket=SITE_BUCKET, distribution="E2EXAMPLE", cwd=None, script=None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls.log"
    fake = bin_dir / "aws"
    fake.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\t' \"$@\" >> '{log}'; echo >> '{log}'\n"
        'case "$*" in\n'
        f'  sts*) echo "{arn}";;\n'
        f'  *SiteBucketName*) echo "{bucket}";;\n'
        f'  *SiteDistributionId*) echo "{distribution}";;\n'
        '  *SiteDomainName*) echo "d111111abcdef8.cloudfront.net";;\n'
        "esac\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", PYTHON=sys.executable)
    env.pop("SITE_DIR", None)
    if site is not None:
        env["SITE_DIR"] = str(site)
    done = subprocess.run(["sh", str(script or SCRIPT)], env=env, capture_output=True, text=True, cwd=cwd or tmp_path)
    calls = [line.rstrip("\t").split("\t") for line in log.read_text().splitlines()] if log.exists() else []
    return done, calls


def writes(calls):
    return [c for c in calls if c[:2] in (["s3", "sync"], ["cloudfront", "create-invalidation"]) or c[0] == "s3"]


def test_checks_then_uploads_then_invalidates(tmp_path):
    site = make_site(tmp_path)
    done, calls = run_publish(tmp_path, site)
    assert done.returncode == 0, done.stderr
    assert [c[:2] for c in calls] == [["sts", "get-caller-identity"], ["cloudformation", "describe-stacks"],
                                      ["cloudformation", "describe-stacks"], *[["s3", "sync"]] * len(UPLOADS),
                                      ["cloudfront", "create-invalidation"], ["cloudformation", "describe-stacks"]]
    invalidation = calls[3 + len(UPLOADS)]
    assert invalidation[invalidation.index("--distribution-id") + 1] == "E2EXAMPLE"
    assert invalidation[invalidation.index("--paths") + 1] == "/*"  # literal: unquoted, sh expands it to /bin /etc ...
    assert all("--profile" in c and c[c.index("--profile") + 1] == "flights-sam" for c in calls)
    assert "https://d111111abcdef8.cloudfront.net/" in done.stdout


def test_five_uploads_each_with_its_content_type(tmp_path):
    """The responses send nosniff, so no type is left to a guess: the fonts as font/woff2, their licence as text."""
    site = make_site(tmp_path)
    done, calls = run_publish(tmp_path, site)
    assert done.returncode == 0, done.stderr
    assert [c for c in calls if c[:2] == ["s3", "sync"]] == [
        ["s3", "sync", f"{site}/", f"s3://{SITE_BUCKET}/", "--delete", "--exclude", "*", "--include", pattern,
         "--content-type", ctype, "--cache-control", "max-age=300", *AWS_FLAGS] for pattern, ctype in UPLOADS]


def test_another_account_uploads_nothing(tmp_path):
    done, calls = run_publish(tmp_path, make_site(tmp_path), arn="arn:aws:iam::999999999999:user/someone")
    assert done.returncode != 0 and "nothing uploaded" in done.stderr
    assert [c[:2] for c in calls] == [["sts", "get-caller-identity"]]


def test_a_folder_without_the_build_marker_uploads_nothing(tmp_path):
    site = make_site(tmp_path, marker=None)
    done, calls = run_publish(tmp_path, site)
    assert done.returncode != 0
    assert done.stderr == f"{site} has no .timeline-site marker, so it is not a timeline build; nothing uploaded\n"
    assert writes(calls) == [] and [c[0] for c in calls] == ["sts"]


@pytest.mark.parametrize("marker", [OLD_MARKER, "", "Made by timeline.build, inputs: 47 files\n"],
                         ids=["an old build's", "an empty one", "not at a line's start"])
def test_a_folder_from_before_the_inputs_uploads_nothing(tmp_path, marker):
    """Built by the code before the stored weather and chance files, it would put the old pages back."""
    site = make_site(tmp_path, marker=marker)
    done, calls = run_publish(tmp_path, site)
    assert done.returncode != 0
    assert done.stderr == (f"{site} is from an older version of the site's code and would put old pages back: build it "
                           "again first; nothing uploaded\n")
    assert writes(calls) == [] and [c[0] for c in calls] == ["sts"]


@pytest.mark.parametrize("inputs", ["none", "47 files"])
def test_the_marker_the_build_writes_is_taken(tmp_path, inputs):
    """With the forecast off, and with it on."""
    write_site({}, tmp_path / "built", inputs)
    done, calls = run_publish(tmp_path, make_site(tmp_path, marker=(tmp_path / "built" / MARKER).read_text()))
    assert done.returncode == 0, done.stderr
    assert len(writes(calls)) == len(UPLOADS) + 1


@pytest.mark.parametrize("inputs", ["none", "47 files"])
def test_a_folder_from_before_the_tests_start_uploads_nothing(tmp_path, inputs):
    """The marker's second line cannot tell: code of before the start writes it too, with the recipe off or on. The
    upload check refuses the folder, by the start of the recipe beside the script; here one of the other kind."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "scripts")
    shutil.copytree(SCRIPT.parent.parent / "src", repo / "src", ignore=shutil.ignore_patterns("__pycache__"))
    start = "datetime(2027, 1, 31, 22)" if LIVE.start is None else "None"
    with open(repo / "src" / "timeline" / "recipe.py", "a", encoding="utf-8") as recipe:
        recipe.write(f"LIVE = Recipe({{half: Weights(100, 20) for half in HALVES}}, LIMITS, {start})\n")
    site = make_site(tmp_path, marker=OLD_MARKER + f"inputs: {inputs}\n")
    done, calls = run_publish(tmp_path, site, script=repo / "scripts" / "publish.sh")
    shown = "no start" if LIVE.start is None else "a start"
    assert done.returncode != 0 and f"the built site shows {shown} of the new version's test" in done.stderr
    assert done.stderr.endswith("the pre-upload check failed; nothing uploaded\n")
    assert writes(calls) == [] and [c[0] for c in calls] == ["sts"]


def test_a_banned_phrase_uploads_nothing(tmp_path):
    done, calls = run_publish(tmp_path, make_site(tmp_path, page="<p>cancelled <b>at</b> 10:00</p>"))
    assert done.returncode != 0 and "cancelled at" in done.stderr
    assert writes(calls) == [] and [c[0] for c in calls] == ["sts"]


@pytest.mark.parametrize("bucket", [ARCHIVE_BUCKET, "None", "", "flights-archive-site-sitebucket-"])
def test_only_a_site_bucket_is_ever_synced_to(tmp_path, bucket):
    done, calls = run_publish(tmp_path, make_site(tmp_path), bucket=bucket)
    assert done.returncode != 0 and "nothing uploaded" in done.stderr
    assert writes(calls) == []


@pytest.mark.parametrize("distribution", ["None", ""])
def test_a_missing_distribution_uploads_nothing(tmp_path, distribution):
    done, calls = run_publish(tmp_path, make_site(tmp_path), distribution=distribution)
    assert done.returncode != 0 and "nothing uploaded" in done.stderr
    assert writes(calls) == []


def test_a_relative_site_folder_is_read_from_where_the_script_was_run(tmp_path):
    site = make_site(tmp_path)
    done, calls = run_publish(tmp_path, "site", cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert [c[2] for c in calls if c[:2] == ["s3", "sync"]] == [f"{site}/"] * len(UPLOADS)


def test_a_missing_site_folder_uploads_nothing(tmp_path):
    done, calls = run_publish(tmp_path, tmp_path / "nowhere")
    assert done.returncode != 0 and "nothing uploaded" in done.stderr
    assert calls == []


@pytest.mark.parametrize("name", ["site [v2]", "site?", "site*"])
def test_a_folder_path_the_upload_filters_would_misread_uploads_nothing(tmp_path, name):
    # aws s3 sync matches --exclude/--include against the full local path with fnmatch: a [ ] pair makes
    # the allowlist match nothing, and unmatched files are uploaded; ? and * are refused to be safe.
    done, calls = run_publish(tmp_path, make_site(tmp_path, name=name))
    assert done.returncode != 0 and "nothing uploaded" in done.stderr
    assert writes(calls) == []


def test_without_site_dir_the_repo_site_folder_is_used_wherever_the_script_is_run_from(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "scripts" / "publish.sh")
    (repo / "src").symlink_to(SCRIPT.parent.parent / "src")
    site = make_site(repo)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    done, calls = run_publish(tmp_path, None, cwd=elsewhere, script=repo / "scripts" / "publish.sh")
    assert done.returncode == 0, done.stderr
    assert [c[2] for c in calls if c[:2] == ["s3", "sync"]] == [f"{site}/"] * len(UPLOADS)
