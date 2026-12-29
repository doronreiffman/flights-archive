# Operating flights-archive

How the collector works in detail, how to deploy and run it, and what it costs. The overview is in the [README](../README.md).

Source: Israel Airports Authority, data.gov.il dataset `flydata`, resource `e83f763b-b7d7-479e-b172-ae981ddc6de5`. Used under the [data.gov.il terms of use](https://data.gov.il/he/terms-of-use); the clauses that bear on this project, quoted, are in [terms.md](terms.md).

## What it does

Every 2 minutes a Lambda function in il-central-1 (Tel Aviv):

1. Asks `resource_show` when the board last changed. That's a small request.
2. Downloads the full board through `datastore_search` only if that timestamp moved, if the last full download is 30+ minutes old, or for up to 10 minutes after the timestamp moved without the data changing yet.
3. Stores the reply bytes untouched, gzipped, only if their SHA-256 differs from the last stored snapshot.
4. After every full download, stored or unchanged, writes a small receipt: when the run started and finished, the board's `last_modified`, rows, page hashes, which code wrote it, and the stored snapshot that holds this content.

The board refreshes about every 15 minutes, so that's roughly 4 downloads an hour.

Snapshots land at `raw/date=YYYY-MM-DD/HHMMSSZ-<sha12>/page-000.json.gz` (UTC), with fetch time, HTTP status, latency, row count, hashes and the resource's `last_modified` in the object metadata. Receipts land at `receipts/date=YYYY-MM-DD/HHMMSSZ-<sha12>.json`, written after the pages, so a receipt means every page it names is in the archive; it also keeps `last_modified` and the hashes where a local sync can see them (sync drops object metadata). Snapshots stored before receipts existed (before the first receipt) have none. Object Lock (governance mode, 10 years by default) keeps every version of a snapshot or receipt, and the collector's writes carry a write-once condition, so it never replaces one (the code enforces that condition, not IAM). A small `state/collector.json` remembers the last timestamp, hash and snapshot key. Design: [receipts.md](receipts.md).

## Rules the code enforces

- **One identified client.** Every request sends the `USER_AGENT` you set, which must carry a `+https://` project URL and a contact email; the deploy and the code both refuse one without them.
- **Stop if blocked, and stay stopped.** A 401, 403 or 429, or an HTML page served where JSON belongs, raises `BlockedError`, pings healthchecks.io's `/fail`, stores nothing, and sets a latch in the state file. Every later run refuses to call data.gov.il until a person clears it. Don't switch to a browser User-Agent, another IP or anything else that works around a block: the data.gov.il license excludes data obtained by circumventing technical protection. Find out why, ask data.gov.il if needed, then unblock (below).
- **Outages aren't blocks.** 5xx errors, timeouts and HTML error pages fail that run without pinging `/fail`; the next run tries again. healthchecks.io's 15-minute grace period decides when a run of failures is an outage, and the missed-refresh alarm emails when no board has been downloaded for 35 to 40 minutes, so one slow reply stays quiet. The two alarms (missed refresh, block) are in [alarms.md](alarms.md).
- **Validate before writing.** Zero rows, a missing field, a total that doesn't match the rows, or the board changing mid-download all raise and store nothing.
- **No retries.** Neither the scheduler nor Lambda retries a failed run; the next scheduled run is the retry.
- **Never touch iaa.gov.il.** Its terms forbid copying without written consent.

## Deploy

You need a personal AWS account (nothing from an employer) with il-central-1 enabled, AWS CLI 2.32 or newer, the AWS SAM CLI, and Python 3.13 on your Mac for `sam build` (`brew install python@3.13`, or use `sam build --use-container` with Docker).

1. Sign in: `aws login --profile flights`. Then check that `aws sts get-caller-identity --profile flights-sam` shows your personal account. The `flights-sam` profile hands the `aws login` session to SAM.
2. Create a healthchecks.io check (period 2 minutes, grace 15 minutes) and copy its ping URL.
3. Email data.gov.il about the collector, with the User-Agent you'll use.
4. Build and deploy with the schedule switched off (`ScheduleState` defaults to `DISABLED`). The parameters stay on your command line, not in a file you might commit:

   Deploy from a clean, committed tree (`git status --porcelain src/` prints nothing): every receipt records a fingerprint of the collector's code, and only a committed tree lets you find the commit behind it. The run summary in the logs shows the same fingerprint.

   ```bash
   sam build
   sam deploy --profile flights-sam --region il-central-1 --parameter-overrides \
     'UserAgent="flights-archive/0.1 (+https://github.com/<you>/flights-archive; <email>)"' \
     'HealthcheckUrl=https://hc-ping.com/<uuid>' \
     'AlertEmail=<email>'
   ```

   The inner double quotes around the User-Agent matter: `--parameter-overrides` splits on spaces, and without them the value is silently cut at the first space (the template now rejects a value with no URL and email, which catches that). Review the change set and confirm. Afterwards check the live value: `aws lambda get-function-configuration --function-name <CollectorFunctionName> --query Environment.Variables.USER_AGENT --profile flights-sam --region il-central-1`. Then confirm the SNS subscription email AWS sends you. The function and bucket names are in the stack outputs.
5. Run it once by hand. That's one request to data.gov.il, the same as a manual check:

   ```bash
   aws lambda invoke --function-name <CollectorFunctionName> --payload '{}' \
     --cli-binary-format raw-in-base64-out out.json --profile flights-sam --region il-central-1
   cat out.json
   aws s3 ls s3://<bucket>/raw/ --recursive --profile flights-sam
   ```

   `out.json` should say `"action": "stored"` with about 2,000 to 2,800 rows, and the listing should show one snapshot.
6. Prove the alerts work with a drill, which fails on purpose without calling data.gov.il:

   ```bash
   aws lambda invoke --function-name <CollectorFunctionName> --payload '{"drill": true}' \
     --cli-binary-format raw-in-base64-out out.json --profile flights-sam --region il-central-1
   ```

   healthchecks.io should show a failure within a minute; run step 5 to clear it. The drill does not set off the alarms, which count downloads and block lines, not errors. To see an alarm's email, set it to ALARM by hand: it emails ALARM, then OK when it next evaluates. That works only on an alarm in OK; setting an alarm that is already in ALARM changes nothing and sends nothing.

   ```bash
   aws cloudwatch describe-alarms --alarm-name-prefix flights-archive- --query 'MetricAlarms[].AlarmName' --profile flights-sam --region il-central-1
   aws cloudwatch set-alarm-state --alarm-name <name> --state-value ALARM --state-reason drill --profile flights-sam --region il-central-1
   ```

   On a fresh deploy, prove the block alarm this way. The missed-refresh alarm stays in ALARM until the schedule is on, apart from about 35 minutes after step 5's one download; it proves itself at step 7, when the first scheduled download sends its OK email. The first deploy of the alarms on a live collector sends three emails by itself: the block alarm's OK, then the missed-refresh alarm's ALARM and OK ([alarms.md](alarms.md), "What might not be obvious").
7. Go live: deploy again with the same parameters plus `ScheduleState=ENABLED`. After 10 minutes, healthchecks.io should show a ping every 2 minutes and new snapshots should appear about every 15.

## If it's blocked

The block alarm's email and the `/fail` ping (`BLOCKED: <reason>`) mean the collector has stopped calling data.gov.il. While the latch holds, the block alarm stays in ALARM, and the missed-refresh alarm follows 35 to 40 minutes after the last download; both email OK after the unblock and the next download. Read the reason in the logs (log group `/flights-archive/collector`), sort it out with data.gov.il, then clear the latch:

```bash
aws lambda invoke --function-name <CollectorFunctionName> --payload '{"unblock": true}' \
  --cli-binary-format raw-in-base64-out out.json --profile flights-sam --region il-central-1
```

## Develop

From the repo root:

```bash
python3.13 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest --cov=collector --cov=model --cov=nightly --cov=timeline --cov=publisher --cov=recorder
cfn-lint --regions il-central-1 -- template.yaml site-template.yaml model-stack/template.yaml publish-stack/template.yaml record-stack/template.yaml model-task-stack/base.yaml model-task-stack/template.yaml
python scripts/mutation_check.py
```

The mutation check breaks each rule in turn and expects a test to fail; it is 1,884 short pytest runs; at 1,135 and 1,155 it took about 26 to 33 minutes on my Mac (measured 2026-12-16). It edits source files in place while it runs, so run nothing else from the checkout meanwhile. The tests in `tests/test_timeline_search.py` and `tests/test_timeline_fromhere.py` run the search box's JavaScript and the page script every page loads (`fromhere.js`) under Node; each module is skipped as a whole where Node is missing. CI runs pytest, which includes both Node modules, and `scripts/mutation_check.py` on every push, which costs nothing on GitHub's free tier at this repo's push rate. A second job builds the nightly task's image on an arm64 machine and checks it with `scripts/image_check.sh`; it pushes nothing.

Two helpers run the same work in parts at once, four at a time; CI runs neither, and its two whole runs keep the last word. `python scripts/run_suite.py` runs each test file in a pytest process of its own (about a minute against three in one process on my Mac, 2026-12-24; `--cov` adds the coverage and CI's 95% limit). `python scripts/run_mutations.py src/model/rules.py` runs the mutation entries that break the files named, or those picked with `--names "words: "` (files go before `--names`), or all of them, in throwaway copies of the checkout with its uncommitted changes, so other work can go on meanwhile. A file or a name that matches no entry stops it. It first runs the same tests unbroken. The "runner: " entries, whose tests hold one-second limits, run alone after the others. An entry that ran past the check's time limit beside others, or gave no verdict, is run again alone; one that runs past the limit alone fails here, though the mutation check counts it as caught. Nothing else is run again, so a test with a short limit of its own can fail only because the machine was slow, and its entry then reads as caught: run it on a quiet machine. A run killed outright, or whose terminal is closed, leaves its copies: `git worktree list` shows them, `git worktree remove --force <path>` removes each, and the `run-mutations-*` folder they were in, among the system's temporary files, can then be deleted.

The tests use 38 real rows of the board (see `tests/fixtures/README.md`). Once the collector has stored its first reply, swap those rows for rows from it. `tests/test_template.py` pins the infrastructure settings safety depends on: no retries, the timeout, the lock and the permissions.

## Model

`src/model/` turns the raw snapshots into Parquet tables with DuckDB: `snapshots`, `observations` (one row per flight per change) and `flights` (one row per marketed flight with its retimes linked; the codeshare group is the physical movement; outcome, cancellation lead time), plus `receipts` and `snapshot_runs`. It trusts only snapshots with a receipt, or from before receipts existed, and stops when the local copy looks out of step; `sh scripts/sync.sh` copies receipts, then snapshots, into `data/`. The rules, what is still uncertain about them, and how to run the build are in [data-model.md](data-model.md); `data-quality-*.md` are reports from real snapshots. It runs locally, and nightly in AWS since 2026-11-22 ([Nightly model build](#nightly-model-build), below).

## Nightly model build

Deployed 2026-11-22, the schedule on since that day, the first scheduled night 2026-11-23 (the checks before it: [nightly-model.md](nightly-model.md), "Deploy and prove"). Design, sizes and the reasons: [nightly-model.md](nightly-model.md); how it was built, and where the build departed from the plan: [nightly-model-plan.md](nightly-model-plan.md), "Deviations". Once a night (01:40 UTC) a second Lambda function, in a stack of its own, `flights-archive-model` (`model-stack/template.yaml`), does this:

1. Pings healthchecks.io's `/start`, empties its work folder under `/tmp` and checks that DuckDB has nothing installed beyond its built-in extensions.
2. Lists `receipts/` and `raw/` in the archive bucket and stops if either listing is smaller than the last build's. It then copies exactly what it listed and builds the five model tables on the copy (a 1 GB DuckDB limit, 2 threads).
3. Uploads the tables and a manifest (a small JSON file describing the build) under `models/<build id>/` in its own bucket, never replacing a file.
4. Moves the pointer, `latest.json` (one small file, written last, that names the newest complete build), to the new build, only forward, then deletes builds older than 30 days, never the one the pointer names.
5. Logs one summary line and sends it as the success ping. Any error is logged, sent to `/fail` and raised. An error before the pointer step leaves the pointer where it was and deletes nothing.

The function only reads the archive bucket (`raw/` and `receipts/`) and writes its own bucket; it never calls data.gov.il. The stack is separate so that a change to the model puts no change set on the collector or the locked archive.

**Deploying** (on the owner's go, from a clean committed tree: the script refuses a changed, staged or new file, as `git status --porcelain --untracked-files=normal` lists them; what git ignores does not count). The order, in full in [nightly-model.md](nightly-model.md), "Deploy and prove": the healthchecks.io check is created before the first deploy (period 1 day, grace 1 hour), its address kept out of the repository; the first deploy, `sh scripts/deploy_nightly.sh DISABLED`, leaves the schedule off; then come the run by hand, the comparison and the drill (below); only once those have passed does `sh scripts/deploy_nightly.sh ENABLED` switch the schedule on.

Run `sh scripts/deploy_nightly.sh ENABLED` (or `DISABLED`) in a terminal window: the script needs a real terminal to turn echo off and to ask for confirmation. The state is always given, and no argument is refused, so a redeploy never switches a live schedule off unasked. The script refuses a tree with changes no commit holds, before any AWS call and again just before the build, and checks that the `flights-sam` profile is the project's user, then asks for the healthchecks.io ping address with echo off and never prints it. On the first deploy, paste it at the prompt; once the stack has one, the prompt says so and Enter keeps it. The script never reads the current address: it asks AWS only whether the stack has one. On Enter it leaves the parameter out of the deploy, and CloudFormation keeps the value it has. If a stack that has an address does not offer Enter, the question to AWS failed: stop with Ctrl-C and run the script again. It builds in `model-stack/`, names the template, the build folder and the stack explicitly, and runs `sam deploy` with `--confirm-changeset`: review the change set, which on the first deploy must hold only new resources in `flights-archive-model`, and confirm.

**A run by hand**, which is also the first measurement in a Lambda, and clears a failure shown by the drill:

```bash
aws lambda invoke --function-name <ModelFunctionName> --invocation-type Event --payload '{}' \
  --cli-binary-format raw-in-base64-out out.json --profile flights-sam --region il-central-1
```

The function name and `ModelBucketName` are the stack's outputs. The summary is the success ping's body in healthchecks.io, and in the log group `/flights-archive-model/nightly`. The drill fails on purpose before anything is read, to prove the alert: the same command with `--payload '{"drill": true}'`; the model's own check (period 1 day), not the collector's, should show a failure and send its email.

**The comparison** checks the Lambda's model against a build on the Mac of the same boards. After `sh scripts/sync.sh`:

```bash
PYTHONPATH=src .venv/bin/python scripts/nightly_check.py --bucket <ModelBucketName> --work <a new folder>
```

It reads `latest.json` and the five tables from the model bucket, refuses tables that differ from the manifest's sizes or hashes, lays out from `data/` the same receipts and boards, builds the model on them and compares the two by the four checks of `scripts/tagged_check.py` (the tables' columns and types, their rows, `timeline.load.load()`, `progress.json`). It prints each side's Python version and processor, the Lambda's from its manifest, since the model fingerprint covers the model's code and DuckDB but not those. The Lambda's processor prints as `aarch64`: the `arm64` its configuration names, as Linux reports it (the first comparison, 2026-11-22, against the function's `Architectures`, `arm64`). Exit 0 when identical, 1 on any difference or on an unexpected error (with a traceback), 2 when it refuses to compare. `--work` must be a new or empty folder outside `data/raw` and `data/receipts`.

**The summary line** is one JSON line with: the seconds of each step (`list`, `copy`, `build`, `staging`, `upload`, `pointer`, `clean_up`, `total`) and `seconds_left`; the objects and bytes copied; `memory_mb` (the peak and the function's configured memory) and `tmp_mb` (the peak and the disk's total size, as read); `rows` and `table_bytes` for each table; `pointer` (`moved`, or `kept` when the pointer's build read a newer receipt) and `pointer_build_id`, the build the pointer names; `deleted`, the ids of the builds removed; the build id, the model fingerprint (a SHA-256 of the model's source files and the DuckDB version) and the DuckDB version. `staging` is the part of `build` spent on the stage: each day's per-board work, kept as Parquet. Two rules read the line ([nightly-model.md](nightly-model.md), "Sizing"), comparing the steps `list`, `copy`, `staging`, the rest of the build (`build` minus `staging`), `upload`, `pointer` and `clean_up`:

- A night past 450 s, or past 300 s with `copy` the largest of those, calls for the design of the step after, which is otherwise due by the end of February 2027. Keeping the stage in S3 between nights waits for that design (since 2026-12-23; [nightly-model.md](nightly-model.md), "The stage between nights", "When to switch").
- Temp files past 5 GB or memory past 2,400 MB call for the same. The memory figure is the function's own, less than half of what AWS's `REPORT` line counts (1,148.9 against 2,993 MB on 2026-12-10), since AWS's figure also grows with the files on the temporary disk. Near the 3,008 MB size AWS's figure stopped growing and the run went on (a run by hand on 2026-12-10 and the twelve scheduled nights after it, thirteen runs so far), so the rule stays on the function's own figure (my call, 2026-12-10; [nightly-model.md](nightly-model.md), "Sizing"). The design's options, in the order to try: more memory for the function and for DuckDB, if the account's quota allows more than 3,008 MB; the narrower step [lighter-build.md](lighter-build.md) names, which edits frozen files and so is a design of its own; the same code as a scheduled container task in place of a Lambda.

**The alert** is one healthchecks.io check, period 1 day, grace 1 hour. It gets a start ping and then a success or a failure; a killed night sends no success and is marked down after the grace. A night that never ran (schedule off, function broken, account trouble) leaves the check without a ping for a day and an hour, and an email goes out. The check sits outside AWS. If healthchecks.io itself is down, no alert goes out. Until 2026-12-10 the function pinged the collector's check, not one of its own ([nightly-model-plan.md](nightly-model-plan.md), deviation 13), so a killed night or one that never ran would have sent no alert. It was deployed again that day with its own check's address, and the drill showed the failure on that check alone.

**Cost**: see [nightly-model.md](nightly-model.md), "Cost".

## Nightly model build as a task (on trial, not taking over)

The same build packed as a container. It was built to take the function's place before its 10 GB disk fills (about May 2027). Deployed 2026-12-28 on its trial bucket, it runs every night beside the function until a smaller change to the build has proven itself, and is then removed; it will not take over ([nightly-container.md](nightly-container.md)). What follows about the live bucket and the switch describes what the script can do, not a plan. The owner's checklist, step by step: [nightly-container-plan.md](nightly-container-plan.md), "Deploy and prove". The task writes to a trial bucket and has no permission on the bucket the site reads.

**Deploying** (on the owner's go, in a terminal window, from a clean committed tree): `sh scripts/deploy_task.sh DISABLED TRIAL`. The first word is the schedule's state, the second the bucket: `TRIAL`, or `LIVE` for the one the site reads. Both are always given. A deploy that would put the task on the live bucket, or take it off it, asks for the second word again. The script deploys the image store's stack, builds and checks the image, pushes it, saves the ping address in an encrypted parameter and deploys the task's stack; `sam` asks before each of the two change sets.

- A commit's image is built once. Only then is Docker needed: `colima start` first, `colima stop` after, and about 6 GB of free disk. Docker's older builder does the work and warns that it will go one day; `brew install docker-buildx` is then the answer.
- Paste the ping address only once the script asks for it: echo is off only from then on.
- Ctrl-C at any moment logs Docker out and says what stands, or what may.
- The image store keeps the newest five images. Five pushes without a confirmed deploy of the task could expire the one the live task uses, so do not leave deploys half done.

**A run by hand:** `sh scripts/run_task.sh`, or with `--drill` (fails on purpose before anything is read, to prove the alert), or with `--limit 90` (stopped after that many seconds). It names the bucket the run will write first, then waits for the end and prints what AWS says of it, which AWS shows for one hour only. Ctrl-C ends the script, not the run.

**The log** is the group `/flights-archive-model-task/nightly`, kept 30 days: the program's own lines in one stream for each run, and AWS's line on every task that stopped, with its reason (seen since the first tasks, 2026-12-28). To see both:

```bash
aws logs tail /flights-archive-model-task/nightly --since 15m --profile flights-sam --region il-central-1
```

**The alert** is a healthchecks.io check of the task's own, as the function has: a start, then a success or a failure. A build that passes 18 minutes stops itself and says so in the failure; if it cannot, a hard stop ends it a minute later and the check goes red within the hour. After a failure that says the run was stopped, look at the pointer before anything else (`aws s3 cp s3://<the task's bucket>/latest.json - --profile flights-sam --region il-central-1`): a stop in the last moment of a night can come after the new model is already in place.

**Going back** after the switch, while the function exists and its disk still holds a night: `sh scripts/deploy_nightly.sh ENABLED`, then `sh scripts/deploy_task.sh DISABLED LIVE` from the commit the task was deployed from (`git switch --detach <commit>`, and `git switch main` after), then the function's check on and the task's off in healthchecks.io.

**Cost:** about $0.35 to $0.40 a month on top of the function, from the first scheduled night: 212 s from creation to stop at $0.106 an hour, about 11,600 files copied, and under $0.05 for the stored images, whose size there is not measured ([nightly-container.md](nightly-container.md), "Cost", estimated $0.47).

## Nightly site publish

Status: deployed 2026-12-10; the schedule on since 22:25 UTC that day, and the first scheduled night 2026-12-11 (the first deploy, dry run and proof: [nightly-site.md](nightly-site.md), "The first deploy, dry run and proof (2026-12-10)"). Design, sizes and the reasons: [nightly-site.md](nightly-site.md); how it was built, and where the build departed from the plan: [nightly-site-plan.md](nightly-site-plan.md), "Deviations". Once a night (02:00 UTC, after the model's function has ended) a function in a stack of its own, `flights-archive-publish` (`publish-stack/template.yaml`), does this. What it does for the forecast model ([forecast-model.md](forecast-model.md)) runs since 25 December 2026, at first as a rehearsal: every chance is worked out and stored, and no page changes.

1. Pings healthchecks.io's `/start`, empties its work folder under `/tmp`, reads `latest.json` from the model bucket once and reads its own `state/published.json`. It stops if the model was built by other model code or another DuckDB than its own package holds.
2. If the pointer names the build already published, by the same site code, it uploads nothing: it checks the published board's age and reports "unchanged".
3. Otherwise it downloads the three tables the pointer names (`flights`, `observations`, `snapshots`), each checked by size and SHA-256, fetches the night's weather from Open-Meteo for the airports in them, and reads its own stored files. It builds the site with `timeline.build.build()`, whose own checks, the sentence checks among them, stop the night. It stops on a board more than 26 hours old, on the wording check's hits, and when the built site shows another stage of the forecast model's test (a start, a half passed) than the night's recipe and verdicts give, or does not follow a stored verdict. Weather that does not arrive stops nothing.
4. It types every file, lists the site bucket and checks the guards (the bucket's name, and no more than 25 deletions). It writes the night's chance file, once; if it can't, the night stops here. It then uploads: new files, then replaced files with the front page last, then deletions.
5. It lists the site bucket again, which must match the build name for name and size for size. It then writes the dated note of this publish, once, sends the email if an airline has started to need a spoken name, and writes `state/published.json`.
6. It logs one summary line and sends it as the success ping. Any error is logged, sent to `/fail` and raised. An error before the upload leaves the public site as it was. A third night in a row without the weather fails its check after the site is published.

The function reads the model bucket (`latest.json` and `models/*`) and writes the site bucket and its own state bucket; it never reads the archive bucket and never calls data.gov.il. The one outside service it asks for data is Open-Meteo. The stack imports nothing and exports nothing, so a change to it puts no change set on the other three.

**Deploying** (on the owner's go, from a clean committed tree). Run `sh scripts/deploy_publish.sh DISABLED` (or `ENABLED`) in a terminal window: the script needs a real terminal to turn echo off and to ask for confirmation. The state is always given, and no argument is refused. It refuses a tree with changes no commit holds, before any AWS call and again before the build, checks that the `flights-sam` profile is the project's user, and reads the model's and the site's bucket names from those stacks' outputs, refusing a name outside their own prefix. Once the forecast's recipe has a start, it also refuses a checkout whose nine recipe files differ from tag `forecast-v1`, or a tag it cannot read ([forecast-model.md](forecast-model.md), "The freeze"). It asks for two addresses: this check's own healthchecks.io ping address (echo off, never printed; the collector's and the model's checks have addresses of the same form, and neither is this one) and the address the emails go to. Once the stack has them, each prompt says so and Enter keeps the current one, which the script never reads. It passes the commit, `git rev-parse HEAD`, to the stack for the dated notes, builds in `publish-stack/` and runs `sam deploy` with `--confirm-changeset`: review the change set, which on the first deploy must hold only new resources in `flights-archive-publish`, and confirm. Afterwards the other three stacks show no change. On the first deploy, AWS sends one email to confirm the subscription.

**The order of deploys.** A change to `src/model/` or to DuckDB is deployed to the model's stack first (`sh scripts/deploy_nightly.sh ENABLED`), then to this one, the same day. The function refuses a model built by other model code. If the second deploy is forgotten, the night fails, the check emails, and the site stays as the night before left it. A change to `src/model/` or to DuckDB also reaches the nightly record's stack, last, the same day (`sh scripts/deploy_record.sh ENABLED`): its function too refuses a model built by other model code, so if that third deploy is forgotten, the night fails and its check emails.

The first deploy left the schedule off (2026-12-10). The owner's checklist, in [nightly-site-plan.md](nightly-site-plan.md), "Deploy and prove: the owner's checklist", then ran the dry run, the proof and the drill (below), a first publish by hand with the owner watching, and only then `sh scripts/deploy_publish.sh ENABLED`.

**A run by hand.** `{}` as the payload is a real publish, as the schedule's event is. The function name and `StateBucketName` are the stack's outputs. Write the output file outside the checkout (here `/tmp/publish-out.json`), so that the deploy script's clean-tree check has nothing to refuse:

```bash
aws lambda invoke --function-name <PublishFunctionName> --invocation-type Event --payload '{}' \
  --cli-binary-format raw-in-base64-out /tmp/publish-out.json --profile flights-sam --region il-central-1
```

The summary is the success ping's body in healthchecks.io, and in the log group `/flights-archive-publish/publish`.

**The dry run** is the same command with `--payload '{"dry_run": true}'`. It reads, builds and checks as a night does, even when nothing is new, then touches nothing public: no upload, no state, no dated note, no email sent. It writes the email's words as a night would, so a fault in them fails the dry run too. It fetches no weather: it uses the night's run when one is stored. It writes one file, `dry-run/<UTC time>.json`, to the state bucket: the build's fields, every file's key, size, SHA-256 and content type, and the weather, chance and verdict files it read. It is also the first measurement in a Lambda: seconds by step, memory, disk, and `tzpath`.

**The proof script** compares that dry run with a build on the Mac of the same model build, from this checkout:

```bash
PYTHONPATH=src .venv/bin/python scripts/publish_check.py --state-bucket <StateBucketName> \
  --model-bucket <ModelBucketName> --work <a new folder>
```

It reads the newest dry run's file, and refuses to compare unless this checkout's site code and model code fingerprints are the function's, naming the commit to check out. It downloads the three tables of the model build the dry run read, and the weather, chance and verdict files its list names, builds the site with every check on, and compares file by file: a key on one side only, a size or SHA-256 that differs, a content type that differs. It prints `identical: every file's key, size, SHA-256 and content type` and exits 0 when nothing differs; 1 on any difference or an unexpected error; 2 when it refuses to compare. Nothing is written to either bucket. `--work` must be a new or empty folder.

**The drill** fails on purpose before anything is read, to prove the alert, and sends one test email through the topic: the same command with `--payload '{"drill": true}'`. This function's own check, not the collector's or the model's, should show a failure whose reason says the alert drill of the nightly site publish and that the test email was sent, and the test email should arrive. A dry run clears the failure. Run the drill after every deploy of this stack: the email is the only sign that the address still receives, and it can lapse unseen.

**The summary line** is one JSON line with:

- `action` (`published`, `unchanged` or `dry_run`), `model_build_id`, `board_time` and `board_age_hours`;
- `files` (`total`, `new`, `replaced` and `deleted`, as planned against the site bucket's listing), `bytes` and `pages` (`day` and `flight`), each null on a night that built nothing;
- `story`, the flight the front page features, and `sentences`, the counts each sentence check measured (sentences 2 to 4 as the upper and lower counts, sentence 5 as the cancelled and flights counts of its three rows);
- `names_waiting`, the airlines that need a spoken name (the whole standing list, every night), and `names_fallback`, the airlines whose pages used the fallback name that night;
- `email` (`none`, `sent: <codes>` or `failed: <reason>`), `note` (the dated note's key, empty when none was written) and `dry_run` (a dry run's file key, empty otherwise);
- `forecast`, for the forecast model. `weather` is the night's run: its `source` (`fetched`; `stored`, by an earlier run; `not stored`, on a dry run with none; `ended`, once both verdicts have left the weather out), the airports `asked` and `arrived`, the reason if the service `refused`, and those with `no_position`. Then `weather_failed_in_a_row`; `chances`, the chance file's key; `delays` and `cancellations`, each `not decided`, `passed` or `failed`; and `verdict_email`. It holds no count and no score of either half;
- `seconds` by step (`read`, `weather`, `inputs`, `build`, `check`, `upload` and `total`; an unchanged night has only `read` and `total`) and `seconds_left`;
- `memory_mb` (the peak and the function's configured memory) and `tmp_mb` (the peak and the disk's total size, as read);
- `model_fingerprint`, `site_code_sha256`, `commit`, `duckdb`, `python`, `tzdata` (the package's version, or null) and `tzpath` (where the zone data was read from; `[]` means the layer's `tzdata` package).

**The memory rule** is the model's: act when memory passes 2,400 MB on the function's own figure, `memory_mb.peak`. AWS's `REPORT` line counts more, as the model's does (see above): 580 to 643 MB against the function's own 480.4 to 539.0 MB on the first eight scheduled nights ([nightly-site.md](nightly-site.md), "Sizing"). **The rule for the seconds** (my call, 2026-12-22): look into a night whose `seconds.total` passes 300. No alert reports one; the nights are read about weekly, with the model build's.

**The dated notes.** On every night that publishes, after the listing after the upload has matched and before the state is written, the function writes one small JSON object to the state bucket (`StateBucketName` in the stack's outputs): `published/<UTC time>.json`, for example `published/20261211T020312Z.json`. It holds `format`, `published_at` (the moment the listing matched, in the form `timeline.record`'s `--first-upload` takes), `upload_began_at`, `model_build_id`, `board_time`, `model_fingerprint`, `site_code_sha256`, `commit` (the commit the function was deployed from), `files`, `bytes` and `file_list_sha256`. A note is written once, with a condition that refuses an existing key, and the function's role can put but not read or delete in `published/`; no rule expires the notes, and the bucket is kept when the stack is deleted. A night that finds nothing new, a dry run, a drill and a night that fails before the listing after its upload has matched write none, and nor does `scripts/publish.sh`: a hand upload's time is noted by the owner. If the note cannot be written, the night fails after the site is published, and the next night publishes again and writes its own. Read the notes with `aws s3 ls s3://<StateBucketName>/published/ --profile flights-sam --region il-central-1` and `aws s3 cp s3://<StateBucketName>/published/<key> - --profile flights-sam --region il-central-1`. The same bucket holds `state/published.json` and the dry runs' files.

**The alerts.** The check is one healthchecks.io check of its own, period 1 day, grace 1 hour, created before the first deploy, its address kept out of the repository. It gets a start ping and then a success or a failure; a killed night sends no success and is marked down after the grace, and a night that never ran leaves it without a ping for a day and an hour. The check sits outside AWS: if healthchecks.io is down, no alert goes out. A ping that cannot be sent is logged and never fails the night.

**The email** goes through an SNS topic in this stack, to the address given at the deploy prompt, only when the standing list gains an airline, not every night it is non-empty. It names each new airline (its code, the airport's name for it, its counted flights and why it is needed), the fallback its pages show meanwhile and the whole standing list, and says what to do: add the name to `SPOKEN_NAMES` in `src/timeline/names.py`, read the pages in a build on the Mac, and deploy. A code is recorded as emailed only after AWS accepted the email, and one that leaves the list and comes back emails again. A failed send is logged, never fails the night, and is tried again on the next night that publishes. The site keeps publishing meanwhile, with the fallback name.

**The terms reminder** is a second healthchecks.io check, period 30 days, grace 3 days, with no code behind it: after reading the terms page's update date in my browser, I open its address once. If a month passes without that, healthchecks.io emails. Publishing never waits for it ([nightly-site.md](nightly-site.md), "The terms reminder").

**Takedown.** Switch the schedule off first: `sh scripts/deploy_publish.sh DISABLED` (press Enter at both prompts to keep the addresses, as on any redeploy). Then empty the site bucket and invalidate `/*`, the two commands in [publishing.md](publishing.md). In the other order the next 02:00 UTC run puts the whole site back. The dated notes stay in the state bucket.

**Cost**: see [nightly-site.md](nightly-site.md), "Cost".

## Nightly record

Status: live since 2026-12-22, its first scheduled night 2026-12-23. Design and reasons: [nightly-record.md](nightly-record.md); how it was built, and where the build departed from the plan and from the design: [nightly-record-plan.md](nightly-record-plan.md), "Deviations". Once a night (02:20 UTC, after the model's and the publisher's functions have ended) a fourth Lambda function, in a stack of its own, `flights-archive-record` (`record-stack/template.yaml`), runs the frozen statistical test on the newest model and keeps what it said in a private bucket of its own. It does this:

1. Pings healthchecks.io's `/start`, empties its work folder under `/tmp`, checks that DuckDB has nothing installed beyond its built-in extensions, and asks the email topic how many confirmed subscriptions it has.
2. Reads `latest.json` from the model bucket once, stops if the model was built by other model code or another DuckDB than its own package holds, and downloads the three tables the pointer names, each checked by size and SHA-256.
3. Reads the stored first result, if there is one, only when its key holds exactly one version and no delete marker and the object read is that version; anything else stops the night before the frozen code runs. So do a key that lists nothing while a version of `state/told-gate.json` is listed, and a result without the function's labels ([nightly-record.md](nightly-record.md), section 4, "Two checks added after the build"). It copies the result into the work folder, where the frozen code looks for it, and calls `timeline.record.main` unchanged. Whether a run "differs" is the frozen code's exit code (1), never this function's judgement.
4. Writes the night's note once, locked for 3,650 days in governance mode (the archive's own mode and length). If no result was stored and the frozen code wrote one tonight, it then stores that result, once, locked, after the note.
5. Emails the owner what waits: the gate, and a later run that differs, each marked as told only after AWS accepted the email. It fails the night, with its files already stored, if the topic has no confirmed subscription, if the subscription count cannot be read (the build takes an unreadable count as zero, so the files are stored first; before the final fix wave it stopped the night before the reads, against the design: [nightly-record-plan.md](nightly-record-plan.md), Deviations 9), or if an email that was due could not be sent.
6. Logs one summary line and sends it as the success ping. Any error is logged, sent to `/fail` with its reason (the error's type and message, never its chain) and raised.

The function never calls data.gov.il and never reads the archive bucket, the site bucket or CloudFront. The stack imports nothing and exports nothing, so a change to it puts no change set on the other four. The settings: 3,008 MB on arm64, the default 512 MB of `/tmp`, a 900 s timeout, one run at a time, no retries (`record-stack/template.yaml`).

**What the function may do** (the role in `record-stack/template.yaml`): read `latest.json` and `models/*` in the model bucket; put, with a lock, under `record-v1/` and read the current `record-v1/result.json`; read and put under `state/`; put under `dry-run/` (never read there; the proof script reads dry runs under the owner's own login); list the record bucket and its versions; publish to its topic and read the topic's attributes. It has no permission to delete an object or a version, to bypass retention, or to change the bucket. Logs: the build uses SAM's default basic execution role, which may write to any log group, as the model's and the publisher's functions have; the design's row said "its own log group" ([nightly-record-plan.md](nightly-record-plan.md), "Design and code" 5 and Deviations 6). The function's own group is `/flights-archive-record/record`, kept 30 days.

**Deploying** (on the owner's go). Run `sh scripts/deploy_record.sh DISABLED` (or `ENABLED`) in a terminal window: the script needs a real terminal to turn echo off and to ask for confirmation. The state is always given, and no argument is refused, so a redeploy never switches a live schedule off unasked. Before any AWS call, and again just before the build, it refuses:

- a tree with changes no commit holds (a changed, staged or new file; what git ignores does not count);
- a checkout whose four frozen timeline files (`src/timeline/load.py`, `counting.py`, `rates.py` and `record.py`) differ from tag `record-v1`, or a tag it cannot read. It has no override: a change to one of those files is a new version of the record or housekeeping, which the owner rules on ([flight-lookup.md](flight-lookup.md), "The record", condition 2). The guard covers only those four files: `src/model/` already differs from the tag after the lighter build's proven housekeeping, and a change there is the owner's to rule on under the same condition, with no guard.

It then checks that the `flights-sam` profile is the project's user, reads the model bucket's name from the model stack's outputs (refusing a name outside the model bucket's own prefix), and asks for two addresses at its prompts: this check's own healthchecks.io ping address (echo off, never printed; the collector's, the model's and the publisher's checks have addresses of the same form, and none of them is this one) and the address the emails go to. Once the stack has them, each prompt says so and Enter keeps the current one, which the script never reads. It passes the commit, `git rev-parse HEAD`, to the stack for the notes, builds in `record-stack/`, and runs `sam deploy` with `--confirm-changeset`: review the change set, which on the first deploy must hold only new resources in `flights-archive-record`, and confirm. Afterwards the other four stacks show no change. On the first deploy, AWS sends one email to confirm the subscription, and the subscription receives nothing until it is confirmed.

The first deploy left the schedule off (2026-12-22), after the owner had created the healthchecks.io check. The owner's checklist, in [nightly-record-plan.md](nightly-record-plan.md), "Deploy and prove: the owner's checklist", then confirmed the subscription, ran the dry run, the proof, the drill and a first real night by hand, and only then `sh scripts/deploy_record.sh ENABLED`, the same day.

**The order of deploys** is in "The order of deploys", above: a change to `src/model/` or to DuckDB reaches this stack last.

**A run by hand.** `{}` as the payload is a real night, as the schedule's event is, and near the gate it can store the first result, once and for good: it is not a test. The function name, `RecordBucketName` and the topic are the stack's outputs (`RecordFunctionName`, `RecordBucketName`, `RecordTopicArn`). Write the output file outside the checkout (here `/tmp/record-out.json`), so that the deploy script's clean-tree check has nothing to refuse:

```bash
aws lambda invoke --function-name <RecordFunctionName> --invocation-type Event --payload '{}' \
  --cli-binary-format raw-in-base64-out /tmp/record-out.json --profile flights-sam --region il-central-1
```

The summary is the success ping's body in healthchecks.io, and in the log group `/flights-archive-record/record`.

**The dry run** is the same command with `--payload '{"dry_run": true}'`. It does a night's steps 1 to 3 above, then writes the night's note as a file of its own, `dry-run/<UTC time>.json`, and nothing else: no note, no result, no marker, no email. It does not fail on a topic with no confirmed subscription; a count it cannot read still fails it, before anything is read, so that a fault of the deploy shows. It is also the first measurement in a Lambda: seconds by step, memory, disk, and `tzpath`.

**The proof script** compares that dry run with a run on the Mac of the same frozen code on the same model, from this checkout. The script reads both buckets as profile `flights-sam`, which must be the project's user.

```bash
PYTHONPATH=src .venv/bin/python scripts/record_check.py --record-bucket <RecordBucketName> \
  --model-bucket <ModelBucketName> --work <a new folder outside the checkout>
```

It reads the newest dry run's file, and refuses to compare unless this checkout's recorder package, four frozen timeline files and model code are the ones the function ran, naming each that differs and the commit to check out. It reads the manifest of the model build the dry run read (not `latest.json`, which may have moved) and downloads the three tables, each checked against the manifest. When the dry run found a stored result, it reads `record-v1/result.json` again and refuses unless its SHA-256 is the one the dry run found, then places it as the function did. It compares the frozen code's text, byte for byte, and its exit code. Beside the keys, the commit and the fingerprints it prints each side's Python version and `tzdata` version (the function's as its dry run's note records them; `not installed` when there is no `tzdata` package), this machine's zone path (`zoneinfo.TZPATH`: `zoneinfo` opens a zone's file from those folders first and reads the `tzdata` package only for a zone none of them holds, so on the Mac the package's version alone could mislead; the dry run's note holds no zone path, and its summary's `tzpath` does), and the stored result's version id and SHA-256 as the dry run found it, or `stored result: none`. These lines inform and never change the exit code: the text's comparison is the judge. It prints `identical: the record's text, byte for byte, and its exit code` and exits 0 when nothing differs; 1 on a difference or an unexpected error; 2 when it refuses to compare. It never prints the text: both streams of the frozen call go to `record.log` in the work folder, which holds the record's own count, so that file is never published or committed. Nothing is written to either bucket. `--work` must be a new or empty folder.

**The drill** fails on purpose before anything is read, to prove the alert, and sends one test email through the topic: the same command with `--payload '{"drill": true}'`. This function's own check, not the collector's, the model's or the publisher's, should show a failure whose reason says the alert drill of the nightly record and that the test email was sent, and the test email should arrive. A dry run clears the failure. Run the drill after every deploy of this stack, the `ENABLED` one included: the email is the only sign that the address still receives, and it can lapse unseen.

**The summary line** is one JSON line with:

- `action` (`recorded`, `differs` or `dry_run`), `model_build_id` and `exit_code` (the frozen code's: 0, or 1 when the run differs from the stored result);
- `gate`: `not reached`, or the gate's time as the frozen code wrote it. After a run that differs it still says the stored result's gate;
- `result` (`none`, `stored tonight` or `stored`), `note` (the night's note key, empty on a dry run) and `dry_run` (a dry run's file key, empty otherwise);
- `email` (`none`; `sent: <names>`, then one `failed: <name>: <reason>` for each email that failed, all joined by `; `; `not sent: no confirmed subscription`; or `not sent: the subscription count could not be read`) and `subscriptions_confirmed` (the topic's confirmed subscriptions, a whole number; 0 when the count could not be read);
- `seconds` by step (`read`, `record`, `store` and `total`; a dry run has no `store`) and `seconds_left`;
- `memory_mb` (the peak and the function's configured memory) and `tmp_mb` (the peak and the disk's total size, as read);
- `model_fingerprint`, `recorder_sha256` (this package's), `frozen_sha256` (each of the four frozen timeline files'), `commit`, `duckdb`, `python`, `tzdata` (the package's version, or null) and `tzpath` (where the zone data was read from; `[]` means the layer's `tzdata` package).

**The summary carries no count of the record.** It goes to healthchecks.io, which sits outside AWS, so it says only where the gate stands. The emails follow the same rule. The record's counts are in the night's note and in the function's log, both inside the account.

**Where the notes and the result are.** In the record bucket, `RecordBucketName` in the stack's outputs. It has versioning and Object Lock on, is kept when the stack is deleted or the bucket replaced, and nothing expires in it.

- `record-v1/nights/<UTC time>.json`: one note a night, written once and locked. It holds the frozen code's text exactly as written, with its SHA-256 and exit code, and what the text was computed from: the model (build id, fingerprint, each table's SHA-256 and the archive's listing facts) and the code (the commit, the fingerprints, the DuckDB, Python and tzdata versions), and the stored result as the night found it. The text holds the record's counts: read a note at the terminal and keep what it says out of anything public.
- `record-v1/result.json`: the first result, once, locked, the frozen code's file byte for byte; its metadata names the note, the model build and the commit.
- `state/told-gate.json` and `state/told-differs-<12 hex>.json`: markers that an email was accepted. Not locked; the role cannot delete them. A lost marker means one repeated email; the gate's marker also feeds the removal check, whose limits are under "Nothing in this bucket is deleted in the console".
- `dry-run/<UTC time>.json`: a dry run's file. Not locked.

The read-only commands, all with `--profile flights-sam --region il-central-1`:

```bash
# the notes: the newest is the last line, since the keys are UTC times
aws s3 ls s3://<RecordBucketName>/record-v1/nights/ --profile flights-sam --region il-central-1
# read one
aws s3 cp s3://<RecordBucketName>/record-v1/nights/<key> - --profile flights-sam --region il-central-1
# its retention: GOVERNANCE, and a date 3,650 days on
aws s3api get-object-retention --bucket <RecordBucketName> --key record-v1/nights/<key> \
  --profile flights-sam --region il-central-1
# its versions: one
aws s3api list-object-versions --bucket <RecordBucketName> --prefix record-v1/nights/<key> \
  --profile flights-sam --region il-central-1
# the first result's versions: none before the gate, one after
aws s3api list-object-versions --bucket <RecordBucketName> --prefix record-v1/result.json \
  --profile flights-sam --region il-central-1
```

The lock is proved by reading, never by trying to delete.

**Nothing in this bucket is deleted in the console.** The console sends the governance bypass by default, so a delete of a version there succeeds and removes it for good, lock or no lock. A plain upload or a plain delete, in the console or the CLI, puts a new version or a delete marker on top of a locked one. The function checks `record-v1/result.json` each night (the one-version check above): a version or marker on top of the stored result fails the night, which the function cannot undo. Two more checks, added after the build ([nightly-record.md](nightly-record.md), section 4, "Two checks added after the build"), also stop the night before the frozen code runs:

- **A result removed after the gate's email.** The key holds no version and no delete marker, but the bucket holds a version of `state/told-gate.json`. The marker is listed, not read, so a plain delete on top of it does not hide it. That marker is written only after the gate's email was accepted, and the email goes out only once a result is stored, so the result was removed: a version deleted for good.
- **A result without the function's labels.** The function stores the result with three metadata labels: `note` (the key of the night's note), `model-build-id` and `commit`. When the key holds one version, it must carry all three, none empty, and `note` must be a key under `record-v1/nights/` of which the bucket holds a version. A plain upload carries none of them, so one made before the gate is refused, where before it was taken as the stored result. The function's own result fails this check too if its note was deleted for good.

What the night still cannot see: a removal before the gate's email was ever sent (with no marker, a key that lists nothing reads as "no result yet", and the next night stores a new "first" result with every check green); an upload whose labels were copied on purpose from the stored result's; and the notes and markers themselves. A new version or a delete marker on a night's note or on a `state/` marker does not fail the night by itself. Of the markers, the night lists only `state/told-gate.json`, and only when the result's key lists nothing: a marker whose every version was deleted for good reads as no marker, while a delete marker on top of one does not hide it. Of the notes, the night looks only for the one the result names, and a delete marker on top of it still leaves its version there. And a `state/told-gate.json` put there by hand before the gate stops every night with the removal's message, though nothing was removed. Nothing is uploaded or deleted in this bucket by hand, except the remedy below.

**When a night fails on the stored result.** The check shows a failure that begins `StoredResultError`, and its message says which of these the night found at `record-v1/result.json`:

- more than one version, or a delete marker, or a change between the night's listing and its read: a plain upload on top of the stored result, or a plain delete, in the console or the CLI ([nightly-record.md](nightly-record.md), section 4, "What the lock does not do");
- one version without the function's labels, or with labels whose `note` names no note the bucket holds, and not locked (step 1 below tells): an upload by hand, which is a stray;
- one version with the labels and locked (`get-object-retention` shows `GOVERNANCE`), whose `note` names no note the bucket holds: the function's own result, whose note was deleted for good. It is never deleted, and the night stays red until the owner decides what to do;
- no version and no delete marker, though a version of `state/told-gate.json` is listed: the stored result was removed, a version deleted for good; or, if the marker's `note` field names no note under `record-v1/nights/` that the bucket holds, the marker was put there by hand (the limits above). Neither is remedied by hand: the night stays red until the owner decides.

Only a write or a delete from outside the function can cause any of them, by hand, a script or a bug elsewhere. The night then stays red every night until the cause is gone. For the first two, the remedy is the owner's own act, at the terminal, and a write to the record bucket:

1. Read the key's versions: `aws s3api list-object-versions --bucket <RecordBucketName> --prefix record-v1/result.json --profile flights-sam --region il-central-1`. If the function has stored a result, its version is the oldest and the only one locked: `aws s3api get-object-retention --bucket <RecordBucketName> --key record-v1/result.json --version-id <id> --profile flights-sam --region il-central-1` shows `GOVERNANCE` and its date; any other version shows no `GOVERNANCE` retention. If no version is locked, the function has stored no result, and every version and delete marker listed is a stray.
2. Remove only the strays, each by its own version id, from the CLI: `aws s3api delete-object --bucket <RecordBucketName> --key record-v1/result.json --version-id <the stray id> --profile flights-sam --region il-central-1`. S3 deletes the named version permanently when a version id is given (botocore's S3 model, `DeleteObject`, read 2026-12-16). A hand upload carries no lock, since the bucket has no default retention (`record-stack/template.yaml`, the comment on `RecordBucket`); a delete marker is removed the same way, by its version id. An upload made by hand before the gate, without the labels, is the key's only version and is not locked: it is a stray, removed the same way, and the key then lists nothing, as before the gate.
3. Never in the console, and never with `--bypass-governance-retention`.

A removed result is not put back by hand: a copy uploaded by hand is not the function's write, and it passes the night only with the labels copied on purpose, which is the limit above. The night stays red until the owner decides what to do. The gate's email names the note of the night that sent it, and `state/told-gate.json` names the same note: the gate night's, unless its send failed and a later night sent the email. That note is still in the bucket, locked, and holds that night's text. The note of the night that stored the result holds its text exactly, as its `progress` field; every later note records the stored result's SHA-256 as `stored_result.sha256`, which equals the storing note's `progress_sha256`.

**A deleted stack starts an empty bucket.** The bucket is kept when the stack is deleted or the bucket replaced (`DeletionPolicy: Retain` and `UpdateReplacePolicy: Retain`), so its notes and result survive. But a stack created again gets a new, empty bucket, and after the gate the function would store a second "first" result there with every check green. So the stack is switched off with `DISABLED`, never deleted. If it is ever deleted, the old bucket's name goes into the record before a new stack runs.

**The alert** is one healthchecks.io check of its own, period 1 day, grace 1 hour, created before the first deploy, its address kept out of the repository. It gets a start ping and then a success or a failure; a killed night sends no success and is marked down after the grace. A night that never ran (schedule off, function broken, account trouble) leaves the check without a ping for a day and an hour, and an email goes out. The check sits outside AWS: if healthchecks.io is down, no alert goes out. A ping that cannot be sent is logged and never fails the night.

**The emails** go through an SNS topic in this stack, to the address given at the deploy prompt. There are two, each sent only when something waits:

- **The gate**, on the first night the frozen code writes a `result.json`, or on any later night that finds a stored result and no `state/told-gate.json`, so a night that failed before sending is made up. It gives the gate's time, whether each of the four signs passed, the key and version id of the stored result and the command that reads it, and what waits. It gives no count and no lift.
- **A later run that differs**, once for each differing text (the marker's name carries the first 12 hex characters of the text's SHA-256). The stored result stands. The email names the night's note, which holds tonight's text; the stored result is the object at `record-v1/result.json`, and the function's log holds both. It asks for the cause to be found and written beside the result. A run that differs is a good night, not a failed one: the summary says `differs`, and the email carries the news.

A marker is written only after AWS accepted the email. A failed send is logged, and fails the night once its files are stored; the next night tries again. The drill also sends one test email. The check reports the failures, which is how the owner hears of a night that could not tell them.

**The memory rule** is proposed, and the owner's to set: act when memory passes 2,400 MB on the function's own figure, `memory_mb.peak`, as for the model's function (see above; AWS's `REPORT` line counts more). The rules for acting on the seconds are set after the first seven nights ([nightly-record.md](nightly-record.md), "Sizing").

**Switching it off.** `sh scripts/deploy_record.sh DISABLED` (press Enter at both prompts to keep the addresses, as on any redeploy). What is stored stays, and a locked note or result cannot be removed before its date short of a deliberate governance bypass. Do not delete the stack (see above).

**Cost**: see [nightly-record.md](nightly-record.md), "Cost".

## Timeline

`src/timeline/` turns the model into a static site, "Will It Fly?": a front page that leads with "Find your flight", the chance table and the total; a page per flight number with its chances (cancelled, and delayed an hour or more), what they were worked out from, its days as a strip and what changed on each; a page per day; and a page of every cancellation. The wording never claims more than the airport's list showed (a cancellation's time is a range and its notice a range or a lower bound; delays only at an hour or more; no operators), and every page cites the source and says it is unofficial. Pages, words and checks: [site-redesign.md](site-redesign.md) and [flight-lookup.md](flight-lookup.md); v1 and the publishing decision: [timeline.md](timeline.md). Published at https://dt4564wsgvijr.cloudfront.net since 2026-10-30; my reading of the data.gov.il terms is that they allow publishing it ([terms.md](terms.md)).

```bash
mkdir -p data/inputs   # the stored weather files go here; empty, the site builds the same pages for now
PYTHONPATH=src .venv/bin/python -m timeline.build --model data/model --inputs data/inputs --out site
.venv/bin/python -m http.server -d site 8000   # then open http://localhost:8000
```

On the night a half's test would close, the command refuses with exit code 2: only the nightly function takes a verdict. Build from the last published build instead (`scripts/fetch_published.py`).

Publishing (live since 2026-10-30; since 2026-12-10 a function publishes every night, see "Nightly site publish" above, and the hand upload below is the fallback, which lasts until the next night): a separate stack, `site-template.yaml`, serves the site from a private S3 bucket through CloudFront, and `sh scripts/publish.sh` uploads a build after checking the AWS identity, the build marker, the banned phrases and words, the built-by placeholder (which stops any upload while it is still there), the source, unofficial and estimates lines on every page, and a "Worked out from" line on every flight page that gives a chance. Both write to AWS, so each runs only when I approve it; design, takedown and cost in [publishing.md](publishing.md).

## Cost

**About $1 a month at AWS's list prices**, before the two alarms and the container trial, which are listed under the table. Worked out on 2026-12-29 from AWS's public price files for il-central-1 (published 10 to 17 December 2026) and measured use: the collector's 30 days from 29 November to 28 December, and the last four nights of the nightly jobs.

| A month at the present pace | List price |
|---|---|
| Collector and archive: 21,600 checks, 2,843 boards, 2,882 receipts, 0.29 GB stored | $0.16 |
| Nightly model build: 267 s a night, 11,638 files copied | $0.49 |
| Nightly site publish: 141 s a night, 1,385 files uploaded, the forecast model's rehearsal included | $0.40 |
| Nightly record: 11 s a night | $0.01 |
| **Total** (added up before rounding) | **$1.07** |

- **The two alarms** add at most $0.80 a month ($0.60 for two metrics, $0.20 for two alarms), and nothing inside AWS's free allowance. [alarms.md](alarms.md), "Cost", says $0.70: what they added when they replaced an older alarm.
- **The container trial** adds about $0.35 to $0.40 a month until it is removed ([above](#nightly-model-build-as-a-task-on-trial-not-taking-over)).
- **It grows with the archive**, to perhaps $3 to $4 a month after a year: every night the model build copies the whole archive and the site publish uploads every page. The estimates are in [nightly-model.md](nightly-model.md), [nightly-site.md](nightly-site.md) and [forecast-model.md](forecast-model.md), each under "Cost".
- **Lambda's free allowance** is not taken off. CloudFront is the one line taken as free, inside its own allowance ([publishing.md](publishing.md), "Cost"). Logs, emails and schedules come to under a cent each.
- **Storage requests are counted from the code and the stored files**, since AWS does not count them for these buckets.
- **Not checked against a bill:** the account also runs another project, and the two are not split there.
