# The stage kept between nights (q35) Implementation Plan

> **For agentic workers:** execute with the subagent-driven-development skill (or inline), task by task. Steps use checkboxes (`- [ ]`). Any implementer or reviewer may argue against a rule in this plan, the design or the project's files: name the rule, why it is wrong here and what to do instead, and keep following it until the owner decides.

**Status:** on hold since 2026-12-23, by the owner's answer at the end: the step after is designed first. Nothing is built. A fresh reviewer (Opus) read the first draft the same day: "ready after fixes". Its findings are folded in, and two of them made the plan smaller (what a fault in the stage does, and how old stages are deleted). The parts changed since have not been reviewed again; Task 0 does that.

**Grade (quoted from the design, `docs/nightly-model.md:3`):** "Grade: production-lean, the data model's own grade ([data-model.md](data-model.md)): tested code, a mutation check (the code is broken on purpose and a test must fail), a fresh review before anything ships. Cheap, boring infrastructure: one function, one bucket, one schedule."

**Goal:** The nightly model build keeps each day's prepared data (the "stage") in S3, so a night prepares only the one or two days that changed instead of every day since October.

**Architecture:** Each build writes its whole stage to a folder of its own, `stages/<build id>/`, and its manifest (the small file describing the build) names it. The next night downloads the stage named by the newest build's manifest, and `model.build.build()`, unchanged, decides which days it can reuse. One new module, `src/nightly/stages.py`, holds the stage's S3 side.

**Tech stack:** Python 3.13, DuckDB 1.5.6, boto3 1.43.119, AWS SAM; no new dependency.

**Spec:** `docs/nightly-model.md`, section 2, "The stage between nights", option (b); executors read both.

## What it changes, in plain words

- **Run time.** Preparing the days took 110.5 to 156.9 s of the last six nights' 185.9 to 251.8 s. With the stage kept it should take about 5 s, and the whole night about 95 s (an estimate until the second run by hand measures it).
- **Cost.** About 8 cents a month less today.
- **What it does not fix.** The function's 10 GB temporary disk fills about 28 May 2027 on a straight line, with or without this change. A from-scratch night reaches the function's 15-minute limit at about the same time: about 20 May for a slow night, mid-June for a usual one. So on these figures this change alone adds little or no life.
- **What it adds.** Until now nothing was kept between nights, so nothing could go stale. A kept stage can. The build's own check guards it: a day is reused only if its file list, the model's code and the DuckDB version are all the same.

### Monthly cost, list price

Prices are the design's ("Cost"). Run times come from the measured nights ("Sizing"), carried forward on a straight line.

| | today | the design's gate column (7,243 boards, 79 days) | one year |
|---|---|---|---|
| Run time from scratch / stage kept | 211 / 95 s | 314 / 135 s | over the limit / 600 s |
| Stage objects each way (3 a day of boards, 2 a day of receipts) | 283 | 393 | 1,823 |
| **From scratch, a month** | **$0.41** | **$0.60** | does not fit |
| **Stage kept, a month** | **$0.33** | **$0.47** | **$2.19** |
| Stage kept, if the free allowance covers Lambda's memory time | $0.21 | $0.30 | $1.45 |

The sum for today, stage kept:

- Function time: 95 s x $0.0000415 = $0.0039.
- Reads: 10,782 at $0.0044 per 10,000 = $0.0047.
- Writes and listings: 305 at $0.0055 per 1,000 = $0.0017.
- One night: $0.0104; 30 nights: $0.31.
- Storage: four stages of about 150 MB and the 30 nights of tables: $0.02. S3 does not charge for deleting by age (S3 User Guide, "Lifecycle expiration").

The one-year column is a ceiling: the disk is full before then.

## Premises checked (2026-12-23)

| Premise | Result | Source |
|---|---|---|
| Nothing in `src/model/` has to change | Holds. `build()` takes `stage_dir` and decides reuse itself | `src/model/build.py` (`build`), `src/model/stage.py` (`_current`) |
| A reused stage gives the same tables wherever the archive copy sits | Holds. The staged files carry the snapshot id and `receipts/date=…/<file>`, no folder path. On the real archive (4,015 boards), a stage made at one path from the boards before 2026-12-09 01:40 UTC, copied and reused at another path with the boards to 2026-12-10, gave the same tables and the same `load()` as a from-scratch build. It restaged 4 of 87 day folders. Run twice: 3.0 s of staging against 49.2 s, then 2.6 s against 38.1 s | `src/model/rules.py` (`load_raw`, `load_receipts`, `per_board`); two scratch runs on the Mac, 2026-12-23, the second by the main session |
| `staging_seconds` still measures right with downloaded markers in the folder | Holds. It takes the newest marker written since the build began; downloaded markers are older. The figures above are its own | `src/nightly/measure.py`; the same runs |
| Who reads the manifest's `build` or `stage_reused` | Nobody. The publisher and the recorder read `build_id`, `tables` and `code.model_fingerprint`; `scripts/nightly_check.py` reads `archive`, `tables`, `code`, `build_id`. New fields break no reader, so `manifest_version` stays 1 | search of `src/`, `scripts/`, `tests/` |
| The pointer's manifest on the first night after the deploy names no stage | Holds: no manifest has such a field today. That night must build from scratch and not fail (Task 2 tests it) | `src/nightly/output.py` (`manifest`) |
| The publisher and the recorder accept the new builds | Holds: the model's fingerprint does not move (`646e2ef5…`, this checkout's and the newest nights'). Neither stack needs a deploy | `publisher.source.check_code`; `model.stage.fingerprint()` run today |
| The deployed function's code is this checkout's | Holds as far as logs show: `src/nightly/` has the fingerprint the nights of December logged (`4615061e…`). The live function was not read | `nightly.output.CODE_SHA256` run today |
| When S3 deletes an object "after 3 days" | At the first midnight UTC after three full days: a stage of 01:40 on day 1 goes at 00:00 on day 5. The next night reads it on day 2; three failed nights in a row lose it. S3 may delete late | S3 User Guide, "Lifecycle rules: Based on an object's age" |
| Listing `stages/` needs no new permission | Holds: `ListTheModelBucket` covers the whole bucket | `model-stack/template.yaml` |
| When a from-scratch night passes 900 s | About mid-June 2027 on a straight line through the 30 nights (3.8 s more each night). About 20 May for a night as slow as 2026-12-21, 13% above the line. A guess | the table under "Sizing" |
| When the disk fills | About 28 May 2027 (50 MB more each night, 2,406 of 10,257 MB on 2026-12-22). Temp files pass the design's 5 GB line in early March 2027. A guess | the same table |

## Design and code: what this plan settles

1. **A fault in the stage never costs the night, and never passes unseen.** The design calls a missing stage harmless: the build then prepares every day. This plan keeps that and adds an alert.
   - Last night's stage cannot be read (a failed download, a wrong size, a listing that is not the one the manifest gives, a stage that has expired): the night builds from scratch.
   - Tonight's stage cannot be written: the manifest names no stage.
   - Either way the tables, the manifest and the pointer go out as usual. Then the run logs its summary, sends the failure ping with the reason in place of the success ping, and raises. The site is fresh and the email arrives.
   - It heals by itself: a from-scratch night writes a whole stage of its own, so the next night has one to read.
   - A night whose pointer names no stage at all (the first after the deploy, or after a stage that could not be written) builds from scratch with no alert.
2. **Order of the uploads:** stage, tables, manifest, pointer. A manifest never names a stage that is not whole.
3. **Old stages expire by age,** as the design has it: one lifecycle rule on `stages/`, 3 days. The function gets no permission to delete there. The rule's prefix is what keeps it off `models/` and `latest.json`, so a test pins the whole rule and the agent reads the live rule after the deploy.
4. **`{"restage": true}` reads no stage at all.** With an empty stage folder every day is staged, so the call to `build()` stays the same every night and the design's `restage=True` is not passed. The run still writes its own stage. `{"drill": true}` wins if both are given. It is needed after a change of Python version or processor, which the build's own check does not see: the comparison with the Mac then has to be against a from-scratch build.
5. **The night says what it reused.** Without this, a night that quietly rebuilt every day would look normal. The summary gains `stage: {"read", "reused", "staged", "objects", "bytes", "faults"}` and the seconds `stage_download` and `stage_upload`. The manifest gains `stage` (what this build wrote: `prefix`, `objects`, `bytes`, `listing_sha256`, or null), and under `build` the real `stage_reused`, `stage_read` and `stage_days`. Days are day folders, boards and receipts counted apart.
6. **Uploads run 16 at a time,** as the downloads do. Six uploads took 0.3 s on the first run; 283 one after another would take about 14 s, and 1,823 about 90 s.
7. **Known limits.** Once a from-scratch night no longer fits in 900 s, a lost stage, a new DuckDB version or any change to `src/model/` leaves the function unable to build. By the straight lines above that is at most a few weeks before the disk is full anyway, so the step after has to come first.
8. **The rules after this build** stay as they are since 2026-12-23 (`nightly-model.md`, "Sizing", the paragraph that starts "Lambda's own `REPORT` line"; `operations.md`, "The summary line"): 450 s, 300 s with the copy the largest step, temp files 5 GB, memory 2,400 MB. The older rule, "past 300 s with staging the largest", ended that day.

## Owner-run steps

Every run by hand ends before 01:30 UTC (03:30 in Israel in winter) or starts after 02:30. The function runs one build at a time, and a scheduled event that cannot start within 60 s is dropped, so a hand run still going at 01:40 costs that night. The site publish reads the model at 02:00 and the record at 02:20.

| # | Step | Task | Cost | Go point |
|---|---|---|---|---|
| 1 | Deploy: `sh scripts/deploy_nightly.sh ENABLED`, in a terminal window. Press Enter at the address prompt | 3 | under 1 cent | the merge is pushed, CI is green, and the agent has noted the pointer's build id |
| 2 | The drill: `{"drill": true}`. Only the model build's check goes red and its email arrives. This also proves that Enter kept the right address | 3 | under 1 cent | the agent has read the live expiry rule and says so |
| 3 | First run by hand, `{}`: builds from scratch (about 4 minutes) and writes the first stage. It clears the drill's red | 3 | about 1 cent | after 2 |
| 4 | Second run by hand, `{}`, started at least 3 minutes after the next quarter hour so that a new board is in: reuses the stage | 3 | about 1 cent | the agent has read run 3 and says so |
| 5 | The way back, only if the proof shows a difference (Task 3) | 3 | under 1 cent | the agent reports the difference |

**The change set in step 1** should list these as Modify, none with a replacement: the bucket (its lifecycle only), the function, its role, the nightly schedule and the schedule's role. The last two appear on any change to the function, though nothing in them changes ([alarms-plan.md](alarms-plan.md), the deviation on Task 4, step 5). Whether a rebuilt DuckDB layer also shows as a new version is not known. Anything replaced or removed, or any line not named here: stop before confirming and ask.

The coding agent does the read-only parts: the pointer, the live expiry rule, the log, `sh scripts/sync.sh`, `scripts/nightly_check.py`, and the first scheduled night.

## Parallel work

None. Both code tasks edit `scripts/mutation_check.py`, and the second uses the first.

## Global Constraints

- `src/model/`, `src/timeline/load.py`, `counting.py`, `rates.py` and `record.py` are not edited, and nothing wraps, patches or assigns to anything in them, even at run time. `git diff main -- <those files>` is empty at every commit. What the function needs to know about the stage it reads from the files the stage writes.
- The archive bucket's permissions do not change. The function never calls data.gov.il.
- Every upload under `stages/` is write-once (`put_new`). No stage is ever written by two runs.
- `stages/` expires after 3 days, by the lifecycle rule. `models/` keeps 30 days, deleted by the function, unchanged.
- The function's sizes, schedule, retries, 1 GB DuckDB limit and 2 threads do not change.
- `src/nightly/` imports nothing from `collector`.
- Tests write only under `tmp_path`; no task reads the real archive. Nothing else runs from a checkout while its mutation check runs.
- Implementers and reviewers never call `gh`, `git push`, `aws` or `sam`, and return document text in their reports.

## Review Focus

1. **The first night after the deploy**, when the pointer's manifest names no stage: builds from scratch, success ping. → Task 2, `test_a_pointer_that_names_no_stage_means_from_scratch`
2. **A day that grew after it was staged** (every night, today's and yesterday's folders): staged again, never reused stale. → Task 2, `test_the_second_night_reuses_the_stage`
3. **A stage made by other model code or another DuckDB:** nothing reused, right tables, and the summary shows `reused` 0. → Task 2, `test_a_stage_of_other_model_code_is_not_reused`
4. **A stage that expired during failed nights, or a download that breaks midway:** the model is right and published, the email comes, the next night is normal. → Task 2, `test_a_stage_that_cannot_be_read_costs_an_email_not_the_night`
5. **A run stopped between its stage upload and the pointer:** its stage is never read. → Task 2, `test_a_stage_no_pointer_names_is_never_read`

## Files

| File | Responsibility | Task |
|---|---|---|
| Create `src/nightly/stages.py`, `tests/test_nightly_stages.py` | the stage in the bucket: its manifest entry, upload, download | 1 |
| Modify `src/nightly/measure.py`, `tests/test_nightly_measure.py` | `stage_days` | 1 |
| Modify `model-stack/template.yaml`, `tests/test_model_stack.py` | the permission on `stages/*` and its expiry | 1 |
| Modify `src/nightly/output.py`, `tests/test_nightly_output.py` | `manifest` with the stage | 2 |
| Modify `src/nightly/handler.py`, `tests/test_nightly_handler.py`, `tests/nightly_helpers.py` | the night with the stage; the `restage` event; faults | 2 |
| Modify `scripts/mutation_check.py` | new entries | 1, 2 |
| Documents | see Task 3 | 3 |

### Task 0: Before the build starts (main session)

- [ ] **Step 1:** Check every premise above again, and the two dates against the newest nights. A step after chosen meanwhile reopens the whole plan.
- [ ] **Step 2:** A fresh Opus reviewer reads the parts changed since the first review: "Design and code" 1, 3 and 7, the change set, Tasks 1 and 2, the way back.

### Task 1: The stage in the bucket (Opus)

**Files:** create `src/nightly/stages.py`, `tests/test_nightly_stages.py`; modify `src/nightly/measure.py`, `model-stack/template.yaml`, their tests, `scripts/mutation_check.py`.

**Interfaces**
- Consumes: `nightly.archive.Listing`, `copy`, `DOWNLOAD_WORKERS`; `nightly.bucket.Bucket`, `Item`; `nightly.output.pointer_build_id`; `model.stage.MARKER`.
- Produces, in `nightly.stages`:
  - `STAGES = "stages/"`, `class StageError(Exception)`
  - `entry(build_id: str, stage_dir: Path) -> dict`: `{"prefix": "stages/<build id>/", "objects", "bytes", "listing_sha256"}` of every file under `stage_dir`, keyed prefix + relative path, the digest by `Listing.sha256`
  - `upload(models: Bucket, build_id: str, stage_dir: Path, workers: int = DOWNLOAD_WORKERS) -> None`
  - `fetch(models: Bucket, manifest: dict | None, stage_dir: Path) -> str | None`: the build id whose stage now sits in `stage_dir`, or `None` when there is no manifest or its `stage` is missing or null. When it raises, `stage_dir` does not exist
- Produces in `nightly.measure`: `stage_days(stage_dir: Path, started: float) -> tuple[int, int]`, (reused, staged): markers older than `started`, and the rest.
- Produces in the template: one statement after `DeleteOldBuilds`, Sid `KeepTheStages`, `Action: [s3:GetObject, s3:PutObject]`, resource `${ModelBucket.Arn}/stages/*`; one lifecycle rule after the present one, `Id: expire-stages`, `Status: Enabled`, `Prefix: stages/`, `ExpirationInDays: 3`. The six existing statements stay as they are.

`fetch` downloads with `archive.copy` into `stage_dir.with_name("kept")`, then renames the build's folder there to `stage_dir`; on any error it removes `kept`. `archive.py` does not change. In `measure.py` both functions read the markers through one helper, so that `stage_dir.rglob(MARKER)` occurs once: an existing mutation entry breaks it by its text.

- [ ] **Step 1: Write the failing tests.** `test_nightly_stages.py`, with a stage of four small files in two day folders:
  - `test_a_stage_comes_back_as_it_was`: after `upload` and `fetch` into another folder, the same relative paths and bytes; `fetch` returns the build id; every write is a `put_new` under `stages/<id>/`.
  - `test_the_entry_describes_the_files`: the four fields equal figures worked out by hand from the files.
  - `test_nothing_named_reads_nothing`, for `None`, a manifest with no `stage`, and `stage` null: returns `None`, `models.ops == []`, no stage folder.
  - `test_a_stage_that_is_not_what_was_written_is_refused`, for one object gone, all gone, one more, one of another size: `StageError` giving objects and bytes on both sides; no `download` in `models.ops`; no stage folder.
  - `test_an_entry_that_is_not_this_builds_is_refused`, for a prefix under `models/`, another build's prefix, an entry that is not an object, no digest: `StageError`, `models.ops == []`.
  - `test_a_short_download_is_refused` (`models.short`): `CopyError`; neither `stage_dir` nor `kept` exists.
  - `test_a_stage_already_there_is_never_replaced`: `ConditionFailed`, the object as it was.
  - `test_uploads_run_at_once`: two uploads meet at a `threading.Barrier(2, timeout=5)`, as the copy's test does.

  `test_nightly_measure.py`: `test_stage_days_counts_the_markers`: markers at `started - 60`, `- 1`, `+ 3` and a newer `rows.parquet` give `(2, 1)`; an empty or missing folder gives `(0, 0)`.

  `test_model_stack.py`: `PERMISSIONS` gains the statement; the lifecycle assertion in `test_the_bucket_is_private_encrypted_and_unversioned` becomes the exact list of two rules, and its docstring says so; `test_nothing_may_delete_the_pointer` does not change.
- [ ] **Step 2: Watch them fail.** `.venv/bin/python -m pytest tests/test_nightly_stages.py tests/test_nightly_measure.py tests/test_model_stack.py -o addopts="" -q` → an import error and failures.
- [ ] **Step 3: Implement.** Correct the template's comment that names "this one rule".
- [ ] **Step 4: Watch them pass.** Same command, the whole suite, and `cfn-lint --regions il-central-1 -- model-stack/template.yaml`, clean.
- [ ] **Step 5: Mutation entries**, each run and caught:
  - `src/nightly/stages.py`, a new target `NIGHTLY_STAGES`: the listing not compared; another build's prefix accepted; the build id left out of the keys; one upload at a time; a failed upload ignored; a broken download left in place.
  - `src/nightly/measure.py`: every marker counted as reused.
  - `model-stack/template.yaml`: the expiry's prefix dropped (it would delete the models and the pointer); its prefix `models/`; the rule removed; the new statement widened to the whole bucket.

  The existing entry "model stack: lifecycle rule removed" takes out the whole `LifecycleConfiguration` head and would leave a stray list item; change it to remove the unfinished-uploads rule alone. Rerun every entry of the two existing files.
- [ ] **Step 6: Commit.** `q35: the stage in the model bucket: named, uploaded, downloaded, expired after 3 days`

### Task 2: The night with the stage (Opus)

**Files:** modify `src/nightly/handler.py`, `src/nightly/output.py` (`manifest`), `tests/nightly_helpers.py`, `tests/test_nightly_handler.py`, `tests/test_nightly_output.py`, `scripts/mutation_check.py`.

**Interfaces**
- Consumes: Task 1.
- Produces:
  - `output.manifest(…, measured: dict, stage: dict | None = None, read: str | None = None, days: tuple[int, int] = (0, 0)) -> bytes`. A tenth top-level key, `stage` (Task 1's `entry`, or null). `build` becomes `{"memory_limit", "threads", "stage_reused": days[0] > 0, "stage_read": read, "stage_days": {"reused": days[0], "staged": days[1]}}`.
  - `parse_event(event) -> str`: `"drill"`, `"restage"` (only an exact `true`) or `"build"`.
  - The summary and seconds of "Design and code", 5. Both new seconds are always there. `stage_download` covers listing and download, and is in the manifest's `measured` too. `objects` and `bytes` are what was written, 0 when it was not.
  - `faults`: a list of texts, `"not read: <type>: <reason>"` and `"not written: <type>: <reason>"`; empty on a good night. With any, `run()` logs the summary line, then raises `StageError("the model was built and published, but its stage has a fault: <the texts, joined by '; '>")` in place of the success ping, so its present `except` sends `/fail`.
- The night's order: read the pointer, list the archive, copy it, `fetch` (skipped in `restage` mode), build, upload stage, tables, manifest, move the pointer, clean up `models/`. Only `fetch` and the stage's upload are caught, each on its own, for `Exception`.

- [ ] **Step 1: Write the failing tests.** `fake_build` now also writes `raw/date=2026-10-31/rows.parquet` and `marker.json` into `stage_dir`, replacing what is there, with the marker's time set 1 s ahead by `os.utime`: a file system whose clock moves in steps of a few milliseconds could otherwise show it as older than the build's start. `earlier_build` takes `stage: bool = False` and, when true, writes a stage and names it. Then:
  - `test_the_second_night_reuses_the_stage`, with the real build: night 1 on `small_archive`; one more board and receipt on 31 October; night 2 a day later. `summary["stage"]["read"]` is night 1's id, `reused == 2`, `staged == 2`; the manifest's `stage_reused` is true; the uploaded tables equal a direct from-scratch build of the grown archive (`compare_tables` and `compare_load` both `[]`).
  - `test_a_pointer_that_names_no_stage_means_from_scratch`: `read` is `None`, `reused == 0`, `faults == []`, the pointer moves, the success ping, the new manifest names a stage.
  - `test_a_stage_of_other_model_code_is_not_reused`, with the real build: the fingerprint in every stored marker replaced by 64 zeros (same size); `reused == 0`, `staged == 4`, tables equal the direct build's.
  - `test_a_stage_that_cannot_be_read_costs_an_email_not_the_night`, with the real build, for all of its objects gone, one gone, and a failed download: `StageError`; the pointer names tonight's build; tables equal the direct build's; the last ping is `/fail` with "not read" and the reason, and there is no success ping; the summary line is in the log; the next night reads tonight's stage and sends a success.
  - `test_a_stage_that_cannot_be_written_costs_an_email_not_the_night`: the second stage upload fails; `StageError` with "not written"; the pointer names tonight's build, whose manifest has `stage` null; the next night builds from scratch with no fault.
  - `test_a_stage_no_pointer_names_is_never_read`: a night that fails on its manifest upload leaves a stage; the next night reads the pointer's.
  - `test_restage_reads_no_stage`: no `list` or `download` on `stages/`; the build's keyword arguments are exactly a normal night's; its own stage is uploaded and named.
  - Extended: `test_parse_event` (`{"restage": true}`, `"true"`, both flags → `"drill"`); `test_tables_then_manifest_then_pointer` (the stage's puts first, in any order among themselves); `test_a_failed_upload_leaves_the_pointer_as_it_was` (its list of writes starts with the stage's); `test_the_summary_has_every_figure`, `test_a_night_builds_uploads_and_moves_the_pointer` and `SECONDS`; `test_the_manifest_records_the_build`.
- [ ] **Step 2: Watch them fail.** `.venv/bin/python -m pytest tests/test_nightly_handler.py tests/test_nightly_output.py -o addopts="" -q`
- [ ] **Step 3: Implement.** Also correct the module docstring and the manifest's comment that every night is from scratch.
- [ ] **Step 4: Watch them pass.** Same command, then the whole suite: the publisher's, recorder's and comparison's tests use this `run()` too.
- [ ] **Step 5: Mutation entries**, on `src/nightly/handler.py` unless named: `restage` still reads the stage; the stage uploaded after the pointer; the stage not uploaded; a stage that cannot be read stops the night; a stage that cannot be written stops the night; a fault sent as a success; a stage named though its upload failed; `restage` wins over `drill`; in `output.py`, `stage_reused` always false. Rerun the existing entries of both files; "pointer moved before the tables", "a failed upload ignored" and "tables uploaded from the wrong folder" break lines near this change.
- [ ] **Step 6: Commit.** `q35: the night reads last night's stage, says how many days it reused, and writes its own`

### Task 3: Documents, review, deploy and proof (main session and owner)

- [ ] **Step 1: Documents**, written as built and not yet live:
  - `docs/nightly-model.md`: section 2 (option (b) built, a fault in the stage, `restage` as built); "What one night does"; the manifest's fields; section 5's permissions; "Tests and mutation checks"; "Cost", with this plan's table.
  - `docs/operations.md`, "Nightly model build": the numbered steps; the stage's failure email and that the next night heals it; `{"restage": true}` and when to use it (after a change of Python version or processor, before the comparison); the summary's new fields.
  - `docs/README.md`: a line for this plan.
- [ ] **Step 2: The whole suite** in the foreground, then the full mutation check: every entry caught.
- [ ] **Step 3: One whole-branch review** by a fresh Fable reviewer who has not seen the reasoning; findings checked against their source; one fix wave.
- [ ] **Step 4: Merge and push** on the owner's go; CI green. Read `latest.json` and note its build id: the way back needs it.
- [ ] **Step 5 (owner):** deploy, by "Owner-run steps" 1. The agent then reads the live rule (`aws s3api get-bucket-lifecycle-configuration`): two rules, the 3-day one on `stages/` only. Anything else: stop.
- [ ] **Step 6 (owner):** the drill, then the first run. The agent reads the first run's line: `stage.read` null, `reused` 0, `faults` empty, `stage.objects` = 3 x days of boards + 2 x days of receipts, `pointer` moved.
- [ ] **Step 7 (owner):** the second run. Expected: `stage.read` is the first run's id, `staged` 2 or a few more, `reused` all the rest, a total well under the first run's.
- [ ] **Step 8: the proof.** `sh scripts/sync.sh`, then `PYTHONPATH=src .venv/bin/python scripts/nightly_check.py --bucket <ModelBucketName> --work <a new folder>`. Expected: exit 0, the second run's build id, and `identical: columns, rows, load(), progress.json`. Exit 2 means it could not compare: sync again and rerun, with another new folder. Exit 1 with a traceback is an error in the check, not a difference: read it first. The work folder's `record.log` holds the record's count and is never published.
- [ ] **Step 9, only if the proof shows a difference: the way back, before 01:30 UTC,** because the site publish reads the pointer at 02:00.
  1. The owner points `latest.json` back at the build noted in step 4, by copying that build's `manifest.json` over it. They are the same bytes, and builds are kept 30 days.
  2. The owner deploys the code from before the merge: `git worktree add --detach <a new folder> <the commit before the merge>`, then `sh <that folder>/scripts/deploy_nightly.sh ENABLED`. It builds from scratch every night, as today. That template has no rule on `stages/`, so the stages left behind (at most about 0.6 GB, 2 cents a month) are deleted by hand.
- [ ] **Step 10: the first scheduled night.** `stage.read` names the last build, `staged` at most 4 in a normal night, `faults` empty, `pointer` moved, a start and a success on the check. After five days `stages/` holds three or four stages.
- [ ] **Step 11: documents, live.** `nightly-model.md`: the status line, "The short answer" ("Start from an empty disk every night, for now"), the proof under "The frozen record", and the first figures under "Sizing". `operations.md`: the live date, and the sentence that says the stage waits. `data-model.md`, "Nightly run", if its words no longer fit. `README.md:59`, the monthly figure, if the measured one differs.

## Deviations

## Question for the owner

**Build this now, when a night passes 300 s, or not before the step after is designed?**

Recommended: not before the step after is designed. Keep this plan ready.

- **Why.** The nights are far from the limit (the longest so far is 252 s of 900). What ends this function first, on the figures so far, is its disk, in late May 2027, and this change does nothing for the disk. The step after is a design due by about March. It decides whether this plan is still wanted. More memory would use less disk (on a four-times archive on the Mac, temp files fell from 3.3 to 1.8 GB with three times the DuckDB memory), and then the time limit comes first and this plan is what helps. A machine whose disk lasts between nights would replace it.
- **What changes under that answer.** The rule "a night past 300 s calls for this build" goes, since it would fire in early January for little gain. In its place: design the step after by the end of February, or sooner if a night passes 450 s.
- **If now:** nights drop to about 95 s and the bill by about 8 cents a month. The cost is a second thing to keep right every night, and a deploy with a drill and two runs by hand.
- **If at 300 s, as the design says:** the same, around 1 to 10 January.

**Answer, 2026-12-23:** wait. The step after is designed first, by the end of February 2027, or sooner if a night passes 450 s.
