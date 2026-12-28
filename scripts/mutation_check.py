"""Break each rule on purpose and confirm a test fails. Run from the repo root:

    .venv/bin/python scripts/mutation_check.py              # every mutation
    .venv/bin/python scripts/mutation_check.py "words: "    # only those whose name contains one of the arguments

Each mutation names the file it breaks and the test files that must catch it. It edits source files
in place while it runs: run nothing else from this checkout until it finishes. Files are restored
afterwards.

A mutation is caught only when pytest exits 1 (a test failed or errored). Any other exit means pytest
could not run the tests as asked (a test file or id that no longer exists, 4; a module that no longer
imports, 2; no tests collected, 5; pytest killed by a signal), which proves nothing about the rule, so
it is reported as ERROR with the line of pytest's output that names the cause. That includes a break
that stops the broken module importing (a syntax error, a name a test imports removed): pick a break
that leaves the module importable. A run past TIME_LIMIT is killed with everything it started and
counts as caught, reported as TIMEOUT: a break that makes a test hang is one the tests noticed.

No run can use bytecode cached from another version of a file the check writes. Python trusts a cached
.pyc whose source has the same size and the same whole-second mtime, so a same-size break written within
a second of the last one could otherwise run the last one's code, and be judged by its result. The runs
are given PYTHONDONTWRITEBYTECODE, but a test that starts Python with an environment of its own still
writes bytecode (tests/test_timeline_check.py does), so each time the check writes a file, the break or
the original, it deletes that module's cached bytecode too.

Exit code 1 if any mutation goes unnoticed or errs, or if its text to break is not found exactly once
(the script is out of date).
"""
import os
import signal
import subprocess
import sys
from pathlib import Path

from pytest import ExitCode

ROOT = Path(__file__).resolve().parent.parent
# The longest one mutation's pytest run may take. Measured 2026-11-11 on the development Mac, unmutated: the model
# tests (tests/test_model.py with tests/test_model_receipts.py) took 7.7 to 11.3 s; every other target set under 9 s
# (tests/test_timeline_check.py with tests/test_publish.py: 5.9 to 6.5 s, and 8.4 s once in a review's run), but for
# one 12.5 s run of tests/test_mutation_check.py (about 5.5 s as a rule). Mutated, the slowest runs take 20 to 23 s
# (two planted bugs in the runner leave a hung test or a held pipe the full 20 s) and every other one 14 s at most.
# Measured again 2026-12-28, unmutated, on a Mac that was not idle (load average about 7, short of memory), with the
# tests that build a long made-up history: the model tests took 19.5 and 22.8 s in two runs. One run each of four
# others: tests/test_model_stage.py 10.8 s, tests/test_mutation_check.py 7.5 s, tests/test_timeline_check.py with
# tests/test_publish.py 16.1 s, and the day-boundary cases of tests/test_model_tagged.py, each built twice, 4.4 s.
# 120 s is about five times the slowest of these: room for a slower CI runner and for a break that slows its tests
# without hanging them.
TIME_LIMIT = 120
MODEL = ("src/model/rules.py", ["tests/test_model.py", "tests/test_model_receipts.py"])
CORE = ("src/collector/core.py", ["tests/test_core.py", "tests/test_http.py"])
HANDLER = ("src/collector/handler.py", ["tests/test_handler.py"])
STORE = ("src/collector/store.py", ["tests/test_store.py"])
TEMPLATE = ("template.yaml", ["tests/test_template.py"])
ALARMS = ("template.yaml", ["tests/test_template.py", "tests/test_alarms.py"])
HANDLER_LOGS = ("src/collector/handler.py", ["tests/test_handler.py", "tests/test_alarms.py"])
SYNC = ("scripts/sync.sh", ["tests/test_sync.py"])
WORDS = ("src/timeline/words.py", ["tests/test_timeline_words.py"])
FLIGHTS = ("src/timeline/flights.py", ["tests/test_timeline_flights.py"])
VIEWS = ("src/timeline/views.py", ["tests/test_timeline_views.py"])
VIEWS_SITE = ("src/timeline/views.py", ["tests/test_timeline_build.py"])  # read on every page of a built site
WORDS_VIEWS = ("src/timeline/words.py", ["tests/test_timeline_views.py"])  # a page's words, pinned on the page
SITE = ("src/timeline/build.py", ["tests/test_timeline_build.py"])
CHANCES_SITE = ("src/timeline/chances.py", ["tests/test_timeline_build.py"])  # the records the pages and the chances share
SEARCH = ("src/timeline/static/search.js", ["tests/test_timeline_search.py"])
FROMHERE = ("src/timeline/static/fromhere.js", ["tests/test_timeline_fromhere.py"])
STYLE = ("src/timeline/static/style.css", ["tests/test_timeline_style.py"])
ATTRIBUTES = (".gitattributes", ["tests/test_timeline_style.py"])  # the fonts and their licence kept byte for byte
CHECK = ("src/timeline/check.py", ["tests/test_timeline_check.py", "tests/test_publish.py"])
SITE_TEMPLATE = ("site-template.yaml", ["tests/test_site_template.py"])
PUBLISH = ("scripts/publish.sh", ["tests/test_publish.py"])
REPORT = ("src/model/report.py", ["tests/test_model.py", "tests/test_model_receipts.py"])
RUNNER = ("scripts/mutation_check.py", ["tests/test_mutation_check.py"])
# The two helpers that run the tests and this check in parts at once (scripts/run_suite.py, scripts/run_mutations.py).
SUITE_IN_PARTS = ("scripts/run_suite.py", ["tests/test_run_suite.py"])
MUTATIONS_IN_PARTS = ("scripts/run_mutations.py", ["tests/test_run_mutations.py"])
LOAD = ("src/timeline/load.py", ["tests/test_timeline_build.py"])
COUNTING = ("src/timeline/counting.py", ["tests/test_counting.py", "tests/test_figures_check.py"])
RATES = ("src/timeline/rates.py", ["tests/test_rates.py"])
FROZEN_GUARD = ("src/timeline/counting.py", ["tests/test_frozen.py"])
FIGURES = ("scripts/figures_check.py", ["tests/test_figures_check.py"])
TAGGED_CHECK = ("scripts/tagged_check.py", ["tests/test_tagged_check.py"])
# The one test that proves the tagged check's runner runs every check on both builds of every archive, and keeps an
# earlier archive's difference in the exit code.
EVERY_CHECK = ("scripts/tagged_check.py", ["tests/test_tagged_check.py::test_main_runs_every_check_on_every_archive"])
RECORD = ("src/timeline/record.py", ["tests/test_record.py"])
DISPLAY = ("src/timeline/display.py", ["tests/test_display.py"])
BLEND = ("src/timeline/blend.py", ["tests/test_blend.py"])
BACKTEST = ("src/timeline/backtest.py", ["tests/test_backtest.py"])
NAME_LIST = ("src/timeline/names.py", ["tests/test_names.py"])
# The one test that ties the flight page's markup to the names fromhere.js reads: each side's own tests pin only
# their own side.
NAMES = "tests/test_timeline_views.py::test_the_page_holds_every_name_fromhere_js_reads"
VIEWS_NAMES = ("src/timeline/views.py", [NAMES])
FROMHERE_NAMES = ("src/timeline/static/fromhere.js", [NAMES])
# The sentence checks (src/timeline/sentences.py, docs/nightly-site.md, "The sentence checks"): each count and each
# stop, at the owner's numbers.
SENTENCES = ("src/timeline/sentences.py", ["tests/test_timeline_sentences.py"])
# The stage (src/model/stage.py): its own tests, and the day-boundary cases built by both the tagged rules and the
# staged build and compared (tests/test_model_tagged.py), for a break that changes a result without refusing a build.
STAGE = ("src/model/stage.py", ["tests/test_model_stage.py"])
BOUNDARY = "tests/test_model_tagged.py::test_boundary_cases_match"
TAGGED = ("src/model/rules.py", [BOUNDARY])
TAGGED_STAGE = ("src/model/stage.py", [BOUNDARY])
# The build (src/model/build.py): DuckDB's limits and temp folder, the options, and the model folder written whole.
BUILD = ("src/model/build.py", ["tests/test_model_build.py"])
# The nightly build (src/nightly/, docs/nightly-model.md): its S3 calls and the in-memory bucket its tests use.
NIGHTLY_BUCKET = ("src/nightly/bucket.py", ["tests/test_nightly_bucket.py"])
NIGHTLY_ARCHIVE = ("src/nightly/archive.py", ["tests/test_nightly_archive.py"])
# The nightly build's measurements (src/nightly/measure.py): peak memory, the sampled peak, the staging time.
NIGHTLY_MEASURE = ("src/nightly/measure.py", ["tests/test_nightly_measure.py"])
# The nightly build's output (src/nightly/output.py): the manifest, the write-once uploads, the pointer, the clean-up.
NIGHTLY_OUTPUT = ("src/nightly/output.py", ["tests/test_nightly_output.py"])
# The nightly run (src/nightly/handler.py): the steps in their order, the build's folders and limits, the pings.
NIGHTLY_HANDLER = ("src/nightly/handler.py", ["tests/test_nightly_handler.py"])
# The nightly build as a program of its own (src/nightly/task.py): its limit, the hard stop, the reason in the ping.
NIGHTLY_TASK = ("src/nightly/task.py", ["tests/test_nightly_task.py"])
# The nightly build's stack (model-stack/): its template, the DuckDB layer's pin and the folder's own samconfig.toml;
# and the collector's requirements, which must never gain DuckDB (docs/nightly-model.md, section 7). The check edits
# src/requirements.txt only while its entry runs, and restores it. The deploy script's tests read the folder's
# samconfig.toml too: the script refuses one that does not name the model's stack.
MODEL_STACK = ("model-stack/template.yaml", ["tests/test_model_stack.py"])
MODEL_LAYER = ("model-stack/layer/requirements.txt", ["tests/test_model_stack.py"])
MODEL_SAMCONFIG = ("model-stack/samconfig.toml", ["tests/test_model_stack.py", "tests/test_deploy_nightly.py"])
COLLECTOR_REQUIREMENTS = ("src/requirements.txt", ["tests/test_model_stack.py"])
# The deploy script (scripts/deploy_nightly.sh): identity first, the model's stack and its own build folder named, the
# address read with echo off at a terminal and never printed (docs/nightly-model.md, section 5).
DEPLOY_NIGHTLY = ("scripts/deploy_nightly.sh", ["tests/test_deploy_nightly.py"])
# The comparison script (scripts/nightly_check.py): the Lambda's tables fetched with their hashes checked, the same
# boards laid out from data/ with the digests compared, the model code's fingerprint, and the four checks
# (docs/nightly-model.md, "The frozen record").
NIGHTLY_CHECK = ("scripts/nightly_check.py", ["tests/test_nightly_check.py"])
# One run of the container task by hand (scripts/run_task.sh): the identity, the options, the bucket named first, a call
# AWS accepts without starting anything, the waits, and what AWS says of the stopped task (docs/nightly-container.md,
# section 6).
RUN_TASK = ("scripts/run_task.sh", ["tests/test_run_task.py"])
# The container image of the nightly build (docs/nightly-container.md, section 2). No text broken here holds the base
# image's patch number or its digest: Dependabot's monthly pull request changes both, and must not make an entry stale.
IMAGE_RECIPE = ("model-task-stack/Dockerfile", ["tests/test_model_task_image.py"])
IMAGE_PINS = ("model-task-stack/requirements.txt", ["tests/test_model_task_image.py"])  # DuckDB and boto3, as the Mac's
IMAGE_CONTEXT = (".dockerignore", ["tests/test_model_task_image.py"])  # what Docker may see of the checkout
IMAGE_IMPORTS = ("src/nightly/measure.py", ["tests/test_model_task_image.py"])  # no import the image does not hold
IMAGE_CI = (".github/workflows/ci.yml", ["tests/test_model_task_image.py"])  # the job that builds and checks it
IMAGE_BUMPS = (".github/dependabot.yml", ["tests/test_model_task_image.py"])  # the monthly pull request for its base
IMAGE_CHECK = ("scripts/image_check.sh", ["tests/test_image_check.py"])  # what a built image must be to be pushed
# The two stacks of the nightly build as a container task (docs/nightly-container.md, sections 1, 4 and 5): the image
# store and the trial bucket, then the task with its schedule, network, roles and log; the folder's samconfig.toml; and
# the line of CI that lints every template.
TASK_BASE = ("model-task-stack/base.yaml", ["tests/test_model_task_stack.py"])
TASK_STACK = ("model-task-stack/template.yaml", ["tests/test_model_task_stack.py"])
TASK_SAMCONFIG = ("model-task-stack/samconfig.toml", ["tests/test_model_task_stack.py", "tests/test_deploy_task.py"])
TASK_CI = (".github/workflows/ci.yml", ["tests/test_model_task_stack.py"])
# The task's deploy script (docs/nightly-container-plan.md, decisions 2 to 6): both words always given and a change of
# bucket asked twice, the image built once a commit and named by its digest, no token or ping address shown.
DEPLOY_TASK = ("scripts/deploy_task.sh", ["tests/test_deploy_task.py"])
# The nightly site publish (src/publisher/, docs/nightly-site.md): the site bucket's S3 calls; the built folder's files,
# typed as scripts/publish.sh types them, and the site code's fingerprint.
PUBLISHER_BUCKET = ("src/publisher/bucket.py", ["tests/test_publisher_bucket.py"])
PUBLISHER_SITE = ("src/publisher/site.py", ["tests/test_publisher_site.py"])
# The upload: the bucket's name and the deletions guarded; new files, then replaced ones, the front page last, then the
# deletions; the listing after compared with the build.
PUBLISHER_UPLOAD = ("src/publisher/upload.py", ["tests/test_publisher_upload.py"])
# Reading the model: latest.json read once, a missing one no model; a model of other model code refused; the three
# tables timeline.load.load() reads fetched, each checked by size and SHA-256.
PUBLISHER_SOURCE = ("src/publisher/source.py", ["tests/test_publisher_source.py"])
# The state bucket: the state between nights replaced only while it is the object read; the dated note of each publish
# written once, its times in --first-upload's form; the email only when the waiting list gains a code.
PUBLISHER_NOTES = ("src/publisher/notes.py", ["tests/test_publisher_notes.py"])
WORDS_NOTES = ("src/timeline/words.py", ["tests/test_publisher_notes.py"])  # the verdict's date, the page's and the email's
# The night (src/publisher/handler.py): read, build, check and upload in the design's order; nothing new uploads
# nothing; the board's age, the wording and the guards stop a night before the upload; the dated note after the
# listing matched, the email only when a name waits, the state last; the work folder, the pings and the drill.
PUBLISHER_HANDLER = ("src/publisher/handler.py", ["tests/test_publisher_handler.py"])
# The weather service's one module (src/publisher/open_meteo.py, docs/forecast-model.md, "Where it runs"): the first
# refusal stops the calls within moments of its first lines, whatever its body holds, and nothing is asked twice; a
# fault loses one airport alone, 300 seconds in all, no redirect followed, the airports called one at a time, in the
# order given.
OPEN_METEO = ("src/publisher/open_meteo.py", ["tests/test_publisher_open_meteo.py"])
# The forecast model's trial (src/timeline/trial.py, docs/forecast-model.md, "The test" and "The public accuracy
# record"): which flights are scored and from which stored chance file, when a half's test closes, the weather's own
# test, the three parts of the bar, the luck, the verdict's file and the table.
TRIAL = ("src/timeline/trial.py", ["tests/test_forecast_trial.py"])
# Learning the forecast's weights (src/timeline/learn.py, docs/forecast-model.md, "What is learned, and when"): each
# night's records as the list had shown them, the night a flight is read from, every pair and the blend scored on the
# same flights, ties, and what the command says.
LEARN = ("src/timeline/learn.py", ["tests/test_forecast_learn.py"])
# The publish stack (publish-stack/, docs/nightly-site.md, sections 1, 5, 6, 8 and 10): its template, the layer's
# DuckDB and tzdata pins and the folder's own samconfig.toml; and the development requirements' tzdata, the release CI
# tests the site's Israel time with. The deploy script's tests read the folder's samconfig.toml too: the script refuses
# one that does not name the publish stack.
PUBLISH_STACK = ("publish-stack/template.yaml", ["tests/test_publish_stack.py"])
PUBLISH_LAYER = ("publish-stack/layer/requirements.txt", ["tests/test_publish_stack.py"])
PUBLISH_SAMCONFIG = ("publish-stack/samconfig.toml", ["tests/test_publish_stack.py", "tests/test_deploy_publish.py"])
DEV_REQUIREMENTS = ("requirements-dev.txt", ["tests/test_publish_stack.py"])
# The publish stack's deploy script (scripts/deploy_publish.sh): identity first, both bucket names read from their
# stacks and checked, the publish stack and its own build folder named, HEAD's commit passed, the ping address read with
# echo off at a terminal and neither address printed (docs/nightly-site.md, "Deploy and prove").
DEPLOY_PUBLISH = ("scripts/deploy_publish.sh", ["tests/test_deploy_publish.py"])
# The proof script (scripts/publish_check.py): the newest dry run's file list against a build on this machine of the
# same model, by key, size, SHA-256 and content type, with both code fingerprints checked first (docs/nightly-site.md,
# "Deploy and prove").
PUBLISH_CHECK = ("scripts/publish_check.py", ["tests/test_publish_check.py"])
# The script that fetches what the nightly job last published from (scripts/fetch_published.py): the build the state
# file names, the stored weather, chance and verdict files, a folder in use refused, nothing kept of a run that stopped.
FETCH_PUBLISHED = ("scripts/fetch_published.py", ["tests/test_fetch_published.py"])
# The forecast model's one-time tools: the past nights' weather, paced and resumable, and the count that sets the
# bad-weather limits with no result beside it (docs/forecast-model.md, "Bad weather: the one new factor").
PAST_WEATHER = ("scripts/past_weather.py", ["tests/test_past_weather.py"])
WEATHER_LIMITS = ("scripts/weather_limits.py", ["tests/test_weather_limits.py"])
# The nightly record's bucket (src/recorder/bucket.py): the versions at exactly one key, every page of them, delete
# markers included; the locked put with its condition and the archive's lock; and the in-memory bucket the night's tests
# run on, which refuses a put over a current version, writes over a delete marker and reads nothing through one
# (docs/nightly-record.md, section 4).
RECORDER_BUCKET = ("src/recorder/bucket.py", ["tests/test_recorder_bucket.py"])
# The nightly record's keys, note and emails (src/recorder/notes.py, docs/nightly-record.md, sections 4, 5, 6 and 9):
# the keys to the second, a marker named by 12 hex characters, the text kept byte for byte with its own hash, the
# archive's four facts required and its bucket's name left out, the four frozen files, the gate as the text gives it,
# each sign's lift.passes, and no count in an email.
RECORDER_NOTES = ("src/recorder/notes.py", ["tests/test_recorder_notes.py"])
# The stored result and the frozen call (src/recorder/frozen.py, docs/nightly-record.md, section 3, "Copy, then run" and
# "What the function reads afterwards"; section 4, "So the function checks"): one version and no delete marker, the
# version read checked against the one listed, the copy where the frozen code reads it, exactly --model and --out with
# absolute folders, the work folder current and the old one restored, exits 0 and 1 the answers, SystemExit caught,
# progress.json read as JSON, and a result written tonight the same bytes as tonight's progress.
RECORDER_FROZEN = ("src/recorder/frozen.py", ["tests/test_recorder_frozen.py"])
# The stored result's two checks, added after the build (src/recorder/frozen.py; docs/nightly-record.md, section 4,
# "Two checks added after the build"), each removed and caught by the night it protects: the gate's marker with no
# result (a result deleted for good after the gate's email), and the night's labels (a hand upload before the gate);
# and the labels the gate night stores, given back by the in-memory bucket so that the next night passes.
RECORDER_REMOVED = ("src/recorder/frozen.py", [
    "tests/test_recorder_handler.py::test_a_result_removed_after_the_gate_stops_the_night_and_the_dry_run"])
RECORDER_UNLABELLED = ("src/recorder/frozen.py", [
    "tests/test_recorder_handler.py::test_a_hand_upload_before_the_gate_stops_the_night"])
RECORDER_ROUND_TRIP = ("src/recorder/bucket.py", [
    "tests/test_recorder_handler.py::test_the_gate_nights_result_passes_the_next_night"])
# The gate's marker is listed, not read (the fix wave after the follow-up's review): a hand's plain delete on top of it
# hides it from a read of the current object; a delete marker alone at its key is no marker.
RECORDER_MARKER_HIDDEN = ("src/recorder/frozen.py", [
    "tests/test_recorder_frozen.py::test_a_marker_deleted_by_hand_still_stops"])
RECORDER_MARKER_GONE = ("src/recorder/frozen.py", [
    "tests/test_recorder_frozen.py::test_a_marker_deleted_for_good_is_no_marker"])
# The nightly record's night (src/recorder/handler.py, docs/nightly-record.md, "What one night does", steps 1 to 11):
# the work folder emptied first, the extensions and the model's code checked, the stored result checked, the note
# written once and locked, the first result stored once, locked, after it and only when none was, a raced or failed
# put failing the night, a dry run storing only its own file, each email marked only after its send and once for each
# differing text, a topic with no confirmed subscription failing the night after the files are stored, the pings, and
# no count in the summary; the guard on what src/recorder/ may import or use of the frozen record.
RECORDER_HANDLER = ("src/recorder/handler.py", ["tests/test_recorder_handler.py"])
# A subscription count the night cannot read is taken as zero, and the night fails once its files are stored; a dry run
# fails where it reads it (docs/nightly-record.md, "What one night does", step 10, and call 9).
RECORDER_UNREAD = ("src/recorder/handler.py", [
    "tests/test_recorder_handler.py::test_a_count_that_cannot_be_read_sends_nothing_stores_everything_and_fails"])
RECORDER_UNREAD_DRY_RUN = ("src/recorder/handler.py", [
    "tests/test_recorder_handler.py::test_a_dry_run_fails_on_a_count_that_cannot_be_read"])
# The guard on what src/recorder/ may use of the frozen record lives in the test file itself
# (tests/test_recorder_handler.py, misdeeds): an import of timeline or model under another name is refused, so
# the break is written into that file and its own refused cases must catch it.
RECORDER_HANDLER_GUARD = ("tests/test_recorder_handler.py", ["tests/test_recorder_handler.py"])
# The record stack (record-stack/, docs/nightly-record.md, sections 1, 4, 7, 8 and 10): its template, the layer's
# DuckDB and tzdata pins and the folder's own samconfig.toml.
RECORD_STACK = ("record-stack/template.yaml", ["tests/test_record_stack.py"])
RECORD_LAYER = ("record-stack/layer/requirements.txt", ["tests/test_record_stack.py"])
RECORD_SAMCONFIG = ("record-stack/samconfig.toml", ["tests/test_record_stack.py", "tests/test_deploy_record.py"])
# The record stack's deploy script (scripts/deploy_record.sh): deploy_publish.sh's checks less the site bucket's, and
# the tag guard: the four frozen timeline files held to tag record-v1, read as a tag only, before any AWS call and
# again before the commit is read (docs/nightly-record.md, "Deploy and prove" and section 10, "Packaging").
DEPLOY_RECORD = ("scripts/deploy_record.sh", ["tests/test_deploy_record.py"])
# The nightly record's proof script (scripts/record_check.py, docs/nightly-record.md, "Deploy and prove", steps 5 and
# 6): the newest dry run's text, byte for byte, and its exit code against a run on this machine of the frozen code on
# the same model, the stored result placed as the function placed it and its SHA-256 checked, the recorder's, the four
# frozen files' and the model code's fingerprints checked first, and neither the text nor the frozen code's lines
# printed.
RECORD_CHECK = ("scripts/record_check.py", ["tests/test_record_check.py"])
# The forecast model (docs/forecast-model.md). The recipe's values and switches; and the free rules it uses, each broken
# where it lives and caught by the one file the recipe's tag holds, whatever else catches it.
RECIPE = ("src/timeline/recipe.py", ["tests/test_forecast_recipe.py"])
AIRPORTS = ("src/timeline/airports.py", ["tests/test_forecast_recipe.py"])
FREE_RULES = ["tests/test_forecast_free_rules.py"]
FREE_DISPLAY = ("src/timeline/display.py", FREE_RULES)
FREE_FLIGHTS = ("src/timeline/flights.py", FREE_RULES)
FREE_VIEWS = ("src/timeline/views.py", FREE_RULES)
FREE_WORDS = ("src/timeline/words.py", FREE_RULES)
WEATHER = ("src/timeline/weather.py", ["tests/test_forecast_weather.py"])
POOLED = ("src/timeline/pooled.py", ["tests/test_forecast_pooled.py"])
INPUTS = ("src/timeline/inputs.py", ["tests/test_forecast_files.py"])
CHANCES = ("src/timeline/chances.py", ["tests/test_forecast_files.py"])
# The one calculation a night: put together, handed to the pages and to the chance file, and read from the inputs folder.
FORECAST_BUILD = ["tests/test_forecast_build.py"]
FORECAST = ("src/timeline/forecast.py", FORECAST_BUILD)
FORECAST_SITE = ("src/timeline/build.py", FORECAST_BUILD)
FORECAST_VIEWS = ("src/timeline/views.py", FORECAST_BUILD)
FREE_SITE = ("src/timeline/build.py", FREE_RULES)
FREE_INPUTS = ("src/timeline/inputs.py", FREE_RULES)
# Which day ahead carries which chance was once the flight page's own rule: broken where it is decided now, and still
# caught on the page.
CHANCES_VIEWS = ("src/timeline/chances.py", ["tests/test_timeline_views.py"])
SITE_VIEWS = ("src/timeline/build.py", ["tests/test_timeline_views.py"])
# What a flight page says of its chances once a half has passed its test (docs/forecast-model-words.md, W-page): the facts
# gathered in forecast.py and pooled.py, the words made of them, and the page that prints them.
PAGE_FACTS = ("src/timeline/forecast.py", ["tests/test_timeline_views.py"])
# The past flights' weather, read for the level and the weather numbers: seen in a whole build.
CHANCES_BUILD = ("src/timeline/chances.py", FORECAST_BUILD)
# The forecast's part of a night (src/publisher/forecast_files.py and its place in handler.py): one weather run fetched
# and stored once, whatever arrives; the stored files read before the build; every chance stored before the first page;
# what the service, the code and the bucket can each stop; and the third night without weather, after the state.
FORECAST_NIGHT = ["tests/test_publisher_forecast.py"]
FORECAST_FILES = ("src/publisher/forecast_files.py", FORECAST_NIGHT)
FORECAST_HANDLER = ("src/publisher/handler.py", FORECAST_NIGHT)
# Decision night (docs/forecast-model.md, "Decision night"): the verdict stored once between the chance file and the
# first page, the site that follows it, the owner's one email after the state and its marker after that, each half by
# itself, and nothing said of a half before then. Which chance a page shows after a verdict is a free rule held by its
# result, as the others are.
DECISION = ["tests/test_publisher_verdict.py"]
DECISION_HANDLER = ("src/publisher/handler.py", DECISION)
DECISION_FILES = ("src/publisher/forecast_files.py", DECISION)
DECISION_TRIAL = ("src/timeline/trial.py", DECISION)
DECISION_FORECAST = ("src/timeline/forecast.py", DECISION)
DECISION_SITE = ("src/timeline/build.py", DECISION)
DECISION_CHECK = ("src/timeline/check.py", DECISION)
FREE_FORECAST = ("src/timeline/forecast.py", FREE_RULES)

# The two loops over the groups of flights in src/model/rules.py, told apart by the table each writes.
OBSERVATIONS_LOOP = 'in enumerate(FLIGHT_GROUPS):\n        into = "CREATE OR REPLACE TABLE observations AS"'
BOARDS_SEEN_LOOP = 'in enumerate(FLIGHT_GROUPS):\n        into = "CREATE OR REPLACE TEMP TABLE seen AS"'
# name -> (file, text as it stands, the broken replacement) ; model entries use MODEL below
MODEL_MUTATIONS = {
    "R9 sightings ignored, a snapshot confirms only itself": ("coalesce(s.last_sighting, b.fetched_at) AS confirmed_until", "b.fetched_at AS confirmed_until"),
    "R9 gap measured from the store, not the last sighting": ("epoch(fetched_at - lag(confirmed_until) OVER w)::BIGINT AS gap_before_s", "epoch(fetched_at - lag(fetched_at) OVER w)::BIGINT AS gap_before_s"),
    "R9 a repeated store's receipt not a sighting": ("            FROM base b JOIN receipts r\n              ON r.run_started_at >= b.fetched_at", "            FROM base b JOIN (SELECT * FROM receipts WHERE action = 'unchanged') r\n              ON r.run_started_at >= b.fetched_at"),
    "R9 the next snapshot's own receipt credited to the one before": ("AND (b.next_fetched_at IS NULL OR r.run_started_at < b.next_fetched_at)\n            GROUP BY b.snapshot_id", "AND (b.next_fetched_at IS NULL OR r.run_started_at < b.next_fetched_at + INTERVAL 1 SECOND)\n            GROUP BY b.snapshot_id"),
    "R9 a sighting of other content not refused": ("    if misplaced:", "    if False:"),
    "R4 hole measured from the last store, not the last sighting": ("          AND epoch(n.first_seen_at - o.last_confirmed_at) <= {GAP_HOURS} * 3600", "          AND epoch(n.first_seen_at - o.last_seen_at) <= {GAP_HOURS} * 3600"),
    "R3 previous appearance from the store, not the last sighting": ("                   lag(s.confirmed_until) OVER w AS prev_observed_at,", "                   lag(r.fetched_at) OVER w AS prev_observed_at,"),
    "R7 last seen from the store, not the last sighting": ("                   max(s.snap_rn) AS last_rn, max(s.confirmed_until) AS last_seen_at", "                   max(s.snap_rn) AS last_rn, max(r.fetched_at) AS last_seen_at"),
    "R8 announced after from the store, not the last sighting": ("            SELECT k.flight_id, max(s.confirmed_until) AS cancel_announced_after", "            SELECT k.flight_id, max(r.fetched_at) AS cancel_announced_after"),
    "R1 ambiguous hour resolved to the later instant": ("WHEN il_idt_ok(t) THEN t - INTERVAL 3 HOUR", "WHEN il_ist_ok(t) THEN t - INTERVAL 2 HOUR"),
    "R1 no nonexistent flag": ("CREATE MACRO il_nonexistent(t) AS NOT il_idt_ok(t) AND NOT il_ist_ok(t)", "CREATE MACRO il_nonexistent(t) AS false"),
    "R2 duplicates kept": ("        WHERE key_rank = 1\n", "\n"),
    "R2 repeated snapshots kept": ("WHERE NOT repeat AND NOT incomplete AND receipt IN ('receipted', 'legacy'))", "WHERE NOT incomplete AND receipt IN ('receipted', 'legacy'))"),
    "R2 missing total not refused": ("    if no_total:", "    if False:"),
    "R2 incomplete snapshots kept": ("                          count(*) < max(declared_total) AS incomplete", "                          false AS incomplete"),
    "R2 conflict keeps highest id": ("PARTITION BY snapshot_id, {key} ORDER BY row_id)", "PARTITION BY snapshot_id, {key} ORDER BY row_id DESC)"),
    "R3 counters not tracked": ('"est_local", "status", "status_he", "terminal", "counters", "zone",', '"est_local", "status", "status_he", "terminal", "zone",'),
    "R3 unchanged rows emitted": ("WHERE change_kind <> 'change' OR len(changed_fields) > 0", "WHERE true"),
    "R3 groups cut on the row's key, not the flight's id": ("            WHERE {group}\n            WINDOW", "            WHERE {group.replace('k.flight_id', 'r.key_id')}\n            WINDOW"),
    "R3 first group skipped": (OBSERVATIONS_LOOP, OBSERVATIONS_LOOP.replace("FLIGHT_GROUPS", "FLIGHT_GROUPS[1:]")),
    "R3 last group skipped": (OBSERVATIONS_LOOP, OBSERVATIONS_LOOP.replace("FLIGHT_GROUPS", "FLIGHT_GROUPS[:-1]")),
    "R3 one group run twice": (OBSERVATIONS_LOOP, OBSERVATIONS_LOOP.replace("FLIGHT_GROUPS", "FLIGHT_GROUPS[:8] + FLIGHT_GROUPS[7:]")),
    "R3 first group given a lower bound": ("""(f"k.flight_id < '{FLIGHT_GROUP_STARTS[0]}'",""", """(f"k.flight_id >= '0' AND k.flight_id < '{FLIGHT_GROUP_STARTS[0]}'","""),
    "R3 last group given an upper bound": ("""f"k.flight_id >= '{FLIGHT_GROUP_STARTS[-1]}'")""", """f"k.flight_id >= '{FLIGHT_GROUP_STARTS[-1]}' AND k.flight_id < 'g'")"""),
    "R3 an id equal to a group's start in no group": ("k.flight_id >= '{start}' AND", "k.flight_id > '{start}' AND"),
    "R3 all flights in one group": (OBSERVATIONS_LOOP, OBSERVATIONS_LOOP.replace("FLIGHT_GROUPS", '["true"]')),
    "R3 groups run in reverse order": (OBSERVATIONS_LOOP, OBSERVATIONS_LOOP.replace("FLIGHT_GROUPS", "FLIGHT_GROUPS[::-1]")),
    "R3 a group's rows left unsorted": ("        ORDER BY flight_id, snap_rn\n", "\n"),
    "R4 window 24h": ("RETIME_WINDOW_HOURS = 12", "RETIME_WINDOW_HOURS = 24"),
    "R4 terminal new status allowed": ("WHERE o.last_status NOT IN ({terminal}) AND n.first_status NOT IN ({terminal})", "WHERE o.last_status NOT IN ({terminal})"),
    "R4 links across gaps": ("          AND epoch(n.first_seen_at - o.last_confirmed_at) <= {GAP_HOURS} * 3600\n", "\n"),
    "R4 any later snapshot": ("AND n.first_rn = o.last_rn + 1", "AND n.first_rn > o.last_rn"),
    "R4 ties linked": ("WHERE r_old = 1 AND n_old = 1 AND r_new = 1 AND n_new = 1", "WHERE r_old = 1 AND r_new = 1"),
    "R5 est not in group key": ("coalesce(r.est_local::VARCHAR, ''), coalesce(r.terminal::VARCHAR, '')", "coalesce(r.terminal::VARCHAR, '')"),
    "R5 group at first appearance": ("arg_max(struct_pack(snapshot_id := r.snapshot_id,", "arg_min(struct_pack(snapshot_id := r.snapshot_id,"),
    "R6 operator by string order": ("ORDER BY try_cast(regexp_extract(flight_no, '[0-9]+') AS INTEGER) NULLS LAST, airline, flight_id", "ORDER BY flight_no, airline, flight_id"),
    "R7 vanished and dropped swapped": ("THEN 'vanished'\n                    ELSE 'dropped' END", "THEN 'dropped'\n                    ELSE 'vanished' END"),
    "R7 gap threshold 3h": ("GAP_HOURS = 1", "GAP_HOURS = 3"),
    "R8 upper bound from first canceled": ("epoch(o.canceled_sched.sched_utc - b.cancel_announced_after) / 60 AS cancel_lead_max_min", "epoch(o.canceled_sched.sched_utc - o.canceled_first_seen_at) / 60 AS cancel_lead_max_min"),
    "R8 never censored": ("OR o.canceled_first_seen_at - b.cancel_announced_after > INTERVAL {GAP_HOURS} HOUR END AS cancel_lead_censored", "END AS cancel_lead_censored"),
    "R4 many-to-one linked": ("WHERE r_old = 1 AND n_old = 1 AND r_new = 1 AND n_new = 1", "WHERE r_old = 1 AND n_old = 1"),
    "R4 adjacency from the old key's first snapshot": ("AND n.first_rn = o.last_rn + 1", "AND n.first_rn = o.first_rn + 1"),
    "R4 old key judged by first status": ("WHERE o.last_status NOT IN ({terminal})", "WHERE o.first_status NOT IN ({terminal})"),
    "R4 window without abs": ("AND abs(epoch(n.sched_utc - o.sched_utc)) <= {RETIME_WINDOW_HOURS} * 3600", "AND epoch(n.sched_utc - o.sched_utc) <= {RETIME_WINDOW_HOURS} * 3600"),
    "R5 terminal not in group key": ("coalesce(r.terminal::VARCHAR, ''), coalesce(r.counters, '')", "coalesce(r.counters, '')"),
    "R5 direction not in group key": ("r.snapshot_id, r.direction, r.airport, r.sched_local::VARCHAR,", "r.snapshot_id, r.airport, r.sched_local::VARCHAR,"),
    "R5 scheduled time not in group key": ("r.snapshot_id, r.direction, r.airport, r.sched_local::VARCHAR,", "r.snapshot_id, r.direction, r.airport,"),
    "R6 no airline tie-break": ("NULLS LAST, airline, flight_id", "NULLS LAST, flight_id"),
    "R7 horizon 6h": ("VANISH_HORIZON_HOURS = 1", "VANISH_HORIZON_HOURS = 6"),
    "R7 gap from first appearance": ("WHEN nxt.fetched_at - s.last_seen_at > INTERVAL {GAP_HOURS} HOUR THEN 'gap'", "WHEN nxt.fetched_at - o.first_seen_at > INTERVAL {GAP_HOURS} HOUR THEN 'gap'"),
    "R5 codeshare filter on the flight's own row": (
        "FROM r WHERE group_key IN (SELECT group_key FROM at_last) GROUP BY group_key",
        "FROM r WHERE (flight_id || group_key) IN (SELECT flight_id || group_key FROM at_last) GROUP BY group_key"),
    "R5 codeshare filter on the first appearance": (
        "FROM r WHERE group_key IN (SELECT group_key FROM at_last) GROUP BY group_key",
        "FROM r WHERE group_key IN (SELECT arg_min({group_key}, s.snap_rn) FROM rows r JOIN keymap k USING (key_id) "
        "JOIN snapshots s USING (snapshot_id) GROUP BY k.flight_id) GROUP BY group_key"),
    "R5 every group's members listed, not only the groups a flight ends in": (
        "FROM r WHERE group_key IN (SELECT group_key FROM at_last) GROUP BY group_key", "FROM r GROUP BY group_key"),
    "R5 every sighting held with its group key": ("WITH r AS NOT MATERIALIZED (", "WITH r AS MATERIALIZED ("),
    "R5 basis from the last sighting's own counters, NULL included": (
        "arg_max(r.counters, s.snap_rn) AS counters", "arg_max(struct_pack(c := r.counters), s.snap_rn).c AS counters"),
    "R5 basis skips empty counters as it skips NULL": (
        "arg_max(r.counters, s.snap_rn) AS counters", "arg_max(nullif(r.counters, ''), s.snap_rn) AS counters"),
    "R5 group key from the last counters that are not NULL": (
        "SELECT flight_id, {group_key} AS group_key, counters FROM last_seen",
        "SELECT flight_id, {group_key.replace('r.counters', 'counters')} AS group_key, counters FROM last_seen"),
    "R5 codeshare_size of another type": ("len(g.members) AS codeshare_size", "len(g.members)::INTEGER AS codeshare_size"),
    "R7 every flight's boards counted at once": (BOARDS_SEEN_LOOP, BOARDS_SEEN_LOOP.replace("FLIGHT_GROUPS", '["true"]')),
    "R7 boards counted in groups cut on the row's key, not the flight's id": ("            WHERE {group}\n            GROUP BY k.flight_id", "            WHERE {group.replace('k.flight_id', 'r.key_id')}\n            GROUP BY k.flight_id"),
    "R7 boards not counted for the last group": (BOARDS_SEEN_LOOP, BOARDS_SEEN_LOOP.replace("FLIGHT_GROUPS", "FLIGHT_GROUPS[:-1]")),
    "R7 boards counted twice for one group": (BOARDS_SEEN_LOOP, BOARDS_SEEN_LOOP.replace("FLIGHT_GROUPS", "FLIGHT_GROUPS[:8] + FLIGHT_GROUPS[7:]")),
    "R7 boards counted in another type": ("count(DISTINCT r.snapshot_id) AS snapshots_seen", "count(DISTINCT r.snapshot_id)::INTEGER AS snapshots_seen"),
    "Final state from a bare arg_max (NULL skipped)": ("o.fin.est_local AS est_local_final, o.fin.est_utc AS est_utc_final,", "coalesce(o.fin.est_local, o.fst.sched_local) AS est_local_final, o.fin.est_utc AS est_utc_final,"),
    "R8 uncanceled never": ("o.canceled_rn IS NOT NULL AND o.last_not_canceled_rn > o.canceled_rn AS uncanceled", "false AS uncanceled"),
    "reader buffer 256 MB": ("MAX_REPLY_BYTES = 32 * 1024 * 1024", "MAX_REPLY_BYTES = 256 * 1024 * 1024"),
    "receipts ignored": ("CASE WHEN st.snapshot_id IS NOT NULL THEN 'receipted'", "CASE WHEN false THEN 'receipted'"),
    "everything legacy": ("WHEN (b.first_receipt IS NULL OR n.fetched_at < b.first_receipt)\n                         AND n.fetched_at < TIMESTAMP '{RECEIPTS_SINCE}' THEN 'legacy'", "WHEN true THEN 'legacy'"),
    "legacy cutover at the newest receipt": ("WHEN (b.first_receipt IS NULL OR n.fetched_at < b.first_receipt)", "WHEN (b.first_receipt IS NULL OR n.fetched_at < b.newest_receipt)"),
    "legacy without the known start of receipts": ("                         AND n.fetched_at < TIMESTAMP '{RECEIPTS_SINCE}' THEN 'legacy'", "                         THEN 'legacy'"),
    "first receipt from stored receipts only": ("min(run_started_at) AS first_receipt", "min(run_started_at) FILTER (WHERE action = 'stored') AS first_receipt"),
    "known orphan only before the newest receipt": ("WHEN n.snapshot_id IN ({orphans}) THEN 'orphan'", "WHEN n.snapshot_id IN ({orphans}) AND n.fetched_at <= b.newest_receipt THEN 'orphan'"),
    "superseded ignores the hash": ("WHEN n.next_sha = n.sha AND n.next_id IN (SELECT snapshot_id FROM st) THEN 'superseded'", "WHEN n.next_id IN (SELECT snapshot_id FROM st) THEN 'superseded'"),
    "superseded without a receipted copy": ("WHEN n.next_sha = n.sha AND n.next_id IN (SELECT snapshot_id FROM st) THEN 'superseded'", "WHEN n.next_sha = n.sha THEN 'superseded'"),
    "superseded never": ("WHEN n.next_sha = n.sha AND n.next_id IN (SELECT snapshot_id FROM st) THEN 'superseded'", "WHEN false THEN 'superseded'"),
    "pending and orphan snapshots kept": ("AND NOT incomplete AND receipt IN ('receipted', 'legacy'))", "AND NOT incomplete)"),
    "repeat check over dropped snapshots": ("WITH c AS (SELECT * FROM snapshot_files WHERE NOT incomplete AND receipt IN ('receipted', 'legacy')),", "WITH c AS (SELECT * FROM snapshot_files WHERE NOT incomplete),"),
    "known orphans ignored": ("WHEN n.snapshot_id IN ({orphans}) THEN 'orphan'", "WHEN false THEN 'orphan'"),
    "pending grace 60 min": ("PENDING_GRACE_MINUTES = 35", "PENDING_GRACE_MINUTES = 60"),
    "pending grace 5 min": ("PENDING_GRACE_MINUTES = 35", "PENDING_GRACE_MINUTES = 5"),
    "newest receipt from stored receipts only": ("max(run_started_at) AS newest_receipt FROM receipts),", "max(run_started_at) FILTER (WHERE action = 'stored') AS newest_receipt FROM receipts),"),
    "stale receipts not refused": ("    if stale:", "    if False:"),
    "unreceipted snapshots not refused": ("    if unreceipted:", "    if False:"),
    "receipt mismatch not refused": ("    if differ:", "    if False:"),
    "receipt mismatch on rows only": ("(file_rows <> receipt_rows OR file_pages <> receipt_pages)", "(file_rows <> receipt_rows)"),
    "receipt without files not refused": ("    if missing:", "    if False:"),
    "unknown receipt version accepted": ("    if odd:", "    if False:"),
}



COLLECTOR_MUTATIONS = {
    "status-check timeout 999 s": (CORE, "SHOW_TIMEOUT = 20.0", "SHOW_TIMEOUT = 999.0"),
    "download timeout 1 ms": (CORE, "SEARCH_TIMEOUT = 45.0", "SEARCH_TIMEOUT = 0.001"),
    "full fetch every 29 min": (CORE, "FULL_FETCH_EVERY = timedelta(minutes=30)", "FULL_FETCH_EVERY = timedelta(minutes=29)"),
    "pending window 11 min": (CORE, "PENDING_WINDOW = timedelta(minutes=10)", "PENDING_WINDOW = timedelta(minutes=11)"),
    "gzip with a timestamp": (CORE, "gzip.compress(page.body, mtime=0)", "gzip.compress(page.body, mtime=12345)"),
    "user agent not checked": (CORE, '    if "+http" not in user_agent or "@" not in user_agent:', "    if False:"),
    "body size not capped": (CORE, "    if len(body) > MAX_BODY_BYTES:", "    if False:"),
    "redirects to any host": (CORE, "        if (new.scheme, new.netloc) != (old.scheme, old.netloc):", "        if False:"),
    "redirects to any scheme": (CORE, "        if (new.scheme, new.netloc) != (old.scheme, old.netloc):", "        if new.netloc != old.netloc:"),
    "state written before the pages": (CORE, "    keys = []\n    for i, page in enumerate(pages):", "    store.write_state({**new_state, \"sha256\": digest})\n    keys = []\n    for i, page in enumerate(pages):"),
    "row ids not checked": (CORE, "            if not isinstance(row_id, int) or (last_id is not None and row_id <= last_id):", "            if False:"),
    "latch failure hides the block": (CORE, "        except Exception as latch_err:  # noqa: BLE001 - the block must still be reported as a block", "        except ValueError as latch_err:  # noqa: BLE001 - the block must still be reported as a block"),
    "latch message points at the README": (CORE, "(see docs/operations.md, If it's blocked)", '(see README)'),
    "plain 404 not treated as missing state": (STORE, 'in ("NoSuchKey", "404")', 'in ("NoSuchKey",)'),
    "ping sends no body": (HANDLER, "data=message.encode()[:10000]", "data=b''"),
    "ping sends no user agent": (HANDLER, 'headers={"User-Agent": user_agent})', "headers={})"),
    "ping timeout 999": (HANDLER, "urllib.request.urlopen(req, timeout=10).close()", "urllib.request.urlopen(req, timeout=999).close()"),
    "transient failure pings /fail again": (HANDLER, '        log.error("collector failed: %s", err)\n        raise', '        log.error("collector failed: %s", err)\n        pinger(fail_url, str(err))\n        raise'),
    "user agent not checked at startup": (HANDLER, '        core.check_user_agent(env["USER_AGENT"])\n', "\n"),
    'alarm: receipt pattern double-quoted in YAML': (ALARMS, '      FilterPattern: \'"\\"receipt\\": \\"receipts/"\'', '      FilterPattern: "\\"receipt\\": \\"receipts/"'),
    'alarm: receipt pattern misses the key': (ALARMS, '      FilterPattern: \'"\\"receipt\\": \\"receipts/"\'', '      FilterPattern: \'"\\"receipt\\": \\"receipt/"\''),
    'alarm: block pattern in the wrong case': (ALARMS, '      FilterPattern: \'"BLOCKED:"\'', '      FilterPattern: \'"Blocked:"\''),
    'alarm: receipt metric renamed in the filter': (ALARMS, '          MetricName: Receipts\n', '          MetricName: Receipt\n'),
    'alarm: missed refresh compares <=': (ALARMS, '      ComparisonOperator: LessThanThreshold\n', '      ComparisonOperator: LessThanOrEqualToThreshold\n'),
    'alarm: missed refresh ignores silence': (ALARMS, '      TreatMissingData: breaching\n', '      TreatMissingData: notBreaching\n'),
    'alarm: missed refresh after 5 minutes': (ALARMS, '      EvaluationPeriods: 7\n      DatapointsToAlarm: 7\n', '      EvaluationPeriods: 1\n      DatapointsToAlarm: 1\n'),
    'alarm: missed refresh in one-minute slots': (ALARMS, '      Period: 300\n      EvaluationPeriods: 7', '      Period: 60\n      EvaluationPeriods: 7'),
    'alarm: block alarm fires on silence': (ALARMS, '      TreatMissingData: notBreaching\n', '      TreatMissingData: breaching\n'),
    'alarm: no email on OK': (ALARMS, '      AlarmActions:\n        - !Ref AlertTopic\n      OKActions:\n        - !Ref AlertTopic\n\n  BlockedAlarm:', '      AlarmActions:\n        - !Ref AlertTopic\n\n  BlockedAlarm:'),
    'alarm: collector logs as JSON': (ALARMS, '      LoggingConfig:\n        LogGroup: !Ref CollectorLogs\n', '      LoggingConfig:\n        LogGroup: !Ref CollectorLogs\n        LogFormat: JSON\n'),
    'alarm: summary logged compact': (HANDLER_LOGS, '    log.info(json.dumps(summary))\n    pinger(cfg.healthcheck_url, json.dumps(summary))', '    log.info(json.dumps(summary, separators=(",", ":")))\n    pinger(cfg.healthcheck_url, json.dumps(summary))'),
    'alarm: block logged in lower case': (HANDLER_LOGS, 'log.error("BLOCKED: %s", err)', 'log.error("blocked: %s", err)'),
    "alarm: summary's receipt key renamed": (HANDLER_LOGS, 'asdict(outcome) | {"code_sha256": core.CODE_SHA256}', '{("receipt_key" if k == "receipt" else k): v for k, v in asdict(outcome).items()} | {"code_sha256": core.CODE_SHA256}'),
    "user agent pattern dropped": (TEMPLATE, "    AllowedPattern: '.*\\+https?://.*@.*'", "    AllowedPattern: '.*'"),
    "state written before the receipt": (CORE, '    store.put_receipt(receipt_key, _receipt("stored", now, downloaded_at, last_modified, prefix, digest, pages), now)\n    new_state.update(sha256=digest, last_key=keys[0])\n    store.write_state(new_state)\n', '    new_state.update(sha256=digest, last_key=keys[0])\n    store.write_state(new_state)\n    store.put_receipt(receipt_key, _receipt("stored", now, downloaded_at, last_modified, prefix, digest, pages), now)\n'),
    "unchanged run writes no receipt": (CORE, '        store.put_receipt(receipt_key, _receipt("unchanged", now, downloaded_at, last_modified, stored_prefix, digest, pages), now)\n', "\n"),
    "unchanged trusts any last_key": (CORE, 'stored_prefix.endswith(f"Z-{digest[:12]}")', "stored_prefix"),
    "download time from the run start": (CORE, "    downloaded_at = clock()\n", "    downloaded_at = now\n"),
    "receipt key without the hash": (CORE, '{now:%H%M%S}Z-{digest[:12]}.json"', '{now:%H%M%S}Z.json"'),
    "fingerprint ignores file content": (CORE, "hashlib.sha256(path.read_bytes()).digest()", "b''"),
    "run summary without the code fingerprint": (HANDLER, 'asdict(outcome) | {"code_sha256": core.CODE_SHA256}', "asdict(outcome)"),
    "receipt not locked": (STORE, '        self._put_locked(key, body, now, ContentType="application/json")', '        self.client.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType="application/json")'),
    "receipts not writable": (TEMPLATE, '                - !Sub "${ArchiveBucket.Arn}/receipts/*"\n', ""),
    "raw synced before receipts": (SYNC, 'aws s3 sync "s3://$BUCKET/receipts/" data/receipts/ --profile "$PROFILE" --region "$REGION"\naws s3 sync "s3://$BUCKET/raw/" data/raw/ --profile "$PROFILE" --region "$REGION"', 'aws s3 sync "s3://$BUCKET/raw/" data/raw/ --profile "$PROFILE" --region "$REGION"\naws s3 sync "s3://$BUCKET/receipts/" data/receipts/ --profile "$PROFILE" --region "$REGION"'),
    "sync identity not checked": (SYNC, 'if [ "$who" != "$EXPECTED" ]; then', "if false; then"),
    "partial only at the end": (SITE, "partial = first_check > start + BOARD_KEEPS or last_check < end - BOARD_AHEAD", "partial = last_check < end - BOARD_AHEAD"),
    "partial only at the start": (SITE, "partial = first_check > start + BOARD_KEEPS or last_check < end - BOARD_AHEAD", "partial = first_check > start + BOARD_KEEPS"),
    "undated flights not refused": (SITE, "    if undated:", "    if False:"),
    "foreign folder replaced": (SITE, "        if folder.exists() and not (folder / MARKER).exists():", "        if False:"),
    "only the output folder checked": (SITE, "    for folder in (out_dir, *_siblings(out_dir)):", "    for folder in (out_dir,):"),
    "pauses only over six hours": (SITE, "gaps = counting.holes(snaps)", "gaps = [g for g in counting.holes(snaps) if g[1] - g[0] > timedelta(hours=6)]"),
    "day by first scheduled time": (SITE, "        by_day.setdefault(fl.day, []).append(fl)", "        by_day.setdefault(fl.rows[0].sched_first.date(), []).append(fl)"),
    "site: methodology page still written": (SITE, '    files["how-it-works.html"] = views.how_it_works_page(', '    files["how-it-works.html"] = files["methodology.html"] = views.how_it_works_page('),
    "site: chart without later days": (SITE, '    chart_days = shown + [i for i in infos if i.state == "ahead"]', "    chart_days = shown"),
    "site: unique check skipped": (SITE, "    flights.check_unique(rows)\n", ""),
    "site: featured without the censored flags": (SITE, 'censored = {f["flight_id"]: f["cancel_lead_censored"] for f in table}', 'censored = {f["flight_id"]: False for f in table}'),
    "site: fromhere.js not written": (SITE, '    for name in ("search.js", "fromhere.js", "style.css"):', '    for name in ("search.js", "style.css"):'),
    "site: total from flights whose time has passed": (CHANCES_SITE, "blend.records(table, obs, snaps))", 'blend.records(table, obs, [*snaps[:-1], {**snaps[-1], "confirmed_until": last + timedelta(hours=48)}]))'),
    "site: chart counted from numbers": (SITE, '    shown = [i for i in infos if i.state != "ahead"][-CHART_DAYS:]\n    chart_days = shown + [i for i in infos if i.state == "ahead"]', '    by_number = flights.day_infos([flights.ListFlight((r,), r.label, r.delayed, r, r.day, r.sched_utc_final, r.sched_utc_final) for r in rows], last_check, {i.day for i in infos if i.partial})\n    shown = [i for i in by_number if i.state != "ahead"][-CHART_DAYS:]\n    chart_days = shown + [i for i in by_number if i.state == "ahead"]'),
    "site: day counts from numbers": (SITE, "    infos = flights.day_infos(flights_, last_check,", "    infos = flights.day_infos([flights.ListFlight((r,), r.label, r.delayed, r, r.day, r.sched_utc_final, r.sched_utc_final) for r in rows], last_check,"),
    "site: chart cancelled from the counting result": (SITE, '    chart_days = shown + [i for i in infos if i.state == "ahead"]', '    chart_days = [flights.DayInfo(i.day, i.total, sum(f.day == i.day and f.result == "cancelled" for f in counting.flights(table, last_check)), i.unknown, i.state, i.partial) for i in shown + [i for i in infos if i.state == "ahead"]]'),
    "site: flight pages updated at the first record": (SITE, "views.flight_page(page_rows, partners, others, last_check, records,", "views.flight_page(page_rows, partners, others, first_check, records,"),
    "site: another-number lines not passed": (SITE, "partners, others = flights.partners(flights_, table), flights.others(flights_)", "partners, others = flights.partners(flights_, table), {}"),
    "site: counting start from the first record": (SITE, "gaps, record.TAG,\n                                                         record.COUNTING_START,", "gaps, record.TAG,\n                                                         first_check,"),
    "site: another tag on how-it-works": (SITE, "gaps, record.TAG,\n", 'gaps, "record-v2",\n'),
    "site: recent cancellations hold a flight with any number listed as cancelled": (SITE, "flights.recent_cancellations(flights_), chart_days", "flights._newest_first([fl for fl in flights_ if any(r.label == words.CANCELLED for r in fl.rows)], lambda fl: fl.rows[0]), chart_days"),
    "search: places ranked before numbers": (SEARCH, "[...exact, ...numbers, ...places]", "[...exact, ...places, ...numbers]"),
    "search: no exact tier": (SEARCH, "    if (entry.n.includes(q)) exact.push(entry);\n    else if", "    if"),
    "search: no cap": (SEARCH, "found.slice(0, LIMIT)", "found"),
    "search: no more line": (SEARCH, "  if (found.more > 0) items.push(", "  if (false) items.push("),
    "search: list never hidden": (SEARCH, "  list.hidden = items.length === 0;", "  list.hidden = false;"),
    "search: matches anywhere in a key": (SEARCH, "keys.some((key) => key.startsWith(q))", "keys.some((key) => key.includes(q))"),
    "search: query read as a pattern": (SEARCH, "keys.some((key) => key.startsWith(q))", 'keys.some((key) => new RegExp("^" + q).test(key))'),
    "search: keeps spaces": (SEARCH, 'return query.toLowerCase().replace(/\\s+/g, "");', "return query.toLowerCase();"),
    "search: the old more line": (SEARCH, 'const MORE = " more. Keep typing to narrow it down.";', 'const MORE = " more: type more of the number or city";'),
    "search: nothing written when nothing matches": (SEARCH, '  else if (items.length === 0 && normalise(query) !== "") items.push(line("none", NONE));\n', ""),
    "search: wrapper shown before the data reads": (SEARCH, "    const entries = JSON.parse(data.textContent);", "    find.hidden = false;\n    const entries = JSON.parse(data.textContent);"),
    "search: the no-script line left standing": (SEARCH, "    off.hidden = true;\n", ""),
    "search: a line for an empty box": (SEARCH, ' && normalise(query) !== "") items.push(', ") items.push("),
    "search: the more line's count without separators": (SEARCH, 'items.push(line("more", count(found.more) + MORE));', 'items.push(line("more", found.more + MORE));'),
    "fromhere: a boundary belongs to the upper lead-in": (FROMHERE, "hours > after && hours <= upto", "hours >= after && hours < upto"),
    "fromhere: a time without Z read as local": (FROMHERE, '!iso.endsWith("Z")', "false"),
    "fromhere: a non-string time not refused": (FROMHERE, 'typeof iso !== "string" || ', ""),
    "fromhere: passed a minute early": (FROMHERE, "if (hours <= 0) return", "if (hours <= 1 / 60) return"),
    "fromhere: never shows more than 3 days": (FROMHERE, 'if (hours > moreAfter) return "more";', ""),
    "fromhere: more from the top pair, not the block's bound": (FROMHERE, "if (hours > moreAfter) return", "if (hours > Math.max(...bounds.map((b) => b[1]))) return"),
    "fromhere: a missing top bound read as zero": (FROMHERE, "  return text === null || text.trim() === \"\" ? NaN : Number(text);", "  return text === null ? 0 : Number(text);"),
    "fromhere: an empty bound read as zero": (FROMHERE, '  return text === null || text.trim() === "" ? NaN : Number(text);', "  return text === null ? NaN : Number(text);"),
    "fromhere: an unreadable top bound not refused": (FROMHERE, " || !Number.isFinite(moreAfter)) return null;", ") return null;"),
    "fromhere: 60 minutes reads less than an hour": (FROMHERE, "if (hours < 1) return", "if (hours <= 1) return"),
    "fromhere: days rounded up": (FROMHERE, "Math.floor(hours / 24)", "Math.ceil(hours / 24)"),
    "fromhere: text written outside the updated line": (FROMHERE, "el.textContent = text;", "el.parentElement.textContent = text;"),
    "fromhere: a bad attribute changes the page": (FROMHERE, "  if (times.includes(null)) return null;\n", ""),
    "fromhere: an unreadable bound read": (FROMHERE, "  return bounds.every(([after, upto]) => Number.isFinite(after) && Number.isFinite(upto)) ? bounds : null;", "  return bounds;"),
    "fromhere: the later days not read": (FROMHERE, '  const days = [top, ...kids(later, "day")];', "  const days = [top];"),
    "fromhere: only the top day's pair follows the clock": (FROMHERE, "else showPair(d, nowMs);", "else showPair(head, nowMs);"),
    "fromhere: above 72 hours the first pair hidden": (FROMHERE, 'if (typeof result === "number") pairs.forEach((pair, i) => { pair.hidden = i !== result; });', "pairs.forEach((pair, i) => { pair.hidden = i !== result; });"),
    "fromhere: a passed day's chances left showing": (FROMHERE, "  if (chances) chances.hidden = true;\n", ""),
    "fromhere: a passed day's line left hidden": (FROMHERE, "  if (line) line.hidden = false;\n", ""),
    "fromhere: a passed day left at the top": (FROMHERE, ".filter((d) => d !== head);", ".filter((d) => d !== head && d !== top);"),
    "fromhere: passed days oldest first": (FROMHERE, "leaving.forEach((d) =>", "leaving.reverse().forEach((d) =>"),
    "fromhere: the support left behind": (FROMHERE, '    if (support) head.insertBefore(support, kid(head, "own"));\n', ""),
    "fromhere: a page without the past list half moved": (FROMHERE, "  if (leaving.length && !past) return; // nowhere to move them: the page stays as built\n", ""),
    "fromhere: the stretch from the passed day": (FROMHERE, 'showStretch(line, ahead.getAttribute("data-sched"), nowMs)', 'showStretch(line, top.getAttribute("data-sched"), nowMs)'),
    "fromhere: the form without a time left showing": (FROMHERE, "[...line.children].forEach((el) => { el.hidden = el !== shown; });", '[...line.children].forEach((el) => { el.hidden = el !== shown && !el.classList.contains("off"); });'),
    "fromhere: no-flight-ahead headline kept hidden": (FROMHERE, '  kids(support, "none-ahead").forEach((el) => { el.hidden = false; });\n', ""),
    "fromhere: the flight-ahead line left showing with no flight ahead": (FROMHERE, '  kids(support, "worked").forEach((el) => { if (!el.classList.contains("none-ahead")) el.hidden = true; });\n', ""),
    "fromhere: an empty past list taken for none": (FROMHERE, "if (leaving.length && !past) return;", 'if (leaving.length && !kid(past, "day")) return;'),
    "fromhere: a bad all-airlines bound hides the line": (FROMHERE, "  if (result === null) return;\n", ""),
    # a page shown again is worked out again (the whole-branch review's Important 2)
    "fromhere: not worked out again when the browser shows the page again": (FROMHERE, '  window.addEventListener("pageshow", refresh);\n', ""),
    "fromhere: not worked out again when the tab is shown again": (FROMHERE, '  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") refresh(); });\n', ""),
    "fromhere: worked out again when the tab is hidden": (FROMHERE, 'if (document.visibilityState === "visible") refresh();', "refresh();"),
    "fromhere: a second run leaves the all-airlines line in its timed form": (FROMHERE, '  if (line) [...line.children].forEach((el) => { el.hidden = !el.classList.contains("off"); });\n', ""),
    "fromhere: reads an id the page does not carry": (FROMHERE_NAMES, 'getElementById("now")', 'getElementById("top")'),
    "fromhere: finds a day's lines by a class the page does not carry": (FROMHERE_NAMES, 'kid(head, "own")', 'kid(head, "mine")'),
    "fromhere: tests a class the page does not carry": (FROMHERE_NAMES, 'classList.contains("later")', 'classList.contains("next")'),
    "fromhere: reads an attribute the page does not carry": (FROMHERE_NAMES, 'getAttribute("data-more-after")', 'getAttribute("data-more")'),
    "fromhere: queries a selector the page does not carry": (FROMHERE_NAMES, 'querySelectorAll("[data-updated]")', 'querySelectorAll("[data-age]")'),
    "tags left in before scanning": (CHECK, '    return re.sub(r"<[^>]*>", " ", text)', "    return text"),
    "text as written not scanned": (CHECK, "versions = (flatten(raw), flatten(strip_tags(raw)))", "versions = (flatten(strip_tags(raw)),)"),
    "tags stripped from pages only": (CHECK, "versions = (flatten(raw), flatten(strip_tags(raw)))", "versions = (flatten(raw), flatten(strip_tags(raw)) if path.suffix == '.html' else '')"),
    "line breaks not collapsed": (CHECK, 'return re.sub(r"\\s+", " ", html.unescape(text))', "return html.unescape(text)"),
    "entities not unescaped": (CHECK, 'return re.sub(r"\\s+", " ", html.unescape(text))', 'return re.sub(r"\\s+", " ", text)'),
    "scan is case-sensitive": (CHECK, "    return plain(text).lower()", "    return plain(text)"),
    "an empty site passes": (CHECK, '    if not any(p.suffix == ".html" for p in files):', "    if False:"),
    "scripts not scanned": (CHECK, 'SCANNED = {".html", ".css", ".js"}', 'SCANNED = {".html"}'),
    "source line not required": (CHECK, 'NOTICES = {"source line": SOURCE_SHORT, "unofficial line": UNOFFICIAL}', 'NOTICES = {"unofficial line": UNOFFICIAL}'),
    "unofficial line not required": (CHECK, 'NOTICES = {"source line": SOURCE_SHORT, "unofficial line": UNOFFICIAL}', 'NOTICES = {"source line": SOURCE_SHORT}'),
    "missing lines do not fail the check": (CHECK, "    return 1 if hits or missing or wrong else 0", "    return 1 if hits or wrong else 0"),
    "banned phrases do not fail the check": (CHECK, "    return 1 if hits or missing or wrong else 0", "    return 1 if missing or wrong else 0"),
    "check: pronouns as substrings": (CHECK, 'PRONOUNS = re.compile(r"\\b(?:we|our|us)\\b", re.I)', 'PRONOUNS = re.compile(r"(?:we|our|us)", re.I)'),
    "check: pronouns in one case only": (CHECK, 'PRONOUNS = re.compile(r"\\b(?:we|our|us)\\b", re.I)', 'PRONOUNS = re.compile(r"\\b(?:we|our|us)\\b")'),
    "check: data words as substrings": (CHECK, 'COLLECTION = re.compile(r"\\b(?:board|boards|snapshot|snapshots|stored|observed|receipt|receipts)\\b", re.I)', 'COLLECTION = re.compile(r"(?:board|boards|snapshot|snapshots|stored|observed|receipt|receipts)", re.I)'),
    "check: I matched in any case": (CHECK, 'I_WORD = re.compile(r"\\bI\\b")', 'I_WORD = re.compile(r"\\bI\\b", re.I)'),
    "check: data spans not skipped": (CHECK, """DATA = re.compile(r'<span class="d">[^<]*</span>'""", """DATA = re.compile(r'<span class="NEVER">[^<]*</span>'"""),
    "check: search data not skipped": (CHECK, """r'|<script type="application/json" id="flights-data">[^<]*</script>'""", """r'|<script type="application/json" id="NEVER">[^<]*</script>'"""),
    "check: titles not skipped": (CHECK, "r'|<title>[^<]*</title>')", "r'|<title class=\"NEVER\">[^<]*</title>')"),
    "check: I allowed everywhere": (CHECK, '        hits += ["I"] if I_WORD.search(_without_built_by(text)) else []\n', ""),
    "check: I on how-it-works": (CHECK, '    if name.endswith(".html") and name != EXPLAINER:\n        hits += ["I"] if I_WORD.search(_without_built_by(text)) else []\n', '    if name.endswith(".html"):\n        hits += ["I"] if I_WORD.search(_without_built_by(text)) else []\n    if name.endswith(".html") and name != EXPLAINER:\n'),
    "check: data words on how-it-works": (CHECK, "        hits += _found(COLLECTION, texts)", '    if name.endswith(".html"):\n        hits += _found(COLLECTION, texts)'),
    "check: built-by line not exempt from I": (CHECK, '    return text.replace(built_by, " ") if built_by else text', "    return text"),
    "check: empty built-by line splits every letter": (CHECK, '    return text.replace(built_by, " ") if built_by else text', '    return text.replace(built_by, " ")'),
    "check: scripts read only with tags stripped": (CHECK, 'texts = [text] if name.endswith(".html") else [text, plain(masked)]', "texts = [text]"),
    "check: late phrases allowed": (CHECK, '"took off", "minutes late", "hours late",', '"took off",'),
    "check: placeholder allowed": (CHECK, "        if any(flatten(PLACEHOLDER) in v for v in versions):", "        if False:"),
    "check: odds words allowed": (CHECK, "        hits += _found(ODDS_WORDS, texts)\n", ""),
    "check: odds words as substrings": (CHECK, 'ODDS_WORDS = re.compile(r"\\b(?:odds|probability|probable|likely|unlikely|risks?|risky"\n                        r"|forecasts?|forecasting|predicts?|predicted|prediction)\\b", re.I)', 'ODDS_WORDS = re.compile(r"(?:odds|probability|probable|likely|unlikely|risks?|risky"\n                        r"|forecasts?|forecasting|predicts?|predicted|prediction)", re.I)'),
    "check: odds words on how-it-works": (CHECK, '        hits += _found(COLLECTION, texts)\n        hits += _found(ODDS_WORDS, texts)\n', '        hits += _found(COLLECTION, texts)\n    if name.endswith(".html"):\n        hits += _found(ODDS_WORDS, texts)\n    if name.endswith(".html") and name != EXPLAINER:\n        pass\n'),
    "check: odds words read in the airport's data": (CHECK, "        hits += _found(ODDS_WORDS, texts)\n", "        hits += _found(ODDS_WORDS, [plain(strip_tags(raw))])\n"),
    "check: attribution required everywhere": (CHECK, "wanted = notices | (EXPLAINER_NOTICES if name == EXPLAINER else {})", "wanted = notices | EXPLAINER_NOTICES"),
    "check: attribution not required on how-it-works": (CHECK, "wanted = notices | (EXPLAINER_NOTICES if name == EXPLAINER else {})", "wanted = notices"),
    "check: chance refused on a traveller's page": (CHECK, 'ODDS_WORDS = re.compile(r"\\b(?:odds|probability', 'ODDS_WORDS = re.compile(r"\\b(?:chances?|odds|probability'),
    "check: worked-out rule off": (CHECK, 'return ["worked-out line"] if kinds and not WORKED_OUT.search(text) else []', "return []"),
    "check: worked-out rule on every page": (CHECK, "        if name.startswith(FLIGHT_DIR):\n", "        if True:\n"),
    "check: next-flight headline not a chance": (CHECK, "(?:it's|its next flight is)", "(?:it's)"),
    "check: only 'worked out from' counts": (CHECK, 'WORKED_OUT = re.compile(r"\\bWorked out (?:mostly )?from\\b")', 'WORKED_OUT = re.compile(r"\\bWorked out from\\b")'),
    "check: the worked-out line read in lower case": (CHECK, "if kinds and not WORKED_OUT.search(text) else", "if kinds and not WORKED_OUT.search(text.replace('worked', 'Worked')) else"),
    "check: delayed headline not a chance": (CHECK, "(cancelled|delayed)", "(cancelled)"),
    "check: estimates line not required": (CHECK, 'notices = NOTICES | {"estimates line": estimates(stage.started)}', "notices = NOTICES"),
    "views: footer without the estimates line": (VIEWS, """        f'<p>{e(words.estimates(started))} <a href="{root}how-it-works.html#{words.MEANS_ANCHOR}">{e(words.MEANS)}</a></p>\\n'\n""", ""),
    "site readable by anyone": (SITE_TEMPLATE, "            Principal:\n              Service: cloudfront.amazonaws.com", '            Principal: "*"'),
    "site policy without the distribution condition": (SITE_TEMPLATE, '            Condition:\n              StringEquals:\n                AWS:SourceArn: !Sub "arn:aws:cloudfront::${AWS::AccountId}:distribution/${SiteDistribution}"\n', ""),
    "global bucket name as origin": (SITE_TEMPLATE, "DomainName: !GetAtt SiteBucket.RegionalDomainName", "DomainName: !GetAtt SiteBucket.DomainName"),
    "site served over http": (SITE_TEMPLATE, "ViewerProtocolPolicy: redirect-to-https", "ViewerProtocolPolicy: allow-all"),
    "site bucket public policies allowed": (SITE_TEMPLATE, "        RestrictPublicBuckets: true", "        RestrictPublicBuckets: false"),
    "origin requests unsigned": (SITE_TEMPLATE, "SigningBehavior: always", "SigningBehavior: never"),
    "publish identity not checked": (PUBLISH, 'if [ "$who" != "$EXPECTED" ]; then', "if false; then"),
    "publish without the build marker": (PUBLISH, 'if [ ! -f "$SITE/.timeline-site" ]; then', "if false; then"),
    "publish without the phrase check": (PUBLISH, 'if ! PYTHONPATH=src "$PYTHON" -m timeline.check "$SITE"; then', "if false; then"),
    "any bucket synced to": (PUBLISH, '  "$BUCKET_PREFIX"?*) ;;', "  *) ;;"),
    "bare bucket prefix accepted": (PUBLISH, '  "$BUCKET_PREFIX"?*) ;;', '  "$BUCKET_PREFIX"*) ;;'),
    "missing distribution accepted": (PUBLISH, 'if [ -z "$distribution" ] || [ "$distribution" = None ]; then', "if false; then"),
    "content type guessed": (PUBLISH, ' --content-type "$2" \\\n', " \\\n"),
    "upload without an allowlist": (PUBLISH, "--delete --exclude '*' --include \"$1\"", '--delete --include "$1"'),
    "invalidation path unquoted": (PUBLISH, "--paths '/*'", "--paths /*"),
    "folder path not guarded against filter characters": (PUBLISH, "  *'['* | *']'* | *'?'* | *'*'*)", "  NEVER-MATCHES)"),
    "browser cache lifetime dropped": (PUBLISH, "--cache-control 'max-age=300' ", ""),
    "site folder read from the repo root": (PUBLISH, 'SITE=$(cd "${SITE_DIR:-$ROOT/site}" 2>/dev/null && pwd)', 'SITE=$(cd "$ROOT" && cd "${SITE_DIR:-site}" 2>/dev/null && pwd)'),
    "script runs from the caller's folder": (PUBLISH, 'cd "$ROOT"\n', ""),
    "default site folder from the caller's folder": (PUBLISH, 'SITE=$(cd "${SITE_DIR:-$ROOT/site}" 2>/dev/null && pwd)', 'SITE=$(cd "${SITE_DIR:-site}" 2>/dev/null && pwd)'),
    # the four fonts and their licence (docs/site-redesign.md, "Look A"; the licence served, the owner, 2026-11-17)
    "publish: fonts not uploaded": (PUBLISH, "upload '*.woff2' 'font/woff2'\n", ""),
    "publish: fonts with a guessed type": (PUBLISH, "upload '*.woff2' 'font/woff2'\n", 'aws s3 sync "$SITE/" "s3://$bucket/" --delete --exclude \'*\' --include \'*.woff2\' --cache-control \'max-age=300\' --profile "$PROFILE" --region "$REGION"\n'),
    "publish: licence not uploaded": (PUBLISH, "upload '*.txt' 'text/plain; charset=utf-8'\n", ""),
    "site: fonts not written": (SITE, '    for name in FONT_FILES:\n        files[f"fonts/{name}"] = (STATIC / "fonts" / name).read_bytes()\n', ""),
    "site: fonts read as text": (SITE, '(STATIC / "fonts" / name).read_bytes()', '(STATIC / "fonts" / name).read_text(encoding="latin-1")'),
    "site: licence not written": (SITE, '"hebrew-sans-400.woff2",\n              "LICENSE.txt")', '"hebrew-sans-400.woff2")'),
    "views: no preload": (VIEWS_SITE, "                  for name in PRELOADED)", "                  for name in ())"),
    "style: a font from another host": (STYLE, 'url("fonts/sans-cond-300.woff2")', 'url("https://fonts.example.com/fonts/sans-cond-300.woff2")'),
    "style: an image in the sheet": (STYLE, "  margin: 0; background: var(--paper); color: var(--ink);", '  margin: 0; background: var(--paper) url("plane.png"); color: var(--ink);'),
    "style: the Hebrew face for every character": (STYLE, " unicode-range: U+0590-05FF;", ""),
    "style: the faces left out of the font stack": (STYLE, '--sans: "FA Sans Cond", "FA Hebrew Sans", ', "--sans: "),
    "style: another sheet imported": (STYLE, '@font-face { font-family: "FA Sans Cond"; font-weight: 300;', '@import "other.css";\n@font-face { font-family: "FA Sans Cond"; font-weight: 300;'),
    "style: a font as a data: address": (STYLE, 'url("fonts/sans-cond-400.woff2")', 'url("data:font/woff2;base64,d09GMgABAAAAAA")'),
    "style: a face without font-display: swap": (STYLE, "font-weight: 600; font-display: swap; ", "font-weight: 600; "),
    "style: the licence's line ends left to git": (ATTRIBUTES, "src/timeline/static/fonts/LICENSE.txt -text\n", ""),
    "words: warning rules out of order": (WORDS, "    if hi < 0 and not censored:", '    if lo >= 60:\n        return 8, f"at least {hours(_down(lo))}"\n    if hi < 0 and not censored:'),
    "words: censored range rounded down at the top": (WORDS, "    return math.ceil(minutes / 60)", "    return math.floor(minutes / 60)"),
    "words: first sight treated as censored range": (WORDS, "    if hi is None:", "    if False:"),
    "words: around said as less than an hour": (WORDS, '    return Notice("Cancelled around its scheduled time.", "almost none")', '    return Notice("Cancelled less than an hour before its scheduled time.", "almost none")'),
    "words: NO NEWS YET from local time": (WORDS, "return UPCOMING if sched_utc_final > last_fetch else NO_NEWS_YET", "return UPCOMING if il_time(sched_utc_final).replace(tzinfo=None) > last_fetch else NO_NEWS_YET"),
    "words: equal time is upcoming": (WORDS, "return UPCOMING if sched_utc_final > last_fetch else NO_NEWS_YET", "return UPCOMING if sched_utc_final >= last_fetch else NO_NEWS_YET"),
    "words: late line at zero": (WORDS, "    if late == 0:\n        return None\n    return (f\"Some flights", "    return (f\"Some flights"),
    "words: late line count without separators": (WORDS, "(at least {_n(late)} of the", "(at least {late} of the"),
    "words: late line total without separators": (WORDS, "of the {_n(cancelled)}) were", "of the {cancelled}) were"),
    "words: changed back on a NULL flag": (WORDS, '    if not f["uncanceled"]:', '    if f["uncanceled"] is False:'),
    "words: notice on a departed flight": (WORDS, '    if f["outcome"] != "canceled":\n        return None\n    lo, hi, censored', '    lo, hi, censored'),
    "words: Israel time from a naive conversion": (WORDS, "return utc_naive.replace(tzinfo=timezone.utc).astimezone(ISRAEL)", "return utc_naive.astimezone(ISRAEL)"),
    "words: dates never shown": (WORDS, 'return f"{local:%H:%M}" if local.date() == page_date else', 'return f"{local:%H:%M}" if True else'),
    "words: gap from the previous line": (WORDS, '        after = o["prev_observed_at"]', '        after = obs[i - 1]["observed_at"]'),
    "words: cancellation given a single time": (WORDS, 'if _cancelled(o) or o["observed_at"] - after', 'if o["observed_at"] - after'),
    "words: Hebrew-only change shown": (WORDS, '    if "status" in changed and not _cancelled(o):', '    if ("status" in changed or "status_he" in changed) and not _cancelled(o):'),
    "words: retime not said": (WORDS, 'changed, retime = o["changed_fields"], o["change_kind"] == "retime"', 'changed, retime = o["changed_fields"], False'),
    "words: denials dropped from the footer": (WORDS, 'UNOFFICIAL = ("This site is unofficial: it isn\'t run by, connected to or approved by the Israel Airports Authority, "\n              "data.gov.il or the State of Israel.")', 'UNOFFICIAL = "This site is unofficial: it isn\'t run by the Israel Airports Authority."'),
    "words: earliest record reads as a cancellation time":(WORDS, 'parts = ["already cancelled" if o["status"] == "CANCELED" else _status(o["status"])]', 'parts = [_status(o["status"])]'),
    "words: censored range only above 60 minutes": (WORDS, "    if censored and lo >= 60:", "    if censored and lo > 60:"),
    "words: at least 1 hour only above 60 minutes": (WORDS, "    if lo >= 60:\n        return Notice(_at_least(lo)", "    if lo > 60:\n        return Notice(_at_least(lo)"),
    "words: under 1% at 1%": (WORDS, 'return "under 1%" if 100 * k < n else pct1(k, n)', 'return "under 1%" if 100 * k <= n else pct1(k, n)'),
    "words: halves down": (WORDS, "math.floor(percent + 0.5)", "math.ceil(percent - 0.5)"),
    "words: table rounded in floats": (WORDS, "tenths = (2000 * k + n) // (2 * n)", "tenths = round(k / n * 1000)"),
    "words: mostly from at 14": (WORDS, "if number.flights >= MOSTLY_BELOW_NUMBER:", "if number.flights > MOSTLY_BELOW_NUMBER:"),
    "words: all airlines at 100": (WORDS, "if airline.flights < MOSTLY_BELOW_AIRLINE:", "if airline.flights <= MOSTLY_BELOW_AIRLINE:"),
    "words: how soon it leaves in a mostly form": (WORDS, "    return Worked(first + second, False, airline.week is not None)", '    return Worked(first + second + (text(" And how soon it leaves.") if ahead else ""), False, airline.week is not None)'),
    "words: not on the list since, without the check": (WORDS, "            elif not listed_since:", "            else:"),
    "words: bad week dates left out": (WORDS, 'f"flights were cancelled, {_all_in(number.week)}.")', 'f"flights were cancelled.")'),
    "words: range rounded inward": (WORDS, "tenths = math.ceil(tenths) if up else math.floor(tenths)", "tenths = math.floor(tenths) if up else math.ceil(tenths)"),
    "words: stretch names shifted": (WORDS, 'STRETCH_NAMES = {70: "2 to 3 days", 48: "1 to 2 days"', 'STRETCH_NAMES = {70: "1 to 2 days", 48: "2 to 3 days"'),
    "words: halves drift in floats": (WORDS, "math.floor(percent + 0.5)", "math.floor(x * 100 + 0.5)"),
    "words: the 1% edge drifts in floats": (WORDS, '"under 1%" if percent < 1 else', '"under 1%" if x < 0.01 else'),
    "words: pct_range below the floor": (WORDS, "    if not rate.clears_floor or rate.one_in_from is None or rate.one_in_to is None or rate.one_in is None:\n        return None\n    return (f\"{pct1", "    if rate.one_in_from is None or rate.one_in_to is None or rate.one_in is None:\n        return None\n    return (f\"{pct1"),
    "words: the airline's dates claimed on a number-led line": (WORDS, "and how soon it leaves.\"), False, False)\n        return Worked(line + text(\" and \")", "and how soon it leaves.\"), False, airline.week is not None)\n        return Worked(line + text(\" and \")"),
    "words: strip key without separators": (WORDS, 'f"{label.lower()} {_n(counts[label])}"', 'f"{label.lower()} {counts[label]}"'),
    "words: an hour after said as less than an hour": (WORDS, "        if -lo < 60:", "        if -lo <= 60:"),
    "words: 2 hours after said as about an hour": (WORDS, "        elif -hi < 120:", "        elif -hi <= 120:"),
    "flights: today from the UTC date": (FLIGHTS, "    today = words.il_time(last_fetch).date()", "    today = last_fetch.date()"),
    "flights: unknown not counted": (FLIGHTS, "unknown=ls.count(words.UNKNOWN),", "unknown=0,"),
    "flights: featured ignores censoring": (FLIGHTS, "    clean = [r for r in cancelled if censored[r.flight_id] is False]", "    clean = cancelled"),
    "flights: address collision not refused": (FLIGHTS, "        if len(nums) > 1:", "        if False:"),
    "flights: place keys from one row only": (FLIGHTS, "for r in rs for k in place_keys(r.city, r.airport)", "for r in rs[:1] for k in place_keys(r.city, r.airport)"),
    "flights: label from local time": (FLIGHTS, 'words.main_label(f["outcome"], f["sched_utc_final"], last_fetch)', 'words.main_label(f["outcome"], f["sched_local_final"], last_fetch)'),
    "flights: records in input order": (FLIGHTS, 'own = sorted(by_flight.get(f["flight_id"], []), key=lambda o: o["snap_rn"])', 'own = by_flight.get(f["flight_id"], [])'),
    "flights: page date from the first scheduled time": (FLIGHTS, '        day = f["sched_local_final"].date()', '        day = f["sched_local_first"].date()'),
    "flights: address check minds case": (FLIGHTS, "numbers.setdefault(r.page.lower(), {})", "numbers.setdefault(r.page, {})"),
    "flights: recent cancellations unordered or uncapped": (FLIGHTS, "    return _newest_first([fl for fl in flights_ if fl.label == words.CANCELLED], lambda fl: fl.rows[0])[:n]", "    return [fl for fl in flights_ if fl.label == words.CANCELLED]"),
    "flights: featured tie order": (FLIGHTS, "        return sorted(_newest_first(cancelled), key=lambda r: len(r.lines), reverse=True)[0]", "        return sorted(cancelled, key=lambda r: len(r.lines), reverse=True)[0]"),
    "flights: lists by codeshare group": (FLIGHTS, "        out.setdefault(of[r.flight_id].key, []).append(r)", "        out.setdefault((r.day, r.group_id), []).append(r)"),
    "flights: a list labels a flight by its first number": (FLIGHTS, "rows=tuple(members), label=label,", "rows=tuple(members), label=members[0].label,"),
    "flights: a cancelled flight's warning from its first number": (FLIGHTS, "lead=next(r for r in members if r.flight_id == c9) if c9 else members[0],", "lead=members[0],"),
    "flights: story from a number's own label": (FLIGHTS, "    cancelled = [fl.lead for fl in told if fl.label == words.CANCELLED]", "    cancelled = [r for fl in told for r in fl.rows if r.label == words.CANCELLED]"),
    "flights: partners tied by airline alone": (FLIGHTS, "and shown[p.flight_id] == shown[r.flight_id])", "and (p.airline == r.airline or shown[p.flight_id] == shown[r.flight_id]))"),
    "flights: partners split by label": (FLIGHTS, "and shown[p.flight_id] == shown[r.flight_id])", "and shown[p.flight_id] == shown[r.flight_id] and p.label == r.label)"),
    "flights: others name every other number": (FLIGHTS, "        named = tuple(r for r in fl.rows if _OTHERS.get(r.label) == verb)", "        named = tuple(r for r in fl.rows if r.label != words.CANCELLED)"),
    "flights: day counts from numbers": (FLIGHTS, "        labels.setdefault(fl.day, []).append(fl.label)", "        labels.setdefault(fl.day, []).extend(r.label for r in fl.rows)"),
    "flights: cancellation lists hold a flight with any number listed as cancelled": (FLIGHTS, "    return _newest_first([fl for fl in flights_ if fl.label == words.CANCELLED], lambda fl: fl.rows[0])[:n]", "    return _newest_first([fl for fl in flights_ if any(r.label == words.CANCELLED for r in fl.rows)], lambda fl: fl.rows[0])[:n]"),
    "views: data not escaped": (VIEWS, """f'<span class="d">{html.escape(str(value))}</span>'""", """f'<span class="d">{value}</span>'"""),
    "views: cancelled row closed": (VIEWS, 'out.append("<details open>" if r.label == words.CANCELLED else "<details>")', 'out.append("<details>")'),
    "views: Hebrew city without lang": (VIEWS, """who.append(f'<span lang="he" dir="rtl">{d(latest.city_he)}</span>')""", """who.append(f'<span>{d(latest.city_he)}</span>')"""),
    "views: footer without the short source": (VIEWS, 'f"<p>{source} {e(words.UNOFFICIAL)} {e(words.TIMES_NOTE)}</p>\\n"', 'f"<p>{e(words.UNOFFICIAL)} {e(words.TIMES_NOTE)}</p>\\n"'),
    "views: noindex dropped": (VIEWS, """'<meta name="robots" content="noindex">\\n'""", "''"),
    "views: day link without anchor": (VIEWS, """f'<a href="{root}{e(r.page)}#{e(r.anchor)}">""", """f'<a href="{root}{e(r.page)}">"""),
    "views: bare notice beside a label": (VIEWS, """parts.append(f'<span class="warn">{e(r.notice.sentence)}</span>')""", """parts.append(f'<span class="warn">{e(r.notice.short)}</span>')"""),
    "views: search data not escaped": (VIEWS, r'.replace("<", "\\u003c")', ""),
    "views: recent not capped": (VIEWS, "_cancellations_table(recent[:RECENT], \"\")", "_cancellations_table(recent, \"\")"),
    "views: wordmark links to the page's own folder": (VIEWS, """class="wordmark"><a href="{root}index.html">""", """class="wordmark"><a href="index.html">"""),
    "views: no top line": (VIEWS, '        f"{_top(root, updated, front)}\\n"\n', ""),
    "views: updated line left out of the top line": (VIEWS, """                      f'<p class="updated" data-updated="{instant}">{e(words.updated_at(updated))}</p>',\n""", ""),
    "views: bracket left out": (VIEWS, "    apart = flights.others([fl])\n", "    apart = {}\n"),
    "views: list row labelled by its first number": (VIEWS, "{_labels(fl.label, fl.delayed)}", "{_labels(fl.rows[0].label, fl.rows[0].delayed)}"),
    "views: a list row's notice not gated on its label": (VIEWS, "    if fl.label == words.CANCELLED:\n        parts.append(", "    if r.notice:\n        parts.append("),
    "views: a day row's warning from its first number": (VIEWS, "    r = fl.lead\n", "    r = fl.rows[0]\n"),
    "views: cancellations notice from the first number": (VIEWS, "{e(fl.lead.notice.short)}</td></tr>'", "{e(fl.rows[0].notice.short)}</td></tr>'"),
    # the front page (docs/site-redesign.md, "Front page"; docs/flight-lookup.md, "Front page: the table" and "the total")
    "views: table to whole numbers": (VIEWS, "    return words.pct1(rate.cancelled, rate.flights)\n", '    return f"{round(100 * rate.cancelled / rate.flights)}%"\n'),
    "views: first line kept below the floor": (VIEWS, "    if first.clears_floor and last.clears_floor:\n", "    if True:\n"),
    "views: about 5,000 from every row": (VIEWS, "e(words.under_table(_about_500(shown), summary.first_record))", "e(words.under_table(_about_500([r for _, r in rows]), summary.first_record))"),
    "views: a row below the floor given its figure": (VIEWS, "e(_pct(r) if r.clears_floor else words.NOT_ENOUGH)", "e(_pct(r))"),
    "views: the delay line held to the floor": (VIEWS, "    if departures.flights and arrivals.flights:\n", "    if departures.clears_floor and arrivals.clears_floor:\n"),
    "views: the delay line with a direction that never flew": (VIEWS, "    if departures.flights and arrivals.flights:\n", "    if departures.flights or arrivals.flights:\n"),
    "views: third tile below the floor": (WORDS_VIEWS, "    if rate.clears_floor:\n        tiles.append(", "    if True:\n        tiles.append("),
    "views: late line at zero": (VIEWS, "for note in notes if note)", "for note in notes)"),
    "views: a row read 0.0% printed": (VIEWS, '        if r.clears_floor and _pct(r) == "0.0%":\n', '        if False:\n'),
    "views: the 0.0% stop on a row below the floor": (VIEWS_SITE, '        if r.clears_floor and _pct(r) == "0.0%":\n', '        if _pct(r) == "0.0%":\n'),
    "views: about 0 flights printed": (VIEWS, "    if shown and _about_500(shown) == 0:\n", "    if False:\n"),
    "views: the box named by an aria-label": (VIEWS, """'aria-describedby="find-hint">',""", """'aria-label="Find a flight by number or city" aria-describedby="find-hint">',"""),
    "views: the hint not tied to the box": (VIEWS, """f'<p class="find-hint" id="find-hint">""", """f'<p class="find-hint">"""),
    "views: the results not announced": (VIEWS, """'<div aria-live="polite"><ul id="search-results" hidden></ul></div>',""", """'<div><ul id="search-results" hidden></ul></div>',"""),
    "views: the live region on the list that hides": (VIEWS, """'<div aria-live="polite"><ul id="search-results" hidden></ul></div>',""", """'<ul id="search-results" aria-live="polite" hidden></ul>',"""),
    "views: the day link past its heading": (VIEWS, """['<div class="pick" id="days">', f'<p class="days-h">{e(words.PICK_A_DAY)}</p>',\n                      '<ol class="days">',""", """['<div class="pick">', f'<p class="days-h">{e(words.PICK_A_DAY)}</p>',\n                      '<ol class="days" id="days">',"""),
    "views: search label shown without scripts": (VIEWS, """'<div class="find" id="find" hidden>',""", """'<div class="find" id="find">',"""),
    "views: search after the table": (VIEWS, "    body = [_search(), f'<p class=\"lede\">{e(words.intro(summary.first_record, weather))}</p>',\n            chance_table(summary, airport),", "    body = [f'<p class=\"lede\">{e(words.intro(summary.first_record, weather))}</p>',\n            chance_table(summary, airport), _search(),"),
    "views: unknown left off the chart": (VIEWS, '    parts = [(info.cancelled, "cancelled"), (info.unknown, "unknown")]\n', '    parts = [(info.cancelled, "cancelled")]\n'),
    "views: chart counts without separators": (VIEWS, 'f"{words._n(n)} {what}"', 'f"{n} {what}"'),
    "views: some flights missing not said on the chart": (VIEWS, 'marks.append("not all listed yet" if info.state == "ahead" else "some flights missing")', 'marks.append("not all listed yet") if info.state == "ahead" else None'),
    "views: the chart's bar read aloud": (VIEWS, 'preserveAspectRatio="none" \'\n                     f\'aria-hidden="true">', 'preserveAspectRatio="none" \'\n                     f\'>'),
    "views: day list from the chart's days": (VIEWS, "day_list(all_days)", "day_list(chart_days)"),
    "site: the story titled by its told row alone": (SITE, "flights.page_title(by_page[story.page])", "flights.page_title([story])"),
    "site: flat-delay check off": (SITE, "    blend.flat_delays(table, obs, snaps, records.airport)\n", ""),
    "views: search data before the table": (VIEWS, "    body.append(f'<script type=\"application/json\" id=\"flights-data\">", "    body.insert(2, f'<script type=\"application/json\" id=\"flights-data\">"),
    "views: scheduled instant in Israel time": (VIEWS, 'data-sched="{r.sched_utc_final:%Y-%m-%dT%H:%M:%SZ}"', 'data-sched="{words.il_time(r.sched_utc_final):%Y-%m-%dT%H:%M:%SZ}"'),
    "views: another-number line left out": (VIEWS, "    if other:  # the twin line", "    if False:  # the twin line"),
    "views: counting start from the UTC date": (VIEWS, "    start = words.il_time(counting_start)\n", "    start = counting_start\n"),
    # "How this works": the approved opening and section 1, the drafted sections 2 to 10 and their figures
    "views: section 1 without its anchor": (VIEWS, '<section id="{words.MEANS_ANCHOR}">', "<section>"),
    "views: the footer's link to section 1 lands on no anchor": (VIEWS_SITE, '<section id="{words.MEANS_ANCHOR}">', "<section>"),
    "views: section 1 with a paragraph left out": (WORDS_VIEWS, '    (("The pages aren\'t live.",\n      "Each page says when it was last updated. Your flight may have changed since, so always check with your "\n      "airline."),),\n', ""),
    "views: the gate's first sentence kept": (VIEWS, "<p>I am testing four signs", "<p>No figure is given for one flight yet. I am testing four signs"),
    "views: a range rounded inward": (WORDS_VIEWS, "tenths = math.ceil(tenths) if up else math.floor(tenths)", "tenths = math.floor(tenths) if up else math.ceil(tenths)"),
    "views: the first and last rows' shares kept below the floor": (VIEWS, '    if not (first.clears_floor and last.clears_floor):\n        return ""\n', ""),
    "views: the delay sentences with no flight that flew": (VIEWS, '    if not (departures.flights and arrivals.flights):\n        return ""\n', ""),
    "views: the delay sentences held to the floor": (VIEWS, "    if not (departures.flights and arrivals.flights):\n", "    if not (departures.clears_floor and arrivals.clears_floor):\n"),
    "views: the total's sentence kept without a range": (VIEWS, '             if total else "")', '             if True else "")'),
    "views: a row below the floor given its share on how-it-works": (VIEWS, "· {words.pct_range(r) or words.NOT_ENOUGH}", "· {words.pct_range(r) or _pct(r)}"),
    "views: the delay lines without both ranges": (VIEWS, "    if departures and arrivals:\n        lines +=", "    if departures or arrivals:\n        lines +="),
    "views: the left-out kinds swapped": (VIEWS, "{words._n(summary.unknown_gap)}", "{words._n(summary.unknown_no_final)}"),
    "views: the first record's date fixed": (VIEWS, "    since = words.written(summary.first_record)\n", '    since = "27 October 2026"\n'),
    "views: passed line shown without JavaScript": (VIEWS, """f'<p class="passed" hidden>{e(words.has_passed(updated))}</p>'""", """f'<p class="passed">{e(words.has_passed(updated))}</p>'"""),
    "views: cancellations page holds a flight with any number listed as cancelled": (VIEWS, "    cancelled = flights.recent_cancellations(flights_, n=len(flights_))", "    cancelled = flights._newest_first([fl for fl in flights_ if any(r.label == words.CANCELLED for r in fl.rows)], lambda fl: fl.rows[0])"),
    # look A, light and dark (docs/site-redesign.md, "Look A"; the plan's Task 13)
    "style: dim soft text": (STYLE, "--soft: #9e9e9e;", "--soft: #6b6b6b;"),
    "style: dark red too dark": (STYLE, "--red: #ff6b5a;", "--red: #d9402f;"),
    "style: red on a rule not cancelled": (STYLE, ".l-unknown { color: var(--soft); }", ".l-unknown { color: var(--red); }"),
    "style: NO NEWS YET without its mark": (STYLE, ".l-no-news-yet::before { border-style: dotted; }\n", ""),
    "style: phone text under 13 px": (STYLE, "  .updated { flex-basis: 100%; margin: 1px 0 0; font-size: 1rem; }", "  .updated { flex-basis: 100%; margin: 1px 0 0; font-size: .75rem; }"),
    "style: the chance table stacks": (STYLE, "  .fromhere td { font-size: 1.25rem; }\n", "  .fromhere td { font-size: 1.25rem; }\n  .fromhere, .fromhere tbody, .fromhere tr, .fromhere td { display: block; }\n"),
    "style: thin focus outline": (STYLE, "outline: 3px solid var(--ink);", "outline: 1px solid var(--ink);"),
    "style: a day bar left unfilled": (STYLE, ".chart .rest { fill: var(--ink); }\n", ""),
    "style: day-page numbers may wrap": (STYLE, ".flights .nums .d { white-space: pre; }", ".flights .nums .d { white-space: pre-wrap; }"),
    "style: hidden box shown by a display rule": (STYLE, "[hidden] { display: none !important; }", "#search { display: block; }"),
    "style: published double spaces collapsed": (STYLE, ".d { white-space: pre-wrap; }", ".d { }"),
    "style: Hebrew city not isolated": (STYLE, '[dir="rtl"] { unicode-bidi: isolate; }', ""),
    "style: flight numbers may wrap": (STYLE, ".cancellations td:nth-child(2) .d { white-space: pre; }", ".cancellations td:nth-child(2) .d { white-space: pre-wrap; }"),
    # Task 13's fix round: the phone total, the masthead dot, links in ink, the heavier weight, the largest line
    "style: the phone total cannot wrap": (STYLE, "  .stats { display: flex; flex-wrap: wrap; row-gap: 12px; }", "  .stats { display: flex; row-gap: 12px; }"),
    "style: the phone total at a fixed size": (STYLE, "font-size: clamp(2rem, 10vw, 2.875rem);", "font-size: 2.875rem;"),
    "style: every table cell stacks on a phone": (STYLE, "  th { padding-right: 10px; }\n", "  th { padding-right: 10px; }\n  td { display: block; }\n"),
    "style: the masthead dot read aloud": (STYLE, ' content: "\\00b7" / "";', ""),
    "style: links in the text's colour": (STYLE, "a { color: var(--ink); text-decoration: underline;", "a { color: inherit; text-decoration: underline;"),
    "style: Updated in the lighter weight": (STYLE, "font-size: 1.0625rem; font-weight: 600; line-height: 1.4; }", "font-size: 1.0625rem; line-height: 1.4; }"),
    "style: Find your flight smaller than the total": (STYLE, ".find-l { display: block; font-size: 5.25rem;", ".find-l { display: block; font-size: 4.75rem;"),
    "style: a cancelled line in a list of changes in ink": (STYLE, "li.is-cancel .w { color: var(--red); }\n", ""),
    "site: gap sentence from the store, not the last sighting": (LOAD, "SELECT fetched_at, confirmed_until, lag(confirmed_until) OVER (ORDER BY snap_rn) AS prev, gap_before_s", "SELECT fetched_at, confirmed_until, lag(fetched_at) OVER (ORDER BY snap_rn) AS prev, gap_before_s"),
    "site: last updated from the store, not the last sighting": (SITE, 'records = snaps[0]["fetched_at"], now.last,', 'records = snaps[0]["fetched_at"], snaps[-1]["fetched_at"],'),
    "report: gap from the store, not the last sighting": (REPORT, "lag(confirmed_until) OVER (ORDER BY snap_rn) AS prev FROM snapshots", "lag(fetched_at) OVER (ORDER BY snap_rn) AS prev FROM snapshots"),
    # the counting rule's number-level "as of" reading (docs/flight-lookup.md, C6), and the frozen rule's import guard
    "counting: a number's last stretch ends at its last sighting": (COUNTING, 'end = f["last_seen_at"] + timedelta(seconds=1)', 'end = f["last_seen_at"]'),
    "counting: every stretch runs to the last sighting": (COUNTING, 'to_at=nxt["observed_at"] if nxt else end,', "to_at=end,"),
    "counting: the clock from the final scheduled time": (COUNTING, "t = s.sched_utc - timedelta(hours=h)", "t = own[-1].sched_utc - timedelta(hours=h)"),
    "counting: the last passing counts": (COUNTING, "out.setdefault((fid, h), (t, s.status))", "out[(fid, h)] = (t, s.status)"),
    "counting: a passing before the number was listed": (COUNTING, "if s.from_at <= t < s.to_at and not in_hole", "if t < s.to_at and not in_hole"),
    "counting: a hole's edges count as inside it": (COUNTING, "any(a < t < b for a, b in holes_)", "any(a <= t <= b for a, b in holes_)"),
    "counting: a hole at exactly an hour": (COUNTING, 's["gap_before_s"] > GAP_HOURS * 3600', 's["gap_before_s"] >= GAP_HOURS * 3600'),
    "counting: the first list read as following a hole": (COUNTING, 's["gap_before_s"] is not None and ', 's["gap_before_s"] is None or '),
    "counting: the last sighting from the latest store": (COUNTING, 'return snaps[-1]["confirmed_until"]', 'return snaps[-1]["fetched_at"]'),
    # rules C1 to C4: which numbers are one flight, its result, and when it is closed
    "counting: expected time left out of the tie": (COUNTING, 'return r["est_utc_final"], r["terminal_final"], _desks(r)', 'return r["terminal_final"], _desks(r)'),
    "counting: two desk ranges tie": (COUNTING, '    if da != "" and db != "" and da != db:\n', "    if False:\n"),
    "counting: two terminals tie": (COUNTING, '    if a["terminal_final"] != b["terminal_final"]:\n', "    if False:\n"),
    "counting: a row with no scheduled time is read": (COUNTING, '    if unplaced:\n        raise ValueError(f"{len(unplaced)} number', '    if False:\n        raise ValueError(f"{len(unplaced)} number'),
    "counting: an observation with no scheduled time is read": (COUNTING, '    if unplaced:\n        raise ValueError(f"{len(unplaced)} observation', '    if False:\n        raise ValueError(f"{len(unplaced)} observation'),
    "counting: a slot without the direction": (COUNTING, 'slots.setdefault((r["direction"], r["airport"], r["sched_utc_final"]), [])', 'slots.setdefault((r["airport"], r["sched_utc_final"]), [])'),
    "counting: two operated numbers tie by airline": (COUNTING, "return not (_operated(a) and _operated(b)) and (", "return ("),
    "counting: a cancelled number ties to any airline": (COUNTING, ' and (a["airline"] == b["airline"] or (da != "" and da == db))', ""),
    "counting: no chains": (COUNTING, "        if tied(rows[i], rows[j]):\n", "        if tied(rows[find(i)], rows[find(j)]):\n"),
    "counting: no desks counts as the same desks": (COUNTING, '(da != "" and da == db)', "(da == db)"),
    "counting: the fallback leaves every number alone": (COUNTING, "regrouped.setdefault(_shown(r), []).append(r)", 'regrouped.setdefault(r["flight_id"], []).append(r)'),
    "counting: the fallback keeps the numbers that did not operate together": (COUNTING, "return [[r] for r in part if not _operated(r)] + list(regrouped.values())", "return [[r for r in part if not _operated(r)]] + list(regrouped.values())"),
    "counting: no fallback": (COUNTING, "    if len({_shown(r) for r in part if _operated(r)}) < 2:\n", "    if True:\n"),
    "counting: cancelled before operated": (COUNTING, 'result="operated" if outcomes & OPERATED else "cancelled" if "canceled" in outcomes else "unknown",', 'result="cancelled" if "canceled" in outcomes else "operated" if outcomes & OPERATED else "unknown",'),
    "counting: closed at 47 hours": (COUNTING, "CLOSED_AFTER = timedelta(hours=48)", "CLOSED_AFTER = timedelta(hours=47)"),
    "counting: closed by the first scheduled time": (COUNTING, 'closed=first["sched_utc_final"] <= last_sighting_ - CLOSED_AFTER,', 'closed=first["sched_utc_final"] - (first["sched_local_final"] - first["sched_local_first"]) <= last_sighting_ - CLOSED_AFTER,'),
    "counting: grouping airline by string order": (COUNTING, 'return (int(digits.group()) if digits else math.inf, r["airline"])', 'return (r["flight_no"], r["airline"])'),
    "counting: a cancelled passing puts its flight in the row": (COUNTING, 'if status not in (None, "CANCELED"):', "if status is not None:"),
    "counting: a passing with no status puts its flight in the row": (COUNTING, 'if status not in (None, "CANCELED"):', 'if status != "CANCELED":'),
    "counting: open flights in the rate": (COUNTING, 'return f.closed and f.result != "unknown"', 'return f.result != "unknown"'),
    "counting: unknown results in the rate": (COUNTING, 'return f.closed and f.result != "unknown"', "return f.closed"),
    "counting: the row's moment from the latest passing": (COUNTING, "moment[at] = min(t, moment.get(at, t))", "moment[at] = max(t, moment.get(at, t))"),
    "frozen: counting imports words": (FROZEN_GUARD, "from __future__ import annotations\n", "from __future__ import annotations\n\nfrom . import words\n"),
    "frozen: model imports timeline": (("src/model/rules.py", ["tests/test_frozen.py"]), "from __future__ import annotations\n", "from __future__ import annotations\n\nimport timeline.words\n"),
    "frozen: rates imports words": (("src/timeline/rates.py", ["tests/test_frozen.py"]), "from __future__ import annotations\n", "from __future__ import annotations\n\nfrom . import words\n"),
    "frozen: record imports words": (("src/timeline/record.py", ["tests/test_frozen.py"]), "from __future__ import annotations\n", "from __future__ import annotations\n\nfrom . import words\n"),
    # the signs S1 to S4, each read as of its number's checkpoint moment, and what a flight carries
    "record: S1 for arrivals too": (RECORD, 'if r["direction"] == "D" and any(', "if any("),
    "record: S1 window from the departure's final time": (RECORD, "_between(of_airline, sched - INBOUND[1], sched - INBOUND[0])", '_between(of_airline, r["sched_utc_final"] - INBOUND[1], r["sched_utc_final"] - INBOUND[0])'),
    "record: whole ignores a tied number still listed": (RECORD, 'for y in by_slot.get((r["direction"], r["airport"], a.sched_utc), ()))', "for y in ())"),
    "record: a number that left read as cancelled afterwards": (RECORD, "y.from_at <= t < y.to_ever", "y.from_at <= t < y.to_at"),
    "record: counting start an hour off": (RECORD, "datetime(2026, 11, 15, 22)", "datetime(2026, 11, 15, 23)"),
    "record: S2 the earliest before": (RECORD, "whole(max(before, key=lambda a: a.sched_utc)", "whole(min(before, key=lambda a: a.sched_utc)"),
    "record: S3 includes its own slot": (RECORD, '               and (by_id[b.flight_id]["direction"], by_id[b.flight_id]["airport"], b.sched_utc)\n               != (r["direction"], r["airport"], sched)\n', ""),
    "record: S4 late when first seen at the first list": (RECORD, "resumed = {first_fetch, *(end for _, end in holes_)}", "resumed = {*(end for _, end in holes_)}"),
    "record: S4 carried when one number shows it": (RECORD, 'EVERY = frozenset({"S4"})', "EVERY = frozenset()"),
    "record: S1 carried only when all show it": (RECORD, 'EVERY = frozenset({"S4"})', 'EVERY = frozenset({"S4", "S1"})'),
    "record: a number first seen after the moment read": (RECORD, "y.from_at <= t < y.to_ever", "t < y.to_ever"),
    "record: S1 inbound from any airport": (RECORD, 'by_id[a.flight_id]["direction"] == "A" and by_id[a.flight_id]["airport"] == r["airport"]', 'by_id[a.flight_id]["direction"] == "A"'),
    "record: S1 and S3 from any airline": (RECORD, 'cancelled.setdefault(r["airline"], []).append(s)', '[cancelled.setdefault(airline, []).append(s) for airline in {x["airline"] for x in table}]'),
    "record: S2 the same time counts as before": (RECORD, "a.sched_utc < sched)", "a.sched_utc <= sched)"),
    "record: S2 tie broken by the larger flight_id": (RECORD, "key=lambda a: a.flight_id)", "key=lambda a: a.flight_id, reverse=True)"),
    # each read by the time or the slot the list showed at the moment, not the final one, and a missing status
    "record: S3 window from the final time": (RECORD, "for b in _between(of_airline, sched - NEAR, sched + NEAR)):", 'for b in _between(of_airline, r["sched_utc_final"] - NEAR, r["sched_utc_final"] + NEAR)):'),
    "record: S2 before the final time": (RECORD, "a.from_at <= t < a.to_ever and a.sched_utc < sched),", 'a.from_at <= t < a.to_ever and a.sched_utc < r["sched_utc_final"]),'),
    "record: S3's own slot by the final time": (RECORD, '!= (r["direction"], r["airport"], sched)\n', '!= (r["direction"], r["airport"], r["sched_utc_final"])\n'),
    "record: whole looks in the cancelled number's final slot": (RECORD, 'for y in by_slot.get((r["direction"], r["airport"], a.sched_utc), ()))', 'for y in by_slot.get((r["direction"], r["airport"], r["sched_utc_final"]), ()))'),
    "record: S4 by the time shown at the moment": (RECORD, "if first.sched_utc - first.from_at < LATE and", "if sched - first.from_at < LATE and"),
    "record: a tie by the same expected time alone": (RECORD, "return (y.est_utc == a.est_utc and y.desks == a.desks) or airline_y == airline_a or (", "return (y.est_utc == a.est_utc) or airline_y == airline_a or ("),
    "record: whole reads a missing status as listed": (RECORD, "y.status not in (None, CANCELED)\n", "y.status != CANCELED\n"),
    "record: a passing with no status puts its number in the row": (RECORD, "if at_h != h or status in (None, CANCELED):", "if at_h != h or status == CANCELED:"),
    # the sign test: the counted flights, the gate and its guard, what a run reads, and the record's files
    "record: uncounted flights read": (RECORD, "return [c for c in cells_24 if c.flight.first_seen >= start]", "return list(cells_24)"),
    "record: flights after the gate read": (RECORD, "[c for c in counted_ if gate_at is None or c.t + timedelta(hours=SIGN_ROW) <= gate_at]", "list(counted_)"),
    "record: gate at 199": (RECORD, "GATE_CANCELLED, GATE_DAYS, SIGN_ROW = 200, 60, 24", "GATE_CANCELLED, GATE_DAYS, SIGN_ROW = 199, 60, 24"),
    "record: gate without the 60 days": (RECORD, " and at >= start + timedelta(days=GATE_DAYS)", ""),
    "record: gate declared before the row is closed": (RECORD, "return None if any(u + timedelta(hours=SIGN_ROW) <= at for u in unclosed_) else at", "return at"),
    "record: S1's sets with arrivals": (RECORD, 'row = [c for c in read if sign != "S1" or c.flight.key[0] == "D"]', "row = list(read)"),
    "record: a second run replaces the first": (RECORD, 'open(path, "x" if once else "w"', 'open(path, "w"'),
    "record: result keys unsorted": (RECORD, "sort_keys=True", "sort_keys=False"),
    "record: floats written in full": (RECORD, 'return float(f"{value:.12g}")', "return value"),
    "record: the re-test counts from the first start": (RECORD, "retest_start(args.first_upload)", "COUNTING_START"),
    "record: re-test start at the upload": (RECORD, "    return datetime.combine(day, time(), tzinfo=ISRAEL).astimezone(timezone.utc).replace(tzinfo=None)\n", "    return first_upload\n"),
    "record: re-test start from a naive conversion": (RECORD, "first_upload.replace(tzinfo=timezone.utc).astimezone(ISRAEL)", "first_upload.astimezone(ISRAEL)"),
    "record: re-test written over the main result": (RECORD, 'folder / f"retest-{args.retest}"', "folder"),
    "record: first upload without Z accepted": (RECORD, '    if not value.endswith("Z"):\n', "    if False:\n"),
    "record: a lost gate passes": (RECORD, " and not stored_at.exists()", ""),
    "record: a re-test holds every sign": (RECORD, "        result = replace(result, signs={args.retest: result.signs[args.retest]})\n", "        pass\n"),
    # the sign test's remaining frozen behaviours: the unclosed filters, the sign windows, the stop and progress.json
    "record: unclosed counts a closed flight": (RECORD, "and not f.closed and f.first_seen >= start:", "and f.first_seen >= start:"),
    "record: unclosed counts an uncounted flight": (RECORD, "and not f.closed and f.first_seen >= start:", "and not f.closed:"),
    "record: unclosed counts every row": (RECORD, "if h == SIGN_ROW and status not in (None, CANCELED) and not f.closed", "if status not in (None, CANCELED) and not f.closed"),
    "record: unclosed counts a cancelled passing": (RECORD, "if h == SIGN_ROW and status not in (None, CANCELED) and not f.closed", "if h == SIGN_ROW and status is not None and not f.closed"),
    "record: S1 inbound window 1 minute short at the near end": (RECORD, "INBOUND = (timedelta(minutes=30), timedelta(hours=12))", "INBOUND = (timedelta(minutes=31), timedelta(hours=12))"),
    "record: S1 inbound window 1 minute short at the far end": (RECORD, "INBOUND = (timedelta(minutes=30), timedelta(hours=12))", "INBOUND = (timedelta(minutes=30), timedelta(hours=11, minutes=59))"),
    "record: S3 window 1 minute short": (RECORD, "NEAR = timedelta(hours=24) ", "NEAR = timedelta(hours=23, minutes=59) "),
    "record: S3 window 1 minute long": (RECORD, "NEAR = timedelta(hours=24) ", "NEAR = timedelta(hours=24, minutes=1) "),
    "record: S4 window 1 minute short": (RECORD, "LATE = timedelta(hours=48) ", "LATE = timedelta(hours=47, minutes=59) "),
    "record: S4 window 1 minute long": (RECORD, "LATE = timedelta(hours=48) ", "LATE = timedelta(hours=48, minutes=1) "),
    "record: a window leaves out its early end": (RECORD, "ordered[bisect_left(times, lo):", "ordered[bisect_right(times, lo):"),
    "record: a window leaves out its late end": (RECORD, ":bisect_right(times, hi)]", ":bisect_left(times, hi)]"),
    "record: main runs with no counting start": (RECORD, "              \"(docs/flight-lookup-plan.md)\", file=sys.stderr)\n        return 2\n", "              \"(docs/flight-lookup-plan.md)\", file=sys.stderr)\n"),
    "record: progress written once": (RECORD, 'write(result, folder / "progress.json", once=False)', 'write(result, folder / "progress.json", once=True)'),
    # rule C8: the range, the floor and the rounding
    "rates: a range from one airline-and-week group": (RATES, "        if len({(i.airline, week(i.day)) for i in items}) >= 2:", "        if True:"),
    "rates: a range from one day group": (RATES, "        if len({i.day for i in items}) >= 2:", "        if True:"),
    "rates: a range at zero cancelled": (RATES, "if 0 < cancelled < n_all:", "if cancelled < n_all:"),
    "rates: a range when all are cancelled": (RATES, "if 0 < cancelled < n_all:", "if 0 < cancelled:"),
    "rates: the smaller standard error": (RATES, "max(se_aw, se_d)", "min(se_aw, se_d)"),
    "rates: no small-sample factor": (RATES, "math.sqrt(groups / (groups - 1) * squares)", "math.sqrt(squares)"),
    "rates: weeks start on Monday": (RATES, "(day.weekday() + 1) % 7", "day.weekday()"),
    "rates: range on the rate scale": (RATES, "hi = 1 / (1 / (1 + math.exp(-(logit + half))))", "hi = 1 / (r + 2 * max(se_aw, se_d))"),
    "rates: floor at 9": (RATES, "FLOOR_CANCELLED, FLOOR_AIRLINES, FLOOR_DAYS = 10, 5, 5", "FLOOR_CANCELLED, FLOOR_AIRLINES, FLOOR_DAYS = 9, 5, 5"),
    "rates: floor without the airline count": (RATES, " and airlines >= FLOOR_AIRLINES", ""),
    "rates: floor without the day count": (RATES, " and days >= FLOOR_DAYS", ""),
    "rates: floor counts every flight's airline": (RATES, "len({i.airline for i in items if i.k})", "len({i.airline for i in items})"),
    "rates: halves down": (RATES, "math.floor(x / s + 0.5) * s", "math.ceil(x / s - 0.5) * s"),
    "rates: no step of 10": (RATES, "    if x < 1000:\n        return 10\n", ""),
    "rates: ends rounded inward": (RATES, "return math.floor(lo / step(lo)) * step(lo), math.ceil(hi / step(hi)) * step(hi)", "return math.ceil(lo / step(lo)) * step(lo), math.floor(hi / step(hi)) * step(hi)"),
    # a sign's lift and its scores
    "rates: lift range at 2 standard errors": (RATES, "LIFT_SE = 2.5", "LIFT_SE = 2"),
    "rates: a range touching 1 passes": (RATES, "return clears_floor and lower is not None and lower > 1", "return clears_floor and lower is not None and lower >= 1"),
    "rates: lift without the floor": (RATES, "    clears = w.clears_floor\n", "    clears = True\n"),
    "rates: a ratio with no cancelled flight without the sign": (RATES, "    if clears and k0:\n", "    if clears:\n"),
    "rates: split scored with the one rate": (RATES, "rated += [(i, half) for i in side]", "rated += [(i, one) for i in side]"),
    "rates: gain range from the plain standard error": (RATES, "    se = max(found) if None not in found else None\n", "    se = math.sqrt(math.fsum((g - gain) ** 2 for _, g in gains) / (n - 1) / n)\n"),
    "rates: lift passes on the ratio": (RATES, "passes(clears, lo))", "passes(clears, times))"),
    "rates: lift with the smaller standard error": (RATES, "se_log = max(found)", "se_log = min(found)"),
    "rates: gain range from the smaller standard error": (RATES, "    se = max(found) if None not in found else None\n", "    se = min(found) if None not in found else None\n"),
    # the figures check: the code against the figures file's SQL
    "figures: SQL from the wrong section": (FIGURES, "search(doc, heading.end(), stop)", "search(doc, 0, stop)"),
    "figures: a flight difference not reported": (FIGURES, "if a0.get(fid) != code.get(fid)}", "if (fid in a0) != (fid in code)}"),
    "figures: a figure off by one passes": (FIGURES, '        if value == expected:\n            print(f"{name}: {show(value)} ok")\n', '        if all(abs(a - b) <= 1 for a, b in zip(value, expected)):\n            print(f"{name}: {show(value)} ok")\n'),
    "figures: a cell difference not reported": (FIGURES, "if a0.get((h, ids)) != code.get((h, ids))]", "if False]"),
    "figures: cells compared on one side only": (FIGURES, "for h, ids in a0.keys() | code.keys()", "for h, ids in a0.keys() & code.keys()"),
    "figures: a found difference does not fail": (FIGURES, "failed = failed or bool(found)", "failed = failed"),
    "figures: an A25 difference does not fail": (FIGURES, '                  f"{show_signs(expected)}")\n            failed = True\n', '                  f"{show_signs(expected)}")\n'),
    "figures: S1 counted with arrivals": (FIGURES, 'c.h == h and (sign != "S1" or c.flight.key[0] == "D")', "c.h == h"),
    "figures: a sign difference not reported": (FIGURES, "if a0.get((h, numbers)) != code.get((h, numbers)))", "if False)"),
    "figures: the whole `sign` table read": (FIGURES, '"SELECT sign, h, flight_key FROM signcell WHERE present"', '"SELECT sign, h, flight_key FROM sign"'),
    "figures: the last snapshot as first_fetch": (FIGURES, 'snaps[0]["fetched_at"]', 'snaps[-1]["fetched_at"]'),
    "figures: signs compared on one side only": (FIGURES, "for h, numbers in a0.keys() | code.keys()", "for h, numbers in a0.keys() & code.keys()"),
    "figures: a ratio difference not reported": (FIGURES, "if a0b.get((sign, h)) != code.get((sign, h)))", "if False)"),
    "figures: an A29 difference does not fail": (FIGURES, '                  f"{show_a29(name, expected)}")\n            failed = True\n', '                  f"{show_a29(name, expected)}")\n'),
    "figures: an A3 or A17 difference does not fail": (FIGURES, '                  + f", the figures file {expected:,}")\n            failed = True\n', '                  + f", the figures file {expected:,}")\n'),
    "figures: A3's split reversed": (FIGURES, 'by_id[fid]["last_seen_at"] < by_id[fid]["sched_utc_final"]', 'by_id[fid]["last_seen_at"] >= by_id[fid]["sched_utc_final"]'),
    "figures: A3's split counts a number last seen at its time as before": (FIGURES, 'by_id[fid]["last_seen_at"] < by_id[fid]["sched_utc_final"]', 'by_id[fid]["last_seen_at"] <= by_id[fid]["sched_utc_final"]'),
    "figures: A17's after and holds rows swapped": (FIGURES, 'a17 = (s.late_after, s.late_holds, s.late_unplaced, s.late_before)', 'a17 = (s.late_holds, s.late_after, s.late_unplaced, s.late_before)'),
    # the tagged check: the tagged rules' build and the current one, two model folders compared four ways
    "tagged check: the fixture's hash not checked": (TAGGED_CHECK, "    if found != TAGGED_SHA256:\n", "    if False:\n"),
    "tagged check: a table skipped": (TAGGED_CHECK, "        for table in TABLES:\n            files = ", "        for table in TABLES[:-1]:\n            files = "),
    "tagged check: repeats not counted": (TAGGED_CHECK, "EXCEPT ALL SELECT", "EXCEPT SELECT"),
    "tagged check: rows compared one way only": (TAGGED_CHECK, "zip((files, files[::-1]), names)", "zip((files,), names)"),
    "tagged check: types not compared": (TAGGED_CHECK, "[(name, kind) for name, kind, *_ in con.execute(", "[name for name, kind, *_ in con.execute("),
    "tagged check: load() not compared": (TAGGED_CHECK, "for part in LOAD_PARTS if left[part] != right[part]", 'for part in LOAD_PARTS if part != "observations" and left[part] != right[part]'),
    "tagged check: progress.json not compared": (TAGGED_CHECK, "    if first != second:\n", "    if False:\n"),
    "tagged check: cut by rounding": (TAGGED_CHECK, "kept = math.floor(len(times) * fraction)", "kept = round(len(times) * fraction)"),
    "tagged check: a missing progress.json not reported": (TAGGED_CHECK, "        if found is None:  # two runs that both write nothing", "        if False:  # two runs that both write nothing"),
    "tagged check: exit 0 on a difference": (TAGGED_CHECK, "    return 1 if failed else 0\n", "    return 0\n"),
    "tagged check: a work folder in use reused": (TAGGED_CHECK, "    if work.exists() and (not work.is_dir() or any(work.iterdir())):\n", "    if False:\n"),
    "tagged check: tag and fixture not compared": (TAGGED_CHECK, "    if tag is not None and tag != TAGGED_RULES.read_bytes():\n", "    if False:\n"),
    "tagged check: check 3 dropped": (EVERY_CHECK, "    return compare_tables(tagged, new) + compare_load(tagged, new) + progress\n", "    return compare_tables(tagged, new) + progress\n"),
    "tagged check: check 4 dropped": (EVERY_CHECK, "    return compare_tables(tagged, new) + compare_load(tagged, new) + progress\n", "    return compare_tables(tagged, new) + compare_load(tagged, new)\n"),
    "tagged check: a folder compared with itself": (EVERY_CHECK, "    return compare_tables(tagged, new) + compare_load(tagged, new) + progress\n", "    return compare_tables(tagged, tagged) + compare_load(tagged, tagged) + progress\n"),
    "tagged check: the last archive decides the exit": (EVERY_CHECK, "        failed = failed or bool(lines)\n", "        failed = bool(lines)\n"),
    "tagged check: a fraction given twice accepted": (TAGGED_CHECK, "    if len(set(labels)) != len(labels):\n", "    if False:\n"),
    "tagged check: a work folder inside the archive accepted": (TAGGED_CHECK, "        if work.resolve().is_relative_to(archive):\n", "        if False:\n"),
    "tagged check: a work folder inside the archive compared unresolved": (TAGGED_CHECK, "    for archive in (raw.resolve(), receipts.resolve()):\n        if work.resolve().is_relative_to(archive):\n", "    for archive in (raw, receipts):\n        if work.is_relative_to(archive):\n"),
    "tagged check: uncommitted changes shown as clean": (TAGGED_CHECK, "    changed = [line[3:] for line in status.stdout.splitlines()]", "    changed = []"),
    # the stage: each date folder's per-board work staged on its own, and the whole-history rules reading it
    "tagged: a dropped snapshot's rows let into rows": (TAGGED, "        SELECT * FROM staged_rows\n        WHERE snapshot_id IN", "        SELECT * FROM staged_rows\n        WHERE true OR snapshot_id IN"),
    "tagged: a snapshot's raw count taken after duplicates are removed": (TAGGED, "count(DISTINCT page) AS pages, count(*) AS rows_raw,", "count(DISTINCT page) AS pages, count(DISTINCT ({fields})) AS rows_raw,"),
    "tagged: a receipts day skipped": (TAGGED_STAGE, '        receipt_days, names = _days(receipts_dir, "*.json", _in_a_date_folder)\n', '        receipt_days, names = _days(receipts_dir, "*.json", _in_a_date_folder)\n        receipt_days = receipt_days[1:]\n'),
    "stage: snapshot files outside the date folders ignored": (STAGE, '    if names:\n        n = len(names)\n        raise ValueError(f"{n} files under', '    if False:\n        n = len(names)\n        raise ValueError(f"{n} files under'),
    "stage: receipts outside the date folders ignored": (STAGE, '        if names:\n            n = len(names)\n            raise ValueError(f"{n} receipt files under', '        if False:\n            n = len(names)\n            raise ValueError(f"{n} receipt files under'),
    "stage: an empty date folder read": (STAGE, "if d.is_dir() and any(d.rglob(pattern))]", "if d.is_dir()]"),
    "stage: a quote in a path not doubled": (STAGE, """    return str(path).replace("'", "''")\n""", "    return str(path)\n"),
    "stage: the date in a staged path read as a column": (STAGE, "hive_partitioning = false", "hive_partitioning = true"),
    "stage: a nested date folder accepted": (STAGE, "    return _SNAPSHOT_FILE.fullmatch(path) is not None\n", "    return _SNAPSHOT_FILE.search(path) is not None\n"),
    "stage: a snapshot path with an impossible time read": (("src/model/rules.py", ["tests/test_model_stage.py"]), "    if bad:\n", "    if False:\n"),
    # reuse: a staged day used again only while its marker matches its files, the model's source and DuckDB
    "stage: a changed folder's stage reused": (STAGE, "    return found == marker and", '    return found["fingerprint"] == marker["fingerprint"] and'),
    "stage: file sizes left out of the listing": (STAGE, "[f.relative_to(day).as_posix(), f.stat().st_size]", "[f.relative_to(day).as_posix(), 0]"),
    "stage: a staged day read after its folder is gone": (STAGE, "    return Stage(raw_days=tuple(d.name for d in raw_days),", '    return Stage(raw_days=tuple(sorted(p.name for p in (stage_dir / "raw").glob("date=*"))),'),
    "stage: marker written first": (STAGE, "    for name, query in files.items():\n        _copy(con, query, out / name)\n    _mark(out, marker)\n", "    _mark(out, marker)\n    for name, query in files.items():\n        _copy(con, query, out / name)\n"),
    "stage: old marker kept while staging again": (STAGE, "    (out / MARKER).unlink(missing_ok=True)\n", ""),
    "stage: fingerprint not compared": (STAGE, "    return found == marker and", '    return found["files"] == marker["files"] and'),
    "stage: fingerprint without the DuckDB version": (STAGE, "    digest.update(duckdb_version.encode())\n", ""),
    "stage: fingerprint of rules.py only": (STAGE, '        sources = sorted(Path(__file__).resolve().parent.glob("*.py"))\n', '        sources = [Path(__file__).resolve().parent / "rules.py"]\n'),
    "stage: a damaged marker stops the build": (STAGE, "    except (OSError, ValueError):\n        return False\n", "    except OSError:\n        return False\n"),
    "stage: staged files not checked": (STAGE, " and all((out / name).is_file() for name in files)", ""),
    "stage: restage ignored": (STAGE, "    if not restage and _current(out, marker, files):\n", "    if _current(out, marker, files):\n"),
    "stage: leftover temp files kept": (STAGE, '    for leftover in out.glob("*.tmp"):  # a stopped _copy\'s or _mark\'s temporary file\n        leftover.unlink()\n', ""),
    "stage: a staged receipts day read after its folder is gone": (STAGE, "receipt_days=tuple(d.name for d in receipt_days),", 'receipt_days=tuple(sorted(p.name for p in (stage_dir / "receipts").glob("date=*"))),'),
    "stage: a day listed after it is read": (STAGE, "    read()\n    out.mkdir(parents=True, exist_ok=True)\n", '    read()\n    marker = {"fingerprint": print_, "files": listing(day, pattern)}\n    out.mkdir(parents=True, exist_ok=True)\n'),
    # the build: DuckDB's memory limit, threads and temp folder, the options, and the model folder written whole
    "build: memory limit not set": (BUILD, """    con.execute(f"SET memory_limit = '{_sql(memory_limit)}'")\n""", ""),
    "build: threads not set": (BUILD, '    con.execute(f"SET threads = {int(threads)}")\n', ""),
    "build: temp directory not set": (BUILD, """    con.execute(f"SET temp_directory = '{_sql(str(temp_dir))}'")\n""", ""),
    "build: default memory limit 2GB": (BUILD, 'MEMORY_LIMIT = "1GB"', 'MEMORY_LIMIT = "2GB"'),
    "build: --temp-dir ignored": (BUILD, "temp_dir=args.temp_dir)", "temp_dir=None)"),
    "build: --restage ignored": (BUILD, "restage=args.restage,", "restage=False,"),
    "build: temporary stage kept": (BUILD, 'stage_dir = Path(temporary.enter_context(tempfile.TemporaryDirectory(prefix="model-stage-")))', 'stage_dir = Path(tempfile.mkdtemp(prefix="model-stage-"))'),
    "build: temporary DuckDB folder kept": (BUILD, 'temp_dir = Path(temporary.enter_context(tempfile.TemporaryDirectory(prefix="model-build-")))', 'temp_dir = Path(tempfile.mkdtemp(prefix="model-build-"))'),
    "build: model written in place": (BUILD, '            _copy_out(con, table, building / f"{table}.parquet")\n', '            _copy_out(con, table, out_dir / f"{table}.parquet")\n'),
    "build: last model overwritten while the new one is written": (BUILD, '            _copy_out(con, table, building / f"{table}.parquet")\n', '            _copy_out(con, table, out_dir / f"{table}.parquet") if out_dir.exists() else None\n            _copy_out(con, table, building / f"{table}.parquet")\n'),
    "build: half-written model kept after a failure": (BUILD, "    except BaseException:\n        shutil.rmtree(building, ignore_errors=True)\n", "    except BaseException:\n"),
    "build: half-written model kept after a Ctrl-C": (BUILD, "    except BaseException:\n", "    except Exception:\n"),
    "build: a folder that is not a model replaced": (BUILD, '            if names:\n                raise ValueError(f"{folder} holds files', '            if False:\n                raise ValueError(f"{folder} holds files'),
    "build: a folder that is not a model refused only after the staging": (BUILD, "    refuse_foreign(out_dir)  # before any staging", "    pass  # before any staging"),
    "build: last model lost after a stop between the renames": (BUILD, "        old.rename(out_dir)\n", "        pass\n"),
    "build: a partial last model put back": (BUILD, " and _every_table_in(old):\n", ":\n"),
    "build: a stage folder inside the archive accepted": (BUILD, "(stage.is_relative_to(source.resolve()) or source.resolve().is_relative_to(stage))", "(source.resolve().is_relative_to(stage))"),
    "build: a stage folder holding the archive accepted": (BUILD, "(stage.is_relative_to(source.resolve()) or source.resolve().is_relative_to(stage))", "(stage.is_relative_to(source.resolve()))"),
    "build: a folder named like a table taken for one": (BUILD, "if p.name not in model_files or not p.is_file()", "if p.name not in model_files"),
    "build: write_model without its own refusal": (BUILD, "    refuse_foreign(out_dir)  # before any work\n", ""),
    # rules shown only on pages: C10's label and DELAYED, C9's warning, the count line and the late line
    "display: cancelled label before still listed": (DISPLAY, '    if "open" in outcomes:\n        return UPCOMING if f.key[2] > last_fetch else NO_NEWS_YET  # key[2]: the slot\'s scheduled time\n    if "canceled" in outcomes:\n        return CANCELLED\n', '    if "canceled" in outcomes:\n        return CANCELLED\n    if "open" in outcomes:\n        return UPCOMING if f.key[2] > last_fetch else NO_NEWS_YET  # key[2]: the slot\'s scheduled time\n'),
    "display: still listed before departed": (DISPLAY, '    if outcomes & OPERATED:\n        return DEPARTED if "departed" in outcomes else LANDED\n    if "open" in outcomes:\n        return UPCOMING if f.key[2] > last_fetch else NO_NEWS_YET  # key[2]: the slot\'s scheduled time\n', '    if "open" in outcomes:\n        return UPCOMING if f.key[2] > last_fetch else NO_NEWS_YET  # key[2]: the slot\'s scheduled time\n    if outcomes & OPERATED:\n        return DEPARTED if "departed" in outcomes else LANDED\n'),
    "words: notice boundary 60 in the lower rule": (WORDS, "    if lo >= 0 and hi < 60:", "    if lo >= 0 and hi <= 60:"),
    "words: 1 hours": (WORDS, "if h == 1 else f\"Cancelled with at least {h} hours' notice.\"", "if h == 0 else f\"Cancelled with at least {h} hours' notice.\""),
    "words: vanished line without its day-ahead sentence": (WORDS, 'return f"{note} Check with your airline." if ahead else note', "return note"),
    "words: landed around on a day with no final word": (WORDS, "    if label in (LANDED, DEPARTED):\n        said", "    if label in (LANDED, DEPARTED, UPCOMING):\n        said"),
    "words: expected shown when the same": (WORDS, "(label in (UPCOMING, NO_NEWS_YET, UNKNOWN) and est != sched)", "(label in (UPCOMING, NO_NEWS_YET, UNKNOWN))"),
    "display: DELAYED from the airport's word": (FLIGHTS, 'delayed=display.delayed_an_hour(f) and label not in (words.CANCELLED, words.UNKNOWN),', 'delayed=any(o["status"] == "DELAYED" for o in own),'),
    "display: DELAYED at 59 minutes": (DISPLAY, "late >= DELAY_MINUTES", "late >= DELAY_MINUTES - 1"),
    "flights: DELAYED beside CANCELLED": (FLIGHTS, "delayed=display.delayed_an_hour(f) and label not in (words.CANCELLED, words.UNKNOWN),", "delayed=display.delayed_an_hour(f),"),
    "flights: list DELAYED from the first number only": (FLIGHTS, "delayed=any(r.delayed for r in members),", "delayed=members[0].delayed,"),
    "display: warning from the last cancellation": (DISPLAY, '    first = min((by_id[fid]', '    first = max((by_id[fid]'),
    "display: late line from the last cancelled number": (DISPLAY, 'late = Counter(_late(by_id[warning_number(f, by_id)]) for f in flights_', 'late = Counter(_late(max((by_id[fid] for fid in f.numbers if by_id[fid]["outcome"] == "canceled"), key=lambda r: r["canceled_first_seen_at"])) for f in flights_'),
    "display: censored brackets counted as after": (DISPLAY, '    if r["cancel_lead_censored"]:\n        return "unplaced"\n    if r["cancel_lead_max_min"] < 0:\n        return "after"\n', '    if r["cancel_lead_max_min"] < 0:\n        return "after"\n    if r["cancel_lead_censored"]:\n        return "unplaced"\n'),
    "display: gap and no-final-status counts swapped": (DISPLAY, 'unknown_gap=gap, unknown_no_final=len(unknown) - gap,', 'unknown_gap=len(unknown) - gap, unknown_no_final=gap,'),
    "display: first record from the UTC date": (DISPLAY, 'first_record=words.il_time(snaps[0]["fetched_at"]).date()', 'first_record=snaps[0]["fetched_at"].date()'),
    # what changed, titles, "Also sold as", the twin lines and the story picker (docs/site-redesign.md, "What changed", "Codeshares", "Names", front page item 6)
    "words: first on the list for the records' first list": (SITE, "    resumes = frozenset({first_check} | {end for _, end in gaps})", "    resumes = frozenset({end for _, end in gaps})"),
    "words: first line without its date": (WORDS, 'when = f"at {local:%H:%M}" if local.date() == page_date else', 'when = f"at {local:%H:%M}" if True else'),
    "flights: title of the oldest city first": (FLIGHTS, "    for r in _newest_first(rows):\n        same = ", "    for r in reversed(_newest_first(rows)):\n        same = "),
    "flights: a cut-short city named twice": (FLIGHTS, "        same = [c for c in names if c.startswith(r.city) or r.city.startswith(c)]", "        same = [c for c in names if c == r.city]"),
    "flights: other cities counted wrong": (FLIGHTS, 'f"{len(cities) - 2} other cities"', 'f"{len(cities) - 1} other cities"'),
    "flights: story keeps a flight first listed late": (FLIGHTS, "    told = [fl for fl in flights_ if fl.first_seen <= fl.sched_utc]\n", "    told = flights_\n"),
    "flights: story skips a flight listed at its time": (FLIGHTS, "    told = [fl for fl in flights_ if fl.first_seen <= fl.sched_utc]\n", "    told = [fl for fl in flights_ if fl.first_seen < fl.sched_utc]\n"),
    "views: also sold as without its brackets": (VIEWS, 'f"{e(words.SAME_PLANE)}</p>")', 'f"{e(words.SAME_PLANE.replace(\'(\', \'\').replace(\')\', \'\'))}</p>")'),
    "views: twin line of the wrong verb": (VIEWS, "        before, after = words.twin(other[0])", '        before, after = words.twin("departed")'),
    # every page's top line, the day page and the cancelled-flights page (docs/site-redesign.md, "Every page", "Day page", "Cancelled flights")
    "views: updated instant in Israel time": (VIEWS_SITE, 'instant = f"{updated:%Y-%m-%dT%H:%M:%SZ}"', 'instant = f"{words.il_time(updated):%Y-%m-%dT%H:%M:%SZ}"'),
    "views: no-script updated in UTC": (VIEWS_SITE, "{e(words.updated_at(updated))}</p>", '{e(f"Updated {updated.day} {updated:%b} at {updated:%H:%M}")}</p>'),
    "views: fromhere.js only on flight pages": (VIEWS_SITE, """        + f'<script src="{root}fromhere.js" defer></script>\\n'\n""", """        + (f'<script src="{root}fromhere.js" defer></script>\\n' if " · " in title else "")\n"""),
    "views: the front page's name not its h1": (VIEWS_SITE, '    tag = "h1" if front else "p"\n', '    tag = "p"\n'),
    "views: day title keeps a zero": (WORDS_VIEWS, "*(part for n, part in counts if n)", "*(part for n, part in counts)"),
    "views: the sentence in the notice column": (VIEWS, "{e(fl.lead.notice.short)}</td></tr>'", "{e(fl.lead.notice.sentence)}</td></tr>'"),
    "site: day pages updated at the first record": (SITE, "views.day_page(info, by_day[info.day], last_check, started)", "views.day_page(info, by_day[info.day], first_check, started)"),
    # the flight page: the traveller's day, the strip, the later and the past days (docs/flight-lookup.md, "Pages", Flight page)
    "views: later days newest first": (VIEWS, "    later = ahead[1:]\n", "    later = ahead[:0:-1]\n"),
    "views: past days oldest first": (VIEWS, "past = [r for r in reversed(by_time) if", "past = [r for r in by_time if"),
    "views: traveller's day by its label": (VIEWS, "ahead = [r for r in by_time if r.sched_utc_final > updated]", "ahead = [r for r in by_time if r.label == words.UPCOMING]"),
    "views: strip key counts the flights": (VIEWS, "counts = Counter(r.label for r in by_time)", "counts = Counter(r.label for r in {r.day: r for r in by_time}.values())"),
    "views: a month's name on every mark": (VIEWS, """li = "<li>" if (r.day.year, r.day.month) == month else f'<li""", """li = f'<li"""),
    "views: the expected note on every day": (VIEWS, "expected_note=r is expected,", "expected_note=words.shows_expected(r.est_final, r.sched_final, r.label),"),
    "views: not-listed line while still listed": (VIEWS_SITE, "still = latest.last_seen_at >= updated", "still = latest.last_seen_at > updated"),
    "views: marked-cancelled line beside the twin line": (VIEWS, "    elif ahead and r.label == words.CANCELLED:", "    if ahead and r.label == words.CANCELLED:"),
    "views: marked-cancelled line on a past day": (VIEWS, "    elif ahead and r.label == words.CANCELLED:", "    elif r.label == words.CANCELLED:"),
    "views: a past day carries data-sched": (VIEWS, """if ahead else ""  # the model's naive UTC, as itself""", """if True else ""  # the model's naive UTC, as itself"""),
    "views: the final note under the first list that quotes them": (VIEWS, "final = next((r for r in quoting if r.label == words.CANCELLED), quoting[0] if quoting else None)", "final = quoting[0] if quoting else None"),
    "views: support in every day": (VIEWS, "    if top:\n", "    if True:\n"),
    'views: chances on a cancelled day ahead': (SITE_VIEWS, 'upcoming=r.label == words.UPCOMING', 'upcoming=True'),
    'views: worked-out line left out': (VIEWS, 'for flying, stands in ((True, carried), (False, next_flight)) if stands]', 'for flying, stands in ((False, next_flight),) if stands]'),
    'views: every pair shown without scripts': (VIEWS, 'data-upto="{upto}"{" hidden" if i else ""}>\'', 'data-upto="{upto}">\''),
    'views: pairs for stretches already behind': (CHANCES_VIEWS, 'for after, _, h in blend.STRETCHES if left > after}', 'for after, _, h in blend.STRETCHES}'),
    'views: flight-ahead headline with none ahead': (VIEWS, 'words.headline(*next_flight, False)', 'words.headline(*next_flight, True)'),
    'views: partner line with the published name': (VIEWS, 'words.partner(own.name, lead, spoken, e, d)', 'words.partner(own.name, lead, whose.name, e, d)'),
    'views: airline dates where the worked-out line gives them': (VIEWS, '_so_far(whose, not (seen and seen.worked.names_airline_week and seen.airline.week == whose.week))', '_so_far(whose, True)'),
    'views: no-flight-ahead chance from the 3-hour row': (CHANCES_VIEWS, 'blend.row_for(None), "unknown"', '3, "unknown"'),
    "site: fallback list left empty": (SITE, "names_fallback=tuple(fallback))", "names_fallback=())"),
    "site: waiting list swapped for the fallback list": (SITE, "names_waiting=tuple(names.waiting(records, table, c1_flights)),", "names_waiting=tuple(fallback),"),
    "site: board time from the first board": (SITE, "Facts(board_time=last_check,", "Facts(board_time=first_check,"),
    "site: story without its day": (SITE, 'f"{told[1]}, {story.day.day} {story.day:%B}"', "told[1]"),
    'site: the airline of each day': (SITE, 'for airline in [views.page_flight(page_rows, last_check, page_flights[page]).airline]', 'for airline in {f.airline for f in page_flights[page]}'),
    "views: the number's dates where the worked-out line gives them": (VIEWS, '_so_far(own, not (seen and seen.worked.names_number_week and seen.number.week == own.week))', '_so_far(own, True)'),
    'views: a so-far line with no flights': (VIEWS, '    if own.flights:\n', '    if True:\n'),
    'views: an all-airlines form below the floor': (VIEWS, '            if late and row.clears_floor:\n', '            if late:\n'),
    'views: the form without a time below the floor': (VIEWS, '    if late and airport.total.clears_floor:\n', '    if late:\n'),
    'views: all-airlines line with no flight that flew': (VIEWS, 'late = words.about(delay.cancelled / delay.flights) if delay.flights else None', 'late = words.about(delay.cancelled / delay.flights)'),
    'views: all-airlines delays with a floor': (VIEWS, 'late = words.about(delay.cancelled / delay.flights) if delay.flights else None', 'late = words.about(delay.cancelled / delay.flights) if delay.clears_floor else None'),
    "views: the newest day's airline with a day ahead": (VIEWS, '    return counting.flight_of(flights_)[(ahead[0] if ahead else by_time[-1]).flight_id]', '    return counting.flight_of(flights_)[by_time[-1].flight_id]'),
    'views: not on the list since, whatever came after': (PAGE_FACTS, 'last is None or any(r.sched_utc_final > last and r.last_seen_at > last for r in rows)', 'last is None'),
    'views: no-flight-ahead parts shown with a day ahead': (VIEWS, '    hide = " hidden" if ahead else ""\n', '    hide = ""\n'),
    "views: the airline's line under the number's own airline": (VIEWS, 'forecast.history(records.published[airline], theirs)', 'forecast.history(latest.airline_name, theirs)'),
    'views: freshness instant in Israel time': (VIEWS, '<span data-updated="{updated:%Y-%m-%dT%H:%M:%SZ}">', '<span data-updated="{words.il_time(updated):%Y-%m-%dT%H:%M:%SZ}">'),
    'views: head separators left to the style sheet': (VIEWS, '<p class="head">{" · ".join(parts)}</p>', '<p class="head">{" ".join(parts)}</p>'),
    "views: a later day's chances on two lines": (VIEWS, 'body = _figs(headline) if top else [', 'body = _figs(headline) if True else ['),
    "views: a day already showing DELAYED shows the delay chance too": (CHANCES_VIEWS, "delay=NO_CHANCE if a.delayed else three(DELAYS, pooled.ROW)", "delay=three(DELAYS, pooled.ROW)"),
    "views: since line counts a flight removed before the last cancellation": (PAGE_FACTS, " and r.last_seen_at > last for r in rows", " for r in rows"),
    "views: no fallback on a partner page": (VIEWS, "        spoken = names.fallback(published[airline])\n", "        spoken = spoken\n"),
    "views: an empty fallback name printed": (VIEWS, "        if not spoken:  # the airport's published name is empty", "        if False:  # the airport's published name is empty"),
    "views: fallback on the number's own page": (VIEWS, "    if airline != rows[0].airline and spoken is None:", "    if spoken is None:"),
    "views: #now renamed away from fromhere.js": (VIEWS_NAMES, """'<div id="now">'""", """'<div id="top">'"""),
    "views: a day's own lines renamed away from fromhere.js": (VIEWS_NAMES, """'<div class="own">'""", """'<div class="mine">'"""),
    "views: a pair renamed away from fromhere.js": (VIEWS_NAMES, '<div class="pair" data-after=', '<div class="option" data-after='),
    "views: the all-airlines line's top bound renamed away from fromhere.js": (VIEWS_NAMES, '<div class="aa" data-more-after=', '<div class="aa" data-more='),
    "flights: a twin with no news yet read as still on": (FLIGHTS, 'words.NO_NEWS_YET: "has no news yet"}', 'words.NO_NEWS_YET: "is still listed"}'),
    "words: every name takes 's": (WORDS, 'return "\'" if name.endswith("s") else "\'s"', 'return "\'s"'),
    "words: every name takes a bare apostrophe": (WORDS, 'return "\'" if name.endswith("s") else "\'s"', 'return "\'"'),
    "words: removed under an hour early reads 0 hours": (WORDS, 'how = "less than an hour" if early < 1 else hours(early)', "how = hours(early)"),
    # clean-up batch A's test gaps: each survived before its test
    "check: the worked-out line without its from": (CHECK, 'WORKED_OUT = re.compile(r"\\bWorked out (?:mostly )?from\\b")', 'WORKED_OUT = re.compile(r"\\bWorked out\\b")'),
    "flights: the day-ahead sentence from local time": (FLIGHTS, 'label_note=words.label_note(f, label, f["sched_utc_final"] > last_fetch)', 'label_note=words.label_note(f, label, f["sched_local_final"] > last_fetch)'),
    "flights: DELAYED only on a day that flew": (FLIGHTS, "delayed=display.delayed_an_hour(f) and label not in (words.CANCELLED, words.UNKNOWN),", "delayed=display.delayed_an_hour(f) and label in (words.DEPARTED, words.LANDED),"),
    "views: the phone prefix without its colon": (VIEWS, '<span class="pre">{e(words.NOTICE_GIVEN)}: </span>', '<span class="pre">{e(words.NOTICE_GIVEN)} </span>'),
    "words: Already never read": (WORDS, "{'Already' if o['observed_at'] in resumes else 'First'} on the list", "{'First'} on the list"),
    "site: Already on the list only at the records' first list": (SITE, "    resumes = frozenset({first_check} | {end for _, end in gaps})", "    resumes = frozenset({first_check})"),
    "words: the no-flight-ahead line claims the airline's dates": (WORDS, '        return Worked(line + text(" and ") + whose + text("."), False, False)', '        return Worked(line + text(" and ") + whose + text("."), False, airline.week is not None)'),
    "words: the partner line's possessive read on the marked name": (WORDS, 'worked out from {s}" + possessive(spoken)', 'worked out from {s}" + possessive(data(spoken))'),
    "words: the mostly-from airline not marked as data": (WORDS, "p=_whose(spoken, text, data)", "p=_whose(spoken, text, str)"),
    "site: the front page's figures as of the first record": (SITE, "    summary = display.summary(table, obs, snaps)\n", "    summary = display.summary(table, obs, snaps[:1])\n"),
    "views: the first section's anchor written twice": (VIEWS, "<h2>{e(words.MEANS)}</h2>", '<h2 id="{words.MEANS_ANCHOR}">{e(words.MEANS)}</h2>'),
    "views: the cancelled line in a list of changes without its hook": (VIEWS, "    return (f'<li class=\"is-cancel\"><span class=\"t\">", "    return (f'<li><span class=\"t\">"),
    "views: the cancelled word outside its span": (VIEWS, "f'{e(before)}<span class=\"w\">{e(word)}</span>{e(after)}</li>')", "f'{e(before)}{e(word)}{e(after)}</li>')"),
    "words: a cancellation after a move not found": (WORDS, 'at = 0 if parts[0] == "Cancelled" else 1 if parts[1:2] == ["cancelled"] else None', 'at = 0 if parts[0] == "Cancelled" else None'),
    "words: the earliest record's already cancelled found": (WORDS, 'at = 0 if parts[0] == "Cancelled" else', 'at = 0 if parts[0] in ("Cancelled", "already cancelled") else'),
    # the blend: a number's, an airline's and the airport's records, and the two chances (docs/flight-lookup.md, "The blend")
    "blend: number weight 13": (BLEND, "NUMBER_WEIGHT = 14", "NUMBER_WEIGHT = 13"),
    "blend: airline weight 99": (BLEND, "AIRLINE_WEIGHT = 100", "AIRLINE_WEIGHT = 99"),
    "blend: weights swapped": (BLEND, "_share(airport.total), AIRLINE_WEIGHT)\n    chance = pull(number.cancelled, number.flights, airline_rate, NUMBER_WEIGHT)", "_share(airport.total), NUMBER_WEIGHT)\n    chance = pull(number.cancelled, number.flights, airline_rate, AIRLINE_WEIGHT)"),
    "blend: scaling dropped": (BLEND, "    return chance if factor is None else chance * factor\n", "    return chance\n"),
    "blend: delay scaled": (BLEND, "    return pull(number.delayed, number.flew, airline_rate, NUMBER_WEIGHT)\n", "    return pull(number.delayed, number.flew, airline_rate, NUMBER_WEIGHT) * scaling(airport, row_for(None))\n"),
    "blend: a boundary in the upper stretch": (BLEND, "STRETCHES = ((48, 72, 70),", "STRETCHES = ((47, 72, 70),"),
    "blend: no floor fallback": (BLEND, "    tried = [h, *sorted(c for c in airport.rows if c > h), *sorted((c for c in airport.rows if c < h), reverse=True)]\n", "    tried = [h]\n"),
    "blend: delays of both directions": (BLEND, 'if f.closed and f.result == "operated" and f.key[0] == direction])', 'if f.closed and f.result == "operated"])'),
    "blend: counts from the number's own outcome": (BLEND, "            own[f.key] = f\n", "            own[f.key] = counting.flights([r], last)[0]\n"),
    "blend: a flight still listed counted": (BLEND, "for f in flights_ if known(lab := display.label(f, by_id, last))]", 'for f in flights_ if (lab := display.label(f, by_id, last)) and f.result != "unknown"]'),
    "blend: delays over every flight": (BLEND, "pull(airline.delayed, airline.flew, _share(airport.delay[direction]), AIRLINE_WEIGHT)\n    return pull(number.delayed, number.flew,", "pull(airline.delayed, airline.flights, _share(airport.delay[direction]), AIRLINE_WEIGHT)\n    return pull(number.delayed, number.flights,"),
    "blend: bad week at 7 days": (BLEND, "BAD_WEEK_DAYS = 6", "BAD_WEEK_DAYS = 7"),
    "blend: airline of the number's own": (BLEND, "            per_airline[f.airline][f.key] = f\n", '            per_airline.setdefault(r["airline"], {})[f.key] = f\n'),
    "blend: flat check below the floor": (BLEND, "            if row.clears_floor and 100 * abs(", "            if 100 * abs("),
    "blend: no guard on an airport with no counted flight": (BLEND, "    if not airport.total.flights:\n        return None\n", ""),
    "blend: no guard on a direction with none flown": (BLEND, "    if not airport.delay[direction].flights:\n        return None\n", ""),
    "backtest: the week holds a day not closed": (BACKTEST, "    last = edge.date() - timedelta(days=1)\n", "    last = edge.date()\n"),
    "backtest: counts not cut": (BACKTEST, "before=_start(first))", "before=None)"),
    "backtest: scored on the 3-hour row": (BACKTEST, "ROW = 24  #", "ROW = 3  #"),
    "backtest: flights outside the 24-hour row": (BACKTEST, "if first <= f.day <= last and f.key in row]", 'if first <= f.day <= last and f.closed and f.result != "unknown"]'),
    "backtest: top tenth rounded down": (BACKTEST, "    n = (len(ranked) + 9) // 10\n", "    n = len(ranked) // 10\n"),
    "backtest: double flag at twice": (BACKTEST, "(every.expected_cancelled > 2 * every.cancelled,", "(every.expected_cancelled >= 2 * every.cancelled,"),
    "backtest: half flag off": (BACKTEST, "             2 * every.expected_cancelled < every.cancelled,\n", "             False,\n"),
    "backtest: top-tenth flag reversed": (BACKTEST, "top.cancelled * rest.flights <= rest.cancelled * top.flights)", "top.cancelled * rest.flights >= rest.cancelled * top.flights)"),
    "backtest: ties broken against the flight key": (BACKTEST, "key=lambda i: (-chance(i), i.key))", "key=lambda i: (chance(i), i.key), reverse=True)"),
    "backtest: a flight with no delay chance not counted": (BACKTEST, "no_delay_chance=sum(i.flew and i.delay is None for i in items))", "no_delay_chance=0)"),
    "backtest: scored on the first number, not the lead": (BACKTEST, "        lead = blend.lead(f, by_id)\n", "        lead = by_id[f.numbers[0]]\n"),
    "backtest: the week's last day left out": (BACKTEST, "f.day <= last and", "f.day < last and"),
    "names: an airline no flight is grouped under needed": (NAME_LIST, 'if code in records.airlines else [])', "if code in counted else [])"),
    "names: the floor of 100 read only for a grouping airline": (NAME_LIST, "        if reasons:\n", "        if reasons and code in records.airlines:\n"),
    "names: a missing name exits 0": (NAME_LIST, "    return 1 if missing else 0\n", "    return 0\n"),
    "names: the floor of 100 flights exclusive": (NAME_LIST, "if counted[code] >= FLOOR", "if counted[code] > FLOOR"),
    "names: an unknown result counted": (NAME_LIST, 'if f.result != "unknown":', "if True:"),
    "names: a grouping airline with few flights left out": (NAME_LIST, 'if code in records.airlines else [])', "if code in records.airlines and counted[code] >= FLOOR else [])"),
    "names: the printed count without separators": (NAME_LIST, "{flights_n:,}", "{flights_n}"),
    "names: one flight printed in the plural": (NAME_LIST, "'flight' if flights_n == 1 else 'flights'", "'flights'"),
    "names: no model exits 0": (NAME_LIST, "        return 2\n", "        return 0\n"),
    "names: the header does not say the count is not the pages' figure": (NAME_LIST, " (not the figure on the pages)", ""),
    "names: fallback not title-cased": (NAME_LIST, "word[1:].lower()", "word[1:]"),
    "names: fallback keeps runs of spaces": (NAME_LIST, "for word in published.split())", 'for word in published.split(" "))'),
    "names: waiting keeps the kept names": (NAME_LIST, " if spoken(row[0]) is None]", "]"),
    # the sentence checks: each count and each stop at the owner's numbers, and the build stopped by them
    "sentences: first sight read on any number": (SENTENCES, 'upper = sum(all(by_id[fid]["canceled_at_first_sight"]', 'upper = sum(any(by_id[fid]["canceled_at_first_sight"]'),
    "sentences: first-sight stop at 1 in 100": (SENTENCES, "holds=not upper * 200 > lower)", "holds=not upper * 100 > lower)"),
    "sentences: a page of 14 counted short": (SENTENCES, "t.flights < SHORT_HISTORY", "t.flights <= SHORT_HISTORY"),
    "sentences: the short share turned round": (SENTENCES, "holds=not upper * 4 < lower)", "holds=not upper * 4 > lower)"),
    "sentences: an hour in the band": (SENTENCES, "15 <= m < 60", "15 <= m <= 60"),
    "sentences: the band read on the smallest minutes": (SENTENCES, "return max(flown, default=None)", "return min(flown, default=None)"),
    "sentences: band stop at 54%": (SENTENCES, "holds=not upper * 100 < lower * 55)", "holds=not upper * 100 < lower * 54)"),
    "sentences: the floor not read": (SENTENCES, "holds=floor and falls and falls_again)", "holds=falls and falls_again)"),
    "sentences: equal shares accepted": (SENTENCES, "falls = r3.cancelled * r24.flights < r24.cancelled * r3.flights", "falls = r3.cancelled * r24.flights <= r24.cancelled * r3.flights"),
    "sentences: 24 and 70 not compared": (SENTENCES, "falls_again = r24.cancelled * r70.flights < r70.cancelled * r24.flights", "falls_again = True"),
    "sentences: counts compared, not shares": (SENTENCES, "falls = r3.cancelled * r24.flights < r24.cancelled * r3.flights", "falls = r3.cancelled < r24.cancelled"),
    "sentences: 24 and 70 equal accepted": (SENTENCES, "falls_again = r24.cancelled * r70.flights < r70.cancelled * r24.flights", "falls_again = r24.cancelled * r70.flights <= r70.cancelled * r24.flights"),
    "sentences: floor read on the 3-hour row only": (SENTENCES, "    floor = all(r.clears_floor for r in (r3, r24, r70))\n", "    floor = r3.clears_floor\n"),
    "sentences: check raises nothing": (SENTENCES, "    if failing:\n", "    if False:\n"),
    "site: sentence checks not called": (SITE, "        sentences.check(readings)\n", ""),
    "site: sentence checks off by default": (SITE, "check_sentences: bool = True) -> Site:", "check_sentences: bool = False) -> Site:"),
    "site: build turns the checks off": (SITE, "check_sentences=check_sentences)", "check_sentences=False)"),
    # the runner itself: only a failing test is a catch, a run past the limit is killed whole and counts as caught
    'runner: any non-zero exit counts as caught': (RUNNER, '    if returncode == ExitCode.TESTS_FAILED:\n        return "CAUGHT"', '    if returncode != ExitCode.OK:\n        return "CAUGHT"'),
    'runner: an error does not fail the check': (RUNNER, '    return 1 if missed or errors else 0\n', '    return 1 if missed else 0\n'),
    'runner: an error shown without its cause': (RUNNER, 'f"failure: {_telling_line(run)}")\n', 'f"failure")\n'),
    "runner: the cause from pytest's first E line": (RUNNER, '    return (exception or error or lines or ["(no output)"])[-1]\n', '    return (exception or error or lines or ["(no output)"])[0]\n'),
    'runner: no time limit given': (RUNNER, '                                  TIME_LIMIT, cwd=ROOT, env=env)\n', '                                  None, cwd=ROOT, env=env)\n'),
    'runner: a time-out counted as missed': (RUNNER, '                timed_out.append(name)\n', '                missed.append(name)\n'),
    'runner: a time-out printed as a plain catch': (RUNNER, '                print(f"TIMEOUT {name}: pytest ran past the {TIME_LIMIT:g} s limit and was killed; counted as caught")\n', '                print(f"CAUGHT {name}")\n'),
    'runner: only pytest killed, not what it started': (RUNNER, '        os.killpg(pid, signal.SIGKILL)\n', '        os.kill(pid, signal.SIGKILL)\n'),
    "runner: pytest run in the check's own session": (RUNNER, 'start_new_session=True,\n', 'start_new_session=False,\n'),
    'runner: bytecode written': (RUNNER, '    env = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}  # see the docstring: a cached .pyc could run the last break\n', '    env = dict(os.environ)\n'),
    'runner: an interrupt leaves the run going': (RUNNER, '        except BaseException:\n', '        except Exception:\n'),
    'runner: a run that ended in time but left a child counted as a time-out': (RUNNER, '            code = process.poll()\n', '            code = None\n'),
    'runner: a group with nothing left to kill crashes the check': (RUNNER, '    except (ProcessLookupError, PermissionError):\n', '    except ChildProcessError:\n'),
    'runner: pipes read only after the run ends': (RUNNER, '            stdout, stderr = process.communicate(timeout=limit)\n', '            process.wait(timeout=limit)\n            stdout, stderr = process.stdout.read(), process.stderr.read()\n'),
    'runner: cached bytecode kept': (RUNNER, '        cached.unlink()\n', '        pass\n'),
    'runner: the last output read with no limit': (RUNNER, '                stdout, stderr = process.communicate(timeout=drain)  # the rest of its output, its group killed\n', '                stdout, stderr = process.communicate()\n'),
    'runner: a process that left the session holding the pipes crashes the check': (RUNNER, '            except subprocess.TimeoutExpired as late:  # a process that left the session holds the pipes: stop reading\n', '            except ZeroDivisionError as late:\n'),
    # the two helpers that run the tests and this check in parts at once: what fails, what is run again, what is left behind
    "suite: a failed file passes": (SUITE_IN_PARTS, "self.code in (ExitCode.OK, ExitCode.NO_TESTS_COLLECTED) and ran", "ran"),
    "suite: a file that ran nothing passes": (SUITE_IN_PARTS, "ExitCode.NO_TESTS_COLLECTED) and ran", "ExitCode.NO_TESTS_COLLECTED)"),
    "mutations: unbroken tests not run first": (MUTATIONS_IN_PARTS, "repeat(unbroken), groups)", "repeat(unbroken), [])"),
    "mutations: a timed-out entry not run again": (MUTATIONS_IN_PARTS, 'lines[entry].startswith("TIMEOUT ") and entry in beside]', "False]"),
    "mutations: a lost verdict ignored": (MUTATIONS_IN_PARTS, 'if line != f"CAUGHT {entry}"]', 'if line != f"CAUGHT {entry}" and not line.startswith("LOST ")]'),
    "mutations: copies left behind": (MUTATIONS_IN_PARTS, 'git("worktree", "remove", "--force", str(copy))', "pass"),
    "mutations: uncommitted changes left out": (MUTATIONS_IN_PARTS, 'filter(None, (changed + new).split("\\0"))', "()"),
    "mutations: an argument that matches nothing passed over": (MUTATIONS_IN_PARTS, "    if unknown:\n", "    if False:\n"),
    "mutations: changes written through a link": (MUTATIONS_IN_PARTS, "        path.unlink(missing_ok=True)  # and not written over: the commit may hold a link here\n        if file:\n", "        if not file:\n            path.unlink(missing_ok=True)\n        else:\n"),
    # the nightly build's S3 calls: write-once and conditional uploads, every page listed, checksums asked for
    "nightly: write-once condition dropped": (NIGHTLY_BUCKET, 'IfNoneMatch="*",', ""),
    "nightly: pointer condition dropped": (NIGHTLY_BUCKET, "IfMatch=etag,", ""),
    "nightly: a 409 not a failed condition": (NIGHTLY_BUCKET, 'CONDITION_CODES = ("PreconditionFailed", "ConditionalRequestConflict")', 'CONDITION_CODES = ("PreconditionFailed",)'),
    "nightly: listing stops after the first page": (NIGHTLY_BUCKET, '            if not page.get("IsTruncated"):\n', "            if True:\n"),
    "nightly: checksum not asked for by name": (NIGHTLY_BUCKET, 'reply = self.client.get_object(Bucket=self.name, Key=key, ChecksumMode="ENABLED")', "reply = self.client.get_object(Bucket=self.name, Key=key)"),
    "nightly: a missing pointer raises": (NIGHTLY_BUCKET, 'MISSING_CODES = ("NoSuchKey", "404")', "MISSING_CODES = ()"),
    "nightly: memory bucket replaces an existing key": (NIGHTLY_BUCKET, "        if key in self.objects:\n", "        if False:\n"),
    # the archive: receipts listed before boards, a digest of every key and size, a copy that is the listing or fails,
    # downloads at once, and a listing smaller than the last build's stops the night
    "nightly: boards listed before receipts": (NIGHTLY_ARCHIVE, "    receipts = Listing(RECEIPTS, tuple(archive.list(RECEIPTS)))\n    raw = Listing(RAW, tuple(archive.list(RAW)))\n", "    raw = Listing(RAW, tuple(archive.list(RAW)))\n    receipts = Listing(RECEIPTS, tuple(archive.list(RECEIPTS)))\n"),
    "nightly: listing digest ignores sizes": (NIGHTLY_ARCHIVE, 'digest.update(f"{key}\\t{size}\\n".encode("utf-8"))', 'digest.update(f"{key}\\n".encode("utf-8"))'),
    "nightly: copied size not checked": (NIGHTLY_ARCHIVE, "    if copied != item.size:\n", "    if False:\n"),
    "nightly: a failed download ignored": (NIGHTLY_ARCHIVE, "            done.result()  # raises the download's own error\n", "            pass\n"),
    "nightly: a key outside the work folder copied": (NIGHTLY_ARCHIVE, "    if root not in path.parents:\n", "    if False:\n"),
    "nightly: a folder object copied": (NIGHTLY_ARCHIVE, '    if key.endswith("/"):\n', "    if False:\n"),
    "nightly: one download at a time": (NIGHTLY_ARCHIVE, "ThreadPoolExecutor(max_workers=workers)", "ThreadPoolExecutor(max_workers=1)"),
    "nightly: fewer objects accepted": (NIGHTLY_ARCHIVE, '        if listing.objects < before["objects"]:\n', "        if False:\n"),
    "nightly: an older newest key accepted": (NIGHTLY_ARCHIVE, '        if newest is not None and (listing.newest_key or "") < newest:\n', "        if False:\n"),
    # the nightly build's measurements: the staging time off the newest marker, the sampled peak, peak memory's unit
    "nightly: the oldest marker taken": (NIGHTLY_MEASURE, "    newest = max((marker", "    newest = min((marker"),
    "nightly: any newest file taken, not only markers": (NIGHTLY_MEASURE, "stage_dir.rglob(MARKER)", 'stage_dir.rglob("*")'),
    "nightly: a marker older than the start counted": (NIGHTLY_MEASURE, "    return max(newest - started, 0.0)\n", "    return newest - started\n"),
    "nightly: sampler keeps the last reading": (NIGHTLY_MEASURE, "        self.peak = max(self.peak, value)\n", "        self.peak = value\n"),
    "nightly: the sampler not read as its block ends": (NIGHTLY_MEASURE, "        self._thread.join()\n        self._keep(self.read())\n", "        self._thread.join()\n"),
    "nightly: peak memory in the wrong unit": (NIGHTLY_MEASURE, 'sys.platform == "darwin"', 'sys.platform != "darwin"'),
    # the output: tables hashed and uploaded before the manifest, a pointer that only moves forward and reads again
    # when refused, at most three times, and a clean-up that keeps the pointer's build and anything 30 days old or less
    "nightly: pointer comparison turned round": (NIGHTLY_OUTPUT, "        if newest < newest_receipt(pointer):\n", "        if newest > newest_receipt(pointer):\n"),
    "nightly: pointer tried four times": (NIGHTLY_OUTPUT, "POINTER_TRIES = 3\n", "POINTER_TRIES = 4\n"),
    "nightly: a refused pointer write not read again": (NIGHTLY_OUTPUT, "        except ConditionFailed:  # changed since it was read (412), or another write raced this one (409)\n            continue\n", "        except ConditionFailed:  # changed since it was read (412), or another write raced this one (409)\n            raise\n"),
    "nightly: a lost first write not read again": (NIGHTLY_OUTPUT, "            except ConditionFailed:  # another run wrote the first pointer meanwhile: read it and decide again\n                continue\n", "            except ConditionFailed:  # another run wrote the first pointer meanwhile: read it and decide again\n                raise\n"),
    "nightly: the pointer's build deleted": (NIGHTLY_OUTPUT, "        if build != keep and started is not None and started < cutoff:\n", "        if started is not None and started < cutoff:\n"),
    "nightly: a 30-day build deleted": (NIGHTLY_OUTPUT, "        if build != keep and started is not None and started < cutoff:\n", "        if build != keep and started is not None and started <= cutoff:\n"),
    "nightly: table hash of the wrong file": (NIGHTLY_OUTPUT, '        path = out_dir / f"{table}.parquet"\n', '        path = out_dir / f"{TABLES[0]}.parquet"\n'),
    "nightly: manifest before the tables": (NIGHTLY_OUTPUT, '    for table in TABLES:\n        models.put_new(_table_key(build_id, table), (out_dir / f"{table}.parquet").read_bytes())\n    models.put_new(f"{MODELS}{build_id}/{MANIFEST}", manifest)\n', '    models.put_new(f"{MODELS}{build_id}/{MANIFEST}", manifest)\n    for table in TABLES:\n        models.put_new(_table_key(build_id, table), (out_dir / f"{table}.parquet").read_bytes())\n'),
    "nightly: a table not uploaded": (NIGHTLY_OUTPUT, "    for table in TABLES:\n        models.put_new(", "    for table in TABLES[1:]:\n        models.put_new("),
    "nightly: the pointer's build id not checked": (NIGHTLY_OUTPUT, '            return "kept", pointer_build_id(pointer)\n', '            return "kept", pointer["build_id"]\n'),
    "nightly: function fingerprint ignores file content": (NIGHTLY_OUTPUT, 'h.update(path.name.encode() + b"\\0" + hashlib.sha256(path.read_bytes()).digest())', 'h.update(path.name.encode() + b"\\0")'),
    # the night: an emptied work folder, the build given the copy's folders and the limits, tables before the pointer,
    # a failure that stops everything after it, the shrink and extension checks, the pings, the drill first
    "nightly: work folder not emptied first": (NIGHTLY_HANDLER, "    if work.exists():\n        shutil.rmtree(work)\n    work.mkdir(parents=True)\n", "    work.mkdir(parents=True, exist_ok=True)\n"),
    "nightly: tables uploaded from the wrong folder": (NIGHTLY_HANDLER, "upload_build(models, build_name, out, body)", "upload_build(models, build_name, stage, body)"),
    "nightly: memory limit not passed": (NIGHTLY_HANDLER, "memory_limit=MEMORY_LIMIT, ", ""),
    "nightly: temp folder not passed": (NIGHTLY_HANDLER, 'temp_dir=work / "temp", ', ""),
    "nightly: pointer moved before the tables": (NIGHTLY_HANDLER, '    with _timed(seconds, "upload"):\n        upload_build(models, build_name, out, body)\n    with _timed(seconds, "pointer"):\n        moved, pointer_build = move_pointer(models, body, receipts.newest_key or "")\n', '    with _timed(seconds, "pointer"):\n        moved, pointer_build = move_pointer(models, body, receipts.newest_key or "")\n    with _timed(seconds, "upload"):\n        upload_build(models, build_name, out, body)\n'),
    "nightly: a failed upload ignored": (NIGHTLY_HANDLER, "        upload_build(models, build_name, out, body)\n", "        try:\n            upload_build(models, build_name, out, body)\n        except Exception:\n            pass\n"),
    "nightly: clean-up before the build": (NIGHTLY_HANDLER, "        build_started = time.time()", '        clean_up(models, started, keep=previous["build_id"] if previous else "")\n        build_started = time.time()'),
    "nightly: shrink check skipped": (NIGHTLY_HANDLER, "        check_not_shrunk(previous, receipts, raw)\n", ""),
    "nightly: extensions not checked before": (NIGHTLY_HANDLER, '    _no_extensions(extensions, "before the build")\n', ""),
    "nightly: extensions not checked after": (NIGHTLY_HANDLER, '    _no_extensions(extensions, "after the build")\n', ""),
    "nightly: no start ping": (NIGHTLY_HANDLER, '    pinger(f"{url}/start" if url else "", "")\n', ""),
    "nightly: no reason in the fail ping": (NIGHTLY_HANDLER, 'pinger(f"{url}/fail" if url else "", f"{type(err).__name__}: {err}")', 'pinger(f"{url}/fail" if url else "", "")'),
    "nightly: summary not sent": (NIGHTLY_HANDLER, "        pinger(url, line)\n", ""),
    "nightly: drill after the listing": (NIGHTLY_HANDLER, "        raise DrillError(", "        list_archive(archive)\n        raise DrillError("),
    "nightly: ping error raised": (NIGHTLY_HANDLER, "    except Exception as err:  # noqa: BLE001 - monitoring must not fail the build\n", "    except ValueError as err:  # noqa: BLE001 - monitoring must not fail the build\n"),
    "nightly: imports collector": (NIGHTLY_HANDLER, "from __future__ import annotations\n", "from __future__ import annotations\nimport collector.core\n"),
    # the nightly build as a program of its own: the limit and its reason, ECS's address, the log, the exit code
    "task: the reason left out of the failure": (NIGHTLY_TASK, '            message = f"{self.stop.reason}: {message}"\n', "            pass\n"),
    "task: Stopped not an Exception": (NIGHTLY_TASK, "class Stopped(Exception):", "class Stopped(BaseException):"),
    "task: SIGTERM not answered": (NIGHTLY_TASK, "self._answer) for number in self._reasons}", "self._answer) for number in (signal.SIGALRM,)}"),
    "task: no limit set": (NIGHTLY_TASK, "        signal.setitimer(signal.ITIMER_REAL, self.limit)\n", ""),
    "task: a second stop raises too": (NIGHTLY_TASK, "        if self.reason is not None:\n            return\n", ""),
    "task: a stop raises after the end": (NIGHTLY_TASK, "        self.stop.armed = False\n", ""),
    "task: a stop during the start ping forgotten": (NIGHTLY_TASK, "            if self.stop.reason is not None:\n                raise Stopped(self.stop.reason)\n", ""),
    "task: a reason given to an ordinary failure": (NIGHTLY_TASK, "self.stop.reason is not None and self.stop.reason not in message", "str(self.stop.reason) not in message"),
    "task: the metadata's error stops the night": (NIGHTLY_TASK, "    except Exception as err:  # noqa: BLE001 - the address, the network or the reply\n", "    except KeyError as err:  # noqa: BLE001 - the address, the network or the reply\n"),
    "task: the metadata's path left out": (NIGHTLY_TASK, 'fetch(f"{address}/task", METADATA_SECONDS)', "fetch(address, METADATA_SECONDS)"),
    "task: the id is the cluster's": (NIGHTLY_TASK, '.rsplit("/", 1)[-1]', '.split("/")[1]'),
    "task: any end of the address taken for an id": (NIGHTLY_TASK, 'if not re.fullmatch("[0-9a-fA-F]+", last):', "if False:"),
    "task: a limit of 0 accepted": (NIGHTLY_TASK, "int(text) < 1", "int(text) < 0"),
    "task: the limit not read from the environment": (NIGHTLY_TASK, '    text = env.get("LIMIT_SECONDS")\n', "    text = None\n"),
    "task: the hard stop at the limit itself": (NIGHTLY_TASK, "self.limit + self.hard_after", "self.limit"),
    "task: the hard stop does not end the program": (NIGHTLY_TASK, "exit=True", "exit=False"),
    "task: the hard stop left armed": (NIGHTLY_TASK, "        faulthandler.cancel_dump_traceback_later()\n", ""),
    "task: the signals not put back": (NIGHTLY_TASK, "        for number, before in self._before.items():\n            signal.signal(number, before)\n", ""),
    "task: exit 0 after a failure": (NIGHTLY_TASK, "        return 1\n", "        return 0\n"),
    "task: --drill builds": (NIGHTLY_TASK, 'mode="drill" if args.drill else "build"', 'mode="build"'),
    "task: the log not on standard output": (NIGHTLY_TASK, "logging.StreamHandler(sys.stdout)", "logging.StreamHandler()"),
    "task: no traceback": (NIGHTLY_TASK, 'log.exception("the night failed")', 'log.error("the night failed")'),
    "task: seconds left never fall": (NIGHTLY_TASK, "limit - (time.monotonic() - began)", "limit"),
    "task: the two buckets swapped": (NIGHTLY_TASK, "    return S3Bucket(client, cfg.archive_bucket), S3Bucket(client, cfg.model_bucket)\n", "    return S3Bucket(client, cfg.model_bucket), S3Bucket(client, cfg.archive_bucket)\n"),
    "task: S3 calls retried in standard mode": (NIGHTLY_TASK, '"mode": "legacy"', '"mode": "standard"'),
    "task: main sets no limit": (NIGHTLY_TASK, "with Stop(limit) as stop:", "with Stop(LIMIT_SECONDS) as stop:"),
    "task: main pings without the reason": (NIGHTLY_TASK, "pinger=Reporter(stop)", "pinger=handler.ping"),
    "task: a reason given to a success": (NIGHTLY_TASK, 'url.endswith("/fail") and ', ""),
    "task: the stop begins after the S3 client": (NIGHTLY_TASK, '        with Stop(limit) as stop:  # from here on, so that a stop during the lines before run() is not lost\n            task_id, memory_mb = this_task(env, fetch)\n            log.info("task %s, %d MB, limit %d s", task_id, memory_mb, limit)\n            cfg = Config.from_env(env)\n            archive, models = buckets(cfg)\n', '        task_id, memory_mb = this_task(env, fetch)\n        log.info("task %s, %d MB, limit %d s", task_id, memory_mb, limit)\n        cfg = Config.from_env(env)\n        archive, models = buckets(cfg)\n        with Stop(limit) as stop:\n'),
    # the nightly build's stack: sizes, no retries, the schedule, a private bucket, a read-only hold on the archive
    "model stack: function retries": (MODEL_STACK, "      EventInvokeConfig:\n        MaximumRetryAttempts: 0\n", "      EventInvokeConfig:\n        MaximumRetryAttempts: 2\n"),
    "model stack: schedule retries": (MODEL_STACK, "            RetryPolicy:\n              MaximumRetryAttempts: 0\n", "            RetryPolicy:\n              MaximumRetryAttempts: 2\n"),
    "model stack: late events kept 6 hours": (MODEL_STACK, "MaximumEventAgeInSeconds: 60\n", "MaximumEventAgeInSeconds: 21600\n"),
    "model stack: runs at 01:30": (MODEL_STACK, "ScheduleExpression: cron(40 1 * * ? *)", "ScheduleExpression: cron(30 1 * * ? *)"),
    "model stack: schedule on by default": (MODEL_STACK, "    Default: DISABLED\n", "    Default: ENABLED\n"),
    "model stack: memory 2048": (MODEL_STACK, "      MemorySize: 3008\n", "      MemorySize: 2048\n"),
    "model stack: disk 512": (MODEL_STACK, "      EphemeralStorage:\n        Size: 10240\n", "      EphemeralStorage:\n        Size: 512\n"),
    "model stack: timeout 600": (MODEL_STACK, "      Timeout: 900\n", "      Timeout: 600\n"),
    "model stack: x86_64": (MODEL_STACK, "      Architectures:\n        - arm64\n", "      Architectures:\n        - x86_64\n"),
    "model stack: runtime updated automatically": (MODEL_STACK, "UpdateRuntimeOn: FunctionUpdate", "UpdateRuntimeOn: Auto"),
    "model stack: ping address shown": (MODEL_STACK, "    NoEcho: true\n", ""),
    "model stack: more than one build at a time": (MODEL_STACK, "      ReservedConcurrentExecutions: 1\n", "      ReservedConcurrentExecutions: 2\n"),
    "model stack: bucket public": (MODEL_STACK, "        BlockPublicPolicy: true\n", "        BlockPublicPolicy: false\n"),
    "model stack: bucket unencrypted": (MODEL_STACK, "      BucketEncryption:\n        ServerSideEncryptionConfiguration:\n          - ServerSideEncryptionByDefault:\n              SSEAlgorithm: AES256\n", ""),
    "model stack: bucket versioned": (MODEL_STACK, "      BucketEncryption:\n", "      VersioningConfiguration:\n        Status: Enabled\n      BucketEncryption:\n"),
    "model stack: lifecycle rule removed": (MODEL_STACK, "      LifecycleConfiguration:\n        Rules:\n          - Id: end-unfinished-uploads\n            Status: Enabled\n            AbortIncompleteMultipartUpload:\n              DaysAfterInitiation: 1\n", ""),
    "model stack: a write on the archive": (MODEL_STACK, "            - Sid: ReadTheArchive\n              Effect: Allow\n              Action: s3:GetObject\n", "            - Sid: ReadTheArchive\n              Effect: Allow\n              Action:\n                - s3:GetObject\n                - s3:PutObject\n"),
    "model stack: archive reads widened past raw/ and receipts/": (MODEL_STACK, '${ArchiveBucketName}/raw/*"', '${ArchiveBucketName}/*"'),
    "model stack: archive listing not held to its prefixes": (MODEL_STACK, "              Condition:\n                StringLike:\n                  s3:prefix:\n                    - raw/*\n                    - receipts/*\n", ""),
    "model stack: delete on the pointer": (MODEL_STACK, '              Action: s3:DeleteObject\n              Resource: !Sub "${ModelBucket.Arn}/models/*"\n', '              Action: s3:DeleteObject\n              Resource:\n                - !Sub "${ModelBucket.Arn}/models/*"\n                - !Sub "${ModelBucket.Arn}/latest.json"\n'),
    "model stack: logs outside their group": (MODEL_STACK, "      LoggingConfig:\n        LogGroup: !Ref ModelLogs\n", ""),
    "model stack: layer on another DuckDB": (MODEL_LAYER, "duckdb==1.5.6", "duckdb==1.5.5"),
    "model stack: samconfig aimed at the collector": (MODEL_SAMCONFIG, 'stack_name = "flights-archive-model"', 'stack_name = "flights-archive"'),
    "model stack: duckdb in the collector's requirements": (COLLECTOR_REQUIREMENTS, "boto3==1.43.119\n", "boto3==1.43.119\nduckdb==1.5.6\n"),
    # the deploy script: identity first, the model's stack and its own build folder named, the address kept off screen
    "deploy: identity not checked": (DEPLOY_NIGHTLY, 'if [ "$who" != "$EXPECTED" ]; then', "if false; then"),
    "deploy: stack not named": (DEPLOY_NIGHTLY, 'template.yaml --stack-name "$STACK"', "template.yaml"),
    "deploy: build folder not named": (DEPLOY_NIGHTLY, " --build-dir .aws-sam/build", ""),
    "deploy: run where it was started": (DEPLOY_NIGHTLY, 'cd "$FOLDER"\n', ""),
    "deploy: any argument accepted": (DEPLOY_NIGHTLY, '  *) echo "give the schedule\'s state, DISABLED or ENABLED, and nothing else; nothing deployed" >&2; exit 1 ;;', "  *) state=${1:-DISABLED} ;;"),
    "deploy: no argument taken as DISABLED": (DEPLOY_NIGHTLY, "  1:DISABLED | 1:ENABLED) state=$1 ;;", "  0: | 1:DISABLED | 1:ENABLED) state=${1:-DISABLED} ;;"),
    "deploy: changes no commit holds accepted": (DEPLOY_NIGHTLY, 'if [ -n "$changes" ]; then', "if false; then"),
    "deploy: a tree git cannot read accepted": (DEPLOY_NIGHTLY, 'if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal); then', 'if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal 2>/dev/null || true); then'),
    "deploy: ignored files counted as changes": (DEPLOY_NIGHTLY, "--untracked-files=normal); then", "--untracked-files=normal --ignored); then"),
    "deploy: git's setting for new files followed": (DEPLOY_NIGHTLY, " status --porcelain --untracked-files=normal)", " status --porcelain)"),
    "deploy: the tree checked only after the identity check": (DEPLOY_NIGHTLY, "\nclean_tree\nwho=$(", "\nwho=$("),
    "deploy: the tree not checked again before the build": (DEPLOY_NIGHTLY, "clean_tree  # again: the tree may have changed while the prompt waited\n", ""),
    "deploy: the starting folder's tree checked": (DEPLOY_NIGHTLY, 'git -C "$ROOT" status', "git status"),
    "deploy: the stack name check removed": (DEPLOY_NIGHTLY, 'if ! grep -qsxF "stack_name = \\"$STACK\\"" "$FOLDER/samconfig.toml"; then', "if false; then"),
    "deploy: any address accepted": (DEPLOY_NIGHTLY, "  https://hc-ping.com/?*) ;;", "  *) ;;"),
    "deploy: a bare address accepted": (DEPLOY_NIGHTLY, "  https://hc-ping.com/?*) ;;", "  https://hc-ping.com/*) ;;"),
    "deploy: the address printed": (DEPLOY_NIGHTLY, "  https://hc-ping.com/?*) ;;", '  https://hc-ping.com/?*) echo "ping address: $url" ;;'),
    "deploy: the address echoed at a terminal": (DEPLOY_NIGHTLY, "  stty -echo\n", ""),
    "deploy: echo left off after an interrupt": (DEPLOY_NIGHTLY, "  trap 'stty echo' EXIT\n", ""),
    "deploy: echo off through sam deploy's confirmation": (DEPLOY_NIGHTLY, "  stty echo\n", ""),
    "deploy: the end of input taken as Enter for the address": (DEPLOY_NIGHTLY, "read -r url || url=${url:-none}", "read -r url || true"),
    "deploy: the address's last line without a newline refused": (DEPLOY_NIGHTLY, "url=${url:-none}", "url=none"),
    "deploy: Enter for the address accepted with nothing to keep": (DEPLOY_NIGHTLY, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', 'if [ -z "$url" ]; then'),
    "deploy: the address typed over a kept one not checked": (DEPLOY_NIGHTLY, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', 'if [ -n "$keep_url" ]; then'),
    "deploy: Enter for the address refused": (DEPLOY_NIGHTLY, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', "if false; then"),
    "deploy: the address kept passed empty": (DEPLOY_NIGHTLY, 'if [ -n "$url" ]; then set --', "if true; then set --"),
    "deploy: Enter offered for the address on another key": (DEPLOY_NIGHTLY, "if has_parameter HealthcheckUrl; then", "if has_parameter ArchiveBucketName; then"),
    "deploy: a failed question about the address ends the script": (DEPLOY_NIGHTLY, "if has_parameter HealthcheckUrl; then keep_url=' (Enter keeps the current one)'; fi\n", "has_parameter HealthcheckUrl\nkeep_url=' (Enter keeps the current one)'\n"),
    "deploy: Enter always offered for the address": (DEPLOY_NIGHTLY, "%s: ' \"$keep_url\"", "%s: ' ' (Enter keeps the current one)'"),
    "deploy: the address kept without a word": (DEPLOY_NIGHTLY, '  echo "keeping the current ping address" >&2\n', "  :\n"),
    "deploy: a call that failed taken as one to keep": (DEPLOY_NIGHTLY, '2>/dev/null) && [ "$key" = "$1" ]', '2>/dev/null); [ "$key" = "$1" ]'),
    "deploy: a stack without the parameter taken as one to keep": (DEPLOY_NIGHTLY, ' && [ "$key" = "$1" ]', ""),
    "deploy: a stack with no parameters at all taken as one to keep": (DEPLOY_NIGHTLY, '[ "$key" = "$1" ]', '[ -n "$key" ]'),
    "deploy: no reason given for Enter refused at the ping address": (DEPLOY_NIGHTLY, '    "") echo "no ping address typed', '    "-") echo "no ping address typed'),
    "deploy: aws's error for a missing stack shown": (DEPLOY_NIGHTLY, " 2>/dev/null)", ")"),
    "deploy: the value asked for, not the key": (DEPLOY_NIGHTLY, "'$1'].ParameterKey\"", "'$1'].ParameterValue\""),
    # the comparison script: hashes, digests and fingerprint checked; dot-files and later boards left out; four checks
    "nightly check: input digest not compared": (NIGHTLY_CHECK, '        if digest != read["listing_sha256"]:\n', "        if False:\n"),
    "nightly check: boards after the newest key kept": (NIGHTLY_CHECK, "        if key <= newest:\n", "        if True:\n"),
    "nightly check: dot-files counted": (NIGHTLY_CHECK, '        if not path.is_file() or any(part.startswith(".") for part in relative.parts):\n', "        if not path.is_file():\n"),
    "nightly check: table hash not checked": (NIGHTLY_CHECK, '        if size != entry["bytes"] or sha != entry["sha256"]:\n', '        if size != entry["bytes"]:\n'),
    "nightly check: fingerprint not compared": (NIGHTLY_CHECK, "    if found != built:\n", "    if False:\n"),
    "nightly check: rows not compared": (NIGHTLY_CHECK, "    lines = (compare_tables(lambda_model, mac_model, names=NAMES) + compare_load(lambda_model, mac_model)\n", "    lines = (compare_load(lambda_model, mac_model)\n"),
    "nightly check: load() not compared": (NIGHTLY_CHECK, "    lines = (compare_tables(lambda_model, mac_model, names=NAMES) + compare_load(lambda_model, mac_model)\n", "    lines = (compare_tables(lambda_model, mac_model, names=NAMES)\n"),
    "nightly check: progress not compared": (NIGHTLY_CHECK, "             + progress)\n", "             + [])\n"),
    "nightly check: exit 0 on a difference": (NIGHTLY_CHECK, "    return 1 if lines else 0\n", "    return 0\n"),
    "nightly check: a work folder inside the archive accepted": (NIGHTLY_CHECK, "        if work.resolve().is_relative_to(archive):\n", "        if False:\n"),
    "nightly check: identity not checked": (NIGHTLY_CHECK, "    if arn != IDENTITY:\n", "    if False:\n"),
    "nightly check: the Lambda's Python and processor read from this machine": (NIGHTLY_CHECK, """    print(f"lambda: Python {ran['python']}, {ran['machine']}; \"""", """    print(f"lambda: Python {platform.python_version()}, {platform.machine()}; \""""),
    "nightly check: this machine's Python and processor read from the manifest": (NIGHTLY_CHECK, """          f"mac: Python {platform.python_version()}, {platform.machine()}")""", """          f"mac: Python {ran['python']}, {ran['machine']}")"""),
    # one run of the container task by hand
    "run task: identity not checked": (RUN_TASK, '[ "$who" = "$EXPECTED" ] ||', "true ||"),
    "run task: failures not read": (RUN_TASK, '[ "$task" != None ] ||', "true ||"),
    "run task: --drill builds": (RUN_TASK, '"command":["--drill"]', '"command":[]'),
    "run task: the limit not passed": (RUN_TASK, """[{"name":"LIMIT_SECONDS","value":"'"$2"'"}]""", "[]"),
    "run task: a limit of 0 accepted": (RUN_TASK, '"" | 0* | *[!0123456789]*)', '"" | *[!0123456789]*)'),
    "run task: any argument accepted": (RUN_TASK, '  *) stop "$usage" ;;\n', "  *) ;;\n"),
    "run task: no public address": (RUN_TASK, "assignPublicIp=ENABLED", "assignPublicIp=DISABLED"),
    "run task: why it stopped not shown": (RUN_TASK, "['task says',stoppedReason],", ""),
    "run task: running not said": (RUN_TASK, '  echo "the task is running"\n', "  :\n"),
    "run task: the bucket not named": (RUN_TASK, 'echo "the bucket this run writes to: $bucket"\n', ""),
    "run task: a container that never ran taken for a run": (RUN_TASK, '  *"started at${TAB}None"*"exit code${TAB}None"*)\n', "  -)\n"),
    "run task: a failed read taken for no stack": (RUN_TASK, '    *"Stack with id $STACK does not exist"*)', "    *)"),
    "run task: a task AWS does not show yet not asked for again": (RUN_TASK, "if wait_until tasks-running || wait_until tasks-running; then", "if wait_until tasks-running; then"),
    "run task: the end waited for once only": (RUN_TASK, "wait_until tasks-stopped || wait_until tasks-stopped ||", "wait_until tasks-stopped ||"),
    "run task: Ctrl-C during the start ends in silence": (RUN_TASK, "trap 'stop \"Ctrl-C during the start: a task may have been started; the ECS console shows it\"' INT\n", ""),
    "run task: Ctrl-C after the start leaves it open whether a task was started": (RUN_TASK, "trap 'stop \"the task was started; Ctrl-C does not stop it\"' INT\n", ""),
    "run task: another container's end shown": (RUN_TASK, "containers[?name=='nightly']", "containers[]"),
    # the nightly build's image: its recipe, its pins, what Docker sees, CI's job, Dependabot; and the check of a built one
    "image: no digest": (IMAGE_RECIPE, "-trixie@sha256:", "-trixie AS base-"),
    "image: Python 3.14": (IMAGE_RECIPE, "python:3.13.", "python:3.14."),
    "image: runs as root": (IMAGE_RECIPE, "USER nightly\n", ""),
    "image: a shell in front of the program": (IMAGE_RECIPE, 'ENTRYPOINT ["python", "-m", "nightly.task"]', "ENTRYPOINT python -m nightly.task"),
    "image: the whole of src/ goes in": (IMAGE_RECIPE, "COPY src/model /app/model\nCOPY src/nightly /app/nightly\n", "COPY src /app\n"),
    "image: a line BuildKit alone reads": (IMAGE_RECIPE, "RUN pip install", "RUN --mount=type=cache,target=/root/.cache pip install"),
    "image: another DuckDB": (IMAGE_PINS, "duckdb==1.5.6", "duckdb==1.5.5"),
    "image: another boto3": (IMAGE_PINS, "boto3==1.43.119", "boto3==1.43.118"),
    "image: the whole checkout sent to Docker": (IMAGE_CONTEXT, "\n*\n", "\n"),
    "image: compiled files let in": (IMAGE_CONTEXT, "**/__pycache__\n**/*.pyc\n", ""),
    "image: the build imports what it does not hold": (IMAGE_IMPORTS, "from model.stage import MARKER\n", "from model.stage import MARKER\nimport timeline.words\n"),
    "image: CI's job not on arm64": (IMAGE_CI, "    runs-on: ubuntu-24.04-arm\n", "    runs-on: ubuntu-24.04\n"),
    "image: CI does not check the image": (IMAGE_CI, "      - run: sh scripts/image_check.sh flights-archive-model-task\n", ""),
    "image: Dependabot moves to 3.14": (IMAGE_BUMPS, '"version-update:semver-minor", ', ""),
    "image: Dependabot every day": (IMAGE_BUMPS, "interval: monthly", "interval: daily"),
    "image check: any exit of the drill accepted": (IMAGE_CHECK, '[ "$code" -eq 1 ] ||', "true ||"),
    "image check: the drill's line not needed": (IMAGE_CHECK, '  *"$LINE"*) ;;\n', "  *) ;;\n"),
    "image check: root accepted": (IMAGE_CHECK, '[ "$user" -gt 0 ] 2>/dev/null ||', "true ||"),
    "image check: files not compared": (IMAGE_CHECK, '[ -z "$extra$missing" ] ||', "true ||"),
    "image check: any processor accepted": (IMAGE_CHECK, '[ "$machine" = arm64 ] ||', "true ||"),
    "task base: tags can be moved": (TASK_BASE, "ImageTagMutability: IMMUTABLE", "ImageTagMutability: MUTABLE"),
    "task base: one image kept": (TASK_BASE, '"countType": "imageCountMoreThan", "countNumber": 5}', '"countType": "imageCountMoreThan", "countNumber": 1}'),
    "task base: the tagged rule without its pattern": (TASK_BASE, '"tagStatus": "tagged", "tagPatternList": ["*"],', '"tagStatus": "tagged",'),
    "task base: parts of images never expire": (TASK_BASE, '            {"rulePriority": 1, "description": "parts without a tag go after a day",\n             "selection": {"tagStatus": "untagged",\n                           "countType": "sinceImagePushed", "countUnit": "days", "countNumber": 1},\n             "action": {"type": "expire"}},\n', ""),
    "task base: the trial bucket public": (TASK_BASE, "        BlockPublicPolicy: true\n", "        BlockPublicPolicy: false\n"),
    "task base: the trial bucket keeps everything": (TASK_BASE, "            ExpirationInDays: 7\n", ""),
    "task stack: memory 8192": (TASK_STACK, 'Memory: "4096"', 'Memory: "8192"'),
    "task stack: x86": (TASK_STACK, "CpuArchitecture: ARM64", "CpuArchitecture: X86_64"),
    "task stack: 30 seconds after SIGTERM": (TASK_STACK, "StopTimeout: 120\n", "StopTimeout: 30\n"),
    "task stack: a write on the archive": (TASK_STACK, "              - Sid: ReadTheArchive\n                Effect: Allow\n                Action: s3:GetObject\n", "              - Sid: ReadTheArchive\n                Effect: Allow\n                Action:\n                  - s3:GetObject\n                  - s3:PutObject\n"),
    "task stack: delete on the pointer": (TASK_STACK, '                Action: s3:DeleteObject\n                Resource: !Sub "arn:aws:s3:::${ModelBucketName}/models/*"\n', '                Action: s3:DeleteObject\n                Resource:\n                  - !Sub "arn:aws:s3:::${ModelBucketName}/models/*"\n                  - !Sub "arn:aws:s3:::${ModelBucketName}/latest.json"\n'),
    "task stack: every image store readable": (TASK_STACK, ":repository/flights-archive-model-task", ":repository/*"),
    "task stack: every parameter readable": (TASK_STACK, 'Action: ssm:GetParameters\n                Resource: !Sub "arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:parameter/flights-archive-model-task/healthcheck-url"', 'Action: ssm:GetParameters\n                Resource: !Sub "arn:aws:ssm:${AWS::Region}:${AWS::AccountId}:parameter/*"'),
    "task stack: any task may be started": (TASK_STACK, ":task-definition/${AWS::StackName}:*", ":task-definition/*"),
    "task stack: any role may be handed on": (TASK_STACK, "                Resource:\n                  - !GetAtt TaskRole.Arn\n                  - !GetAtt ExecutionRole.Arn\n", '                Resource: "*"\n'),
    "task stack: runs at 01:30": (TASK_STACK, "ScheduleExpression: cron(40 1 * * ? *)", "ScheduleExpression: cron(30 1 * * ? *)"),
    "task stack: no retry of the start": (TASK_STACK, "MaximumRetryAttempts: 2\n", "MaximumRetryAttempts: 0\n"),
    "task stack: schedule on by default": (TASK_STACK, "    Default: DISABLED\n", "    Default: ENABLED\n"),
    "task stack: the way out does not wait for the gateway": (TASK_STACK, "    DependsOn: GatewayAttachment\n", ""),
    "task stack: an inbound rule": (TASK_STACK, "      SecurityGroupEgress:\n", "      SecurityGroupIngress:\n        - IpProtocol: tcp\n          FromPort: 443\n          ToPort: 443\n          CidrIp: 0.0.0.0/0\n      SecurityGroupEgress:\n"),
    "task stack: every port out": (TASK_STACK, "          FromPort: 443\n          ToPort: 443\n", "          FromPort: 0\n          ToPort: 65535\n"),
    "task stack: the ping address a plain setting": (TASK_STACK, "          Secrets:\n            - Name: HEALTHCHECK_URL\n              ValueFrom:", "            - Name: HEALTHCHECK_URL\n              Value:"),
    "task stack: no region": (TASK_STACK, "            - Name: AWS_DEFAULT_REGION\n              Value: !Ref AWS::Region\n", ""),
    "task stack: limit 1200": (TASK_STACK, 'Value: "1080"', 'Value: "1200"'),
    "task stack: no public address": (TASK_STACK, "AssignPublicIp: ENABLED", "AssignPublicIp: DISABLED"),
    "task stack: running tasks written too": (TASK_STACK, "          lastStatus:\n            - STOPPED\n", ""),
    "task stack: any log group writable by events": (TASK_STACK, '"Resource": "${NightlyLogs.Arn}"', '"Resource": "*"'),
    "task samconfig: another stack": (TASK_SAMCONFIG, 'stack_name = "flights-archive-model-task"', 'stack_name = "flights-archive-model"'),
    "ci: a template not linted": (TASK_CI, " model-task-stack/base.yaml", ""),
    # the task's deploy script: what it shares with deploy_nightly.sh, then its own: the two words, the change of
    # bucket asked twice, the image built once a commit and named by its digest, no token or address shown
    "deploy task: identity not checked": (DEPLOY_TASK, 'if [ "$who" != "$EXPECTED" ]; then', "if false; then"),
    "deploy task: the task's stack not named": (DEPLOY_TASK, 'template.yaml --stack-name "$STACK"', "template.yaml"),
    "deploy task: the image store's stack not named": (DEPLOY_TASK, 'base.yaml --stack-name "$BASE_STACK"', "base.yaml"),
    "deploy task: run where it was started": (DEPLOY_TASK, 'cd "$FOLDER"\n', ""),
    "deploy task: any argument accepted": (DEPLOY_TASK, '  *) stop "give the schedule\'s state, DISABLED or ENABLED, then the bucket\'s word, TRIAL or LIVE, and nothing else" ;;', "  *) state=${1:-DISABLED} word=${2:-TRIAL} ;;"),
    "deploy task: no argument taken as DISABLED TRIAL": (DEPLOY_TASK, "  2:DISABLED:TRIAL | 2:DISABLED:LIVE | 2:ENABLED:TRIAL | 2:ENABLED:LIVE) state=$1 word=$2 ;;", "  0:: | 2:DISABLED:TRIAL | 2:DISABLED:LIVE | 2:ENABLED:TRIAL | 2:ENABLED:LIVE) state=${1:-DISABLED} word=${2:-TRIAL} ;;"),
    "deploy task: changes no commit holds accepted": (DEPLOY_TASK, 'if [ -n "$changes" ]; then', "if false; then"),
    "deploy task: a tree git cannot read accepted": (DEPLOY_TASK, 'if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal); then', 'if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal 2>/dev/null || true); then'),
    "deploy task: ignored files counted as changes": (DEPLOY_TASK, "--untracked-files=normal); then", "--untracked-files=normal --ignored); then"),
    "deploy task: git's setting for new files followed": (DEPLOY_TASK, " status --porcelain --untracked-files=normal)", " status --porcelain)"),
    "deploy task: the tree checked only after the identity check": (DEPLOY_TASK, "\nclean_tree\ncommit=$(", "\ncommit=$("),
    "deploy task: the tree not checked again after the prompt": (DEPLOY_TASK, "still_the_commit  # the prompts waited\n", ""),
    "deploy task: the starting folder's tree checked": (DEPLOY_TASK, 'git -C "$ROOT" status', "git status"),
    "deploy task: the stack name check removed": (DEPLOY_TASK, 'if ! grep -qsxF "stack_name = \\"$STACK\\"" "$FOLDER/samconfig.toml"; then', "if false; then"),
    "deploy task: any address accepted": (DEPLOY_TASK, "    https://hc-ping.com/?*) ;;", "    *) ;;"),
    "deploy task: a bare address accepted": (DEPLOY_TASK, "    https://hc-ping.com/?*) ;;", "    https://hc-ping.com/*) ;;"),
    "deploy task: the address printed": (DEPLOY_TASK, "    https://hc-ping.com/?*) ;;", '    https://hc-ping.com/?*) echo "ping address: $url" ;;'),
    "deploy task: the address echoed at a terminal": (DEPLOY_TASK, "  stty -echo\n", "  :\n"),
    "deploy task: echo left off after an interrupt": (DEPLOY_TASK, "  if [ -t 0 ]; then stty echo || :; fi\n", ""),
    "deploy task: echo off through sam deploy's confirmation": (DEPLOY_TASK, "  stty echo\n", ""),
    "deploy task: the end of input taken as Enter for the address": (DEPLOY_TASK, "read -r url || url=${url:-none}", "read -r url || true"),
    "deploy task: the address's last line without a newline refused": (DEPLOY_TASK, "url=${url:-none}", "url=none"),
    "deploy task: Enter for the address accepted with nothing to keep": (DEPLOY_TASK, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', 'if [ -z "$url" ]; then'),
    "deploy task: the address typed over a kept one not checked": (DEPLOY_TASK, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', 'if [ -n "$keep_url" ]; then'),
    "deploy task: Enter for the address refused": (DEPLOY_TASK, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', "if false; then"),
    "deploy task: an empty address written": (DEPLOY_TASK, 'if [ -n "$url" ]; then\n', "if true; then\n"),
    "deploy task: Enter offered for another parameter": (DEPLOY_TASK, 'Option=Equals,Values=$PARAMETER"', 'Option=BeginsWith,Values=${PARAMETER%/*}"'),
    "deploy task: a failed question about the address ends the script": (DEPLOY_TASK, 'if saved=$(aws ssm describe-parameters --parameter-filters "Key=Name,Option=Equals,Values=$PARAMETER" \\\n  --profile "$PROFILE" --region "$REGION" --query \'Parameters[].Name\' --output text) &&\n  [ "$saved" = "$PARAMETER" ]; then\n  keep_url=\' (Enter keeps the current one)\'\nfi\n', 'saved=$(aws ssm describe-parameters --parameter-filters "Key=Name,Option=Equals,Values=$PARAMETER" \\\n  --profile "$PROFILE" --region "$REGION" --query \'Parameters[].Name\' --output text)\nif [ "$saved" = "$PARAMETER" ]; then\n  keep_url=\' (Enter keeps the current one)\'\nfi\n'),
    "deploy task: Enter always offered for the address": (DEPLOY_TASK, '%s: \' "$keep_url"', "%s: ' ' (Enter keeps the current one)'"),
    "deploy task: the address kept without a word": (DEPLOY_TASK, '  echo "keeping the current ping address" >&2\n', "  :\n"),
    "deploy task: a call that failed taken as one to keep": (DEPLOY_TASK, '--output text) &&\n  [ "$saved" = "$PARAMETER" ]; then', '--output text)\n  [ "$saved" = "$PARAMETER" ]; then'),
    "deploy task: no saved address taken as one to keep": (DEPLOY_TASK, ' &&\n  [ "$saved" = "$PARAMETER" ]; then', "; then"),
    "deploy task: any answer taken as one to keep": (DEPLOY_TASK, '[ "$saved" = "$PARAMETER" ]', '[ -n "$saved" ]'),
    "deploy task: no reason given for Enter refused at the ping address": (DEPLOY_TASK, '    "") stop "no ping address typed', '    "-") stop "no ping address typed'),
    "deploy task: aws's error for a missing stack shown": (DEPLOY_TASK, '      *"Stack with id $1 does not exist"*) ;;', '      *"Stack with id $1 does not exist"*) printf \'%s\\n\' "$said" >&2 ;;'),
    "deploy task: the value asked for, not the name": (DEPLOY_TASK, 'aws ssm describe-parameters --parameter-filters "Key=Name,Option=Equals,Values=$PARAMETER"', 'aws ssm get-parameters --with-decryption --names "$PARAMETER"'),
    "deploy task: the bucket's word not needed": (DEPLOY_TASK, "  2:DISABLED:TRIAL | 2:DISABLED:LIVE | 2:ENABLED:TRIAL | 2:ENABLED:LIVE) state=$1 word=$2 ;;", "  1:DISABLED: | 1:ENABLED: | 2:DISABLED:TRIAL | 2:DISABLED:LIVE | 2:ENABLED:TRIAL | 2:ENABLED:LIVE) state=$1 word=${2:-TRIAL} ;;"),
    "deploy task: a change of bucket not asked": (DEPLOY_TASK, 'if [ "$now" != "$bucket" ]; then', "if false; then"),
    "deploy task: a first LIVE not asked": (DEPLOY_TASK, 'if [ "$now" != "$bucket" ]; then', 'if [ -n "$now" ] && [ "$now" != "$bucket" ]; then'),
    "deploy task: a failed read taken for no stack": (DEPLOY_TASK, '      *) printf \'%s\\n\' "$said" >&2; stop "the stack $1 could not be read" ;;', "      *) ;;"),
    "deploy task: LIVE given the trial bucket": (DEPLOY_TASK, 'if [ "$word" = TRIAL ]; then\n  bucket=', "if true; then\n  bucket="),
    "deploy task: any live bucket accepted": (DEPLOY_TASK, "    flights-archive-model-modelbucket-?*) ;;", "    *) ;;"),
    "deploy task: any trial bucket accepted": (DEPLOY_TASK, "    flights-archive-model-task-base-trialbucket-?*) ;;", "    *) ;;"),
    "deploy task: any image store accepted": (DEPLOY_TASK, 'if [ "$store" != "$REPOSITORY" ]; then', "if false; then"),
    "deploy task: a base stack without outputs accepted": (DEPLOY_TASK, '      *[[:space:]]None | None | "")\n', '      "-")\n'),
    "deploy task: a declined stack blocks the next deploy": (DEPLOY_TASK, "      REVIEW_IN_PROGRESS[[:space:]]*) ;;\n", ""),
    "deploy task: a declined first deploy called a wrong store": (DEPLOY_TASK, 'if [ -z "$store" ]; then', "if false; then"),
    "deploy task: the tree not checked before the build": (DEPLOY_TASK, "still_the_commit  # sam deploy may have waited; what is pushed keeps the commit's name for good\n", ""),
    "deploy task: the first deploy forgotten in a refusal": (DEPLOY_TASK, 'stands="the task\'s stack was not deployed; the image store\'s stack stands"\n', ""),
    "deploy task: an image there built again": (DEPLOY_TASK, 'if [ -n "$store" ]; then digest=$(digest_in_store) || exit 1; fi\n', ""),
    "deploy task: Docker not asked first": (DEPLOY_TASK, '  machine=$(docker version --format \'{{.Server.Arch}}\') ||\n    stop "Docker does not answer: start Colima first (colima start)"\n', "  machine=arm64\n"),
    "deploy task: any processor accepted": (DEPLOY_TASK, 'if [ "$machine" != arm64 ]; then', "if false; then"),
    "deploy task: the image not checked before the push": (DEPLOY_TASK, '  sh "$ROOT/scripts/image_check.sh" "$image" || stop "the image failed its check and was not pushed"\n', ""),
    "deploy task: the image named by its tag": (DEPLOY_TASK, '"ImageUri=$REPOSITORY@$digest"', '"ImageUri=$REPOSITORY:$commit"'),
    "deploy task: any digest accepted": (DEPLOY_TASK, 'if ! expr "$digest" : \'sha256:[0-9a-f]\\{64\\}$\' >/dev/null; then', "if false; then"),
    "deploy task: the token as an argument": (DEPLOY_TASK, 'printf \'%s\' "$token" | docker login --username AWS --password-stdin', 'docker login --username AWS --password "$token"'),
    "deploy task: a no to a later change of the store not explained": (DEPLOY_TASK, '  echo "if sam asks about the image store: a no leaves it as it is and this deploy goes on; Ctrl-C stops it" >&2\n', "  :\n"),
    "deploy task: the task's template not held to the commit": (DEPLOY_TASK, "still_the_commit  # the build and the push took their time, and template.yaml is read only now\n", ""),
    "deploy task: Ctrl-backslash past the way out": (DEPLOY_TASK, "stop interrupted' HUP INT QUIT TERM", "stop interrupted' HUP INT TERM"),
    "deploy task: an interrupt says nothing": (DEPLOY_TASK, "trap 'stands=${doubt:-$stands}; stop interrupted'", "trap 'exit 1'"),
    "deploy task: an interrupt at a change set claims what is not known": (DEPLOY_TASK, "stands=${doubt:-$stands}; ", ""),
    "deploy task: a failed deploy of the image store claims what is not known": (DEPLOY_TASK, 'stands=$doubt; stop "sam deploy of $BASE_STACK failed', 'stop "sam deploy of $BASE_STACK failed'),
    "deploy task: a failed deploy of the task claims what is not known": (DEPLOY_TASK, 'stands=$doubt; stop "sam deploy of $STACK failed', 'stop "sam deploy of $STACK failed'),
    "deploy task: a second interrupt breaks off the logout": (DEPLOY_TASK, "  trap '' HUP INT QUIT TERM\n", ""),
    "deploy task: a failed token used": (DEPLOY_TASK, '    stop "AWS gave no login to the image store"\n', "    :\n"),
    "deploy task: no logout": (DEPLOY_TASK, 'if [ -n "$registry" ] && ! docker logout "$registry" >&2; then', "if false; then"),
    "deploy task: the parameter not encrypted": (DEPLOY_TASK, "--type SecureString", "--type String"),
    "deploy task: the ping address as an argument": (DEPLOY_TASK, "--value file:///dev/stdin", '--value "$url"'),
    "deploy task: the commit not compared again": (DEPLOY_TASK, 'if [ "$(git -C "$ROOT" rev-parse HEAD)" != "$commit" ]; then', "if false; then"),
    "deploy task: the task's stack before the image": (DEPLOY_TASK, "  image=$REPOSITORY:$commit\n", '  image=$REPOSITORY:$commit\n  sam deploy --template-file template.yaml --stack-name "$STACK"\n'),
    # the site bucket: each file with its content type and max-age=300; every page of the listing; the in-memory
    # bucket's hooks run outside its lock, so uploads at once reach them together
    "publisher: page sent without its content type": (PUBLISHER_BUCKET, "                               ContentType=content_type,\n", ""),
    "publisher: cache header not sent": (PUBLISHER_BUCKET, "                               CacheControl=cache_control,\n", ""),
    "publisher: site listing stops after the first page": (PUBLISHER_BUCKET, '            if not page.get("IsTruncated"):\n', "            if True:\n"),
    "publisher: the memory bucket's hook run inside its lock": (PUBLISHER_BUCKET, "            hook = self.hooks.pop((op, key), None)\n        if hook is not None:\n            hook()\n", "            hook = self.hooks.pop((op, key), None)\n            if hook is not None:\n                hook()\n"),
    # the built folder: publish.sh's five types only, the marker never sent, the file-name rule, the front page; the
    # list digest; the site code's fingerprint over every file but cached bytecode and dot-files
    "publisher: any type accepted": (PUBLISHER_SITE, " for key in paths if Path(key).suffix not in TYPES]", " for key in paths if False]"),
    "publisher: marker listed": (PUBLISHER_SITE, "    paths.pop(MARKER, None)\n", ""),
    "publisher: a content type swapped": (PUBLISHER_SITE, '    ".css": "text/css; charset=utf-8",\n', '    ".css": "text/javascript; charset=utf-8",\n'),
    "publisher: key rule off": (PUBLISHER_SITE, " for key in paths if not KEY.fullmatch(key)]", " for key in paths if False]"),
    "publisher: list digest ignores the type": (PUBLISHER_SITE, r'f"{f.key}\t{f.size}\t{f.sha256}\t{f.content_type}\n"', r'f"{f.key}\t{f.size}\t{f.sha256}\n"'),
    "publisher: fingerprint reads only .py files": (PUBLISHER_SITE, '        for path in folder.rglob("*"):\n', '        for path in folder.rglob("*.py"):\n'),
    "publisher: fingerprint counts __pycache__": (PUBLISHER_SITE, 'part == "__pycache__" or ', ""),
    "publisher: the allowlist widened": (PUBLISHER_SITE, '    ".txt": "text/plain; charset=utf-8",\n', '    ".txt": "text/plain; charset=utf-8",\n    ".ico": "image/x-icon",\n'),
    "publisher: front page check off": (PUBLISHER_SITE, "    if FRONT_PAGE not in paths:\n", "    if False:\n"),
    # the upload: the guards before the first file moves; new files, then replaced ones, the front page alone and last,
    # then the deletions, each phase finished without an error before the next; the listing after, by name and size
    "publisher: replaced files before new ones": (PUBLISHER_UPLOAD, "    _at_once(put, new, workers)  # 1. no live page links to these yet\n    _at_once(put, replaced, workers)  # 2. every link in these already resolves\n", "    _at_once(put, replaced, workers)  # 2. every link in these already resolves\n    _at_once(put, new, workers)  # 1. no live page links to these yet\n"),
    "publisher: front page not last": (PUBLISHER_UPLOAD, "    _at_once(put, replaced, workers)  # 2. every link in these already resolves\n    _at_once(put, front, 1)  # 3. the front page, alone and last\n", "    _at_once(put, front, 1)  # 3. the front page, alone and last\n    _at_once(put, replaced, workers)  # 2. every link in these already resolves\n"),
    "publisher: deletions before the uploads": (PUBLISHER_UPLOAD, "    _at_once(put, new, workers)  # 1. no live page links to these yet\n    _at_once(put, replaced, workers)  # 2. every link in these already resolves\n    _at_once(put, front, 1)  # 3. the front page, alone and last\n    for key in plan.deleted:  # 4. one at a time, after every upload\n        site.delete(key)\n", "    for key in plan.deleted:  # 4. one at a time, after every upload\n        site.delete(key)\n    _at_once(put, new, workers)  # 1. no live page links to these yet\n    _at_once(put, replaced, workers)  # 2. every link in these already resolves\n    _at_once(put, front, 1)  # 3. the front page, alone and last\n"),
    "publisher: 25 deletions refused": (PUBLISHER_UPLOAD, "    if len(plan.deleted) > max_deletions:\n", "    if len(plan.deleted) >= max_deletions:\n"),
    "publisher: deletion guard off": (PUBLISHER_UPLOAD, "    if len(plan.deleted) > max_deletions:\n", "    if False:\n"),
    "publisher: bucket name guard off": (PUBLISHER_UPLOAD, "    if not (bucket_name.startswith(BUCKET_PREFIX) and len(bucket_name) > len(BUCKET_PREFIX)):\n", "    if False:\n"),
    "publisher: a failed upload ignored": (PUBLISHER_UPLOAD, "        future.result()\n", "        pass\n"),
    "publisher: one upload at a time": (PUBLISHER_UPLOAD, "ThreadPoolExecutor(max_workers=workers)", "ThreadPoolExecutor(max_workers=1)"),
    "publisher: listing after ignores sizes": (PUBLISHER_UPLOAD, " if listed[key] != built[key])", " if False)"),
    "publisher: listing after ignores extra keys": (PUBLISHER_UPLOAD, "    extra = sorted(listed.keys() - built.keys())\n", "    extra = []\n"),
    "publisher: listing after ignores missing keys": (PUBLISHER_UPLOAD, "    missing = sorted(built.keys() - listed.keys())\n", "    missing = []\n"),
    # reading the model: a missing pointer is no model, not an empty manifest; the model code's fingerprint; the three
    # tables load() reads, each checked by size and by SHA-256
    "publisher: table hash not checked": (PUBLISHER_SOURCE, "        if digest != sha256:\n", "        if False:\n"),
    "publisher: table size not checked": (PUBLISHER_SOURCE, "        if got != size:\n", "        if False:\n"),
    "publisher: model fingerprint guard off": (PUBLISHER_SOURCE, "    if theirs != own:\n", "    if False:\n"),
    "publisher: a missing pointer read as an empty manifest": (PUBLISHER_SOURCE, '    if found is None:\n        raise ModelError(f"no {output.POINTER} in {models.name}: {NO_MODEL}")\n    manifest, _etag = found\n', "    manifest, _etag = found or ({}, None)\n"),
    "publisher: snapshots not fetched": (PUBLISHER_SOURCE, 'TABLES = ("flights", "observations", "snapshots")', 'TABLES = ("flights", "observations")'),
    # the state bucket: a note written once, keyed to the second, its times ending in Z; a state of another format, or
    # with a field of another type, refused; a later state replaced only while it is the one read; a code emailed once
    # while it waits, again if it comes back; the email naming the fallback the pages show
    "publisher: note overwritable": (PUBLISHER_NOTES, "    state.put_new(key, body)\n", "    state.delete(key)\n    state.put_new(key, body)\n"),
    "publisher: note key without seconds": (PUBLISHER_NOTES, 'KEY_TIME = "%Y%m%dT%H%M%SZ"', 'KEY_TIME = "%Y%m%dT%H%MZ"'),
    "publisher: publish time written with its offset": (PUBLISHER_NOTES, "    return moment.strftime(Z_TIME)\n", "    return moment.isoformat()\n"),
    "publisher: state format not checked": (PUBLISHER_NOTES, '    if doc.get("format") != FORMAT:\n', "    if False:\n"),
    "publisher: state field types not checked": (PUBLISHER_NOTES, "    wrong = _wrong_types(doc)\n", "    wrong = []\n"),
    "publisher: state always written new": (PUBLISHER_NOTES, "        state.replace(STATE_KEY, body, etag)\n", "        state.put_new(STATE_KEY, body)\n"),
    "publisher: every waiting code is new": (PUBLISHER_NOTES, "    return sorted(set(waiting) - set(emailed))\n", "    return sorted(set(waiting))\n"),
    "publisher: a code that left stays emailed": (PUBLISHER_NOTES, "    return sorted((set(emailed) & set(waiting)) | set(sent))\n", "    return sorted(set(emailed) | set(sent))\n"),
    "publisher: email without the fallback": (PUBLISHER_NOTES, '"{names.fallback(published)}"', '"{published}"'),
    "publisher: the code half of nothing-new dropped": (PUBLISHER_HANDLER, "\n                   and previous[\"site_code_sha256\"] == SITE_CODE_SHA256)", ")"),
    "publisher: an unchanged night skips the age check": (PUBLISHER_HANDLER, "        board_time = notes.parse_z(previous[\"board_time\"])\n        _check_age(board_time, now)\n", "        board_time = notes.parse_z(previous[\"board_time\"])\n"),
    "publisher: age limit off": (PUBLISHER_HANDLER, "    if age > MAX_AGE:\n", "    if False:\n"),
    "publisher: board time read as this machine's local time": (PUBLISHER_HANDLER, "built.facts.board_time.replace(tzinfo=timezone.utc)", "built.facts.board_time.astimezone(timezone.utc)"),
    "publisher: wording check not called": (PUBLISHER_HANDLER, "        _check_wording(out)\n", ""),
    "publisher: wording result ignored": (PUBLISHER_HANDLER, "    found = check.scan(folder) + [(name, check.lacks(which)) for name, which in check.missing_notices(folder)]\n    if found:\n", "    found = check.scan(folder) + [(name, check.lacks(which)) for name, which in check.missing_notices(folder)]\n    if False:\n"),
    "publisher: a missing line named like a refused one": (PUBLISHER_HANDLER, "(name, check.lacks(which))", "(name, which)"),
    "publisher: guards not called": (PUBLISHER_HANDLER, "        upload.guard(site.name, the_plan)\n", ""),
    "publisher: dry run uploads": (PUBLISHER_HANDLER, "    if mode == \"dry_run\":\n", "    if False:\n"),
    "publisher: state written before the upload": (PUBLISHER_HANDLER, "    with _timed(seconds, \"upload\"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n    note = notes.note_key(published)\n    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,\n                                                  cfg.commit, len(files), sum(file.size for file in files), digest))\n    sent, email = _send(mailer, new, message)\n    notes.write_state(state, notes.state_body(build_id, SITE_CODE_SHA256, board_time, len(files), waiting,\n                                              names_emailed=notes.emailed_after(waiting, emailed, sent)),\n                      previous_etag)\n", "    sent, email = _send(mailer, new, message)\n    notes.write_state(state, notes.state_body(build_id, SITE_CODE_SHA256, board_time, len(files), waiting,\n                                              names_emailed=notes.emailed_after(waiting, emailed, sent)),\n                      previous_etag)\n    with _timed(seconds, \"upload\"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n    note = notes.note_key(published)\n    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,\n                                                  cfg.commit, len(files), sum(file.size for file in files), digest))\n"),
    "publisher: note written before the upload": (PUBLISHER_HANDLER, "    with _timed(seconds, \"upload\"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n    note = notes.note_key(published)\n    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,\n                                                  cfg.commit, len(files), sum(file.size for file in files), digest))\n", "    began = published = now\n    note = notes.note_key(published)\n    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,\n                                                  cfg.commit, len(files), sum(file.size for file in files), digest))\n    with _timed(seconds, \"upload\"):\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n"),
    "publisher: a note on an unchanged night": (PUBLISHER_HANDLER, "        _check_age(board_time, now)\n        verdict_email, fault = _tell(", "        _check_age(board_time, now)\n        notes.write_note(state, notes.note_key(now), b\"{}\")\n        verdict_email, fault = _tell("),
    "publisher: unchanged night rewrites the state": (PUBLISHER_HANDLER, "        _check_age(board_time, now)\n        verdict_email, fault = _tell(", "        _check_age(board_time, now)\n        notes.write_state(state, notes.state_body(build_id, SITE_CODE_SHA256, now, previous[\"files\"], previous[\"names_waiting\"], previous[\"names_emailed\"]), previous_etag)\n        verdict_email, fault = _tell("),
    "publisher: a fault writing the email does not fail the night": (PUBLISHER_HANDLER, "    new, message = _compose(built.facts.names_waiting, emailed, board_time, build_id)\n", "    try:\n        new, message = _compose(built.facts.names_waiting, emailed, board_time, build_id)\n    except Exception:  # as when the words were written inside the send\'s try\n        new, message = [], None\n"),
    "publisher: dry run skips writing the email": (PUBLISHER_HANDLER, "    new, message = _compose(built.facts.names_waiting, emailed, board_time, build_id)\n", "    new, message = (_compose(built.facts.names_waiting, emailed, board_time, build_id) if mode == \"publish\"\n                    else ([], None))\n"),
    "publisher: email before the upload": (PUBLISHER_HANDLER, "    with _timed(seconds, \"upload\"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n    note = notes.note_key(published)\n    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,\n                                                  cfg.commit, len(files), sum(file.size for file in files), digest))\n    sent, email = _send(mailer, new, message)\n", "    sent, email = _send(mailer, new, message)\n    with _timed(seconds, \"upload\"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n    note = notes.note_key(published)\n    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,\n                                                  cfg.commit, len(files), sum(file.size for file in files), digest))\n"),
    "publisher: email before the note": (PUBLISHER_HANDLER, "    note = notes.note_key(published)\n    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,\n                                                  cfg.commit, len(files), sum(file.size for file in files), digest))\n    sent, email = _send(mailer, new, message)\n", "    sent, email = _send(mailer, new, message)\n    note = notes.note_key(published)\n    notes.write_note(state, note, notes.note_body(published, began, build_id, board_time, own, SITE_CODE_SHA256,\n                                                  cfg.commit, len(files), sum(file.size for file in files), digest))\n"),
    "publisher: codes recorded when the send failed": (PUBLISHER_HANDLER, "        return [], f\"failed: {type(err).__name__}: {err}\"", "        return new, f\"failed: {type(err).__name__}: {err}\""),
    "publisher: work folder not emptied first": (PUBLISHER_HANDLER, "    if work.exists():\n        shutil.rmtree(work)\n    work.mkdir(parents=True)\n", "    work.mkdir(parents=True, exist_ok=True)\n"),
    "publisher: current folder not restored": (PUBLISHER_HANDLER, "    finally:\n        os.chdir(here)\n", "    finally:\n        pass\n"),
    "publisher: build outside the work folder": (PUBLISHER_HANDLER, "    os.chdir(work)\n", ""),
    "publisher: listing after not called": (PUBLISHER_HANDLER, "        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n", ""),
    "publisher: fingerprint guard not called": (PUBLISHER_HANDLER, "        source.check_code(manifest, own)\n", ""),
    "publisher: drill after the reads": (PUBLISHER_HANDLER, "        raise DrillError(", "        source.read_pointer(models)\n        raise DrillError("),
    "publisher: no start ping": (PUBLISHER_HANDLER, "    pinger(f\"{url}/start\" if url else \"\", \"\")\n", ""),
    "publisher: no reason in the fail ping": (PUBLISHER_HANDLER, "pinger(f\"{url}/fail\" if url else \"\", f\"{type(err).__name__}: {err}\")", "pinger(f\"{url}/fail\" if url else \"\", \"\")"),
    "publisher: summary not sent": (PUBLISHER_HANDLER, "        pinger(url, line)\n", ""),
    "publisher: extensions not checked before": (PUBLISHER_HANDLER, "    _no_extensions(extensions, \"before the build\")\n", ""),
    "publisher: extensions not checked after": (PUBLISHER_HANDLER, "    _no_extensions(extensions, \"after the build\")\n", ""),
    "publisher: imports timeline.record": (PUBLISHER_HANDLER, "from __future__ import annotations\n", "from __future__ import annotations\nimport timeline.record\n"),
    # the publish stack: no hold on the archive or CloudFront; the site bucket put, delete and list; the model bucket
    # read on the pointer and the builds only; the dry runs and the notes put only, and nothing deletes from the state
    # bucket, which is private, kept with the stack and never expires; nothing imported or exported; the start after
    # the model's last possible end, switched off by default, no retries; the sizes; the layer's zone data; the
    # addresses secret; one DuckDB, one tzdata, and the folder's samconfig.toml aimed at its own stack
    "publish stack: the archive readable": (PUBLISH_STACK, '                - !Sub "arn:aws:s3:::${ModelBucketName}/models/*"\n', '                - !Sub "arn:aws:s3:::${ModelBucketName}/models/*"\n                - "arn:aws:s3:::flights-archive-archivebucket-onpwo5ns74tw/*"\n'),
    "publish stack: a CloudFront permission": (PUBLISH_STACK, "            - Sid: WriteTheSite\n              Effect: Allow\n              Action:\n                - s3:PutObject\n                - s3:DeleteObject\n", "            - Sid: WriteTheSite\n              Effect: Allow\n              Action:\n                - s3:PutObject\n                - s3:DeleteObject\n                - cloudfront:CreateInvalidation\n"),
    "publish stack: site bucket readable": (PUBLISH_STACK, "            - Sid: WriteTheSite\n              Effect: Allow\n              Action:\n                - s3:PutObject\n                - s3:DeleteObject\n", "            - Sid: WriteTheSite\n              Effect: Allow\n              Action:\n                - s3:PutObject\n                - s3:DeleteObject\n                - s3:GetObject\n"),
    "publish stack: dry runs readable": (PUBLISH_STACK, "            - Sid: WriteTheDryRuns\n              Effect: Allow\n              Action: s3:PutObject\n", "            - Sid: WriteTheDryRuns\n              Effect: Allow\n              Action:\n                - s3:PutObject\n                - s3:GetObject\n"),
    "publish stack: model bucket writable": (PUBLISH_STACK, "            - Sid: ReadTheModel\n              Effect: Allow\n              Action: s3:GetObject\n", "            - Sid: ReadTheModel\n              Effect: Allow\n              Action:\n                - s3:GetObject\n                - s3:PutObject\n"),
    "publish stack: notes deletable": (PUBLISH_STACK, "            - Sid: WriteTheNotes\n              Effect: Allow\n              Action: s3:PutObject\n", "            - Sid: WriteTheNotes\n              Effect: Allow\n              Action:\n                - s3:PutObject\n                - s3:DeleteObject\n"),
    "publish stack: state bucket public": (PUBLISH_STACK, "        BlockPublicPolicy: true\n", "        BlockPublicPolicy: false\n"),
    "publish stack: state bucket deleted with the stack": (PUBLISH_STACK, "    DeletionPolicy: Retain\n", "    DeletionPolicy: Delete\n"),
    "publish stack: state bucket expires": (PUBLISH_STACK, "      BucketEncryption:\n", "      LifecycleConfiguration:\n        Rules:\n          - Id: expire-after-a-year\n            Status: Enabled\n            ExpirationInDays: 365\n      BucketEncryption:\n"),
    "publish stack: an exported output": (PUBLISH_STACK, "  PublishTopicArn:\n    Value: !Ref PublishTopic\n", "  PublishTopicArn:\n    Value: !Ref PublishTopic\n    Export:\n      Name: flights-archive-publish-topic\n"),
    "publish stack: starts at 01:50": (PUBLISH_STACK, "ScheduleExpression: cron(0 2 * * ? *)", "ScheduleExpression: cron(50 1 * * ? *)"),
    "publish stack: schedule on by default": (PUBLISH_STACK, "    Default: DISABLED\n", "    Default: ENABLED\n"),
    "publish stack: function retries": (PUBLISH_STACK, "      EventInvokeConfig:\n        MaximumRetryAttempts: 0\n", "      EventInvokeConfig:\n        MaximumRetryAttempts: 2\n"),
    "publish stack: schedule retries": (PUBLISH_STACK, "            RetryPolicy:\n              MaximumRetryAttempts: 0\n", "            RetryPolicy:\n              MaximumRetryAttempts: 2\n"),
    "publish stack: more than one run at a time": (PUBLISH_STACK, "      ReservedConcurrentExecutions: 1\n", "      ReservedConcurrentExecutions: 2\n"),
    "publish stack: memory 2048": (PUBLISH_STACK, "      MemorySize: 3008\n", "      MemorySize: 2048\n"),
    "publish stack: system zone data": (PUBLISH_STACK, '          PYTHONTZPATH: ""\n', ""),
    "publish stack: email address shown": (PUBLISH_STACK, "  AlertEmail:\n    Type: String\n    NoEcho: true\n", "  AlertEmail:\n    Type: String\n"),
    "publish layer: another DuckDB": (PUBLISH_LAYER, "duckdb==1.5.6", "duckdb==1.5.5"),
    "publish layer: tzdata unpinned": (PUBLISH_LAYER, "tzdata==2026.5", "tzdata>=2026.5"),
    "dev requirements: another tzdata": (DEV_REQUIREMENTS, "tzdata==2026.5", "tzdata==2026.4"),
    "publish samconfig: aimed at the model": (PUBLISH_SAMCONFIG, 'stack_name = "flights-archive-publish"', 'stack_name = "flights-archive-model"'),
    # the publish stack's deploy script: the state given, the folder's samconfig.toml its own stack's, a clean tree
    # before the AWS calls and again before the commit is read, identity first, both buckets within their stacks'
    # prefixes, the stack and the build folder named, HEAD's commit passed, both addresses checked and never shown
    "deploy publish: identity not checked": (DEPLOY_PUBLISH, 'if [ "$who" != "$EXPECTED" ]; then', "if false; then"),
    "deploy publish: stack not named": (DEPLOY_PUBLISH, 'template.yaml --stack-name "$STACK"', "template.yaml"),
    "deploy publish: build folder not named": (DEPLOY_PUBLISH, " --build-dir .aws-sam/build", ""),
    "deploy publish: commit not HEAD's": (DEPLOY_PUBLISH, 'commit=$(git -C "$ROOT" rev-parse HEAD)', 'commit=$(git -C "$ROOT" rev-parse HEAD~0^{tree})'),
    "deploy publish: any argument accepted": (DEPLOY_PUBLISH, '  *) echo "give the schedule\'s state, DISABLED or ENABLED, and nothing else; nothing deployed" >&2; exit 1 ;;', "  *) state=${1:-DISABLED} ;;"),
    "deploy publish: no argument taken as DISABLED": (DEPLOY_PUBLISH, "  1:DISABLED | 1:ENABLED) state=$1 ;;", "  0: | 1:DISABLED | 1:ENABLED) state=${1:-DISABLED} ;;"),
    "deploy publish: the stack name check removed": (DEPLOY_PUBLISH, 'if ! grep -qsxF "stack_name = \\"$STACK\\"" "$FOLDER/samconfig.toml"; then', "if false; then"),
    "deploy publish: changes no commit holds accepted": (DEPLOY_PUBLISH, 'if [ -n "$changes" ]; then', "if false; then"),
    "deploy publish: a tree git cannot read accepted": (DEPLOY_PUBLISH, 'if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal); then', 'if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal 2>/dev/null || true); then'),
    "deploy publish: ignored files counted as changes": (DEPLOY_PUBLISH, "--untracked-files=normal); then", "--untracked-files=normal --ignored); then"),
    "deploy publish: git's setting for new files followed": (DEPLOY_PUBLISH, " status --porcelain --untracked-files=normal)", " status --porcelain)"),
    "deploy publish: the tree checked only after the identity check": (DEPLOY_PUBLISH, "\nclean_tree\nrecipe_as_tagged\nwho=$(", "\nrecipe_as_tagged\nwho=$("),
    "deploy publish: the tree not checked again before the commit is read": (DEPLOY_PUBLISH, "clean_tree  # again: the tree may have changed while the prompts waited\n", ""),
    "deploy publish: the starting folder's tree checked": (DEPLOY_PUBLISH, 'git -C "$ROOT" status', "git status"),
    "deploy publish: site bucket not checked": (DEPLOY_PUBLISH, "  flights-archive-site-sitebucket-?*) ;;", "  *) ;;"),
    "deploy publish: model bucket not checked": (DEPLOY_PUBLISH, "  flights-archive-model-modelbucket-?*) ;;", "  *) ;;"),
    "deploy publish: any ping address accepted": (DEPLOY_PUBLISH, "  https://hc-ping.com/?*) ;;", "  *) ;;"),
    "deploy publish: a bare ping address accepted": (DEPLOY_PUBLISH, "  https://hc-ping.com/?*) ;;", "  https://hc-ping.com/*) ;;"),
    "deploy publish: the ping address printed": (DEPLOY_PUBLISH, "  https://hc-ping.com/?*) ;;", '  https://hc-ping.com/?*) echo "ping address: $url" ;;'),
    "deploy publish: ping address with a space accepted": (DEPLOY_PUBLISH, '  *[[:space:]]*) echo "the ping address has a space in it; nothing deployed" >&2; exit 1 ;;\n', ""),
    "deploy publish: any email accepted": (DEPLOY_PUBLISH, '  *) echo "the email address is not of the form name@domain.tld; nothing deployed" >&2; exit 1 ;;', "  *) ;;"),
    "deploy publish: an email with a space accepted": (DEPLOY_PUBLISH, '  *[[:space:]]*) echo "the email address has a space in it; nothing deployed" >&2; exit 1 ;;\n', ""),
    "deploy publish: the email printed": (DEPLOY_PUBLISH, "  ?*@?*.?*) ;;", '  ?*@?*.?*) echo "email address: $email" ;;'),
    "deploy publish: run where it was started": (DEPLOY_PUBLISH, 'cd "$FOLDER"\n', ""),
    "deploy publish: the address echoed at a terminal": (DEPLOY_PUBLISH, "  stty -echo\n", ""),
    "deploy publish: echo left off after an interrupt": (DEPLOY_PUBLISH, "  trap 'stty echo' EXIT\n", ""),
    "deploy publish: echo off through the email and sam deploy's confirmation": (DEPLOY_PUBLISH, "  stty echo\n", ""),
    "deploy publish: the end of input taken as Enter for the ping address": (DEPLOY_PUBLISH, "read -r url || url=${url:-none}", "read -r url || true"),
    "deploy publish: the ping address's last line without a newline refused": (DEPLOY_PUBLISH, "url=${url:-none}", "url=none"),
    "deploy publish: Enter for the ping address accepted with nothing to keep": (DEPLOY_PUBLISH, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', 'if [ -z "$url" ]; then'),
    "deploy publish: the ping address typed over a kept one not checked": (DEPLOY_PUBLISH, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', 'if [ -n "$keep_url" ]; then'),
    "deploy publish: Enter for the ping address refused": (DEPLOY_PUBLISH, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', "if false; then"),
    "deploy publish: the ping address kept passed empty": (DEPLOY_PUBLISH, 'if [ -n "$url" ]; then set --', "if true; then set --"),
    "deploy publish: Enter offered for the ping address on another key": (DEPLOY_PUBLISH, "if has_parameter HealthcheckUrl; then", "if has_parameter AlertEmail; then"),
    "deploy publish: a failed question about the ping address ends the script": (DEPLOY_PUBLISH, "if has_parameter HealthcheckUrl; then keep_url=' (Enter keeps the current one)'; fi\n", "has_parameter HealthcheckUrl\nkeep_url=' (Enter keeps the current one)'\n"),
    "deploy publish: Enter always offered for the ping address": (DEPLOY_PUBLISH, "%s: ' \"$keep_url\"", "%s: ' ' (Enter keeps the current one)'"),
    "deploy publish: the ping address kept without a word": (DEPLOY_PUBLISH, '  echo "keeping the current ping address" >&2\n', "  :\n"),
    "deploy publish: the end of input taken as Enter for the email address": (DEPLOY_PUBLISH, "read -r email || email=${email:-none}", "read -r email || true"),
    "deploy publish: the email address's last line without a newline refused": (DEPLOY_PUBLISH, "email=${email:-none}", "email=none"),
    "deploy publish: Enter for the email address accepted with nothing to keep": (DEPLOY_PUBLISH, 'if [ -n "$keep_email" ] && [ -z "$email" ]; then', 'if [ -z "$email" ]; then'),
    "deploy publish: the email address typed over a kept one not checked": (DEPLOY_PUBLISH, 'if [ -n "$keep_email" ] && [ -z "$email" ]; then', 'if [ -n "$keep_email" ]; then'),
    "deploy publish: Enter for the email address refused": (DEPLOY_PUBLISH, 'if [ -n "$keep_email" ] && [ -z "$email" ]; then', "if false; then"),
    "deploy publish: the email address kept passed empty": (DEPLOY_PUBLISH, 'if [ -n "$email" ]; then set --', "if true; then set --"),
    "deploy publish: Enter offered for the email address on another key": (DEPLOY_PUBLISH, "if has_parameter AlertEmail; then", "if has_parameter HealthcheckUrl; then"),
    "deploy publish: a failed question about the email address ends the script": (DEPLOY_PUBLISH, "if has_parameter AlertEmail; then keep_email=' (Enter keeps the current one)'; fi\n", "has_parameter AlertEmail\nkeep_email=' (Enter keeps the current one)'\n"),
    "deploy publish: Enter always offered for the email address": (DEPLOY_PUBLISH, '%s: " "$keep_email"', "%s: \" ' (Enter keeps the current one)'"),
    "deploy publish: the email address kept without a word": (DEPLOY_PUBLISH, '  echo "keeping the current email address" >&2\n', "  :\n"),
    "deploy publish: a call that failed taken as one to keep": (DEPLOY_PUBLISH, '2>/dev/null) && [ "$key" = "$1" ]', '2>/dev/null); [ "$key" = "$1" ]'),
    "deploy publish: a stack without the parameter taken as one to keep": (DEPLOY_PUBLISH, ' && [ "$key" = "$1" ]', ""),
    "deploy publish: a stack with no parameters at all taken as one to keep": (DEPLOY_PUBLISH, '[ "$key" = "$1" ]', '[ -n "$key" ]'),
    "deploy publish: no reason given for Enter refused at the ping address": (DEPLOY_PUBLISH, '    "") echo "no ping address typed', '    "-") echo "no ping address typed'),
    "deploy publish: no reason given for Enter refused at the email address": (DEPLOY_PUBLISH, '    "") echo "no email address typed', '    "-") echo "no email address typed'),
    "deploy publish: aws's error for a missing stack shown": (DEPLOY_PUBLISH, " 2>/dev/null)", ")"),
    "deploy publish: the value asked for, not the key": (DEPLOY_PUBLISH, "'$1'].ParameterKey\"", "'$1'].ParameterValue\""),
    # the forecast model's recipe held to its tag once it has a start (docs/forecast-model.md, "The freeze")
    "deploy publish: recipe not checked": (DEPLOY_PUBLISH, 'if ! git -C "$ROOT" diff --quiet "refs/tags/$TAG" -- ', 'if ! : "refs/tags/$TAG" -- '),
    "deploy publish: one held file left out": (DEPLOY_PUBLISH, " src/timeline/pooled.py", ""),
    "deploy publish: a branch read as the tag": (DEPLOY_PUBLISH, '"refs/tags/$TAG"', '"$TAG"'),
    "deploy publish: recipe checked only once": (DEPLOY_PUBLISH, "recipe_as_tagged  # again: a commit made meanwhile leaves the tree clean, so only this sees a change to the recipe\n", ""),
    "deploy publish: recipe checked only after the identity check": (DEPLOY_PUBLISH, '\nrecipe_as_tagged\nwho=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text)\n', '\nwho=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text)\nrecipe_as_tagged\n'),
    "deploy publish: the start line read only once": (DEPLOY_PUBLISH, "src/timeline/recipe.py\"; then return 0; fi", "src/timeline/recipe.py\"; then recipe_as_tagged() { :; }; return 0; fi"),
    "deploy publish: another form of the start line taken as no start": (DEPLOY_PUBLISH, "grep -qxF 'START:", "grep -qF 'START:"),
    "publish check: hashes not compared": (PUBLISH_CHECK, '        if a["size"] != b["size"] or a["sha256"] != b["sha256"]:\n', '        if a["size"] != b["size"]:\n'),
    "publish check: content types not compared": (PUBLISH_CHECK, '        if a["content_type"] != b["content_type"]:\n', "        if False:\n"),
    "publish check: files only on the Mac not reported": (PUBLISH_CHECK, '    lines += [f"only in mac: {key}" for key in sorted(mac.keys() - lam.keys())]\n', ""),
    "publish check: files only in the function not reported": (PUBLISH_CHECK, '    lines = [f"only in lambda: {key}" for key in sorted(lam.keys() - mac.keys())]\n', "    lines = []\n"),
    "publish check: site code not compared": (PUBLISH_CHECK, '    if SITE_CODE_SHA256 != doc["site_code_sha256"]:\n', "    if False:\n"),
    "publish check: model code not compared": (PUBLISH_CHECK, '    if own != doc["model_fingerprint"]:\n', "    if False:\n"),
    "publish check: exit 0 on a difference": (PUBLISH_CHECK, "    return 1 if lines else 0\n", "    return 0\n"),
    "publish check: the oldest dry run read": (PUBLISH_CHECK, "    key = max(item.key for item in items)\n", "    key = min(item.key for item in items)\n"),
    "publish check: inputs not fetched": (PUBLISH_CHECK, '        fetch_listed(states, doc["inputs"], inputs)\n', "        inputs.mkdir()\n"),
    "publish check: every stored file fetched, not the listed ones": (PUBLISH_CHECK, '        fetch_listed(states, doc["inputs"], inputs)\n', '        fetch_listed(states, [{"key": i.key, "size": i.size, "sha256": hashlib.sha256(states.read(i.key)[0]).hexdigest()} for p in ("weather/", "chances/") for i in states.list(p)], inputs)\n'),
    "publish check: an empty list of inputs taken as none": (PUBLISH_CHECK, '    if "inputs" in doc:', '    if doc.get("inputs"):'),
    "publish check: an input's hash not checked": (PUBLISH_CHECK, ' or hashlib.sha256(body).hexdigest() != item["sha256"]:\n', ":\n"),
    "publish check: a listed key taken as a path unchecked": (PUBLISH_CHECK, "            parse_key(key)\n", "            pass\n"),
    "publish check: a half-removed model taken for an AWS error": (PUBLISH_CHECK, " not in MISSING_CODES:\n", ":\n"),
    "publish check: every AWS error taken for a model gone": (PUBLISH_CHECK, " not in MISSING_CODES:\n", " is None:\n"),
    "publish check: a manifest that is no JSON object read on": (PUBLISH_CHECK, "    if not isinstance(manifest, dict):\n", "    if False:\n"),
    "publish: a folder from before the inputs": (PUBLISH, "if ! grep -q '^inputs: ' \"$SITE/.timeline-site\"; then", "if false; then"),
    "fetch published: the newest model, not the published one": (FETCH_PUBLISHED, '    build_id = published["model_build_id"]\n', '    build_id = __import__("json").loads(models.read("latest.json")[0])["build_id"]\n'),
    "fetch published: a folder in use written to": (FETCH_PUBLISHED, "        check_work(args.out)  # a local refusal comes before the identity check\n", ""),
    "fetch published: half of a stopped run kept": (FETCH_PUBLISHED, "            shutil.rmtree(folder, ignore_errors=True)\n", "            pass\n"),
    "recorder: versions of another key counted": (RECORDER_BUCKET, ' if entry["Key"] == key]', "]"),
    "recorder: version listing stops after the first page": (RECORDER_BUCKET, '            if not page.get("IsTruncated"):\n', "            if True:\n"),
    "recorder: delete markers not listed": (RECORDER_BUCKET, '            markers += _ids_at(key, page.get("DeleteMarkers", []))\n', ""),
    "recorder: locked put without its condition": (RECORDER_BUCKET, 'IfNoneMatch="*", ObjectLockMode=LOCK_MODE,', "ObjectLockMode=LOCK_MODE,"),
    "recorder: locked put without its lock": (RECORDER_BUCKET, 'IfNoneMatch="*", ObjectLockMode=LOCK_MODE,', 'IfNoneMatch="*",'),
    "recorder: a lock of 365 days": (RECORDER_BUCKET, "LOCK_DAYS = 3650\n", "LOCK_DAYS = 365\n"),
    "recorder: memory put over a current version": (RECORDER_BUCKET, "        if self._current(key) is not None:\n", "        if False:\n"),
    "recorder: memory put refused over a delete marker": (RECORDER_BUCKET, "        if self._current(key) is not None:\n", "        if self.history.get(key):\n"),
    "recorder: memory read through a delete marker": (RECORDER_BUCKET, '        self._call("read_current", key)\n        current = self._current(key)\n', '        self._call("read_current", key)\n        current = next((v for v in reversed(self.history.get(key, [])) if v.body is not None), None)\n'),
    "recorder: note key without seconds": (RECORDER_NOTES, "ran_at.strftime(KEY_TIME)", 'ran_at.strftime("%Y%m%dT%H%MZ")'),
    "recorder: differs marker on the whole hash": (RECORDER_NOTES, "hashlib.sha256(text).hexdigest()[:SHORT]", "hashlib.sha256(text).hexdigest()"),
    "recorder: progress written as parsed JSON": (RECORDER_NOTES, '"progress": text,', '"progress": json.loads(progress),'),
    "recorder: progress hash of nothing": (RECORDER_NOTES, '"progress_sha256": hashlib.sha256(progress).hexdigest()', '"progress_sha256": hashlib.sha256().hexdigest()'),
    "recorder: archive facts optional": (RECORDER_NOTES, '_field(manifest, "archive", listing, field)', 'manifest.get("archive", {}).get(listing, {}).get(field)'),
    "recorder: archive bucket copied in": (RECORDER_NOTES, '            "archive": {listing: {field: _field(manifest, "archive", listing, field) for field in ARCHIVE_FIELDS}\n                        for listing in LISTINGS}}\n', '            "archive": manifest["archive"]}\n'),
    "recorder: a frozen file left out": (RECORDER_NOTES, 'FROZEN_FILES = ("load.py", "counting.py", "rates.py", "record.py")', 'FROZEN_FILES = ("load.py", "counting.py", "record.py")'),
    "recorder: a null gate read as reached": (RECORDER_NOTES, "    return NOT_REACHED if gate is None else gate\n", "    return gate\n"),
    "recorder: a sign's pass misread": (RECORDER_NOTES, 'lift.get("passes")', 'lift.get("clears_floor")'),
    "recorder: the re-test named when no sign passed": (RECORDER_NOTES, "(FOLLOW_ONS if any(passes.values()) else NONE_PASSED)", "FOLLOW_ONS"),
    "recorder: the gate email gives the count": (RECORDER_NOTES, 'f"The nightly record has reached the gate of the sign test. The gate: {gate_at}.",', 'f"The nightly record has reached the gate of the sign test. The gate: {gate_at}. Cancelled in the row: {doc[\'row_cancelled\']}.",'),
    "recorder: version check removed": (RECORDER_FROZEN, "    if found != (1, 0):\n", "    if False:\n"),
    "recorder: delete markers ignored": (RECORDER_FROZEN, "    found = (len(listed.versions), len(listed.delete_markers))\n", "    found = (len(listed.versions), 0)\n"),
    "recorder: version id not compared": (RECORDER_FROZEN, "    if version_id != listed.versions[0]:\n", "    if False:\n"),
    "recorder: a missing current object read as no result": (RECORDER_FROZEN, "    if current is None:\n        raise StoredResultError(", "    if current is None:\n        return None\n        raise StoredResultError("),
    "recorder: stored result placed at the wrong path": (RECORDER_FROZEN, "        (folder / RESULT).write_bytes(stored)\n", '        (folder / "stored.json").write_bytes(stored)\n'),
    "recorder: an extra argument": (RECORDER_FROZEN, 'record_main(["--model", str(model_dir), "--out", str(out_dir)])', 'record_main(["--model", str(model_dir), "--out", str(out_dir), "--retest", "S1"])'),
    "recorder: folders not made absolute": (RECORDER_FROZEN, "    model_dir, out_dir, work = model_dir.resolve(), out_dir.resolve(), work.resolve()\n", ""),
    "recorder: work folder not the current folder": (RECORDER_FROZEN, "    os.chdir(work)  #", "    #"),
    "recorder: current folder not restored": (RECORDER_FROZEN, "        os.chdir(here)\n", "        pass\n"),
    "recorder: exit code ignored": (RECORDER_FROZEN, "    if type(code) is not int or code not in (0, 1):", "    if False:"),
    "recorder: exit 1 a failure": (RECORDER_FROZEN, "code not in (0, 1):", "code != 0:"),
    "recorder: SystemExit not caught": (RECORDER_FROZEN, "    except SystemExit as stop:", "    except Exception as stop:"),
    "recorder: progress not read as JSON": (RECORDER_FROZEN, '        json.loads(progress.decode("utf-8"))\n', '        progress.decode("utf-8")\n'),
    "recorder: tonight's result not compared with its progress": (RECORDER_FROZEN, "    if wrote and result != progress:\n", "    if False:\n"),
    "recorder: text read from result.json": (RECORDER_FROZEN, "        progress = (folder / PROGRESS).read_bytes()\n", "        progress = (folder / (RESULT if (folder / RESULT).exists() else PROGRESS)).read_bytes()\n"),
    # the stored result's two checks, added after the build: each removed, then each loosened
    "recorder: a removed result taken as none": (RECORDER_REMOVED, "        if records.versions(GATE_MARKER).versions:\n", "        if False:\n"),
    "recorder: the gate's marker read as its current object": (RECORDER_MARKER_HIDDEN, "records.versions(GATE_MARKER).versions", "records.read_current(GATE_MARKER) is not None"),
    "recorder: a delete marker taken as the gate's marker": (RECORDER_MARKER_GONE, "records.versions(GATE_MARKER).versions", "any(records.versions(GATE_MARKER))"),
    "recorder: the night's labels not checked": (RECORDER_UNLABELLED, "    _check_labels(records, current)\n", ""),
    "recorder: an empty label taken": (RECORDER_FROZEN, "isinstance(metadata.get(label), str) and metadata[label]", "isinstance(metadata.get(label), str)"),
    "recorder: a label that is not text taken": (RECORDER_FROZEN, "isinstance(metadata.get(label), str) and metadata[label]", "metadata.get(label)"),
    "recorder: a note the bucket does not hold taken": (RECORDER_FROZEN, "note.startswith(NIGHTS) and records.versions(note).versions", "note.startswith(NIGHTS)"),
    "recorder: a note outside the nights taken": (RECORDER_FROZEN, "note.startswith(NIGHTS) and records.versions(note).versions", "records.versions(note).versions"),
    "recorder: a note matched by prefix": (RECORDER_FROZEN, "note.startswith(NIGHTS) and records.versions(note).versions", "note.startswith(NIGHTS) and records.list(note)"),
    "recorder: S3 metadata not read": (RECORDER_BUCKET, 'dict(obj.get("Metadata", {}))', "{}"),
    "recorder: memory metadata not given back": (RECORDER_ROUND_TRIP, "Current(current.body, current.version_id, dict(current.metadata))", "Current(current.body, current.version_id, {})"),
    "recorder: memory delete for good leaves a marker": (RECORDER_BUCKET, "        if kept:\n            self.history[key] = kept\n        else:\n            del self.history[key]\n", '        self.history[key] = kept + [Version(f"v{next(self._ids)}", None, None, {})]\n'),
    "recorder: no note": (RECORDER_HANDLER, "        records.put_locked(note, body, until)\n", ""),
    "recorder: note put unlocked": (RECORDER_HANDLER, "records.put_locked(note, body, until)", "records.put_new(note, body)"),
    "recorder: a taken note key swallowed": (RECORDER_HANDLER, "        records.put_locked(note, body, until)\n", "        try:\n            records.put_locked(note, body, until)\n        except Exception:\n            pass\n"),
    "recorder: the stored result not checked": (RECORDER_HANDLER, "        stored = frozen.read_stored(records)\n", "        stored = None\n"),
    "recorder: fingerprint guard not called": (RECORDER_HANDLER, "        source.check_code(manifest, own)\n", ""),
    "recorder: a note on a dry run": (RECORDER_HANDLER, "        records.put_new(dry_run, ", '        records.put_locked(notes.note_key(now), b"{}", retain_until(now))\n        records.put_new(dry_run, '),
    "recorder: dry run stores a result": (RECORDER_HANDLER, "        records.put_new(dry_run, ", "        if ran.wrote_result:\n            records.put_locked(RESULT_KEY, ran.result, retain_until(now))\n        records.put_new(dry_run, "),
    "recorder: result stored when one was copied in": (RECORDER_HANDLER, "        if stored is None and ran.wrote_result:", "        if ran.result is not None:"),
    "recorder: result stored before the note": (RECORDER_HANDLER, '        records.put_locked(note, body, until)\n        if stored is None and ran.wrote_result:  # the gate, reached tonight: the first result, stored once\n            version = records.put_locked(RESULT_KEY, ran.result, until,\n                                         {"note": note, "model-build-id": build_id, "commit": cfg.commit})\n            stored, result = frozen.Stored(ran.result, version), "stored tonight"\n', '        if stored is None and ran.wrote_result:  # the gate, reached tonight: the first result, stored once\n            version = records.put_locked(RESULT_KEY, ran.result, until,\n                                         {"note": note, "model-build-id": build_id, "commit": cfg.commit})\n            stored, result = frozen.Stored(ran.result, version), "stored tonight"\n        records.put_locked(note, body, until)\n'),
    "recorder: result put unlocked": (RECORDER_HANDLER, '            version = records.put_locked(RESULT_KEY, ran.result, until,\n                                         {"note": note, "model-build-id": build_id, "commit": cfg.commit})\n', "            version = records.put_new(RESULT_KEY, ran.result)\n"),
    "recorder: a raced result put swallowed": (RECORDER_HANDLER, '            version = records.put_locked(RESULT_KEY, ran.result, until,\n                                         {"note": note, "model-build-id": build_id, "commit": cfg.commit})\n', '            try:\n                version = records.put_locked(RESULT_KEY, ran.result, until,\n                                             {"note": note, "model-build-id": build_id, "commit": cfg.commit})\n            except Exception:\n                version = "unknown"\n'),
    "recorder: a gate email with no result stored": (RECORDER_HANDLER, "            version = records.put_locked(RESULT_KEY, ran.result, until,\n", '            mailer(*notes.gate_email(ran.result, records.name, "not yet stored", note, build_id))\n            version = records.put_locked(RESULT_KEY, ran.result, until,\n'),
    "recorder: an exit of 1 with no stored result taken": (RECORDER_HANDLER, "    if ran.exit_code == 1 and stored is None:", "    if False:"),
    "recorder: a differing night failed": (RECORDER_HANDLER, "    return summary | _measured(seconds, started, runtime, work, disk.peak, own, code), untold\n", '    return summary | _measured(seconds, started, runtime, work, disk.peak, own, code), untold + ["a run that differs"] * (ran.exit_code == 1)\n'),
    "recorder: an email every differing night": (RECORDER_HANDLER, "        if records.read_current(marker) is None:\n", "        if True:\n"),
    "recorder: marker before the send": (RECORDER_HANDLER, "        try:\n            mailer(*message)\n", "        records.put_new(marker, notes.marker_body(now, note))\n        try:\n            mailer(*message)\n"),
    "recorder: a failed send swallowed": (RECORDER_HANDLER, '            failed.append((name, f"{type(err).__name__}: {err}"))\n', "            pass\n"),
    "recorder: subscription check removed": (RECORDER_HANDLER, "    if not count:\n", "    if False:\n"),
    "recorder: subscriptions checked before the files are stored": (RECORDER_HANDLER, "\n    seconds: dict[str, float] = {}\n", "\n    if not count:\n        raise NotTold(NO_SUBSCRIPTION)\n    seconds: dict[str, float] = {}\n"),
    "recorder: an unreadable count stops the night before the files": (RECORDER_UNREAD, '    try:\n        count, unread = subscriptions(), ""\n    except Exception as err:  # noqa: BLE001 - taken as zero: the files are stored first, then the night fails (call 9)\n', '    count, unread = subscriptions(), ""\n    if False:\n'),
    "recorder: an unreadable count passes a dry run": (RECORDER_UNREAD_DRY_RUN, '        if mode == "dry_run":  # the deploy\'s first run in AWS: a count it cannot read is the deploy\'s to fix\n            raise\n', ""),
    "recorder: zero read as a count": (RECORDER_HANDLER, "    if not count:\n", "    if count is None:\n"),
    "recorder: a count in the summary": (RECORDER_HANDLER, '            "subscriptions_confirmed": count}\n', '            "subscriptions_confirmed": count, "row_cancelled": json.loads(ran.progress)["row_cancelled"]}\n'),
    "recorder: work folder not emptied first": (RECORDER_HANDLER, "    if work.exists():\n        shutil.rmtree(work)\n    work.mkdir(parents=True)\n", "    work.mkdir(parents=True, exist_ok=True)\n"),
    "recorder: drill after the reads": (RECORDER_HANDLER, '    if mode == "drill":\n', '    if source.read_pointer(models) and frozen.read_stored(records) is None and mode == "drill":\n'),
    "recorder: no start ping": (RECORDER_HANDLER, '    pinger(f"{url}/start" if url else "", "")\n', ""),
    "recorder: no reason in the fail ping": (RECORDER_HANDLER, 'pinger(f"{url}/fail" if url else "", f"{type(err).__name__}: {err}")', 'pinger(f"{url}/fail" if url else "", "")'),
    "recorder: summary not sent": (RECORDER_HANDLER, "        pinger(url, line)\n", '        pinger(url, "")\n'),
    "recorder: extensions not checked": (RECORDER_HANDLER, "    if found:\n        raise ExtensionError", "    if False:\n        raise ExtensionError"),
    "recorder: imports timeline.counting": (RECORDER_HANDLER, "import timeline.record\n", "import timeline.counting\nimport timeline.record\n"),
    "recorder: reads COUNTING_START": (RECORDER_HANDLER, 'WORK_DIR = Path("/tmp/record")  #', 'STARTS = timeline.record.COUNTING_START\nWORK_DIR = Path("/tmp/record")  #'),
    "recorder test: the guard accepts an aliased frozen import": (RECORDER_HANDLER_GUARD, '    bad += [f"imports {name} under another name" for name in aliased(tree)]\n', ""),
    # the record stack: no other bucket and no CloudFront; nothing deletes, bypasses retention, reads an older version
    # or changes the bucket; the design's table; the locked writes under the tag; the bucket locked, versioned, private,
    # kept and never expired; no export; the start after the model's end; off by default, no retries, one run at a time,
    # its memory, the layer's zone data and the email address hidden; the layer's pins and the folder's own samconfig.toml
    "record stack: the archive readable": (RECORD_STACK, '                - !Sub "arn:aws:s3:::${ModelBucketName}/models/*"\n', '                - !Sub "arn:aws:s3:::${ModelBucketName}/models/*"\n                - "arn:aws:s3:::flights-archive-archivebucket-onpwo5ns74tw/*"\n'),
    "record stack: the site writable": (RECORD_STACK, '              Resource: !Sub "${RecordBucket.Arn}/dry-run/*"\n', '              Resource:\n                - !Sub "${RecordBucket.Arn}/dry-run/*"\n                - "arn:aws:s3:::flights-archive-site-sitebucket-abc/*"\n'),
    "record stack: a CloudFront permission": (RECORD_STACK, "                - sns:Publish\n                - sns:GetTopicAttributes\n", "                - sns:Publish\n                - sns:GetTopicAttributes\n                - cloudfront:CreateInvalidation\n"),
    "record stack: notes deletable": (RECORD_STACK, "                - s3:PutObject\n                - s3:PutObjectRetention\n", "                - s3:PutObject\n                - s3:PutObjectRetention\n                - s3:DeleteObject\n"),
    "record stack: retention bypassable": (RECORD_STACK, "                - s3:PutObject\n                - s3:PutObjectRetention\n", "                - s3:PutObject\n                - s3:PutObjectRetention\n                - s3:BypassGovernanceRetention\n"),
    "record stack: a version readable": (RECORD_STACK, "            - Sid: ReadTheResult\n              Effect: Allow\n              Action: s3:GetObject\n", "            - Sid: ReadTheResult\n              Effect: Allow\n              Action:\n                - s3:GetObject\n                - s3:GetObjectVersion\n"),
    "record stack: versioning changeable": (RECORD_STACK, "              Action: s3:ListBucketVersions\n", "              Action:\n                - s3:ListBucketVersions\n                - s3:PutBucketVersioning\n"),
    "record stack: no version listing": (RECORD_STACK, "            - Sid: ListTheVersions\n              Effect: Allow\n              Action: s3:ListBucketVersions\n              Resource: !GetAtt RecordBucket.Arn\n", ""),
    "record stack: no lock permission": (RECORD_STACK, "                - s3:PutObject\n                - s3:PutObjectRetention\n", "                - s3:PutObject\n"),
    "record stack: the result's key not the tag's": (RECORD_STACK, 'Resource: !Sub "${RecordBucket.Arn}/record-v1/result.json"', 'Resource: !Sub "${RecordBucket.Arn}/result.json"'),
    "record stack: Object Lock off": (RECORD_STACK, "      ObjectLockEnabled: true\n", "      ObjectLockEnabled: false\n"),
    "record stack: versioning suspended": (RECORD_STACK, "      VersioningConfiguration:\n        Status: Enabled\n", "      VersioningConfiguration:\n        Status: Suspended\n"),
    "record stack: a default retention": (RECORD_STACK, "      ObjectLockEnabled: true\n", "      ObjectLockEnabled: true\n      ObjectLockConfiguration:\n        ObjectLockEnabled: Enabled\n        Rule:\n          DefaultRetention:\n            Mode: GOVERNANCE\n            Days: 3650\n"),
    "record stack: bucket public": (RECORD_STACK, "        BlockPublicPolicy: true\n", "        BlockPublicPolicy: false\n"),
    "record stack: bucket deleted with the stack": (RECORD_STACK, "    DeletionPolicy: Retain\n", "    DeletionPolicy: Delete\n"),
    "record stack: bucket expires": (RECORD_STACK, "      BucketEncryption:\n", "      LifecycleConfiguration:\n        Rules:\n          - Id: expire-after-a-year\n            Status: Enabled\n            ExpirationInDays: 365\n      BucketEncryption:\n"),
    "record stack: an exported output": (RECORD_STACK, "  RecordTopicArn:\n    Value: !Ref RecordTopic\n", "  RecordTopicArn:\n    Value: !Ref RecordTopic\n    Export:\n      Name: flights-archive-record-topic\n"),
    "record stack: starts at 01:50": (RECORD_STACK, "ScheduleExpression: cron(20 2 * * ? *)", "ScheduleExpression: cron(50 1 * * ? *)"),
    "record stack: schedule on by default": (RECORD_STACK, "    Default: DISABLED\n", "    Default: ENABLED\n"),
    "record stack: function retries": (RECORD_STACK, "      EventInvokeConfig:\n        MaximumRetryAttempts: 0\n", "      EventInvokeConfig:\n        MaximumRetryAttempts: 2\n"),
    "record stack: schedule retries": (RECORD_STACK, "            RetryPolicy:\n              MaximumRetryAttempts: 0\n", "            RetryPolicy:\n              MaximumRetryAttempts: 2\n"),
    "record stack: more than one run at a time": (RECORD_STACK, "      ReservedConcurrentExecutions: 1\n", "      ReservedConcurrentExecutions: 2\n"),
    "record stack: memory 1024": (RECORD_STACK, "      MemorySize: 3008\n", "      MemorySize: 1024\n"),
    "record stack: system zone data": (RECORD_STACK, '          PYTHONTZPATH: ""\n', ""),
    "record stack: email address shown": (RECORD_STACK, "  AlertEmail:\n    Type: String\n    NoEcho: true\n", "  AlertEmail:\n    Type: String\n"),
    "record layer: another DuckDB": (RECORD_LAYER, "duckdb==1.5.6", "duckdb==1.5.5"),
    "record layer: tzdata unpinned": (RECORD_LAYER, "tzdata==2026.5", "tzdata>=2026.5"),
    "record samconfig: aimed at the publish stack": (RECORD_SAMCONFIG, 'stack_name = "flights-archive-record"', 'stack_name = "flights-archive-publish"'),
    # the record stack's deploy script: the publish script's breaks, less the site bucket's (it reads none), then the
    # tag guard's: removed, narrowed, a branch read as the tag, run only after the identity check, not run again
    "deploy record: identity not checked": (DEPLOY_RECORD, 'if [ "$who" != "$EXPECTED" ]; then', "if false; then"),
    "deploy record: stack not named": (DEPLOY_RECORD, 'template.yaml --stack-name "$STACK"', "template.yaml"),
    "deploy record: build folder not named": (DEPLOY_RECORD, " --build-dir .aws-sam/build", ""),
    "deploy record: commit not HEAD's": (DEPLOY_RECORD, 'commit=$(git -C "$ROOT" rev-parse HEAD)', 'commit=$(git -C "$ROOT" rev-parse HEAD~0^{tree})'),
    "deploy record: any argument accepted": (DEPLOY_RECORD, '  *) echo "give the schedule\'s state, DISABLED or ENABLED, and nothing else; nothing deployed" >&2; exit 1 ;;', "  *) state=${1:-DISABLED} ;;"),
    "deploy record: no argument taken as DISABLED": (DEPLOY_RECORD, "  1:DISABLED | 1:ENABLED) state=$1 ;;", "  0: | 1:DISABLED | 1:ENABLED) state=${1:-DISABLED} ;;"),
    "deploy record: the stack name check removed": (DEPLOY_RECORD, 'if ! grep -qsxF "stack_name = \\"$STACK\\"" "$FOLDER/samconfig.toml"; then', "if false; then"),
    "deploy record: changes no commit holds accepted": (DEPLOY_RECORD, 'if [ -n "$changes" ]; then', "if false; then"),
    "deploy record: a tree git cannot read accepted": (DEPLOY_RECORD, 'if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal); then', 'if ! changes=$(git -C "$ROOT" status --porcelain --untracked-files=normal 2>/dev/null || true); then'),
    "deploy record: ignored files counted as changes": (DEPLOY_RECORD, "--untracked-files=normal); then", "--untracked-files=normal --ignored); then"),
    "deploy record: git's setting for new files followed": (DEPLOY_RECORD, " status --porcelain --untracked-files=normal)", " status --porcelain)"),
    "deploy record: the tree checked only after the identity check": (DEPLOY_RECORD, "\nclean_tree\nfrozen_as_tagged\nwho=$(", "\nfrozen_as_tagged\nwho=$("),
    "deploy record: the tree not checked again before the commit is read": (DEPLOY_RECORD, "clean_tree  # again: the tree may have changed while the prompts waited\n", ""),
    "deploy record: the starting folder's tree checked": (DEPLOY_RECORD, 'git -C "$ROOT" status', "git status"),
    "deploy record: model bucket not checked": (DEPLOY_RECORD, "  flights-archive-model-modelbucket-?*) ;;", "  *) ;;"),
    "deploy record: any ping address accepted": (DEPLOY_RECORD, "  https://hc-ping.com/?*) ;;", "  *) ;;"),
    "deploy record: a bare ping address accepted": (DEPLOY_RECORD, "  https://hc-ping.com/?*) ;;", "  https://hc-ping.com/*) ;;"),
    "deploy record: the ping address printed": (DEPLOY_RECORD, "  https://hc-ping.com/?*) ;;", '  https://hc-ping.com/?*) echo "ping address: $url" ;;'),
    "deploy record: ping address with a space accepted": (DEPLOY_RECORD, '  *[[:space:]]*) echo "the ping address has a space in it; nothing deployed" >&2; exit 1 ;;\n', ""),
    "deploy record: any email accepted": (DEPLOY_RECORD, '  *) echo "the email address is not of the form name@domain.tld; nothing deployed" >&2; exit 1 ;;', "  *) ;;"),
    "deploy record: an email with a space accepted": (DEPLOY_RECORD, '  *[[:space:]]*) echo "the email address has a space in it; nothing deployed" >&2; exit 1 ;;\n', ""),
    "deploy record: the email printed": (DEPLOY_RECORD, "  ?*@?*.?*) ;;", '  ?*@?*.?*) echo "email address: $email" ;;'),
    "deploy record: run where it was started": (DEPLOY_RECORD, 'cd "$FOLDER"\n', ""),
    "deploy record: the address echoed at a terminal": (DEPLOY_RECORD, "  stty -echo\n", ""),
    "deploy record: echo left off after an interrupt": (DEPLOY_RECORD, "  trap 'stty echo' EXIT\n", ""),
    "deploy record: echo off through the email and sam deploy's confirmation": (DEPLOY_RECORD, "  stty echo\n", ""),
    "deploy record: the end of input taken as Enter for the ping address": (DEPLOY_RECORD, "read -r url || url=${url:-none}", "read -r url || true"),
    "deploy record: the ping address's last line without a newline refused": (DEPLOY_RECORD, "url=${url:-none}", "url=none"),
    "deploy record: Enter for the ping address accepted with nothing to keep": (DEPLOY_RECORD, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', 'if [ -z "$url" ]; then'),
    "deploy record: the ping address typed over a kept one not checked": (DEPLOY_RECORD, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', 'if [ -n "$keep_url" ]; then'),
    "deploy record: Enter for the ping address refused": (DEPLOY_RECORD, 'if [ -n "$keep_url" ] && [ -z "$url" ]; then', "if false; then"),
    "deploy record: the ping address kept passed empty": (DEPLOY_RECORD, 'if [ -n "$url" ]; then set --', "if true; then set --"),
    "deploy record: Enter offered for the ping address on another key": (DEPLOY_RECORD, "if has_parameter HealthcheckUrl; then", "if has_parameter AlertEmail; then"),
    "deploy record: a failed question about the ping address ends the script": (DEPLOY_RECORD, "if has_parameter HealthcheckUrl; then keep_url=' (Enter keeps the current one)'; fi\n", "has_parameter HealthcheckUrl\nkeep_url=' (Enter keeps the current one)'\n"),
    "deploy record: Enter always offered for the ping address": (DEPLOY_RECORD, "%s: ' \"$keep_url\"", "%s: ' ' (Enter keeps the current one)'"),
    "deploy record: the ping address kept without a word": (DEPLOY_RECORD, '  echo "keeping the current ping address" >&2\n', "  :\n"),
    "deploy record: the end of input taken as Enter for the email address": (DEPLOY_RECORD, "read -r email || email=${email:-none}", "read -r email || true"),
    "deploy record: the email address's last line without a newline refused": (DEPLOY_RECORD, "email=${email:-none}", "email=none"),
    "deploy record: Enter for the email address accepted with nothing to keep": (DEPLOY_RECORD, 'if [ -n "$keep_email" ] && [ -z "$email" ]; then', 'if [ -z "$email" ]; then'),
    "deploy record: the email address typed over a kept one not checked": (DEPLOY_RECORD, 'if [ -n "$keep_email" ] && [ -z "$email" ]; then', 'if [ -n "$keep_email" ]; then'),
    "deploy record: Enter for the email address refused": (DEPLOY_RECORD, 'if [ -n "$keep_email" ] && [ -z "$email" ]; then', "if false; then"),
    "deploy record: the email address kept passed empty": (DEPLOY_RECORD, 'if [ -n "$email" ]; then set --', "if true; then set --"),
    "deploy record: Enter offered for the email address on another key": (DEPLOY_RECORD, "if has_parameter AlertEmail; then", "if has_parameter HealthcheckUrl; then"),
    "deploy record: a failed question about the email address ends the script": (DEPLOY_RECORD, "if has_parameter AlertEmail; then keep_email=' (Enter keeps the current one)'; fi\n", "has_parameter AlertEmail\nkeep_email=' (Enter keeps the current one)'\n"),
    "deploy record: Enter always offered for the email address": (DEPLOY_RECORD, '%s: " "$keep_email"', "%s: \" ' (Enter keeps the current one)'"),
    "deploy record: the email address kept without a word": (DEPLOY_RECORD, '  echo "keeping the current email address" >&2\n', "  :\n"),
    "deploy record: a call that failed taken as one to keep": (DEPLOY_RECORD, '2>/dev/null) && [ "$key" = "$1" ]', '2>/dev/null); [ "$key" = "$1" ]'),
    "deploy record: a stack without the parameter taken as one to keep": (DEPLOY_RECORD, ' && [ "$key" = "$1" ]', ""),
    "deploy record: a stack with no parameters at all taken as one to keep": (DEPLOY_RECORD, '[ "$key" = "$1" ]', '[ -n "$key" ]'),
    "deploy record: no reason given for Enter refused at the ping address": (DEPLOY_RECORD, '    "") echo "no ping address typed', '    "-") echo "no ping address typed'),
    "deploy record: no reason given for Enter refused at the email address": (DEPLOY_RECORD, '    "") echo "no email address typed', '    "-") echo "no email address typed'),
    "deploy record: aws's error for a missing stack shown": (DEPLOY_RECORD, " 2>/dev/null)", ")"),
    "deploy record: the value asked for, not the key": (DEPLOY_RECORD, "'$1'].ParameterKey\"", "'$1'].ParameterValue\""),
    "deploy record: the tag check removed": (DEPLOY_RECORD, 'if ! git -C "$ROOT" diff --quiet "refs/tags/$TAG" -- \\\n    src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py; then', "if false; then"),
    "deploy record: the tag check narrowed to three files": (DEPLOY_RECORD, " src/timeline/rates.py", ""),
    "deploy record: a branch named like the tag accepted": (DEPLOY_RECORD, '"refs/tags/$TAG"', '"$TAG"'),
    "deploy record: the tag checked only after the identity check": (DEPLOY_RECORD, '\nfrozen_as_tagged\nwho=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text)\n', '\nwho=$(aws sts get-caller-identity --profile "$PROFILE" --query Arn --output text)\nfrozen_as_tagged\n'),
    "deploy record: the tag not checked again before the commit is read": (DEPLOY_RECORD, "frozen_as_tagged  # again: a commit made meanwhile leaves the tree clean, so only this sees a change to the four\n", ""),
    "record check: text not compared": (RECORD_CHECK, "    if theirs != ran.progress:\n", "    if False:\n"),
    "record check: exit 0 on a difference": (RECORD_CHECK, "    return 1 if lines else 0\n", "    return 0\n"),
    "record check: exit code not compared": (RECORD_CHECK, '    if doc["exit_code"] != ran.exit_code:\n', "    if False:\n"),
    "record check: recorder code not compared": (RECORD_CHECK, '    if RECORDER_SHA256 != code["recorder_sha256"]:\n', "    if False:\n"),
    "record check: frozen files not compared": (RECORD_CHECK, "        if ours != theirs:\n", "        if False:\n"),
    "record check: model code not compared": (RECORD_CHECK, '    if own_model != doc["model"]["model_fingerprint"]:\n', "    if False:\n"),
    "record check: stored result not placed": (RECORD_CHECK, '            ran = call(record_main, work / "model", work / "mac", work, stored)\n', '            ran = call(record_main, work / "model", work / "mac", work, None)\n'),
    "record check: stored result's hash not checked": (RECORD_CHECK, '    if _sha256(body) != found["sha256"]:\n', "    if False:\n"),
    "record check: the text printed": (RECORD_CHECK, '    print(f"text SHA-256: lambda {_sha256(theirs)}, mac {_sha256(ran.progress)}")\n', '    print(ran.progress.decode("utf-8"))\n    print(f"text SHA-256: lambda {_sha256(theirs)}, mac {_sha256(ran.progress)}")\n'),
    "record check: the frozen code's lines printed": (RECORD_CHECK, "        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):\n", "        with contextlib.nullcontext():\n"),
    # the lines on each side's Python and zone data and on the stored result: each side's own, and never a judge
    "record check: the Mac's Python printed as the function's": (RECORD_CHECK, "mac {platform.python_version()}", "mac {ran['python']}"),
    "record check: the function's Python printed as the Mac's": (RECORD_CHECK, "python: lambda {ran['python']}", "python: lambda {platform.python_version()}"),
    "record check: the Mac's tzdata printed as the function's": (RECORD_CHECK, "mac {_tzdata(tzdata_version())}", "mac {_tzdata(ran['tzdata'])}"),
    "record check: the function's tzdata printed as the Mac's": (RECORD_CHECK, "tzdata: lambda {_tzdata(ran['tzdata'])}", "tzdata: lambda {_tzdata(tzdata_version())}"),
    "record check: no tzdata printed as None": (RECORD_CHECK, '"not installed" if version is None else version', "str(version)"),
    "record check: the Mac's zone path left out": (RECORD_CHECK, '        f"zone path: mac {json.dumps(list(zoneinfo.TZPATH))}, read before the tzdata package; the dry run\'s note holds "\n        "none (its summary\'s tzpath does)",\n', ""),
    "record check: a stored result printed as none": (RECORD_CHECK, '        "stored result: none" if found is None else\n', '        "stored result: none" if True else\n'),
    "record check: another Python a difference": (RECORD_CHECK, '    if doc["exit_code"] != ran.exit_code:\n', '    if doc["code"]["python"] != platform.python_version():\n        lines.append("python differs")\n    if doc["exit_code"] != ran.exit_code:\n'),
    # the past nights' weather, and the count that sets the limits
    "past weather: no pace": (PAST_WEATHER, "        self.free = now + PACE_S\n", "        self.free = now\n"),
    "past weather: calls without the go": (PAST_WEATHER, "        if not args.go:\n", "        if False:\n"),
    "past weather: goes on after a refusal": (PAST_WEATHER, "            return Asked(replies, faults, (code, why))\n", "            faults[code] = why\n            continue\n"),
    "past weather: a refusal's reason left out": (PAST_WEATHER, "asking for {code}: {why}\\n", "asking for {code}\\n"),
    "past weather: a failed night written": (PAST_WEATHER, "        if read.failed:\n", "        if False:\n"),
    "past weather: a night's file written in place": (PAST_WEATHER, "        part.write_bytes(body)\n        part.replace(path)\n", "        path.write_bytes(body)\n"),
    "past weather: a night on disk asked for again": (PAST_WEATHER, "        if run in on_disk:\n", "        if False:\n"),
    "past weather: past the day's limit": (PAST_WEATHER, "        if calls + len(night.airports) > DAY_CALLS:\n", "        if calls > DAY_CALLS:\n"),
    "past weather: every night asks for the last list's airports": (PAST_WEATHER, "datetime.combine(night, weather.BOARD))", "last)"),
    "past weather: an airport with no position asked for": (PAST_WEATHER, "tuple(code for code in codes if code in POSITIONS)", "tuple(codes)"),
    "past weather: --since not read": (PAST_WEATHER, "    first = max(FIRST, since)\n", "    first = FIRST\n"),
    "past weather: uploads without the go": (PAST_WEATHER, "    if not go:\n", "    if False:\n"),
    "past weather: uploads to any bucket": (PAST_WEATHER, "    if bucket.read(STATE_KEY) is None:\n", "    if False:\n"),
    "past weather: a file that cannot be read uploaded": (PAST_WEATHER, "[night.run for night in night_files(folder)]", "folder.weather_runs()"),
    "past weather: a damaged file taken for a night on disk": (PAST_WEATHER, "[night.run for night in night_files(Folder(args.out))]", "Folder(args.out).weather_runs()"),
    "past weather: a lost night asked to its end": (PAST_WEATHER, "        if code == weather.HOME and code not in read_weather(_body(night, replies)).arrived:\n", "        if False:\n"),
    "past weather: goes on when nobody answers": (PAST_WEATHER, "        if len(silent) == LOST_NIGHTS:\n", "        if False:\n"),
    "past weather: failed nights apart end the run": (PAST_WEATHER, "            silent.clear()\n", ""),
    "past weather: runs with no weather in them called no answer": (PAST_WEATHER, " if any(silent)\n", " if True\n"),
    "past weather: the nights that failed before left out": (PAST_WEATHER, 'if failed else "")', 'if False else "")'),
    "past weather: the folder made after the first calls": (PAST_WEATHER, "        (args.out / WEATHER).mkdir(parents=True, exist_ok=True)  # a folder that cannot be made costs no call\n", ""),
    "limits: 1 in 5 itself is above": (WEATHER_LIMITS, "5 * self.flagged > self.flights", "5 * self.flagged >= self.flights"),
    "limits: every airport steps at once": (WEATHER_LIMITS, "        limits = limits._replace(**{field: getattr(limits, field) + by})\n", "        for _ in high:\n            limits = limits._replace(**{field: getattr(limits, field) + by})\n"),
    "limits: a fourth step": (WEATHER_LIMITS, " == MOST_STEPS:\n", " == MOST_STEPS + 1:\n"),
    "limits: airports under 20 flights counted": (WEATHER_LIMITS, "        if len(known) >= LEAST:\n", "        if known:\n"),
    "limits: weather not known counted as good": (WEATHER_LIMITS, "[bad for plane in own if (bad := weather.reads(plane.hours, plane.due, limits)) is not None]", "[bool(weather.reads(plane.hours, plane.due, limits)) for plane in own]"),
    "limits: a tie takes snow": (WEATHER_LIMITS, "max(STEPS, key", "max(reversed(STEPS), key"),
    "limits: the lowest share goes first": (WEATHER_LIMITS, "        airport = high[0]\n", "        airport = high[-1]\n"),
    "limits: a flight's result read": (WEATHER_LIMITS, '[replace(f, closed=True, result="operated")\n', "[f\n"),
    "limits: every flight read by the newest run": (WEATHER_LIMITS, "weathers.get(weather.run_of(weather.night_of(c.t)))", "weathers.get(max(weathers))"),
    "limits: a filler not named": (WEATHER_LIMITS, "            if filler is not None and max(known) > filler:\n", "            if False:\n"),
    # the weather fetch
    "forecast: calls go on after a refusal": (OPEN_METEO, "        if refusals:\n", "        if False:\n"),
    "forecast: a refusal asked again": (OPEN_METEO, "            reply = get(url(position, run), min(CALL_S, seconds))\n", "            reply = get(url(position, run), min(CALL_S, seconds))\n            if refusal(reply) is not None:\n                reply = get(url(position, run), min(CALL_S, seconds))\n"),
    "forecast: a 404 is not a refusal": (OPEN_METEO, "    if 400 <= reply.status <= 499:\n", "    if 400 <= reply.status <= 499 and reply.status != 404:\n"),
    "forecast: no total limit": (OPEN_METEO, "        seconds = TOTAL_S - (clock() - start)\n", "        seconds = TOTAL_S\n"),
    "forecast: a call that hangs waited for": (OPEN_METEO, "for _, future in calls], timeout=TOTAL_S)", "for _, future in calls])"),
    "forecast: a call that hangs left for the next one": (OPEN_METEO, "            reply = get(url(position, run), min(CALL_S, seconds))\n", "            reply = ThreadPoolExecutor().submit(get, url(position, run), min(CALL_S, seconds)).result(CALL_S)\n"),
    "forecast: the whole fetch back to 90 seconds": (OPEN_METEO, "TOTAL_S, CALL_S = 300, 10 ", "TOTAL_S, CALL_S = 90, 10 "),
    "forecast: several calls to the service at once": (OPEN_METEO, "ThreadPoolExecutor(max_workers=1)", "ThreadPoolExecutor(max_workers=8)"),
    "forecast: redirects followed": (OPEN_METEO, "_OPENER = urllib.request.OpenerDirector()\n", "_OPENER = urllib.request.build_opener()\n"),
    "forecast: Ben Gurion not first": (OPEN_METEO, "for code, position in places]", "for code, position in reversed(places)]"),
    "forecast: one lost airport ends the fetch": (OPEN_METEO, "            return None, f\"{type(err).__name__}: {str(err)[:SHOWN]}\"\n", "            refusals.append(f\"{type(err).__name__}: {str(err)[:SHOWN]}\")\n            return None, refusals[0]\n"),
    "forecast: a nested refusal stops the night": (OPEN_METEO, "    except (ValueError, RecursionError):", "    except ValueError:"),
    "forecast: a slow refusal read to its end": (OPEN_METEO, "            ends = min(ends, time.monotonic() + REFUSED_S)\n", "            pass\n"),
    # the forecast's weights learned
    "learn: the end's records": (LEARN, "    shown = [p for p in facts if p.at <= board]\n", "    shown = list(facts)\n"),
    "learn: the 01:30 list itself left out": (LEARN, "if p.at <= board]", "if p.at < board]"),
    "learn: the last list that showed it flown": (LEARN, "min((s.from_at for fid in f.numbers", "max((s.from_at for fid in f.numbers"),
    "learn: a flight that never flew in a record": (LEARN, "for f in flights_ if f.result == \"operated\"]", "for f in flights_]"),
    "learn: airport's share not closed": (LEARN, "_rate(p for p in closed if p.flight.key[0] == d)", "_rate(p for p in shown if p.flight.key[0] == d)"),
    "learn: the airport's share takes flights not shown yet": (LEARN, "    closed = [p for p in shown if", "    closed = [p for p in facts if"),
    "learn: the model's airline both ways": (LEARN, "[((p.flight.airline, p.flight.key[0]), p.y) for p in held]", "[((p.flight.airline, d), p.y) for p in held for d in \"DA\"]"),
    "learn: the day's own night": (LEARN, "weather.night_of(c.t)", "c.t.date()"),
    "learn: a flight not in the 24-hour row scored": (LEARN, "if c.h == ROW and c.flight.key in facts:", "if c.h == 12 and c.flight.key in facts:"),
    "learn: a flight scored by its partner's number": (LEARN, "lead = blend.lead(c.flight, by_id)", "lead = by_id[c.flight.numbers[0]]"),
    "learn: holes in the lists ignored": (LEARN, "counting.holes(snaps)", "()"),
    "learn: level in the score": (LEARN, "pooled.raw(half, ours, p.key, p.airline, ROW, w)", "pooled.chance(pooled.raw(half, ours, p.key, p.airline, ROW, w), pooled.figures(half, ours, past, w), \"unknown\", False)"),
    "learn: the blend scored on other flights": (LEARN, "            blends.append((theirs - p.y) ** 2)\n", "            if p.key in blended.numbers:\n                blends.append((theirs - p.y) ** 2)\n"),
    "learn: no chance scored as 0": (LEARN, "                continue\n", "                theirs, chances = 0.0, [0.0] * len(PAIRS)\n"),
    "learn: a night's records once a flight": (LEARN, "        for p in past:\n            chances", "        for p in past:\n            ours, blended = _night(half, night, facts.values())\n            chances"),
    "learn: highest score wins": (LEARN, "best = min(scores.values())", "best = max(scores.values())"),
    "learn: a tie to the smaller": (LEARN, "winner = max(w for w in PAIRS", "winner = min(w for w in PAIRS"),
    "learn: a tie split by the computer's rounding": (LEARN, "return round(math.fsum(gaps) / len(gaps), PLACES)", "return math.fsum(gaps) / len(gaps)"),
    "learn: 500 not an end of the ladder": (LEARN, "in (LADDER[0], LADDER[-1]) for weight", "in LADDER[:1] for weight"),
    "learn: level with the blend counted as ahead": (LEARN, "return self.score < self.blend_score", "return self.score <= self.blend_score"),
    "learn: the file named by the model's folder": (LEARN, 'path = out / half / f"{last:%Y%m%dT%H%M%SZ}.json"', 'path = out / half / f"{model.name}.json"'),
    # the forecast's trial
    "trial: an older file tried": (TRIAL, '        newest = stored.rows\n', '        newest = (newest or {}) | {fid: r for fid, r in stored.rows.items() if None not in _figures(half, r)}\n'),
    "trial: a file at the point left out": (TRIAL, 'row[len(found)].t < written:', 'row[len(found)].t <= written:'),
    "trial: flights from before the start": (TRIAL, 'if c.h == ROW and c.flight.first_seen >= start\n', 'if c.h == ROW\n'),
    "trial: a flight after the close read": (TRIAL, 'read = [s for s in scored_ if s.at <= close]', 'read = list(scored_)'),
    "trial: closes while a flight waits": (TRIAL, 'return None if any(at <= s.at for at in waiting) else s.at', 'return s.at'),
    "trial: the waiting list misses a flight": (TRIAL, 'and not f.closed and f.first_seen >= start:', 'and not f.closed and f.first_seen > start:'),
    "trial: one short of the count": (TRIAL, 'if so_far >= count and s.at', 'if so_far >= count - 1 and s.at'),
    "trial: days not needed": (TRIAL, 'if so_far >= count and s.at >= start + timedelta(days=days):', 'if so_far >= count:'),
    "trial: the smaller error used": (TRIAL, 'return None if None in found else max(found)', 'return None if None in found else min(found)'),
    "trial: grouped by airline only": (TRIAL, '((s.airline, rates.week(s.day)), v)', '(s.airline, v)'),
    "trial: equal distance is nearer": (TRIAL, '"nearer" if abs(gaps[0]) < abs(gaps[1]) else "neither"', '"nearer" if abs(gaps[0]) <= abs(gaps[1]) else "neither"'),
    "trial: equal error passes": (TRIAL, 'lower = errors[0] < errors[1]', 'lower = errors[0] <= errors[1]'),
    "trial: ties at the cut taken whole": (TRIAL, 'return sum(above) + Fraction((size - len(above)) * sum(tied), len(tied))', 'return Fraction(sum(above) + sum(tied))'),
    "trial: a tenth rounded down": (TRIAL, 'size = -(-n // TENTH)', 'size = n // TENTH'),
    "trial: fewer in the tenth passes": (TRIAL, 'holds = tenth[0] >= tenth[1]', 'holds = True'),
    "trial: weather kept on a tie": (TRIAL, 'kept = weather[0] < weather[1]', 'kept = weather[0] <= weather[1]'),
    "trial: the parts read with the dropped weather": (TRIAL, 'ours, theirs = _models(read, kept), [s.blend for s in read]', 'ours, theirs = _models(read, not kept), [s.blend for s in read]'),
    "trial: luck at one error": (TRIAL, 'reach = None if wander is None else _cut(ERRORS * wander)', 'reach = None if wander is None else _cut(wander)'),
    "trial: an edge to the band below": (TRIAL, 'bands[bisect_right(EDGES, chance)]', 'bands[sum(chance > edge for edge in EDGES)]'),
    "trial: another version's file read": (TRIAL, '        if stored.version != TAG:\n', '        if False:\n'),
    "trial: verdict floats uncut": (TRIAL, '        return _cut(value)\n', '        return value\n'),
    "trial: a file written after the point read": (TRIAL, 'while len(found) < len(row) and row[len(found)].t < written:', 'while False:'),
    "trial: a file under another time read": (TRIAL, '        if stored.written != written:', '        if False:'),
    "trial: the files in the order the folder names them": (TRIAL, 'for written in sorted(folder.chance_times()):', 'for written in folder.chance_times():'),
    "trial: flights met in the order of their keys": (TRIAL, 'key=lambda c: (c.t, c.flight.key))', 'key=lambda c: c.flight.key)'),
    "trial: a flight that never flew scored for delays": (TRIAL, 'start\n                  and (half != DELAYS or c.flight.result == "operated")), key=', 'start), key='),
    "trial: a flight of another row scored": (TRIAL, 'if c.h == ROW and c.flight.first_seen', 'if c.h == 12 and c.flight.first_seen'),
    "trial: a flight read by another of its numbers": (TRIAL, 'lead = blend.lead(c.flight, by_id)["flight_id"]', 'lead = c.flight.numbers[0]'),
    "trial: a flight scored with no chance without the weather": (TRIAL, '    if None in three:\n', '    if None in three[:2]:\n'),
    "trial: a flight counted at its last time": (TRIAL, 'c.t + A_DAY_AHEAD, y, *three)', 'c.flight.key[2], y, *three)'),
    "trial: a delay chance read for a cancellation": (TRIAL, 'return row["delay"] if half == DELAYS else', 'return row["delay"] if True else'),
    "trial: a flight at the closing minute left out": (TRIAL, 'if s.at <= close]', 'if s.at < close]'),
    "trial: the close in the order given": (TRIAL, 'for s in sorted(scored_, key=lambda s: (s.at, s.key)):', 'for s in scored_:'),
    "trial: a flight waiting at the closing minute not waited for": (TRIAL, 'any(at <= s.at for at in waiting)', 'any(at < s.at for at in waiting)'),
    "trial: a closed flight on the waiting list": (TRIAL, 'and not f.closed and f.first_seen', 'and f.first_seen'),
    "trial: a flight listed as cancelled at its point waits": (TRIAL, 'status not in (None, "CANCELED") and not f.closed', 'status is not None and not f.closed'),
    "trial: a waiting flight's later number read": (TRIAL, 'moment[f.key] = min(t, moment.get(f.key, t))', 'moment[f.key] = max(t, moment.get(f.key, t))'),
    "trial: the luck read with the dropped weather": (TRIAL, 'for s, p, b in zip(read, ours, theirs)]', 'for s, p, b in zip(read, _models(read, True), theirs)]'),
    "trial: the waiting list at the 24-hour point": (TRIAL, 'return sorted(t + A_DAY_AHEAD for t in moment.values())', 'return sorted(moment.values())'),
    "trial: exactly two standard errors do not fit": (TRIAL, 'abs(gaps[0]) <= ERRORS * se:', 'abs(gaps[0]) < ERRORS * se:'),
    "trial: the standard error of the mean, not of the total": (TRIAL, '_cut(of_mean * n)', '_cut(of_mean)'),
    "trial: one grouping's error used alone": (TRIAL, 'return None if None in found else max(found)', 'return max((se for se in found if se is not None), default=None)'),
    "trial: a pass without the total": (TRIAL, 'passed=total != "neither" and lower and holds', 'passed=lower and holds'),
    "trial: a pass without the tenth": (TRIAL, 'passed=total != "neither" and lower and holds', 'passed=total != "neither" and lower'),
    "trial: a range that touches zero is no luck": (TRIAL, 'abs(middle) <= reach)', 'abs(middle) < reach)'),
    "trial: no range is no luck": (TRIAL, 'luck=reach is None or', 'luck=reach is not None and'),
    "trial: luck decided on uncut figures": (TRIAL, 'luck=reach is None or abs(middle) <= reach)', 'luck=reach is None or abs(mean) <= ERRORS * wander)'),
    "trial: the range's ends from uncut figures": (TRIAL, '(middle, _cut(middle - reach), _cut(middle + reach))', '(middle, _cut(mean - ERRORS * wander), _cut(mean + ERRORS * wander))'),
    "trial: the standard error cut before it is doubled, for the luck": (TRIAL, 'else _cut(ERRORS * wander)', 'else ERRORS * _cut(wander)'),
    "trial: an error decides by its last bits": (TRIAL, 'return _cut(math.fsum((s.y - p) * (s.y - p) for s, p in zip(flights, chances)) / len(flights))', 'return math.fsum((s.y - p) * (s.y - p) for s, p in zip(flights, chances)) / len(flights)'),
    "trial: a total added up one by one, in the order given": (TRIAL, 'gaps = (_cut(math.fsum(off)),', 'gaps = (_cut(__import__("functools").reduce(float.__add__, off)),'),
    "trial: the table's model with the dropped weather": (TRIAL, '_models(scored_, weather_kept)', '_models(scored_, not weather_kept)'),
    "trial: the verdict's keys unsorted": (TRIAL, 'sort_keys=True, indent=2', 'sort_keys=False, indent=2'),
    "trial: a time with an offset stored": (TRIAL, '        if value.tzinfo is not None:\n', '        if False:\n'),
    "trial: a time with an offset read": (TRIAL, 'if moment.tzinfo is not None or f"{moment.isoformat()}Z" != value:', 'if f"{moment.isoformat()}Z" != value:'),
    "trial: a verdict with a field more read": (TRIAL, 'set(doc) != set(_READ)', 'not set(_READ) <= set(doc)'),
    "trial: a figure that is no number read": (TRIAL, 'or not math.isfinite(value):\n        raise ValueError("not a figure")', 'and False:\n        raise ValueError("not a figure")'),
    "trial: a part of a flight written another way read": (TRIAL, '    if str(part) != value:\n', '    if False:\n'),
    "forecast: on with one pair": (RECIPE, "return all(half in self.weights for half in HALVES)", "return any(half in self.weights for half in HALVES)"),
    "forecast: a start without weights accepted": (RECIPE, "        if self.start is not None and not self.on:\n", "        if False:\n"),
    "recipe: a learned pair the wrong way round": (RECIPE, "Weights(airline=20, number=10)", "Weights(airline=10, number=20)"),
    "recipe: the visibility limit before its count": (RECIPE, "LIMITS = Limits(60, 400, 1)", "LIMITS = Limits(60, 1000, 1)"),
    "forecast: label order changed": (FREE_DISPLAY, '    if "open" in outcomes:\n        return UPCOMING if f.key[2] > last_fetch else NO_NEWS_YET  # key[2]: the slot\'s scheduled time\n    if "canceled" in outcomes:\n        return CANCELLED\n', '    if "canceled" in outcomes:\n        return CANCELLED\n    if "open" in outcomes:\n        return UPCOMING if f.key[2] > last_fetch else NO_NEWS_YET\n'),
    "forecast: an hour is 61 minutes": (FREE_DISPLAY, "DELAY_MINUTES = 60", "DELAY_MINUTES = 61"),
    "forecast: a cancelled day marked delayed": (FREE_FLIGHTS, "and label not in (words.CANCELLED, words.UNKNOWN),", "and label != words.UNKNOWN,"),
    "forecast: the page's airline from the newest day": (FREE_VIEWS, "(ahead[0] if ahead else by_time[-1]).flight_id", "by_time[-1].flight_id"),
    "forecast: a day at the last sighting still ahead": (FREE_WORDS, "return UPCOMING if sched_utc_final > last_fetch else NO_NEWS_YET", "return UPCOMING if sched_utc_final >= last_fetch else NO_NEWS_YET"),
    "forecast: a dropped flight reads cancelled": (FREE_DISPLAY, '    if "canceled" in outcomes:\n', '    if outcomes & {"canceled", "dropped"}:\n'),
    "forecast: a day off the list not ahead": (FREE_VIEWS, "ahead = [r for r in by_time if r.sched_utc_final > updated]", "ahead = [r for r in by_time if r.sched_utc_final > updated and r.label != words.UNKNOWN]"),
    "forecast: gusts over 60 only": (WEATHER, "value >= limits.gust_kmh", "value > limits.gust_kmh"),
    "forecast: visibility of 1000 bad": (WEATHER, "value < limits.visibility_m", "value <= limits.visibility_m"),
    "forecast: snow by the hour, not the three": (WEATHER, "round(math.fsum(snow), 6) >= limits.snow_cm", "any(value >= limits.snow_cm for value in snow)"),
    "forecast: snow not rounded": (WEATHER, "round(math.fsum(snow), 6)", "math.fsum(snow)"),
    "forecast: a null hour reads calm": (WEATHER, "return None if any(None in reading for reading in _three(hours, due)) else False", "return False"),
    "forecast: only the due hour read": (WEATHER, "for n in (-1, 0, 1)]", "for n in (0,)]"),
    "forecast: an arrival's flight time added": (WEATHER, "else sched_utc - flown", "else sched_utc + flown"),
    "forecast: no half hour": (WEATHER, "timedelta(hours=km / KMH, minutes=30)", "timedelta(hours=km / KMH)"),
    "forecast: one airport calm is no": (WEATHER, '"unknown" if None in readings.values() else "no"', '"no" if False in readings.values() else "unknown"'),
    "forecast: tonight's own 12:00 run": (WEATHER, "return datetime.combine(night, time(12)) - timedelta(days=1)", "return datetime.combine(night, time(12))"),
    "forecast: the night from 01:30": (WEATHER, "moment.time() >= WRITTEN", "moment.time() >= BOARD"),
    "forecast: any units accepted": (WEATHER, 'if any(reply["hourly_units"][name] != unit for name, unit in UNITS.items()):', "if False:"),
    "forecast: an offset accepted": (WEATHER, 'if reply["utc_offset_seconds"] != 0:', "if False:"),
    "forecast: a filler of -999 read as a figure": (WEATHER, "return float(value) if 0 <= value <= MOST else None", "return float(value) if value <= MOST else None"),
    "forecast: a repeated hour accepted": (WEATHER, "if len(set(times)) < len(times):", "if False:"),
    "forecast: seconds left in the hour": (WEATHER, "when.replace(minute=0, second=0, microsecond=0)", "when.replace(minute=0)"),
    "forecast: weights swapped": (POOLED, "start.k / start.n, w.airline)\n    return blend.pull(number.k, number.n, airlines_share, w.number)", "start.k / start.n, w.number)\n    return blend.pull(number.k, number.n, airlines_share, w.airline)"),
    "forecast: airline's delays both ways": (POOLED, "((f.airline, f.key[0]), k) for f, k in flew)", '((f.airline, d), k) for f, k in flew for d in "DA")'),
    "forecast: a delay record waits two days": (POOLED, 'for f in flights_ if f.result == "operated"]', 'for f in flights_ if f.closed and f.result == "operated"]'),
    "forecast: airport's share not closed": (POOLED, "        airport=blended.airport,\n", '        airport=blend.Airport(blended.airport.total, blended.airport.rows, {d: rates.rate(\n            [rates.Counted(k, f.airline, f.day) for f, k in flew if f.key[0] == d]) for d in "DA"}),\n'),
    "forecast: a cancellation counted early": (POOLED, 'if f.closed and f.result != "unknown"]', 'if f.result != "unknown"]'),
    "forecast: an unknown result counted": (POOLED, 'if f.closed and f.result != "unknown"]', "if f.closed]"),
    "forecast: the curve left out": (POOLED, "return share if factor is None else share * factor", "return share"),
    "forecast: a chance with none cancelled": (POOLED, "    if not start.k:\n", "    if False:\n"),
    "forecast: the curve at 70 hours for the level": (POOLED, "raw(half, r, p.key, p.airline, ROW, w)", "raw(half, r, p.key, p.airline, 70, w)"),
    "forecast: a zero level": (POOLED, "if happened and expected else 1.0", "if expected else 1.0"),
    "forecast: capped inside expected": (POOLED, "math.fsum(x for _, x in given)", "math.fsum(min(CAP, x) for _, x in given)"),
    "forecast: weather on below the floor": (POOLED, '    if not rates.rate([rates.Counted(p.y, p.airline, p.day) for p, _ in flagged["yes"]]).clears_floor:\n', "    if False:\n"),
    "forecast: figure not held at 2": (POOLED, "min(HIGHEST, max(LOWEST, (happened + ADDED) / (expected + ADDED)))", "max(LOWEST, (happened + ADDED) / (expected + ADDED))"),
    "forecast: figure not held at 0.5": (POOLED, "max(LOWEST, (happened + ADDED) / (expected + ADDED))", "(happened + ADDED) / (expected + ADDED)"),
    "forecast: nothing added to each side": (POOLED, "(happened + ADDED) / (expected + ADDED)", "(happened / expected if expected else 1.0)"),
    "forecast: weather figure without the level": (POOLED, "level * math.fsum(x for _, x in side)", "math.fsum(x for _, x in side)"),
    "forecast: capped inside the weather's expected": (POOLED, "level * math.fsum(x for _, x in side)", "math.fsum(min(CAP, level * x) for _, x in side)"),
    "forecast: unknown takes the no number": (POOLED, '"unknown": 1.0}', '"unknown": f.no}'),
    "forecast: no cap": (POOLED, "return min(CAP, raw_ * f.level * number)", "return raw_ * f.level * number"),
    "forecast: Ben Gurion's reply not needed": (INPUTS, 'return HOME not in self.arrived or 2 *', 'return 2 *'),
    "forecast: half missing is failed": (INPUTS, '2 * len(missing) > len(others)', '2 * len(missing) >= len(others)'),
    "forecast: a reply of nulls counted as arrived": (INPUTS, 'if any(None not in reading for reading in self.hours.get(code, {}).values()))', 'if code in self.hours)'),
    "forecast: rehearsal files read": (INPUTS, '        if recipe.start is None:\n            return False\n', '        if recipe.start is None:\n            return prefix == CHANCES\n'),
    "forecast: files from before the start read": (INPUTS, 'named >= recipe.start', 'True'),
    "forecast: a stray key ignored": (INPUTS, '    raise InputError(f"{key} is not the name of a weather file, a chance file or a verdict")\n', '    return "", ""\n'),
    "forecast: another format read": (INPUTS, '    if doc.get("format") != FORMAT:\n', '    if False:\n'),
    "forecast: a past night asks for later flights": (INPUTS, 'o["observed_at"] <= at and (had is None', '(had is None'),
    "forecast: a cancelled day given a chance": (CHANCES, '        if not a.upcoming:\n', '        if False:\n'),
    "forecast: a delayed day given a delay chance": (CHANCES, 'delay=NO_CHANCE if a.delayed else three(DELAYS, pooled.ROW)', 'delay=three(DELAYS, pooled.ROW)'),
    "forecast: a chance for a stretch already over": (CHANCES, 'for after, _, h in blend.STRETCHES if left > after}', 'for after, _, h in blend.STRETCHES}'),
    "forecast: one delay chance for every day": (CHANCES, 'three(DELAYS, pooled.ROW), flag=flag)', '_three(\n                       DELAYS, pooled.ROW, weather.flag(days[0].key[2], days[0].airport, days[0].sched_utc, tonight,\n                                                        recipe.limits).value,\n                       blended, pooled_, figures, a.key, a.airline, recipe), flag=flag)'),
    "forecast: plain with weather": (CHANCES, 'flag, weather=False)', 'flag, weather=True)'),
    "forecast: tonight's chances read another run": (CHANCES, 'hours(weather.tonights_run(last))', 'hours(weather.run_of(weather.night_of(last)))'),
    "forecast: the page's next flight with weather": (CHANCES, 'blend.row_for(None), "unknown"', 'blend.row_for(None), "no"'),
    "forecast: the page's next flight on the 3-hour row": (CHANCES, 'blend.row_for(None), "unknown"', 'blend.row_for(0), "unknown"'),
    "forecast: an open flight in the level": (CHANCES, 'counting.cells(flights_, passed)', 'counting.cells([counting.Flight(**vars(f) | {"closed": True}) for f in flights_], passed)'),
    "forecast: a past flight reads tonight's run": (CHANCES, 'weather.run_of(weather.night_of(c.t))', 'weather.tonights_run(counting.last_sighting(snaps))'),
    "forecast: a past flight's weather at its last time": (CHANCES, 'c.t + A_DAY_AHEAD', 'f.key[2]'),
    "forecast: a past flight by another of its numbers": (CHANCES, 'blend.lead(c.flight, by_id)', 'by_id[c.flight.numbers[0]]'),
    "forecast: a cancelled flight among the past delays": (CHANCES, '            if f.result == "operated":\n', '            if True:\n'),
    "forecast: an airport's two figures the wrong way round": (AIRPORTS, '"ATH": (37.9364, 23.9445)', '"ATH": (23.9445, 37.9364)'),
    "forecast: one airport at another's place": (AIRPORTS, '"LGW": (51.1487, -0.1857)', '"LGW": (51.4707, -0.4599)'),
    "forecast: a weather file read once a flight": (CHANCES, '        readings = hours(run)\n        for c in by_run[run]:\n', '        for c in by_run[run]:\n            readings = hours(run)\n'),
    "forecast: stored figures rounded": (CHANCES, 'return None if three == NO_CHANCE else three', 'return None if three == NO_CHANCE else Three(*(x and round(x, 12) for x in three))'),
    "forecast: a chance file in another format read": (CHANCES, '    if doc.get("format") != FORMAT:\n', '    if False:\n'),
    "forecast: another version's chance file read": (CHANCES, '    if version not in OWN:\n', '    if False:\n'),
    "forecast: a row of another shape read": (CHANCES, '{flight_id: _read_row(row) for flight_id, row in doc["rows"].items()}', 'doc["rows"]'),
    "forecast: a weather file under another run's name read": (INPUTS, "        if found.run != run:", "        if False:"),
    "forecast: a chance that is no number stored": (CHANCES, ', allow_nan=False)', ')'),
    "forecast: the page works its own chance out": (FORECAST_VIEWS, "            shown.days[r.flight_id], shown.slots, top, ", "            Day(shown.days[r.flight_id].ahead, {h: three._replace(blend=blend.cancel_chance(mine, theirs, records.airport, h)) for h, three in shown.days[r.flight_id].cancel.items()}, shown.days[r.flight_id].delay, shown.days[r.flight_id].flag), shown.slots, top, "),
    "forecast: built without its inputs": (FORECAST_SITE, "    if recipe.on and inputs_dir is None:\n", "    if False:\n"),
    "forecast: a delayed day handed on as on time": (FREE_SITE, "delayed=r.delayed)", "delayed=False)"),
    "forecast: a cancelled day handed on as upcoming": (FREE_SITE, "upcoming=r.label == words.UPCOMING", "upcoming=True"),
    "forecast: a day handed on under its number's own airline": (FREE_SITE, "airline = views.page_flight(page_rows, last, page_flights[page]).airline", "airline = page_rows[0].airline"),
    "forecast: the next flight's chance by its number's own airline": (FORECAST_SITE, "airline = views.page_flight(page_rows, last_check, page_flights[page]).airline\n", "airline = page_rows[0].airline\n"),
    "forecast: a day's chance whatever holds its slot": (FORECAST_VIEWS, "getattr(day.cancel[h], slots[CANCELLATIONS])", "day.cancel[h].blend"),
    "forecast: a day's delay chance whatever holds its slot": (FORECAST_VIEWS, "getattr(day.delay, slots[DELAYS])", "day.delay.blend"),
    "forecast: the next flight's chance whatever holds its slot": (FORECAST, "getattr(self.next[half], self.slots[half])", "self.next[half].blend"),
    "views: a delay chance printed where none was given": (VIEWS, "slots[CANCELLATIONS]), delay, True)", "slots[CANCELLATIONS]), delay or 0.0, True)"),
    "forecast: the records as of the list's first sighting": (CHANCES, "last = counting.last_sighting(snaps)", 'last = snaps[-1]["fetched_at"]'),
    "forecast: a half's level by the other half's weights": (CHANCES, "past[half], recipe.weights[half])", "past[half], recipe.weights[HALVES[half == HALVES[0]]])"),
    "forecast: a half's level from the other half's flights": (CHANCES, "pooled_, past[half], ", "pooled_, past[HALVES[half == HALVES[0]]], "),
    "forecast: the days ahead from the list's first sighting": (FORECAST_SITE, "days_ahead(by_page, page_flights, last_check)", 'days_ahead(by_page, page_flights, snaps[-1]["fetched_at"])'),
    "forecast: two flights at one time in their rows' order": (FREE_VIEWS, "return r.sched_utc_final, r.airport, r.flight_id", "return r.sched_utc_final, r.flight_id"),
    "forecast: stored files opened with the recipe off": (FORECAST_SITE, "inputs if recipe.on else Folder(None), recipe)", "inputs, recipe)"),
    "forecast: tonight's run named though its file is missing": (FORECAST, "tonight if tonight in folder.weather_runs() else None", "tonight"),
    "forecast: Ben Gurion with no position not named": (FORECAST, "{weather.HOME, *(a.airport for a in ahead)}", "{a.airport for a in ahead}"),
    "forecast: the marker silent on its inputs": (FORECAST_SITE, "\\ninputs: {inputs}\\n", "\\n"),
    "forecast: a path that is no folder read as an empty one": (FORECAST_SITE, "    if inputs_dir is not None and not inputs_dir.is_dir():\n", "    if False:\n"),
    "forecast: the command drops its inputs": (FORECAST_SITE, "build(args.model, args.out, args.inputs, recipe=recipe, ", "build(args.model, args.out, recipe=recipe, "),
    # a night's part of the forecast: its order, what each fault stops, and the third night without weather
    "forecast: the past flights' weather left out": (CHANCES_BUILD, "past_flights(now.table, now.obs, now.snaps, now.flights, hours, recipe)\n", "past_flights(now.table, now.obs, now.snaps, now.flights, lambda run: None, recipe)\n"),
    "forecast: chance file after the upload": (FORECAST_HANDLER, '    if recipe.on:  # before the first page: a chance is stored before it is shown, and scored from the file alone\n        written = _utc_now(clock).replace(tzinfo=None, microsecond=0)  # one reading, for its name and what it says\n        chances = inputs.chances_key(written)\n        state.put_new(chances, built.forecast.body(written, build_id, cfg.commit))\n    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n    with _timed(seconds, "upload"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n', '    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n    with _timed(seconds, "upload"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n    if recipe.on:  # before the first page: a chance is stored before it is shown, and scored from the file alone\n        written = _utc_now(clock).replace(tzinfo=None, microsecond=0)  # one reading, for its name and what it says\n        chances = inputs.chances_key(written)\n        state.put_new(chances, built.forecast.body(written, build_id, cfg.commit))\n'),
    "forecast: a stored run fetched again": (FORECAST_FILES, "source, body = \"stored\", _stored(state, key)", "source, body = \"stored\", None"),
    "forecast: an empty weather night not stored": (FORECAST_FILES, "            state.put_new(key, body)\n", "            if inputs.read_weather(body).arrived:\n                state.put_new(key, body)\n"),
    "forecast: a dry run fetches": (FORECAST_FILES, "    if body is None and publish:\n", "    if body is None:\n"),
    "forecast: a dry run writes a chance file": (FORECAST_HANDLER, "    if mode == \"dry_run\":\n", "    if recipe.on and mode == \"dry_run\":\n        written = now.replace(tzinfo=None)\n        state.put_new(inputs.chances_key(written), built.forecast.body(written, build_id, cfg.commit))\n    if mode == \"dry_run\":\n"),
    "forecast: the third bad night fails before the state": (FORECAST_HANDLER, "        alarm = forecast_files.alarm(folder, tonight, failed)\n", "        alarm = forecast_files.alarm(folder, tonight, failed)\n        if alarm is not None:\n            raise alarm\n"),
    "forecast: a second bad night fails": (FORECAST_FILES, "BAD_NIGHTS = 3 ", "BAD_NIGHTS = 2 "),
    "forecast: a fourth bad night passes": (FORECAST_FILES, "    if failed is None or failed < BAD_NIGHTS:\n", "    if failed != BAD_NIGHTS:\n"),
    "forecast: inputs left out of the dry run's list": (PUBLISHER_NOTES, "    if inputs is not None:\n", "    if False:\n"),
    "publish stack: the forecast's prefixes put only": (PUBLISH_STACK, "            - Sid: KeepTheForecast\n              Effect: Allow\n              Action:\n                - s3:GetObject\n                - s3:PutObject\n", "            - Sid: KeepTheForecast\n              Effect: Allow\n              Action:\n                - s3:PutObject\n"),
    "publish stack: the whole state bucket opened": (PUBLISH_STACK, "                - !Sub \"${StateBucket.Arn}/weather/*\"\n                - !Sub \"${StateBucket.Arn}/chances/*\"\n", "                - !Sub \"${StateBucket.Arn}/*\"\n"),
    "publish stack: the forecast's files deletable": (PUBLISH_STACK, "            - Sid: KeepTheForecast\n              Effect: Allow\n              Action:\n                - s3:GetObject\n                - s3:PutObject\n", "            - Sid: KeepTheForecast\n              Effect: Allow\n              Action:\n                - s3:GetObject\n                - s3:PutObject\n                - s3:DeleteObject\n"),
    "forecast: the night's part done with the recipe off": (FORECAST_HANDLER, "    if recipe.on:\n        with _timed(seconds, \"weather\")", "    if True:\n        with _timed(seconds, \"weather\")"),
    "forecast: the weather's airports read outside the work folder": (FORECAST_HANDLER, "with _timed(seconds, \"weather\"), _inside(work):", "with _timed(seconds, \"weather\"):"),
    "forecast: the dry run not told its inputs": (FORECAST_HANDLER, "files, digest, items))\n", "files, digest))\n"),
    "forecast: the chance file named by the start of the night": (FORECAST_HANDLER, "written = _utc_now(clock).replace(", "written = now.replace("),
    "forecast: the chance file's time read as this machine's": (FORECAST_HANDLER, "written = _utc_now(clock).replace(", "written = _utc_now(clock).astimezone().replace("),
    "forecast: the chance file's clock not checked": (FORECAST_HANDLER, "written = _utc_now(clock).replace(", "written = clock().replace("),
    "forecast: an earlier night's unreadable file passed over": (FORECAST_HANDLER, '        failed = 0 if over else forecast_files.failed_in_a_row(folder, tonight)  # a fetch that has ended cannot fail\n', '        try:\n            failed = 0 if over else forecast_files.failed_in_a_row(folder, tonight)\n        except Exception:\n            failed = 0\n'),
    "forecast: the third bad night passes": (FORECAST_HANDLER, "        if alarm is not None:  #", "        if False:  #"),
    "forecast: the third bad night's figures not logged": (FORECAST_HANDLER, "        line = json.dumps(summary)\n        log.info(line)\n        if alarm is not None:  # after the line above, so that the log has the night's figures all the same\n            raise alarm\n", "        if alarm is not None:  # after the line above, so that the log has the night's figures all the same\n            raise alarm\n        line = json.dumps(summary)\n        log.info(line)\n"),
    "forecast: a run stored meanwhile stops the night": (FORECAST_FILES, "that one stands\n            body = _stored(state, key)\n", "that one stands\n            body = None\n"),
    "forecast: a race that leaves no file passed over": (FORECAST_FILES, "            if body is None:\n                raise\n", ""),
    "forecast: a network fault stops the night": (FORECAST_FILES, "    except FAULTS as err:", "    except ZeroDivisionError as err:"),
    "forecast: a broken reply that reaches the night stops it": (FORECAST_FILES, "    except FAULTS as err:", "    except OSError as err:"),
    "forecast: a fault of the code taken for the network's": (FORECAST_FILES, "    except FAULTS as err:", "    except Exception as err:"),
    "forecast: why a reply is missing not logged": (FORECAST_FILES, "    if found.missing:\n", "    if False:\n"),
    "forecast: the service's words unescaped in the log": (FORECAST_FILES, "json.dumps(found.missing))", "json.dumps(found.missing, ensure_ascii=False))"),
    "forecast: every reply that could be read counted as arrived": (FORECAST_FILES, "len(found.arrived)", "len(found.hours)"),
    "forecast: an airport with no position not named": (FORECAST_FILES, "\"no_position\": [code for code in codes if code not in positions]", "\"no_position\": []"),
    "forecast: the stored chance files not listed": (FORECAST_FILES, "(inputs.WEATHER, inputs.CHANCES)", "(inputs.WEATHER,)"),
    "forecast: the inputs downloaded one at a time": (FORECAST_FILES, "WORKERS = 8 ", "WORKERS = 1 "),
    "forecast: failed nights counted without tonight's file": (FORECAST_FILES, "if run in runs else None", "if runs else None"),
    "forecast: a night with no weather file read as none failed": (FORECAST_FILES, "if run in runs else None", "if run in runs else 0"),
    "forecast: a later night's weather counted": (FORECAST_FILES, "reversed(folder.weather_runs()) if stored <= run]", "reversed(folder.weather_runs())]"),
    "forecast: failed nights counted past a good one": (FORECAST_FILES, "takewhile(lambda stored: folder.weather(stored).failed, runs)", "filter(lambda stored: folder.weather(stored).failed, runs)"),
    "forecast: the alarm names the oldest runs": (FORECAST_FILES, "[:BAD_NIGHTS]", "[-BAD_NIGHTS:]"),
    "forecast: a day already past given a row": (CHANCES, "        if a.sched_utc <= now.last:\n", "        if False:\n"),
    "forecast: a day due at the last sighting given a row": (CHANCES, "if a.sched_utc <= now.last:", "if a.sched_utc < now.last:"),
    "forecast: a chance file from before the start downloaded": (FREE_INPUTS, "else named >= recipe.start", "else True"),
    "forecast: a chance file written at the start left behind": (FREE_INPUTS, "named >= recipe.start", "named > recipe.start"),
    "forecast: another version's verdict downloaded": (FREE_INPUTS, "return key in verdicts if prefix == VERDICTS", "return True if prefix == VERDICTS"),
    "forecast: the next flight by the number's own airline": (FORECAST, "coming = {half: chances.next_chance(half, result.blended, result.pooled_, result.figures, key, airline,", "coming = {half: chances.next_chance(half, result.blended, result.pooled_, result.figures, key, key[0] if key[0] in result.blended.airlines else airline,"),
    "trial: the delay read from the lead number alone": (TRIAL, "blend.delayed(c.flight, by_id)", 'blend.delayed(counting.Flight(**vars(c.flight) | {"numbers": (lead,)}), by_id)'),
    # the cancellation half of the forecast's weights: which flights a rebuilt night holds, and what is said of it
    "learn: a cancellation counted from its first listing": (LEARN, 'min(s.from_at for s in takewhile(lambda s: s.status == "CANCELED", reversed(st[fid])))', 'min(s.from_at for s in st[fid] if s.status == "CANCELED")'),
    "learn: a partner still listed not waited for": (LEARN, "max(since(fid) for fid in f.numbers)", 'max(since(fid) for fid in f.numbers if by_id[fid]["outcome"] == "canceled")'),
    "learn: a partner listed to the end of the record passed over": (LEARN, "if following < len(lists) else datetime.max", 'if following < len(lists) else number["last_seen_at"]'),
    "learn: a partner gone from its last sighting": (LEARN, "return lists[following] if", 'return number["last_seen_at"] if'),
    "learn: a partner gone from the next list's last sighting": (LEARN, 'lists = [s["fetched_at"] for s in snaps]', 'lists = [s["confirmed_until"] for s in snaps]'),
    "learn: a flown flight waits for its partner's last sighting": (LEARN, 'for f in flights_ if f.result == "cancelled"}', 'for f in flights_ if f.result != "unknown"}'),
    "learn: a flight cancelled once its first number was": (LEARN, "max(since(fid) for fid in f.numbers)", "min(since(fid) for fid in f.numbers)"),
    "learn: curve from the end's rows": (LEARN, "_rate(p for p in closed if h in p.rows)", "_rate(p for p in facts if h in p.rows)"),
    "learn: the curve's flights not closed yet": (LEARN, "_rate(p for p in closed if h in p.rows)", "_rate(p for p in shown if h in p.rows)"),
    "learn: the airport's cancellations counted early": (LEARN, "held, total, rows = closed, _rate(closed),", "held, total, rows = closed, _rate(shown),"),
    "learn: the model's cancellations counted early": (LEARN, "held, total, rows = closed, _rate(closed),", "held, total, rows = shown, _rate(closed),"),
    "learn: the blend's cancellations wait their 48 hours": (LEARN, "_tallies(half, _by_number(shown))", "_tallies(half, _by_number(closed if half == CANCELLATIONS else shown))"),
    "learn: an unknown result in the cancellation records": (LEARN, 'for f in flights_ if f.result != "unknown"]', "for f in flights_]"),
    "learn: the model's chance at the 70-hour row": (LEARN, "p.airline, ROW, w)", "p.airline, 70, w)"),
    "learn: the blend's chance at the 70-hour row": (LEARN, "r.airport, ROW)", "r.airport, 70)"),
    "learn: the cancellation score printed": (LEARN, '                 "Tell the session the pair', '                 f"Its score: {found.score:.6f}.",\n                 "Tell the session the pair'),
    "learn: the cancellation half says how many flights": (LEARN, 'lines = [f"Learning the weights for {half}.",', 'lines = [f"Learning the weights for {half}, on {found.flights} flights.",'),
    "learn: a fault's own words printed": (LEARN, "{type(fault).__name__} in {where}.", "{type(fault).__name__} in {where}: {fault}."),
    "learn: a fault of the cancellation half shown whole": (LEARN, "        if args.half != CANCELLATIONS:\n", "        if True:\n"),
    "trial: a delay read for a cancellation": (TRIAL, "if half == DELAYS else c.k", "if True else c.k"),
    "trial: the cancellation chance of the longest stretch read": (TRIAL, 'row["cancel"].get(ROW, NO_CHANCE)', 'row["cancel"].get(max(row["cancel"], default=0), NO_CHANCE)'),
    "trial: a part of the bar waived for cancellations": (TRIAL, 'passed=total != "neither" and lower and holds', 'passed=(total != "neither" or half == CANCELLATIONS) and lower and holds'),
    "forecast: verdict after the upload": (DECISION_HANDLER, '    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n    with _timed(seconds, "upload"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n', '    with _timed(seconds, "upload"):\n        began = clock()\n        upload.upload(site, out, the_plan)\n        upload.verify(site, files)  # the listing after the last file: name for name, size for size\n        published = clock()\n    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n'),
    "forecast: the verdict before the chance file": (DECISION_HANDLER, '    if recipe.on:  # before the first page: a chance is stored before it is shown, and scored from the file alone\n        written = _utc_now(clock).replace(tzinfo=None, microsecond=0)  # one reading, for its name and what it says\n        chances = inputs.chances_key(written)\n        state.put_new(chances, built.forecast.body(written, build_id, cfg.commit))\n    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n', '    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n    if recipe.on:  # before the first page: a chance is stored before it is shown, and scored from the file alone\n        written = _utc_now(clock).replace(tzinfo=None, microsecond=0)  # one reading, for its name and what it says\n        chances = inputs.chances_key(written)\n        state.put_new(chances, built.forecast.body(written, build_id, cfg.commit))\n'),
    "forecast: a stored verdict replaced": (DECISION_HANDLER, '    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n', '    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.delete(inputs.verdict_key(half))\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n'),
    "forecast: verdict taken again": (DECISION_TRIAL, '    if stored is not None:\n        verdict = stored_verdict(half, stored)\n    else:\n', '    if True:\n'),
    "forecast: email before the upload": (DECISION_HANDLER, '    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n', '    for _, message in letters:\n        mailer(*message)\n    letters = []\n    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n'),
    "forecast: the verdict's email before the state": (DECISION_HANDLER, '    notes.write_state(state, notes.state_body(build_id, SITE_CODE_SHA256, board_time, len(files), waiting,\n                                              names_emailed=notes.emailed_after(waiting, emailed, sent)),\n                      previous_etag)\n    verdict_email, fault = _tell(state, mailer, letters)  # after the state, so that any later night can mend it\n', '    verdict_email, fault = _tell(state, mailer, letters)  # after the state, so that any later night can mend it\n    notes.write_state(state, notes.state_body(build_id, SITE_CODE_SHA256, board_time, len(files), waiting,\n                                              names_emailed=notes.emailed_after(waiting, emailed, sent)),\n                      previous_etag)\n'),
    "forecast: marker without an accepted email": (DECISION_HANDLER, '            log.error("the email on the verdict on %s failed: %s", half, err)\n', '            log.error("the email on the verdict on %s failed: %s", half, err)\n            forecast_files.mark_told(state, half)\n'),
    "forecast: an unchanged run keeps quiet": (DECISION_HANDLER, '        verdict_email, fault = _tell(state, mailer, _letters(untold, verdicts))\n', '        verdict_email, fault = "none", None\n'),
    "forecast: a failed send fails the night": (DECISION_HANDLER, '            log.error("the email on the verdict on %s failed: %s", half, err)\n', '            log.error("the email on the verdict on %s failed: %s", half, err)\n            fault = fault or err\n'),
    "forecast: a failed send keeps the other half's email back": (DECISION_HANDLER, '            said.append(f"failed: {type(err).__name__}")\n            continue\n', '            said.append(f"failed: {type(err).__name__}")\n            break\n'),
    "forecast: a marker that cannot be written passed over": (DECISION_HANDLER, '            fault = fault or err\n', '            pass\n'),
    "forecast: a marker that cannot be written keeps the other half's email back": (DECISION_HANDLER, '            fault = fault or err\n', '            raise\n'),
    "forecast: the marker's fault lost on a third night without weather": (DECISION_HANDLER, 'cfg.commit), fault or alarm\n', 'cfg.commit), alarm or fault\n'),
    "forecast: a dry run stores the verdict": (DECISION_HANDLER, '    if mode == "dry_run":\n        dry_run = notes.dry_run_key(now)\n', '    for half, verdict in taken.items():  # before the first page too: from here on every night follows it\n        state.put_new(inputs.verdict_key(half), trial.body(verdict))\n    if mode == "dry_run":\n        dry_run = notes.dry_run_key(now)\n'),
    "forecast: a dry run sends the verdict's email": (DECISION_HANDLER, '    if mode == "dry_run":\n        dry_run = notes.dry_run_key(now)\n', '    for _, message in letters if mode == "dry_run" else ():\n        mailer(*message)\n    if mode == "dry_run":\n        dry_run = notes.dry_run_key(now)\n'),
    "forecast: a fault writing the verdict's email does not stop the night": (DECISION_HANDLER, '    letters = _letters([*untold, *taken], verdicts)\n', '    try:\n        letters = _letters([*untold, *taken], verdicts)\n    except Exception:\n        letters = []\n'),
    "forecast: a dry run skips writing the verdict's email": (DECISION_HANDLER, '    letters = _letters([*untold, *taken], verdicts)\n', '    letters = _letters([*untold, *taken] if mode == "publish" else [], verdicts)\n'),
    "forecast: a waiting verdict not emailed by a night that publishes": (DECISION_HANDLER, '    letters = _letters([*untold, *taken], verdicts)\n', '    letters = _letters(taken, verdicts)\n'),
    "forecast: tonight's verdict not emailed tonight": (DECISION_HANDLER, '    letters = _letters([*untold, *taken], verdicts)\n', '    letters = _letters(untold, verdicts)\n'),
    "forecast: the email leaves the other half out": (DECISION_HANDLER, '        return next((verdicts[h] for h in HALVES if h != half and h in verdicts), None)\n', '        return None\n'),
    "forecast: a told verdict emailed again": (DECISION_FILES, 'for half, verdict in verdicts.items() if state.read(told_key(half)) is None]', 'for half, verdict in verdicts.items()]'),
    "forecast: the verdicts read with no start": (DECISION_FILES, '    if recipe.start is None:\n        return {}\n', '    if not recipe.on:\n        return {}\n'),
    "forecast: the fetch asked for after its end": (DECISION_FILES, '    if over:\n', '    if False:\n'),
    "forecast: an ended fetch counted as failed nights": (DECISION_HANDLER, '        failed = 0 if over else forecast_files', '        failed = forecast_files'),
    "forecast: the fetch ends with one half": (FREE_FORECAST, '    return all(half in verdicts and not verdicts[half].weather_kept for half in HALVES)\n', '    return any(half in verdicts and not verdicts[half].weather_kept for half in HALVES)\n'),
    "forecast: the fetch ends with both decided": (FREE_FORECAST, '    return all(half in verdicts and not verdicts[half].weather_kept for half in HALVES)\n', '    return all(half in verdicts for half in HALVES)\n'),
    "forecast: the fetch over for a failed half that kept the weather": (FREE_FORECAST, '    return all(half in verdicts and not verdicts[half].weather_kept for half in HALVES)\n', '    return all(half in verdicts and not (verdicts[half].weather_kept and verdicts[half].passed) for half in HALVES)\n'),
    "forecast: a verdict taken by hand": (DECISION_SITE, "    if by_hand and worked_out.taken:\n", "    if False:\n"),
    "forecast: the test run with no start": (DECISION_FORECAST, '    tests = {} if recipe.start is None else', '    tests = {} if not recipe.on else'),
    "forecast: a fail shows the model": (FREE_FORECAST, '    if verdict is None or not verdict.passed:\n', '    if verdict is None:\n'),
    "forecast: a dropped weather still shown": (FREE_FORECAST, '    return "model" if verdict.weather_kept else "plain"\n', '    return "model"\n'),
    "forecast: the pages of decision night on the blend": (DECISION_FORECAST, '    if verdict is None or not verdict.passed:\n', '    if verdict is None or not verdict.passed or half in result.taken:\n'),
    "forecast: a count in the summary": (DECISION_HANDLER, '        return "passed" if verdicts[half].passed else "failed"\n', '        return ("passed" if verdicts[half].passed else "failed") + f", {verdicts[half].happened}"\n'),
    "forecast: a count in an error": (DECISION_TRIAL, 'raise ValueError("no flight was scored by the close, so there is no verdict to take")', 'raise ValueError(f"none of {len(scored_)} flights was scored by the close, so there is no verdict to take")'),
    "trial: a half's verdict taken with flights still waiting": (TRIAL, 'waiting(now.table, now.obs, now.snaps, now.flights, start), start)', '[], start)'),
    "trial: a stored verdict taken for tonight's": (TRIAL, 'taken=stored is None, table=', 'taken=True, table='),
    "trial: the table by the model with its weather": (TRIAL, 'table=table(found, verdict.weather_kept))', 'table=table(found, True))'),
    "trial: tonight's verdict not the one its file gives back": (TRIAL, '        verdict = read_verdict(body(take(half, found, close, start, now.last)))\n', '        verdict = take(half, found, close, start, now.last)\n'),
    "trial: another version's stored verdict followed": (TRIAL, '    if (found.version, found.half) != (TAG, half):\n', '    if found.half != half:\n'),
    "trial: another half's stored verdict followed": (TRIAL, '    if (found.version, found.half) != (TAG, half):\n', '    if found.version != TAG:\n'),
    "notes: a fail by the nearer total said to have passed by it": (PUBLISHER_NOTES, 'if v.passed and v.total == "nearer" else ""', 'if v.total == "nearer" else ""'),
    "notes: the nearer total not said": (PUBLISHER_NOTES, '"passed, by being nearer than the first version\'s" if v.total == "nearer" else part(v.total == "fits")', 'part(v.total != "neither")'),
    "notes: level read from the luck": (PUBLISHER_NOTES, '    if v.ahead == "level":\n', '    if v.luck and v.ahead == "level":\n'),
    "notes: a lead that is no luck said to be": (PUBLISHER_NOTES, '    elif v.luck:\n', '    else:\n'),
    "notes: the two leads changed round": (PUBLISHER_NOTES, '"new" if v.ahead == "model" else "first"', '"first" if v.ahead == "model" else "new"'),
    "notes: the weather said to stay in after it was left out": (PUBLISHER_NOTES, "'stayed in' if v.weather_kept else 'left out'", "'stayed in' if v.passed else 'left out'"),
    "notes: the other half always said to have passed": (PUBLISHER_NOTES, "'has passed' if other.passed else 'did not pass'", "'has passed'"),
    "notes: the verdict's day in UTC": (WORDS_NOTES, "    return written(il_time(board_time))\n", "    return written(board_time)\n"),
    "notes: a count in the verdict's email": (PUBLISHER_NOTES, '    subject = (f"Will It Fly?: the new', '    results += f" It took in {v.flights} flights."\n    subject = (f"Will It Fly?: the new'),
    "forecast: the verdict's email names the sending night's build": (DECISION_HANDLER, '    verdicts = built.forecast.verdicts | taken\n', '    verdicts = {half: replace(v, model_build=build_id, commit=cfg.commit)\n                for half, v in built.forecast.verdicts.items()}\n'),
    "forecast: a verdict stored without the build it was taken on": (DECISION_HANDLER, 'trial.body(verdict))\n', 'trial.body(replace(verdict, model_build=None, commit=None)))\n'),
    "forecast: tonight's email written before the verdict has its build": (DECISION_HANDLER, '    verdicts = built.forecast.verdicts | taken\n', '    verdicts = built.forecast.verdicts\n'),
    "forecast: a marker already there fails the night": (DECISION_FILES, '    except ConditionFailed:\n        log.info(', '    except ConditionFailed:\n        raise\n        log.info('),
    "forecast: a stored verdict that names no build followed": (DECISION_FILES, '        if not (verdict.model_build and verdict.commit):\n', '        if not verdict.commit:\n'),
    "forecast: a stored verdict that names no commit followed": (DECISION_FILES, '        if not (verdict.model_build and verdict.commit):\n', '        if not verdict.model_build:\n'),
    "forecast: an unchanged run passes over a marker's fault": (DECISION_HANDLER, '                        forecast=_forecast(recipe, verdicts, email=verdict_email)) | _measured(\n            seconds, started, runtime, work, None, own, cfg.commit), fault\n', '                        forecast=_forecast(recipe, verdicts, email=verdict_email)) | _measured(\n            seconds, started, runtime, work, None, own, cfg.commit), None\n'),
    "forecast: an unchanged run tells one verdict of two": (DECISION_HANDLER, '_tell(state, mailer, _letters(untold, verdicts))\n', '_tell(state, mailer, _letters(untold[:1], verdicts))\n'),
    "forecast: the table on the deciding night alone": (DECISION_FORECAST, 'tables={half: test.table for half, test in decided.items()})\n', 'tables={half: test.table for half, test in decided.items() if test.taken})\n'),
    "learn: the two halves' score files in one folder": (LEARN, 'path = out / half / f"{last:%Y%m%dT%H%M%SZ}.json"', 'path = out / f"{last:%Y%m%dT%H%M%SZ}-{half}.json"'),
    # A site of another stage of the test than the night's, or by hand than the live recipe's: the wording check reads the
    # stage from the site itself, so it passes one that is whole.
    "forecast: a site of another stage let through": (DECISION_HANDLER, "        _check_stage(out, recipe, verdicts)  # first: at a wrong stage the wording check names pages, not the cause\n", ""),
    "forecast: a dry run passes over the site's stage": (DECISION_HANDLER, "        _check_stage(out, recipe, verdicts)  #", "        mode == \"dry_run\" or _check_stage(out, recipe, verdicts)  #"),
    "forecast: the stage looked at after the wording": (DECISION_HANDLER, "        _check_stage(out, recipe, verdicts)  # first: at a wrong stage the wording check names pages, not the cause\n        _check_wording(out)\n", "        _check_wording(out)\n        _check_stage(out, recipe, verdicts)\n"),
    "forecast: tonight's pass not known to the stage": (DECISION_HANDLER, "        _check_stage(out, recipe, verdicts)  #", "        _check_stage(out, recipe, {half: v for half, v in verdicts.items() if half not in taken})  #"),
    "forecast: a stored pass the build missed let through": (DECISION_HANDLER, "for half, verdict in stored.items()):", "for half, verdict in stored.items() if not verdict.passed):"),
    "forecast: a stored fail the build missed let through": (DECISION_HANDLER, "for half, verdict in stored.items()):", "for half, verdict in stored.items() if verdict.passed):"),
    "forecast: another verdict in a stored one's place let through": (DECISION_HANDLER, "any(built.get(half) != verdict for", "any(half not in built for"),
    "forecast: a site of before the start let through": (DECISION_CHECK, "    if shown.started != started:\n", "    if shown.started and not started:\n"),
    "forecast: a start the recipe has not let through": (DECISION_CHECK, "    if shown.started != started:\n", "    if started and not shown.started:\n"),
    "forecast: a pass the site does not show let through": (DECISION_CHECK, "    if shown.passed != passed:\n", "    if shown.passed and not passed:\n"),
    "forecast: a pass that no verdict gives let through": (DECISION_CHECK, "    if shown.passed != passed:\n", "    if passed and not shown.passed:\n"),
    "forecast: a pass known only once both halves have one": (DECISION_CHECK, "    passed = any(verdict.passed", "    passed = all(verdict.passed"),
    "check: a site of another start let through by hand": (CHECK, "    return 1 if hits or missing or wrong else 0\n", "    return 1 if hits or missing else 0\n"),
    "check: the command speaks of a pass it cannot know": (CHECK, "    if verdicts is None:\n        return None\n", "    verdicts = verdicts or {}\n"),
    # the flight page: each chance with its own line, the weather where it raised one, and the credit
    "views: the first version's rule leads a new chance": (PAGE_FACTS, "lead, weight = leads(own.flights, theirs.flights, w), w.airline", "lead, weight = _first_leads(own.flights, theirs.flights), w.airline"),
    "views: a mix called mostly": (PAGE_FACTS, 'if 2 * part >= whole), "mix")', 'if 2 * part >= whole), "airline")'),
    "views: a history that is exactly half does not lead": (PAGE_FACTS, "if 2 * part >= whole)", "if 2 * part > whole)"),
    "views: a weather line at a number of 1": (PAGE_FACTS, "result.figures[half].yes <= max(1.0, result.figures[half].no)", "result.figures[half].yes < max(1.0, result.figures[half].no)"),
    "views: a weather line where calm days have the higher number": (PAGE_FACTS, "result.figures[half].yes <= max(1.0, result.figures[half].no)", "result.figures[half].yes <= 1.0"),
    "views: a weather line over a chance at its limit": (PAGE_FACTS, "    return all(three.model > three.plain for three in shown)\n", "    return True\n"),
    "views: a weather line beside a stretch at its limit": (PAGE_FACTS, "return all(three.model > three.plain for three in shown)", "return any(three.model > three.plain for three in shown)"),
    "views: a weather line for the first version's chance": (PAGE_FACTS, 'if slot(result, half) == "model" and result.figures[half].on)', 'if slot(result, half) != "plain" and result.figures[half].on)'),
    "views: a weather line with the weather dropped": (PAGE_FACTS, 'if slot(result, half) == "model" and result.figures[half].on)', 'if slot(result, half) != "blend" and result.figures[half].on)'),
    "views: a flag used before the weather number is on": (PAGE_FACTS, 'if slot(result, half) == "model" and result.figures[half].on)', 'if slot(result, half) == "model")'),
    "views: a delay raised on a day already DELAYED": (PAGE_FACTS, "if half == CANCELLATIONS or day.delay.model is not None]", "]"),
    "views: one line for two new chances": (PAGE_FACTS, "*([delay] if delays_ahead else []), replace(cancel, ahead=False),\n               replace(delay, ahead=False)),", "replace(cancel, ahead=False)),"),
    "views: a delay line with no delay chance ahead": (PAGE_FACTS, "*([delay] if delays_ahead else [])", "*([delay] if ahead else [])"),
    "views: a line and a credit on a page with no chance": (PAGE_FACTS, ' or given.headline is None:\n', ':\n'),
    "views: no mark on a flag of no": (PAGE_FACTS, "weather={fid: ahead[fid].flag.value for fid in used},", 'weather={fid: "yes" for fid in used if ahead[fid].flag.value == "yes"},'),
    "views: the credit left out of the footer": (VIEWS, "credit=shown.credit, started", "credit=False, started"),
    "views: the credit left out beside the weather line": (VIEWS, "{words.bad_weather(note, e, d)} {_credit()}</p>')", "{words.bad_weather(note, e, d)}</p>')"),
    "views: the weather line outside its day's chances": (VIEWS, """    if note:
        out.append(f'<p class="weather">{words.bad_weather(note, e, d)} {_credit()}</p>')
    return "\\n".join([*out, "</div>"])""", """    out.append("</div>")
    if note:
        out.append(f'<p class="weather">{words.bad_weather(note, e, d)} {_credit()}</p>')
    return "\\n".join(out)"""),
    "views: the weather line before the pairs": (VIEWS, """        out.append(f'<p class="weather">{words.bad""", """        out.insert(1, f'<p class="weather">{words.bad"""),
    "views: the airline's one direction in the first version's delay line": (PAGE_FACTS, "counts = pooled.counts(half, result.pooled_, key, airline)[:2] if new else ()", "counts = pooled.counts(half, result.pooled_, key, airline)[:2] if new or half == DELAYS else ()"),
    "views: an airline of few flights named second": (PAGE_FACTS, 'second="airline" if theirs.flights >= weight else "airport"', 'second="airline"'),
    "views: the next flight on the first version after a pass": (PAGE_FACTS, "getattr(self.next[half], self.slots[half])", "self.next[half].blend"),
    "views: since read from the last cancellation known": (PAGE_FACTS, "    return own, theirs, gone[0].last_cancelled\n", "    return own, theirs, first[0].last_cancelled\n"),
    "views: a bad week's dates dropped for another week's": (VIEWS, " and seen.number.week == own.week))", "))"),
    "views: an airline's dates dropped for another week's": (VIEWS, " and seen.airline.week == whose.week))", "))"),
    "views: the other airport named for a flight to Ben Gurion itself": (PAGE_FACTS, "away = [code for code in day.flag.at if code != weather.HOME]", "away = day.ahead.airport in day.flag.at"),
    "views: a heavy rule between the two lines": (VIEWS, "(\" upper\" if upper else \"\")", '""'),
    "words: a counted day named bare at 06:00": (WORDS, "if local.hour < 6 else", "if local.hour <= 6 else"),
    "words: a counted moment in UTC": (WORDS, "    local = il_time(upto)\n", "    local = upto\n"),
    "words: an airline with no flight counted as 0 flights": (WORDS, '        line = f"mostly {everyone} {short} and none of {{airlines}} could be counted."\n', '        line = f"mostly {everyone} {short} and so is {{airlines}} ({_flights(theirs.flights)})."\n'),
    "words: an airline with no departure counted as 0 departures": (WORDS, " and there's no record yet of any of {{counted}} flying.", " and so is {{airlines}} (0 {kind} that flew)."),
    "words: no record of an airline whose flights were cancelled": (WORDS, "no record yet of any of {{counted}} flying.", "no record yet of any of {{counted}}."),
    "words: no record of a number's and its airline's cancelled flights": (WORDS, ", or of any of {{ways}} flying.", ", or of any of {{ways}}."),
    "words: the first version's delay line in departures": (WORDS, 'kind = ways if b.new else "flights"', "kind = ways"),
    "words: a plane due to land there on an arrival": (WORDS, "{'leave' if note.arrival else 'land'} there", "land there"),
    "forecast: a flight that flew among the cancelled ones behind a count": (POOLED, "        if k:\n            found.setdefault", "        if True:\n            found.setdefault"),
    "forecast: the first cancelled flight for the last": (POOLED, "max(f.key[2] for f in fs)", "min(f.key[2] for f in fs)"),
    "style: a heavy rule under each of the two lines": (STYLE, ".worked.upper { padding-bottom: 0; border-bottom: 0; }", ".worked.upper { padding-bottom: 0; }"),
    "style: How this works without its space": (STYLE, "main > section:not([class]) > p, main > section", "main > section"),
    "style: How this works without its heavy rules": (STYLE, "main > h2, main > section:not([class]) > h2 { margin-top: 56px;", "main > h2 { margin-top: 56px;"),
    "style: the weather's credit on the rule under it": (STYLE, "  #now .weather { margin-bottom: 12px; }\n", ""),
    "style: How this works' headings a desktop's way apart on a phone": (STYLE, "  main > h2, main > section:not([class]) > h2 { margin-top: 40px; }", "  main > h2 { margin-top: 40px; }"),
    # "How this works", the front page and the footer once the forecast model's test has a start (docs/forecast-model-words.md,
    # W-how, W-mean and W-page-24): the facts given, which approved lines stand in which state, and the lines themselves
    "views: the test's section without a start": (VIEWS, "    if facts is not None:\n        opening = words.how_opening", "    facts = facts or HowFacts(\"forecast-v1\", updated.date(), updated.date(), updated, (60, 1000, 1), False, *(HalfFacts(half, (100, 14), \"blend\", None, None, None) for half in (DELAYS, CANCELLATIONS)))\n    if facts is not None:\n        opening = words.how_opening"),
    "forecast: facts for the page before a start": (PAGE_FACTS, "    if start is None:\n        return None\n", "    start = start or result.last\n"),
    "views: an undecided half's table shown": (PAGE_FACTS, "        if h.verdict is None:\n", "        if h.verdict is None and h.table is None:\n"),
    "views: the results follow tonight's flights": (VIEWS, "words.took_in(h.half, v.flights,", "words.took_in(h.half, h.table.flights,"),
    "views: the other half's verdict": (VIEWS, "        v = h.verdict\n", "        v = (facts.delays.verdict or h.verdict)\n"),
    "views: a share under 10": (VIEWS, "words.table_cell(first_k, first, trial.SHARE_FLOOR)", "words.table_cell(first_k, first, 1)"),
    "views: the front page's weather before a pass": (FORECAST_SITE, "weather=started and bool(facts.weathered)", "weather=started and facts.delays.verdict is not None"),
    "views: the front page never names the weather": (FORECAST_SITE, "weather=started and bool(facts.weathered)", "weather=False"),
    "views: the weather named for a version that left it out": (PAGE_FACTS, 'for h in self.halves if h.slot == "model")', 'for h in self.halves if h.slot != "blend")'),
    "views: the weather's step for a version that left it out": (VIEWS, '    if h.slot == "model":\n        steps.append', '    if True:\n        steps.append'),
    "views: the level of a half that is not new": (PAGE_FACTS, 'None if held == "blend" else result.figures[half])', "result.figures[half])"),
    "views: what an error is under each half": (VIEWS, "        if h.half == decided[0]:\n", "        if True:\n"),
    "views: how to read the table under each table": (VIEWS, "        if h.half == decided[-1]:\n", "        if True:\n"),
    "views: two tables read in one half's word": (VIEWS, "words.how_to_read(tuple(decided),", "words.how_to_read((h.half,),"),
    "views: the first version's start left to be heard as the new one's": (VIEWS, "airport, e(words.FIRST_COUNTS),", "airport, \"It only counts what the airport's list has shown.\","),
    "views: the line on the cut under each half": (VIEWS, "            cut_told = True\n", ""),
    "views: the line on the cut with whole counts": (VIEWS, "        if not cut_told and any(count.denominator != 1 for count in v.tenth):\n", "        if not cut_told:\n"),
    "views: a lead past luck called luck": (PAGE_FACTS, 'luck = h.verdict.luck or h.verdict.ahead == "level"', "luck = True"),
    "views: a level error by the range": (PAGE_FACTS, 'luck = h.verdict.luck or h.verdict.ahead == "level"', "luck = h.verdict.luck"),
    "views: how the delays count left out": (PAGE_FACTS, '*(["W-how-18"] if DELAYS in new else [])', '*(["W-how-18"] if new == {DELAYS} else [])'),
    "views: the rules fixed on the day of the start": (PAGE_FACTS, "fixed_on=first_day - timedelta(days=1)", "fixed_on=first_day"),
    "views: the start's day in UTC": (PAGE_FACTS, "    first_day = words.il_time(start).date()\n", "    first_day = start.date()\n"),
    "views: the weather's source in the present after the fetch": (VIEWS, "words.weather_source(facts.weather_over,", "words.weather_source(False,"),
    "views: one page's footer not told of the start": (FORECAST_SITE, "views.cancellations_page(flights_, last_check, started)", "views.cancellations_page(flights_, last_check)"),
    "words: two different figures printed alike": (WORDS, '        if a == b or Decimal(one.replace(",", "")) != Decimal(other.replace(",", "")):\n', "        if True:\n"),
    "words: 12.0 beside 12": (WORDS, '        if a == b or Decimal(one.replace(",", "")) != Decimal(other.replace(",", "")):\n', "        if a == b or one != other:\n"),
    "words: the total's figures always whole": (WORDS, '        if within if which == "fits" else not within and further_off == (which == "nearer"):\n', "        if True:\n"),
    "words: the first version's sum not looked at": (WORDS, ' else not within and further_off == (which == "nearer"):\n', " else not within:\n"),
    "words: the footer changed before the start": (WORDS, ' if started else ESTIMATES\n', ' if True else ESTIMATES\n'),
    "words: the new version's lead given to the first": (WORDS, "{'new' if ahead == 'model' else 'first'} version was ahead", "{'first' if ahead == 'model' else 'new'} version was ahead"),
    "words: a close in UTC": (WORDS, "scheduled up to {written(il_time(close))}", "scheduled up to {written(close)}"),
    "sentences: short histories by the learned weight": (SENTENCES, "t.flights < SHORT_HISTORY", 't.flights < __import__("timeline.recipe").recipe.WEIGHTS.get("cancellations", (0, SHORT_HISTORY))[1]'),
    # The upload check of the forecast model's pages (docs/forecast-model-words.md, W-check): how far its test has come, a
    # line for each chance, the weather's credit and its line, and nothing new before its time
    "check: the old footer after the start": (CHECK, "estimates(stage.started)", "estimates(False)"),
    "check: the new footer before the start": (CHECK, "estimates(stage.started)", "estimates(True)"),
    "check: a mention of the test's section is a start": (CHECK, 'rf"<h2(?: [^>]*)?> ?{THE_TEST} ?</h2>"', 'rf"{THE_TEST}"'),
    "check: new words before the start": (CHECK, "    if stage.passed:\n        return []\n", "    if stage.passed or not stage.started:\n        return []\n"),
    "check: the weather before a pass": (CHECK, 'passed)" for what in early]', 'passed)" for what in early if not (stage.started and "eather" in what)]'),
    "check: the weather's mark with no pass": (CHECK, "early = [MARK] if MARK in raw else []", "early = []"),
    "check: bad weather before a pass in any case": (CHECK, " if what in text]", " if what.lower() in text.lower()]"),
    "check: a lead word with no pass": (CHECK, '(BAD_WEATHER, *(f"{lead} Worked out" for lead in LEADS.values()))', "(BAD_WEATHER,)"),
    "check: a lead word refused after a pass": (CHECK, "    if stage.passed:\n        return []\n", ""),
    "check: a pass read outside a verdict's line": (CHECK, "(?:Delays|Cancellations): the new version passed", "the new version passed"),
    "check: a cancellation's pass not seen": (CHECK, "(?:Delays|Cancellations): the new version passed", "Delays: the new version passed"),
    "check: one line for two chances": (CHECK, '    if not stage.passed:\n        return ["worked-out line"]', '    if True:\n        return ["worked-out line"]'),
    "check: a line asked for with no chance of its kind": (CHECK, "            if kind in kinds and not re.search(", "            if not re.search("),
    "check: a chance's line read in any case": (CHECK, '{WORKED_OUT.pattern}", text)]', '{WORKED_OUT.pattern}", text, re.I)]'),
    "check: a hidden line counted as shown": (CHECK, "_worked_out(shown_text(raw), stage)", "_worked_out(text, stage)"),
    "check: hidden by any word of a tag": (CHECK, "\\shidden(?=[\\s>])", "hidden"),
    "check: a line gone in both forms named twice": (CHECK, "stage) if line not in lines]", "stage)]"),
    "check: a missing line not said to be missing": (CHECK, 'return f"missing the {which}"', "return which"),
    "check: the credit not needed": (CHECK, "owed = lines + 1 if lines or MARK in raw or name == EXPLAINER else 0", "owed = 0"),
    "check: the credit beside a line not needed": (CHECK, "owed = lines + 1 if", "owed = 1 if"),
    "check: the credit needed for a flag of yes alone": (CHECK, "if lines or MARK in raw or", "if lines or MARK_YES in raw or"),
    "check: the credit on how-it-works not needed": (CHECK, "or MARK in raw or name == EXPLAINER else 0", "or MARK in raw else 0"),
    "check: the credit's link not needed": (CHECK, "min(text.count(CREDIT), raw.count(CREDIT_LINK))", "text.count(CREDIT)"),
    "check: the credit's words not needed": (CHECK, "min(text.count(CREDIT), raw.count(CREDIT_LINK))", "raw.count(CREDIT_LINK)"),
    "check: bad weather without its mark": (CHECK, "    if lines and MARK_YES not in raw:\n", "    if False:\n"),
    "check: bad weather without what it raised": (CHECK, "    if lines and RAISED not in text:\n", "    if False:\n"),
    "check: bad weather read in any case": (CHECK, "text.count(BAD_WEATHER)", "text.lower().count(BAD_WEATHER.lower())"),
    "check: the licence not needed": (CHECK, "    if name == EXPLAINER and LICENCE_LINK not in raw:\n", "    if False:\n"),
    "check: the licence line only while the fetch runs": (CHECK, ', "This site changed the data")', ",)"),
    "check: the line on the change of the data not needed": (CHECK, "    if name == EXPLAINER and not any(line in text for line in CHANGES):\n", "    if False:\n"),
    "check: the weather's lines asked for before the start": (CHECK, "        if stage.started:\n            lacking +=", "        if True:\n            lacking +="),
}

MUTATIONS = {name: (MODEL, old, new) for name, (old, new) in MODEL_MUTATIONS.items()} | COLLECTOR_MUTATIONS


def verdict(returncode: int) -> str:
    """CAUGHT when pytest says a test failed, MISSED when every test passed, ERROR for any other exit."""
    if returncode == ExitCode.TESTS_FAILED:
        return "CAUGHT"
    if returncode == ExitCode.OK:
        return "MISSED"
    return "ERROR"


def _exit_name(returncode: int) -> str:
    try:
        return ExitCode(returncode).name
    except ValueError:  # a signal, or a code pytest does not define
        return "not pytest's"


def _telling_line(run: subprocess.CompletedProcess) -> str:
    """The line of pytest's output that names why it could not run the tests: its last `E ` line (a collection
    error's exception; the `ERROR` line after it names only the file), else its last `ERROR` line (a test file or
    id not found), else its last line."""
    lines = [line for line in (run.stdout + run.stderr).splitlines() if line.strip()]
    exception = [line for line in lines if line.startswith("E ")]
    error = [line for line in lines if line.startswith("ERROR")]
    return (exception or error or lines or ["(no output)"])[-1]


def _write(path: Path, text: str) -> None:
    """Write `text` to `path` and delete its module's cached bytecode (see the docstring)."""
    path.write_text(text)
    for cached in (path.parent / "__pycache__").glob(f"{path.stem}.*.pyc"):
        cached.unlink()


# Seconds to read the rest of a run's output when it ended in time but its pipes stayed open past the limit: its group
# is killed by then, so what is left is already in the pipes, unless a process that left the session still holds them.
DRAIN_SECONDS = 5


def _kill_group(pid: int) -> None:
    """Kill every process in the session run_limited started for `pid`. A group with nothing left to kill is no
    error: only its exited, unreaped first process (macOS answers PermissionError), or nothing at all."""
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_limited(args: list[str], limit: float, drain: float = DRAIN_SECONDS,
                **popen) -> subprocess.CompletedProcess | None:
    """Run `args` to its end and return its exit code and output; None when it runs past `limit` seconds. It runs
    in a session of its own, so that past the limit, or on a Ctrl-C (which a session of its own does not get from
    the terminal), everything it started (a test's own subprocess, a shell script under test) is killed with it."""
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
                          **popen) as process:
        try:
            stdout, stderr = process.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            # The run may have ended in time, a process it started still holding the pipes: its exit code stands.
            code = process.poll()
            _kill_group(process.pid)
            if code is None:
                process.wait()  # not communicate(): a process that escaped the kill could hold the pipes open
                return None
            try:
                stdout, stderr = process.communicate(timeout=drain)  # the rest of its output, its group killed
            except subprocess.TimeoutExpired as late:  # a process that left the session holds the pipes: stop reading
                stdout, stderr = ((part or b"").decode(errors="replace") for part in (late.stdout, late.stderr))
            return subprocess.CompletedProcess(args, code, stdout, stderr)  # the pipes close as the `with` ends
        except BaseException:
            _kill_group(process.pid)
            process.wait()
            raise
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def main(wanted: list[str]) -> int:
    """Run every mutation, or with `wanted` only those whose name contains one of its strings."""
    chosen = {name: m for name, m in MUTATIONS.items() if not wanted or any(w in name for w in wanted)}
    if not chosen:
        print(f"No mutation name contains any of {wanted}.")
        return 2
    env = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}  # see the docstring: a cached .pyc could run the last break
    originals = {}
    missed = []
    errors = []
    timed_out = []
    try:
        for name, ((rel, tests), old, new) in chosen.items():
            path = ROOT / rel
            original = originals.setdefault(path, path.read_text())
            if original.count(old) != 1:
                print(f"STALE  {name}: the text to break occurs {original.count(old)} times in {rel}; update this script")
                missed.append(name)
                continue
            _write(path, original.replace(old, new))
            try:
                run = run_limited([sys.executable, "-m", "pytest", *tests, "-q", "-x", "-p", "no:cacheprovider"],
                                  TIME_LIMIT, cwd=ROOT, env=env)
            finally:
                _write(path, original)
            if run is None:
                print(f"TIMEOUT {name}: pytest ran past the {TIME_LIMIT:g} s limit and was killed; counted as caught")
                timed_out.append(name)
                continue
            outcome = verdict(run.returncode)
            if outcome == "ERROR":
                print(f"ERROR  {name}: pytest exited {run.returncode} ({_exit_name(run.returncode)}), not a test "
                      f"failure: {_telling_line(run)}")
                errors.append(name)
            else:
                print(f"{outcome} {name}")
                if outcome == "MISSED":
                    missed.append(name)
    finally:
        for path, original in originals.items():
            _write(path, original)
    found = (f" Missed: {missed}" if missed else "") + (f" Errors: {errors}" if errors else "")
    print("Files restored." + (found or " Every mutation was caught.")
          + (f" Timed out, counted as caught: {timed_out}" if timed_out else ""))
    return 1 if missed or errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
