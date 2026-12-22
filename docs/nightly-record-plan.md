# The nightly record (q33) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Grade**, quoted from the design (`docs/nightly-record.md:3`):

> Grade: production-lean, as the two nightly functions were built ([nightly-model.md](nightly-model.md), [nightly-site.md](nightly-site.md)): tested code, a mutation check (the code is broken on purpose and a test must fail), a fresh review before anything ships. Cheap, boring infrastructure: one function, one schedule, one small private bucket, one email topic. The grade is assumed. It is mine to change.

**Goal:** A Lambda function in a fifth stack, `flights-archive-record`, that runs at 02:20 UTC. It reads the newest model, puts the stored first result (if any) where the frozen code looks for it, runs `timeline.record.main` unchanged, and keeps a locked note of every night and the first result once, in a private bucket with Object Lock and versioning. It emails the owner at the gate and when a later run differs, and reports to healthchecks.io. Two scripts go with it: one deploys the stack and refuses a checkout whose four frozen timeline files differ from tag `record-v1`; the other compares a dry run's text with a Mac run of the same model.

**Architecture:**
- **A new package, `src/recorder/`,** written as `src/publisher/` is: a plain `run()` given its two buckets, clock, ping, mailer, topic count and the frozen call, and a thin `handler()` that wires the real ones.
  - `bucket.py`: the record bucket's S3 calls (the version listing, the current read with its version id, the locked put) on `nightly.bucket.S3Bucket`, whose `put_new` it inherits; an in-memory stand-in with versions, delete markers and locks.
  - `notes.py`: the keys, the night's note, the code's fingerprints, the emails.
  - `frozen.py`: the one-version check of the stored result, the copy into the work folder, the call, and what is read back.
  - `handler.py`: the night.
- **Reused unchanged** (no file under `src/nightly/` or `src/publisher/` changes):
  - `publisher.source`: `read_pointer`, `check_code`, `fetch_tables`, `TABLES`, `ModelError`;
  - `publisher.notes`: `utc_z`, `KEY_TIME`, `dry_run_key`; `publisher.site.code_fingerprint`;
  - `nightly.bucket`: `S3Bucket` (its `put_new`), `ConditionFailed`, `CONDITION_CODES`, `MISSING_CODES`, `Item`, `Bucket`, `MemoryBucket`;
  - `nightly.handler`: `ping`, `Runtime`, `installed_extensions`, `ExtensionError`; `nightly.measure`: `Sampler`, `peak_memory_mb`; `model.stage.fingerprint`.
- **The infrastructure** sits in `record-stack/`: the template, a `samconfig.toml` of its own, the layer with DuckDB and `tzdata`.
- **Two scripts:** `scripts/deploy_record.sh` after `scripts/deploy_publish.sh`; `scripts/record_check.py` after `scripts/publish_check.py`, importing its `check_work` and `newest_dry_run` and `nightly_check`'s `open_bucket` and `Refused`.

**Tech Stack:** Python 3.13 (3.13.18 in `.venv`), boto3 1.43.119, DuckDB 1.5.6, `tzdata` 2026.5, AWS SAM CLI 1.170.0, pytest 9.2.0 with botocore's `Stubber`, cfn-lint 1.58.0, POSIX `sh`. Read with `.venv/bin/pip list`, `sam --version` and `.venv/bin/python --version` on 2026-12-16.

**Spec:** `docs/nightly-record.md` at d317a45, approved by the owner on 2026-12-16 with every designer's call as written. Executors read the design sections their task names; the design's words win over any paraphrase here.

## Global Constraints

- **Cost**, as the design gives it ("Cost"): "About 3 cents a month at list price today, about 15 cents a year on." healthchecks.io stays on its free plan. No paid service is added.
- **Running things.**
  - Everything runs with `.venv/bin/...` and `PYTHONPATH=src`. One test file: `PYTHONPATH=src .venv/bin/pytest -o addopts="" -q tests/<file>`.
  - macOS has no `timeout`: use `perl -e 'alarm N; exec @ARGV' <command>`.
  - The shell is zsh: read `$?` on a command without a pipe, and write flags out, never in one unquoted variable.
- **The record (frozen).**
  - No task edits `src/model/`, `src/timeline/load.py`, `counting.py`, `rates.py` or `record.py` (tag `record-v1`).
  - No code wraps, patches or assigns to anything in them, even at run time, and no new test does either: no `monkeypatch.setattr` on `timeline.record` or any frozen module. The new code calls `timeline.record.main` and `model.stage.fingerprint` unchanged and reads what they return or write.
  - The real `main` runs in the new tests with its own `COUNTING_START` and gate, which no test model reaches. The gate's path is tested with a stand-in for `main`, passed in as `run()`'s `record` argument (design, "Tests and mutation checks").
  - A task that finds it needs a frozen change stops and reports to the main session, and the owner is asked.
  - At every commit, `git diff --quiet record-v1 -- src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py` exits 0.
- **Nothing live changes.** At every commit, `git diff main -- template.yaml samconfig.toml site-template.yaml model-stack publish-stack src/collector src/model src/nightly src/publisher src/timeline src/requirements.txt requirements-dev.txt scripts/publish.sh scripts/deploy_nightly.sh scripts/deploy_publish.sh scripts/nightly_check.py scripts/publish_check.py scripts/tagged_check.py` prints nothing. So the publisher's `SITE_CODE_SHA256`, its proof and the model's fingerprint stay as they are, and no other stack needs a deploy.
- **What `src/recorder/` may import:** the standard library, `boto3`, `botocore`, `duckdb`, `nightly`, `publisher`, `recorder`, the `timeline` package, and two frozen names:
  - from `timeline.record`, only `main` and `TAG`;
  - from `model`, only `model.stage.fingerprint` (see "Design and code", 1).
  - Never `collector`, `urllib`, `http` or `requests`. It pings only through `nightly.handler.ping`, makes only an `s3` and an `sns` client, and never calls data.gov.il or iaa.gov.il. Task 4's test holds all of this.
- **No running count leaves AWS or enters the repository** (design calls 13 and 16): not in the summary, an email, a ping, an exception's message, a public document, a commit message or the proof script's output. Test texts are made up.
- **Times.** Every time `src/recorder/` makes or writes is timezone-aware UTC; `run()` refuses a naive clock. The frozen code's own times are written by it and copied as they are, never converted.
- **Agents do not deploy.** No task makes an AWS call, runs `sam deploy`, pushes or calls `gh`. The one `sam build` is Task 5's, into `record-stack/.aws-sam/` (ignored by `.gitignore`'s `.aws-sam/`), without Docker. Every deploy, invoke, schedule change and push is the owner's ("Deploy and prove").
- **Tests stay outside the checkout.** Every model, work and output folder sits under `tmp_path`; no task reads `data/`.
- **No secrets in the repository:** no healthchecks.io address, credentials or email address. Tests use `https://hc-ping.com/abc` and `owner@example.invalid`.
- **The suite passes at every commit**, with coverage at 95% or more: from Task 1 on, `PYTHONPATH=src .venv/bin/pytest --cov=collector --cov=model --cov=nightly --cov=timeline --cov=publisher --cov=recorder --cov-fail-under=95`.
- **The mutation check.** `scripts/mutation_check.py` edits files in place: run it alone, with nothing else running from the checkout.
  - Every new entry goes in `COLLECTOR_MUTATIONS`, with a target constant named in its task. Name prefixes: "recorder: ", "record stack: ", "record layer: ", "record samconfig: ", "deploy record: ", "record check: ". Entries are picked by target file, not by name.
  - Each task runs the entries of the files it touched, with the guard that stops an empty list:

  ```sh
  PYTHONPATH=scripts .venv/bin/python -c 'import sys, mutation_check as m
  names = [n for n, ((f, _), _, _) in m.MUTATIONS.items() if f in sys.argv[1:]]
  sys.exit(m.main(names) if names else "no entries target " + " ".join(sys.argv[1:]))' <files the task changed>
  ```

  Expected: every entry CAUGHT, none STALE, none ERROR. Before that, after any edit to a file that entries target, the stale check:

  ```sh
  PYTHONPATH=scripts .venv/bin/python -c 'import mutation_check as m
  stale = [n for n, ((f, _), old, _) in m.MUTATIONS.items() if (m.ROOT / f).read_text().count(old) != 1]
  print(stale or "every entry found once")'
  ```

  Each break leaves its module importable, and the test named with it is one that fails. The entries listed in each task give the break in words; the implementer writes the exact text.
- **Implementers and reviews.** Implementers one tier above the subagent-driven-development skill's guidance: transcription → Sonnet, integration → Opus, architecture → Fable; never Haiku. A fresh Opus reviewer reads each task's diff before its track moves on; a fresh Fable reviewer reads the whole branch once (Task 8). A reviewer's finding or an implementer's note is checked against its source before it is folded in.
- **Documents in this repository are public.** Neutral voice; "I" and "my call" only in the owner's own approved words; agents' work named neutrally, with model names; no pointer to files outside the tracked tree; plain words, no em dashes.
- **Baseline at d317a45** (run 2026-12-16): `PYTHONPATH=src .venv/bin/pytest -o addopts="" --collect-only -q` collects 2,195 tests; `scripts/mutation_check.py` holds 999 entries, all caught in CI 49761031047 on 55a4616 (the code is unchanged since); the four frozen timeline files equal the tag's.

**Main-session steps**, never an implementer's, each marked "(main session)":
- before Task 1, a read-only pre-flight scan of this plan against the design and the code (Opus), its findings checked against their sources and recorded under "Deviations";
- the joins of the tracks, each followed by the stale check and the full suite;
- the whole-branch review (Task 8) and the full mutation check, alone (Task 10);
- every push and the merge, on the owner's go, after `gh auth status` shows `doronreiffman`.

## Review Focus

The input classes and failure modes the design implies but its test table does not name, most likely first. Each has its test in the owning task.

1. **A warm Lambda start.** `/tmp/record` still holds last night's `out/record-v1/result.json` (another night's text, or a gate night's) and `model/`. If it stayed, the frozen code would judge tonight against a file the bucket does not hold.
   - Expected: the work folder is emptied before anything else; the frozen code meets only the stored result the version check read, or none.
   - Test: `test_a_warm_start_leaves_nothing_from_last_night` (Task 4).
2. **A failure's reason that carries the record's text.** `/fail` bodies go to healthchecks.io, outside AWS. A message built from `progress.json` or `result.json` would carry a count.
   - Expected: no exception message and no ping names any of the record's text or figures; the log holds the frozen code's own lines.
   - Tests: `test_no_record_error_names_the_text` (Task 3), `test_no_failure_reason_carries_the_records_text` (Task 4).
3. **A key beside the result.** A hand puts `record-v1/result.json.bak`; S3's version listing by prefix returns its versions too.
   - Expected: only versions and delete markers of exactly `record-v1/result.json` count.
   - Tests: `test_versions_reads_every_page_and_only_its_key` (Task 1), `test_a_key_beside_the_result_is_not_a_version_of_it` (Task 3).
4. **The topic's count as text.** `GetTopicAttributes` returns `SubscriptionsConfirmed` in a map of attributes; if it arrives as the text `"0"`, a truthiness test would pass it.
   - Expected: `"0"` and `0` fail the night, `"1"` and `1` pass, a missing or non-numeric value fails.
   - Test: `test_the_topics_count_is_read_from_its_text_or_number` (Task 4).
5. **The owner's Mac, whose zone is Asia/Jerusalem.** The proof script and every local run of the suite run there.
   - Expected: the note's key and `ran_at`, the lock's date and a dry run's key are the UTC instant.
   - Tests: `test_the_keys` under `israeli_machine` (Task 2), `test_the_night_reads_utc_on_an_israeli_machine` (Task 4).

## Order, and why

- **One build branch, `q33-record`,** cut from `main` at the plan's commit. Every task's commit lands on it, so the "Nothing live changes" diff against `main` compares the build with what is live; on `main` itself that diff would prove nothing. Each second track is a git worktree on a branch cut from `q33-record`, merged back at its join.
- **Two tracks first**, at most two builders at once, since a slowed machine could cut off a mutation run, which the check counts as caught.
  - Track A, on `q33-record`: Task 1.
  - Track B, in a git worktree: Task 2. It needs nothing from Task 1. It creates no `src/recorder/__init__.py` (Task 1 makes it; the package imports without one until the join).
  - A worktree has no `.venv/`: its builder runs the main checkout's venv by its absolute path, from the worktree's root.
  - The main session joins Track B before Task 3. The files both change: `scripts/mutation_check.py` (each adds its own constants and entries after the publish check's, Track B below Track A's) and none else. Then the stale check and the full suite.
- **Task 3** needs Task 1's bucket and Task 2's keys; **Task 4** puts the night together.
- **Then two tracks again:** Track C, on `q33-record`: Task 5 then Task 6 (the deploy script's tests read Task 5's `samconfig.toml`). Track D, in a git worktree cut after Task 4: Task 7 (the proof script, which reads Task 4's dry-run file). They share only `scripts/mutation_check.py` (Track D's entries below Track C's). The main session joins Track D before Task 8, then the stale check and the full suite.
- **Task 8** reviews the whole branch before the documents describe it; Task 10 measures the counts the documents carry.

| Task | What | Implementer | Track |
|---|---|---|---|
| 1 | The record bucket: versions, the current read, the locked put; coverage in CI | integration (Opus) | A |
| 2 | Keys, the night's note, the code's fingerprints, the emails | integration (Opus) | B |
| 3 | The stored result and the frozen call | integration (Opus) | joined |
| 4 | The night: `run()` and the handler | integration (Opus) | |
| 5 | The stack: template, `samconfig.toml`, layer; lint in CI | integration (Opus) | C |
| 6 | The deploy script, with the tag guard | integration (Opus) | C |
| 7 | The proof script | integration (Opus) | D |
| 8 | Whole-branch review | Fable reviewer (main session) | |
| 9 | Documents, at the merge | transcription (Sonnet) | |
| 10 | Final verification | main session | |
| – | Deploy and prove | the owner, at the terminal | |

**Coverage of the design.**
- **"What one night does", steps 1 to 11, the drill and the dry run:** Task 4, built from Tasks 1 to 3.
- **1, "Trigger":** Task 5.
- **2, "Reading the model":** the publisher's reader, called in Task 4; the archive facts, Task 2.
- **3, "Running the frozen code":** Task 3.
- **4, "Storage":** Task 1 (the locked put, the version listing), Task 2 (the keys, the note), Task 3 (the one-version check), Task 4 (the order: note, then result), Task 5 (the bucket).
- **5, "A later run that differs", and 6, "The gate":** Tasks 2 (words, markers) and 4 (when, once, a failed send).
- **7, "Stack and permissions":** Task 5. **8, "Sizing":** Task 5 (settings), Task 4 (what each night logs); the rules at checklist step 11.
- **9, "Alerts and the summary":** Task 4. **10, "Packaging":** Task 5 (layer, pins, `PYTHONTZPATH`), Task 6 (commit, tag guard), Task 3 (the current folder).
- **"The frozen record":** Global Constraints, Task 4's import guard, Task 6's tag guard.
- **"The re-test":** not built (design call 15). Nothing here closes it off: `WriteTheRecord` covers `record-v1/*`, which holds a later `record-v1/retest-<SIGN>/`, and the note carries a format number.
- **"Tests and mutation checks", row by row:** reading the model and the whole path, Tasks 3 and 4; the stored result and the frozen call, Task 3; the note, the first result, a raced write, a failed result put, a differing run, the gate's email, the subscription check, the summary, pings, drill, dry run, imports, Task 4 (with Task 2 for words and keys); template and packaging, Task 5; deploy script, Task 6; proof script, Task 7; CI's lint and coverage, Tasks 5 and 1.
- **"Deploy and prove", "The Mac's role":** the owner's checklist, Task 7, the documents.
- **"Changes to other documents":** Task 9 (what is true at the merge) and checklist step 10 (the rest, after the deploy).

## What this plan decided

The design leaves these to the plan ("Left to the plan").

- **Names.**
  - Code and stack: the package `src/recorder/` (`bucket.py`, `notes.py`, `frozen.py`, `handler.py`); the stack `flights-archive-record` in `record-stack/` (`template.yaml`, `samconfig.toml`, `layer/requirements.txt`); the scripts `scripts/deploy_record.sh` and `scripts/record_check.py`; the work folder `/tmp/record`, holding `model/` and `out/`.
  - Environment: `MODEL_BUCKET`, `RECORD_BUCKET`, `TOPIC_ARN`, `COMMIT`, `HEALTHCHECK_URL`, `PYTHONTZPATH` (empty).
  - Template: resources `RecordBucket`, `RecordTopic`, `DuckDBLayer`, `RecordFunction`, `RecordLogs` (log group `/flights-archive-record/record`); parameters `ModelBucketName`, `HealthcheckUrl`, `AlertEmail`, `Commit`, `ScheduleState`; outputs `RecordBucketName`, `RecordFunctionName`, `RecordTopicArn`, none exported.
  - Keys, as the design sketches them, the `record-v1` part read from `timeline.record.TAG`: `record-v1/nights/<YYYYMMDDTHHMMSSZ>.json`, `record-v1/result.json`, `state/told-gate.json`, `state/told-differs-<12 hex>.json`, `dry-run/<YYYYMMDDTHHMMSSZ>.json`.
  - Events: `{"drill": true}`, `{"dry_run": true}`, anything else a night.
- **The reader is imported from `publisher.source`, not moved.** Moving it would change the live publisher's package and its `SITE_CODE_SHA256`, on which its proof and its dated notes rest.
- **The record bucket's calls** are a subclass of `nightly.bucket.S3Bucket` that inherits `put_new` unchanged (`If-None-Match: *`, SHA-256 checksum) and adds `versions`, `read_current` and `put_locked`. The in-memory stand-in keeps each key's history of versions and delete markers, with each version's lock and metadata, and lets a test act as a hand would (a plain upload, a plain delete).
- **The lock** is `GOVERNANCE` for 3,650 days from the night's start time, the collector's mode and length; a test reads both from `template.yaml` and `collector.store`.
- **The night's note** is one JSON object: `format`, `mode`, `ran_at`, `exit_code`, `progress` (the text, as a string), `progress_sha256`, `model` (build id, model fingerprint, each table's SHA-256, the manifest's `receipts` and `raw` facts), `code` (commit, `recorder_sha256`, `frozen_sha256`, DuckDB, Python, `tzdata`), `stored_result` (key, SHA-256 and version id, or null). **A dry run's file is the same object** with `mode` `"dry_run"`, so the proof script reads one format.
- **The code's fingerprints:** `RECORDER_SHA256`, `publisher.site.code_fingerprint` over `src/recorder/`; `FROZEN_SHA256`, the SHA-256 of each of the four frozen timeline files, read as bytes from the `timeline` package's folder; and `model.stage.fingerprint()`.
- **The summary's fields** are in Task 4's interface. Against the design's sketch: `record_code_sha256` becomes `recorder_sha256` and `frozen_sha256`; `dry_run`, `tzdata` and `tzpath` are added, as in the publisher's.
- **The emails' exact words** are in Task 2's interface.
- **`SystemExit` from `main`** is caught in `frozen.call` and raised as a `RecordError`, so `run()`'s `except Exception` sends the `/fail` ping.
- **The proof script**, after `scripts/publish_check.py`: it reads the newest file under `dry-run/`, refuses unless this checkout's three fingerprints are the file's, fetches the build's three tables by its own manifest, places the stored result the file names (checked by its SHA-256), runs `timeline.record` through `frozen.call`, and compares the text byte for byte and the exit code. It prints SHA-256 values, never the text. The frozen code's own lines (stdout: the row's count; stderr on a difference: both texts) go to `record.log` in the work folder, as `scripts/nightly_check.py:173` sends them, since the proof's output goes into a public document.
- **The layer** is `record-stack/layer/requirements.txt` (`duckdb==1.5.6`, `tzdata==2026.5`). The pins are held equal in `tests/test_record_stack.py` (see "Design and code", 6).
- **A test ties the template's `record-v1/` resources to `timeline.record.TAG`** and to `recorder.notes.RESULT_KEY` (Task 5).
- **Mutation entries** are listed in each task, by target file. Expected addition: about 132 entries (63 on `src/recorder/`, 28 on `record-stack/`, 31 on the deploy script, 10 on the proof script), and an estimated 15 minutes more on the full local run, half of it the deploy script's 31 entries at about 15 s each (`tests/test_deploy_publish.py` took 15 s on 2026-12-16; the rest is an estimate, measured at Task 10).

## Design and code

Where the plan departs from or adds to the design, and what in it proved ambiguous. Each is for the owner to see.

1. **The import guard and the model's fingerprint.** "The frozen record" says the package "imports `timeline.record`, calls `main`, and reads `TAG`. It uses nothing else of any frozen module" (`docs/nightly-record.md:314`). Section 2 keeps the publisher's refusal of a model built by other model code (`:154`), and that needs `model.stage.fingerprint()`, a function of the frozen `src/model/`, as the publisher calls it (`src/publisher/handler.py:288`). The plan allows exactly that one more use: called unchanged, its output read, as the design's boundary allows ("Other code may call them unchanged and read what they write", `docs/nightly-record.md:75`). Confirmed by the owner at the pre-flight scan, 2026-12-16.
2. **A dry run and a topic with no confirmed subscription.** A dry run does "steps 1 to 6 of a night" (`:381`), which include reading the count (step 2) but not failing on it (step 10). So a dry run reports `subscriptions_confirmed` and never fails on zero.
3. **The summary's `gate` after a run that differs.** `:299` gives two values. The plan reads `gate_at` from the result text the night holds: the stored one copied in, or the one the frozen code wrote tonight. A later run that no longer reaches the gate still reports the stored gate's time; its `action` says `differs`.
4. **The proof after the gate.** `:382` compares the text and the exit code, and the exit code depends on a stored result. The dry run's file names it (SHA-256, version id); the proof reads `record-v1/result.json` under the owner's login, refuses unless its SHA-256 is the named one, and places it before its own run. The design does not say this; without it, a proof rerun after the gate would always differ.
5. **Logs.** The permissions row is "its own log group" (`:259`). SAM's default `AWSLambdaBasicExecutionRole` allows `logs:CreateLogGroup`, `CreateLogStream` and `PutLogEvents` on `*`, as for the two live functions; q23 kept that on the owner's word (`docs/nightly-site-plan.md`, Deviations 1, "Logs"). The plan does the same; the template test asserts the policy statements, not the managed role.
6. **The pin test.** "The test that holds the pins equal gains this layer" (`:306`). That test is in `tests/test_publish_stack.py`, which this plan leaves unchanged; `tests/test_record_stack.py` holds the record layer's pins equal to both other layers' and `requirements-dev.txt`'s. The equality is the same.
7. **The archive facts are required.** A manifest without `archive.receipts` or `archive.raw`, or without one of their four fields, fails the night before the frozen call: a note without them cannot be recounted (`:204`). Every manifest the model function writes carries them (`src/nightly/output.py`, `manifest`). Only those four fields are copied, not the archive bucket's name.
8. **The extension check runs once**, before the read (step 2, `:127`), not before and after as in the other two functions.
9. **The reader's words.** The publisher's reader is reused unchanged, so a missing pointer's reason ends "no model to publish" and a refused fingerprint's names `docs/nightly-site.md`. The `/fail` reason carries them as they are.
10. **No note on a failed frozen call.** A call that fails (an exit other than 0 or 1, no `progress.json`, a `result.json` that is not tonight's `progress.json`) fails at step 6, before the note (step 7). The design's "nothing stored as a result" (`:177`) holds, and nothing else is stored either.
11. **The gate email reads two things from the stored file**: `gate_at`, and each sign's `lift.passes`. That is reading the frozen code's output, not computing; a stored file without them fails the night after the files are stored, and the next night tries again.
12. **"Changes to other documents" waits for the deploy** (`:421`), and its sentences in the owner's voice are "proposed here for my approval". The approval of 2026-12-16 names the designer's calls, not these sentences, so checklist step 10 asks the owner for them before they go in.
13. **Not confirmed here:**
    - settled at the pre-flight scan: botocore's model gives `GetTopicAttributes`'s `Attributes` as a map of text to text, so `SubscriptionsConfirmed` arrives as digits (`"1"`); `confirmed()` takes a whole number or its digits, and the dry run's summary shows the value;
    - the account's unreserved concurrency for a third reservation of one (the design's "Unverified"); checklist step 2;
    - room on healthchecks.io's free plan for one more check; checklist step 2.

---

### Task 1: The record bucket: versions, the current read, the locked put; coverage in CI

Implementer: integration (Opus). Design: section 4 ("What stops a second write", "The lock", "What the lock does not do", "So the function checks"); section 7 (`s3:PutObjectRetention`, the version listing, the read).

**Files:**
- Create: `src/recorder/__init__.py` (a one-line docstring naming `docs/nightly-record.md`), `src/recorder/bucket.py`, `tests/test_recorder_bucket.py`
- Modify: `.github/workflows/ci.yml` (`--cov=recorder` after `--cov=publisher`)
- Modify: `scripts/mutation_check.py`: `RECORDER_BUCKET = ("src/recorder/bucket.py", ["tests/test_recorder_bucket.py"])`, and the entries.

**Interfaces:**
- Consumes: `nightly.bucket.S3Bucket`, `ConditionFailed`, `CONDITION_CODES`, `MISSING_CODES`, `Item`.
- Produces, in `src/recorder/bucket.py`:
  - `LOCK_MODE = "GOVERNANCE"`, `LOCK_DAYS = 3650`.
  - `class Versions(NamedTuple)`: `versions: tuple[str, ...]`, `delete_markers: tuple[str, ...]`: the version ids at exactly one key.
  - `class RecordBucket(Protocol)`:
    - `name: str`;
    - `versions(key: str) -> Versions`;
    - `read_current(key: str) -> tuple[bytes, str] | None`: the current object's body and version id; `None` when there is none or it is a delete marker;
    - `put_new(key: str, body: bytes) -> None`: write-once, unlocked; `ConditionFailed` when refused;
    - `put_locked(key: str, body: bytes, retain_until: datetime, metadata: dict[str, str] | None = None) -> str`: write-once and locked; returns the new version id.
  - `retain_until(now: datetime) -> datetime`: `now + timedelta(days=LOCK_DAYS)`; `ValueError` unless `now` is timezone-aware UTC.
  - `class S3RecordBucket(S3Bucket)`:
    - `put_new` is `S3Bucket`'s, inherited and not overridden;
    - `versions`: `list_object_versions(Bucket=, Prefix=key)`, then `KeyMarker=`/`VersionIdMarker=` from `NextKeyMarker`/`NextVersionIdMarker` while `IsTruncated`; keeps the `Versions` and `DeleteMarkers` entries whose `Key` equals `key` exactly;
    - `read_current`: `get_object(Bucket=, Key=, ChecksumMode="ENABLED")` gives `(Body.read(), VersionId)`; a `ClientError` coded in `MISSING_CODES` gives `None`;
    - `put_locked`: `put_object(Bucket=, Key=, Body=, ContentType="application/json", IfNoneMatch="*", ObjectLockMode=LOCK_MODE, ObjectLockRetainUntilDate=retain_until, ChecksumAlgorithm="SHA256")`, with `Metadata=metadata` only when given; returns the reply's `VersionId`; a `ClientError` coded in `CONDITION_CODES` becomes `ConditionFailed`, any other is raised as it is.
  - `class Version(NamedTuple)`: `version_id: str`, `body: bytes | None` (`None`: a delete marker), `lock: tuple[str, datetime] | None`, `metadata: dict[str, str]`.
  - `class MemoryRecordBucket(name: str = "flights-archive-record-recordbucket-test")`:
    - `history: dict[str, list[Version]]`, oldest first, ids `"v1"`, `"v2"`, … from one counter;
    - `ops`, `fail`, `hooks` as `nightly.bucket.MemoryBucket`'s (each call appends `(operation, key)`, runs and removes its hook, raises and removes its first failure);
    - `put_new` and `put_locked` raise `ConditionFailed` when the key's newest entry is an object, and write when there is none or it is a delete marker (the design's quote of AWS, section 4); `put_locked` records `(LOCK_MODE, retain_until)` and the metadata;
    - `read_current` and `versions` as the protocol says;
    - `hand_put(key, body)` and `hand_delete(key)`: a person's plain upload (a new version on top, no condition, no lock) and plain delete (a delete marker on top); neither is in `ops`;
    - `list(prefix) -> list[Item]` and `read(key) -> tuple[bytes, str] | None` over the current objects, as `nightly.bucket.Bucket` reads them, for the proof script's tests.

- [ ] **Step 1: Write the failing tests** (`tests/test_recorder_bucket.py`, a stubbed client as in `tests/test_nightly_bucket.py`, with `assert_no_pending_responses()`):
  - `test_versions_reads_every_page_and_only_its_key` (Review Focus 3): two pages; the reply also holds a version and a delete marker of `record-v1/result.json.bak`; the result is `Versions(("v3", "v1"), ("v2",))` for the key's own entries; the second call's params carry the first page's markers.
  - `test_versions_of_a_key_never_written_is_empty`: a reply with neither list gives `Versions((), ())`.
  - `test_read_current_gives_the_body_and_its_version_id`, and `None` for a `NoSuchKey` reply.
  - `test_put_locked_sends_the_condition_the_lock_and_the_checksum`: the params exactly, with and without metadata; the return is the reply's `VersionId`.
  - `test_a_refused_locked_put_is_condition_failed`, parametrized over `PreconditionFailed` (412) and `ConditionalRequestConflict` (409); an `AccessDenied` is raised as it is.
  - `test_put_new_is_the_model_functions`: `S3RecordBucket.put_new is S3Bucket.put_new`.
  - `test_retain_until_is_3650_days_on`: `retain_until(datetime(2026, 12, 17, 2, 20, 31, tzinfo=timezone.utc)) == datetime(2036, 12, 14, 2, 20, 31, tzinfo=timezone.utc)`; a naive time and a `+02:00` time raise `ValueError`.
  - `test_the_lock_is_the_archives`: `LOCK_DAYS` equals the `RetentionDays` default of `template.yaml` (read with `cfnlint.decode.decode`); `LOCK_MODE == S3Store(None, "b", 1).lock_mode`.
  - `test_the_memory_bucket_answers_as_a_versioned_locked_bucket`:
    - a locked put, then `put_new` on the same key: `ConditionFailed`, one version;
    - `hand_put`: two versions, `read_current` the newer;
    - `hand_delete`: a delete marker, `read_current` is `None`, and `put_new` then succeeds;
    - the lock and metadata recorded; `ops` in order; a `fail` raised once; a hook run once, before its call;
    - `list` and `read` see only current objects.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement**, and add `--cov=recorder` to CI.
- [ ] **Step 4: Run; pass.** Then the full suite with `--cov=recorder`.
- [ ] **Step 5: Mutation entries** (`RECORDER_BUCKET`):
  - "recorder: versions of another key counted" (the exact-key filter dropped), "recorder: version listing stops after the first page" and "recorder: delete markers not listed" → `test_versions_reads_every_page_and_only_its_key`;
  - "recorder: locked put without its condition" (`IfNoneMatch` dropped) and "recorder: locked put without its lock" (`ObjectLockMode` dropped) → `test_put_locked_sends_the_condition_the_lock_and_the_checksum`;
  - "recorder: a lock of 365 days" → `test_the_lock_is_the_archives`;
  - "recorder: memory put over a current version", "recorder: memory put refused over a delete marker" and "recorder: memory read through a delete marker" → `test_the_memory_bucket_answers_as_a_versioned_locked_bucket`.

  Run the stale check, then the entries of `src/recorder/bucket.py`.
- [ ] **Step 6: Commit.** Message: `q33: the record bucket's calls: versions at exactly one key, the current object with its version id, a write-once locked put on nightly's S3Bucket; an in-memory bucket with versions, delete markers and locks`.
- [ ] **Step 7: Review (Opus).**

### Task 2: Keys, the night's note, the code's fingerprints, the emails

Implementer: integration (Opus). Design: section 4 (the keys, "The night's note", the archive facts); section 5 (the marker, "What the email asks"); section 6 ("How", "Once"); section 9 (the drill's email).

**Files:**
- Create: `src/recorder/notes.py`, `tests/test_recorder_notes.py`, `tests/recorder_helpers.py`
- Modify: `scripts/mutation_check.py`: `RECORDER_NOTES = ("src/recorder/notes.py", ["tests/test_recorder_notes.py"])`.

**Interfaces:**
- Consumes: `timeline.record.TAG`; `publisher.notes.utc_z`, `KEY_TIME`; `publisher.site.code_fingerprint`; `publisher.source.TABLES`, `ModelError`.
- Produces, in `src/recorder/notes.py` (its docstring names the design and says the module reads the frozen code's files, never its functions):
  - **Keys:** `FORMAT = 1`; `NIGHTS = f"{TAG}/nights/"`; `RESULT_KEY = f"{TAG}/result.json"`; `GATE_MARKER = "state/told-gate.json"`;
    - `note_key(ran_at: datetime) -> str`: `NIGHTS + f"{ran_at:%Y%m%dT%H%M%SZ}.json"`, after `utc_z`'s check;
    - `differs_marker(progress: bytes) -> str`: `f"state/told-differs-{sha256(progress).hexdigest()[:12]}.json"`.
  - **The code:** `FROZEN_FILES = ("load.py", "counting.py", "rates.py", "record.py")`; `FROZEN_SHA256: dict[str, str]`, keyed `"src/timeline/<name>"`; `RECORDER_SHA256 = code_fingerprint([Path(__file__).parent])`;
    - `tzdata_version() -> str | None`: `importlib.metadata.version("tzdata")`, `None` on `PackageNotFoundError`;
    - `code_facts(commit: str) -> dict`: exactly `commit`, `recorder_sha256`, `frozen_sha256`, `duckdb`, `python` (`platform.python_version()`), `tzdata`.
  - **The model:** `ARCHIVE_FIELDS = ("objects", "bytes", "newest_key", "listing_sha256")`;
    - `model_facts(manifest: dict) -> dict`: exactly `build_id`, `model_fingerprint` (`manifest["code"]["model_fingerprint"]`), `tables` (`{t: manifest["tables"][t]["sha256"] for t in TABLES}`), `archive` (`{"receipts": {...}, "raw": {...}}`, the four fields each); `ModelError` naming the first missing field.
  - **The note:** `NOTE_FIELDS = ("format", "mode", "ran_at", "exit_code", "progress", "progress_sha256", "model", "code", "stored_result")`;
    - `note_body(mode: str, ran_at: datetime, exit_code: int, progress: bytes, model: dict, code: dict, stored: tuple[str, str] | None) -> bytes`: JSON, keys sorted, indent 2; `progress` decoded as strict UTF-8 (a `ValueError` that names the byte position, never the content); `stored_result` is `{"key": RESULT_KEY, "sha256": …, "version_id": …}` from `stored = (sha256, version_id)`, or `null`; `ValueError` for a `mode` other than `"night"` or `"dry_run"`.
    - `marker_body(told_at: datetime, note: str) -> bytes`: exactly `format`, `told_at`, `note`.
  - **The result text, read:** `gate_of(result: bytes | None) -> str`: `"not reached"` for `None` or a `null` `gate_at`, else `gate_at` as written.
  - **The emails**, each `-> tuple[str, str]` (subject, body); paragraphs joined by a blank line:
    - `gate_email(result: bytes, bucket: str, version_id: str, note: str, build_id: str)`: `ValueError` when `gate_at` is not a string or a sign of `S1` to `S4` lacks a boolean `lift.passes`. Subject `"Will It Fly?: the record's gate is reached"`. Body:

      ```
      The nightly record has reached the gate of the sign test. The gate: {gate_at}.

      S1: passed. S2: did not pass. S3: did not pass. S4: passed.      (one sentence per sign, in order)

      The first result is stored once, locked, and is never replaced: {RESULT_KEY}, version {version_id}, in the bucket {bucket}. To read it:
      aws s3api get-object --bucket {bucket} --key {RESULT_KEY} --version-id {version_id} --profile flights-sam --region il-central-1 result.json

      What waits for you: the result goes on "How this works", either way. {one of the two lines below}

      Sent by the night whose note is {note}, model build {build_id}; the result's own metadata names the night that stored it. docs/nightly-record.md, "The gate, and how the owner hears".
      ```

      With a sign that passed: `A sign that passed opens two follow-ons: its split on the site, then the re-test's start (docs/nightly-record.md, "The re-test: left to a named follow-on").` With none: `No sign passed, so there is no split to show and no re-test to start.`
    - `differs_email(progress: bytes, version_id: str, note: str, build_id: str, commit: str)`: subject `"Will It Fly?: a later run of the record differs from the stored result"`. Body:

      ```
      Tonight's run of the frozen sign test differs from the first stored result. The stored result stands and is not replaced: {RESULT_KEY}, version {version_id}.

      Tonight's text is the "progress" field of tonight's note, {note}. The stored result is the object above.

      What waits for you: find the cause, which is one of two kinds: the stated limits of reading the full model, or a housekeeping change (docs/flight-lookup.md, "When a later run differs"). Then write the cause beside the result where it is published.

      This email comes once for each differing text; this one's SHA-256 begins {first 12 hex}. Model build {build_id}, commit {commit}. docs/nightly-record.md, "A later run that differs".
      ```
    - `drill_email(now: datetime)`: subject `"Will It Fly?: test email from the nightly record"`, body `f"A drill of the nightly record, {utc_z(now)}. This email only proves that the address still gets the function's emails: nothing waits for you. docs/nightly-record.md, \"Alerts and the summary\"."`.
- Produces, in `tests/recorder_helpers.py`:
  - `NOW = datetime(2026, 12, 17, 2, 20, 31, tzinfo=timezone.utc)`; `GATE_AT = "2027-01-16T22:00:00Z"`;
  - `ARCHIVE`: made-up `receipts` and `raw` facts, the four fields each;
  - `manifest(build_id: str, tables: dict[str, bytes]) -> bytes`: `publisher_helpers.manifest(...)` with `"archive": {"bucket": "flights-archive-archivebucket-test", **ARCHIVE}` added, as the model function writes it;
  - `result_text(gate_at: str | None, passes: dict[str, bool], row_cancelled: int = 217, days: float = 61.5) -> bytes`: a made-up text in the frozen code's form (keys sorted, indent 2, a final newline), each sign with made-up `lift` and `scores` fields; for at least one sign `lift.clears_floor` is the opposite of its `passes`, so reading the wrong field shows.

- [ ] **Step 1: Write the failing tests** (`tests/test_recorder_notes.py`):
  - `test_the_keys` (Review Focus 5), plain and under `israeli_machine` (`tests/test_timeline_words.py`): `RESULT_KEY == "record-v1/result.json"`; `note_key(NOW) == "record-v1/nights/20261217T022031Z.json"`; a naive time raises `ValueError`; `differs_marker(b"abc") == "state/told-differs-ba7816bf8f01.json"`.
  - `test_the_keys_follow_the_tag`: `NIGHTS` and `RESULT_KEY` start with `f"{timeline.record.TAG}/"`.
  - `test_the_note_holds_the_text_byte_for_byte_and_exactly_its_fields`: the keys are `NOTE_FIELDS`; `doc["progress"].encode("utf-8") == progress` for an ASCII text and for one with a non-ASCII character; `progress_sha256` is the bytes'; `ran_at == "2026-12-17T02:20:31Z"`; `stored_result` null, and with a pair; bytes that are not UTF-8 raise `ValueError` whose message holds none of them; `mode="publish"` raises.
  - `test_the_model_facts_are_the_manifests`: exactly the four keys; the three tables only; the archive's four fields each; no `"bucket"` anywhere in the result.
  - `test_a_manifest_without_archive_facts_is_refused`, parametrized over no `archive`, no `raw`, and `newest_key` missing from `receipts`: `ModelError` naming it.
  - `test_the_code_facts`: the keys; `frozen_sha256` has exactly the four `src/timeline/` paths, each the file's SHA-256; `recorder_sha256 == code_fingerprint([ROOT / "src/recorder"])`; `tzdata` is `None` when `importlib.metadata.version` raises `PackageNotFoundError`.
  - `test_gate_of`: `None`, a text with `gate_at` null, and `result_text(GATE_AT, …)`.
  - `test_the_gate_email_says_each_sign_and_where_the_result_is`: with S1 and S4 passed, the body holds `"S1: passed. S2: did not pass. S3: did not pass. S4: passed."`, `"record-v1/result.json, version v7"`, the `aws s3api get-object` line and "the re-test's start"; with none passed, `"No sign passed"` and not "re-test".
  - `test_the_gate_email_refuses_a_result_without_its_gate_or_signs`.
  - `test_the_differs_email_says_what_waits`: the key, the version id, the note's key, "find the cause" and the 12 hex.
  - `test_the_emails_carry_no_count`: for `result_text(GATE_AT, …, row_cancelled=217, days=61.5)`, neither email's subject or body holds `row_cancelled`, `lift`, `61.5` or a `217` with no letter or digit on either side.
  - `test_the_drill_email_asks_nothing`; `test_the_marker_body`.
  - `test_the_subjects_fit_sns`: each of the three subjects is under 100 characters and holds no line break or control character (SNS's limit for `Publish`'s `Subject`, read from botocore's model at the pre-flight scan).
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`RECORDER_NOTES`):
  - "recorder: note key without seconds" and "recorder: differs marker on the whole hash" → `test_the_keys`;
  - "recorder: progress written as parsed JSON" (`json.loads` of the bytes in place of the decoded text) and "recorder: progress hash of nothing" → `test_the_note_holds_the_text_byte_for_byte_and_exactly_its_fields`;
  - "recorder: archive facts optional" → `test_a_manifest_without_archive_facts_is_refused`;
  - "recorder: archive bucket copied in" (the manifest's `archive` copied whole) → `test_the_model_facts_are_the_manifests`;
  - "recorder: a frozen file left out" (`rates.py` dropped from `FROZEN_FILES`) → `test_the_code_facts`;
  - "recorder: a null gate read as reached" → `test_gate_of`;
  - "recorder: a sign's pass misread" (`passes` → `clears_floor`) and "recorder: the re-test named when no sign passed" → `test_the_gate_email_says_each_sign_and_where_the_result_is`;
  - "recorder: the gate email gives the count" (a sentence with `row_cancelled` added) → `test_the_emails_carry_no_count`.

  Run the stale check, then the entries of `src/recorder/notes.py`.
- [ ] **Step 6: Commit.** Message: `q33: the record's keys from the tag, the night's note with the text byte for byte and what it was computed from, the code's fingerprints, and the gate, differs and drill emails, none with a count`.
- [ ] **Step 7: Review (Opus).** The reviewer checks each email word for word against this task and the design's sections 5 and 6, and that no function here reads anything of `timeline.record` but `TAG`.

### Task 3: The stored result and the frozen call

Implementer: integration (Opus). Design: section 3 ("Copy, then run", "What the function reads afterwards"); section 4 ("So the function checks"); "The frozen record"; "Left to the plan", `SystemExit`.

**Files:**
- Create: `src/recorder/frozen.py`, `tests/test_recorder_frozen.py`
- Modify: `tests/recorder_helpers.py` (`fake_record`, `model_dir` below); `scripts/mutation_check.py`: `RECORDER_FROZEN = ("src/recorder/frozen.py", ["tests/test_recorder_frozen.py"])`.

**Interfaces:**
- Consumes: Task 1's `RecordBucket`, `MemoryRecordBucket`; Task 2's `RESULT_KEY`; `timeline.record.TAG` and, in tests, `timeline.record.main`; `publisher_helpers.small_model`.
- Produces, in `src/recorder/frozen.py`:
  - `PROGRESS = "progress.json"`, `RESULT = "result.json"`.
  - `class StoredResultError(Exception)`, `class RecordError(Exception)`. Neither message ever holds bytes of `progress.json` or `result.json` (Review Focus 2).
  - `@dataclass(frozen=True) class Stored`: `body: bytes`, `version_id: str`; `sha256` (hex) as a property.
  - `read_stored(records: RecordBucket) -> Stored | None`:
    - `records.versions(RESULT_KEY)`; neither list: `None`, and no read;
    - exactly one version and no delete marker: `records.read_current(RESULT_KEY)`; `StoredResultError` when it is `None` or its version id is not the listed one;
    - anything else: `StoredResultError` naming the counts found ("2 versions and 1 delete marker"), with no read.
  - `@dataclass(frozen=True) class Ran`: `exit_code: int`, `progress: bytes`, `result: bytes | None` (the `result.json` in the folder afterwards), `wrote_result: bool` (one is there that was not copied in).
  - `call(record_main: Callable[[list[str]], int], model_dir: Path, out_dir: Path, work: Path, stored: bytes | None) -> Ran`, in order:
    1. `model_dir`, `out_dir` and `work` made absolute (`Path.resolve()`), so a relative folder still names the same place once `work` is the current folder; then `stored`, when given, written to `out_dir / TAG / RESULT`, its folders made;
    2. with `work` as the current folder, the old one restored in a `finally` (the work folder's parent when the old one no longer exists, as `publisher.handler._current_folder`): `record_main(["--model", str(model_dir), "--out", str(out_dir)])`; a `SystemExit` becomes `RecordError(f"timeline.record ended with SystemExit({code!r})")`;
    3. `RecordError` unless the return is an `int`, not a `bool`, and is 0 or 1;
    4. `progress.json` read; `RecordError` when missing, or when it is not UTF-8 JSON (the message names the exception's type only);
    5. when nothing was copied in and a `result.json` is there: `wrote_result=True`, and `RecordError` unless its bytes are the progress bytes.
- Produces, in `tests/recorder_helpers.py`:
  - `fake_record(progress: bytes, code: int = 0, result: bytes | None = None, calls: list | None = None) -> Callable[[list[str]], int]`: records `(argv, Path.cwd(), the bytes of a result.json already there or None)`, writes `<--out>/<TAG>/progress.json`, writes `result.json` with `result` when given and none is there, returns `code`;
  - `model_dir` fixture (module scope): `publisher_helpers.small_model` built under `tmp_path_factory`.

- [ ] **Step 1: Write the failing tests** (`tests/test_recorder_frozen.py`):
  - `test_no_version_means_no_result`: `None`; `ops == [("versions", RESULT_KEY)]`.
  - `test_one_version_is_read_and_its_id_checked`: `Stored(body, "v1")`; `ops` are the listing, then the read.
  - `test_more_than_one_version_or_a_delete_marker_stops`, parametrized over a `hand_put` over a stored result, a `hand_delete` of it, and a `hand_delete` of a key never written: `StoredResultError` naming the counts; no `read_current` in `ops`.
  - `test_a_current_object_not_the_listed_version_stops`, parametrized over a hook on the read that does `hand_put` (another version id) and one that does `hand_delete` (no current object).
  - `test_a_key_beside_the_result_is_not_a_version_of_it` (Review Focus 3): `record-v1/result.json.bak` written by hand beside one stored result: `read_stored` returns the stored one.
  - `test_the_call_passes_exactly_model_and_out`: `argv == ["--model", str(model), "--out", str(out)]`.
  - `test_relative_folders_name_the_same_place`: with `tmp_path` as the current folder, `call` given `Path("work/model")`, `Path("work/out")` and `Path("work")` and a stored result: the fake saw the absolute model and out folders and the stored bytes under `tmp_path / "work/out/record-v1/result.json"`.
  - `test_the_call_runs_in_the_work_folder_and_restores_the_current_folder`: the recorded cwd is `work`; `Path.cwd()` after equals before, after a return and after a raise.
  - `test_the_stored_result_is_placed_where_the_frozen_code_reads_it`: the fake saw `out/record-v1/result.json` holding the stored bytes before its own run; `wrote_result` is false; `result` is the stored bytes.
  - `test_exit_0_and_1_are_answers_and_any_other_fails`, parametrized: 0 and 1 give `Ran`; 2, 3, `None` and `True` raise `RecordError`.
  - `test_a_system_exit_from_the_frozen_code_is_a_record_error`: a fake that raises `SystemExit(2)`; the cwd is restored.
  - `test_a_missing_or_unreadable_progress_fails`, parametrized over no file, `b"not json"` and `b"\xff"`.
  - `test_a_result_written_tonight_must_be_tonights_progress`: a different `result.json` raises; the same bytes give `wrote_result=True`.
  - `test_no_record_error_names_the_text` (Review Focus 2): for `progress=b'{"row_cancelled": 217,'` and for a result that differs from a progress holding `"row_cancelled": 217`, the message holds neither `row_cancelled` nor `217`.
  - `test_the_real_frozen_code_through_the_call` (the design's "whole path", its frozen half), on `model_dir`, with `timeline.record.main` unpatched:
    - a direct `main(["--model", …, "--out", <tmp>/direct])` returns 0 and writes no `result.json`; its `progress.json` bytes are `direct`;
    - `call(main, …, stored=None)`: exit 0, `progress == direct`, `result is None`;
    - `call(main, …, stored=direct)`: exit 0, `result == direct`;
    - `call(main, …, stored=direct + b" ")`: exit 1, `progress == direct`, and the folder's `result.json` is still `direct + b" "`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`RECORDER_FROZEN`):
  - "recorder: version check removed" (any listing read as one version) and "recorder: delete markers ignored" → `test_more_than_one_version_or_a_delete_marker_stops`;
  - "recorder: version id not compared" and "recorder: a missing current object read as no result" → `test_a_current_object_not_the_listed_version_stops`;
  - "recorder: stored result placed at the wrong path" (`RESULT` → `"stored.json"`) → `test_the_stored_result_is_placed_where_the_frozen_code_reads_it`;
  - "recorder: an extra argument" (`"--retest", "S1"` appended) → `test_the_call_passes_exactly_model_and_out`;
  - "recorder: folders not made absolute" → `test_relative_folders_name_the_same_place`;
  - "recorder: work folder not the current folder" and "recorder: current folder not restored" → `test_the_call_runs_in_the_work_folder_and_restores_the_current_folder`;
  - "recorder: exit code ignored" and "recorder: exit 1 a failure" → `test_exit_0_and_1_are_answers_and_any_other_fails`;
  - "recorder: SystemExit not caught" → `test_a_system_exit_from_the_frozen_code_is_a_record_error`;
  - "recorder: progress not read as JSON" → `test_a_missing_or_unreadable_progress_fails`;
  - "recorder: tonight's result not compared with its progress" → `test_a_result_written_tonight_must_be_tonights_progress`;
  - "recorder: text read from result.json" → `test_the_real_frozen_code_through_the_call`.

  Run the stale check, then the entries of `src/recorder/frozen.py`.
- [ ] **Step 6: Commit.** Message: `q33: the stored result read only when it has exactly one version and no delete marker and the object read is that version; copied where the frozen code looks, then timeline.record.main called unchanged in the work folder, its exit code and files read back`.
- [ ] **Step 7: Review (Opus).** The reviewer confirms that `frozen.py` uses nothing of `timeline.record` but `TAG` and decides nothing about the test: "differs" is the exit code, the gate is the file.

### Task 4: The night: `run()` and the handler

Implementer: integration (Opus). Design: "What one night does", steps 1 to 11; sections 2, 5, 6 and 9; "Deploy and prove", step 5 (the dry run); "The frozen record".

**Files:**
- Create: `src/recorder/handler.py`, `tests/test_recorder_handler.py`
- Modify: `tests/recorder_helpers.py` (below); `scripts/mutation_check.py`: `RECORDER_HANDLER = ("src/recorder/handler.py", ["tests/test_recorder_handler.py"])`.

**Interfaces:**
- Consumes: Tasks 1 to 3; `publisher.source.read_pointer`, `check_code`, `fetch_tables`; `publisher.notes.dry_run_key`; `model.stage.fingerprint`; `nightly.handler.Runtime`, `ping`, `installed_extensions`, `ExtensionError`; `nightly.measure.Sampler`, `peak_memory_mb`; `nightly.bucket.Bucket`, `S3Bucket`.
- Produces, in `src/recorder/handler.py`:
  - `WORK_DIR = Path("/tmp/record")`.
  - `@dataclass(frozen=True) class Config`: `model_bucket`, `record_bucket`, `topic_arn`, `commit`, `healthcheck_url: str = ""`, `work_dir: Path = WORK_DIR`; `from_env(env) -> Config` raises `ValueError` naming each of `MODEL_BUCKET`, `RECORD_BUCKET`, `TOPIC_ARN`, `COMMIT` missing or blank, when the two buckets are one, and when `COMMIT` is not 40 lower-case hexadecimal characters; `HEALTHCHECK_URL` optional, its trailing `/` removed.
  - `class DrillError(Exception)`; `class NotTold(Exception)`: the files are stored and something that waits for the owner was not sent.
  - `parse_event(event) -> str`: `"drill"` for `{"drill": True}`, `"dry_run"` for `{"dry_run": True}` (exact `True`, the drill first), `"night"` for anything else.
  - `confirmed(attributes: dict) -> int` (Review Focus 4): `attributes["SubscriptionsConfirmed"]` as an `int` (not a `bool`) or a string of ASCII digits; `ValueError` for anything else or a missing key.
  - `run(cfg: Config, models: Bucket, records: RecordBucket, runtime: Runtime, clock: Callable[[], datetime], pinger: Callable[[str, str], None], mailer: Callable[[str, str], None], subscriptions: Callable[[], int], mode: str = "night", record: Callable[[list[str]], int] = timeline.record.main, extensions: Callable[[], list[str]] = installed_extensions) -> dict`, in this order:
    1. `pinger(<url>/start, "")`.
    2. In `"drill"` mode: `mailer(*notes.drill_email(clock()))`; then `DrillError("alert drill of the nightly record: nothing was read or written; test email sent")`, or with `"test email not sent: <Type>: <message>"` in its place.
    3. `cfg.work_dir` removed if present and made again, empty.
    4. `extensions()` not empty: `ExtensionError` naming them.
    5. `now = clock()`, timezone-aware UTC or `ValueError`. `count = subscriptions()`.
    6. (`read`) `manifest = source.read_pointer(models)`; `source.check_code(manifest, fingerprint())`; `model = notes.model_facts(manifest)`; `source.fetch_tables(models, manifest, work / "model")`; `stored = frozen.read_stored(records)`.
    7. (`record`) In a `Sampler(lambda: shutil.disk_usage(work).used)`: `ran = frozen.call(record, work / "model", work / "out", work, stored.body if stored else None)`.
    8. In `"dry_run"` mode: `records.put_new(dry_run_key(now), notes.note_body("dry_run", now, …))`; the summary; return. No note, no result, no marker, no email, and no failure on `count == 0`.
    9. (`store`) `until = retain_until(now)`; `note = notes.note_key(now)`; `records.put_locked(note, notes.note_body("night", now, …), until)`.
    10. When `stored is None` and `ran.wrote_result`: `version = records.put_locked(RESULT_KEY, ran.result, until, {"note": note, "model-build-id": build_id, "commit": cfg.commit})`, and `stored` becomes that.
    11. (`store`) Due: the gate email when `stored` is set and `records.read_current(GATE_MARKER)` is `None`; the differs email when `ran.exit_code == 1` and `records.read_current(notes.differs_marker(ran.progress))` is `None`; gate first. Each email's words are written before any is sent. When `count == 0`, none is sent. Otherwise each is sent with `mailer`; only when it returns, `records.put_new(<its marker>, notes.marker_body(now, note))`; a failed send is logged (`"record email failed: %s"`) and recorded, and the next is tried.
    12. The summary. When `count == 0` or a send failed: the summary line logged, then `NotTold` naming each reason ("the topic has no confirmed subscription: nothing was sent; the night's files are stored", "the gate's email was not sent: <Type>: <message>"). Otherwise returned.

    Any `Exception` after step 1 is logged (`"nightly record failed: %s: %s"`), sent with `pinger(<url>/fail, f"{type(err).__name__}: {err}")` and raised.

    The summary is exactly:

    ```python
    {"action": "recorded" | "differs" | "dry_run",
     "model_build_id": str, "exit_code": 0 | 1, "gate": "not reached" | <gate_at>,  # notes.gate_of(ran.result)
     "note": key or "", "dry_run": key or "", "result": "none" | "stored tonight" | "stored",
     "email": "none" | "sent: gate" | "sent: differs" | "sent: gate, differs"
              | "not sent: no confirmed subscription" | "failed: gate: <Type>: <message>" (parts joined by "; "),
     "subscriptions_confirmed": int,
     "seconds": {"read", "record", "store" (not on a dry run), "total"}, "seconds_left": float,
     "memory_mb": {"peak": float, "size": runtime.memory_mb}, "tmp_mb": {"peak": float, "size": float},
     "model_fingerprint": str, "recorder_sha256": str, "frozen_sha256": {path: sha256},
     "commit": cfg.commit, "duckdb": str, "python": str, "tzdata": str | None, "tzpath": list}
    ```

    Seconds and megabytes are rounded to 0.1.
  - `handler(event, context)` (`# pragma: no cover`): `Config.from_env(dict(os.environ))`; `boto3.client("s3")` and `boto3.client("sns")`, no other; `S3Bucket` for the model, `S3RecordBucket` for the record; `mailer` is `sns.publish(TopicArn=, Subject=, Message=)`; `subscriptions` is `confirmed(sns.get_topic_attributes(TopicArn=)["Attributes"])`; the `Runtime` as `nightly.handler.handler` builds it; `run(..., clock=lambda: datetime.now(timezone.utc), pinger=ping, mode=parse_event(event))`.
- Produces, in `tests/recorder_helpers.py`: `RUNTIME`, `COMMIT`, `ADDRESS`, `MODEL_BUCKET`, `BUILD` (from `publisher_helpers`); `TOPIC_ARN = "arn:aws:sns:il-central-1:123456789012:flights-archive-record-topic"`; `config(tmp_path) -> Config`; `model_bucket(model_dir: Path, build_id: str = BUILD) -> MemoryBucket`, as `publisher_helpers.model_bucket` with Task 2's `manifest`.

- [ ] **Step 1: Write the failing tests** (`tests/test_recorder_handler.py`; `work_dir` under `tmp_path`; pings and emails collected in lists; `subscriptions=lambda: 1` and `extensions=lambda: []` unless the test is about them):
  - `test_config_refuses_missing_shared_or_malformed_settings`; `test_parse_event`, parametrized (`{"drill": True}`, `{"dry_run": True}`, both, `{"drill": "true"}`, `{}`, `None`, a scheduler event).
  - `test_the_topics_count_is_read_from_its_text_or_number` (Review Focus 4): `"1"` and `1` give 1; `"0"` and `0` give 0; `True`, `"one"`, `"-1"` and a missing key raise.
  - `test_a_night_runs_the_real_frozen_code_and_keeps_its_text` (the design's "whole path"), on `model_dir` with the real `main`:
    - one note, at `record-v1/nights/20261217T022031Z.json`, locked `("GOVERNANCE", NOW + 3650 days)`;
    - its `progress` encodes to the bytes of a direct `main` run on the same three tables; its `model.build_id` is `BUILD`; its `stored_result` is null;
    - no result, no marker, no email; the summary's `action` is `recorded`, `gate` `not reached`, `result` `none`.
  - `test_a_later_night_compares_with_the_stored_result`: a stored result put as the function puts it, with its gate marker; the real `main`:
    - the same bytes as tonight's text: exit 0, `result` `stored`, no email;
    - one byte more: exit 1, `action` `differs`, the night good; the night's note holds `exit_code` 1 and tonight's text as its `progress`; one differs email; its marker after the send in `ops`.
  - `test_one_email_for_each_differing_text`: with `fake_record` and a stored result: a differing text emails once; the same text the next night sends nothing; another text sends again.
  - `test_the_gate_night_stores_the_result_after_the_note_and_emails`: `fake_record(GATE, result=GATE)`: in `records.ops`, the note's put, the result's put, the marker read, the marker's put; the result locked, its metadata naming the note, `BUILD` and `COMMIT`; the gate email names `RESULT_KEY` and the version id; the summary's `result` is `stored tonight` and `gate` is `GATE_AT`.
  - `test_a_result_is_stored_only_when_none_was_and_the_frozen_code_wrote_one`: a stored result and a run that writes none of its own: no result put; no stored result and none written: no result put.
  - `test_a_note_key_already_taken_fails_and_the_first_stays`: a note already at tonight's key: `ConditionFailed`, `/fail`, one version at the key holding the first bytes, no result put, no email.
  - `test_a_result_that_is_not_tonights_progress_stores_nothing`: `RecordError`, `/fail`, no put of any kind.
  - `test_a_raced_result_is_refused_and_the_stored_object_unchanged`: a hook on the result's `put_locked` does `hand_put`: `ConditionFailed`, `/fail`, one version holding the hand's bytes, no email.
  - `test_a_failed_result_put_fails_the_night_and_the_next_night_stores_its_own`: a `ClientError` on the result's put: the note is stored, no result, no email, `/fail`; the next night (`NOW + 1 day`) stores its own run's result and sends the gate email.
  - `test_a_failed_send_stores_everything_marks_nothing_and_fails`: the gate night with a mailer that raises: note and result stored, no marker, `NotTold`, `/fail` naming the gate's email; the next night sends it and writes the marker.
  - `test_no_confirmed_subscription_sends_nothing_stores_everything_and_fails`: `subscriptions=lambda: 0`, on a gate night and on a plain night: the files stored, no `mailer` call, no marker, `NotTold`; the summary line is logged with `email` `not sent: no confirmed subscription`.
  - `test_the_summary_says_where_the_gate_stands_and_carries_no_count`, parametrized over the three actions: the keys exactly; `memory_mb.size == 3008`; `seconds_left == 800.0`; on a gate night with `row_cancelled=217, days=61.5`, the logged line and the success ping hold `GATE_AT` and neither `row_cancelled`, `61.5` nor a `217` with no letter or digit on either side. The measured fields (`seconds`, `seconds_left`, `memory_mb`, `tmp_mb`) are left out before that text check, since a measured figure such as a 217.4 MB peak could hold the digits by chance; the test checks them only by their keys and types.
  - `test_a_dry_run_stores_no_note_no_result_and_sends_nothing`: with `fake_record(GATE, result=GATE)` and `subscriptions=lambda: 0`: `records.ops` hold the listing and one `put_new` under `dry-run/`; its body is a note with `mode` `dry_run`, the text and exit code; no `put_locked`; no email; the summary's `action` is `dry_run` and `dry_run` names the key.
  - `test_no_note_on_a_drill_or_a_failed_night`.
  - `test_pings_start_then_success_with_the_summary`; `test_each_failure_pings_fail_with_its_reason`, parametrized over no `latest.json`, a model of other code, a table whose hash differs, a table one byte short (`MemoryBucket.short`), a manifest without archive facts, two versions of the result, an exit of 2, a `SystemExit`, no `progress.json`, and a note key already taken; `test_no_healthcheck_url_means_empty_ping_urls`.
  - `test_no_failure_reason_carries_the_records_text` (Review Focus 2): over a `progress.json` of `b'{"row_cancelled": 217,'`, a written result that is not tonight's progress, and a stored result whose signs lack `passes`: the `/fail` body holds neither `row_cancelled` nor such a `217`.
  - `test_the_drill_fails_before_reading_anything_and_sends_the_test_email`: `DrillError`; both buckets' `ops` empty; one email, the drill's; the `/fail` reason names the nightly record and "test email sent". `test_a_drill_whose_email_fails_says_so`.
  - `test_a_warm_start_leaves_nothing_from_last_night` (Review Focus 1): `work_dir` holds `out/record-v1/result.json` (another text), `model/` and a stray file; with no stored result and the real `main`, the night's exit is 0 and its action `recorded`; the leftovers are gone; `Path.cwd()` is restored after a success and after a failing night.
  - `test_the_night_reads_utc_on_an_israeli_machine` (Review Focus 5): under `israeli_machine`, the note's key and `ran_at` and the lock's date are as in the whole-path test.
  - `test_an_installed_extension_fails_the_night`; `test_the_clock_must_be_utc`.
  - `test_the_frozen_call_is_the_real_main`: `inspect.signature(run).parameters["record"].default is timeline.record.main`.
  - `test_recorder_imports_and_patches_nothing_it_should_not`: an `ast` walk over `src/recorder/*.py`, with `imported` from `tests/test_publisher_handler.py` and the same `setattr` and attribute-assignment rules as its `misdeeds`:
    - only the imports allowed in Global Constraints;
    - from `timeline.record` (imported or reached as `timeline.record.X` or `record.X`) only `main` and `TAG`; from `model` only `model.stage.fingerprint`; nothing from `timeline.load`, `counting` or `rates`;
    - `re.findall(r'boto3\.client\("(\w+)"', handler_source) == ["s3", "sns"]`; no `data.gov.il` or `iaa.gov.il` in any file;
    - refused, parametrized: `from timeline.record import run`, `record.COUNTING_START`, `timeline.record.write(...)`, `from timeline import counting`, `from model import build`, `import urllib.request`, `import collector`, `setattr(record, "TAG", "x")`, `record.TAG = "x"`; accepted: `from timeline.record import TAG, main`, `import timeline.record`, `timeline.record.main([])`, `from model.stage import fingerprint`, `from publisher import source`.
  - `test_a_missing_tzdata_is_none_and_not_a_failure`: with `importlib.metadata.version` raising `PackageNotFoundError` for `tzdata`, the summary's `tzdata` is `None` and the night succeeds.
  - The publisher's own ban on `timeline.record` (`tests/test_publisher_handler.py::test_publisher_imports_and_patches_nothing_it_should_not`) is unchanged and passes.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement** `src/recorder/handler.py` and the helpers.
- [ ] **Step 4: Run; pass.** Then the full suite. Time `tests/test_recorder_handler.py` alone and note it in the commit message; past about 20 s, raise it with the main session (`TIME_LIMIT` is 120 s).
- [ ] **Step 5: Mutation entries** (`RECORDER_HANDLER`):
  - "recorder: no note" and "recorder: note put unlocked" (`put_new` for the note) → `test_a_night_runs_the_real_frozen_code_and_keeps_its_text`;
  - "recorder: a taken note key swallowed" → `test_a_note_key_already_taken_fails_and_the_first_stays`;
  - "recorder: the stored result not checked" (`read_stored` replaced by `None`) → `test_each_failure_pings_fail_with_its_reason`;
  - "recorder: fingerprint guard not called" → the same;
  - "recorder: a note on a dry run" and "recorder: dry run stores a result" → `test_a_dry_run_stores_no_note_no_result_and_sends_nothing`;
  - "recorder: result stored when one was copied in" → `test_a_result_is_stored_only_when_none_was_and_the_frozen_code_wrote_one`;
  - "recorder: result stored before the note" and "recorder: result put unlocked" (`put_new` for the result) → `test_the_gate_night_stores_the_result_after_the_note_and_emails`;
  - "recorder: a raced result put swallowed" → `test_a_raced_result_is_refused_and_the_stored_object_unchanged`;
  - "recorder: a gate email with no result stored" (the gate email sent before the result's put) → `test_a_failed_result_put_fails_the_night_and_the_next_night_stores_its_own`;
  - "recorder: a differing night failed" and "recorder: an email every differing night" → `test_a_later_night_compares_with_the_stored_result` and `test_one_email_for_each_differing_text`;
  - "recorder: marker before the send" and "recorder: a failed send swallowed" → `test_a_failed_send_stores_everything_marks_nothing_and_fails`;
  - "recorder: subscription check removed" and "recorder: subscriptions checked before the files are stored" → `test_no_confirmed_subscription_sends_nothing_stores_everything_and_fails`;
  - "recorder: zero read as a count" (`if not count` → `if count is None`) → the same;
  - "recorder: a count in the summary" (`"row_cancelled"` added from the text) → `test_the_summary_says_where_the_gate_stands_and_carries_no_count`;
  - "recorder: work folder not emptied first" → `test_a_warm_start_leaves_nothing_from_last_night`;
  - "recorder: drill after the reads" → `test_the_drill_fails_before_reading_anything_and_sends_the_test_email`;
  - "recorder: no start ping", "recorder: no reason in the fail ping" and "recorder: summary not sent" → the two ping tests;
  - "recorder: extensions not checked" → `test_an_installed_extension_fails_the_night`;
  - "recorder: imports timeline.counting" and "recorder: reads COUNTING_START" → `test_recorder_imports_and_patches_nothing_it_should_not`.

  Run the stale check, then the entries of `src/recorder/handler.py`.
- [ ] **Step 6: Commit.** Message: `q33: the nightly record: the model read, the stored result checked and copied in, timeline.record run unchanged, the night's note locked, the first result stored once after it, the owner emailed at the gate and on a differing text, a night that cannot tell the owner failed after its files are stored`.
- [ ] **Step 7: Review (Opus).** The reviewer walks the design's eleven steps against `run()`, line by line, and confirms that no test patches a frozen module.

### Task 5: The stack: template, `samconfig.toml`, layer; lint in CI

Implementer: integration (Opus). Design: section 1 (the schedule); section 4 (the bucket, the lock); section 7 (the stack, the permissions table, the bucket); section 8 (sizes); section 10 (the layer, zone data).

**Files:**
- Create: `record-stack/template.yaml`, `record-stack/samconfig.toml`, `record-stack/layer/requirements.txt` (`duckdb==1.5.6`, `tzdata==2026.5`), `tests/test_record_stack.py`
- Modify: `.github/workflows/ci.yml` (the cfn-lint line gains `record-stack/template.yaml`)
- Modify: `scripts/mutation_check.py`: `RECORD_STACK = ("record-stack/template.yaml", ["tests/test_record_stack.py"])`, `RECORD_LAYER = ("record-stack/layer/requirements.txt", ["tests/test_record_stack.py"])`, `RECORD_SAMCONFIG = ("record-stack/samconfig.toml", ["tests/test_record_stack.py"])` (Task 6 adds its own test file).

**Interfaces:**
- Consumes: Task 4's `recorder.handler.handler` and its environment; Task 2's `RESULT_KEY`; `model-stack/template.yaml` and `publish-stack/template.yaml` (read by tests); `start_seconds` from `tests/test_publish_stack.py`.
- Produces: `record-stack/template.yaml` (`Transform: AWS::Serverless-2016-10-31`; a description naming `docs/nightly-record.md` and why the stack is separate).
  - **Parameters:** `ModelBucketName` (`AllowedPattern: '^flights-archive-model-modelbucket-[a-z0-9]+$'`); `HealthcheckUrl` (`NoEcho: true`, `MinLength: 20`); `AlertEmail` (`NoEcho: true`, `AllowedPattern: '^[^@\s]+@[^@\s]+\.[^@\s]+$'`, in single quotes); `Commit` (`'^[0-9a-f]{40}$'`); `ScheduleState` (`DISABLED` by default, `[ENABLED, DISABLED]`). No default but `ScheduleState`'s.
  - **`RecordBucket` (`AWS::S3::Bucket`):** `DeletionPolicy: Retain`, `UpdateReplacePolicy: Retain`; `ObjectLockEnabled: true`; `VersioningConfiguration: {Status: Enabled}`; `BucketOwnerEnforced`; the four public-access blocks true; `AES256`. No `ObjectLockConfiguration` (no default retention: the locks are set on each put under `record-v1/`, so the markers and the dry runs stay unlocked, as the design's table says), and no `LifecycleConfiguration`.
  - **`RecordTopic`:** one subscription, `Protocol: email`, `Endpoint: !Ref AlertEmail`.
  - **`DuckDBLayer`:** as the publish stack's.
  - **`RecordFunction`:** `CodeUri: ../src/`, `Handler: recorder.handler.handler`, `Runtime: python3.13`, `Architectures: [arm64]`, `MemorySize: 3008`, `EphemeralStorage: {Size: 512}`, `Timeout: 900`, `ReservedConcurrentExecutions: 1`, `Layers: [!Ref DuckDBLayer]`, `RuntimeManagementConfig: {UpdateRuntimeOn: FunctionUpdate}`, `EventInvokeConfig: {MaximumRetryAttempts: 0, MaximumEventAgeInSeconds: 60}`, `LoggingConfig: {LogGroup: !Ref RecordLogs}`;
    - `Environment`: `MODEL_BUCKET: !Ref ModelBucketName`, `RECORD_BUCKET: !Ref RecordBucket`, `TOPIC_ARN: !Ref RecordTopic`, `HEALTHCHECK_URL: !Ref HealthcheckUrl`, `COMMIT: !Ref Commit`, `PYTHONTZPATH: ""`;
    - `Events: {Nightly: {Type: ScheduleV2, Properties: {ScheduleExpression: "cron(20 2 * * ? *)", State: !Ref ScheduleState, RetryPolicy: {MaximumRetryAttempts: 0}}}}`;
    - `Policies`, one statement each, by `Sid` (the design's table, section 7):

      | Sid | Action | Resource |
      |---|---|---|
      | `ReadTheModel` | `s3:GetObject` | `!Sub "arn:aws:s3:::${ModelBucketName}/latest.json"`, `!Sub "arn:aws:s3:::${ModelBucketName}/models/*"` |
      | `WriteTheRecord` | `s3:PutObject`, `s3:PutObjectRetention` | `!Sub "${RecordBucket.Arn}/record-v1/*"` |
      | `ReadTheResult` | `s3:GetObject` | `!Sub "${RecordBucket.Arn}/record-v1/result.json"` |
      | `KeepTheMarkers` | `s3:GetObject`, `s3:PutObject` | `!Sub "${RecordBucket.Arn}/state/*"` |
      | `WriteTheDryRuns` | `s3:PutObject` | `!Sub "${RecordBucket.Arn}/dry-run/*"` |
      | `ListTheRecord` | `s3:ListBucket` | `!GetAtt RecordBucket.Arn` |
      | `ListTheVersions` | `s3:ListBucketVersions` | `!GetAtt RecordBucket.Arn` |
      | `UseTheTopic` | `sns:Publish`, `sns:GetTopicAttributes` | `!Ref RecordTopic` |

      A comment on `ListTheRecord`: without it a missing marker answers 403, not 404. A comment on `ReadTheResult`: the current object only, so no `s3:GetObjectVersion`.
  - **`RecordLogs`:** `LogGroupName: !Sub "/${AWS::StackName}/record"`, `RetentionInDays: 30`.
  - **Outputs:** `RecordBucketName`, `RecordFunctionName`, `RecordTopicArn`, with no `Export`.
  - **`record-stack/samconfig.toml`:** the publish stack's shape, with `stack_name = "flights-archive-record"`.

- [ ] **Step 1: Write the failing tests** (`tests/test_record_stack.py`, decoding with `cfnlint.decode.decode` as `tests/test_publish_stack.py` does):
  - `test_only_the_five_expected_resources`.
  - `test_no_statement_names_another_bucket_or_cloudfront`: the serialized `Policies` hold none of `archivebucket`, `sitebucket`, `statebucket` or `cloudfront` (case ignored); no `Resource` is `*`; only `ModelBucketName` among the parameters names a bucket.
  - `test_the_permissions_are_the_designs`: the eight statements by `Sid`, exactly as in the table, and no ninth.
  - `test_nothing_deletes_bypasses_or_changes_the_bucket`: no action is `*`, `s3:*`, starts with `s3:Delete` or `s3:PutBucket`, or is `s3:BypassGovernanceRetention`, `s3:PutLifecycleConfiguration`, `s3:PutObjectLegalHold` or `s3:GetObjectVersion`.
  - `test_the_record_prefix_is_the_tags`: `WriteTheRecord`'s resource is `${RecordBucket.Arn}/` + `f"{timeline.record.TAG}/*"`, and `ReadTheResult`'s is `${RecordBucket.Arn}/` + `recorder.notes.RESULT_KEY`.
  - `test_the_bucket_is_locked_versioned_private_kept_and_never_expires`: `ObjectLockEnabled` true; versioning `Enabled`; no `ObjectLockConfiguration`; the four blocks; `BucketOwnerEnforced`; `AES256`; both policies `Retain`; no `LifecycleConfiguration`.
  - `test_the_topic_emails_one_address`; `test_no_import_and_no_export`; `test_the_outputs_name_the_bucket_the_function_and_the_topic`.
  - `test_this_start_is_after_the_models_last_possible_end`: a helper of this file, `starts_after_the_models_end(record_text, model_text)`, after the publish stack's (that one reads `PublishFunction`), with `start_seconds` imported from `tests/test_publish_stack.py`: true for the two templates as they are; false when the model template's text is given `Timeout: 2700`.
  - `test_the_schedule_starts_switched_off`; `test_no_retries_and_a_short_event_age`.
  - `test_the_sizes`: 3008, `{"Size": 512}`, 900, `["arm64"]`, `python3.13`, `recorder.handler.handler`, `../src/`, `ReservedConcurrentExecutions == 1`.
  - `test_the_runtime_changes_only_on_a_deploy`; `test_logs_go_to_a_group_created_first`.
  - `test_the_addresses_are_secrets_and_the_commit_a_commit`; `test_the_function_reads_zone_data_from_its_layer`; `test_the_environment_names_every_setting`.
  - `test_the_layer_is_duckdb_and_tzdata_for_python_3_13_on_arm64`.
  - `test_the_duckdb_pins_are_one`: the record layer's equals the publish layer's, the model layer's and `requirements-dev.txt`'s. `test_tzdata_is_pinned_and_equal`: the record layer's equals the publish layer's and `requirements-dev.txt`'s.
  - `test_the_folders_samconfig_names_the_record_stack`, read with `tomllib`; the model's, the publisher's and the root's still name their own.
  - `test_the_record_imports_with_zone_data_from_the_tzdata_package`: a subprocess with `PYTHONTZPATH=""` and `PYTHONPATH=src` prints `zoneinfo.TZPATH` and `timeline.record.retest_start(datetime(2027, 1, 10, 23, 0))`: `()` and `2027-01-11 22:00:00` (the frozen module reads zone data when imported, design section 10; the date is `tests/test_record.py`'s).
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Write** the three files and the CI line. No `pip install`: both pins are already in the venv.
- [ ] **Step 4: Run; pass.** Then the full suite. `.venv/bin/cfn-lint --regions il-central-1 -- template.yaml site-template.yaml model-stack/template.yaml publish-stack/template.yaml record-stack/template.yaml`: no output. A warning is recorded in "Deviations" with its fix.
- [ ] **Step 5: The local build.** With `python3.13` on the `PATH` and no Docker: `cd record-stack && sam build --template-file template.yaml --build-dir .aws-sam/build`. Expected:
  - "Build Succeeded";
  - `.aws-sam/build/RecordFunction/recorder/handler.py`, `.aws-sam/build/RecordFunction/timeline/record.py`, `.aws-sam/build/DuckDBLayer/python/tzdata/zoneinfo/Asia/Jerusalem` and `.aws-sam/build/DuckDBLayer/python/_duckdb.cpython-313-aarch64-linux-gnu.so` exist;
  - from the repository root, `PYTHONPATH=src .venv/bin/python -c "import hashlib; from pathlib import Path; from publisher.site import code_fingerprint; from recorder.notes import RECORDER_SHA256, FROZEN_SHA256; b = Path('record-stack/.aws-sam/build/RecordFunction'); print(code_fingerprint([b / 'recorder']) == RECORDER_SHA256, all(hashlib.sha256((b / 'timeline' / Path(k).name).read_bytes()).hexdigest() == v for k, v in FROZEN_SHA256.items()))"` prints `True True`;
  - `du -sh` of both folders together is far below Lambda's 250 MB (the publisher's were 28 MB and 55 MB, `docs/nightly-site-plan.md`, Deviations 3).

  Record the sizes in "Deviations", then `rm -rf record-stack/.aws-sam`. Nothing is deployed.
- [ ] **Step 6: Mutation entries.** On `RECORD_STACK`:
  - "record stack: the archive readable", "record stack: the site writable" and "record stack: a CloudFront permission" → `test_no_statement_names_another_bucket_or_cloudfront`;
  - "record stack: notes deletable" (`s3:DeleteObject` added to `WriteTheRecord`), "record stack: retention bypassable" (`s3:BypassGovernanceRetention` added), "record stack: a version readable" (`s3:GetObjectVersion` added to `ReadTheResult`) and "record stack: versioning changeable" (`s3:PutBucketVersioning` added) → `test_nothing_deletes_bypasses_or_changes_the_bucket`;
  - "record stack: no version listing" and "record stack: no lock permission" (`s3:PutObjectRetention` removed) → `test_the_permissions_are_the_designs`;
  - "record stack: the result's key not the tag's" → `test_the_record_prefix_is_the_tags`;
  - "record stack: Object Lock off", "record stack: versioning suspended", "record stack: a default retention" (an `ObjectLockConfiguration` inserted), "record stack: bucket public", "record stack: bucket deleted with the stack" and "record stack: bucket expires" → `test_the_bucket_is_locked_versioned_private_kept_and_never_expires`;
  - "record stack: an exported output" → `test_no_import_and_no_export`;
  - "record stack: starts at 01:50" → `test_this_start_is_after_the_models_last_possible_end`;
  - "record stack: schedule on by default", "record stack: function retries", "record stack: schedule retries", "record stack: more than one run at a time", "record stack: memory 1024", "record stack: system zone data" and "record stack: email address shown" → their tests.

  Also: "record layer: another DuckDB" → `test_the_duckdb_pins_are_one`; "record layer: tzdata unpinned" → `test_tzdata_is_pinned_and_equal`; "record samconfig: aimed at the publish stack" → `test_the_folders_samconfig_names_the_record_stack`.

  Run the entries of the three target files.
- [ ] **Step 7: Commit.** Message: `q33: the record stack: a private bucket with Object Lock and versioning, kept with the stack, never expired; one email topic; the function at 02:20 UTC, sized as designed, its hold limited to the design's table; DuckDB and tzdata as a layer`.
- [ ] **Step 8: Review (Opus).** The reviewer reads the permissions table against the design's section 7 and confirms that the "Nothing live changes" diff is empty.

### Task 6: The deploy script, with the tag guard

Implementer: integration (Opus). Design: "Deploy and prove" (the script's paragraph); section 10 ("The deploy script refuses a checkout whose four frozen timeline files differ from the tag"). Pattern: `scripts/deploy_publish.sh` and `tests/test_deploy_publish.py`.

**Files:**
- Create: `scripts/deploy_record.sh`, `tests/test_deploy_record.py`
- Modify: `scripts/mutation_check.py`: `DEPLOY_RECORD = ("scripts/deploy_record.sh", ["tests/test_deploy_record.py"])`; `RECORD_SAMCONFIG` gains `tests/test_deploy_record.py`.

**Interfaces:**
- Consumes: Task 5's `record-stack/` and its parameters.
- Produces: `sh scripts/deploy_record.sh DISABLED|ENABLED`. Its header comment follows `deploy_publish.sh`'s, and adds the tag guard with its reason (`docs/nightly-record.md`, "Packaging"). Constants: `PROFILE=flights-sam`, `REGION=il-central-1`, `EXPECTED=arn:aws:iam::137953273942:user/doron-admin`, `STACK=flights-archive-record`, `TAG=record-v1`, `FOLDER=$ROOT/record-stack`.

  In order, each refusal printing a reason that ends "nothing deployed" and exiting 1:
  1. One argument, `DISABLED` or `ENABLED`; anything else refused, no argument included.
  2. `$FOLDER/samconfig.toml` without the line `stack_name = "flights-archive-record"` is refused.
  3. The clean-tree check, as `deploy_publish.sh`'s `clean_tree`.
  4. **The tag guard**, a function `frozen_as_tagged`: `git -C "$ROOT" diff --quiet "refs/tags/$TAG" -- src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py`; any exit but 0 is refused ("the four frozen timeline files differ from tag record-v1, or the tag cannot be read here; a change to them is a new version or housekeeping, the owner's to rule on (docs/flight-lookup.md, "The record", condition 2)"). `refs/tags/` so that a branch of the same name is never read as the tag. No option skips it.
  5. The identity check.
  6. The model bucket's name from `flights-archive-model`'s output `ModelBucketName`, read-only; it must match `flights-archive-model-modelbucket-?*`.
  7. "healthchecks.io ping address for the record check:" on standard error, echo off at a terminal; it must match `https://hc-ping.com/?*` and hold no whitespace.
  8. "email address for the record's emails:" on standard error, echo on; `?*@?*.?*`, no whitespace.
  9. `clean_tree` again, `frozen_as_tagged` again, then `commit=$(git -C "$ROOT" rev-parse HEAD)`.
  10. `cd "$FOLDER"`; `sam build --template-file template.yaml --build-dir .aws-sam/build`.
  11. `sam deploy --template-file .aws-sam/build/template.yaml --stack-name "$STACK" --profile "$PROFILE" --region "$REGION" --capabilities CAPABILITY_IAM --resolve-s3 --confirm-changeset --parameter-overrides "ModelBucketName=$model" "HealthcheckUrl=$url" "AlertEmail=$email" "Commit=$commit" "ScheduleState=$state"`.

  Neither address is printed.

- [ ] **Step 1: Write the failing tests.** Import `GIT`, `clean_env`, `drained`, `echo_on`, `wait_for` from `tests/test_deploy_nightly.py` and `fakes`, `read_calls`, `calls_only`, `refused`, `output`, `head` from `tests/test_deploy_publish.py`. A `checkout(root, samconfig=…, committed=True, tagged=True)` of its own: the script, `record-stack/samconfig.toml`, the four frozen files copied from `src/timeline/`, a made-up `src/timeline/build.py` and `src/model/rules.py`, `README.md`, a `.gitignore` of `ignored/`; committed; then `git tag record-v1` when `tagged`.
  - `test_checks_then_builds_then_deploys`, both states: exactly the identity, the model's output, `sam build` and `sam deploy` with the overrides above and `Commit=` the copy's `HEAD`.
  - `test_the_commit_passed_is_heads`.
  - `test_no_argument_deploys_nothing`; `test_an_unknown_argument_deploys_nothing` (`enabled`, `--stack-name flights-archive`, `ENABLED extra`, `ENABLED --skip-tag-check`).
  - `test_another_account_deploys_nothing`; `test_a_samconfig_naming_another_stack_deploys_nothing` (`flights-archive-publish`).
  - `test_changes_no_commit_holds_deploy_nothing` (changed, staged, new); `test_a_change_made_after_the_first_check_deploys_nothing`; `test_an_ignored_file_is_not_a_change`.
  - `test_a_new_file_counts_whatever_git_is_set_to_show`, `test_the_tree_checked_is_the_scripts_own` and `test_outside_a_git_checkout_deploys_nothing`, as in `tests/test_deploy_publish.py`: three of the 26 renamed entries are caught by these alone. The last asserts "not a git checkout" in standard error, since a folder outside git also fails the tag guard, which would hide the clean-tree check's refusal.
  - `test_a_frozen_file_that_differs_from_the_tag_deploys_nothing`, parametrized over the four files: a committed change after the tag; refused before any call (`calls == []`).
  - `test_without_the_tag_nothing_deploys`: `tagged=False`; refused, no call, the reason names `record-v1`.
  - `test_a_branch_named_like_the_tag_is_not_the_tag`: no tag, a branch `record-v1` at `HEAD`; refused.
  - `test_a_frozen_file_changed_while_the_prompts_wait_deploys_nothing`: `on_identity` commits a change to `src/timeline/rates.py`; refused, no `sam` call.
  - `test_a_change_outside_the_four_files_deploys`, parametrized over `src/timeline/build.py` and `src/model/rules.py`: committed after the tag; it deploys (`src/model/` already differs from the tag, design section 10).
  - `test_a_model_bucket_output_outside_its_prefix_deploys_nothing` (`flights-archive-archivebucket-onpwo5ns74tw`, `None`, `""`, the prefix alone).
  - `test_a_wrong_ping_address_deploys_nothing`; `test_a_wrong_email_address_deploys_nothing`; `test_neither_address_is_printed`; `test_it_runs_from_anywhere`.
  - `test_at_a_terminal_the_ping_address_is_not_echoed_and_echo_comes_back`; `test_an_interrupt_at_the_prompt_turns_echo_back_on_and_deploys_nothing`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`DEPLOY_RECORD`): the 27 entries that target `deploy_publish.sh`, less "deploy publish: site bucket not checked" (this script reads no site bucket), so 26, renamed "deploy record: …" and aimed at this script's text and tests; and five more:
  - "deploy record: the tag check removed" → `test_a_frozen_file_that_differs_from_the_tag_deploys_nothing`;
  - "deploy record: the tag check narrowed to three files" (` src/timeline/rates.py` dropped) → the same, its `rates.py` case;
  - "deploy record: a branch named like the tag accepted" (`refs/tags/` dropped) → `test_a_branch_named_like_the_tag_is_not_the_tag`;
  - "deploy record: the tag checked only after the identity check" → `test_a_frozen_file_that_differs_from_the_tag_deploys_nothing` (`calls == []`);
  - "deploy record: the tag not checked again before the commit is read" → `test_a_frozen_file_changed_while_the_prompts_wait_deploys_nothing`.

  Run the entries of `scripts/deploy_record.sh` and `record-stack/samconfig.toml`.
- [ ] **Step 6: Commit.** Message: `q33: the record stack's deploy script: identity first, the four frozen timeline files held to tag record-v1 before any AWS call and again before the commit is read, the model bucket read from its stack, both addresses asked for and never shown`.
- [ ] **Step 7: Review (Opus).**

### Task 7: The proof script

Implementer: integration (Opus). Design: "Deploy and prove", steps 5 and 6; "The Mac's role"; "Tests and mutation checks", the proof row. Pattern: `scripts/publish_check.py`.

**Files:**
- Create: `scripts/record_check.py`, `tests/test_record_check.py`
- Modify: `scripts/mutation_check.py`: `RECORD_CHECK = ("scripts/record_check.py", ["tests/test_record_check.py"])`.

**Interfaces:**
- Consumes: `open_bucket`, `Refused` from `scripts/nightly_check.py` and `check_work`, `newest_dry_run` from `scripts/publish_check.py`, imported with the script's folder on `sys.path` as `publish_check.py` imports `nightly_check`, with a comment saying why; `publisher.source.fetch_tables`, `ModelError`; `model.stage.fingerprint`; `recorder.frozen.call`; `recorder.notes.RESULT_KEY`, `RECORDER_SHA256`, `FROZEN_SHA256`; `timeline.record.main`; in the tests, Task 4's `run` in `"dry_run"` mode and `tests/recorder_helpers.py`.
- Produces, in `scripts/record_check.py` (its docstring gives what it compares, the command, the exit codes, and that it never prints the text):
  - The command: `PYTHONPATH=src .venv/bin/python scripts/record_check.py --record-bucket <RecordBucketName> --model-bucket <ModelBucketName> --work DIR`.
  - `IDENTICAL = "identical: the record's text, byte for byte, and its exit code"`.
  - `check_code(doc: dict, own_model: str) -> None`: `Refused`, naming each of `recorder_sha256`, `frozen_sha256` and `model_fingerprint` that differs from this checkout's and the commit to check out (`doc["code"]["commit"]`).
  - `stored_result(records: Bucket, doc: dict) -> bytes | None`: `None` when `doc["stored_result"]` is null; else `records.read(RESULT_KEY)`, and `Refused` unless it is there and its SHA-256 is the named one.
  - `compare(records: Bucket, models: Bucket, work: Path, record_main: Callable[[list[str]], int] = timeline.record.main) -> int`, in order:
    1. `check_work(work)`;
    2. `key, doc = newest_dry_run(records)`; `Refused` unless `doc["mode"] == "dry_run"`;
    3. `check_code(doc, fingerprint())`;
    4. `models.read(f"models/{build_id}/manifest.json")`, or `Refused` ("removed by the model's 30-day clean-up?"); `fetch_tables(...)` into `work / "model"` (`ModelError` → `Refused`);
    5. `stored_result(...)`;
    6. `ran = call(record_main, work / "model", work / "mac", work, stored)`, with standard output and standard error sent to `work / "record.log"` (`contextlib.redirect_stdout` and `redirect_stderr`, as `scripts/nightly_check.py:173`): the frozen code prints the row's count, and on a difference both texts, and this script's output goes into a public document;
    7. printed: the key read, the model build, the commit, the three fingerprints, `text SHA-256: lambda <x>, mac <y>`, `exit code: lambda <a>, mac <b>`, then `IDENTICAL`, or each of `text differs` and `exit code differs`.

    It returns 0 when identical and 1 on any difference.
  - `main(argv: list[str], opener: Callable[[str], Bucket] = open_bucket, record_main=timeline.record.main) -> int`: `check_work(args.work)` before `opener` is called, a local refusal before the identity check, as `scripts/publish_check.py:142`; `Refused` becomes its message on standard error and exit 2.

- [ ] **Step 1: Write the failing tests.** The "Lambda" side is Task 4's `run` in dry-run mode with the real `main` on `model_dir`, into a `MemoryRecordBucket`; `main` gets `opener` returning that bucket or the model bucket by name.
  - `test_the_same_model_and_code_compare_identical`: exit 0, `IDENTICAL`.
  - `test_one_byte_that_differs_is_a_difference`: one character of the dry-run file's `progress` changed; exit 1; `text differs`.
  - `test_another_exit_code_is_a_difference`: the file's `exit_code` set to 1; exit 1; `exit code differs`.
  - `test_another_fingerprint_is_refused`, parametrized over `recorder_sha256`, one of `frozen_sha256`'s hashes and `model_fingerprint`: exit 2; `record_main` never called.
  - `test_a_stored_result_is_placed_before_the_run`: a stored result equal to the text (the function's own put), then a dry run: the proof exits 0 with exit code 0 on both sides; after a `hand_put` changes `record-v1/result.json`, it is refused.
  - `test_no_dry_run_is_refused`; `test_the_newest_dry_run_is_read` (two files); `test_a_model_cleaned_up_is_refused`; `test_a_work_folder_in_use_is_refused`.
  - `test_the_output_carries_no_count`, with `capfd` (both streams, at the file level): on an identical proof, and on one whose stored result differs from the run (both sides exit 1, so the real `main` prints both texts to standard error), neither stream holds "cancelled in the row", "Stored:", `row_cancelled` or any line of the text; `work / "record.log"` holds "cancelled in the row".
  - `test_a_work_folder_in_use_is_refused_before_any_bucket_is_opened`: `opener` never called.
  - `test_the_proof_runs_the_real_frozen_code`: the `record_main` defaults of `compare` and `main` are `timeline.record.main`.
- [ ] **Step 2: Run; fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run; pass.** Then the full suite.
- [ ] **Step 5: Mutation entries** (`RECORD_CHECK`):
  - "record check: text not compared" and "record check: exit 0 on a difference" → `test_one_byte_that_differs_is_a_difference`;
  - "record check: exit code not compared" → `test_another_exit_code_is_a_difference`;
  - "record check: recorder code not compared", "record check: frozen files not compared" and "record check: model code not compared" → `test_another_fingerprint_is_refused`;
  - "record check: stored result not placed" and "record check: stored result's hash not checked" → `test_a_stored_result_is_placed_before_the_run`;
  - "record check: the text printed" (a `print` of the text added) and "record check: the frozen code's lines printed" (the two redirects removed) → `test_the_output_carries_no_count`.

  Run the entries of `scripts/record_check.py`.
- [ ] **Step 6: Commit.** Message: `q33: scripts/record_check.py: a dry run's text and exit code against a run of timeline.record on this machine of the same model, the stored result placed as the function placed it, three fingerprints checked first; no count printed`.
- [ ] **Step 7: Review (Opus).**

### Task 8: Whole-branch review (Fable, main session)

- [ ] **Step 1:** A fresh Fable reviewer reads `git diff main...HEAD` against `docs/nightly-record.md` and this plan: the code, the template, the scripts, the tests, the mutation entries and "Deviations". It confirms that both diff commands of "Global Constraints" are empty, that no test patches a frozen module, and that nothing countable reaches a summary, an email, a ping or the proof's output.
- [ ] **Step 2:** Each finding is checked against its source. Fixes go to an Opus implementer, with a scoped Opus re-review. Then the full suite and the touched files' entries.

### Task 9: Documents, at the merge

Implementer: transcription (Sonnet). Every claim is checked against the code as built, the template and "Deviations". Only what is true once the code is merged changes here; the design's "Changes to other documents" waits for checklist step 10.

**Files:**
- Modify:
  - `docs/nightly-record.md`: its status line gains "built to [nightly-record-plan.md](nightly-record-plan.md); not deployed".
  - `docs/operations.md`:
    - a section "## Nightly record" after "## Nightly site publish", status "built, not yet deployed". It covers, pointing at `nightly-record.md` for the why:
      - what a night does, in six lines;
      - deploying with `sh scripts/deploy_record.sh DISABLED|ENABLED` in a terminal window, from a clean committed tree whose four frozen timeline files are the tag's, both addresses at the prompts, the change set reviewed;
      - a run by hand (`{}` is a real night, and near the gate can store the first result), the dry run and the proof script, the drill (after every deploy of this stack);
      - every field of the summary line, and that it carries no count;
      - where the notes and the result are, and the read-only commands that read the newest note, its retention and its versions;
      - that nothing in this bucket is deleted in the console, which sends the governance bypass by default;
      - the healthchecks.io check (period 1 day, grace 1 hour) and the two emails;
      - the memory rule, proposed and the owner's to set (2,400 MB on the function's own figure);
      - switching it off (`DISABLED`; what is stored stays);
      - the cost, pointing at `nightly-record.md`, "Cost".
    - "The order of deploys" (`:162`): a change to `src/model/` or DuckDB deploys the model's stack, then the publisher's, then this one, the same day.
    - "Develop": the coverage command with `--cov=recorder`, and cfn-lint on the five templates.
  - `docs/README.md`: after the `nightly-site-plan.md` line, one line for `nightly-record.md` and one for this plan.
- The counts in `README.md` and `docs/operations.md` come from Task 10.
- [ ] **Step 1: Update the documents.** No count of the record; plain words; no em dashes.
- [ ] **Step 2: Commit.** Message: `q33: documents follow the nightly record, as built`.
- [ ] **Step 3: Review (Opus).**

### Task 10: Final verification (main session)

- [ ] **Step 1:** `PYTHONPATH=src .venv/bin/pytest --cov=collector --cov=model --cov=nightly --cov=timeline --cov=publisher --cov=recorder --cov-fail-under=95`. Expected: every test passes, coverage at 95% or more. Record the count.
- [ ] **Step 2:** `.venv/bin/python scripts/mutation_check.py`, alone. Expected: "Every mutation was caught." Record the count and the time.
- [ ] **Step 3:** `.venv/bin/cfn-lint --regions il-central-1 -- template.yaml site-template.yaml model-stack/template.yaml publish-stack/template.yaml record-stack/template.yaml`. Expected: no output.
- [ ] **Step 4:** Both commands of "Global Constraints". Expected: the diff prints nothing; `git diff --quiet record-v1 -- …` exits 0.
- [ ] **Step 5:** Write Steps 1 and 2's counts and Step 2's time where `README.md` and `docs/operations.md` carry them. Commit (`q33: test and mutation counts`).
- [ ] **Step 6:** The push and the merge, each by the main session on the owner's go, after `gh auth status` shows `doronreiffman`.

## Deploy and prove: the owner's checklist

Not agent tasks. Each step is on the owner's go, at the terminal, from the merged and pushed `main`. Every AWS command uses `--profile flights-sam --region il-central-1`, after `aws sts get-caller-identity --profile flights-sam` shows account 137953273942 and user doron-admin. The steps are the design's "Deploy and prove", 1 to 10, with the documents the deploy makes true added as step 10, so the design's step 10 is step 11 here. Steps 1 to 10 were done on 2026-12-22 ([nightly-record.md](nightly-record.md), "The first deploy, dry run, proof and first night"), but for step 9's look the next morning.

1. **Before any deploy:** the code is merged with its tests, its mutation entries and a fresh review (Tasks 8 and 10).
2. **One healthchecks.io check**, period 1 day, grace 1 hour, its address in no file. First confirm that the free plan has room for one more check, and read the account's unreserved concurrency with `aws lambda get-account-settings`: a third reservation of one needs 100 left unreserved after it. Done 2026-12-22: the check is the fourth in the account, the free plan covers 20, and 398 are unreserved before this deploy.
3. **The first deploy.**
   - `git status --porcelain` prints nothing. Note `aws cloudformation describe-stacks --stack-name <name> --query 'Stacks[0].LastUpdatedTime'` for `flights-archive`, `flights-archive-site`, `flights-archive-model` and `flights-archive-publish`.
   - In a terminal window: `sh scripts/deploy_record.sh DISABLED`. Paste the record check's address and type the email address.
   - The change set must hold only new resources in the new stack `flights-archive-record`. Confirm.
   - Afterwards, the four times are unchanged, and the collector's next receipt arrives on time.
4. **Confirm the subscription** from AWS's email, within 48 hours.
5. **The dry run**, the first measurement in a Lambda: `aws lambda invoke --function-name <RecordFunctionName> --invocation-type Event --payload '{"dry_run": true}' --cli-binary-format raw-in-base64-out /tmp/record-out.json` (outside the checkout). Read the summary in the check's success ping or the log group `/flights-archive-record/record`: `action` `dry_run`; the seconds, `memory_mb`, `tmp_mb`; `subscriptions_confirmed` 1; `tzpath` `[]`.
6. **The proof.** `PYTHONPATH=src .venv/bin/python scripts/record_check.py --record-bucket <RecordBucketName> --model-bucket <ModelBucketName> --work <a new folder outside the checkout>`. Expected: exit 0 and the line "identical: the record's text, byte for byte, and its exit code". Its output, date and command go into `docs/nightly-record.md` before the schedule goes on; it carries no count.
7. **The drill.** The same invoke with `--payload '{"drill": true}'`: the record check goes red with a reason that names the nightly record and "test email sent"; the test email arrives; the other checks stay green. A second dry run clears it.
8. **The first real night, watched.** The same invoke with `--payload '{}'`. The summary says `recorded`. Then, read-only:
   - `aws s3 ls s3://<RecordBucketName>/record-v1/nights/` shows one note;
   - `aws s3api get-object-retention --bucket <RecordBucketName> --key record-v1/nights/<key>` shows `GOVERNANCE` and a date 3,650 days on;
   - `aws s3api list-object-versions --bucket <RecordBucketName> --prefix record-v1/nights/<key>` shows one version;
   - `aws s3api list-object-versions --bucket <RecordBucketName> --prefix record-v1/result.json` shows nothing.

   The lock is proved by reading, never by trying to delete: the console sends the bypass.
9. **Live.** `sh scripts/deploy_record.sh ENABLED`, then the drill again (step 7's invoke and a dry run to clear it), since this deploy retyped both addresses and the design runs the drill after every deploy (`docs/nightly-record.md:285`). The next morning: a start and a success on the check, and a second note.
10. **The documents the deploy makes true** (main session, Sonnet, on the owner's go), as the design's "Changes to other documents" lists them. The sentences there in the owner's voice go to the owner for approval first ("Design and code", 12). `docs/operations.md` gets the deploy date and the section's status; `README.md` its line for the function; `docs/nightly-record.md` its status line.
11. **After seven nights:** the seven summaries in a table under "Sizing" in `docs/nightly-record.md`, the rules for acting on the seconds and memory set, and the memory rule (2,400 MB proposed) set by the owner.

To switch it off: `sh scripts/deploy_record.sh DISABLED`. What is stored stays, and cannot be removed before its date short of a deliberate governance bypass.

## Deviations

Departures from the plan, in the order they were made, each with its reason.

1. **The pre-flight scan (2026-12-16).** A fresh Opus reviewer read this plan against the design and the code, read-only; the main session checked each finding against its source (the file and line, or a command's output) before folding it in. Twelve findings; every one held, and one detail of one was wrong (SNS subjects need not be ASCII: botocore's model says UTF-8, under 100 characters, no line breaks). Changed:
   - **The proof script printed the row's count** (`src/timeline/record.py:320-321`, and both texts on a difference, `:328-330`), and checklist step 6 puts its output in a public document; the planned test looked only for `row_cancelled` and the text's lines. Task 7 now sends both streams to `record.log`, tests both with `capfd`, and has one more entry.
   - **A relative `--work` folder broke the proof:** `call` changes into `work` and then passed relative paths. Task 3's `call` makes its folders absolute first, with a test and an entry.
   - **One Task 4 entry named a test that cannot catch it** ("a gate email with no result stored": in that test the put fails before any email is due). The break is now the email sent before the result's put, the design's break in its words.
   - **Task 6 lacked three tests** that three of the renamed deploy entries need (`tests/test_deploy_publish.py`); added, the last asserting "not a git checkout".
   - **Two cases of the design's "Reading the model" row** (a missing pointer, a table whose size differs) added to Task 4's failure list; the "differing run" test now asserts the note's exit code and text; the summary's no-count check leaves out the measured fields, which could hold the digits by chance; `result_text` makes `clears_floor` differ from `passes` for one sign; a test holds the three subjects to SNS's limit.
   - **Order:** one build branch, `q33-record`, so the diff against `main` means something; which track is a worktree and when each joins; Track B creates no `__init__.py`; the proof's `main` checks its work folder before opening a bucket.
   - **Settled:** `SubscriptionsConfirmed` arrives as text (botocore's model). The checklist's numbering against the design's is stated.
   - The expected entries are now about 132.
   - **The owner's ruling:** "Design and code" 1 (the one call of `model.stage.fingerprint`) confirmed; its pointer now names the design's boundary line, not a private note.
2. **Task 2's gate email with no sign passed (2026-12-16).** The task's test says the email then holds no "re-test", but the line it gives verbatim reads "No sign passed, so there is no split to show and no re-test to start." The verbatim words were kept; the test checks that "the re-test's start" and "follow-on" are absent, which is what the entry "the re-test named when no sign passed" breaks.
3. **`notes.gate_of` refuses more than Task 2 listed (2026-12-16).** It also raises `ValueError`, naming no part of the text, on a text that is not JSON, is not an object, has no `gate_at`, or has a `gate_at` that is neither null nor text. The frozen code always writes `gate_at` as null or text, so this never fires on its output; it keeps a malformed value out of the summary, which leaves AWS. Task 4 lets it fail the night (`/fail`), never catches it.
4. **`notes.py` keeps its own `SIGNS` (2026-12-16).** It may read only `TAG` from `timeline.record`, so the gate email's sign list is its own; a test added in Task 2 holds it equal to `timeline.record.SIGNS` and the made-up result text to the frozen dataclasses' fields, reading them, never patching.
5. **Task 4's additions and the details it settled (2026-12-16).**
   - **An exit of 1 with nothing copied in fails the night** (`RecordError`, before anything is stored). The frozen code returns 1 only when a `result.json` was already in its folder (`src/timeline/record.py:325-333`), and the work folder is emptied first, so this answer breaks the frozen code's contract; without the check the night would store a note and then fail with an `AttributeError`. It refuses an impossible answer and judges nothing; it has a test and an entry.
   - `confirmed()` also refuses a negative whole number; SNS sends the count as text, so only a test's stand-in can give one.
   - With no confirmed subscription, the due emails' words are still written first, then nothing is sent, so words that cannot be written fail the night with their own error, after the files are stored.
   - A marker whose put fails after its email was sent fails the night without trying a second due email; the next night sends both again. The design accepts a lost marker as one repeated email.
   - The differing run's unsent email is named "the differing run's email was not sent" in the failure's reason.
   - After the task's review, the import guard also refuses an aliased import of `timeline`, `timeline.record` or `model`, and any `getattr`, `importlib.import_module` or `__import__` in `src/recorder/`, since the design says the walk fails on any other use; and the failure-reason test also screens a sign's fields (`cancelled_with`, `flights_with`, the quoted key `"lift"`: one reviewed message names `lift.passes` without a figure) and the days figure (c7cfda9).
6. **Task 5's build and checks (2026-12-16).** cfn-lint on the five templates printed nothing. `sam build` without Docker (SAM CLI 1.170.0, Python 3.13.18), rerun by the main session after the task's review: the function's folder 29 MB (`src/` with `boto3` 1.43.119 from `src/requirements.txt`, which pulled `botocore` 1.43.127, as the publisher's package does), the layer's 55 MB (`duckdb` 1.5.6, `tzdata` 2026.5); the built `recorder/` equals `RECORDER_SHA256` and the four built frozen files `FROZEN_SHA256`. Two checks beyond the task's list: no action in the role holds a wildcard (`s3:Put*` would grant bucket changes the listed names miss), and `ModelBucketName`'s pattern is pinned. 28 entries, each failing the test the task names (the task's reviewer applied each to a copy). **Logs:** SAM's default `AWSLambdaBasicExecutionRole` (logs written on `*`, not only the function's own group, against the design's row "its own log group"), as for the two live functions; kept as for q23 (`docs/nightly-site-plan.md`, Deviations 1, "Logs"), for the owner to confirm for this stack before the first deploy.
7. **Task 6's deploy script (2026-12-16).** The test copies carry an annotated tag, as the real `record-v1` is; the publish script's `output()` helper is written inline for the one model-bucket read; two cases kept from the publish tests beyond the task's list (an empty argument, the site's bucket as the model bucket's name); one renamed entry's old text adapted, since the tag guard's call now sits between the clean-tree check and the identity check; "the tag checked only after the identity check" moves the call rather than deleting it. When the tag is missing, git's own "fatal: bad revision" line prints above the script's reason. `record-v1` is on GitHub (`git ls-remote`, 2026-12-16), so a plain clone carries it. 48 tests, under `sh` and `dash`; 32 entries, about 205 s a run.
8. **Task 7's proof script (2026-12-16).** The task's test for a placed stored result could pass with a result never placed (a stored result equal to the text gives 0 either way), so the test also reads the placed file and adds a stored result that differs from the run (both sides answer 1). Five tests beyond the task's list: both differences named together, every differing fingerprint named, a file that is not a dry run refused, a table that does not match its manifest refused, an empty or relative work folder used.
9. **The final fix wave, after the whole-branch review (2026-12-16; Fable reviewer, Opus fixer).**
   - **A subscription count the night cannot read** (an SNS fault, a missing or malformed `SubscriptionsConfirmed`) stopped the night before the reads, so nothing was stored, against the design's step 10 and call 9. A night now takes the count as zero: it sends nothing, writes no marker, stores its files, and fails with `NotTold`, its reason naming the error's type and message, never its chain. The summary's `subscriptions_confirmed` stays a whole number, 0, and its `email` reads "not sent: the subscription count could not be read". A dry run still fails where it reads the count, before anything else: it is the deploy's first run in AWS, and a zero would hide a fault of the deploy. Two entries, one for each new test.
   - **The gate email no longer says "tonight"**, since after a failed send a later night sends it again: its first line says the record "has reached the gate", and its last names the sending night's note and points to the result's metadata for the night that stored it (Task 2's interface above shows the new words).
   - **Tests tie the gate email's parser** to a text the frozen `timeline.record` writes from real `rates` answers (called unchanged), and `notes.ARCHIVE_FIELDS` and the test helpers' archive facts to `nightly.archive.Listing.summary()`.
   - The proof script's docstring says the function's role may write `dry-run/` but not read it; the record template's top-level keys are pinned (no `Globals`); the deploy tests assert the tag guard's own reason and compare the tag with `HEAD`.
   - The design's own text (step 10, section 6, its test table) is left as approved; this entry records where the build goes further.
   - Checklist step 9 gains the drill after the `ENABLED` deploy (the review's finding; the design's `:285`).
10. **Tasks 9 and 10 (2026-12-16).** The operations section was drafted by a Sonnet writer and reviewed by a fresh Opus reviewer against the code. The review found one sentence that would have misled: it said the night catches a delete made in the console, when the night checks only `record-v1/result.json` and cannot see a version deleted for good (the next night would store a new "first" result). The section now says so, with ten smaller corrections and three more after a scoped re-review. The proof's work folder is now "a new folder outside the checkout", here and in step 6, since `record.log` holds the record's count and `work/` is not ignored by git. The full mutation run went on a detached copy of 5033ee4, so the writer could read the checkout meanwhile; the commits after it change documents only, and no entry breaks a document. 2,447 passed, 3 skipped, coverage 99.81%; 1,135 mutations, every one caught, in 1,993 s; cfn-lint on the five templates silent; both boundary diffs empty.
11. **The follow-up: the stored result's two checks, and the proof's versions (2026-12-16, after the merge; an Opus implementer).** Two holes in how the night protects the first result, both from a hand at the console or the CLI, were found after the merge and checked against the code: a result deleted for good (the console sends the bypass by default) left `record-v1/result.json` listing nothing, as before the gate, so the next night would have stored a new "first" result with every check green and, the gate's marker being there, sent no email; and a plain upload before the gate was taken as the stored result, so its gate email could go out early and its marker leave the real gate with none. The owner approved two checks on 2026-12-16. `frozen.read_stored` now also stops the night before the frozen code runs, in a night and in a dry run: when the key lists no version and no delete marker but `state/told-gate.json` is there; and when its one version lacks any of the three metadata labels the night stores it with (`note`, `model-build-id` and `commit`, none empty), or its `note` is not a key under `record-v1/nights/` of which the bucket holds a version (listed at the exact key, so a delete marker on top of the note leaves it held). The design's section 4 gains "Two checks added after the build", with their limits.
   - **How the metadata reaches the check:** in the same read as the result's bytes. `read_current` returns `Current(body, version_id, metadata)`; its other callers, the markers' reads in `handler._due`, test only for none. `frozen.Stored` is unchanged.
   - **No new permission:** the reply to the result's `GetObject` carries `Metadata` (botocore's S3 model), the marker's listing and the note's are `ListBucketVersions`. The role's exact-table test is untouched, and `record-stack/` is unchanged.
   - **The in-memory bucket** gives each version's metadata back, takes a hand upload's metadata, and gains `hand_delete_version`, a delete for good as the console's: the version goes, no marker is added, and it is not in `ops`. The test helpers that store a result (`store`, `stored_once`, `function_side`) now write its note first, as a night does, so some tests' version ids moved by one.
   - **The proof** prints each side's Python and `tzdata` versions (the function's from its dry run's note; `not installed` for none), this machine's `zoneinfo.TZPATH` (`zoneinfo` opens a zone's file from those folders before it reads the `tzdata` package: `ZoneInfo._new_instance`, read in Python 3.13.18), and the stored result's version id and SHA-256 as the dry run found it, or `stored result: none`. The dry run's note holds no zone path (its summary's `tzpath` does), so only this machine's is printed. The lines never change the exit code.
   - **One word changed from the brief:** the operations section says a removed result is not put back by hand, where the brief said it cannot be. An upload with the labels copied on purpose would pass the check, which never reads the lock: that is the limit stated above.
   - 29 tests added; 2,476 passed, 3 skipped, coverage 99.81%. 18 entries added, 1,153 in all; the 101 entries of the six files changed, every one caught, in 112 s. The frozen diff and the live diff are empty. Commits 723071e (the two checks) and c32a1f6 (the proof's lines).
   - **The fix wave, after the review (2026-12-16; Fable reviewer, Opus fixer).** The review found that check one read the gate's marker as the night's emails read it, by its current object: a plain delete of `state/told-gate.json` puts a delete marker on top, so a result deleted for good afterwards was stored again as a new "first" result, with a second gate email (the reviewer ran it). The check now lists the marker's versions, delete markers ignored, as the note's check does; the listing is `ListBucketVersions`, so still no new permission. The emails' read stays as it was, since there an absent marker means one more email, not a new result. A marker whose every version was deleted for good is still no marker, and a marker put there by hand before the gate stops every night with the removal's message. The note's message no longer says only a hand could have put the result there: the function's own result whose note was deleted for good stops the night too, and the operations section tells the two apart by the lock. Smaller: step 3 of the operations list and step 5 of the design's night name the two checks; the stored result's text is held by the note of the night that stored it, not always the gate night's; a test docstring wrapped; the proof test's made-up versions can be no real one. 3 tests added; 2,479 passed, 3 skipped, coverage 99.81%; 2 entries added and 1 moved to the new line, 1,155 in all; the 103 entries of the six files, every one caught, in 114 s; the frozen diff and the live diff empty. Commit b4066bc.
   - **The last checks (2026-12-16, main session).** The re-review of the fix wave approved it and found two wordings, applied with two more document lines (cad4a0d): the removal's message no longer says the gate email was sent, since the marker may be a hand's; the operations section tells a hand-made marker by its `note` field. Then: 2,479 passed, 3 skipped, coverage 99.81%; 1,155 mutations, every one caught, in 1,578 s on a detached copy of 2abdb6c, and the 24 entries aimed at `frozen.py` and its tests rerun on cad4a0d, every one caught; cfn-lint on the five templates silent; both boundary diffs empty.
