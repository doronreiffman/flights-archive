# The nightly site publish (q23) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Grade**, quoted from the design (`docs/nightly-site.md:3`):

> Grade: production-lean, the data model's own grade ([data-model.md](data-model.md)): tested code, a mutation check (the code is broken on purpose and a test must fail), a fresh review before anything ships. Cheap, boring infrastructure: one function, one schedule, one small private bucket, one email topic.

**Goal:** A Lambda function in a stack of its own, `flights-archive-publish`, that runs once a night at 02:00 UTC. It reads the newest nightly model, builds the site with `timeline.build.build()`, checks it, and uploads it in an order that leaves no dead link. It writes a dated note of each publish, write-once. It emails the owner only when an airline starts to need a spoken name, and it reports to healthchecks.io. The build gains four sentence checks and a fallback name, and the site's words change where the design says. Two scripts go with it: one deploys the stack, the other compares a dry run with a Mac build, file by file.

**Architecture:** Two halves.
- **In `src/timeline/` (not frozen):**
  - `build.render()` and `build.build()` hand back the night's facts beside the files.
  - A new `sentences.py` holds the four checks, called beside `blend.flat_delays`.
  - `names.py` gains the fallback name and the waiting list, and `views.flight_page` uses the fallback where the build stops today.
- **A new package, `src/publisher/`,** written as `src/nightly/` is:
  - a plain `run()` given its three buckets, its clock, its ping, its mailer and its build function, and a thin `handler()` that wires the real ones;
  - it reuses `nightly`'s S3 bucket, `ping`, `Runtime`, extension check and `Sampler`.
- **The infrastructure** sits in `publish-stack/`: the template, a `samconfig.toml` of its own, and the layer with DuckDB and `tzdata`.
- **Two scripts:** `scripts/deploy_publish.sh` deploys it; `scripts/publish_check.py` compares a dry run with a Mac build.

**Tech Stack:** Python 3.13 (`.venv`, 3.13.18 on this Mac), boto3 1.43.119 (`src/requirements.txt`), DuckDB 1.5.6 (both layers and `requirements-dev.txt`), `tzdata` (new: the layer and `requirements-dev.txt`, Task 9), AWS SAM (CLI 1.170.0 on this Mac), pytest 9 (9.2.0) with botocore's `Stubber`, cfn-lint 1.58.0, POSIX `sh`. Versions read with `.venv/bin/pip list` and `sam --version` on 2026-12-10.

**Spec:** `docs/nightly-site.md` at 3cddf92, approved by the owner on 2026-12-10. Its "Approved by me (2026-12-10)" section settles every word, name, number and designer's call. Item 7 there: the `origin/main` rule for the deploy script is **not** built. Executors read the design sections their task names; the design's words win over any paraphrase here.

## Global Constraints

- **Cost**, as the design gives it ("Cost"): "About $0.37 a month at list price, $0.22 if Lambda's free allowance covers the run time." healthchecks.io stays on its free plan. No paid service is added.
- **Running things.**
  - Everything runs with `.venv/bin/...` and `PYTHONPATH=src`. One test file: `PYTHONPATH=src .venv/bin/pytest -o addopts="" -q tests/<file>`.
  - macOS has no `timeout`: use `perl -e 'alarm N; exec @ARGV' <command>`.
  - The shell is zsh: read `$?` on a command without a pipe, and write flags out, never in one unquoted variable.
- **The record (frozen).**
  - No task edits `src/model/`, `src/timeline/load.py`, `counting.py`, `rates.py` or `record.py` (tag `record-v1`).
  - No code wraps, patches or assigns to anything in them, even at run time. New code reads what they return.
  - A task that finds it needs such a change stops and reports to the main session, and the owner is asked.
  - At every commit, `git diff main -- src/model src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py` prints nothing.
- **The other stacks do not change.** At every commit, `git diff main -- template.yaml samconfig.toml site-template.yaml model-stack src/collector src/nightly src/requirements.txt scripts/publish.sh scripts/deploy_nightly.sh` prints nothing. `scripts/publish.sh` stays the fallback, as it is.
- **What `src/publisher/` may import:** the standard library, `boto3`, `botocore`, `duckdb`, `model`, `nightly` and `timeline`.
  - Never `collector` or `timeline.record`, and no HTTP library of its own. It pings only through `nightly.handler.ping`.
  - It never calls data.gov.il or iaa.gov.il. Task 8's test holds all of this.
- **Times.**
  - Every time `src/publisher/` makes or writes is timezone-aware UTC, and `run()` refuses a naive clock.
  - The model's times (`Facts.board_time` among them) are naive UTC: mark them with `.replace(tzinfo=timezone.utc)`, never with a naive `astimezone()`. This Mac's zone is Asia/Jerusalem and CI's is UTC, so a naive conversion is wrong here and still passes in CI.
- **Agents do not deploy.** No task makes an AWS call, runs `sam deploy`, pushes or calls `gh`.
  - The one `sam build` is Task 9's, into `publish-stack/.aws-sam/` (ignored by `.gitignore`'s `.aws-sam/`), without Docker.
  - Every deploy, AWS write, schedule change and push is the owner's ("Deploy and prove").
- **Tests stay outside the checkout.** They never write under the checkout: every model, site and work folder sits under `tmp_path`.
  - No task reads `data/raw` or `data/receipts`.
  - Task 2's reference test reads `data/model-20261210T074913Z-6beddde9/` read-only, and skips where it is missing.
- **No secrets in the repository:** no healthchecks.io address, credentials or email address. Tests use `https://hc-ping.com/abc` and `owner@example.invalid`.
- **The suite passes at every commit**, with coverage at 95% or more: `PYTHONPATH=src .venv/bin/pytest --cov=collector --cov=model --cov=nightly --cov=timeline --cov-fail-under=95`. From Task 4 on, add `--cov=publisher`.
- **The mutation check.** `scripts/mutation_check.py` edits files in place: run it alone, with nothing else running from the checkout.
  - Every new entry goes in `COLLECTOR_MUTATIONS`, with a target constant named in its task.
  - Entry names start with their area: "names: ", "views: ", "site: ", "sentences: ", "publisher: ", "publish stack: ", "publish layer: ", "publish samconfig: ", "dev requirements: ", "deploy publish: ", "publish check: ".
  - Entries are picked by target file, not by name, since older entries carry no prefix.
  - Each task runs the entries of the files it touched. The guard below stops an empty list, which would run them all:

  ```sh
  PYTHONPATH=scripts .venv/bin/python -c 'import sys, mutation_check as m
  names = [n for n, ((f, _), _, _) in m.MUTATIONS.items() if f in sys.argv[1:]]
  sys.exit(m.main(names) if names else "no entries target " + " ".join(sys.argv[1:]))' <files the task changed>
  ```

  Expected: every entry CAUGHT, none STALE, none ERROR. Before that, after any edit to a file that entries target, check in seconds that every entry's text is found exactly once:

  ```sh
  PYTHONPATH=scripts .venv/bin/python -c 'import mutation_check as m
  stale = [n for n, ((f, _), old, _) in m.MUTATIONS.items() if (m.ROOT / f).read_text().count(old) != 1]
  print(stale or "every entry found once")'
  ```

  Each entry's break must leave its module importable (`scripts/mutation_check.py`'s docstring), and the test named with it must be one that fails. Target tests run in CI, so no entry targets `tests/test_sentences_reference.py`.
- **Implementers and reviews.**
  - Implementers are chosen one tier above the subagent-driven-development skill's cost guidance: transcription → Sonnet, integration → Opus, architecture → Fable; never Haiku.
  - A fresh Opus reviewer reads each task's diff before its track moves on. A fresh Fable reviewer reads the whole branch once (Task 12).
  - A reviewer's finding, or an implementer's note, is checked against its source before it is folded in.
- **Documents in this repository are public.**
  - Neutral voice. "I" and "my call" appear only in the owner's own approved words.
  - Agents' work is named neutrally, with model names.
  - No pointer to files outside the tracked tree.
- **Approved words are copied exactly:** sentence 1, the "How it's built" sentence, the eight names, and the terms.md and publishing.md wording (design, "Approved by me", items 1, 2, 4, 5). Typographic quotes and apostrophes are kept as the design writes them.
- **Baseline at 3cddf92** (run 2026-12-10):
  - `PYTHONPATH=src .venv/bin/pytest -o addopts="" --collect-only -q` collects 1,882 tests;
  - `scripts/mutation_check.py` holds 850 entries;
  - all were caught on main (CI 48329170065); the full check took about 25 minutes (the project's notes).

**Main-session steps**, run by the main session, never by an implementer, and marked "(main session)":
- before Task 1, a read-only pre-flight scan of this plan against the design and the code (Opus), its findings checked against their sources and recorded under "Deviations";
- the joins of the two tracks (below), each followed by the stale check and the full suite;
- the whole-branch review (Task 12) and the full mutation check, alone (Task 14);
- every commit that records a result, every push and the merge, each on the owner's go, after `gh auth status` shows `doronreiffman`.

The design's "Deploy and prove" is the owner's, at the end of this plan.

## Review Focus

The input classes and failure modes the design implies but its test table does not name, most likely first. Each has its test in the owning task.

1. **A warm Lambda start.** `/tmp` still holds last night's work folder (`model/`, `site/`, `site.building/`), and the current folder may be inside a folder since removed.
   - Expected: the work folder is emptied before anything else, the build runs with the work folder as its current folder, and the current folder is restored after a success and after a failure.
   - Test: `test_a_warm_start_empties_the_work_folder_and_restores_the_current_folder` (Task 8).
2. **The pointer moves during the night**, because a model run by hand, or a late one, lands at 02:00.
   - Expected: the night publishes the build it read first, and its state and dated note name that build.
   - Test: `test_the_pointer_moving_mid_night_changes_nothing` (Task 8).
3. **A state file or a manifest this code did not write**: edited by hand, an older or a later format, or a table missing from the manifest.
   - Expected: the night fails before any upload, writes nothing, and the reason goes to `/fail`.
   - Tests: `test_an_unreadable_state_is_refused` (Task 7), `test_an_unreadable_state_fails_before_any_upload` (Task 8), `test_a_manifest_without_a_table_fails` (Task 6).
4. **The owner's Mac, whose zone is Asia/Jerusalem.** The board's age and the note's times must come out the same as in CI.
   - Expected: under the `israeli_machine` fixture, a board 25 hours old passes and one 27 hours old fails, and `published_at` is the UTC instant.
   - Tests: `test_the_age_limit_on_an_israeli_machine` (Task 8), `test_the_note_reads_utc_on_an_israeli_machine` (Task 7).
5. **A site bucket not as last night left it**: empty after a takedown, or holding a key the build does not make (a file placed by hand).
   - Expected: an empty bucket gets every file as new, the front page last. A foreign key is deleted after every upload and counts toward the 25.
   - Tests: `test_an_empty_bucket_gets_every_file_with_the_front_page_last` and `test_a_key_the_build_does_not_make_is_deleted_after_every_upload` (Task 5).

## Order, and why

- **Task 1 comes first, alone.** Every later part reads what the build hands back.
- **Then two tracks**, at most two builders at once, since a slowed machine could cut off a mutation run, which the check counts as caught.
  - Track A, in the main checkout: Task 2, then Task 3.
  - Track B, in a git worktree: Tasks 4, 5, 6 and 7, in that order. Task 7 needs Task 1's `names.fallback`; Tasks 4 to 6 need nothing from Tasks 1 to 3 (Task 4's one test that needed Task 2 moved to Task 8).
  - A worktree has no `.venv/` and no `data/` (both ignored). Its builder runs the main checkout's venv by its absolute path (`<main checkout>/.venv/bin/...`, given in the builder's brief), from the worktree's root; `PYTHONPATH=src` then picks up the worktree's own code. Tests that need `data/` skip there, as in CI.
  - The main session joins Track B onto the branch before Task 8.
  - The only file both tracks change is `scripts/mutation_check.py`. Track A adds its constants and entries after the existing timeline entries; Track B adds its own at the end of `COLLECTOR_MUTATIONS`. The join is mechanical; after it, run the stale check and the full suite.
- **Task 8** puts the night together and holds the design's whole path.
- **Then two tracks again:** Task 9 then Task 10 (the stack, then the script that deploys it, whose tests read Task 9's `samconfig.toml`), beside Task 11 (the proof script, which reads Task 8's dry-run file). They share no file but `scripts/mutation_check.py`.
- **Task 12** reviews the whole branch before the documents describe it; Task 14 measures the counts the documents carry.

| Task | What | Implementer | Track |
|---|---|---|---|
| 1 | The build hands back the night's facts; the fallback name; the eight names | integration (Opus) | first, alone |
| 2 | The sentence checks, and the reference test | integration (Opus) | A |
| 3 | The words that change on the site | transcription (Sonnet) | A |
| 4 | The site bucket and the built folder; coverage in CI | integration (Opus) | B |
| 5 | The upload: plan, guards, order, the listing after | integration (Opus) | B |
| 6 | Reading the model | integration (Opus) | B |
| 7 | The state, the dated note and the email | integration (Opus) | B |
| 8 | The night: `run()` and the handler | integration (Opus) | joined |
| 9 | The stack: template, `samconfig.toml`, layer; `tzdata`; lint in CI | integration (Opus) | C |
| 10 | The deploy script | integration (Opus) | C |
| 11 | The proof script | integration (Opus) | D |
| 12 | Whole-branch review | Fable reviewer (main session) | |
| 13 | Documents, at the merge | transcription (Sonnet) | |
| 14 | Final verification | main session | |
| – | Deploy and prove | the owner, at the terminal | |

**Coverage of the design.**
- **"What one night does", steps 1 to 13, and the drill:** Task 8, built from Tasks 4 to 7.
- **1, "Trigger":** Task 9 (the schedule, no retries, one run at a time, `DISABLED` by default, the test against the model's start plus its timeout). The second run a day is not built.
- **2, "Reading the model":** Task 6, with the night's order in Task 8.
- **3, "The build and its checks":**
  - Task 1: the facts, the fallback and the waiting list;
  - Task 2: the sentence checks;
  - Task 3: sentence 1's new words;
  - Task 8: "Freshness" and "The wording check".
- **4, "Upload":** Tasks 4 and 5, with Task 8 for where the upload sits in the night.
- **5, "Stack and permissions":**
  - Task 9;
  - Task 7: the state file and the dated note;
  - "What this plan decided": the stronger lock.
- **6, "Sizing":** Task 9 (the settings) and Task 8 (what each night logs). The rules for acting come at the owner's step 11.
- **7, "Alerts and the summary":** Task 8. The checks themselves are the owner's.
- **8, "The email":** Tasks 7 and 8, with the topic in Task 9.
- **9, "The terms reminder":** the owner's step 2 and the documents.
- **10, "Packaging and time-zone data":** Task 9 (the layer, the pins, `PYTHONTZPATH`) and Task 8 (the work folder as the current folder, the extension check).
- **"Words that change on the site":** Task 1 (the names) and Task 3 (the rest).
- **"Tests and mutation checks", row by row:**
  - reading the model: Task 6;
  - nothing new, freshness, wording check, dry run, pings, drill: Task 8;
  - sentence checks: Task 2;
  - names fallback: Task 1;
  - file types: Task 4;
  - guards, upload order, the listing after: Task 5;
  - email, state, dated note: Tasks 7 and 8;
  - template and packaging: Task 9;
  - deploy script: Task 10;
  - proof script: Task 11;
  - CI's lint and coverage: Tasks 9 and 4.
- **"Deploy and prove", "Takedown", "The Mac's role":** the owner's checklist and the documents.
- **"Changes to other documents":** Task 13 (at the merge) and checklist step 10 (once live).

## What this plan decided

The design leaves these to the plan.

- **Names.**
  - Code and stack: the package `src/publisher/` (`bucket.py`, `site.py`, `upload.py`, `source.py`, `notes.py`, `handler.py`); the stack `flights-archive-publish` in `publish-stack/` (`template.yaml`, `samconfig.toml`, `layer/requirements.txt`); the scripts `scripts/deploy_publish.sh` and `scripts/publish_check.py`; the work folder `/tmp/publish`.
  - Environment: `MODEL_BUCKET`, `SITE_BUCKET`, `STATE_BUCKET`, `TOPIC_ARN`, `COMMIT`, `HEALTHCHECK_URL`, `PYTHONTZPATH` (empty).
  - Template: resources `StateBucket`, `PublishTopic`, `DuckDBLayer`, `PublishFunction` and `PublishLogs` (log group `/flights-archive-publish/publish`); parameters `ModelBucketName`, `SiteBucketName`, `HealthcheckUrl`, `AlertEmail`, `Commit`, `ScheduleState`; outputs `StateBucketName`, `PublishFunctionName`, `PublishTopicArn`, none exported.
  - State-bucket keys: `state/published.json`, `published/<YYYYMMDDTHHMMSSZ>.json` (the dated notes) and `dry-run/<YYYYMMDDTHHMMSSZ>.json`.
  - Events: `{"drill": true}`, `{"dry_run": true}`, and anything else publishes.
- **What the build hands back.**
  - `render()` returns `Site(files, facts)` and `build()` returns `Built(counts, facts)`.
  - `Facts` holds the board time, the story, the waiting list, the fallback list and the four readings.
  - The tables are loaded once, and the work stays in `render()`.
- **Where the checks and the fallback live.**
  - The four checks are in `src/timeline/sentences.py`, called in `render()` straight after `blend.flat_delays`.
  - `names.fallback()` and `names.waiting()` are in `src/timeline/names.py`.
  - The fallback is applied in `views.flight_page`, on the pages where it raises today.
  - The build's stop becomes the list of airlines whose pages used the fallback.
- **`check_sentences`, a keyword for tests only.** `render()` and `build()` take `check_sentences: bool = True`. The command line, the function and the proof script never pass it.
  - Why it exists: every made-up model in the suite fails sentence 5's floor, which needs 10 cancelled flights from 5 airlines on 5 days (`rates.FLOOR_*`). Without the keyword, every existing site test would stop. See "Design and code", 1.
- **The upload runs 8 files at once within each phase** (`UPLOAD_WORKERS = 8`, one shared client).
  - Each phase finishes before the next starts, and the front page goes up alone, last.
  - Eight is a starting value. The first publish's `seconds.upload` is recorded, and the figure is revisited at step 11.
  - Why: a year on the site holds about 4,600 files (the design's guess), and one at a time would stretch the mixed window.
- **The file-name rule.** A key must fully match `[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*`; anything else stops the night.
  - The build's page names use only `[A-Za-z0-9-]` (`flights._safe`), and every file of the scratch build of the reference model matches (checked 2026-12-10). Only the top-level marker `.timeline-site` falls outside, and it is never sent.
  - The content types equal `publish.sh`'s by a test that reads its five `upload '*.<ext>' '<type>'` lines and its `--cache-control 'max-age=300'`.
- **The site code's fingerprint** (`SITE_CODE_SHA256`): SHA-256 over every file under `src/timeline/` (static files and fonts included) and `src/publisher/`, by its path below `src/`, skipping `__pycache__` and names that start with `.`.
  - The model's code is held separately, by the model fingerprint guard.
  - Task 9 checks that the packaged function gives the same fingerprint.
- **The dated note.**
  - Its key is `published/20261211T020312Z.json`: compact, with no colons in the key.
  - Its `published_at` is in `--first-upload`'s form, `2026-12-11T02:03:12Z`.
  - Its fields: `format`, `published_at`, `upload_began_at`, `model_build_id`, `board_time`, `model_fingerprint`, `site_code_sha256`, `commit`, `files`, `bytes`, `file_list_sha256`.
- **The stronger lock (a bucket-policy rule on `s3:if-none-match`) is not built.**
  - The owner's call 10 asks for notes written once "as the model's uploads are", and the model's write-once rests on its code.
  - Here, as there: `put_new`, a mutation entry that breaks it, and a role that cannot delete.
  - A rule whose effect the design marks unverified would add a first-deploy risk and a proof step for no gap the tests leave.
- **The state file** holds `format`, `model_build_id`, `site_code_sha256`, `board_time`, `files`, `names_waiting` and `names_emailed`.
  - `names_waiting` is an addition, so that an "unchanged" night's summary still carries the standing list.
  - It is replaced only while it is the object just read (`If-Match`), and the first one is written with `put_new`.
- **The summary's fields** are in Task 8's interface. Additions to the design's sketch:
  - `sentences`: each check's counts, so sentence 3's shelf life can be watched;
  - `dry_run`: the key of the file a dry run writes;
  - `tzdata` and `tzpath`: what the time-zone data was read from.
- **The email's exact text** is in Task 7's interface.
- **The proof script**, after `scripts/nightly_check.py`:
  - It imports `open_bucket` and `Refused` from it.
  - It reads the newest key under `dry-run/`.
  - It refuses another site or model code (exit 2), fetches the build's three tables by its own manifest, builds in-process with this Mac's normal settings, and compares key, size, SHA-256 and content type.
- **The `tzdata` pin.**
  - Pin: `tzdata==2026.5`, in the layer and in `requirements-dev.txt`, held equal by a test.
    - Uploaded to PyPI 2026-10-03, read from PyPI's JSON API on 2026-12-10.
    - Chosen to match this Mac's own zone data, `/usr/share/zoneinfo/+VERSION`, which reads `2026e`; that 2026.5 is IANA `2026e` is checked in Task 9.
  - CI runs one test in a subprocess with `PYTHONTZPATH` empty.
- **The reference counts are a test that skips where the local copy is missing** (`tests/test_sentences_reference.py`). It runs with every local suite run, so nothing extra has to be remembered, and it reports itself skipped in CI.
- **The deploy script reads both bucket names from the stacks' outputs.** The model's comes from `flights-archive-model`, `ModelBucketName`; the site's from `flights-archive-site`, `SiteBucketName`, as `publish.sh` reads it. It checks their prefixes, so no bucket name is written into the repository. It reads the email address with echo on (it is not a secret), the ping address with echo off, and prints neither.
- **One run at a time** (`ReservedConcurrentExecutions: 1`): the design read 399 unreserved on 2026-12-10, well above the 100 AWS keeps.
- **Mutation entries** are listed in each task, by target file.
- **Documents.**
  - Task 13 changes, at the merge, only what is true once the code is merged.
  - What the live switch makes true waits for checklist step 10: `README.md`, `terms.md`, most of `publishing.md`, `flight-lookup.md`, `site-redesign.md` and `data-model.md`.

## Design and code

Where the plan departs from or adds to the design, and what in it proved ambiguous. Each is for the owner to see.

1. **The sentence checks stop every made-up model.** Sentence 5's rows must clear the floor (design, line 187), and the suite's models are a few dozen flights. So `render()` and `build()` take `check_sentences=False` for tests.
   - The test that the build stops (Task 2) proves the default is on.
   - The determinism test, which ran `python -m timeline.build` in a subprocess, calls `build.build(..., check_sentences=False)` through `python -c`.
   - The command line has no way to turn the checks off.
2. **An "unchanged" night** (design, steps 3 and 6, and line 233) reads the pointer and the state, checks the model's code and the board's age, and stops there. It sends no email, writes no state and no note, and its summary takes the standing list from the state. The design lists the state's fields without `names_waiting` (line 288); it is added for this.
3. **A missing pointer** reads as `None` (404) with a list permission and as a 403 without one. The function has no list permission on the model bucket, so both become "no model" and fail the night (design, line 285).
4. **A key the build does not make is deleted.** `publish.sh`'s filtered sync would leave a file of another type (a `favicon.ico`, say). The design's anti-goal ("Anything that is not a page of the site lands in the site bucket") and its listing after the upload ("name for name") require it to go. It counts toward the 25.
5. **Sentence 4's band** is "at least 15 and under 60" (design, line 186): `15 <= m < 60`. The script that made the reference figures read `<= 59`. Both give 4,490 on the reference, which has 689 flights at 60 or more and none in between (run 2026-12-10).
6. **The drill's test email.** A failed send is named in the drill's `/fail` reason ("test email not sent: …") and not raised on its own.
7. **Documents the design did not list.** `docs/flight-lookup.md`:476 says the partner line's airline "is always its spoken name: every grouping airline is on the names list". With the fallback, that becomes false. Task 13 adds a pointer to the design's "A missing spoken name" beside it. (:549 says the partner line "always names the airline", never "its airline's history"; a fallback name is still a name, so :549 stays true and is left as it is.)
8. **The flow picture.** `docs/img/flow-light.png` and `flow-dark.png` have no source in the repository, so at the live switch only their alt text changes. The words drawn into the picture wait for a redraw by the owner.
9. **Between the merge and the first publish** (checklist step 8), a hand upload of a new build would publish "A program builds the pages again every night and uploads them" before it is true. The checklist says not to.
10. **Not confirmed here:**
    - whether Lambda keeps an environment variable whose value is empty (`PYTHONTZPATH`); the dry run's summary shows `tzpath`;
    - whether a redeploy that types the same email address again leaves the SNS subscription as it is; the drill after every deploy shows the email path;
    - whether cfn-lint accepts the empty value;
    - whether healthchecks.io's free plan has room for two more checks; the owner checks before the deploy.

---

### Task 1: The build hands back the night's facts; the fallback name; the eight names

Implementer: integration (Opus). Design: section 3, "The build and its checks" (first paragraph); "A missing spoken name"; "Freshness", last line.

**Files:**
- Modify: `src/timeline/names.py` (the eight names, `fallback`, `waiting`)
- Modify: `src/timeline/views.py` (`flight_page`: the fallback in place of its stop; its docstring)
- Modify: `src/timeline/build.py` (`Facts`, `Site` and `Built`; `render` and `build` return them; the `unnamed` stop becomes the fallback list; `main` reads `.counts`)
- Test: `tests/test_names.py`, `tests/test_timeline_views.py`, `tests/test_timeline_build.py`
- Modify: `scripts/mutation_check.py`

**Interfaces:**
- Consumes: `names.needed`, `names.spoken`, `blend.records`, `counting.flights`, `counting.last_sighting`, `flights.featured`, `flights.page_title` (unchanged).
- Produces:
  - `names.SPOKEN_NAMES` gains these, with a comment "approved by the owner, 2026-12-10 (docs/nightly-site.md, "A missing spoken name")":
    - `"AC": "Air Canada"`, `"AI": "Air India"`, `"FZ": "flydubai"`, `"JU": "Air Serbia"`;
    - `"KLJ": "KlasJet"`, `"QF": "Qantas"`, `"TG": "Thai Airways"`, `"VN": "Vietnam Airlines"`.
  - `names.fallback(published: str) -> str`: the words of `published`, split on whitespace, each with its first character upper-cased and the rest lower-cased, joined by single spaces.
  - `names.waiting(records: blend.Records, table: list[dict], flights_: list[counting.Flight]) -> list[tuple[str, str, int, str]]`: the rows of `needed()` whose code has no kept name, in `needed()`'s order.
  - `build.Facts` (frozen dataclass):
    - `board_time: datetime`: `counting.last_sighting(snaps)`, naive UTC as the model's, the instant every page's `data-updated` carries;
    - `story: str | None`: `f"{title}, {day.day} {day:%B}"` for `flights.featured`'s row, its flight page's title and its `day`, e.g. "6H 972 · New York to Tel Aviv, 11 December"; `None` with no story;
    - `names_waiting: tuple[tuple[str, str, int, str], ...]`: `names.waiting(...)`;
    - `names_fallback: tuple[str, ...]`: the codes whose pages used the fallback, sorted.
  - `build.Site(NamedTuple)`: `files: dict[str, str | bytes]`, `facts: Facts`. Then `render(table, obs, snaps) -> Site`.
  - `build.Built(NamedTuple)`: `counts: dict[str, int]` (today's `days`, `flight_pages`, `flights`), `facts: Facts`. Then `build(model_dir, out_dir) -> Built`.
  - `views.flight_page`: when the page's airline (`page_flight(...).airline`) is not the number's own and `names.spoken()` has no name for it, `spoken = names.fallback(records.published[airline])`, for the whole page, through `views.d()` like a kept name. Every other page stays as it is: "its airline" where no name is kept.
  - In `render`, the `counting.flights(table, last_check)` already computed for `of` is the `flights_` given to `names.waiting`.

- [ ] **Step 1: Write the failing tests.**
  - In `tests/test_names.py`:
    - `test_the_eight_names_approved_on_2026_12_10`: the eight entries above, exactly.
    - `test_the_fallback_is_the_airports_name_title_cased`:
      - `fallback("FLYDUBAI") == "Flydubai"`;
      - `fallback("KENIA  AIRWAYS") == "Kenia Airways"`;
      - `fallback(" air serbia ") == "Air Serbia"`.
    - `test_waiting_is_needed_less_the_kept_names`: on the file's model, with `SPOKEN_NAMES` monkeypatched to name one needed code, `waiting(...)` equals `needed(...)` without that code's row, in order.
  - In `tests/test_timeline_views.py`, `test_a_partner_line_needs_a_spoken_name` becomes `test_a_partner_line_without_a_spoken_name_takes_the_airports_name`, with ZZ's published name `"ZED  AIRWAYS"`:
    - LY 9001's page text holds "LY 9001 is also sold as ZZ 1, so the numbers here are worked out from Zed Airways' history." (a bare apostrophe);
    - its markup holds `<span class="d">Zed Airways</span>`;
    - with `"ZEDAIR"` the line ends "worked out from Zedair's history.";
    - ZZ 1's own page, with ZZ's airline given 100 or more flights (`records_of(fs, ZZ=blend.Tally(127, 0, 127, 0, (), None))`, so that the page names the airline's history at all), holds "its airline's history" and not "Zed Airways". Below 100 flights the page prints a literal "its airline" whatever the name (`words.worked_out`), and the mutation "views: fallback on the number's own page" would be missed (pre-flight, Deviations 1). Confirm that entry is caught.
  - In `tests/test_timeline_build.py`:
    - `test_a_partner_airline_with_no_spoken_name_stops_the_build` becomes `test_an_airline_with_no_spoken_name_takes_the_fallback_and_is_handed_back`, on `paired(("ZZ", "1", "LY 9001", 27), ("XA", "2", "LY 9002", 28))`:
      - `render` succeeds;
      - `site.facts.names_fallback == ("XA", "ZZ")`;
      - both codes are among `facts.names_waiting`'s;
      - the second model's LY 9003 and QQ 5 assertions stay as today, and its `site.facts.names_fallback == ()`. Today the existing entry "site: the airline of each day" is caught only because that model raises; after this task it would only add `ZZ` to the fallback list, so this assertion is what catches it (pre-flight, Deviations 1).
    - `test_the_build_hands_back_the_board_time_and_the_story`, on the `site` fixture's model (the fixture returns the built site's folder, not `Built`: build again from `tmp_path / "model"`):
      - `built.facts.board_time` equals the last sighting, and `f"{board_time:%Y-%m-%dT%H:%M:%SZ}"` is `index.html`'s first `data-updated`;
      - `facts.story == "IZ 991 · Tel Aviv to Athens, 28 October"` (the fixture's story box links `flight/IZ991-D.html`);
      - on a model with no cancellation, `story is None`.
    - `test_the_waiting_list_is_the_names_tools`: on the `paired` model, `facts.names_waiting == tuple(names.waiting(blend.records(*m), m[0], counting.flights(m[0], counting.last_sighting(m[2]))))`, and every code of `names_fallback` is in it.
    - Every call of `render(...)` that reads files becomes `render(...).files`, and `build.build(...) == {...}` becomes `build.build(...).counts == {...}`.
- [ ] **Step 2: Run; fail.** Run the three test files.
- [ ] **Step 3: Implement.** Use the interfaces above. `build.py`'s and `views.py`'s docstrings stop speaking of the stop and name the fallback, with a pointer to the design.
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries.**
  - Remove "site: names stop off" and "views: partner line without a spoken name": their text is gone.
  - Add, on `NAME_LIST`:
    - "names: fallback not title-cased" (`.lower()` dropped) → `test_the_fallback_is_the_airports_name_title_cased`;
    - "names: fallback keeps runs of spaces" (`split()` → `split(" ")`) → the same;
    - "names: waiting keeps the kept names" (its filter dropped) → `test_waiting_is_needed_less_the_kept_names`.
  - On `VIEWS`:
    - "views: no fallback on a partner page" (the fallback's right-hand side → `spoken`) → `test_a_partner_line_without_a_spoken_name_takes_the_airports_name`;
    - "views: fallback on the number's own page" (`airline != latest.airline and ` dropped from its condition) → the same.
  - On `SITE`:
    - "site: fallback list left empty" → `test_an_airline_with_no_spoken_name_takes_the_fallback_and_is_handed_back`;
    - "site: waiting list swapped for the fallback list" → `test_the_waiting_list_is_the_names_tools`;
    - "site: board time from the first board" (`first_check` for `last_check` in `Facts`) and "site: story without its day" → `test_the_build_hands_back_the_board_time_and_the_story`.

  Run the stale check, then the entries of `src/timeline/names.py`, `src/timeline/views.py` and `src/timeline/build.py`.
- [ ] **Step 6: Commit.** Message: `q23: the build hands back the board time, the story, the airlines waiting for a name and those that took the fallback; the airport's name, title-cased, in place of the two name stops; the eight names approved 2026-12-10`.
- [ ] **Step 7: Review (Opus).** The reviewer confirms that the frozen diff is empty and that a page with no partner line reads as before.

### Task 2: The sentence checks, and the reference test

Implementer: integration (Opus). Design: "The sentence checks" (the table, "What each check counts, exactly", "The reference"); "Approved by me", item 3.

**Files:**
- Create: `src/timeline/sentences.py`, `tests/test_timeline_sentences.py`, `tests/test_sentences_reference.py`
- Modify: `src/timeline/build.py` (the call; `check_sentences`; `Facts.readings`)
- Modify: `tests/test_timeline_build.py`
- Modify: `scripts/mutation_check.py`: `SENTENCES = ("src/timeline/sentences.py", ["tests/test_timeline_sentences.py"])`, and the entries.

**Interfaces:**
- Consumes: Task 1's `Site`, `Built` and `Facts`; `counting.Flight`, `counting.OPERATED`; `blend.Records`, `blend.Airport`; `rates.Rate`; `words.MOSTLY_BELOW_NUMBER` (14).
- Produces, in `src/timeline/sentences.py`. The docstring names the design, says that each number is the owner's (2026-12-10), and says that it reads only what the frozen modules return.
  - `GUARDED: dict[int, str]`: sentences 2 to 5, exactly as the site prints them:
    - 2: "A flight that is already cancelled when it first shows up is almost never seen, so the table is about flights that reached the list normally."
    - 3: "A flight number's own history is often short: one with 6 flights and none cancelled could be a flight that is never cancelled, or one that is cancelled a third of the time."
    - 4: "Most departures show an expected time 15 to 59 minutes after the scheduled time."
    - 5: "Then it's adjusted for how soon the flight leaves, because the closer a flight gets, the less likely it is to be cancelled."
  - `@dataclass(frozen=True) class Reading`: `sentence: int`; `counts: tuple[tuple[int, int], ...]`; `holds: bool`. For sentences 2 to 4, `counts` is one pair (upper, lower). For sentence 5 it is three pairs (cancelled, flights) for the 3-, 24- and 70-hour rows.
  - `class SentenceError(ValueError)`.
  - `first_sight(flights_: list[counting.Flight], by_id: dict[str, dict]) -> Reading`, sentence 2:
    - lower: the flights that are closed and whose result is not `"unknown"`;
    - upper: those whose every number's `canceled_at_first_sight` is true;
    - holds unless `upper * 200 > lower`.
  - `short_histories(records: blend.Records) -> Reading`, sentence 3:
    - lower: `len(records.numbers)`;
    - upper: the tallies with `flights < words.MOSTLY_BELOW_NUMBER`;
    - holds unless `upper * 4 < lower`.
  - `expected_band(flights_: list[counting.Flight], by_id: dict[str, dict]) -> Reading`, sentence 4:
    - lower: the flights that are closed, whose result is `"operated"` and whose `key[0]` is `"D"`;
    - a flight's minutes are the largest `est_minus_sched_min` among its numbers whose `outcome` is in `counting.OPERATED` and whose value is not `None`;
    - upper: the flights with minutes, `15 <= minutes < 60`;
    - holds unless `upper * 100 < lower * 55`.
  - `time_left(airport: blend.Airport) -> Reading`, sentence 5: on `airport.rows[3]`, `[24]` and `[70]`, it holds when all three `clears_floor` and the shares fall in order, multiplied across (`c3 * n24 < c24 * n3` and `c24 * n70 < c70 * n24`).
  - `read(table: list[dict], flights_: list[counting.Flight], records: blend.Records) -> tuple[Reading, ...]`: sentences 2, 3, 4 and 5, in that order. `flights_` is `counting.flights(table, <the last sighting>)`.
  - `check(readings: Iterable[Reading]) -> None`: a `SentenceError` naming, for each reading that does not hold:
    - "sentence N";
    - its words in quotes;
    - its counts: "U of L" for sentences 2 to 4, and "3 hours: c of n; 24 hours: c of n; 70 hours: c of n" for sentence 5.

    Nothing happens when all four hold.
  - `build.render(table, obs, snaps, *, check_sentences: bool = True) -> Site` and `build.build(model_dir, out_dir, *, check_sentences: bool = True) -> Built`:
    - straight after `blend.flat_delays(...)`, `readings = sentences.read(table, all_flights, records)`, then `sentences.check(readings)`. `all_flights` is `counting.flights(table, last_check)`, computed today after `flat_delays` (`build.py`, the line that builds `of`): hoist it above `flat_delays` once and reuse it there;
    - both are skipped when `check_sentences` is false;
    - `Facts` gains `readings: tuple[Reading, ...] = ()`;
    - a comment at the keyword says it is for tests only, since made-up models never clear sentence 5's floor;
    - `main` passes nothing.

- [ ] **Step 1: Write the failing tests.**
  - In `tests/test_timeline_sentences.py`, on made-up `counting.Flight`s, flights-table rows, `blend.Tally`s and `rates.rate([...])` rows (no model build unless named):
    - `test_first_sight_counts_flights_whose_every_number_was`: a flight of two numbers, one of them cancelled at first sight, is not in the upper count; open flights and flights with an unknown result are in neither count.
    - `test_first_sight_holds_at_1_in_200_and_stops_past_it`: 1 of 200 holds; 2 of 399 does not.
    - `test_short_histories_counts_pages_under_14`: a tally of 13 flights is short; one of 14 is not.
    - `test_short_histories_holds_at_25_percent_and_stops_under_it`: 1 of 4 holds; 1 of 5 does not.
    - `test_expected_band_reads_the_largest_flown_minutes`:
      - numbers at 10 and 20 minutes, both departed: in the band;
      - a number at 30 that did not depart or land is skipped;
      - 15 and 59 are in the band; 14 and 60 are not;
      - a flight with no minutes is in the lower count only;
      - arrivals, open flights and cancelled flights are in neither count.
    - `test_expected_band_holds_at_55_percent_and_stops_under_it`: 55 of 100 holds; 54 of 100 does not.
    - `test_time_left_holds_only_in_order_and_above_the_floor`:
      - in order and clearing the floor: holds;
      - 3 equal to 24: does not;
      - 24 above 70: does not;
      - one row below the floor, though in order: does not.
    - `test_the_lower_counts_are_the_front_pages`: on `delay_model(0)` (imported from `tests/test_timeline_build.py`), `first_sight`'s lower count equals `blend.records(...).airport.total.flights`, and `expected_band`'s equals `.airport.delay["D"].flights`.
    - `test_check_names_each_sentence_that_no_longer_holds`:
      - a failing sentence 2 at 2 of 399 gives a `SentenceError` whose message holds "sentence 2", `GUARDED[2]` and "2 of 399";
      - two failing readings are both named;
      - four that hold raise nothing.
    - `test_each_guarded_sentence_is_on_how_this_works`: the text of `render(*delay_model(0), check_sentences=False).files["how-it-works.html"]` (tags removed, entities unescaped, whitespace collapsed, as `tests/test_timeline_build.py`'s `text()`) holds every value of `GUARDED`, and the nearby sentence "The closer a flight gets, the fewer cancellations are still to come.", which sentence 5's check also covers (design, "Sentence 5"). This is the design's "a test fails when a guarded sentence's words change".
  - In `tests/test_timeline_build.py`:
    - `test_a_sentence_that_no_longer_holds_stops_the_build`:
      - `render(*delay_model(0))` raises `SentenceError` matching "sentence 5" (no row has a cancelled flight);
      - `build.build(model, tmp_path / "out")` on a made-up model raises, and `tmp_path / "out"` does not exist;
      - `build.main([...])` on that model raises.
    - `test_the_build_hands_back_the_four_readings`: with `sentences.check` monkeypatched to collect its argument, `render(*delay_model(0)).facts.readings` equals what was collected and equals `sentences.read(...)` of the same model; `render(..., check_sentences=False).facts.readings == ()`.
    - Every existing test that builds or renders a made-up model passes `check_sentences=False`:
      - this includes `make_site`;
      - the determinism test runs `python -c` calling `build.build(..., check_sentences=False)` in place of `-m timeline.build`;
      - `test_cli_builds_the_site_and_refuses_a_missing_model` monkeypatches `sentences.check` to a no-op;
      - no test whose point is a stop gets the keyword.
  - In `tests/test_sentences_reference.py`, with `pytestmark = pytest.mark.skipif(not (REFERENCE / "flights.parquet").exists(), reason="the kept copy of build 20261210T074913Z-6beddde9 is on the owner's Mac only")` and `REFERENCE = ROOT / "data" / "model-20261210T074913Z-6beddde9"`:
    - `test_the_kept_copy_is_the_reference_build`: the SHA-256 of the three tables (`shasum -a 256`, run 2026-12-10) are
      - flights `f73b7a5b33a899ca37b4702afa9b19c4826c76470d16b42c8cc6b53e29167213`;
      - observations `d0e6833f02da1180a13b0ea05c8517d4cb655ffb966b66cd8bee05cf49b748d6`;
      - snapshots `f444b45e67eb945a78aca4fc65b8768f74b5e0010b0a3e43885c65d5e0e42538`.

      Other bytes fail this test; they do not make it skip.
    - `test_the_checks_read_the_designs_today_figures`: `sentences.read(...)` on `load(REFERENCE)` is `(Reading(2, ((16, 13754),), True), Reading(3, ((631, 1261),), True), Reading(4, ((4490, 6769),), True), Reading(5, ((39, 12784), (87, 12481), (111, 12061)), True))`.
    - `test_the_build_hands_back_the_nights_facts`: `render(*load(REFERENCE)).facts` has:
      - `board_time == datetime(2026, 12, 10, 7, 46, 45)`;
      - `story == "6H 972 · New York to Tel Aviv, 11 December"`;
      - `names_waiting == ()`, the eight names being kept;
      - `names_fallback == ()`;
      - the four readings above.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite. On the Mac, `PYTHONPATH=src .venv/bin/pytest -o addopts="" -q tests/test_sentences_reference.py` must pass, not skip. Note its seconds in the commit message.
- [ ] **Step 5: Mutation entries.** On `SENTENCES`:
  - "sentences: first sight read on any number" (`all(` → `any(`) → `test_first_sight_counts_flights_whose_every_number_was`;
  - "sentences: first-sight stop at 1 in 100" (`200` → `100`) → `test_first_sight_holds_at_1_in_200_and_stops_past_it`;
  - "sentences: a page of 14 counted short" (`<` → `<=`) → `test_short_histories_counts_pages_under_14`;
  - "sentences: the short share turned round" → `test_short_histories_holds_at_25_percent_and_stops_under_it`;
  - "sentences: an hour in the band" (`< 60` → `<= 60`) and "sentences: the band read on the smallest minutes" (`max` → `min`) → `test_expected_band_reads_the_largest_flown_minutes`;
  - "sentences: band stop at 54%" (`55` → `54`) → `test_expected_band_holds_at_55_percent_and_stops_under_it`;
  - "sentences: the floor not read", "sentences: equal shares accepted" (3 against 24 made `<=`) and "sentences: 24 and 70 not compared" → `test_time_left_holds_only_in_order_and_above_the_floor`;
  - "sentences: check raises nothing" → `test_check_names_each_sentence_that_no_longer_holds`.

  On `SITE`:
  - "site: sentence checks not called" (the `sentences.check(readings)` line removed), "site: sentence checks off by default" (`render`'s default `True` → `False`) and "site: build turns the checks off" (`build` passes `check_sentences=False`) → `test_a_sentence_that_no_longer_holds_stops_the_build`.

  Run the stale check, then the entries of `src/timeline/sentences.py` and `src/timeline/build.py`.
- [ ] **Step 6: Commit.** Message: `q23: four sentence checks in the build, each stopping it when its sentence no longer holds, at the owner's numbers; the reference figures held on the kept copy of build 20261210T074913Z-6beddde9`.
- [ ] **Step 7: Review (Opus).** The reviewer compares each check with "What each check counts, exactly", line by line, and confirms that `sentences.py` assigns to, wraps and patches nothing.

### Task 3: The words that change on the site

Implementer: transcription (Sonnet). Design: "Words that change on the site", items 1, 2 and 4; "Approved by me", items 1 and 2.

**Files:**
- Modify: `src/timeline/views.py` (`how_it_works_page`'s two sentences)
- Modify: `src/timeline/static/fromhere.js` (the comment, line 3)
- Modify: `tests/test_timeline_views.py` (the two paragraphs pinned at about lines 1752 and 1818)

**Interfaces:** none new. The exact edits:
1. "And so far the record holds no really bad day at the airport." → "And the numbers know nothing about the news or the weather."
2. "I upload the pages by hand." → "A program builds the pages again every night and uploads them. If a night's build fails, the pages from the night before stay up." The next sentence ("Before each upload, a check reads every page …") stays.
3. `fromhere.js`: "Uploads are by hand, so a page" → "Pages are rebuilt and uploaded once a night, so a page". The rest of the comment stays. These words were approved by the owner on 2026-12-10, at the pre-flight (Deviations 1).

- [ ] **Step 1:** Change the two pinned paragraphs in `tests/test_timeline_views.py` to the new words.
- [ ] **Step 2: Run; fail.** Run `tests/test_timeline_views.py`.
- [ ] **Step 3:** Make the three edits.
- [ ] **Step 4: Run; pass.** Run `tests/test_timeline_views.py`, `tests/test_timeline_build.py` (its `upload_check` runs `timeline.check` on every site it builds), `tests/test_timeline_fromhere.py` and `tests/test_timeline_check.py`. Then the full suite and the stale check. No entry targets the old words (checked with `grep` on 2026-12-10), and no entry is added.
- [ ] **Step 5: Commit.** Message: `q23: the site's words for a nightly publish: sentence 1 rests on no data, "How it's built" says a program uploads every night, and fromhere.js's comment follows`.
- [ ] **Step 6: Review (Opus).** The reviewer checks each string against "Approved by me", items 1 and 2.

### Task 4: The site bucket and the built folder; coverage in CI

Implementer: integration (Opus). Design: section 4, "Upload" ("Before the first file moves", the content types, `max-age=300`); "Packaging" (the fingerprint the night compares).

**Files:**
- Create: `src/publisher/__init__.py` (a one-line docstring naming `docs/nightly-site.md`), `src/publisher/bucket.py`, `src/publisher/site.py`, `tests/test_publisher_bucket.py`, `tests/test_publisher_site.py`
- Modify: `.github/workflows/ci.yml` (`--cov=publisher` after `--cov=timeline`)
- Modify: `scripts/mutation_check.py`: `PUBLISHER_BUCKET = ("src/publisher/bucket.py", ["tests/test_publisher_bucket.py"])`, `PUBLISHER_SITE = ("src/publisher/site.py", ["tests/test_publisher_site.py"])`, and the entries.

**Interfaces:**
- Consumes: `nightly.bucket.Item`; `timeline.build.MARKER` (`".timeline-site"`).
- Produces, in `src/publisher/bucket.py`:
  - `class SiteBucket(Protocol)`, with these members:
    - `name: str`;
    - `list() -> list[Item]`: every object, in key order;
    - `put(key: str, body: bytes, content_type: str, cache_control: str) -> None`;
    - `delete(key: str) -> None`.
  - `class S3SiteBucket(client, name: str)`:
    - `list` calls `list_objects_v2(Bucket=)`, then `ContinuationToken=` while `IsTruncated`, as a loop;
    - `put` calls `put_object(Bucket=, Key=, Body=, ContentType=, CacheControl=, ChecksumAlgorithm="SHA256")`;
    - `delete` calls `delete_object(Bucket=, Key=)`.
  - `class MemorySiteBucket(name: str = "flights-archive-site-sitebucket-test", objects: dict[str, bytes] | None = None)`:
    - `objects`;
    - `headers: dict[str, tuple[str, str]]`: the content type and cache control of each key put;
    - `ops: list[tuple[str, str]]`: (operation, key, or `""` for a listing);
    - `fail: dict[tuple[str, str], list[BaseException]]`: as `nightly.bucket.MemoryBucket`'s;
    - `hooks: dict[tuple[str, str], Callable[[], None]]`;
    - one `threading.Lock` around every change, since uploads run at once. A hook (and a test's barrier) runs outside the lock: held while one put waits on a barrier, it would deadlock the correct code.
- Produces, in `src/publisher/site.py`:
  - `TYPES: dict[str, str]`:
    - `.html` → `"text/html; charset=utf-8"`;
    - `.css` → `"text/css; charset=utf-8"`;
    - `.js` → `"text/javascript; charset=utf-8"`;
    - `.woff2` → `"font/woff2"`;
    - `.txt` → `"text/plain; charset=utf-8"`.
  - `CACHE_CONTROL = "max-age=300"`, `FRONT_PAGE = "index.html"`.
  - `KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*")`, used with `fullmatch`.
  - `class SiteFile(NamedTuple)`: `key: str`, `size: int`, `sha256: str`, `content_type: str`.
  - `class SiteError(Exception)`.
  - `site_files(folder: Path) -> list[SiteFile]`:
    - every file under `folder`, in key order, but the top-level `MARKER`;
    - a `SiteError` naming every file whose suffix is not in `TYPES` (case kept: `.HTML` is unknown) and every key `KEY` does not match, all at once;
    - a `SiteError` when there is no `FRONT_PAGE`.
  - `list_sha256(files: Iterable[SiteFile]) -> str`: SHA-256 of one line per file, `f"{key}\t{size}\t{sha256}\t{content_type}\n"`, in key order, UTF-8.
  - `code_fingerprint(folders: Iterable[Path]) -> str`: SHA-256 over every file under each folder, keyed `f"{folder.name}/{relative POSIX path}"`, skipping any path with a part `__pycache__` or a part starting with `.`; sorted by key; each adds its key, a NUL byte and the SHA-256 of its bytes.
  - `SITE_CODE_SHA256 = code_fingerprint([Path(timeline.__file__).parent, Path(__file__).parent])`.

- [ ] **Step 1: Write the failing tests.**
  - In `tests/test_publisher_bucket.py`, a stubbed client as in `tests/test_nightly_bucket.py`, with `assert_no_pending_responses()`:
    - `test_list_reads_every_page`;
    - `test_put_sends_the_type_and_the_cache_header`: the params are exactly `{"Bucket", "Key", "Body", "ContentType", "CacheControl": "max-age=300", "ChecksumAlgorithm": "SHA256"}`;
    - `test_delete_names_one_key`;
    - `test_the_memory_bucket_records_what_it_is_sent`: headers, ops, one `fail` raised once, a hook run once.
  - In `tests/test_publisher_site.py`:
    - `test_the_types_are_publish_shs`: the five `upload '*<ext>' '<type>'` lines of `scripts/publish.sh` give exactly `TYPES`, and its `--cache-control 'max-age=300'` is `CACHE_CONTROL`.
    - `test_site_files_lists_every_file_but_the_marker`: a folder with `index.html`, `day/2026-12-10.html`, `style.css`, `search.js`, `fonts/a.woff2`, `fonts/LICENSE.txt` and `.timeline-site` gives the six files in key order, each with its size, SHA-256 and type.
    - `test_an_unknown_type_stops`, parametrized over `favicon.ico`, `notes`, `x.json` and `x.HTML`: `SiteError` naming it.
    - `test_a_key_outside_the_rule_stops`, parametrized over `a b.html`, `über.html`, `day/.hidden.html` and `x[1].html`.
    - `test_a_folder_without_the_front_page_stops`.
    - (`test_every_key_of_a_real_build_passes` moved to Task 8: it needs Task 2's `check_sentences`, which Track B's worktree does not have. Deviations 1.)
    - `test_the_list_digest_covers_every_field`: the same for any input order; another digest when the key, size, SHA-256 or type of one file changes.
    - `test_the_site_code_fingerprint`:
      - over two folders under `tmp_path`, it changes when a byte of a `.py`, a `.js` or a `.woff2` file changes;
      - it does not change when `__pycache__/x.pyc` or `.DS_Store` is added;
      - `SITE_CODE_SHA256 == code_fingerprint([ROOT / "src/timeline", ROOT / "src/publisher"])`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement**, and add `--cov=publisher` to CI.
- [ ] **Step 4: Run; pass.** Then the full suite with `--cov=publisher`.
- [ ] **Step 5: Mutation entries.** On `PUBLISHER_BUCKET`:
  - "publisher: page sent without its content type" and "publisher: cache header not sent" → `test_put_sends_the_type_and_the_cache_header`;
  - "publisher: site listing stops after the first page" → `test_list_reads_every_page`.

  On `PUBLISHER_SITE`:
  - "publisher: any type accepted" → `test_an_unknown_type_stops`;
  - "publisher: marker listed" → `test_site_files_lists_every_file_but_the_marker`;
  - "publisher: a content type swapped" (the `.js` type for `.css`) → `test_the_types_are_publish_shs`;
  - "publisher: key rule off" → `test_a_key_outside_the_rule_stops`;
  - "publisher: list digest ignores the type" → `test_the_list_digest_covers_every_field`;
  - "publisher: fingerprint reads only .py files" and "publisher: fingerprint counts __pycache__" → `test_the_site_code_fingerprint`.

  Run the entries of the two files.
- [ ] **Step 6: Commit.** Message: `q23: the site bucket's S3 calls and an in-memory bucket; the built folder's files, typed as publish.sh types them, and the site code's fingerprint`.
- [ ] **Step 7: Review (Opus).**

### Task 5: The upload: plan, guards, order, the listing after

Implementer: integration (Opus). Design: section 4, "Upload" (the guards, the order, "After the last file", "A night killed mid-upload").

**Files:**
- Create: `src/publisher/upload.py`, `tests/test_publisher_upload.py`
- Modify: `scripts/mutation_check.py`: `PUBLISHER_UPLOAD = ("src/publisher/upload.py", ["tests/test_publisher_upload.py"])`.

**Interfaces:**
- Consumes: Task 4's `SiteBucket`, `MemorySiteBucket`, `SiteFile`, `FRONT_PAGE`, `CACHE_CONTROL`; `nightly.bucket.Item`.
- Produces, in `src/publisher/upload.py`:
  - `BUCKET_PREFIX = "flights-archive-site-sitebucket-"`, `MAX_DELETIONS = 25` (the owner's number), `UPLOAD_WORKERS = 8`;
  - `class GuardError(Exception)`, `class ListingMismatch(Exception)`;
  - `@dataclass(frozen=True) class Plan`: `new: tuple[SiteFile, ...]`, `replaced: tuple[SiteFile, ...]`, `deleted: tuple[str, ...]`, each in key order; `counts() -> dict[str, int]` gives `{"total", "new", "replaced", "deleted"}`.
  - `plan(files: list[SiteFile], listing: list[Item]) -> Plan`.
  - `guard(bucket_name: str, plan: Plan, max_deletions: int = MAX_DELETIONS) -> None`:
    - `GuardError` unless the name starts with `BUCKET_PREFIX` and is longer than it;
    - `GuardError` naming the count and the first 10 keys when `len(plan.deleted) > max_deletions`.
  - `upload(site: SiteBucket, folder: Path, plan: Plan, workers: int = UPLOAD_WORKERS) -> None`, in four phases:
    1. the new files but `FRONT_PAGE`;
    2. the replaced files but `FRONT_PAGE`;
    3. `FRONT_PAGE`, from whichever list holds it;
    4. the deletions, one at a time.

    Phases 1 and 2 run `workers` puts at once. Each phase waits for all its files, then raises the first error before the next phase starts. Each file goes as `site.put(key, (folder / key).read_bytes(), file.content_type, CACHE_CONTROL)`.
  - `verify(site: SiteBucket, files: list[SiteFile]) -> None`: lists the bucket again; `ListingMismatch` naming up to 10 keys missing, extra, or of another size.

- [ ] **Step 1: Write the failing tests:**
  - `test_plan_sorts_new_replaced_and_deleted`.
  - `test_the_bucket_name_guard`, parametrized over `flights-archive-archivebucket-onpwo5ns74tw`, `""`, `None`-as-text and `flights-archive-site-sitebucket-`: each raises `GuardError`; `flights-archive-site-sitebucket-abc123` passes.
  - `test_25_deletions_pass_and_26_stop`.
  - `test_new_files_then_replaced_then_the_front_page_then_deletions`: in `ops`:
    - every put of a new file comes before any put of a replaced one;
    - the last put is `index.html`;
    - every delete comes after every put.
  - `test_an_empty_bucket_gets_every_file_with_the_front_page_last` (Review Focus 5).
  - `test_a_key_the_build_does_not_make_is_deleted_after_every_upload` (Review Focus 5): a `favicon.ico` already in the bucket.
  - `test_each_file_goes_with_its_type_and_max_age_300`: `headers` for each key.
  - `test_a_failed_upload_stops_before_the_next_phase_and_deletes_nothing`: a `fail` on one new file's put; `upload` raises it; no replaced file, no `index.html` and no delete in `ops`.
  - `test_uploads_run_at_once`: a bucket whose put waits on `threading.Barrier(2, timeout=5)`; `upload(..., workers=2)` of two new files completes.
  - `test_the_listing_after_must_be_the_build`: an equal bucket passes; one with a key missing, one with an extra key and one with a size changed each raise `ListingMismatch` naming the key.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`PUBLISHER_UPLOAD`):
  - "publisher: replaced files before new ones", "publisher: front page not last" and "publisher: deletions before the uploads" → `test_new_files_then_replaced_then_the_front_page_then_deletions`. "Front page not last" breaks the order by running the front page's phase before the replaced files' phase, never by merging it into a parallel phase, whose order would depend on thread timing and could miss by luck;
  - "publisher: 25 deletions refused" (`>` → `>=`) and "publisher: deletion guard off" → `test_25_deletions_pass_and_26_stop`;
  - "publisher: bucket name guard off" → `test_the_bucket_name_guard`;
  - "publisher: a failed upload ignored" (the futures' results not read) → `test_a_failed_upload_stops_before_the_next_phase_and_deletes_nothing`;
  - "publisher: one upload at a time" (the pool given 1 worker) → `test_uploads_run_at_once`: a broken barrier, not a hang;
  - "publisher: listing after ignores sizes" and "publisher: listing after ignores extra keys" → `test_the_listing_after_must_be_the_build`.

  Run the entries of `src/publisher/upload.py`.
- [ ] **Step 6: Commit.** Message: `q23: the upload: new files, then replaced ones, the front page last, then at most 25 deletions; the bucket's name checked first and listed again after`.
- [ ] **Step 7: Review (Opus).**

### Task 6: Reading the model

Implementer: integration (Opus). Design: section 2, "Reading the model"; section 5, the line on no list permission.

**Files:**
- Create: `src/publisher/source.py`, `tests/test_publisher_source.py`
- Modify: `scripts/mutation_check.py`: `PUBLISHER_SOURCE = ("src/publisher/source.py", ["tests/test_publisher_source.py"])`.

**Interfaces:**
- Consumes: `nightly.bucket.Bucket`, `MemoryBucket`; `nightly.output.read_pointer`, `pointer_build_id`, `POINTER`; `timeline.load.load` (tests).
- Produces, in `src/publisher/source.py`:
  - `TABLES = ("flights", "observations", "snapshots")`: the three `timeline.load.load` reads.
  - `class ModelError(Exception)`.
  - `read_pointer(models: Bucket) -> dict`: one read of `latest.json`. Each of these is a `ModelError`, with its reason:
    - `None` ("no latest.json …: no model to publish");
    - a `ClientError` coded `AccessDenied` ("latest.json … 403: missing, or not readable; the function has no list permission there");
    - `nightly.output.read_pointer`'s `ValueError`;
    - a `build_id` that `pointer_build_id` refuses.

    Any other error is raised as it is.
  - `check_code(manifest: dict, own: str) -> None`: `ModelError` naming the first 12 hex characters of both when `manifest["code"]["model_fingerprint"]` is missing or is not `own`.
  - `fetch_tables(models: Bucket, manifest: dict, dest: Path) -> None`:
    - for each of `TABLES`, downloads `manifest["tables"][t]["key"]` to `dest / f"{t}.parquet"`;
    - `ModelError` naming the table when its entry or a field is missing, or when the file's size or SHA-256 is not the entry's `bytes` or `sha256`.

- [ ] **Step 1: Write the failing tests:**
  - `test_the_pointer_is_read_once`: `ops == [("read", "latest.json")]`.
  - `test_a_missing_pointer_is_no_model`, parametrized over a bucket without `latest.json` and a `fail` with a `ClientError` coded `AccessDenied`; each `ModelError` matches "no model to publish" (an empty manifest also ends in a `ModelError`, with another reason, so a bare `raises` would miss its mutation).
  - `test_an_unreadable_pointer_fails` (Review Focus 3), parametrized over `b"not json"`, `b"[]"` and a manifest whose `build_id` is `"latest"`.
  - `test_a_model_of_other_code_is_refused`, `test_the_same_code_passes`, `test_a_manifest_without_the_code_is_refused`.
  - `test_exactly_the_three_tables_named_are_fetched`: three downloads in `ops`, each file holding its object's bytes; `receipts` and `snapshot_runs` are not fetched.
  - `test_a_table_whose_size_or_hash_differs_fails`, parametrized over `short` (one byte fewer), an object changed with the same size, and a manifest whose `bytes` is wrong while its `sha256` is right (the one case only the size check catches; a short file also fails the hash).
  - `test_a_manifest_without_a_table_fails` (Review Focus 3): `snapshots` missing from `tables`.
  - `test_the_three_tables_are_the_ones_load_reads`: a small model built with `model.build.build`; `timeline.load.load` on a folder holding only its three tables equals `load` on the whole folder.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`PUBLISHER_SOURCE`):
  - "publisher: table hash not checked" and "publisher: table size not checked" → `test_a_table_whose_size_or_hash_differs_fails`;
  - "publisher: model fingerprint guard off" → `test_a_model_of_other_code_is_refused`;
  - "publisher: a missing pointer read as an empty manifest" (`None` → `{}`) → `test_a_missing_pointer_is_no_model`;
  - "publisher: snapshots not fetched" (dropped from `TABLES`) → `test_exactly_the_three_tables_named_are_fetched`.

  Run the entries of `src/publisher/source.py`.
- [ ] **Step 6: Commit.** Message: `q23: read the model as its own reading rule says: latest.json once, the three tables it names with their sizes and hashes checked, and a model of other model code refused`.
- [ ] **Step 7: Review (Opus).**

### Task 7: The state, the dated note and the email

Implementer: integration (Opus). Design: section 5 (the state file; "The dated note"); section 8, "The email"; "My calls", 9 and 10. Starts once Task 1 is on the branch.

**Files:**
- Create: `src/publisher/notes.py`, `tests/test_publisher_notes.py`
- Modify: `scripts/mutation_check.py`: `PUBLISHER_NOTES = ("src/publisher/notes.py", ["tests/test_publisher_notes.py"])`.

**Interfaces:**
- Consumes: `nightly.bucket.Bucket`, `MemoryBucket`, `ConditionFailed`; Task 1's `names.fallback`. Files arrive as 4-tuples (key, size, sha256, content type), which Task 4's `SiteFile` is.
- Produces, in `src/publisher/notes.py`:
  - **Constants:**
    - `FORMAT = 1`, `STATE_KEY = "state/published.json"`, `NOTES = "published/"`, `DRY_RUNS = "dry-run/"`, `KEY_TIME = "%Y%m%dT%H%M%SZ"`;
    - `STATE_FIELDS = ("format", "model_build_id", "site_code_sha256", "board_time", "files", "names_waiting", "names_emailed")`;
    - `NOTE_FIELDS = ("format", "published_at", "upload_began_at", "model_build_id", "board_time", "model_fingerprint", "site_code_sha256", "commit", "files", "bytes", "file_list_sha256")`.
  - `class StateError(Exception)`.
  - **Times:**
    - `utc_z(moment: datetime) -> str`: `"2026-12-11T02:03:12Z"`, the form `timeline.record`'s `--first-upload` takes; `ValueError` unless timezone-aware UTC;
    - `parse_z(text: str) -> datetime`: its inverse, aware UTC.
  - **The state:**
    - `read_state(state: Bucket) -> tuple[dict, str] | None`: `None` when missing; `StateError` when it is not JSON, not an object, of another `format`, or lacks a field of `STATE_FIELDS`;
    - `state_body(model_build_id: str, site_code_sha256: str, board_time: datetime, files: int, names_waiting: list[str], names_emailed: list[str]) -> bytes`: `json.dumps(..., sort_keys=True, indent=2)`, times via `utc_z`;
    - `write_state(state: Bucket, body: bytes, etag: str | None) -> None`: `put_new` when `etag` is `None`, else `replace(..., etag)`.
  - **The dated note:**
    - `note_key(published_at: datetime) -> str`: `NOTES + f"{published_at:%Y%m%dT%H%M%SZ}.json"`, after `utc_z`'s check;
    - `note_body(published_at, upload_began_at, model_build_id, board_time, model_fingerprint, site_code_sha256, commit, files: int, bytes_: int, file_list_sha256: str) -> bytes`: exactly `NOTE_FIELDS`;
    - `write_note(state: Bucket, key: str, body: bytes) -> None`: `state.put_new(key, body)` and nothing else; `ConditionFailed` propagates.
  - **The dry run:**
    - `dry_run_key(ran_at: datetime) -> str`: `DRY_RUNS + f"{ran_at:%Y%m%dT%H%M%SZ}.json"`;
    - `dry_run_body(ran_at, model_build_id, model_fingerprint, site_code_sha256, commit, board_time, files, file_list_sha256) -> bytes`: `format`, those fields, and `files` as a list of `{"key", "size", "sha256", "content_type"}`.
  - **The email:**
    - `new_codes(waiting: Iterable[str], emailed: Iterable[str]) -> list[str]`: waiting less emailed, sorted;
    - `emailed_after(waiting: Iterable[str], emailed: Iterable[str], sent: Iterable[str]) -> list[str]`: `sorted((set(emailed) & set(waiting)) | set(sent))`, so a code that leaves the list and comes back emails again;
    - `email(new: Sequence[tuple[str, str, int, str]], waiting: Sequence[tuple[str, str, int, str]], board_time: datetime, model_build_id: str) -> tuple[str, str]`: the subject and the body, in the form below;
    - `drill_email(now: datetime) -> tuple[str, str]`: the subject `"Will It Fly?: test email from the nightly site publish"` and the body `f"A drill of the nightly site publish, {utc_z(now)}. This email only proves that the address still gets the function's emails: nothing waits for you. docs/nightly-site.md, \"The email\"."`.

    The subject of `email()`: `"Will It Fly?: an airline needs a spoken name"` for one airline, `f"Will It Fly?: {n} airlines need spoken names"` for more. Its body, for rows (code, published name, counted flights, why):

    ```
    The nightly site publish found an airline that now needs a spoken name:   (or: found {n} airlines that now need spoken names:)

    {code}  {published}
      {counted:,} flights with a known result (1 flight); why: {why}.
      Until a name is added, a page that needs one says "{names.fallback(published)}".
    (one such block per new airline, a blank line between)

    Every airline waiting for a name tonight: {code} ({published}), {code} ({published}).

    What to do: add each name to SPOKEN_NAMES in src/timeline/names.py, read the pages it changes in a build on the Mac, then deploy with sh scripts/deploy_publish.sh ENABLED. The site keeps publishing meanwhile.

    Board time {utc_z(board_time)}, model build {model_build_id}. docs/nightly-site.md, "The email".
    ```

- [ ] **Step 1: Write the failing tests:**
  - `test_times_are_written_in_the_first_upload_form`: `utc_z(datetime(2026, 12, 11, 2, 3, 12, tzinfo=timezone.utc)) == "2026-12-11T02:03:12Z"`; `parse_z` round-trips it; a naive time and a `+02:00` time raise `ValueError`.
  - `test_the_note_reads_utc_on_an_israeli_machine` (Review Focus 4): under the `israeli_machine` fixture (`tests/test_timeline_words.py`), the same strings and `note_key(...) == "published/20261211T020312Z.json"`.
  - `test_the_note_holds_exactly_its_fields`.
  - `test_a_second_note_with_the_same_key_raises_and_the_first_stays`: `ConditionFailed`, and the first body is unchanged.
  - `test_the_first_state_is_written_once_and_later_ones_replace_it`: `put_new` with no etag; `replace` with the read etag; a stale etag raises `ConditionFailed`.
  - `test_an_unreadable_state_is_refused` (Review Focus 3), parametrized over not JSON, a list, `format: 2` and a field missing: `StateError`.
  - `test_the_dry_run_file_lists_every_file`.
  - `test_a_new_code_is_new_once`: `new_codes(["AC", "FZ"], ["AC"]) == ["FZ"]`; `new_codes(["AC"], ["AC"]) == []`.
  - `test_a_code_that_returns_emails_again`: `emailed_after(["FZ"], ["AC", "FZ"], []) == ["FZ"]`, then `new_codes(["AC", "FZ"], ["FZ"]) == ["AC"]`.
  - `test_the_email_says_what_waits_and_what_to_do`: for FZ (`"FLYDUBAI"`, 42, "a grouping airline") the subject is the one-airline form, and the body holds `"FZ  FLYDUBAI"`, `"42 flights with a known result; why: a grouping airline."`, `'says "Flydubai"'`, the standing list, `"src/timeline/names.py"` and the board time; two airlines give the plural subject.
  - `test_the_drill_email_asks_nothing`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`PUBLISHER_NOTES`):
  - "publisher: note overwritable" (`state.put_new(key, body)` → `state.delete(key); state.put_new(key, body)`) → `test_a_second_note_with_the_same_key_raises_and_the_first_stays`;
  - "publisher: note key without seconds" (`%S` dropped from the key's format) → `test_the_note_reads_utc_on_an_israeli_machine`;
  - "publisher: publish time written with its offset" (`isoformat()` in place of the `Z` form) → `test_times_are_written_in_the_first_upload_form`;
  - "publisher: state format not checked" → `test_an_unreadable_state_is_refused`;
  - "publisher: state always written new" (the `replace` branch → `put_new`) → `test_the_first_state_is_written_once_and_later_ones_replace_it`;
  - "publisher: every waiting code is new" (`new_codes` returns all of `waiting`) → `test_a_new_code_is_new_once`;
  - "publisher: a code that left stays emailed" (`emailed_after` keeps all of `emailed`) → `test_a_code_that_returns_emails_again`;
  - "publisher: email without the fallback" → `test_the_email_says_what_waits_and_what_to_do`.

  Run the entries of `src/publisher/notes.py`.
- [ ] **Step 6: Commit.** Message: `q23: the state between nights, the dated note written once, the dry run's file list, and the email only when the waiting list gains a code`.
- [ ] **Step 7: Review (Opus).**

### Task 8: The night: `run()` and the handler

Implementer: integration (Opus). Design: "What one night does", steps 1 to 13; "Freshness"; "The wording check"; section 7 (alerts, the summary, the drill); section 8 (when to email, a failed send); section 10 (the current folder, the extension check); "The dated note" ("When none is written", "If the note cannot be written").

**Files:**
- Create: `src/publisher/handler.py`, `tests/publisher_helpers.py`, `tests/test_publisher_handler.py`
- Modify: `tests/test_publisher_site.py` (the test moved from Task 4); `scripts/mutation_check.py`: `PUBLISHER_HANDLER = ("src/publisher/handler.py", ["tests/test_publisher_handler.py"])`.

**Interfaces:**
- Consumes: Tasks 1 to 7; `nightly.handler.Runtime`, `ping`, `installed_extensions`; `nightly.measure.Sampler`, `peak_memory_mb`; `model.stage.fingerprint`; `timeline.check.scan`, `missing_notices`; `timeline.build.build`, `Built`, `Facts`.
- Produces, in `src/publisher/handler.py`:
  - `WORK_DIR = Path("/tmp/publish")`, `MAX_AGE = timedelta(hours=26)`.
  - `@dataclass(frozen=True) class Config`: `model_bucket`, `site_bucket`, `state_bucket`, `topic_arn`, `commit: str`, `healthcheck_url: str = ""`, `work_dir: Path = WORK_DIR`.
    - `from_env(env) -> Config` raises `ValueError` naming each of `MODEL_BUCKET`, `SITE_BUCKET`, `STATE_BUCKET`, `TOPIC_ARN` and `COMMIT` that is missing or blank;
    - also when two bucket names are the same;
    - also when `COMMIT` is not 40 lower-case hexadecimal characters.
    - `HEALTHCHECK_URL` is optional, its trailing `/` removed.
  - `class DrillError(Exception)`, `class TooOld(Exception)`, `class WordingError(Exception)`.
  - `parse_event(event) -> str`: `"drill"` for `{"drill": True}`, `"dry_run"` for `{"dry_run": True}` (exact `True` in each; the drill wins over the dry run), `"publish"` for anything else.
  - `run(cfg: Config, models: Bucket, site: SiteBucket, state: Bucket, runtime: Runtime, clock: Callable[[], datetime], pinger: Callable[[str, str], None], mailer: Callable[[str, str], None], mode: str = "publish", build: Callable[[Path, Path], Built] = timeline.build.build, extensions: Callable[[], list[str]] = installed_extensions) -> dict`, in this order:
    1. `pinger(<url>/start, "")`.
    2. In `"drill"` mode: `mailer(*notes.drill_email(clock()))`. A failure there is logged as `"test email failed: %s"`. Then `DrillError("alert drill of the nightly site publish: nothing was read or written; test email sent")`, or with `"test email not sent: <Type>: <message>"` in place of `"test email sent"`.
    3. `cfg.work_dir` removed if present and made again, empty.
    4. `extensions()` not empty: an `ExtensionError` (`nightly.handler`'s) naming them, "before the build".
    5. `now = clock()`, which must be timezone-aware UTC.
    6. (`read`) `manifest = source.read_pointer(models)`; `source.check_code(manifest, model.stage.fingerprint())`; `previous, previous_etag = notes.read_state(state) or (None, None)` (`read_state` returns a `(doc, etag)` pair or `None`; `previous` below is the doc).
    7. In `"publish"` mode, when the state names this build and this site code (`model_build_id == manifest["build_id"]` and `site_code_sha256 == SITE_CODE_SHA256`):
       - the board time is the state's; step 11's age check;
       - then the summary with `action` `"unchanged"`, the success ping, the work folder removed, and return.
       - Nothing is uploaded, no note, state or email is written, and nothing is downloaded.
    8. (`read`) `source.fetch_tables(models, manifest, work / "model")`.
    9. (`build`) With the current folder set to `work` and restored afterwards (in a `finally`), and a `Sampler(lambda: shutil.disk_usage(work).used)` around it: `built = build(work / "model", work / "site")`.
    10. `extensions()` again, "after the build".
    11. `TooOld`, naming the board time and its age in hours, when `now - built.facts.board_time.replace(tzinfo=timezone.utc) > MAX_AGE`.
    12. (`check`)
        - `check.scan(work / "site")` and `check.missing_notices(work / "site")`; any hit is a `WordingError` naming up to 10;
        - `files = site_files(work / "site")`; `the_plan = upload.plan(files, site.list())`; `upload.guard(site.name, the_plan)`.
    13. In `"dry_run"` mode: `key = notes.dry_run_key(now)`, then `state.put_new(key, notes.dry_run_body(...))`; the summary with `action` `"dry_run"`; the success ping; return.
    14. (`upload`) `began = clock()`; `upload.upload(site, work / "site", the_plan)`; `upload.verify(site, files)`; `published = clock()`.
    15. `notes.write_note(state, notes.note_key(published), notes.note_body(...))`.
    16. The email:
        - the new codes are `notes.new_codes(<waiting codes>, previous["names_emailed"] if previous else [])`;
        - when there are any, `mailer(*notes.email(...))`;
        - a failed send is logged (`"name email failed: %s"`), never raised, and its codes are not recorded.
    17. `notes.write_state(state, notes.state_body(..., names_emailed=notes.emailed_after(waiting, emailed, sent)), previous_etag)`.
    18. The summary logged as one JSON line, sent with `pinger(<url>, line)`, the work folder removed (errors ignored), the summary returned.

    Any `Exception` after step 1 is logged (`"nightly site publish failed: %s: %s"`), sent with `pinger(<url>/fail, f"{type(err).__name__}: {err}")` and raised. `clock()` is called once on an unchanged, dry or drill night, and three times on a publishing night (`now`, `began`, `published`).

    The summary is exactly:

    ```python
    {"action": "published" | "unchanged" | "dry_run",
     "model_build_id": str, "board_time": "YYYY-MM-DDTHH:MM:SSZ", "board_age_hours": float,
     "files": {"total": int, "new": int, "replaced": int, "deleted": int} | None,  # None when unchanged
     "bytes": int | None, "pages": {"day": int, "flight": int} | None, "story": str | None,
     "names_waiting": [codes], "names_fallback": [codes] | None,
     "sentences": {"2": [u, l], "3": [u, l], "4": [u, l], "5": [[c, n], [c, n], [c, n]]} | None,
     "email": "none" | "sent: AC, FZ" | "failed: <Type>: <message>",
     "note": key or "", "dry_run": key or "",
     "seconds": {<"read", "build", "check", "upload", those run>, "total"},
     "seconds_left": float, "memory_mb": {"peak": float, "size": runtime.memory_mb},
     "tmp_mb": {"peak": float | None, "size": float},
     "model_fingerprint": str, "site_code_sha256": SITE_CODE_SHA256, "commit": cfg.commit,
     "duckdb": duckdb.__version__, "python": platform.python_version(),
     "tzdata": <importlib.metadata.version("tzdata"), None on PackageNotFoundError>, "tzpath": list(zoneinfo.TZPATH)}
    ```

    Seconds, hours and megabytes are rounded to 0.1. On an unchanged night, `names_waiting` is the state's, and `None` stands for what the night did not measure.
  - `handler(event, context)` (`# pragma: no cover`, thin AWS wiring):
    - `Config.from_env(dict(os.environ))`;
    - one `boto3.client("s3", config=botocore.config.Config(max_pool_connections=UPLOAD_WORKERS))`, with an `S3Bucket` for the model and the state and an `S3SiteBucket` for the site;
    - `sns = boto3.client("sns")`, and `mailer = lambda subject, body: sns.publish(TopicArn=cfg.topic_arn, Subject=subject, Message=body)`;
    - the `Runtime` built as `nightly.handler.handler` builds it;
    - `run(..., clock=lambda: datetime.now(timezone.utc), pinger=ping, mode=parse_event(event))`.
- Produces, in `tests/publisher_helpers.py`:
  - `NOW = datetime(2026, 12, 11, 2, 0, 15, tzinfo=timezone.utc)`, `RUNTIME = Runtime("1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f809", 3008, lambda: 800.0)`, `COMMIT = "0123456789abcdef0123456789abcdef01234567"`, `ADDRESS = "https://hc-ping.com/abc"`;
  - `config(tmp_path) -> Config`;
  - `small_model(root: Path) -> Path`: a model built with `model.build.build` from `model_helpers` boards, as the `site` fixture's;
  - `model_bucket(model_dir: Path, build_id: str = "20261211T014015Z-1a2b3c4d") -> MemoryBucket`: the five tables under `models/<id>/`; a manifest with `build_id`, `tables` (`key`, `bytes`, `sha256`) and `code.model_fingerprint = model.stage.fingerprint()`; `latest.json` the same bytes;
  - `quiet_build = functools.partial(timeline.build.build, check_sentences=False)`;
  - `fake_build(files: dict[str, str | bytes], facts: Facts, calls: list) -> Callable`: records `(model_dir, out_dir, Path.cwd())`, writes the files and the marker into `out_dir`, and returns `Built(counts, facts)`;
  - `FACTS`: a board 18 hours before `NOW`, a story, no names.

- [ ] **Step 1: Write the failing tests** (`tests/test_publisher_handler.py`; `work_dir` under `tmp_path`; pings and emails collected in lists; `extensions=lambda: []` unless the test is about extensions):
  - `test_config_refuses_missing_shared_or_malformed_settings`.
  - `test_parse_event`, parametrized: `{"drill": True}`, `{"dry_run": True}`, both, `{"drill": "true"}`, `{}`, `None` and a scheduler event.
  - `test_a_night_publishes_the_model_it_reads` (the whole path), with `small_model`, `model_bucket` and `quiet_build`:
    - the site bucket holds exactly the files of a direct `quiet_build` of the same three tables, byte for byte, each with its type and `max-age=300`;
    - one note and the state are written;
    - the summary says `published`, and its `files`, `pages` and `story` are the build's.
  - `test_the_build_gets_the_three_tables_and_runs_in_the_work_folder`: `fake_build`'s call is `(work / "model", work / "site", work)`, and `work / "model"` holds exactly the three tables.
  - `test_same_build_and_same_code_uploads_nothing`: the second run's `action` is `unchanged`; the site's `ops` are empty; no download; no new key in the state bucket; no email.
  - `test_same_build_with_new_code_uploads`: a state whose `site_code_sha256` is 64 zeros.
  - `test_a_board_25_hours_old_passes_and_27_fails`, parametrized over the publishing and the unchanged path: `TooOld`, nothing uploaded, a `/fail` ping.
  - `test_the_age_limit_on_an_israeli_machine` (Review Focus 4): the same, under `israeli_machine`.
  - `test_a_banned_phrase_or_a_missing_line_uploads_nothing`, parametrized over a page holding "took off" and a page without the source line: `WordingError`; no put and no delete.
  - `test_an_unknown_type_or_a_guard_uploads_nothing`, parametrized over a built `favicon.ico`, a site bucket named `flights-archive-archivebucket-x`, and 26 keys to delete.
  - `test_a_dry_run_writes_only_its_file_list`: the site's `ops` are one listing; no state, no note, no email; `dry-run/20261211T020015Z.json` lists the build's files as `site_files` gives them; the summary's `dry_run` names it.
  - `test_a_dry_run_builds_even_when_nothing_is_new`.
  - The email:
    - `test_a_new_code_emails_once_and_is_recorded`;
    - `test_the_same_list_the_next_night_sends_nothing`, with a second model build so the night is not unchanged;
    - `test_a_failed_send_leaves_the_night_good_and_the_code_unrecorded`;
    - `test_a_code_that_returns_emails_again`;
    - `test_no_email_on_an_unchanged_or_dry_night`.
  - `test_the_state_is_written_last`: in the state bucket's `ops`, the state's write follows the note's; each comes after every site op.
  - `test_a_failed_upload_writes_no_state_and_no_note`.
  - `test_the_note_is_written_once_after_the_listing_matched`: with `clock` giving `NOW`, `NOW + 5 s` and `NOW + 9 s`:
    - the note's key is `published/20261211T020024Z.json`;
    - its `published_at` is `"2026-12-11T02:00:24Z"` and its `upload_began_at` is `"2026-12-11T02:00:20Z"`;
    - its `file_list_sha256` is `list_sha256` of the build;
    - its `commit` is `COMMIT`;
    - a second case: a hook on the `index.html` put deletes an already uploaded key (hooks run before their call), so the listing after does not match: `ListingMismatch`, `/fail`, no note and no state.
  - `test_a_note_that_cannot_be_written_fails_the_night_and_writes_no_state`: an object already at the note's key; `ConditionFailed`, `/fail`, no state; the site is already published.
  - `test_no_note_on_an_unchanged_night_a_dry_run_a_drill_or_a_failed_night`.
  - `test_pings_start_then_success_with_the_summary`, and `test_each_failure_pings_fail_with_its_reason`, parametrized over a model of other code, a failed table hash, `TooOld`, `WordingError`, `GuardError`, a failed upload and `ListingMismatch`.
  - `test_no_healthcheck_url_means_empty_ping_urls`.
  - `test_the_drill_fails_before_reading_anything_and_sends_the_test_email`: `DrillError`; all three buckets' `ops` empty; one email whose subject is the drill's; the `/fail` reason names the nightly site publish and "test email sent".
  - `test_a_drill_whose_email_fails_says_so`.
  - `test_a_warm_start_empties_the_work_folder_and_restores_the_current_folder` (Review Focus 1):
    - leftover `model/`, `site/` and `site.building/` (with the marker) and a stray file in `work_dir` are gone when the build is called;
    - `Path.cwd()` after `run` equals before it, after a success and after a build that raises.
  - `test_the_pointer_moving_mid_night_changes_nothing` (Review Focus 2): a hook on the first table download rewrites `latest.json` to name another build; the note's and the state's `model_build_id` are the first.
  - `test_an_unreadable_state_fails_before_any_upload` (Review Focus 3).
  - `test_an_installed_extension_fails_the_night`, parametrized over before and after the build.
  - `test_the_summary_has_every_figure`, parametrized over the three actions: the keys exactly; `memory_mb.size == 3008`; `seconds_left == 800.0`; `commit == COMMIT`.
  - `test_publisher_imports_and_patches_nothing_it_should_not`, an `ast` walk over `src/publisher/` and `src/timeline/sentences.py` as `tests/test_frozen.py` walks:
    - no import of `collector`, `timeline.record`, `urllib`, `http` or `requests`;
    - no `setattr` call;
    - no assignment to an attribute of any name but `self`.
  - `test_nothing_but_tests_turns_the_sentence_checks_off` (pre-flight, Deviations 1; the design's anti-goal "A sentence that is no longer true goes live"): `inspect.signature(run).parameters["build"].default is timeline.build.build`; the text `check_sentences` appears in no file under `src/publisher/` and not in `inspect.getsource(timeline.build.main)`. `handler()` is `# pragma: no cover`, so this is what holds it to the real build. Task 11 adds the same for `scripts/publish_check.py`.
  - `test_every_key_of_a_real_build_passes`, moved here from Task 4 into `tests/test_publisher_site.py`: `quiet_build` of a small model (as `tests/test_timeline_build.py`'s `make_site` builds one) lists every file but the marker, and every key passes the file-name rule.
  - `test_the_summary_has_every_figure` also covers `tzdata` absent (`importlib.metadata.version` monkeypatched to raise `PackageNotFoundError`): the summary's `tzdata` is `None` and the night does not fail.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement** `src/publisher/handler.py` and `tests/publisher_helpers.py`.
- [ ] **Step 4: Run; pass.** Then the full suite. Time `tests/test_publisher_handler.py` alone and note it in the commit message; a run past about 20 s is raised with the main session (the mutation check's `TIME_LIMIT` is 120 s).
- [ ] **Step 5: Mutation entries** (`PUBLISHER_HANDLER`):
  - "publisher: the code half of nothing-new dropped" → `test_same_build_with_new_code_uploads`;
  - "publisher: an unchanged night skips the age check" and "publisher: age limit off" → `test_a_board_25_hours_old_passes_and_27_fails`;
  - "publisher: wording check not called" and "publisher: wording result ignored" → `test_a_banned_phrase_or_a_missing_line_uploads_nothing`;
  - "publisher: guards not called" → `test_an_unknown_type_or_a_guard_uploads_nothing`;
  - "publisher: dry run uploads" (its condition → `False`) → `test_a_dry_run_writes_only_its_file_list`;
  - "publisher: state written before the upload" → `test_the_state_is_written_last`;
  - "publisher: note written before the upload" → `test_a_failed_upload_writes_no_state_and_no_note`;
  - "publisher: a note on an unchanged night" (a `notes.write_note(...)` inserted before the unchanged return) → `test_same_build_and_same_code_uploads_nothing`;
  - "publisher: codes recorded when the send failed" → `test_a_failed_send_leaves_the_night_good_and_the_code_unrecorded`;
  - "publisher: work folder not emptied first" and "publisher: current folder not restored" → `test_a_warm_start_empties_the_work_folder_and_restores_the_current_folder`;
  - "publisher: build outside the work folder" (the change of folder removed) → `test_the_build_gets_the_three_tables_and_runs_in_the_work_folder`;
  - "publisher: listing after not called" → `test_the_note_is_written_once_after_the_listing_matched`, by its second case (the hook on the `index.html` put);
  - "publisher: fingerprint guard not called" → `test_each_failure_pings_fail_with_its_reason`;
  - "publisher: drill after the reads" → `test_the_drill_fails_before_reading_anything_and_sends_the_test_email`;
  - "publisher: no start ping", "publisher: no reason in the fail ping" and "publisher: summary not sent" → `test_pings_start_then_success_with_the_summary` and `test_each_failure_pings_fail_with_its_reason`;
  - "publisher: extensions not checked before" and "publisher: extensions not checked after" → `test_an_installed_extension_fails_the_night`;
  - "publisher: imports timeline.record" → `test_publisher_imports_and_patches_nothing_it_should_not`.

  Run the stale check, then the entries of `src/publisher/handler.py`.
- [ ] **Step 6: Commit.** Message: `q23: the nightly site publish: read, build, check, upload in order, list again, a dated note, an email only when a name waits, the state last, one summary line and healthchecks.io pings`.
- [ ] **Step 7: Review (Opus).** The reviewer walks the design's thirteen steps against `run()`, line by line.

### Task 9: The stack: template, `samconfig.toml`, layer; `tzdata`; lint in CI

Implementer: integration (Opus). Design: sections 1 (the schedule), 5 (the stack, the permissions table, the state bucket), 6 (the sizes), 8 (the topic), 10 (the layer, the time-zone data).

**Files:**
- Create: `publish-stack/template.yaml`, `publish-stack/samconfig.toml`, `publish-stack/layer/requirements.txt` (`duckdb==1.5.6` and `tzdata==2026.5`), `tests/test_publish_stack.py`
- Modify: `requirements-dev.txt` (`tzdata==2026.5`); `.github/workflows/ci.yml` (the cfn-lint line gains `publish-stack/template.yaml`)
- Modify: `scripts/mutation_check.py`: `PUBLISH_STACK = ("publish-stack/template.yaml", ["tests/test_publish_stack.py"])`, `PUBLISH_LAYER = ("publish-stack/layer/requirements.txt", ["tests/test_publish_stack.py"])`, `PUBLISH_SAMCONFIG = ("publish-stack/samconfig.toml", ["tests/test_publish_stack.py"])` (Task 10 adds its own test file), `DEV_REQUIREMENTS = ("requirements-dev.txt", ["tests/test_publish_stack.py"])`, and the entries.

**Interfaces:**
- Consumes: Task 8's `publisher.handler.handler` and its environment variables; `model-stack/template.yaml` (read by a test).
- Produces: `publish-stack/template.yaml` (`Transform: AWS::Serverless-2016-10-31`; a description naming `docs/nightly-site.md` and why the stack is separate).
  - **Parameters:**
    - `ModelBucketName` (`AllowedPattern: ^flights-archive-model-modelbucket-[a-z0-9]+$`);
    - `SiteBucketName` (`AllowedPattern: ^flights-archive-site-sitebucket-[a-z0-9]+$`);
    - `HealthcheckUrl` (`NoEcho: true`, `MinLength: 20`);
    - `AlertEmail` (`NoEcho: true`, `AllowedPattern: ^[^@\s]+@[^@\s]+\.[^@\s]+$`, written in single quotes in the YAML: `\s` is not an escape a double-quoted YAML string allows);
    - `Commit` (`AllowedPattern: ^[0-9a-f]{40}$`);
    - `ScheduleState` (`DISABLED` by default, `[ENABLED, DISABLED]`).

    No default anywhere but `ScheduleState`'s.
  - **`StateBucket` (`AWS::S3::Bucket`):**
    - `DeletionPolicy: Retain` and `UpdateReplacePolicy: Retain`;
    - `BucketOwnerEnforced`, the four public-access blocks true, `AES256`;
    - no lifecycle rule, no versioning, no Object Lock.
  - **`PublishTopic` (`AWS::SNS::Topic`):** one subscription, `Protocol: email`, `Endpoint: !Ref AlertEmail`, the pattern of the collector's `AlertTopic`.
  - **`DuckDBLayer`:** as the model stack's (`ContentUri: layer/`, python3.13, arm64, `BuildMethod: python3.13`, `BuildArchitecture: arm64`).
  - **`PublishFunction` (`AWS::Serverless::Function`):**
    - `CodeUri: ../src/`, `Handler: publisher.handler.handler`, `Runtime: python3.13`, `Architectures: [arm64]`;
    - `MemorySize: 3008`, `EphemeralStorage: {Size: 512}`, `Timeout: 900`, `ReservedConcurrentExecutions: 1`;
    - `Layers: [!Ref DuckDBLayer]`;
    - `RuntimeManagementConfig: {UpdateRuntimeOn: FunctionUpdate}`;
    - `EventInvokeConfig: {MaximumRetryAttempts: 0, MaximumEventAgeInSeconds: 60}`;
    - `LoggingConfig: {LogGroup: !Ref PublishLogs}`;
    - `Environment`:
      - `MODEL_BUCKET: !Ref ModelBucketName`, `SITE_BUCKET: !Ref SiteBucketName`;
      - `STATE_BUCKET: !Ref StateBucket`, `TOPIC_ARN: !Ref PublishTopic`;
      - `HEALTHCHECK_URL: !Ref HealthcheckUrl`, `COMMIT: !Ref Commit`;
      - `PYTHONTZPATH: ""`;
    - `Events: {Nightly: {Type: ScheduleV2, Properties: {ScheduleExpression: "cron(0 2 * * ? *)", State: !Ref ScheduleState, RetryPolicy: {MaximumRetryAttempts: 0}}}}`;
    - `Policies`, one statement each, by `Sid`:

      | Sid | Action | Resource |
      |---|---|---|
      | `ReadTheModel` | `s3:GetObject` | `!Sub "arn:aws:s3:::${ModelBucketName}/latest.json"`, `!Sub "arn:aws:s3:::${ModelBucketName}/models/*"` |
      | `WriteTheSite` | `s3:PutObject`, `s3:DeleteObject` | `!Sub "arn:aws:s3:::${SiteBucketName}/*"` |
      | `ListTheSite` | `s3:ListBucket` | `!Sub "arn:aws:s3:::${SiteBucketName}"` |
      | `KeepTheState` | `s3:GetObject`, `s3:PutObject` | `!Sub "${StateBucket.Arn}/state/*"` |
      | `WriteTheDryRuns` | `s3:PutObject` | `!Sub "${StateBucket.Arn}/dry-run/*"` (put only: the function never reads them; the owner's proof script does, under the owner's login. Owner, 2026-12-10, Deviations 1) |
      | `WriteTheNotes` | `s3:PutObject` | `!Sub "${StateBucket.Arn}/published/*"` |
      | `ListTheState` | `s3:ListBucket` | `!GetAtt StateBucket.Arn` |
      | `SendTheEmail` | `sns:Publish` | `!Ref PublishTopic` |

      A comment on `ListTheState`: without it a missing state file answers 403, not 404.
  - **`PublishLogs` (`AWS::Logs::LogGroup`):** `LogGroupName: !Sub "/${AWS::StackName}/publish"`, `RetentionInDays: 30`.
  - **Outputs:** `StateBucketName`, `PublishFunctionName`, `PublishTopicArn`, with no `Export`.
  - **`publish-stack/samconfig.toml`:** the model stack's shape, with `stack_name = "flights-archive-publish"`, `region = "il-central-1"`, `profile = "flights-sam"`, `use_container = false`, `capabilities = "CAPABILITY_IAM"`, `confirm_changeset = true` and `resolve_s3 = true`.

- [ ] **Step 1: Write the failing tests** (`tests/test_publish_stack.py`, decoding with `cfnlint.decode.decode` as `tests/test_model_stack.py` does):
  - `test_only_the_five_expected_resources`.
  - `test_no_statement_names_the_archive_or_cloudfront`:
    - the serialized `Policies` hold neither `archivebucket` nor `cloudfront` (case ignored), and no `Resource` is `*`;
    - the template has no parameter naming the archive.
  - `test_the_site_bucket_is_put_delete_and_list`: the statements naming `${SiteBucketName}` hold exactly `s3:PutObject` and `s3:DeleteObject` on `/*`, and `s3:ListBucket` on the bucket.
  - `test_the_model_bucket_is_read_only_on_the_pointer_and_the_builds`.
  - `test_the_permissions_are_the_designs`: the eight statements by `Sid`, exactly as in the table, and no ninth.
  - `test_the_notes_are_put_only_and_nothing_deletes_from_the_state_bucket`:
    - every statement naming `/published/` holds only `s3:PutObject`;
    - no statement naming `StateBucket` holds `s3:DeleteObject`, `s3:Delete*` or `s3:*`.
  - `test_the_state_bucket_is_private_kept_and_never_expires`: the four blocks; `BucketOwnerEnforced`; `AES256`; `DeletionPolicy` and `UpdateReplacePolicy` both `Retain`; no `LifecycleConfiguration`, `VersioningConfiguration` or `ObjectLockEnabled`.
  - `test_no_import_and_no_export`: no `Fn::ImportValue` anywhere in the decoded template, and no `Export` in `Outputs`.
  - `test_this_start_is_after_the_models_last_possible_end`:
    - read both templates' `cron(M H * * ? *)` (single integers, or the test fails to parse) and `model-stack`'s `Timeout`;
    - `2:00 >= 1:40 + 900 s`;
    - with `Timeout: 1500` given to the model template text, the test's helper says no.
  - `test_the_schedule_starts_switched_off`; `test_no_retries_and_a_short_event_age`.
  - `test_the_sizes`: 3008, `{"Size": 512}`, 900, `["arm64"]`, `python3.13`, `publisher.handler.handler`, `../src/`, `ReservedConcurrentExecutions == 1`.
  - `test_the_runtime_changes_only_on_a_deploy`; `test_logs_go_to_a_group_created_first`.
  - `test_the_addresses_are_secrets_and_the_commit_a_commit`: `NoEcho` on `HealthcheckUrl` and `AlertEmail`; no `Default` on either; `Commit`'s pattern.
  - `test_the_function_reads_zone_data_from_its_layer`: `PYTHONTZPATH == ""`.
  - `test_the_environment_names_every_setting`.
  - `test_the_duckdb_pins_are_one`: the `duckdb==` lines of both layers and `requirements-dev.txt` are equal.
  - `test_tzdata_is_pinned_and_equal`: `tzdata==` with an exact version, the same in the layer and `requirements-dev.txt`.
  - `test_the_folders_samconfig_names_the_publish_stack`, read with `tomllib`; the model's and the root's still name their own.
  - `test_the_site_reads_israel_time_from_the_tzdata_package`: a subprocess `[sys.executable, "-c", ...]` with `PYTHONTZPATH=""` and `PYTHONPATH=src`. It asserts:
    - `zoneinfo.TZPATH == ()`;
    - `timeline.words.il_time(datetime(2026, 10, 24, 22, 0))` prints `2026-10-25 01:00:00+03:00`;
    - `il_time(datetime(2026, 10, 25, 0, 0))` prints `2026-10-25 02:00:00+02:00` (both run on this Mac on 2026-12-10 with its own zone data).
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Write** the three files, the `requirements-dev.txt` line and the CI line. The implementer runs no `pip install`: the venv is shared with Task 11, running beside it, so the main session installs `tzdata==2026.5` into it before Tasks 9 and 11 start (Deviations 1). Then `.venv/bin/python -c "import tzdata; print(tzdata.IANA_VERSION)"` must print `2026e`, this Mac's `/usr/share/zoneinfo/+VERSION`. If it does not, stop and report to the main session, which:
  - pin the release whose `IANA_VERSION` is `2026e` (at least a month old on PyPI: `https://pypi.org/pypi/tzdata/<version>/json`, `upload_time`);
  - record it in "Deviations".
- [ ] **Step 4: Run; pass.** Then the full suite. Run `.venv/bin/cfn-lint --regions il-central-1 -- template.yaml site-template.yaml model-stack/template.yaml publish-stack/template.yaml`: no output. A warning on the empty `PYTHONTZPATH` or on `Retain` is recorded in "Deviations" with its fix.
- [ ] **Step 5: The local build.** This needs `python3.13` on the `PATH`, and no Docker. Run `cd publish-stack && sam build --template-file template.yaml --build-dir .aws-sam/build`. Expected:
  - "Build Succeeded";
  - `.aws-sam/build/PublishFunction/publisher/handler.py`, `.aws-sam/build/PublishFunction/timeline/static/fonts/LICENSE.txt`, `.aws-sam/build/DuckDBLayer/python/tzdata/zoneinfo/Asia/Jerusalem` and `.aws-sam/build/DuckDBLayer/python/_duckdb.cpython-313-aarch64-linux-gnu.so` exist;
  - from the repository root, `PYTHONPATH=src .venv/bin/python -c "from pathlib import Path; from publisher.site import code_fingerprint, SITE_CODE_SHA256; b = Path('publish-stack/.aws-sam/build/PublishFunction'); print(code_fingerprint([b / 'timeline', b / 'publisher']) == SITE_CODE_SHA256)"` prints `True`, so the packaged function reads the same site code;
  - `du -sh` of both folders together is far below Lambda's 250 MB. The model's were 28 MB and 53 MB (the q2 plan, deviation 5).

  Record the sizes in "Deviations", then `rm -rf publish-stack/.aws-sam`. Nothing is deployed.
- [ ] **Step 6: Mutation entries.** On `PUBLISH_STACK`:
  - "publish stack: the archive readable" (`arn:aws:s3:::flights-archive-archivebucket-onpwo5ns74tw/*` added to `ReadTheModel`'s resources) and "publish stack: a CloudFront permission" (`cloudfront:CreateInvalidation` added to `WriteTheSite`) → `test_no_statement_names_the_archive_or_cloudfront`;
  - "publish stack: site bucket readable" (`s3:GetObject` added to `WriteTheSite`) → `test_the_site_bucket_is_put_delete_and_list`;
  - "publish stack: dry runs readable" (`s3:GetObject` added to `WriteTheDryRuns`) → `test_the_permissions_are_the_designs`;
  - "publish stack: model bucket writable" → `test_the_model_bucket_is_read_only_on_the_pointer_and_the_builds`;
  - "publish stack: notes deletable" (`s3:DeleteObject` added to `WriteTheNotes`) → `test_the_notes_are_put_only_and_nothing_deletes_from_the_state_bucket`;
  - "publish stack: state bucket public", "publish stack: state bucket deleted with the stack" (`Retain` → `Delete`) and "publish stack: state bucket expires" (a lifecycle rule inserted) → `test_the_state_bucket_is_private_kept_and_never_expires`;
  - "publish stack: an exported output" → `test_no_import_and_no_export`;
  - "publish stack: starts at 01:50" → `test_this_start_is_after_the_models_last_possible_end`;
  - "publish stack: schedule on by default" → `test_the_schedule_starts_switched_off`;
  - "publish stack: function retries" and "publish stack: schedule retries" → `test_no_retries_and_a_short_event_age`;
  - "publish stack: more than one run at a time" and "publish stack: memory 2048" → `test_the_sizes`;
  - "publish stack: system zone data" (the `PYTHONTZPATH` line removed) → `test_the_function_reads_zone_data_from_its_layer`;
  - "publish stack: email address shown" (`NoEcho` removed from `AlertEmail`) → `test_the_addresses_are_secrets_and_the_commit_a_commit`.

  Also:
  - "publish layer: another DuckDB" (`PUBLISH_LAYER`: `duckdb==1.5.5`) → `test_the_duckdb_pins_are_one`;
  - "publish layer: tzdata unpinned" (`==` → `>=`) → `test_tzdata_is_pinned_and_equal`;
  - "dev requirements: another tzdata" (`DEV_REQUIREMENTS`) → `test_tzdata_is_pinned_and_equal`;
  - "publish samconfig: aimed at the model" (`PUBLISH_SAMCONFIG`) → `test_the_folders_samconfig_names_the_publish_stack`.

  Run the entries of the four target files.
- [ ] **Step 7: Commit.** Message: `q23: the publish stack: a private state bucket kept with the stack, one email topic, the function sized as designed at 02:00 UTC, its hold on the model, site and state buckets, DuckDB and tzdata as a layer`.
- [ ] **Step 8: Review (Opus).** The reviewer reads the permissions table against the design's section 5 and confirms that `git diff main -- model-stack template.yaml site-template.yaml` is empty.

### Task 10: The deploy script

Implementer: integration (Opus). Design: "Deploy and prove" (the script's paragraph); section 5 ("The commit"); `scripts/deploy_nightly.sh` and `tests/test_deploy_nightly.py` as the pattern.

**Files:**
- Create: `scripts/deploy_publish.sh`, `tests/test_deploy_publish.py`
- Modify: `scripts/mutation_check.py`: `DEPLOY_PUBLISH = ("scripts/deploy_publish.sh", ["tests/test_deploy_publish.py"])`; `PUBLISH_SAMCONFIG` gains `tests/test_deploy_publish.py`.

**Interfaces:**
- Consumes: Task 9's `publish-stack/` and its parameters.
- Produces: `sh scripts/deploy_publish.sh DISABLED|ENABLED`. Its header comment follows `deploy_nightly.sh`'s: it writes to AWS, runs only on the owner's go and in a terminal window, deploys only from a clean tree, and asks for both addresses.
  - Constants: `PROFILE=flights-sam`, `REGION=il-central-1`, `EXPECTED=arn:aws:iam::137953273942:user/doron-admin`, `STACK=flights-archive-publish`, `FOLDER=$ROOT/publish-stack`.

  In order, each refusal printing a reason that ends "nothing deployed" and exiting 1:
  1. One argument, `DISABLED` or `ENABLED`; anything else is refused, no argument included.
  2. `$FOLDER/samconfig.toml` without the line `stack_name = "flights-archive-publish"` is refused.
  3. The clean-tree check, as `deploy_nightly.sh`'s `clean_tree`.
  4. The identity check, as `deploy_nightly.sh`'s.
  5. The two bucket names, read-only, from `aws cloudformation describe-stacks --stack-name <stack> --profile --region --query "Stacks[0].Outputs[?OutputKey=='<key>'].OutputValue" --output text`:
     - `flights-archive-model`, `ModelBucketName`, which must match `flights-archive-model-modelbucket-?*`;
     - `flights-archive-site`, `SiteBucketName`, which must match `flights-archive-site-sitebucket-?*`.
  6. "healthchecks.io ping address for the site publish check:" on standard error, read with echo off at a terminal, as `deploy_nightly.sh` reads it; it must match `https://hc-ping.com/?*`.
  7. "email address for the site publish's emails:" on standard error, read with echo on; it must match `?*@?*.?*` and hold no whitespace.
  8. The clean-tree check again, then `commit=$(git -C "$ROOT" rev-parse HEAD)`.
  9. `cd "$FOLDER"`; `sam build --template-file template.yaml --build-dir .aws-sam/build`.
  10. `sam deploy --template-file .aws-sam/build/template.yaml --stack-name "$STACK" --profile "$PROFILE" --region "$REGION" --capabilities CAPABILITY_IAM --resolve-s3 --confirm-changeset --parameter-overrides "ModelBucketName=$model" "SiteBucketName=$site" "HealthcheckUrl=$url" "AlertEmail=$email" "Commit=$commit" "ScheduleState=$state"`.

  Neither address is printed.

- [ ] **Step 1: Write the failing tests.** Use a fake `aws` and a fake `sam` first on the `PATH`, as `tests/test_deploy_nightly.py` makes them. The fake `aws` answers `sts` and each `describe-stacks` by its stack name. Run from a committed copy of what the script reads, with `clean_env`, `GIT` and the pseudo-terminal helpers imported from `tests/test_deploy_nightly.py`.
  - `test_checks_then_builds_then_deploys`, parametrized over both states: exactly these calls, both `sam` calls in `<copy>/publish-stack`:
    - the identity;
    - the model's output, then the site's;
    - `sam build`, then `sam deploy` with the overrides above;
    - `Commit=` the copy's `HEAD`.
  - `test_the_commit_passed_is_heads`: after a second commit in the copy, its new `HEAD`.
  - `test_no_argument_deploys_nothing`; `test_an_unknown_argument_deploys_nothing` (`enabled`, `--stack-name flights-archive`, `ENABLED extra`).
  - `test_another_account_deploys_nothing`: one call.
  - `test_a_samconfig_naming_another_stack_deploys_nothing`: `flights-archive-model`.
  - `test_changes_no_commit_holds_deploy_nothing`, parametrized over a changed, a staged and a new file.
  - `test_a_site_bucket_output_outside_its_prefix_deploys_nothing`, parametrized over `flights-archive-archivebucket-onpwo5ns74tw`, `None`, `""` and the prefix alone.
  - `test_a_model_bucket_output_outside_its_prefix_deploys_nothing`.
  - `test_a_wrong_ping_address_deploys_nothing`; `test_a_wrong_email_address_deploys_nothing` (empty, no `@`, a space inside).
  - `test_neither_address_is_printed`.
  - `test_it_runs_from_anywhere`.
  - `test_at_a_terminal_the_ping_address_is_not_echoed_and_echo_comes_back`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`DEPLOY_PUBLISH`):
  - "deploy publish: identity not checked" → `test_another_account_deploys_nothing`;
  - "deploy publish: stack not named" and "deploy publish: build folder not named" → `test_checks_then_builds_then_deploys`;
  - "deploy publish: commit not HEAD's" (`rev-parse HEAD~0^{tree}` in place of `rev-parse HEAD`) → `test_the_commit_passed_is_heads`;
  - "deploy publish: any argument accepted" → `test_an_unknown_argument_deploys_nothing`;
  - "deploy publish: the stack name check removed" → `test_a_samconfig_naming_another_stack_deploys_nothing`;
  - "deploy publish: changes no commit holds accepted" → `test_changes_no_commit_holds_deploy_nothing`;
  - "deploy publish: site bucket not checked" and "deploy publish: model bucket not checked" → their tests;
  - "deploy publish: any ping address accepted" and "deploy publish: any email accepted" → their tests;
  - "deploy publish: the email printed" → `test_neither_address_is_printed`;
  - "deploy publish: run where it was started" → `test_it_runs_from_anywhere`;
  - "deploy publish: the address echoed at a terminal" → the terminal test.

  Run the entries of `scripts/deploy_publish.sh` and `publish-stack/samconfig.toml`.
- [ ] **Step 6: Commit.** Message: `q23: the publish stack's deploy script: identity first, both bucket names read from their stacks and checked, the commit passed, both addresses asked for and never shown`.
- [ ] **Step 7: Review (Opus).**

### Task 11: The proof script

Implementer: integration (Opus). Design: "Deploy and prove", steps 5 and 6; "The Mac's role" (the proof); "Tests and mutation checks", the proof row. Pattern: `scripts/nightly_check.py`.

**Files:**
- Create: `scripts/publish_check.py`, `tests/test_publish_check.py`
- Modify: `scripts/mutation_check.py`: `PUBLISH_CHECK = ("scripts/publish_check.py", ["tests/test_publish_check.py"])`.

**Interfaces:**
- Consumes:
  - `open_bucket` and `Refused` from `scripts/nightly_check.py`, imported with the script's own folder put on `sys.path`, as it imports `tagged_check`, with a comment saying why: one identity check for both proofs;
  - `publisher.source.fetch_tables`, `ModelError`; `publisher.site.site_files`, `SITE_CODE_SHA256`; `publisher.notes.DRY_RUNS`; `model.stage.fingerprint`; `timeline.build.build`;
  - in the tests: Task 8's `run` in `"dry_run"` mode and `tests/publisher_helpers.py`.
- Produces, in `scripts/publish_check.py` (its docstring gives what it compares, the command and the exit codes):
  - The command: `PYTHONPATH=src .venv/bin/python scripts/publish_check.py --state-bucket <StateBucketName> --model-bucket <ModelBucketName> --work DIR`.
  - `newest_dry_run(states: Bucket) -> tuple[str, dict]`: the largest key under `dry-run/` and its JSON; `Refused` when there is none.
  - `compare(states: Bucket, models: Bucket, work: Path, build: Callable[[Path, Path], object] = timeline.build.build) -> int`, in order:
    1. `work` new or empty, or `Refused`;
    2. `newest_dry_run`;
    3. `SITE_CODE_SHA256` and `model.stage.fingerprint()` equal to the file's, or `Refused` naming both and the file's commit ("check out <commit>");
    4. `models.read(f"models/{build_id}/manifest.json")`, or `Refused` ("removed by the model's 30-day clean-up?"); then `fetch_tables(...)` into `work / "model"` (`ModelError` → `Refused`);
    5. `build(work / "model", work / "mac")`, with the sentence checks on, as on the Mac;
    6. `site_files(work / "mac")` against the file's list, by key: `only in lambda: <key>`, `only in mac: <key>`, `differs: <key>` (size or SHA-256), `content type differs: <key> (<lambda> / <mac>)`;
    7. printed: the key read, the model build, the board time, the commit, both fingerprints, the file count on each side, then `IDENTICAL` or each line.

    It returns 0 when identical and 1 on any difference.
  - `main(argv: list[str], opener: Callable[[str], Bucket] = open_bucket, build=timeline.build.build) -> int`: `Refused` becomes its message on standard error and exit 2.

- [ ] **Step 1: Write the failing tests.** The "Lambda" side is made by Task 8's `run` in dry-run mode, with `quiet_build`, so the script reads what the function writes. `main` gets `opener` returning the right `MemoryBucket` by name, and `build=quiet_build`.
  - `test_the_same_model_and_code_compare_identical`: exit 0, `IDENTICAL`.
  - `test_one_byte_that_differs_is_a_difference`: one file's `sha256` in the dry-run file changed; exit 1; `differs: <key>`.
  - `test_a_file_on_one_side_only_is_a_difference`, parametrized over each side.
  - `test_a_content_type_that_differs_is_a_difference`.
  - `test_another_site_code_is_refused` and `test_another_model_code_is_refused`: exit 2; the build is never called.
  - `test_no_dry_run_is_refused`; `test_the_newest_dry_run_is_read` (two files).
  - `test_the_proof_builds_with_the_sentence_checks_on` (Deviations 1): the `build` defaults of `compare` and `main` are `timeline.build.build`, and the text `check_sentences` appears nowhere in `scripts/publish_check.py`.
  - `test_a_model_cleaned_up_is_refused`; `test_a_work_folder_in_use_is_refused`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`PUBLISH_CHECK`):
  - "publish check: hashes not compared" → `test_one_byte_that_differs_is_a_difference`;
  - "publish check: content types not compared" → `test_a_content_type_that_differs_is_a_difference`;
  - "publish check: files only on the Mac not reported" → `test_a_file_on_one_side_only_is_a_difference`;
  - "publish check: site code not compared" and "publish check: model code not compared" → their tests;
  - "publish check: exit 0 on a difference" → `test_one_byte_that_differs_is_a_difference`;
  - "publish check: the oldest dry run read" → `test_the_newest_dry_run_is_read`.

  Run the entries of `scripts/publish_check.py`.
- [ ] **Step 6: Commit.** Message: `q23: scripts/publish_check.py: a dry run's file list against a Mac build of the same model, by key, size, hash and content type, with both code fingerprints checked first`.
- [ ] **Step 7: Review (Opus).**

### Task 12: Whole-branch review (Fable, main session)

- [ ] **Step 1:** A fresh Fable reviewer reads `git diff main...HEAD` against `docs/nightly-site.md` and this plan: the code, the template, the scripts, the tests, the mutation entries and "Deviations". It confirms that both global `git diff main -- …` commands print nothing.
- [ ] **Step 2:** Each finding is checked against its source. Fixes go to an Opus implementer, with a scoped Opus re-review. Then the full suite and the touched files' entries.

### Task 13: Documents, at the merge

Implementer: transcription (Sonnet). Every claim is checked against the code as built, the template and this plan's "Deviations". Only what is true once the code is merged changes here; what the live switch makes true waits for checklist step 10.

**Files:**
- Modify:
  - `docs/nightly-site.md`: its status line becomes "built to [nightly-site-plan.md](nightly-site-plan.md); not deployed".
  - `docs/operations.md`:
    - a section "## Nightly site publish" after "## Nightly model build", with the status "built, not yet deployed". It covers:
      - what a night does, in six lines, pointing at `nightly-site.md`;
      - deploying with `sh scripts/deploy_publish.sh DISABLED|ENABLED` in a terminal window, from a clean committed tree, with both addresses at the prompts and the change set reviewed;
      - the deploy order: a change to `src/model/` or DuckDB deploys the model's stack, then this one, the same day;
      - a run by hand, the dry run and the proof script, the drill (run after every deploy of this stack);
      - every field of the summary line;
      - the dated notes and where they are;
      - the healthchecks.io check (period 1 day, grace 1 hour), the email, and the terms reminder (period 30 days);
      - the memory rule (2,400 MB on the function's own figure; the design's "Sizing");
      - the takedown order (the schedule off first);
      - the cost, pointing at `nightly-site.md`, "Cost".
    - "Develop": the coverage command with `--cov=publisher`, and cfn-lint on the four templates.
  - `docs/README.md`: after the `nightly-model-plan.md` line, one line for `nightly-site.md` and one for this plan.
  - `docs/nightly-model.md`, "What q23 needs": a pointer to `nightly-site.md`.
  - `docs/publishing.md`, the paragraph "The sentences on "How this works" that rest on the data": the approved replacement, verbatim (design, "Changes to other documents"). The five quoted sentences listed under it go too: the replacement has no list, and ends "Nothing is re-read by hand before an upload."
  - `docs/flight-lookup.md`:476 (not :549, which stays true): beside "always its spoken name", a sentence pointing at `nightly-site.md`, "A missing spoken name". It says, neutrally, that since q23 an airline with no kept name takes the airport's own name, title-cased.
- The counts in `README.md`, `docs/operations.md` and the `mutation_check.py` timing come from Task 14.
- [ ] **Step 1: Update the documents.**
- [ ] **Step 2: Commit.** Message: `q23: documents follow the nightly site publish, as built`.
- [ ] **Step 3: Review (Opus).**

### Task 14: Final verification (main session)

- [ ] **Step 1:** `PYTHONPATH=src .venv/bin/pytest --cov=collector --cov=model --cov=nightly --cov=timeline --cov=publisher --cov-fail-under=95`. Expected: every test passes (the reference test too, on the Mac), coverage at 95% or more. Record the count.
- [ ] **Step 2:** `.venv/bin/python scripts/mutation_check.py`, alone. Expected: "Every mutation was caught." Record the count and the time.
- [ ] **Step 3:** `.venv/bin/cfn-lint --regions il-central-1 -- template.yaml site-template.yaml model-stack/template.yaml publish-stack/template.yaml`. Expected: no output.
- [ ] **Step 4:** Both `git diff main -- …` commands of "Global Constraints". Expected: no output.
- [ ] **Step 5:** Write Steps 1 and 2's counts and Step 2's time where `README.md` and `docs/operations.md` carry them. Commit (`q23: test and mutation counts`).
- [ ] **Step 6:** The push and the merge, each by the main session on the owner's go, after `gh auth status` shows `doronreiffman`.

## Deploy and prove: the owner's checklist

Not agent tasks. Each step is on the owner's go, at the terminal, from the merged and pushed `main`. Every AWS command uses `--profile flights-sam --region il-central-1`, after `aws sts get-caller-identity --profile flights-sam` shows account 137953273942 and user doron-admin. The steps follow the design's "Deploy and prove".

Between the merge and step 8, do not upload a new build by hand. Its "How it's built" sentence says a program uploads the pages every night, and that is not yet true.

1. **The last hand check of wording.** Build the model and the site on the Mac as `docs/operations.md`, "Model" and "Timeline", give. Read, without uploading:
   - `site/how-it-works.html`: sentence 1 and "How it's built";
   - a page that names one of the eight airlines;
   - the front page.
2. **Two healthchecks.io checks**, neither address in the repository:
   - the site's: period 1 day, grace 1 hour;
   - the terms reminder: period 30 days, grace 3 days.

   First confirm that the free plan has room. Then read the terms page's date in the browser and open the reminder's address once.
3. **The first deploy.**
   - `git status --porcelain` prints nothing. Note `aws cloudformation describe-stacks --stack-name <name> --query 'Stacks[0].LastUpdatedTime'` for `flights-archive`, `flights-archive-model` and `flights-archive-site`.
   - In a terminal window: `sh scripts/deploy_publish.sh DISABLED`. Paste the site check's address and type the email address.
   - The change set must hold only new resources in the new stack `flights-archive-publish`. Confirm.
   - Afterwards, the three times are unchanged, and the collector's next receipt arrives on time.
4. **Confirm the subscription** from AWS's email.
5. **The dry run**, the first measurement in a Lambda: `aws lambda invoke --function-name <PublishFunctionName> --invocation-type Event --payload '{"dry_run": true}' --cli-binary-format raw-in-base64-out /tmp/publish-out.json` (outside the checkout: a file left in it would make the deploy script's clean-tree check refuse step 9). Read the summary, in the site check's success ping or in the log group `/flights-archive-publish/publish`:
   - `action` is `dry_run`;
   - the seconds by step, `memory_mb`, `tmp_mb`, `files`;
   - `tzpath` is `[]`. If it is not, the time-zone data came from the image: a deviation.
6. **The proof.** `PYTHONPATH=src .venv/bin/python scripts/publish_check.py --state-bucket <StateBucketName> --model-bucket <ModelBucketName> --work <a new folder>`. Expected: exit 0 and the line "identical: every file's key, size, SHA-256 and content type" (`IDENTICAL`). Its output, date and command go into `docs/nightly-site.md` before the schedule goes on.
7. **The drill.** The same invoke with `--payload '{"drill": true}'`.
   - The site's check shows a failure whose reason names the nightly site publish and "test email sent", and its email arrives.
   - The test email arrives.
   - The collector's and the model's checks stay green.
   - A second dry run clears it.
8. **The first publish, watched.** The same invoke with `--payload '{}'`. The summary says `published`. Open the site and check:
   - the front page's "Updated" line;
   - a day page, a flight page and the search;
   - "How this works" with its new words.

   `aws s3 ls s3://<StateBucketName>/published/` shows one note, and `aws s3 cp s3://<StateBucketName>/published/<key> -` shows a `published_at` that is this publish's.
9. **Live.** `sh scripts/deploy_publish.sh ENABLED`. The next morning:
   - a start and a success on the site's check;
   - the pages read "Updated … hours ago";
   - a second note.
10. **The documents the switch makes true** (main session, Sonnet, on the owner's go). Each is listed in the design's "Changes to other documents":
    - `README.md`: the four places, with only the flow picture's alt text changed;
    - `docs/terms.md`: the clause 2 line, verbatim;
    - `docs/publishing.md`: "The terms date", "Deploy, then publish"'s first line and step 3, "Takedown", and the pointers in the grade line, "The site is a snapshot", the cost and "Rejected";
    - `docs/flight-lookup.md`: "Keeping the figures current", line 582 and the table at line 687;
    - `docs/site-redesign.md`: freshness;
    - `docs/data-model.md`: "Nightly run";
    - `docs/operations.md`: the deploy date, the status of the new section, and the "Publishing" paragraph;
    - `docs/nightly-site.md`: the status line.
11. **After seven nights:**
    - the seven summaries in a table under "Sizing" in `docs/nightly-site.md`;
    - the rules for acting on the seconds set, beside the memory rule the owner approved (2,400 MB on the function's own figure);
    - `UPLOAD_WORKERS` looked at again against `seconds.upload`;
    - the `noindex` follow-on open to decide.

## Deviations

Departures from the plan, in the order they were made, each with its reason.

1. **The pre-flight scan, 2026-12-10, before Task 1.** A fresh Opus reviewer read the plan at 03799e1 against the design and the code. Its 13 findings were checked against the plan, the design, the code and the live model function's role before they were folded in. The owner's answers the same day: the tests-only `check_sentences` keyword (the plan's pick), the build by subagents, and the four calls below.
   - **Task 4's test that needed Task 2** (`check_sentences`, absent in Track B's worktree) moved to Task 8, which adds it to `tests/test_publisher_site.py`.
   - **`tzdata` missing made every night fail.** `importlib.metadata.version` raises `PackageNotFoundError` when the package is absent (checked in `.venv` on 2026-12-10), and `tzdata` reaches the venv only in Task 9. The summary now reads `None` then, with a test.
   - **Mutations a test would miss:** "views: fallback on the number's own page" (below 100 flights the page prints a literal "its airline"; the test now gives ZZ 100 or more), "site: the airline of each day" (an existing entry, caught today only because the second paired model raises; a `names_fallback == ()` assertion added), "publisher: table size not checked" (a short file also fails the hash; a size-only case added), "a missing pointer read as an empty manifest" (the test now matches the reason), "front page not last" (the break is specified as a reordering, not a parallel merge) and "listing after not called" (its hook case moved into Step 1).
   - **Task 8's `previous`** is unpacked from `read_state`'s `(doc, etag)` pair.
   - **Two guard tests added** (Tasks 8 and 11): no production path passes `check_sentences` or another build function, since `handler()` is not covered; and the no-patching walk covers `src/timeline/sentences.py`.
   - **Builders' notes:** a worktree's builder uses the main checkout's venv; the main session installs `tzdata` before Tasks 9 and 11 run side by side; the memory bucket's lock is not held while a hook waits; `all_flights` is hoisted above `flat_delays`; the `site` fixture returns a folder; the email pattern in single quotes; publishing.md's five quoted sentences go with their paragraph; the nearby sentence 5 covers is checked on the page; the checklist's invoke writes outside the checkout.
   - **The owner's four calls:**
     - The `fromhere.js` comment's new words, "Pages are rebuilt and uploaded once a night, so a page", were not on the design's approved list. Approved by the owner.
     - **The email retry.** The design says a failed send is "tried again the next night". Here an unchanged night sends no email, so the retry waits for the next night that publishes. That differs only after a failed model night, which has its own alert. Kept, on the owner's word.
     - **Logs.** The design's row is "its own log group". The function gets SAM's default `AWSLambdaBasicExecutionRole`, which allows `logs:CreateLogGroup`, `CreateLogStream` and `PutLogEvents` on `*`. The live model function has the same (its role read on 2026-12-10). Kept, on the owner's word: write-only, logs only.
     - **The dry-run files.** The design grants `s3:GetObject` on `dry-run/*`, which the function never uses. Dropped on the owner's word: a put-only statement, `WriteTheDryRuns`, and a mutation entry.
   - Every finding was folded in; none was declined.
2. **Tasks 1 to 7, as built (2026-12-10).** Each task was reviewed by a fresh Opus reviewer; these are the departures from the task text.
   - **Task 2** kept Task 1's name `c1_flights` for the hoisted flights in place of `all_flights`: an existing mutation entry names it. In the `Facts(...)` call, `readings=` sits before `names_fallback=`, so the entry "site: fallback list left empty" still matches. The made-up rows of `delay_model` gained `canceled_at_first_sight=False`, the model column `sentences.py` reads, in place of a `.get()` that would hide a missing column.
   - **Task 2, fix round 1:** the review found that no test told sentence 5's shares from its counts (every row had 1,000 flights). Three cases were added (counts rising while shares do not, counts falling while shares rise, the 24- and 70-hour shares equal) with the entries "sentences: counts compared, not shares" and "sentences: 24 and 70 equal accepted".
   - **Task 4:** `MemorySiteBucket.headers` drops a key's entry when the key is deleted, as S3 drops an object's metadata.
   - **Task 6:** the 403 reason ends "; no model to publish", which the task's test required while its quoted reason lacked it. `fetch_tables` creates its folder, since Tasks 8 and 11 pass one that does not exist yet, and it checks all three manifest entries before the first download.
3. **Tasks 7 to 11, as built (2026-12-10).**
   - **Task 7, fix round 1:** `read_state` checks each field's type as well as its presence (a hand-edited list, `null` or `true` refused before any upload), as Review Focus 3 requires; the task's four refusals had left it out. `parse_z` reads back only the form `utc_z` writes. Entry "publisher: state field types not checked".
   - **Task 8:** if the current folder is gone (a process that survived a night killed mid-build), the build returns to the work folder's parent instead of failing on `os.getcwd()`; whether Lambda reuses a process after a timeout is UNVERIFIED. An extra entry, "publisher: board time read as this machine's local time". The helpers' `FACTS` carries the four readings, so the summary's `sentences` field is tested. `small_model`'s boards are dated 2026-12-10, since October boards would fail the age check at `NOW`.
   - **Task 9:** `tzdata==2026.5` was installed into the development venv by the main session before Tasks 9 and 11 ran side by side (uploaded to PyPI 2026-10-03; its `IANA_VERSION` is `2026e`, this Mac's `/usr/share/zoneinfo/+VERSION`; both read 2026-12-10). `sam build` without Docker: the function package 28 MB, of which about 27 MB is boto3 and botocore from `src/requirements.txt`, as in the model's package; the layer 55 MB. Three entry-name prefixes beyond the list ("publish layer: ", "publish samconfig: ", "dev requirements: "), added to it above.
   - **Task 10:** tests beyond the task's list (the clean-tree details, an interrupt, the email typed with echo on), each mirroring `tests/test_deploy_nightly.py`. A bucket refusal prints the stack output's value: a bucket name is never written into the repository, but it may appear in the owner's terminal, as `publish.sh` already prints it.
   - **Task 11:** the success line is "identical: every file's key, size, SHA-256 and content type"; the checklist above now quotes it.
   - **The joins.** Track B merged cleanly (3bfb703). Track D's merge (fa0c2a0) met one conflict in `scripts/mutation_check.py`, two additive regions, resolved by keeping both. After each, the stale check and the full suite passed.
4. **The whole-branch review and its fixes (2026-12-10).**
   - **The email's words before the upload.** The whole-branch review found the email built inside the send's try, so a fault in its words (for example an airline with no published name) was logged as a failed send on a green night, and the owner never heard of the waiting airline. The words are now written after the age check and before the site is listed, in both modes: a fault there fails the night, or the dry run, with the site untouched. Only the send stays in a try, after the upload and the dated note; a failed send still leaves the night good. The design's step 12 still says when the email is sent.
   - **Tests and entries the task reviews had deferred:** the unchanged night's state held byte for byte, the email after the upload and after the dated note, sentence 5's floor on each of its three rows, the type allowlist widened, the front-page check off, the in-memory bucket's hook inside its lock, the listing after ignoring a missing key, the proof script not reporting files only in the function, and a ping address with a space or tab refused by the deploy script.
   - **TooOld** names both causes of an old board: no new model for two nights, or a new one built from boards that old, as when the collector has stopped.
   - **The documents:** the fallback name is used on the whole page of a number grouped under an airline with no kept name, not only in its partner line (`views.py`, the design's "It is used for that whole page"); `docs/flight-lookup.md` and `docs/site-redesign.md` say so. `publishing.md`'s step 3 loses its first clause, made false by the approved replacement; the rest of step 3 waits for checklist step 10.
