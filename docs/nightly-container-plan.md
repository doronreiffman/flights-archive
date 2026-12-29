# The nightly model build as a container task (q37) Implementation Plan

> **For agentic workers:** execute with the subagent-driven-development skill (or inline), task by task. Steps use checkboxes (`- [ ]`). Any implementer or reviewer may argue against a rule in this plan, the spec or the project's files: name the rule, why it is wrong here and what to do instead, and keep following it until the owner decides.

**Grade (quoted from the design):** "production for one person's portfolio project. That means cheap and boring: tested code, a mutation check (the code is broken on purpose and a test must fail), a fresh review before anything ships, and no part without a one-sentence reason."

**Goal:** The nightly model build runs as a scheduled container task on AWS, proven beside today's function and then put in its place, so that a full temporary disk no longer ends it in May 2027.

**In plain words.** Today AWS runs the build as a function, and a function's disk cannot grow any further. A container is the same program packed in one file, the image, with its own Python and libraries. AWS starts it once a night on a machine it looks after, with a disk that can grow. The build itself does not change by a line. What is new is the packing, a small program that starts the build and stops it when it takes too long, the AWS parts around it, and two scripts. Until the switch, the new job writes to a bucket of its own, the trial bucket, and cannot touch the model the site reads.

**Architecture:** One new module, `src/nightly/task.py`, reads the environment, asks ECS (the AWS service that starts tasks) which task it is, sets two timers and calls `run()` in `src/nightly/handler.py` unchanged. The image, two templates and their settings sit in `model-task-stack/`. `scripts/deploy_task.sh` builds the image on the Mac, pushes it and deploys; `scripts/run_task.sh` starts one run by hand.

**Tech stack:** Python 3.13.18, DuckDB 1.5.6, boto3 1.43.119, pytest 9.2.0, cfn-lint 1.58.0, AWS SAM CLI 1.170.0, AWS CLI 2.34.9, Docker client 29.5.0 with Colima 0.10.1 (Colima runs the small Linux machine Docker needs on a Mac), POSIX `sh`. Read on this Mac on 2026-12-25. Nothing is added to it.

**Spec:** [nightly-container.md](nightly-container.md) at 96570cf, approved by the owner on 2026-12-25 with its four recommended answers. Executors read it whole; its words win over any paraphrase here, except where "What this plan decided" says otherwise.

**Status:** written 2026-12-25 by an agent (Opus 5.6), and reviewed the same day by a fresh one (Opus 5.6: ready after fixes; six Important findings and eight Minor, all folded in). Approved by the owner on 2026-12-25, to be built with a fresh agent for each task, a review after each and a whole-branch review at the end. On trial since 2026-12-28; it was decided that day that the task will not take over, so Tasks 11 and 12 will not be done ([nightly-container.md](nightly-container.md)).

**Cost (the design's):** both jobs side by side about $0.90 a month, of which the task about $0.47; the task alone after that. One run by hand is about 1.5 cents.

## What each merge changes

| Merge | What is in it | What it changes in AWS |
|---|---|---|
| M1, after Task 9 | Tasks 2 to 8 together: the module, the image, the templates, the scripts, the documents | Nothing. Nothing is deployed by a merge |
| M2, after Task 10 | The trial's figures in the design, and the run limit if they move it | Nothing until the next deploy |
| M3, after Task 11 | Documents and template comments that the switch made true | Nothing: comments and documents |
| M4, two commits in Task 12 | The old function leaves the repository | Nothing until the owner's two deploys |

Every push, merge, deploy and AWS write waits for the owner's go. Before every push the whole suite runs once in one process.

## Premises checked (2026-12-25)

| Premise | Result | Source |
|---|---|---|
| The design is the approved one and nothing of it is built | True: `main` at 96570cf, clean | `git log`, `git status` |
| Baseline | 3,833 tests collected, 1,719 mutation entries, the four frozen timeline files equal tag `record-v1` | `pytest --collect-only`, `len(MUTATIONS)`, `git diff --quiet` |
| This Mac | 8 GB of memory and swapping, 9 GB of disk free; Colima stopped, its machine set to 2 processors and 2 GiB; `docker buildx` not installed | main session, 2026-12-25 |
| Colima shares the home folder with its machine, and nothing under `/private/tmp` | The home folder: "Colima default behaviour: $HOME is mounted as writable". The rest follows from its empty `mounts` list | Colima's own settings file |
| `docker build` works without buildx | Docker falls back to its older builder with a warning; "will be removed in a future release", and no release is named. UNVERIFIED on this Mac: Task 1 | docs.docker.com/engine/deprecated |
| The base image | `python:3.13.18-slim-trixie` (Debian 13), digest `sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f`, the same as `3.13-slim-trixie`; its arm64 part is 43.4 MB packed and says `PYTHON_VERSION=3.13.18` | Docker Hub's registry, the `docker-content-digest` header and the image's settings |
| boto3 finds the region by itself in a container | **False.** With only `AWS_REGION` set, or nothing, it uses us-east-1; with `AWS_DEFAULT_REGION`, il-central-1 | tried here with boto3 1.43.119 |
| The CloudFormation types and properties used in Task 4 exist in il-central-1 | True: a sketch of both templates passes cfn-lint for that region, and a misspelt property fails it | cfn-lint 1.58.0 |
| `sam deploy` takes a template with no function | Its code (v1.170.0) reads any template and asks for no function or transform. UNVERIFIED in use: Task 10, Step 2 | `deploy_context.py`, `package_context.py` on GitHub |
| A declined change set ends `sam deploy` with exit 0 | True: it returns, so a script cannot read "no" from the exit code | the same file |
| An EventBridge rule can write to a log group of any name | True, by a resource policy on the log group: "If you use a different naming policy ... adjust the resource ARN accordingly". No role on the target. A missing policy fails silently | EventBridge's page on resource-based policies |
| The role that fetches the image can be held to one repository | All but one call: AWS's own policies give `ecr:GetAuthorizationToken`, the login, on `*` | ECS's page on the execution role |
| A task's log stream is `prefix/container/task id` | True | ECS, `LogConfiguration` |
| ECS waits 30 seconds between SIGTERM and the kill; up to 120 can be set | True | ECS, `ContainerDefinition`, `stopTimeout` |
| Dependabot moves a pin by digest | It moves tag and digest together, and the digest alone when the same tag was rebuilt. UNVERIFIED in use: the first month's pull request | `docker/update_checker.rb`, dependabot-core |
| GitHub's arm64 machine can be a second job | True: `ubuntu-24.04-arm`, free for public repositories, Docker in its software list. UNVERIFIED for this repository: Task 9, Step 3 | GitHub's runner page, `partner-runner-images` |
| The timer stops the real build at once | True on this Mac: stopped at 22 moments of `model.build.build()` on 4,015 boards, the error was out of `build()` within 0.08 s each time | tried here, DuckDB 1.5.6 |
| It stops any DuckDB statement at once | **False.** The error comes at once, but closing the connection can wait for the statement's running part: 0.6 to 5 s for some, past 28 s for a join without an equality | tried here |
| A stop during the copy from S3 is quick | **False.** `copy()` first finishes every download already queued: 60 of 60 in a trial. The whole copy took 28.9 to 34.7 s a night from 11 to 22 December | tried here; `src/nightly/archive.py`; [nightly-model.md](nightly-model.md) |
| A change of a bucket's `DeletionPolicy` alone makes a change set | **Not surely.** `ResourceChange` can name it, but AWS says CloudFormation "won't recognize some template changes as an update, such as changes to a deletion policy", and advises a changed `Metadata` beside it: Task 12, Step 1 does so | CloudFormation, `ResourceChange`; its troubleshooting page |
| A task's start-up, speed, memory and disk; this account's Fargate quota | UNVERIFIED | Task 10, Steps 3 to 7 |

## Owner-run steps

No implementer or reviewer runs these. Each is a stop.

| Step | What it is | Task | Cost | Where | Go point |
|---|---|---|---|---|---|
| 1 | Let the session start Colima twice: to try the image before anything is built, and to check the finished one. Up to 2 GiB of memory and about 3 GB of disk while it runs | 1, and the end of 3 | $0 | this Mac | Before anything is built |
| 2 | The push of the build branch, then M1 | 9 | $0 | the session, after `gh auth status` shows `doronreiffman` | Two goes: the branch, then `main` |
| 3 | A healthchecks.io check, the first deploy, the drill, the measured run, the comparison, the two stops | 10 | under 10 cents in all | the owner's terminal, the AWS console once | Each on its own |
| 4 | The schedule on, still on the trial bucket; five clean nights | 10 | about 1.5 cents a night, 47 cents a month until the switch | the owner's terminal | After every check of step 3 is good |
| 5 | The switch, and the morning after | 11 | about 1.5 cents | the owner's terminal | Only after the forecast model's public test has started |
| 6 | The old function's removal: two deploys | 12 | $0; it saves nothing, since a switched-off function costs nothing | the owner's terminal | After 30 clean nights of the task |
| 7 | The pushes of M2, M3 and M4 | 10, 11, 12 | $0 | the session | Each on its own go |

## Parallel work

- Task 1 comes first and alone. If this Mac cannot build the image, the rest of the plan changes.
- Wave 1: Task 2 on the build branch `q37-task`, Task 3 in a worktree. They share only `scripts/mutation_check.py`; each adds its own block, Task 3's below Task 2's.
- Then Task 4 alone: its tests read Task 2's constants, and it edits the CI file Task 3 edits.
- Wave 2: Task 5 on the build branch, Task 6 in a worktree. They share only `scripts/mutation_check.py`.
- Tasks 7 to 12 run in order. At most two builders at once, and none while the image is being built: this Mac is short of memory, and a mutation run cut off by slowness counts as caught.
- After each join: the stale check and the whole suite. A worktree has no `.venv/`; its builder uses the main checkout's by absolute path.

## Global Constraints

- **The frozen record.** No task edits `src/model/`, `src/timeline/load.py`, `counting.py`, `rates.py` or `record.py`; no code or test wraps, patches or assigns to anything in them. A task that needs a change there stops and reports.
- **`run()` stays as it is, and nothing live changes.** Until Task 11, at every commit `git diff main -- template.yaml site-template.yaml samconfig.toml model-stack publish-stack record-stack src/model src/collector src/publisher src/recorder src/timeline src/nightly/archive.py src/nightly/bucket.py src/nightly/handler.py src/nightly/measure.py src/nightly/output.py src/requirements.txt requirements-dev.txt scripts/deploy_nightly.sh scripts/deploy_publish.sh scripts/deploy_record.sh scripts/nightly_check.py` prints nothing. Task 2 adds the test that the task calls that `run()` and that `build()`.
- **The nights the forecast's rehearsal counts are not touched.** Before the switch the task has no permission on the live model bucket, and neither the function nor the two later jobs are deployed.
- **Outside the repository.** No implementer or reviewer runs `docker`, `colima`, `aws`, `sam deploy` or `gh`, or pushes. The main session runs Docker only on the owner's go. Nobody deletes anything of Colima's but the container and image a step here made.
- **Values, exact:** stack `flights-archive-model-task`; 2 processors (`2048`), 4 GB (`4096`), arm64, the default 20 GiB disk (not set); `cron(40 1 * * ? *)`; retries 2 within 300 s; `LIMIT_SECONDS` 1080 and the hard stop 60 s later; logs kept 30 days; the newest five images; the trial bucket emptied after 7 days.
- **Secrets:** no ping address, token or email address in the repository, in a template, or on a screen. Tests use `https://hc-ping.com/abc`.
- **Tests** write under `tmp_path` only and read no `data/`. A test that stops a real DuckDB statement never uses a join without an equality or a bare `range()` sum: closing those can take many seconds.
- **The cycle.** Every implementer task: write the named tests; see them fail for the missing name; implement; run them, then `.venv/bin/python scripts/run_suite.py`, green; add the mutation entries, each in `COLLECTOR_MUTATIONS` under the target constant its task names; run `.venv/bin/python scripts/run_mutations.py <files touched>`, every entry CAUGHT; commit exactly the files named; then a fresh Opus reviewer reads the diff. Each break leaves its file readable, and the test named with it is the one that fails.
- **Coverage command,** unchanged: `PYTHONPATH=src .venv/bin/pytest --cov=collector --cov=model --cov=nightly --cov=timeline --cov=publisher --cov=recorder --cov-fail-under=95`.
- **Documents here are public:** plain words, no em dashes, "I" and "my call" only for what the owner decided.

## Review Focus

1. **ECS's address for "which task am I" does not answer, or answers oddly.** Expected: the night builds all the same, under a random id, with memory given as 0, and a warning in the log. Tests: `test_a_metadata_address_that_fails_never_stops_the_night` (Task 2).
2. **A stop arrives at an awkward moment:** during the start ping, during the failure ping, after the success ping. Expected: one failure ping with its reason at most, and a finished night stays finished. Tests: the four `test_..._stop_...` of Task 2.
3. **A stop during the copy.** Expected: still a failure ping with its reason, after the queued downloads end. Tests: `test_a_stop_during_the_copy_is_still_reported` (Task 2), and the 120 seconds ECS is told to wait (Task 4).
4. **After the switch, a deploy that forgets it is live** would send the night back to the trial bucket, and the site would show an old model. Expected: the script refuses unless both the schedule's state and the bucket are given. The wrong one of two right words is caught too: a deploy that would change the bucket, or a first one with `LIVE`, asks for the word again. Tests: `test_both_words_are_always_given`, `test_a_change_of_bucket_is_asked_twice` (Task 5).
5. **`RunTask` answers "accepted" with a list of failures and exit 0.** Expected: `run_task.sh` says that nothing started and why, and exits 1. Test: `test_an_accepted_call_that_started_nothing` (Task 6).

## Files

| File | Responsibility | Task |
|---|---|---|
| `src/nightly/task.py` | One run as a container task: environment, id, timers, exit code | 2 |
| `model-task-stack/Dockerfile`, `requirements.txt`; `.dockerignore` | The image, its two pins, and what Docker may see of the checkout | 3 |
| `scripts/image_check.sh` | Proves a built image: the drill, its files, its user, its processor | 3 |
| `.github/workflows/ci.yml`, `.github/dependabot.yml` | The arm64 job; the monthly pull request for the base image | 3, 4 |
| `model-task-stack/base.yaml` | What must exist before a task can: the image store and the trial bucket | 4 |
| `model-task-stack/template.yaml`, `samconfig.toml` | The task, its schedule, network, roles, log and stopped-task rule | 4 |
| `scripts/deploy_task.sh` | Build, push and deploy | 5 |
| `scripts/run_task.sh` | One run by hand, the drill, a run with a short limit | 6 |
| `tests/test_nightly_task.py`, `test_model_task_image.py`, `test_image_check.py`, `test_model_task_stack.py`, `test_deploy_task.py`, `test_run_task.py` | One for each part | 2 to 6 |

## What this plan decided

1. **Two small stacks, not one** (Question 1). The image store and the trial bucket go in `flights-archive-model-task-base`, everything else in `flights-archive-model-task`. A task definition needs an image, an image needs a store, so with one stack its first deploy would need a template that can leave half of itself out, for good. The trial bucket also leaves later without a change set on the live job.
2. **The first deploy's order**, inside one command: the base stack, the image, the ping address, the task's stack. Every later deploy runs the same order; a base stack with no change passes without a question.
3. **`sam deploy`, without `sam build`.** It shows the change set and asks, as the other scripts do; `aws cloudformation deploy` cannot ask. There is no code for SAM to pack. If it refuses a template with no function (Task 10, Step 2), the script makes the change set with `aws cloudformation deploy --no-execute-changeset`, shows it, asks, and executes it: a change to Task 5 with its own review.
4. **The registry login.** The token goes from `aws ecr get-login-password` into a shell variable and through a pipe into `docker login --password-stdin`: never an argument, never printed. Docker keeps it in its settings file, so the script logs out on every exit.
5. **The digest is read from the image store**, `aws ecr list-images` filtered by the commit's tag, not from Docker's output. An empty answer means "not there yet". So the same question decides whether to build at all, and a second deploy of a commit needs no Docker.
6. **The ping address** is the parameter `/flights-archive-model-task/healthcheck-url`. Whether there is one to keep is asked with `aws ssm describe-parameters`, which never returns a value.
7. **The metadata address:** one try, 5 seconds. No answer costs only the link between a build and its log, so it never fails the night.
8. **The region is given to the task** (`AWS_DEFAULT_REGION`). The design's list of settings leaves it out, and without it every S3 call would go to the wrong region.
9. **A stop counts only between the start ping and the end's ping, and only the first one.** Outside that window a signal is noted and nothing is raised, so a timer cannot turn a finished night into a failure or cut a failure ping short.
10. **ECS is told to wait 120 seconds after SIGTERM,** not the default 30: a stop during the copy needs up to about 35.
11. **The time-limit proof uses 90 seconds, not "a few".** A few seconds would land in the copy; 90 lands in the build, where the open question is whether DuckDB on Linux stops.
12. **Stopped tasks are written to the task's own log group,** by one rule on this cluster and one resource policy held to that group. Every stop is written, clean ones too: they carry the start-up times the trial needs.
13. **Two clean-up rules in the image store:** the newest five tagged images, and untagged parts after a day. Some builders push an image in several parts, which would count against five.
14. **Dependabot is held to Python 3.13** (it ignores minor and major versions), since the Mac, CI and the other functions run 3.13. It looks in `/model-task-stack` once a month.
15. **The switch deploys the image the trial proved,** from the trial's own commit. The design has one image a commit, so a deploy from a newer `main` would put an image live that no night has run.
16. **`scripts/nightly_check.py` stays unchanged.** Its lines call the bucket's side "lambda" whichever job built it; the text beside its output says so.
17. **No script for the side-by-side nights:** one read-only command (Task 10, Step 8).
18. **When a retried start is late.** The schedule may retry for 5 minutes, and the limit counts from the program's start. Such a night can end after 02:00 without failing. It is accepted: the pointer still moves, and the site shows the day before's model for a day.

---

### Task 1: Can this Mac build the image, and does the image build the model? (main session, on the owner's go)

The riskiest unknown and the cheapest check. Nothing is committed. Work in a new folder under the home folder, outside the checkout (`TRY` below).

- [x] **Step 1: Room.** `df -h ~` shows 6 GB free or more; less, and the owner frees space first. Then `colima start`, and `docker version`: note the engine's version and that its architecture is arm64. `docker system df` shows what Colima already holds.
- [x] **Step 2: Build.** Write the three files of Task 3 (`Dockerfile`, `requirements.txt`, `.dockerignore`) into a scratch clone of the repository in `TRY`, and there run `docker build -f model-task-stack/Dockerfile -t flights-archive-model-task:try .`. Good: it ends with an image. Note the seconds, `docker image ls` (the design guessed under 0.5 GB) and the free space.
- [x] **Step 3: The drill inside it.** The new module does not exist yet, so `run()` is called directly: `docker run --rm --network none --entrypoint python flights-archive-model-task:try -c 'import datetime as d; from nightly.handler import *; from nightly.bucket import MemoryBucket as B; run(Config("a","m"), B(), B(), Runtime("try",0,lambda: 0.0), lambda: d.datetime.now(d.timezone.utc), ping, mode="drill")'`. Good: the last line is `nightly.handler.DrillError: alert drill: nothing was read or written`, exit 1.
- [x] **Step 4: One real build inside it,** with no network and the local archive read only: `docker run --name flights-try --network none -v "$PWD/data":/data:ro --entrypoint python flights-archive-model-task:try -m model.build --raw /data/raw --receipts /data/receipts --out /tmp/w/out --stage /tmp/w/stage --temp-dir /tmp/w/temp`, from the checkout's root. Good: on the archive synced to 10 December, 4,015 snapshots, 96,314 observations, 25,038 flights and 4,166 receipts, the counts this Mac gives.
- [x] **Step 5: The same rows.** `docker cp flights-try:/tmp/w/out TRY/container`; build the same archive on the Mac into `TRY/mac` with `python -m model.build` (its own `--stage` and `--temp-dir` in `TRY`); compare with `compare_tables(Path("TRY/container"), Path("TRY/mac"), names=("container", "mac"))` from `scripts/tagged_check.py`. Good: an empty list.
- [x] **Step 6: Put back.** `docker rm flights-try`, `docker rmi flights-archive-model-task:try`, `colima stop`, the folder `TRY` removed. Record the figures under "Deviations".

**If it fails.** A build refused for lack of buildx: ask the owner for `brew install docker-buildx`. A build killed for memory (exit 137): ask for `colima stop` and `colima start --memory 3`. The Mac's free space under 4 GB at any point: stop. If none of these is enough, stop the plan: who builds the image is then the owner's to decide again.

### Task 2: The module that runs one night as a task (Opus; wave 1)

**Files:** Create `src/nightly/task.py`, `tests/test_nightly_task.py`. Modify `scripts/mutation_check.py`.

**Interfaces**
- Consumes, unchanged, from `nightly.handler`: `Config.from_env`, `Runtime(request_id, memory_mb, seconds_left)`, `run(cfg, archive, models, runtime, clock, pinger, mode)`, `ping(url, message)`; `nightly.archive.DOWNLOAD_WORKERS`; `nightly.bucket.S3Bucket`.
- Produces:
  - `LIMIT_SECONDS = 1080`, `HARD_STOP_AFTER = 60`, `METADATA_SECONDS = 5`.
  - `class Stopped(Exception)`: an `Exception`, since `run()` reports nothing else.
  - `class Stop(limit: float, hard_after: float = HARD_STOP_AFTER)`, a context manager with `reason: str | None` and `armed: bool`. Entering answers SIGALRM and SIGTERM, starts `signal.setitimer(ITIMER_REAL, limit)` and `faulthandler.dump_traceback_later(limit + hard_after, exit=True, file=2)`. Leaving puts both old signal handlers back and cancels both timers: a hard stop left armed would end the test run. The first signal sets `reason` and, when `armed`, raises `Stopped(reason)`; later ones do nothing. Reasons, exact: `f"stopped at the {limit / 60:g}-minute limit"` and `"stopped by ECS (SIGTERM)"`.
  - `class Reporter(stop, ping=handler.ping)`, called `(url, message)`: the first call is the start ping, after which it arms `stop`, or raises `Stopped` if a signal came meanwhile; every later call disarms first, and one to `/fail` gets `f"{stop.reason}: "` in front when there is a reason the message does not already hold.
  - `limit_seconds(env) -> int`: 1080 when `LIMIT_SECONDS` is absent; `ValueError` naming it unless it is a whole number of 1 or more.
  - `this_task(env, fetch) -> tuple[str, int]`: the last part of `TaskARN` and `Limits["Memory"]`, from `ECS_CONTAINER_METADATA_URI_V4` + `/task`. `fetch(url, timeout) -> dict` reads JSON over HTTP.
  - `main(argv, env, *, run=handler.run, buckets=s3_buckets, fetch=fetch_json) -> int`: 0 or 1. `--drill` is the one argument. It sends the root logger to standard output, logs `task <id>, <memory> MB, limit <n> s` first (the trial reads the start-up time from that line), and logs a traceback on a failure. `seconds_left` is the limit minus the seconds since `main` began. `python -m nightly.task` calls it.
  - `s3_buckets(cfg) -> tuple[Bucket, Bucket]`: the archive's, then the models', on one client made as `handler()` makes it, with `retries={"mode": "legacy"}` written out. That is boto3's default today; in `standard` mode a stop that lands in an S3 call is retried and lost (tried 2026-12-25).

**Tests**
- [x] `test_the_constants`: 1080 and 60. `test_limit_seconds`: `{}` gives 1080, `"90"` gives 90; `"0"`, `"-5"`, `"18m"` and `""` raise.
- [x] `test_the_tasks_id_and_memory_come_from_the_metadata_address`: for `http://169.254.170.2/v4/abc`, the address asked is `http://169.254.170.2/v4/abc/task`; an ARN ending `task/c/0123456789abcdef0123456789abcdef` and memory 4096 give exactly those two.
- [x] `test_a_metadata_address_that_fails_never_stops_the_night`: an `OSError`, a body that is not JSON, no `TaskARN`, a `TaskARN` that is not text, no `Limits`: a 32-character hex id where the ARN is missing, 0 where the memory is, one warning each. `test_outside_ecs_the_id_is_random`: two calls differ, `fetch` is never called.
- [x] `test_the_limit_stops_a_build_and_says_so`: `run()` on `nightly_helpers`' small archive with a stand-in build that sleeps in short steps, `Stop(0.3)`: the pings are the start and one `/fail`, exactly `Stopped: stopped at the 0.005-minute limit` (`run()` writes the error's name in front); the models bucket is empty.
- [x] `test_a_duckdb_statement_is_stopped`: the stand-in build runs `COPY (SELECT hash(range) h, range r FROM range(10000000) ORDER BY h)` into `tmp_path`, `memory_limit` 500MB, 2 threads, the connection closed in a `finally`: `/fail` is exactly the reason, `: `, and `RuntimeError: Query interrupted`. No time under 10 s is asserted.
- [x] `test_sigterm_is_a_failure_with_its_reason`; `test_only_the_first_stop_counts` (SIGTERM sent from inside the `/fail` ping: still one `/fail`, the first reason); `test_a_stop_after_the_success_ping_changes_nothing` (the summary is returned); `test_a_stop_during_the_start_ping_ends_the_night` (`Stopped`, `archive.ops == []`, the start ping alone: the email then comes within the hour, as for any start with no end).
- [x] `test_a_stop_during_the_copy_is_still_reported`: a `MemoryBucket` of 200 small objects whose downloads each take 50 ms, `Stop(0.2)`; `/fail` carries the reason.
- [x] `test_a_stop_inside_an_s3_call_is_not_retried_away`: `s3_buckets`' client against a local server that answers a write after 1 s, the limit at 0.5 s: the call raises within the second, the reason is in the message, and the server never sees a second request.
- [x] `test_an_ordinary_failure_keeps_its_own_words`: `/fail` is `ValueError: stop`, nothing in front.
- [x] `test_leaving_puts_signals_and_timers_back`: both handlers as before, `signal.getitimer` at 0, and a recording stand-in for `faulthandler` saw `(1140, exit=True, file=2)` and then the cancel.
- [x] `test_the_hard_stop_ends_a_program_that_answers_nothing`: a child Python that blocks SIGALRM and enters `Stop(0.5, hard_after=0.5)`: exit 1 within 20 s, `Timeout (` and `most recent call first` on standard error.
- [x] `test_main_builds_and_returns_0`: the real build on the small archive, through a `run` that only moves the work folder under `tmp_path`: the summary is one line of standard output, its build id ends `-01234567`, its memory size is 4096, `seconds_left` is between 0 and 1080. `test_main_drill`: 1, both buckets' `ops` empty. `test_main_failure`: 1, with `Traceback` in the output. `test_main_refuses_an_unknown_argument`: exit 2, nothing pinged.
- [x] `test_it_runs_as_a_program`: `python -m nightly.task --drill` in a child process with two made-up bucket names, `HOME`, `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` under `tmp_path`, `AWS_EC2_METADATA_DISABLED=true` and no other AWS setting (boto3 would otherwise pick up this Mac's default account, and the tests' network guard does not reach a child): exit 1, `alert drill: nothing was read or written` on standard output.
- [x] `test_the_task_calls_the_proven_run_and_build`: `main`'s default `run` is `nightly.handler.run`, whose default `build` is `model.build.build`; the source of `task.py` assigns to no attribute of an imported module and uses no `setattr`.

- [x] **Implement, then the cycle.**
- [x] **Mutation entries,** `NIGHTLY_TASK = ("src/nightly/task.py", ["tests/test_nightly_task.py"])`: "task: the reason left out of the failure"; "task: Stopped not an Exception"; "task: SIGTERM not answered"; "task: no limit set"; "task: a second stop raises too"; "task: a stop raises after the end"; "task: a stop during the start ping forgotten"; "task: a reason given to an ordinary failure"; "task: the metadata's error stops the night"; "task: the metadata's path left out"; "task: the id is the cluster's"; "task: a limit of 0 accepted"; "task: the limit not read from the environment"; "task: the hard stop at the limit itself"; "task: the hard stop does not end the program"; "task: the hard stop left armed"; "task: the signals not put back"; "task: exit 0 after a failure"; "task: --drill builds"; "task: the log not on standard output"; "task: no traceback"; "task: seconds left never fall"; "task: the two buckets swapped"; "task: S3 calls retried in standard mode".
- [x] **Commit:** `q37: the nightly build as a program of its own: a limit, a hard stop, a reason in the failure ping; run() unchanged`. Then the review.

### Task 3: The image, its check, CI's arm64 job and Dependabot (Opus; wave 1, worktree)

**Files:** Create `model-task-stack/Dockerfile`, `model-task-stack/requirements.txt`, `.dockerignore`, `scripts/image_check.sh`, `.github/dependabot.yml`, `tests/test_model_task_image.py`, `tests/test_image_check.py`. Modify `.github/workflows/ci.yml`, `scripts/mutation_check.py`.

**Interfaces, produced**
- The Dockerfile, built from the repository's root with `-f`. Its instructions, exact; comments are the implementer's:

  ```dockerfile
  FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f
  COPY model-task-stack/requirements.txt /opt/requirements.txt
  RUN pip install --no-cache-dir -r /opt/requirements.txt && useradd --create-home nightly
  COPY src/model /app/model
  COPY src/nightly /app/nightly
  WORKDIR /app
  USER nightly
  ENTRYPOINT ["python", "-m", "nightly.task"]
  ```

- `requirements.txt`: `duckdb==1.5.6`, `boto3==1.43.119`. `.dockerignore`: `*`, `!src/model`, `!src/nightly`, `!model-task-stack/requirements.txt`, `**/__pycache__`, `**/*.pyc`, `**/.DS_Store`, in that order. It sits at the root: Docker's older builder reads it nowhere else.
- `sh scripts/image_check.sh <image>`: exit 0 only when the image is `arm64`; its user's id is not 0; the files under `/app`, compiled ones left out, are exactly `git ls-files src/model src/nightly`; and `docker run --rm --network none -e ARCHIVE_BUCKET=drill-archive -e MODEL_BUCKET=drill-models <image> --drill` exits 1 and prints `alert drill: nothing was read or written`. Otherwise it names what is wrong and exits 1.
- CI's second job, `image`, on `ubuntu-24.04-arm`: checkout, `docker build -f model-task-stack/Dockerfile -t flights-archive-model-task .`, `sh scripts/image_check.sh flights-archive-model-task`. The first job is unchanged.
- `dependabot.yml`: version 2, one entry: `docker`, `/model-task-stack`, `monthly`, ignoring `version-update:semver-minor` and `version-update:semver-major` of `python`.

**Tests**
- [x] `test_model_task_image.py`: `test_the_base_is_pinned_by_version_and_digest` (one `FROM`, `python:3.13.<n>-slim-trixie@sha256:<64 hex>`); `test_only_the_builds_code_goes_in` (the three `COPY` lines, no `ADD`); `test_it_runs_the_module_as_a_plain_user` (`USER nightly` after the last `RUN`, the entry point in its list form, or SIGTERM would reach a shell); `test_no_line_needs_buildkit` (no `# syntax`, `--mount`, `--chmod`, `<<`); `test_the_pins_are_what_the_mac_and_ci_install` (equal to `requirements-dev.txt`'s DuckDB line and `src/requirements.txt`'s boto3 line); `test_docker_sees_the_builds_code_alone` (the seven lines, exact); `test_the_build_imports_only_what_the_image_holds` (every import in `src/nightly` and `src/model` that names a folder of `src/` names one of the two); `test_ci_builds_and_checks_the_image_on_arm64` (the job's machine and its two commands; no `docker push`, no `aws`; `contents: read`); `test_dependabot_moves_the_base_image_once_a_month`.
- [x] `test_image_check.py`, with a fake `docker` first on the `PATH` in a small committed checkout, as `tests/test_deploy_nightly.py` fakes `aws`: a good image passes; the wrong processor, user id 0, a file too many, a file missing, a drill that exits 0, a drill without its line, and no argument each exit 1 and say which.

- [x] **Implement, then the cycle.**
- [x] **Mutation entries.** The text an entry breaks holds neither the patch number nor the digest (`python:3.13.` and `-trixie@sha256:` are safe): `mutation_check.py` stops on an entry whose text is not in the file exactly once, so Dependabot's monthly pull request would fail CI. The same holds for the tests' expected values. On `IMAGE_RECIPE`, `IMAGE_PINS`, `IMAGE_CONTEXT`, `IMAGE_CI`, `IMAGE_BUMPS` (the five files, each caught by `tests/test_model_task_image.py`): "image: no digest"; "image: Python 3.14"; "image: runs as root"; "image: a shell in front of the program"; "image: the whole of src/ goes in"; "image: another DuckDB"; "image: another boto3"; "image: the whole checkout sent to Docker"; "image: compiled files let in"; "image: CI's job not on arm64"; "image: CI does not check the image"; "image: Dependabot moves to 3.14"; "image: Dependabot every day". On `IMAGE_CHECK = ("scripts/image_check.sh", ["tests/test_image_check.py"])`: "image check: any exit of the drill accepted"; "image check: the drill's line not needed"; "image check: root accepted"; "image check: files not compared"; "image check: any processor accepted".
- [x] **Commit:** `q37: the build's image, pinned by digest; its check; CI builds it on arm64; Dependabot proposes a newer base once a month`. Then the review.
- [x] **After the join with Task 2 (main session, on Task 1's go):** `colima start`, the build and `sh scripts/image_check.sh` on this Mac, `colima stop`. Good: exit 0. This is the first real run of the module in its image.

### Task 4: The two stacks (Opus)

**Files:** Create `model-task-stack/base.yaml`, `template.yaml`, `samconfig.toml`, `tests/test_model_task_stack.py`. Modify `.github/workflows/ci.yml` (the cfn-lint line gains both templates), `scripts/mutation_check.py`.

**Interfaces**
- Consumes: `nightly.task.LIMIT_SECONDS`, `HARD_STOP_AFTER`; `start_seconds` from `tests/test_publish_stack.py`; `PERMISSIONS` from `tests/test_model_stack.py`.
- Produces, `base.yaml` (stack `flights-archive-model-task-base`):

| Resource | Type | Settings |
|---|---|---|
| `Images` | `AWS::ECR::Repository` | `RepositoryName: flights-archive-model-task`, `ImageTagMutability: IMMUTABLE`, a lifecycle policy with the two rules of decision 13; the tagged rule needs `tagPatternList: ["*"]`, which ECR demands and cfn-lint does not |
| `TrialBucket` | `AWS::S3::Bucket` | private, `BucketOwnerEnforced`, `AES256`; one rule: everything expires after 7 days, unfinished uploads after 1 |

  Outputs `RepositoryUri`, `TrialBucketName`.
- Produces, `template.yaml` (stack `flights-archive-model-task`), no `Transform`. Parameters `ArchiveBucketName`; `ModelBucketName` (`^flights-archive-(model-modelbucket|model-task-base-trialbucket)-[a-z0-9]+$`); `ImageUri` (the repository's address, `@sha256:` and 64 hex characters); `ScheduleState` (default `DISABLED`).

| Resource | Type | Settings |
|---|---|---|
| `Cluster` | `AWS::ECS::Cluster` | none |
| `Vpc`, `SubnetA`, `SubnetB`, `Gateway`, `GatewayAttachment`, `Routes`, `WayOut`, `RoutesA`, `RoutesB` | the `AWS::EC2::` types `VPC`, `Subnet` (2), `InternetGateway`, `VPCGatewayAttachment`, `RouteTable`, `Route`, `SubnetRouteTableAssociation` (2) | `10.37.0.0/24`; two `/28` subnets in the first two zones; one way out, `0.0.0.0/0` by the gateway, with `DependsOn: GatewayAttachment` (AWS lists such a route as needing it; cfn-lint does not) |
| `Firewall` | `AWS::EC2::SecurityGroup` | no inbound rule; one outbound: TCP 443 to `0.0.0.0/0` |
| `NightlyLogs` | `AWS::Logs::LogGroup` | `/${AWS::StackName}/nightly`, 30 days |
| `TaskRole` | `AWS::IAM::Role` | the function's six statements, `ModelBucketName` in place of the function's own bucket; trusted by `ecs-tasks.amazonaws.com` for this account only |
| `ExecutionRole` | `AWS::IAM::Role` | `ecr:GetAuthorizationToken` on `*`; the three fetch calls on the one repository; `logs:CreateLogStream` and `logs:PutLogEvents` on the one group; `ssm:GetParameters` on the one parameter |
| `TaskDefinition` | `AWS::ECS::TaskDefinition` | the sizes; family the stack's name; one container, `nightly`; `ARCHIVE_BUCKET`, `MODEL_BUCKET`, `AWS_DEFAULT_REGION`, `LIMIT_SECONDS: "1080"`; the secret `HEALTHCHECK_URL`; `StopTimeout: 120`; `awslogs` with the prefix `task` |
| `ScheduleRole` | `AWS::IAM::Role` | `ecs:RunTask` on the family, held to the cluster; `iam:PassRole` on the two roles, held to `ecs-tasks.amazonaws.com` |
| `NightlySchedule` | `AWS::Scheduler::Schedule` | the cron, no flexible window, 2 retries in 300 s, `FARGATE`, one task, both subnets, the firewall, a public address |
| `StoppedTasks` | `AWS::Events::Rule` | source `aws.ecs`, `ECS Task State Change`, this cluster, `lastStatus` `STOPPED`; target the log group, no role |
| `StoppedTasksMayWrite` | `AWS::Logs::ResourcePolicy` | `events.amazonaws.com` and `delivery.logs.amazonaws.com`, the two log calls, this group alone |

  Outputs `ClusterName`, `TaskDefinitionArn`, `SubnetIds` (joined by a comma), `SecurityGroupId`, `LogGroupName`, `ModelBucketName`. Nothing imported or exported.
- `samconfig.toml`: `publish-stack/samconfig.toml`'s shape with this stack's name.

**Tests**
- [x] `test_only_the_expected_resources` (both templates); `test_the_images_cannot_be_replaced_and_five_are_kept` (`tagStatus` `tagged` with `tagPatternList` `["*"]`; `untagged` with neither list); `test_the_trial_bucket_is_private_and_empties_itself`.
- [x] `test_the_sizes`: `2048`, `4096`, `ARM64`, `FARGATE`, no `EphemeralStorage`, `StopTimeout` 120.
- [x] `test_the_task_may_do_what_the_function_may`: the six statements equal the function's once both buckets are written alike, and none names another bucket or the live one by name.
- [x] `test_the_execution_role_is_held_to_one_of_each`: only the login is on `*`; the parameter it may read is the one the secret names.
- [x] `test_the_schedule_starts_this_task_on_this_cluster_alone`; `test_the_schedule_retries_the_start_only` (2 and 300); `test_runs_daily_at_01_40_utc`; `test_the_schedule_starts_switched_off`.
- [x] `test_the_way_out_waits_for_the_gateway`: `WayOut` depends on `GatewayAttachment`.
- [x] `test_nothing_can_reach_the_task`: no `SecurityGroupIngress` anywhere, one outbound rule, port 443.
- [x] `test_the_ping_address_is_in_no_setting`: `HEALTHCHECK_URL` only under `Secrets`; no parameter of the template takes it.
- [x] `test_the_environment`: exactly the four names; the region is the stack's.
- [x] `test_the_limit_is_the_modules`: the template's `LIMIT_SECONDS` equals `nightly.task.LIMIT_SECONDS`.
- [x] `test_the_two_later_jobs_start_after_the_hard_stop`: 01:40 plus the limit plus `HARD_STOP_AFTER` is at or before the starts read from the publish and record templates, 02:00 and 02:20; with the limit at 1200 it is not. The function's own two tests in `test_publish_stack.py` and `test_record_stack.py` stay until Task 12: until then both jobs must end in time.
- [x] `test_a_stopped_task_is_written_to_the_tasks_log`: the rule's pattern, its target without a role, and the policy's one resource, the same group.
- [x] `test_the_outputs`; `test_the_folders_samconfig_names_the_task_stack`; `test_ci_lints_every_template`: CI's cfn-lint line names each `*.yaml` template in the repository.

- [x] **Implement, then the cycle,** and `.venv/bin/cfn-lint --regions il-central-1 -- template.yaml site-template.yaml model-stack/template.yaml publish-stack/template.yaml record-stack/template.yaml model-task-stack/base.yaml model-task-stack/template.yaml`: no output.
- [x] **Mutation entries,** on `TASK_BASE`, `TASK_STACK` and `TASK_SAMCONFIG`, each caught by `tests/test_model_task_stack.py`: "task base: tags can be moved"; "task base: one image kept"; "task base: the tagged rule without its pattern"; "task base: parts of images never expire"; "task base: the trial bucket public"; "task base: the trial bucket keeps everything"; "task stack: memory 8192"; "task stack: x86"; "task stack: 30 seconds after SIGTERM"; "task stack: a write on the archive"; "task stack: delete on the pointer"; "task stack: every image store readable"; "task stack: every parameter readable"; "task stack: any task may be started"; "task stack: any role may be handed on"; "task stack: runs at 01:30"; "task stack: no retry of the start"; "task stack: schedule on by default"; "task stack: the way out does not wait for the gateway"; "task stack: an inbound rule"; "task stack: every port out"; "task stack: the ping address a plain setting"; "task stack: no region"; "task stack: limit 1200"; "task stack: no public address"; "task stack: running tasks written too"; "task stack: any log group writable by events"; "task samconfig: another stack".
- [x] **Commit:** `q37: two stacks for the task: the image store and the trial bucket, then the task, its schedule, network, roles and log`. Then the review, which reads the roles against the design's sections 1 and 5.

### Task 5: The deploy script (Opus; wave 2)

**Files:** Create `scripts/deploy_task.sh`, `tests/test_deploy_task.py`. Modify `scripts/mutation_check.py`.

**Interfaces**
- Consumes: both templates' parameters and outputs (Task 4); `scripts/image_check.sh` (Task 3); from `tests/test_deploy_nightly.py`: `GIT`, `clean_env`, `drained`, `echo_on`, `wait_for`.
- Produces: `sh scripts/deploy_task.sh DISABLED|ENABLED TRIAL|LIVE`. After `scripts/deploy_nightly.sh`: the same identity, clean-tree, samconfig and echo-off rules, in the same words, each refusal ending "nothing deployed". The order:
  1. The two words, `samconfig.toml`'s stack name, a clean tree, the commit (`git rev-parse HEAD`), the identity.
  2. Read only: the base stack's `RepositoryUri`, if there is one; whether the store has an image tagged with the commit (`aws ecr list-images ... --filter tagStatus=TAGGED`). When it has none, `docker version` must answer and say `arm64`, else "start Colima first (colima start)". For `LIVE`, `ModelBucketName` from `flights-archive-model`, its prefix checked. The task stack's own `ModelBucketName` output, if there is one: when the word given would change it, the script says from which bucket to which, and what that means ("the site will read this task's model" or "the site will no longer read this task's model"), and goes on only when the word is typed again. (Changed 2026-12-27: a first `LIVE` asks too; Deviations.)
  3. Whether the ping parameter exists; the prompt, `healthchecks.io ping address for the model task check:`, with `(Enter keeps the current one)` only when it does.
  4. The clean tree again, and the commit still the same.
  5. `sam deploy` of `base.yaml`, named by `--stack-name`, with `--confirm-changeset --no-fail-on-empty-changeset`. Then its outputs, which must be this account's `flights-archive-model-task` repository and, for `TRIAL`, a `flights-archive-model-task-base-trialbucket-` bucket. No outputs (a declined first change set) is a refusal.
  6. Only when the image is not there: `docker build` from the root, tagged with the commit; `image_check.sh`, before the push since a pushed tag cannot be replaced; login, push, and the digest read back. `docker logout` runs on every exit after a login, in the one exit trap that also turns echo back on.
  7. The parameter, only when an address was typed: `SecureString`, `--overwrite`.
  8. The commit, the image's digest and the bucket, printed in one line for the record. Then `sam deploy` of `template.yaml`: `ArchiveBucketName`, `ModelBucketName`, `ImageUri=<repository>@<digest>`, `ScheduleState`, `--capabilities CAPABILITY_IAM --resolve-s3 --confirm-changeset --no-fail-on-empty-changeset`.

**Tests** (fakes for `aws`, `sam` and `docker` that log every call; a committed copy of what the script reads)
- [x] `test_a_first_deploy_in_its_order`: the whole list of calls, exact. `test_an_image_already_there_is_not_built`: no `docker` call at all, not even `version`.
- [x] `test_both_words_are_always_given`: none, one, either misspelt, the two swapped, a third: refused, no call made.
- [x] `test_live_takes_the_live_bucket` and `test_trial_takes_the_trial_bucket`: the one `ModelBucketName` passed, and each with an output of another name refused.
- [x] `test_a_change_of_bucket_is_asked_twice`: `LIVE` on a stack that has the trial bucket, and `TRIAL` on one that has the live bucket: both names are printed; the word typed again goes on, Enter or any other word deploys nothing. The same word as deployed, and a first deploy, ask nothing more. (Changed 2026-12-27: a first `LIVE` asks too; Deviations.)
- [x] `test_docker_not_running_deploys_nothing`; `test_an_engine_of_another_processor_deploys_nothing`; `test_an_image_that_fails_its_check_is_not_pushed`; `test_a_declined_first_base_stack_deploys_nothing`.
- [x] `test_the_token_is_on_no_command_line_and_never_printed`; `test_docker_is_logged_out_after_a_failed_push`; `test_a_failed_token_logs_in_nowhere`.
- [x] `test_the_task_names_the_image_by_its_digest`; `test_a_digest_that_is_none_deploys_nothing` (empty after a push, or not 64 hex characters).
- [x] `test_the_parameter_is_written_only_when_typed`; `test_enter_keeps_the_address`; `test_enter_with_nothing_to_keep_deploys_nothing`; `test_a_wrong_address_deploys_nothing`; `test_the_address_is_never_printed`.
- [x] `test_a_commit_made_while_the_prompt_waits_deploys_nothing`; and `test_deploy_nightly.py`'s cases for another account, another samconfig, a changed, staged or new file, no git checkout, a start from another folder, and its four at a terminal, by the same names.

- [x] **Implement, then the cycle.**
- [x] **Mutation entries,** `DEPLOY_TASK = ("scripts/deploy_task.sh", ["tests/test_deploy_task.py"])`; `TASK_SAMCONFIG`'s test set gains `tests/test_deploy_task.py`. The entries of `DEPLOY_NIGHTLY` that have a counterpart here, renamed "deploy task: ...", and: "deploy task: the bucket's word not needed"; "deploy task: a change of bucket not asked"; "deploy task: LIVE given the trial bucket"; "deploy task: any live bucket accepted"; "deploy task: an image there built again"; "deploy task: Docker not asked first"; "deploy task: any processor accepted"; "deploy task: the image not checked before the push"; "deploy task: the image named by its tag"; "deploy task: any digest accepted"; "deploy task: the token as an argument"; "deploy task: no logout"; "deploy task: the parameter not encrypted"; "deploy task: an empty address written"; "deploy task: the commit not compared again"; "deploy task: the task's stack before the image"; "deploy task: a base stack without outputs accepted".
- [x] **Commit:** `q37: the task's deploy script: both words always given, the image built once a commit and named by its digest, no token printed`. Then the review.

### Task 6: One run by hand (Opus; wave 2, worktree)

**Files:** Create `scripts/run_task.sh`, `tests/test_run_task.py`. Modify `scripts/mutation_check.py`.

**Interfaces**
- Consumes: the task stack's outputs.
- Produces: `sh scripts/run_task.sh [--drill | --limit SECONDS]`. It checks the identity, reads the outputs, says which bucket the run will write (`ModelBucketName`), and calls `aws ecs run-task` with the schedule's own network settings. `--drill` passes the program's argument; `--limit` sets `LIMIT_SECONDS` for this run only (a whole number of 1 or more). It prints the task's id and the command that shows its log, says in one line when the task is running (`aws ecs wait tasks-running`), waits until the task has stopped (`aws ecs wait tasks-stopped`, which gives up after 10 minutes, so it is asked twice), then prints when the task was created, its image fetched, started and stopped, why it stopped, and its exit code: AWS shows a stopped task for one hour only. Exit 0 once a task ran, whatever its own exit; 1 when none started.

**Tests** (a fake `aws`): `test_a_plain_run` (every call, exact, no override); `test_the_drill` and `test_a_short_limit` (the override's JSON, exact); `test_an_accepted_call_that_started_nothing` (a failure's reason printed, exit 1, no wait); `test_another_account_starts_nothing`; `test_any_other_argument_starts_nothing` (`--limit` without a number, `0`, `9m`, both options); `test_no_stack_yet`; `test_a_wait_that_gives_up_is_asked_once_more`; `test_it_says_when_the_task_is_running` (before the wait for its end; a task that stopped before it ran goes on to the reason, not to an error); `test_the_bucket_is_named_first`.

- [x] **Implement, then the cycle.**
- [x] **Mutation entries,** `RUN_TASK = ("scripts/run_task.sh", ["tests/test_run_task.py"])`: "run task: identity not checked"; "run task: failures not read"; "run task: --drill builds"; "run task: the limit not passed"; "run task: a limit of 0 accepted"; "run task: any argument accepted"; "run task: no public address"; "run task: why it stopped not shown"; "run task: running not said"; "run task: the bucket not named".
- [x] **Commit:** `q37: a run by hand: the drill, a short limit, and what AWS says of the task once it has stopped`. Then the review.

### Task 7: Whole-branch review (Fable, main session)

- [x] A fresh reviewer reads `git diff main...q37-task` against the design and this plan: the roles, the stop logic, the scripts, the tests and the entries. It is asked in particular what could reach the live bucket before the switch, and what could leave a night silent.
- [x] Each finding is checked against its source. Fixes go to an Opus implementer with a scoped re-review.

### Task 8: The documents at M1 (main session)

- [x] `nightly-container.md`: the status line ("built, not deployed") and a short "As built" list: decisions 1, 8, 10, 11 and 13 above, and which of its "Unverified" items are settled.
- [x] `operations.md`: a section "Nightly model build as a task (built, not deployed)": the two scripts, what they need (Colima started for a new image, 6 GB free), the drill, going back, one line that Docker's older builder may one day go and `brew install docker-buildx` is then the answer, and that five pushes without a confirmed deploy could expire the image the live job uses. The cfn-lint line gains the two templates.
- [x] `nightly-model.md` ("What comes after") and `docs/README.md`: one line each. `README.md` and `operations.md`: the test and mutation counts, after Task 9, Step 1.

### Task 9: Verification and M1 (main session)

- [x] **Step 1:** the coverage command, whole, in one process: all pass, 95% or more. `scripts/run_mutations.py`, every entry CAUGHT: about 120 more than today's 1,719, which may add 10 to 15 minutes to CI's 38 (an estimate). cfn-lint silent. The "nothing live changes" diff empty, and `git diff --quiet record-v1 -- src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py` exits 0.
- [ ] **Step 2:** on the owner's go, push the branch `q37-task`.
- [ ] **Step 3:** CI green on it, the new arm64 job among them: its first run anywhere. Red for the machine or its Docker: fix it on the branch.
- [ ] **Step 4:** on the owner's go, merge to `main` and push. Dependabot starts reading its file from here and may open a pull request at once; it waits until after the trial.

## Deploy and prove: the owner's checklist

From a clean, pushed `main`, in a terminal window. Every AWS command is written out with `--profile flights-sam --region il-central-1` (without them it would use another account of this Mac), after `aws sts get-caller-identity --profile flights-sam` shows account 137953273942 and user doron-admin.

### Task 10: The trial, on the trial bucket (owner; figures by the main session)

- [ ] **Step 1: A healthchecks.io check** named for the model task, period 1 day, grace 1 hour. Cost: $0. Good: it has an address of its own, which goes nowhere but the prompt in Step 2. Otherwise: if the plan has no room for one more, stop here.
- [ ] **Step 2: The first deploy.** First note when the live model stack last changed: `aws cloudformation describe-stacks --stack-name flights-archive-model --query 'Stacks[0].LastUpdatedTime' --output text --profile flights-sam --region il-central-1`. Then `colima start`, and `sh scripts/deploy_task.sh DISABLED TRIAL`, and paste the new check's address once the script asks for it, not before: only then is it hidden. The second word is `TRIAL`; if the script asks you to type `LIVE` again, the word was wrong: press Enter, and nothing is deployed. It asks twice: first for the image store and the trial bucket, then, after building and pushing the image, for the task's own parts. Say yes only if every line is an addition (Add). Cost: under a cent. Then `colima stop`. Good: "Successfully created" twice, and the live model stack untouched: the first command gives the same time as before. Otherwise: a no to the first question leaves only an empty stack, which the next run uses: run the same command again. A no to the second ends without an error; the image and the address are kept, so run it again and press Enter at the address. If the script says that the image store gives no digest right after the push, run it again too, and paste the address again: the image is there by then, and nothing is built twice. If its last line says "may have changed", open the CloudFormation console. No such stack, or `REVIEW_IN_PROGRESS`: nothing was deployed there; run the command again. Any other status that ends in `IN_PROGRESS`: wait until it changes. `CREATE_COMPLETE`: run the command again. `ROLLBACK_COMPLETE`: as follows. A first deploy that failed leaves a stack in `ROLLBACK_COMPLETE`, which AWS will not update. Read its reason, delete that one stack in the console (never one without `-task` in its name), and deploy again. If the reason is that SAM wants a function in the template, stop: decision 3 has the way out.
- [ ] **Step 3: The drill.** `sh scripts/run_task.sh --drill`. Cost: under a cent. Good: its first line names the trial bucket (`flights-archive-model-task-base-trialbucket-...`); the task's exit code, in the script's last lines, is 1 (the script itself ends well); the new check red with "alert drill: nothing was read or written", its email in your inbox, every other check still green. "The task was not seen running" is no fault here: the drill is over in a second or two. Then look for AWS's own line on the stopped task: `aws logs tail /flights-archive-model-task/nightly --since 15m --profile flights-sam --region il-central-1` shows it beside the program's lines; how long it takes is not known yet, so look again after a few minutes. Otherwise: no such line, and the rule that writes it is at fault, which changes nothing else. A log line "healthcheck ping failed" gives its reason after it. An HTTP error: the address was pasted wrong, so deploy again and paste it again. A timeout, or a name that is not found: the network, so stop and show the session. The drill's own words in the log, but no red check and no such line: the address is not this check's, so paste it again too. An error that names a service-linked role: run `aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com --profile flights-sam`, then the drill again. Another check red means the wrong address was pasted; deploy again with the right one. No check red at all: read the reason the script printed. "CannotPull" points at the network or the image, "ResourceInitializationError" at the address or a role.
- [ ] **Step 4: The first measured run.** `sh scripts/run_task.sh`; its first line must name the trial bucket again. Note the time you started it. Cost: about 1.5 cents. Good: exit code 0, the check green, and a summary with a build id. It is the first look at a task's speed, memory and disk. The session writes down: the seconds from created to the first log line, `seconds`, `memory_mb`, `tmp_mb`. Otherwise: a run killed for memory says so in its reason ("OutOfMemory"); stop, since 4 GB was the design's assumption. A run past about 600 seconds: stop and compare its steps with the function's.
- [ ] **Step 5: The same model as the Mac's.** `sh scripts/sync.sh`, then `PYTHONPATH=src .venv/bin/python scripts/nightly_check.py --bucket <TrialBucketName> --work <a new folder>`. Cost: under a cent. It needs about 3 GB of free disk, with Colima stopped; delete the folder after. Good: "identical". It calls the task's side "lambda". Otherwise: any difference stops the trial; the output goes to the session.
- [ ] **Step 6: The two stops.** First `sh scripts/run_task.sh --limit 90`. Good: an email within a few minutes whose reason contains "stopped at the 1.5-minute limit". Then a plain `sh scripts/run_task.sh` to its end, which turns the check green again: healthchecks.io emails only when a check changes from green to red, so a second failure on a red check would arrive in silence. Then `sh scripts/run_task.sh` once more, and about 90 seconds after it prints that the task is running, stop that task in the AWS console (ECS, the cluster, Tasks, Stop). If it said the task was not seen running, the console shows whether it runs; a stopped one is listed only with the filter for the desired status set to Stopped, and for one hour. Good: an email whose reason contains "stopped by ECS (SIGTERM)". One more plain run clears the red. Cost: about 5 cents. Otherwise: no email at once but one within the hour means the program was killed before it could speak; the log shows where it stood, and the session looks before Step 8. In both cases the log group also holds AWS's own line on the stop, as it did in Step 3; no such line means the rule's permission is wrong, which changes nothing else.
- [ ] **Step 7: The run limit, set from what was measured** (main session). The gap is the time from 01:40:00 to the first log line, the longest seen; before the first scheduled night, take the longer of two times, created to the first log line or your start of `run_task.sh` to the first log line, plus 59 seconds. At 120 seconds or less, 1,080 stays. Longer: 1,200 minus the gap, rounded down to a whole minute, in the module and the template together, then a deploy. Look again after Step 8.
- [ ] **Step 8: Five nights side by side.** `sh scripts/deploy_task.sh ENABLED TRIAL` (Enter keeps the address). Say yes only if `NightlySchedule` is the one line, or, with a new image, `TaskDefinition` and what names it; if the script asks about a change of bucket, the word was wrong: answer nothing. From the commit of Step 2 there is no new image and no need for Colima; a commit since then means a new image, so Colima first and Step 5 again. Cost: about 1.5 cents a night. Each morning the session, read only, runs:

  ```sh
  for b in <TrialBucketName> <ModelBucketName>; do aws s3 cp --profile flights-sam --region il-central-1 "s3://$b/latest.json" - | python3 -c 'import json,sys; d=json.load(sys.stdin); a=d["archive"]; print(d["build_id"], a["receipts"]["newest_key"], a["raw"]["objects"], {t: e.get("rows") for t, e in d["tables"].items()})'; done
  ```

  Good, five nights in a row: a success ping, a total under the limit, and, when both lines name the same newest receipt, the same rows. A night on which they name different receipts counts if all else is good. After the fifth, Step 5 again. Otherwise: a night that failed, or rows that differ on the same receipt, starts the five again once its cause is known. The function writes the live model all along, so the site never notices.
- [ ] **Step 9 (main session): M2.** The figures, the comparison's output and the settled "Unverified" items go into `nightly-container.md`, with the commit and digest the five nights ran on: the switch deploys from that commit. The whole suite, then the push on the owner's go. The schedule stays on, on the trial bucket, until the switch.

### Task 11: The switch (owner; then the main session)

**Not before the forecast model's public test has started** (my call, 2026-12-25). In one sitting, with hours to spare before 01:40 UTC.

- [ ] **Step 1: The task takes the live bucket, with the image the five nights proved.** `main` has moved since, and every commit has an image of its own, so go to the commit of the last trial deploy first: `git switch --detach <commit>`, then `sh scripts/deploy_task.sh ENABLED LIVE`, which names both buckets and asks for the word `LIVE` again, then `git switch main`. Good: nothing is built, and the change set touches the task definition, the task's role and the schedule, nothing else, but for `ScheduleRole` as Modify without replacement, which is harmless (Deviations, Task 4).
- [ ] **Step 2: One run by hand,** `sh scripts/run_task.sh`; it must name the live bucket first. Cost: about 1.5 cents. Good: exit code 0 and `"pointer": "moved"`, so its permissions work there. Otherwise: `git switch --detach <commit>` again, then `sh scripts/deploy_task.sh ENABLED TRIAL`, which asks for the word `TRIAL` again and puts it back, then `git switch main`; the function still runs tonight.
- [ ] **Step 3: The function's schedule off.** `sh scripts/deploy_nightly.sh DISABLED`, Enter at the prompt. This stack holds the live bucket: say yes only to lines about the function, its layer and its schedule, all Modify or a replaced layer; if `ModelBucket` is listed, answer no. Then pause the function's check in healthchecks.io, or it will report a missing night tomorrow. In this order: a night on which both run is harmless, a night on which neither runs is not.
- [ ] **Step 4: The morning after.** Good: the live `latest.json` names a build whose last 8 characters begin a task's id in the log group; the site publish's and the record's checks are green; `nightly_check.py` on the live bucket says "identical". Otherwise: go back.
- [ ] **Going back,** at any time while the function exists and its disk still holds a night: `sh scripts/deploy_nightly.sh ENABLED`, then `sh scripts/deploy_task.sh DISABLED LIVE` from the commit of Step 1, so that nothing is built, then un-pause the function's check and pause the task's (un-pause it again at a second switch). No code changes. Cost: $0.
- [ ] **Step 5 (main session): M3.** What rested on "900 s, so it has ended by 01:55" now says the task's start, limit and hard stop: the comments in `publish-stack/template.yaml` and `record-stack/template.yaml`, `nightly-site.md` and `nightly-record.md` ("1. Trigger" in both). Also the status lines of `nightly-model.md` and `nightly-container.md`, the sections of `operations.md` and the build's line in `README.md`. Comments and documents only: `sam deploy` of either later stack would show no change.

### Task 12: The old function leaves (Opus, then the owner)

After 30 clean nights of the task on the live bucket. It is no way back once its disk is full, about May 2027. The design wants one deploy that shows removals only and no line for the bucket, and in the same change gives the bucket its keep rules. Those two cannot both hold: AWS lists a changed `DeletionPolicy` as a change of the bucket. So it is two deploys, the rules first.

- [ ] **Step 1 (Opus): the keep rules.** `model-stack/template.yaml`: `DeletionPolicy: Retain` and `UpdateReplacePolicy: Retain` on `ModelBucket`, and a line of `Metadata` that says why, without which CloudFormation may see no change. Test: `test_the_bucket_outlives_the_stack`. Entry: "model stack: bucket deleted with the stack" (`MODEL_STACK`). Commit, review, push on the owner's go.
- [ ] **Step 2 (owner):** `sh scripts/deploy_nightly.sh DISABLED`. Good: `ModelBucket` says Modify, Replacement False. The function may show as well, since its package is all of `src/`; nothing says Remove. Then the session reads the deployed template back (`aws cloudformation get-template --stack-name flights-archive-model --profile flights-sam --region il-central-1`, read only): both keep rules must be in it before Step 5.
- [ ] **Step 3 (Opus): the removal.** From the repository: `handler()` and `parse_event()` in `src/nightly/handler.py` with their tests (`run()` and the rest stay as they are); `model-stack/layer/`; `scripts/deploy_nightly.sh` with its tests and entries, after its shared test helpers move to `tests/deploy_helpers.py`, which three deploy tests import; from `model-stack/template.yaml` everything but `ModelBucket` and `ModelBucketName`, which three scripts read; `TrialBucket` from `base.yaml`, the word `TRIAL` from `deploy_task.sh`, and its name from the pattern. `test_model_stack.py` keeps the bucket's tests and the one that DuckDB is not in `src/requirements.txt`. The two "after the model's end" tests in `test_publish_stack.py` and `test_record_stack.py` go: Task 4's holds both starts. The six statements the task's role was compared with are written into `test_model_task_stack.py`.
- [ ] **Step 4:** the cycle, a fresh review, the whole suite, `run_mutations.py` whole, the push on the owner's go.
- [ ] **Step 5 (owner):** first the session checks the identity and that the trial bucket is empty (`aws s3 ls s3://<TrialBucketName> --profile flights-sam --region il-central-1`, read only), 7 days after its last night. A bucket that is not empty would not stop the deploy: AWS tries three times, then drops it from the stack and leaves it behind. Then, in parentheses so that the terminal stays where it is: `(cd model-stack && sam deploy --template-file template.yaml --stack-name flights-archive-model --profile flights-sam --region il-central-1 --capabilities CAPABILITY_IAM --resolve-s3 --confirm-changeset)`. Good: every line says Remove, and none names `ModelBucket`. Anything else: answer no. Then `colima start` and `sh scripts/deploy_task.sh ENABLED LIVE`, whose first question removes the trial bucket. The function's check is deleted in healthchecks.io.
- [ ] **Step 6 (main session):** the documents, M4.

## Coverage: the design's sections

| Design | Task |
|---|---|
| 1, the parts, the network, the ping address | 4, 5 |
| 2, the image | 1, 3, 5 |
| 3, the code | 2, 6 |
| 4, sizes | 4; measured in 10 |
| 5, when things go wrong | 2 (limit, reasons, hard stop), 4 (retries, 120 s, the stopped-task rule), 10 Step 6 |
| 6, the proof and the switch, steps 1 to 9 | 9, 10, 11 |
| 7, the old function; the stage in S3 stays on hold | 12; nothing to build |
| "Left to the plan": names, first order | "Files", decisions 1, 2, 6 |
| ... login, digest | decisions 4, 5; Task 5 |
| ... arm64 in CI | Task 3 |
| ... no answer from the metadata address | decision 7; Task 2 |
| ... what rests on 900 s | Task 4 (the new test), 11 Step 5 (words), 12 (the old tests) |
| ... other documents; the stopped-task rule | 8, 11; Task 4 |
| "Unverified": speed, start-up, memory, disk reading, HTTPS alone, the schedule's role, the quota | Task 10, Steps 3, 4, 7 and 8 |
| ... an EventBridge rule and a log group; Dependabot; a template without a function; DuckDB's stop on Linux | "Premises"; Task 10, Step 6; the first monthly pull request; Task 10, Step 2; Task 2's DuckDB test in CI, then Task 10, Step 6 |
| ... "accepted" with failures, for the schedule | Waits: it cannot be provoked. A night with no start brings the email |
| ... prices not read, the free allowance, the archive's size later, growth past the measured range | Wait: no step here leans on them. The first month's bill shows the prices |

## Deviations

(During the build, each change reality forced on the plan, dated, with its reason.)

**2026-12-25, Task 1: this Mac can build the image, and the image builds the model.** Nothing in the plan changes.

- *The build.* Colima's engine is 29.2.1 on arm64. Docker's older builder made the image in 15 s, with its warning that it will go one day. The image is 347 MB unpacked, about 85 MB packed. The program's user is number 1000, and `/app` holds the eleven files of the two folders. Inside: Python 3.13.18, DuckDB 1.5.6, boto3 1.43.119.
- *The drill* ended with exit 1 and its own words.
- *The real build,* with no network, on the local archive to 10 December: 102 s in the container and 92 s on the Mac, the two running at once, so neither is a measure of speed. Both gave 4,015 snapshots, 96,314 observations, 25,038 flights and 4,166 receipts. `compare_tables` found no difference between them, and did find one flight taken out of a copy on purpose.
- *Memory.* The container's own count, files in the disk cache included, peaked at 1.5 GB in a machine of 2 GiB, against the task's 4 GB. How Fargate counts is still to be seen (Task 10, Step 4).
- *Room.* The Mac's free disk went from 8.8 to 8.4 GB. Colima also holds other projects' images and databases, and starts two of their programs whenever it starts: nothing there is cleared.

**2026-12-27, before Task 2: a fresh reader (Opus 5.6) compared the plan with itself and with the code.** It found no conflict with the design. These corrections bind the tasks they name.

- *Task 2, the program itself is held to its limit.* The named tests drove the stop directly, so a `main` that forgot it would have passed them all. Added: `test_main_stops_a_build_at_its_limit_and_says_so` (`LIMIT_SECONDS=1`, a ping address on a local server, a build that sleeps: exit 1, and `/fail` carries the reason), `test_fetch_json_reads_a_local_address`, `test_the_two_buckets_come_in_their_order`; entries "task: main sets no limit" and "task: main pings without the reason".
- *Task 2, a break must fail a test, not kill the test run.* An unanswered SIGTERM or a real hard stop ends pytest itself, and the mutation check then reports an error, or counts a catch that no test made. So `faulthandler` is a recording stand-in in every test but the child program's, harmless signal handlers are in place before `Stop` is entered, and every stand-in build ends by itself within about 5 s.
- *Task 2, the second stop.* `test_only_the_first_stop_counts` also sends SIGTERM from the build's own `finally`, while the stop is still armed. In the `/fail` ping alone, the break it is named for changes nothing.
- *Task 2, no real AWS settings in a test.* The S3 test in the test process gets made-up keys, its own empty settings files and a local address, as the child program's test does. `seconds_left` is held strictly under 1080 once time has passed; the unknown argument's test asserts that neither `run` nor `buckets` was called; `main` takes its log handler off again as it ends; the DuckDB test's limit starts from inside its build.
- *Task 3:* entries for the lines BuildKit alone reads and for an import the image does not hold.
- *Task 4:* the start time is read by handing `start_seconds` the new schedule's settings in the shape it reads today. The cfn-lint test asks git for the templates (`git ls-files --cached --others --exclude-standard '*.yaml'`), since a search of the folder also finds SAM's build copies. An entry for it.
- *Task 5, the second question about a change of bucket fails closed.* Only AWS's own "does not exist" counts as no stack; any other failed read, of either stack, deploys nothing. Added: `test_a_failed_read_of_the_stack_deploys_nothing`, and an entry. Every test that a ported entry needs is ported too, and all five of the terminal tests (the plan said four). A refusal after the base stack's deploy says that the task's stack was not deployed and that the image store's stack stands. The tests use a stand-in for `image_check.sh`.
- *Task 6:* a task that was accepted but never ran its container has no exit code: its reason is printed and the script exits 1.
- *Tasks 7 to 9, the order:* the review, then Task 9's Step 1, then the documents with its counts and a short review of them, then the whole suite once more before the push.
- *Two checks, written out.* "Nothing live changes" compares with the point where the branch left `main`: `git diff $(git merge-base main HEAD) -- <the paths>`. The stale check is `run_mutations.stale` over every entry.
- *Two builders at once* write side by side, but take turns at the whole suite and the mutation runs. Task 2 adds its entries after "nightly: imports collector", Task 3 after the last "nightly check:" entry.

**2026-12-27, Tasks 2 and 3: the program and its image, together on this Mac.** Both were reviewed by fresh agents (Opus 5.6) and joined.

- *The image check, on a real image for the first time.* The build took 10 s with the base image already there; 347 MB unpacked. `scripts/image_check.sh` passed it, and refused the bare base image, whose program would run as root. The drill ended with exit 1 and its own words, under a random id and with memory given as 0, as it should outside ECS.
- *One addition to Task 3:* the check refuses any user id that is not a number above 0, an empty answer among them, not `0` alone.
- *A stop after the pointer has moved* (about 0.1 s of a night) is reported as a failure although `latest.json` already names the new, complete model. The unchanged `run()` does the same with any error there. The design's sentence "Nothing is uploaded after an error, and the pointer stays" does not hold in that moment: Task 8 says so in the documents.

**2026-12-27, Task 4: the two stacks.** Written and reviewed by fresh agents (Opus 5.6). Nothing is deployed. Two steps of the owner's checklist gain a line.

- *Task 10, Step 3, right after the drill:* look for AWS's own line on the stopped task in the log group, and not only in Step 6. The rule, its target and its policy fit together on paper, but a fault there is silent. If the first start fails over the role ECS makes for itself in an account, `aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com --profile flights-sam` makes it.
- *Task 11, Step 1:* the change set may also list `ScheduleRole` as Modify, without replacement. It reads the task role's address, and CloudFormation cannot tell beforehand that the address stays the same. That line is harmless.

**2026-12-27, Tasks 5 and 6: the two scripts.** Written and reviewed by fresh agents (Opus 5.6), with stand-ins for `aws`, `sam` and `docker`. What differs from the tasks' text:

- *The deploy script looks at the checkout three times, not twice:* before anything, after each wait on a person, and once more before the task's own deploy, since the template is read only then.
- *A stack in `REVIEW_IN_PROGRESS` counts as no stack.* That is what a no to a first change set leaves behind, and AWS says it holds nothing. So a declined first deploy can simply be run again. Every other stack without its outputs is still refused.
- *A no to a later change of the image store does not stop the deploy,* because `sam` ends the same way for "no" and for "nothing to change". The script says so before the question.
- *Ctrl-C at any moment* logs Docker out, turns echo back on and says what stands. While `sam deploy` runs, and when it fails by itself, it says that the stack may have changed.
- *The run by hand:* a run not seen running is said to have stopped already or not to be shown yet; Ctrl-C during the start says that a task may have been started.
- *Checked against AWS, read only:* its answer for a missing stack holds the words both scripts look for.

The owner's checklist gains these lines:

- *Task 10, Step 2:* paste the ping address only once the script asks for it, since echo is off only from then on. By the last question it is saved, and a no there leaves it saved and ends with exit 0.
- *Task 10, Steps 3 and 6:* the drill may print that the task was not seen running, which is no fault: it is over within a second or two. The ECS console hides stopped tasks until its filter for the desired status is set to Stopped, and shows them for one hour.
- *Task 10, Step 7:* AWS says a task's "created" time is when it became pending. If Fargate prepares the machine before that, "created to the first log line" is too short, so the time at which `run_task.sh` was started is noted too (UNVERIFIED).
- *Task 12, Step 3:* five test files, not three, import from `tests/test_deploy_nightly.py`: `tests/test_image_check.py` and `tests/test_run_task.py` beside the three deploy tests.

**2026-12-27, Tasks 7 to 9: the whole-branch review (Fable 5.2), its fixes, the documents.** Verdict: ready to merge with fixes, none critical. It found one way to the live bucket before the switch, in this plan's own text, and no silent night beyond healthchecks.io being down.

- *Task 5, the second question.* The plan had a first deploy ask nothing more. One wrong word, `LIVE` for `TRIAL`, would then have given the unproven task the live bucket. Now `LIVE` is asked for twice whenever the task is not on the live bucket already, a first deploy included.
- *Task 5, a `sam deploy` that fails by itself* ends with what may stand, since CloudFormation can go on without it.
- *Task 2:* a task id that is not hexadecimal is not used; the random one stays.
- *The owner's checklist* (Tasks 10 and 11) now carries in its own steps what was first noted only here.
- *Figures:* 4,093 tests in one process and 1,884 planted bugs, every one caught.

## Questions for the owner

1. **Two small stacks in place of the one the design names?** Recommended: yes. Under that answer: the image store and the trial bucket sit in `flights-archive-model-task-base`, the first deploy asks for two yeses, and the trial bucket can go later without touching the live job. If one: its template needs a switch that leaves the task and its schedule out until an image exists, kept for good for the sake of one day, and a deploy that got that switch wrong would remove the schedule.

Three smaller things differ from the design's words, each found by trying it: ECS is told to wait 120 seconds after a stop, not 30 (decision 10); the time-limit proof runs with 90 seconds, not a few (decision 11); the old function leaves in two deploys, not one (Task 12). A yes to the plan covers them.

**2026-12-25:** yes to the plan and to two stacks.
