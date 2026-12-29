# The nightly record (q33)

Grade: production-lean, as the two nightly functions were built ([nightly-model.md](nightly-model.md), [nightly-site.md](nightly-site.md)): tested code, a mutation check (the code is broken on purpose and a test must fail), a fresh review before anything ships. Cheap, boring infrastructure: one function, one schedule, one small private bucket, one email topic. The grade is assumed. It is mine to change.

Status: approved by me on 2026-12-16, with every designer's call as written; built to [nightly-record-plan.md](nightly-record-plan.md); live since 2026-12-22, its first scheduled night 2026-12-23 ("The first deploy, dry run, proof and first night"). Where the build goes further than this design (the function's logs permission, and a subscription count the night cannot read) is in that plan's Deviations 6 and 9. Designed 2026-12-16. The design and its measurements are an agent's (Fable 5.2). I skipped the question round, so every open point is a designer's call, listed at the end. Nothing here had run in AWS then. It was revised the same day after a fact check and a builder check of the first draft; what changed is marked in the list of designer's calls. File and line references were written at commit 55a4616 and brought up to date on 2026-12-22.

Data: Israel Airports Authority, published on data.gov.il (dataset `flydata`). The counts here are of archived boards, not official figures.

The frozen test of the four signs is the program `timeline.record`. It writes `progress.json` on every run and `result.json` once, when the gate is reached (`src/timeline/record.py:14`, `:319`, `:326`). Both go to a folder on the machine that runs it. On 2026-12-10 I decided that this moves to AWS before the gate ([nightly-site.md](nightly-site.md), "My calls", 7; `docs/nightly-site.md:34`). That design says the record "keeps writing its files on the Mac for now" (`docs/nightly-site.md:51`). It does not: on 2026-12-16 no `progress.json`, `result.json` or `record-v1` folder existed anywhere in the working copy. Nothing was lost by that. Each run counts from the whole model, not from the run before (`src/timeline/record.py:218-241`). But today nobody would notice the gate, and the first result would be whatever file a person happened to write on whatever day they remembered.

## The short answer

- **A third nightly function, in a stack of its own.** At 02:20 UTC it reads the newest model, runs `timeline.record` unchanged, and keeps what it wrote in a private bucket.
- **Two jobs.** It notices the gate on the first night a model shows it, and emails the owner. It stores the first result once, where the function cannot replace it and where S3 keeps the first version.
- **Every night leaves a note.** One small object, written once and locked: the record's figures that night, and the model build, the boards and the code they came from.
- **The frozen code stays the only judge.** The function copies the stored first result into the folder where `timeline.record` looks for it, then calls it. Whether a later run "differs" is decided by the frozen code, as on the Mac.
- **Write-once is three things here, and each has a limit.** A put condition, a role that cannot delete, and Object Lock in the archive's own mode. Object Lock protects a version, not a name, so the function also checks every night that the result has exactly one version and that the object it reads is that version.
- **This proves nothing the tag does not.** The bucket is private. The freeze is still the public tag `record-v1`. What changes is who runs the record and who holds its files.
- **Alerts as the other two functions have them**: a healthchecks.io check of its own for failed, killed and missing nights. One email topic for the two things that wait for the owner: the gate, and a later run that differs.
- **No running count leaves AWS.** The nightly summary and the emails say where the gate stands and where to read the figures. They carry no count.
- **The gate's date is unknown.** Mid-January 2027 is the earliest. The 60 days end at 2027-01-14 22:00 UTC, which is 15 January in Israel, and the first night that can show the gate is about 17 January.
- **The re-test's start is left to a named follow-on.** That departs from the item as I queued it. What the dated publish notes will need is written down here.
- **Cost.** About 3 cents a month at list price today, about 15 cents a year on. Run length is assumed.
- **Not measured: a Lambda.** On the Mac the record takes about 4.7 s and 380 MB on today's model. The first run in AWS took 6.4 s and 486.9 MB ("The first deploy, dry run, proof and first night").

## My calls that this design carries out

1. **The record moves to AWS before the gate**: "nightly, to private write-once storage, never the site bucket. The running counts stay unpublished." (`docs/nightly-site.md:34`, 2026-12-10.)
2. **Every publish leaves a dated note**, so that the re-test's "first uploaded" moment can be read long afterwards (`docs/nightly-site.md:37`).
3. **The first stored result stands.** A later run that differs is shown beside it, with its cause, and never replaces it (`docs/flight-lookup.md:714`, 2026-11-15).
4. **The freeze is the tag, not a daily job.** In November I did not take "a scheduled job that writes each day's figures to write-once storage" as the way to freeze the test (`docs/flight-lookup.md:82`).
5. **No code wraps or patches a frozen module, even at run time.** Other code reads their outputs (`docs/nightly-site.md:71`; `src/nightly/measure.py:4-6`, 2026-11-19).
6. **An email means "act".** A function emails only when something waits for me (`docs/nightly-site.md:36`).

## What this is, and what it is not

Call 4 and this design can look alike: a job that writes figures to write-once storage every night. They answer different questions.

- **November's question was what freezes the rule.** The answer was the tag. The design said why a daily file would add nothing: "a daily file in a private bucket would be no more checkable than a tag" (`docs/flight-lookup.md:716`). That stands. Nothing here freezes anything.
- **This design's question is who runs the record and who holds its files.** That is operations and custody.
  - Operations: the record runs every night with no person and no Mac, and the gate is noticed on the first night a model shows it.
  - Custody: the first result is written by a schedule, not on a night somebody chose. The function cannot replace it. S3 keeps the first version with its own date. Each night's note names the boards it was counted from, so any night's figures can be counted again from the archive by the tagged code.
- **What it does not do.** A reader still cannot check the record: the archive and this bucket are private. What a reader can check is unchanged: the rule existed, in public, before the flights it is scored on (`docs/flight-lookup.md:716`). The account's own administrator can still cover an object, or remove one with a deliberate bypass ("Storage" below). No page and no document should say these files prove the record.

## Goals, non-goals, anti-goals

Goals:

- Every night the frozen test runs in AWS on the newest model, with no person.
- Each night's figures are kept once, with what they were computed from.
- On the first night a model shows the gate, the first result is stored once and the owner is emailed.
- A later run that differs from the stored result is kept beside it, and the owner is emailed.
- A failed, killed or missing night reaches the owner.
- The function's figures are the Mac's: the same model gives the same bytes, proved before the schedule goes on.

Non-goals, each a follow-on of its own:

- **Publishing the result.** After the gate the result goes on "How this works" either way (`docs/flight-lookup.md:86`, `:687`). That is new words and a deploy, on my go.
- **Showing a sign's split, and starting the re-test.** See "The re-test".
- **Making the record checkable by a reader.** Publishing the derived tables is listed as suggested and out of scope (`docs/flight-lookup.md:905`).
- **The model function's growth.** Its own design holds that ([nightly-model.md](nightly-model.md), "Sizing").

Anti-goals. Each would make this a failure even if a note is written every night:

- The first result is replaced, or a second "first" result is written, and every check stays green.
- The gate is reached and the owner does not hear.
- A running count or a sign's figure reaches the site bucket or a public page.
- The function wraps or patches a frozen module, or decides by itself that a run "differs".
- The function can read the raw archive, or write the site.
- A deploy of this stack puts a change on another stack.
- An email that asks nothing of the owner.

## Constraints

- **The frozen record.** `src/model/`, `src/timeline/load.py`, `counting.py`, `rates.py` and `record.py` do not change. No code wraps or patches them. Other code may call them unchanged and read what they write.
- **The publisher may not import `timeline.record`.** A test holds that (`tests/test_publisher_handler.py:770`, `:819`). It stays.
- **A stack per live thing**, so a deploy of one cannot change another (`docs/nightly-site.md:73`).
- **Personal AWS account only**, region il-central-1. No secrets in the repository: no ping address, no credentials, no email address.
- **Deploys, invokes, schedule changes and pushes are the owner's.**
- **Every proposal carries a monthly cost.**

## What was measured, and how

All on 2026-12-16, on the development Mac that [nightly-model.md](nightly-model.md) describes, with other work running (load average about 3.1). Each line is one run.

The command, with `M` a folder holding a model's tables and `O` a new scratch folder outside the repository:

```
/usr/bin/time -l env PYTHONPATH=src .venv/bin/python -m timeline.record --model M --out O
```

| Model (its newest board, UTC) | Seconds | Peak memory footprint | Largest resident size |
|---|---|---|---|
| a local build, 2026-11-17 20:32 | 1.75 | 188 MB | 210 MB |
| build `20261210T074913Z-6beddde9`, 2026-12-10 07:46 | 3.61 | 345 MB | 407 MB |
| build `20261216T014015Z-6b6b21eb`, 2026-12-16 01:30 | 4.61 | 377 MB | 437 MB |
| the same build, with `TZ=UTC` | 4.69 | 387 MB | 415 MB |

- **The same bytes.** The two runs on the 2026-12-16 build, one in the Mac's own zone and one in UTC, wrote the same `progress.json`: 2,459 bytes. A run by the main session earlier that day wrote the same bytes again.
- **Every run exited 0 with the gate not reached**, and wrote no `result.json`.
- **The running counts are not given here**, nor anything that bounds them. They stay unpublished (call 1).
- **Growth**, by the newest boards' times: 22.5 days from the first model to the second, 5.7 days from the second to the third. The peak memory footprint grew by 7.0 MB a day over the first stretch. Over the second it grew by 5.6 or 7.3 MB a day, by one run or the other of the last build. Over both together it grew by 6.7 or 7.1 MB a day. The run time grew by 0.08 s a day over the first stretch and by 0.17 or 0.19 s a day over the second, so faster than a straight line. These are lines through three builds.
- **The frozen files.** `git diff record-v1 -- src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py` printed nothing: the four frozen timeline files are the tag's, byte for byte.
- **The 2026-12-16 build** holds 27,983 flight rows and 107,676 observation rows, by its manifest. Its three tables that the record reads are 9.3 MB.

What a Lambda will need is a guess from the publisher's first dry run. Its build took 17.0 s in AWS against about 10.4 s on the Mac, and 472.8 MB by the function's own figure against about 420 MB on the Mac (`docs/nightly-site.md:104`, `:450`). By those ratios the record would take about 8 s and about 430 MB today.

## Where it runs

**1. A third nightly function in a stack of its own. Designer's call.** It reads the model bucket and writes a bucket of its own. It costs one more stack, layer and deploy script to keep. Its role is neither the archive's reader nor the site's writer. A deploy of it puts no change set on the live model or the live publisher.

**2. Inside the model's function.** The model is already on its disk. Not picked. By AWS's count that function sat at 2,991 to 3,008 MB of its 3,008 MB on every night from 2026-12-11 to 2026-12-16, and it took 174 to 214 s of a 900 s limit that it is growing towards (`docs/nightly-model.md:229-245`, `:184`). Its role reads the raw archive. A fault in the record would have to be kept from failing a good model night.

**3. Inside the publisher, or in its stack.** Not picked. I kept the record out of that work (call 1), and a test bars the import. The publisher's role writes the public bucket, so the running counts would sit one mistake away from it. A record deploy would put a change set on the live publisher. The lock is not a reason either way. AWS: "You can enable Object Lock for an existing S3 bucket by using the Amazon S3 console, the AWS CLI, AWS SDKs, or Amazon S3 REST API."

**4. The Mac, on a timer.** Not picked. The Mac is not always on, and a file on it can be replaced by anyone at its keyboard. That is today's arrangement with a clock added.

**5. A scheduled GitHub job.** Not picked, for the reason already on record twice: it needs a trust from GitHub into the account that holds the archive (`docs/nightly-site.md:121`).

## The design

Names in this section (`flights-archive-record`, `src/recorder/`, `scripts/deploy_record.sh`, the keys) are proposals. The plan settles them.

### What one night does

1. Pings `/start` on its healthchecks.io check and empties its work folder under `/tmp`.
2. Checks that DuckDB has nothing installed beyond its built-in extensions. Asks the email topic how many confirmed subscriptions it has.
3. Reads `latest.json` from the model bucket once. Refuses a model built by other model code.
4. Downloads the three tables the pointer names and checks each one's size and SHA-256.
5. Lists the versions of the stored result. None: there is no result yet. Exactly one version and no delete marker: the function reads the current object, checks that its version id is the listed one, and copies it into the work folder, where the frozen code looks for it. Anything else stops the night. So do a key that lists nothing while the gate's marker is listed, and a result without the function's labels (section 4, "Two checks added after the build").
6. Calls `timeline.record.main()` unchanged, with the work folder as the current folder. Reads its exit code and the files it wrote.
7. Writes the night's note, once, locked.
8. If no result was stored and the frozen code wrote one tonight, stores it, once, locked.
9. Emails the owner if something waits: the gate, or a run that differs. Records each as told only after AWS accepted the email.
10. Fails the night if the topic has no confirmed subscription, or if an email that was due could not be sent. Everything above is already stored.
11. Logs one summary line and sends it as the success ping.

Any error is logged, sent to `/fail` with the reason, and raised. The function never calls data.gov.il.

### 1. Trigger

**A schedule of its own: `cron(20 2 * * ? *)`, 02:20 UTC** (designer's call).

- The model's function starts at 01:40 UTC with a 900 s timeout, so it has ended by 01:55 (`model-stack/template.yaml:74`, `:138`). A template test holds this start at or after that, as the publisher's test does (`docs/nightly-site.md:151`).
- 02:20 is also after the publisher's latest end, 02:15 (`publish-stack/template.yaml:96`, `:172`). Nothing needs that today. The re-test's follow-on will read the night's publish note, and then needs no schedule change.
- Not an S3 event on `latest.json`: it would tie this stack to the model's, as the publisher's design found (`docs/nightly-site.md:149`).
- No retries, an event older than 60 s is dropped, and one run at a time, as in the other two stacks (`publish-stack/template.yaml:98`, `:106-108`).
- `ScheduleState` is a parameter that defaults to `DISABLED`, and the deploy script always names the state.

### 2. Reading the model

The publisher's reader, as it is: `latest.json` read once, exactly the keys it names fetched, each checked by size and SHA-256, the bucket never listed (`src/publisher/source.py:34-53`, `:84-100`). The record reads the same three tables the site does, through the same frozen loader (`src/timeline/load.py:23-31`).

- **A model built by other model code is refused** (designer's call), as the publisher refuses it (`src/publisher/source.py:56-68`). The record's figures belong to one version of the model. The price: a deploy that changes `src/model/` or DuckDB is now followed by two more the same day, the model's first. If one is forgotten, that function's night fails, the owner is told, and nothing is lost.
- **No "nothing new" shortcut** (designer's call). If the pointer has not moved, the night runs again on the same model and writes a note with the same figures and tonight's time. A shortcut needs a state file that is overwritten, and this bucket holds nothing that is overwritten. A repeat costs one small object.
- **No freshness stop** (designer's call). The publisher stops on a board more than 26 hours old because a stale site is public (`docs/nightly-site.md:235`). A stale model is already reported twice, by the model's check and by the publisher's. The record loses nothing on a stale night.

### 3. Running the frozen code

The function calls `timeline.record.main(["--model", <the tables' folder>, "--out", <a folder in the work folder>])`, the same call `scripts/tagged_check.py` makes on the Mac (`scripts/tagged_check.py:146`). It changes nothing in the module, and passes it nothing but those two folders.

What the frozen code does with them (`src/timeline/record.py:312-333`):

- It writes `<out>/record-v1/progress.json` on every run.
- If the gate is not reached and no `result.json` is in that folder, it returns 0.
- If the gate is reached and no `result.json` is there, it writes one, opened so that an existing file is never replaced, and returns 0.
- If a `result.json` is there, it compares it with this run's text. Equal returns 0. Different prints both, keeps the stored one, and returns 1. That covers a run that no longer reaches a recorded gate.

**Copy, then run** (designer's call). A Lambda has no folder that lasts. So before the call the function puts the stored first result, if there is one, at `<out>/record-v1/result.json`. The frozen code then meets exactly what it would meet on a machine that had kept its folder. It stays the only judge of "differs". This is the model function's pattern: copy what the frozen code reads onto the disk, then call it unchanged ([nightly-model.md](nightly-model.md), "Copy, not read").

Not taken: the function comparing two texts itself, or calling the module's inner functions and writing the files itself. Either would be a second copy of the frozen rule "the first stored result stands", outside the frozen code.

What the function reads afterwards:

- **The exit code.** 0 and 1 are the two answers above. Any other fails the night.
- **`progress.json`.** It must be there and must be JSON. Its bytes are tonight's text. On an exit of 1 it is the differing run's text: the frozen code writes the same text to `progress.json` as it would to `result.json` (`src/timeline/record.py:319`, `:326`).
- **`result.json`**, when none was copied in and one is there now: the gate was reached tonight. It must be the same bytes as tonight's `progress.json`, or the night fails with nothing stored as a result.

The folder name `record-v1` is read from the module (`TAG`, `src/timeline/record.py:38`), never typed a second time. A later version of the record gets its own folder and its own prefix by that alone.

The frozen loader opens DuckDB with its defaults, and a Lambda's code folder is read-only, so the work folder is made the current folder for the call, as in the publisher (`src/publisher/handler.py:307-317`).

### 4. Storage, and what "write-once" means for each file

A bucket of its own, in this stack, made with Object Lock and versioning on, as the archive bucket is (`template.yaml:34-41`).

```
record-v1/nights/20261217T022031Z.json   every night: what the record said, and what it was computed from
record-v1/result.json                    once: the first result, the frozen code's file byte for byte
state/told-gate.json                     once: the gate's email was accepted
state/told-differs-<12 hex>.json         once for each differing text: its email was accepted
dry-run/20261217T101500Z.json            a dry run's file, for the proof
```

**The night's note** is one JSON object (designer's call), written with one request. It holds:

- when the run was, and the frozen code's exit code;
- the text of `progress.json` exactly as the frozen code wrote it, and its SHA-256;
- the model: its build id, its fingerprint, the SHA-256 of each table read, and the manifest's facts about the archive (for `receipts/` and `raw/`: the objects, the bytes, the newest key and the listing's SHA-256);
- the code: the commit the function was deployed from, the SHA-256 of each of the four frozen timeline files, a fingerprint of the function's own package, and the DuckDB, Python and time-zone data versions;
- the stored result as the run found it: its SHA-256 and version id, or nothing;
- a format number.

The archive facts are copied in because the model bucket deletes a build after 30 days (`src/nightly/output.py:31`). With them, the boards behind any night can be laid out again from the archive: every key up to the newest one, checked against the listing's digest (`docs/nightly-model.md:285`). That is what makes a stored figure recomputable, and it is the only sense in which these files can be checked.

**The first result** is stored as the file itself, byte for byte, so that copying it back in step 5 is a plain copy. Its S3 metadata names the night's note, the model build and the commit. The note is written first, so the result never names a note that is missing.

**What stops a second write, and what stops a removal:**

| File | A second write | Removal |
|---|---|---|
| A night's note | The put carries `If-None-Match`, and the key carries the second | Object Lock; the role cannot delete |
| The first result | The put carries `If-None-Match`; the frozen code writes a result only when none is in its folder; the one-version check | Object Lock; the role cannot delete |
| A "told" marker | The put carries `If-None-Match` | Not locked. The role cannot delete. A lost marker means one repeated email |
| A dry run's file | The put carries `If-None-Match` | Not locked |

- **The put condition.** Every write in this bucket uses the model function's `put_new`, which sends `If-None-Match: *` (`src/nightly/bucket.py:95-98`). AWS, for a bucket with versioning: "if there's no current object version with the same name, or if the current object version is a delete marker, the write operation succeeds. Otherwise, it results in a failed write operation with a `412 Precondition Failed` response."
- **The lock** (designer's call): the archive's own mode and length, governance mode for 3,650 days, set on each put under `record-v1/` as the collector sets it (`template.yaml:27-31`; `src/collector/store.py:46-58`). The first result is counted from the archived boards. Locking it harder than the boards it can be recounted from would add nothing. Compliance mode was considered: AWS says of it that "a protected object version can't be overwritten or deleted by any user, including the root user in your AWS account". It was not taken, because it would not make the result any more checkable by a reader, and a mistake under it cannot be undone for ten years.
- **What the lock does not do.** AWS: "Retention periods and legal holds don't prevent new versions of the object from being created, or delete markers to be added on top of the object." A plain upload to the same key makes a new version on top. A plain delete adds a delete marker, and AWS says "that marker becomes the current version of the object". A read then finds nothing: "Amazon S3 behaves as if the object was deleted". And a conditional put succeeds again, by the sentence quoted above. In both cases the first version is still there, locked, with its date. But a function that only read the current object would be fooled.
- **So the function checks** (designer's call). Each night it lists the versions of `record-v1/result.json`. No version means no result yet. One version and no delete marker is the stored result. The function then reads the current object and checks that the version id S3 returns with it is the listed one, so a write between the listing and the read is caught too. A plain read of the current object needs no version permission ("Stack and permissions"). Anything else stops the night with a message that says what it found, before the frozen code runs. The role cannot make either case: it has no delete permission, and its only write is conditional. The check is for a hand, a script or a bug elsewhere.
- **A write that raced.** If a result appears between the listing and the put, the put is refused, the night fails, and nothing is replaced. The next night finds one version and compares against it.
- **A result put that fails on the gate night** (designer's call). The note is written before the result. If the result's put then fails, the night fails and the owner is alerted, with no result stored. The next night stores whatever its own run writes. That is normally the same bytes, because the test reads up to the gate and no further whenever it runs (`src/timeline/record.py:199-202`). It need not be: a later run can differ (`docs/flight-lookup.md:714`). So the first stored result can be a later night's than the first computed one. The failed night's note still holds that night's text, locked, so a difference can be seen afterwards. The function does not look for it. Not taken: refusing to store a result when an earlier note already recorded a gate. The function would have to read its own notes back and rule on which result is first, a second judge beside the frozen code. And the only way out of that refusal would be a result placed by hand.
- **The limit, stated.** Governance mode can be bypassed by a login that holds `s3:BypassGovernanceRetention` and says so in the request. AWS adds: "By default, the Amazon S3 console includes the `x-amz-bypass-governance-retention:true` header." So in this bucket nothing is ever deleted in the console. The same holds for the archive bucket today.

**Two checks added after the build** (approved by me on 2026-12-16). The one-version check above left two holes, both from a hand at the console or the CLI. A version deleted for good (the console sends the bypass by default) leaves the key listing nothing, as before the gate, so the next night would store a new "first" result with every check green, and send no email, the gate's marker being there. And a plain upload before the gate makes one version, which the night would take as the stored result: if its text parsed, the gate's email would go out early, and its marker would leave the real gate with none. So the night also stops, before the frozen code runs, in a night and in a dry run: when the key holds no version and no delete marker but the bucket holds a version of `state/told-gate.json`, listed so that a delete marker on top of it hides nothing (the marker is written only after the gate's email was accepted, and that email goes out only once a result is stored, so a marker with no result follows a removal); and when the key's one version lacks any of the three metadata labels the function stores it with (`note`, `model-build-id` and `commit`, none empty), or its `note` is not a key under `record-v1/nights/` of which the bucket holds a version, matched as the exact key. Both checks use what the role could already do: list the marker's and the note's versions, and read the result (the reply carries its metadata). Their limits: a removal before the gate's email was ever sent leaves no marker, and reads as no result yet; labels copied on purpose from the stored result's pass; and the notes and markers themselves are not checked (a marker whose every version was deleted for good reads as no marker, and a delete marker on top of the result's note leaves its version there). Two cases stop the night though no hand put a result there: the function's own result whose note was deleted for good, and a `state/told-gate.json` put there by hand before the gate, which stops every night with the removal's message though nothing was removed.

A bucket-policy rule that refuses any upload without the put condition was left out of the publisher's build as unproven (`docs/nightly-site.md:300`, `docs/nightly-site-plan.md:217`). It is left out here for the same reason.

### 5. A later run that differs

After the first result is stored, each night's run is compared with it by the frozen code. An exit of 1 means it differs.

- **It is kept beside the first.** That night's note already holds the differing text and the exit code, written once and locked. Nothing more is stored.
- **The owner is emailed, once for each differing text** (designer's call). The marker's name carries the first 12 hex characters of the text's SHA-256. The same text the next night sends nothing. A new text sends again.
- **The night is good, not failed** (designer's call). Once a run differs, later runs will differ too. A check that is red every night can no longer report a real failure. The email carries the news, and every night's summary says `differs`.
- **What the email asks.** To find the cause, which is one of two kinds: the stated limits of reading the full model, or a housekeeping change (`docs/flight-lookup.md:714`). And to write the cause beside the result where it is published. The first result stands either way. The email gives no figure: it names the night's note, where both texts can be read.

### 6. The gate, and how the owner hears

- **When.** On the first night the frozen code writes a `result.json` (step 8).
- **How.** One email through an SNS topic in this stack, the pattern of the collector's and the publisher's topics (`template.yaml:122-127`; `publish-stack/template.yaml:63-68`). It gives the gate's time and, for each sign, whether it passed. It gives the key and version id of the stored result and the command that reads it. It carries no count and no lift: those are read from the stored file. It says what waits: the result goes on "How this works" either way; a sign that passed opens the two follow-ons under "The re-test".
- **Once.** `state/told-gate.json` is written only after AWS accepted the email. Every night that finds a stored result and no marker sends it. So a night that failed before sending is made up the next night.
- **A send that fails, fails the night** (designer's call). This departs from my decision of 2026-12-10 for the publisher, where a failed notification is the one fault a good night tolerates (`docs/nightly-site.md:361`; `docs/operations.md:205`). There the site was the night's work and the email a side matter. Here telling the owner is half the job. The files are stored first. Then the night goes red with the reason, and the owner hears through the other channel.
- **A topic with no confirmed subscription fails the night** (designer's call). An email subscription can be ended from any SNS email in two clicks, and this topic may send nothing for months, so the path can rot unseen (`docs/nightly-site.md:362`). `GetTopicAttributes` returns `SubscriptionsConfirmed`, "The number of confirmed subscriptions for the topic." The function reads it each night. At zero it sends nothing, marks nothing as told, stores the night's files, and fails.
- **Every night's summary says whether the gate is reached**, and nothing countable ("Alerts and the summary"). The row's count is in the night's note and in the function's log, both inside the account.
- **No night before about 17 January 2027 can show the gate.** The 60 days end at 2027-01-14 22:00 UTC (`src/timeline/record.py:39-40`). The gate is then declared only when every counted flight before it has closed, which is 48 hours after its scheduled time (`src/timeline/record.py:184-196`; `src/timeline/counting.py:23`).

### 7. Stack and permissions

**A fifth stack, `flights-archive-record`**, with its own folder, template and `samconfig.toml`, as the model's and the publisher's have. It holds the function, its layer, the schedule, the log group (created first, kept 30 days), the record bucket and the email topic. It takes the model bucket's name as a parameter. It imports nothing and exports nothing. The other four stacks do not change.

| Where | Action | On what |
|---|---|---|
| the model bucket | `s3:GetObject` | `latest.json` and `models/*` |
| the record bucket | `s3:PutObject`, `s3:PutObjectRetention` | `record-v1/*` |
| the record bucket | `s3:GetObject` | `record-v1/result.json` and `state/*` |
| the record bucket | `s3:PutObject` | `state/*` and `dry-run/*` |
| the record bucket | `s3:ListBucket` | so a missing marker answers 404, not 403 |
| the record bucket | `s3:ListBucketVersions` | the one-version check; since the two checks added after the build, also the gate's marker and the result's note (section 4) |
| the email topic | `sns:Publish`, `sns:GetTopicAttributes` | that one topic |
| logs | write | its own log group |

- Nothing names the archive bucket, the site bucket, the publisher's state bucket or CloudFront. Template tests assert each.
- Nothing in the role can delete an object or a version, bypass retention, or change the bucket's settings. Template tests assert each.
- `s3:PutObjectRetention` is what a put with lock headers needs, as in the collector's role (`template.yaml:85-92`). AWS: "To set a retention period, you must have the `s3:PutObjectRetention` permission."
- AWS on the listing: "To use this operation, you must have permission to perform the `s3:ListBucketVersions` action."
- AWS on the read: "If you request the current version of an object without a specific `versionId` in the request header, only the `s3:GetObject` permission is required." The reply carries `x-amz-version-id`, "Version ID of the object." So the role does not hold `s3:GetObjectVersion`, and a template test asserts it.
- **The bucket** is private, with all four public-access blocks, encrypted with S3's own keys, and kept when the stack is deleted, as the archive's and the publisher's state bucket are (`template.yaml:36-37`; `publish-stack/template.yaml:45-46`). No rule expires anything in it.

### 8. Sizing

- **Memory: 3,008 MB** on arm64 (designer's call), the size the other two run at. The record needs about 430 MB today, by the guess above. Scaled by the same ratio, it grows by about 6 to 8 MB a day. At 1,024 MB it would run out in two and a half to three months. The extra room costs about 2 cents a month. Lambda gives processor time in proportion to memory (`docs/nightly-model.md:157`).
- **Timeout: 900 s.** Assumed run: 20 s today.
- **Temporary disk: the default 512 MB.** A night puts about 9 MB of tables on it.
- **A memory rule, proposed here and set on 2026-12-29 (below)**: the model's own line, 2,400 MB on the function's own figure (`docs/nightly-model.md:205`). On a straight line, with the growth scaled by the same ratio as the starting figure, that is about eight to ten months away. That is a guess.
- The loader holds every row in memory, and it is a frozen file. A night that no longer fits is a question for the owner, not a patch (`docs/nightly-site.md:309`).
- The first week's summaries go into this document, and the rules for acting are set then, as for the other two.

The first seven scheduled nights, read from the log group on 2026-12-29. Each one recorded, and there is no error line. Each wrote its note once, and no result yet.

| night (UTC) | total | the record itself | function's memory peak | AWS's "Max Memory Used" | `/tmp` peak |
|---|---|---|---|---|---|
| 2026-12-23 | 10.1 s | 9.3 s | 493.5 MB | 551 MB | 10.1 MB |
| 2026-12-24 | 6.7 s | 5.9 s | 497.1 MB | 554 MB | 10.3 MB |
| 2026-12-25 | 10.7 s | 9.9 s | 508.3 MB | 566 MB | 10.6 MB |
| 2026-12-26 | 10.2 s | 9.4 s | 516.0 MB | 575 MB | 10.8 MB |
| 2026-12-27 | 10.9 s | 10.2 s | 520.8 MB | 582 MB | 10.9 MB |
| 2026-12-28 | 11.1 s | 10.3 s | 528.8 MB | 590 MB | 11.2 MB |
| 2026-12-29 | 11.4 s | 10.7 s | 535.8 MB | 596 MB | 11.5 MB |

Memory grew by about 7 MB a night, inside the 6 to 8 MB guessed above. On a straight line it passes 2,400 MB in about nine months.

**The rules for acting** (my call, 2026-12-29): look into a night whose memory passes 2,400 MB on the function's own figure, or whose total passes 60 s. No alert reports either; the nights are read about weekly, with the other two functions'.

### 9. Alerts and the summary

**One healthchecks.io check of its own**, period 1 day, grace 1 hour, set on healthchecks.io's side. Its address is a secret parameter typed at the deploy prompt.

- A failed night: the `/fail` ping, with the reason. An email at once.
- A killed night: a start and no success within the grace. An email within the hour.
- A night that never ran: no ping for a day and an hour. An email.
- A ping that cannot be sent is logged and never fails the night.
- The drill event, `{"drill": true}`, fails on purpose before anything is read, names its check, and sends one test email through the topic. It is run after every deploy of this stack.

**The summary** is one JSON line, logged and sent as the success ping's body. A sketch:

```
{"action": "recorded", "model_build_id": "20261216T014015Z-6b6b21eb", "exit_code": 0,
 "gate": "not reached",
 "note": "record-v1/nights/<UTC time>.json", "result": "none", "email": "none",
 "subscriptions_confirmed": 1,
 "seconds": {"read": 0, "record": 0, "store": 0, "total": 0}, "seconds_left": 0,
 "memory_mb": {"peak": 0, "size": 3008}, "tmp_mb": {"peak": 0, "size": 512},
 "model_fingerprint": "...", "record_code_sha256": "...", "commit": "...", "duckdb": "1.5.6", "python": "3.13"}
```

`action` is `recorded`, `differs` or `dry_run`. `gate` is `not reached` or the gate's time. `result` is `none`, `stored tonight` or `stored`.

**The summary carries no running count** (designer's call, changed at review). It says only whether the gate is reached: `not reached`, or the gate's time. The summary goes to healthchecks.io, which is outside AWS, so nothing countable leaves the account by it. The emails follow the same rule. The row's count and days are in the night's note, and in the function's log, where the frozen code prints its own line (`src/timeline/record.py:320-321`). The newest note is read with `aws s3 ls` and `aws s3 cp` on `record-v1/nights/`. The first draft sent the gate's two counters, so that the owner could see the gate coming without a command. The owner may restore the two counters.

### 10. Packaging

- The function's code is `src/`, with a package of its own beside `publisher/`. It reuses the model function's bucket and ping helpers and the publisher's reader.
- **The layer** holds DuckDB and `tzdata`, as the publisher's does (`publish-stack/layer/requirements.txt`). The frozen module needs zone data when it is imported (`src/timeline/record.py:37`), and the function reads it from the layer with `PYTHONTZPATH` empty, as the publisher does (`publish-stack/template.yaml:119-120`). DuckDB is pinned equal in all three layers and in `requirements-dev.txt`. `tzdata` is pinned equal in the two layers that carry it and in `requirements-dev.txt`: the model's layer pins only DuckDB (`model-stack/layer/requirements.txt:1`). The test that holds the pins equal gains this layer.
- The deploy script passes `git rev-parse HEAD` to the stack, from a clean committed tree, as the publisher's does (`scripts/deploy_publish.sh:134-143`).
- **The deploy script refuses a checkout whose four frozen timeline files differ from the tag** (designer's call, added at review). Before any AWS call it runs `git diff --quiet record-v1 -- src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py`. It stops on a difference, and on a tag it cannot read. The script has no override. Under condition 2 of "The record" a change to one of those files is a new version or housekeeping (`docs/flight-lookup.md:699`). That is mine to rule on and a design change of its own, and that work is what changes this guard. The guard covers only these four files: `src/model/` already differs from the tag, after the lighter build's proven housekeeping (`docs/flight-lookup.md:701`). Not taken: recording the files' hashes only, where a drift shows after the fact; hashes carried in the function, one more place to update.

## The frozen record

Nothing under `src/model/` changes, nor `src/timeline/load.py`, `counting.py`, `rates.py` or `record.py`.

- The new package imports `timeline.record`, calls `main`, and reads `TAG`. It uses nothing else of any frozen module. A test walks its source and fails on any other use, on any `setattr`, and on any assignment to an attribute of another module, as the publisher's guard does (`tests/test_publisher_handler.py:770-836`).
- It hands the frozen code a folder and reads the folder back. It times the call from outside, as the publisher times `timeline.build.build()` (`src/publisher/handler.py:310`). It does not stub it or catch what it prints. What the frozen code prints goes to the function's log, which is private and kept 30 days.
- In the four frozen timeline files the deployed code is the tagged code: the deploy script refuses anything else ("Packaging").
- "Differs" is the frozen code's exit code. The gate is the file the frozen code wrote. The function computes nothing about the test.
- If the build finds it needs a change in a frozen file, it stops and asks me (`docs/flight-lookup.md:746`).

One thing gets better without a frozen change. On a kept folder, a run killed while writing `result.json` could leave half a file, and every later run would keep it and report a difference (`src/timeline/record.py:274-278`, `:322-332`). Here the stored result is one S3 write, made after the frozen code has returned: whole or absent.

## The re-test: left to a named follow-on

Designer's call: the re-test's start is not built in q33. This departs from the item as I queued it, which put reading the re-test's `--first-upload` from the dated publish notes inside this work. There are two reasons. No code shows a split yet, so no note holds what a reader would look for. And a new note format would touch the live publisher, because one constant numbers the note, the state file and the dry run's file (`src/publisher/notes.py:28`). The follow-on is named here, with what it needs, so that nothing built now closes it off.

In detail. The re-test starts at the next Israel midnight after a sign's split is first uploaded (`docs/flight-lookup.md:662`; `retest_start`, `src/timeline/record.py:244-248`). A split can be shown only after its sign passes at the gate. No code shows a split today: the signs are "shown on no page" (`src/timeline/record.py:4`). So no note can mark a first upload before the gate, and a reader built now would read a field that nothing writes.

Two follow-ons, opened when the gate's email arrives:

1. **The result goes public** (`docs/flight-lookup.md:86`, `:687`). The stored result is private. Its figures reach the site only through words and a deploy, on my go.
2. **The split and the re-test's start**, only if a sign passed.

What the dated publish notes need for the second:

- **A field that says which signs' splits the published pages showed.** Today's note holds the publish time, the model build, the code's fingerprints and the commit, and nothing about signs (`src/publisher/notes.py:36-37`). Only the code that shows a split can fill the field, so it is built with that code. This is the room the note's format number was left for (`docs/nightly-site.md:298`).
- **A format number of the note's own.** One constant numbers the note, the state file and the dry run's file today, and the state's reader refuses any other number (`src/publisher/notes.py:28`, `:110-111`). A new note format must not stop the publisher's next night.
- **The split first goes public through the nightly function.** A hand upload writes no note (`docs/nightly-site.md:296`, `:557`).
- **Nothing else.** The note's `published_at` is already in the form `--first-upload` takes (`src/publisher/notes.py:33`, `:149-154`). The notes are never expired, and their bucket outlives its stack.

What this function then gains:

- One read-only statement in its role on `published/*` in the publisher's state bucket, and that bucket's name as a parameter.
- Each night after a stored result with a passed sign, it finds the earliest note that names the sign. From then on it also calls `main` with `--retest` and `--first-upload`, and keeps `record-v1/retest-<SIGN>/` by the same rules as above (`src/timeline/record.py:313-314`).
- It copies that earliest note into the record bucket, locked. The publisher's notes are write-once by their put condition only.

## Tests and mutation checks

In-memory buckets, an injected clock, ping, mailer and topic reader, and the frozen call passed in as an argument, as the publisher takes its build (`src/publisher/handler.py:242-245`). Each row gets entries in `scripts/mutation_check.py`, picked by target file.

| Part | Test | Breaks that must be caught |
|---|---|---|
| Reading the model | a table whose size or hash differs; a missing pointer; another fingerprint | the fingerprint guard not called |
| The stored result | no version: nothing copied in; one version: copied in byte for byte at the path the frozen code reads; two versions, or a delete marker: the night stops before the frozen code is called; a current object whose version id is not the listed one: the night stops | the version check removed; the current object read without it; the version id not compared; the wrong path |
| The gate's marker without a result (added after the build) | a result deleted for good after the gate's email, with the marker as written and under a plain delete: a night and a dry run stop before the frozen code is called; nothing stored, no email; the `/fail` reason names `StoredResultError`; a marker whose every version was deleted for good, a delete marker alone at its key, is no marker | the marker's check removed; the marker read as its current object; a delete marker taken as the marker |
| The result's labels (added after the build) | an upload by hand before the gate: the night stops, no email, no marker; each label missing or empty; a `note` naming a key never written, the start of a note's key, or a key outside `record-v1/nights/`; the gate night's own result passes the next night, its labels read back; the function's own result whose note was deleted for good stops the night, its message not calling it a hand's | the label check removed; an empty label taken; a note the bucket does not hold, one outside the nights, or one matched by prefix taken |
| The frozen call | exactly `--model` and `--out`; the work folder is the current folder and the old one is restored; exits 0 and 1 handled, any other fails; a missing or unreadable `progress.json` fails | an extra argument; the exit code ignored; an exit of 1 treated as a failure |
| The whole path | a small made-up model through the real `timeline.record.main`: the note's text equals a direct run's bytes; a second night with a stored result | the text taken from the wrong file or altered |
| The night's note | written once, with the lock's mode and date; its key carries the time; its fields; a second write to the key raises and the first stays; none on a dry run or a drill | the put condition dropped; the lock dropped; written on a dry run |
| The first result | stored only when none was stored and the frozen code wrote one; byte for byte; after the note; locked; its metadata names the note; a result that is not tonight's `progress.json` stops the night; never on a dry run | stored when one was copied in; a plain put; stored before the note |
| A raced write | a result that appears between the listing and the put: refused, the night fails, the stored object unchanged | the refusal swallowed |
| A failed result put | the note is written and the put fails: the night fails, no result is stored and no email is sent; the next night stores its own run's result and sends the email | the failure swallowed; an email sent with no result stored |
| A differing run | the note carries exit 1 and the text; the night is good; one email for a new text, none the next night, one more for another text | an email every night; the night failed; the marker written before the send |
| The gate's email | sent when a result is stored and no marker is there; the marker only after the send was accepted; a failed send fails the night after the files are stored and leaves no marker; nothing sent on a dry run; its words carry no count | the marker before the send; the failure swallowed |
| The subscription check | zero confirmed: nothing sent, nothing marked, files stored, the night fails; one: passes | the check removed; failing before the files are stored |
| The summary | the gate's time or `not reached`, and no count: neither counter and no sign's figure | a count added to the summary |
| Pings, the drill, the dry run | as the publisher's tests | as there |
| Imports | only `main` and `TAG` of the frozen module; no patching; no network call but S3, SNS and the ping; the publisher's ban on `timeline.record` still holds | each loosened |
| Template | the permissions table exactly; no delete, no bypass, no bucket settings, no `s3:GetObjectVersion`; no other bucket and no CloudFront named; Object Lock and versioning on; public access blocked; the bucket kept; no rule expires anything; this start at or after the model's start plus its timeout; the schedule off by default; no retries; the sizes | each widened or removed |
| Packaging | DuckDB's pin equal in the three layers and `requirements-dev.txt`; `tzdata`'s equal in the two layers that carry it and `requirements-dev.txt` | a pin changed |
| Deploy script | identity first; the state always given; a clean tree; the commit is `HEAD`'s; any other stack refused; a checkout whose four frozen timeline files differ from the tag is refused, and so is a tag that cannot be read | as in the publisher script's tests; the tag check removed, or narrowed to fewer files |
| Proof script | a text that differs in one byte; another exit code; a fingerprint that differs | a comparison skipped |

CI lints the new template with the other four and counts the new package in its coverage.

## Deploy and prove (each step on the owner's go)

The owner runs `scripts/deploy_record.sh` at the terminal. It follows `scripts/deploy_publish.sh`: the schedule's state is always given, the tree must be clean and committed, the AWS identity is checked, the model bucket's name is read from its stack, and the ping address and the email address are asked for at the prompt and written to no file. It also refuses a checkout whose four frozen timeline files differ from the tag `record-v1` ("Packaging").

1. Before any deploy: the code is merged with its tests, its mutation entries and a fresh review.
2. The owner creates one healthchecks.io check: period 1 day, grace 1 hour.
3. The deploy script with the schedule `DISABLED`. The change set must show only new resources in a new stack. Afterwards the other four stacks show no change, and the collector's next receipt arrives on time.
4. The owner confirms the email subscription from AWS's message, within 48 hours. AWS: "Amazon SNS deletes all other unconfirmed subscriptions after 48 hours."
5. A dry run by hand: `{"dry_run": true}`. It does steps 1 to 6 of a night, stores no note and no result, and sends no email. It writes one file under `dry-run/`: the text, the exit code, the model build and the fingerprints. This is the first measurement in a Lambda.
6. The proof script on the Mac, `scripts/record_check.py`. It reads that file, fetches the same model build, runs `timeline.record` from this checkout into a new folder, and compares the text byte for byte and the exit code. It refuses unless this checkout's fingerprints are the function's. The deploy script has already held the four frozen timeline files to the tag. It exits 0 only when everything matches. Its output goes into this document.
7. The drill: this check goes red, the test email arrives, and the other checks stay green.
8. The first real night, by hand, with the owner watching. Then, read-only: one note under `record-v1/nights/`; `aws s3api get-object-retention` shows governance mode and a date ten years on; `aws s3api list-object-versions` shows one version of it; no `record-v1/result.json`.
9. The deploy script with `ENABLED`. The next morning: a start and a success on healthchecks.io, and a second note.
10. After seven nights: the seven summaries in a table under "Sizing", and the rules for acting set.

The lock is proved by reading, not by trying to delete (designer's call). An attempt in the console would succeed, because the console sends the bypass.

To switch it off: `sh scripts/deploy_record.sh DISABLED`. What is stored stays. It cannot be removed before its date, short of a deliberate governance bypass.

### The first deploy, dry run, proof and first night (2026-12-22)

- **Deploy**, schedule `DISABLED`, from commit b03ef87: the stack `flights-archive-record` was created (11:32 UTC), its schedule `RecordFunctionNightly` is off, and the other four stacks' last-update times did not move (collector 2026-11-02 11:50, site 2026-10-30 09:32, model 2026-12-10 07:45, publish 2026-12-22 11:27 UTC, its own deploy minutes earlier). The bucket has Object Lock and versioning on and all four public-access blocks. The email subscription was confirmed within minutes.
- **Dry run**, 11:35 UTC, the first measurement in a Lambda: model build 20261222T014015Z-6b6b29d4; 6.4 seconds (read 0.4, record 5.7), 893 seconds of the limit left; memory 486.9 MB by the function's own figure and 544 MB by AWS's "Max Memory Used", of 3,008; `/tmp` 9.9 MB; `subscriptions_confirmed` 1; `tzpath` `[]` (the time-zone data is the layer's); DuckDB 1.5.6, Python 3.13.18, tzdata 2026.5. The command was sent twice, nine seconds apart; the two files differ only in `ran_at`.
- **Proof**, on the Mac right after:

  ```
  PYTHONPATH=src .venv/bin/python scripts/record_check.py --record-bucket <RecordBucketName> --model-bucket <ModelBucketName> --work <a new folder outside the checkout>
  ```

  ```
  dry run dry-run/20261222T113538Z.json, read from <RecordBucketName>
  model build 20261222T014015Z-6b6b29d4, read from models/20261222T014015Z-6b6b29d4/manifest.json in <ModelBucketName>
  commit b03ef871dbd44138c3a30594d3b1ed10ee7974a9, the one the function was deployed from
  recorder SHA-256 563fa06faab16780ccbfbbbbd441e1d3ad4f69b9bef69548265b1570c8d4c800: this checkout's equals the function's
  frozen file src/timeline/load.py SHA-256 3d19c49cd4203f9fcaf9c63cf9b3c6741c5c0f4aa1baddb4707c74818f72fec7: this checkout's equals the function's
  frozen file src/timeline/counting.py SHA-256 45a658a61f8e39b72ef64d1246e9f2086d7ce06030f2ba3d2904ea96164ca1b3: this checkout's equals the function's
  frozen file src/timeline/rates.py SHA-256 4bb8696563e3ecc29a337655fa765bfaa86027508925675db79a563651579892: this checkout's equals the function's
  frozen file src/timeline/record.py SHA-256 20bfbaaffffb4a0aa17f45bbb7114cf82ce2d5664fd314248d8215c5aacbe528: this checkout's equals the function's
  model fingerprint 646e2ef55716bf7552aaed86fad754f244ef921737082ef0924e513457aaf7c0: this checkout's equals the function's
  python: lambda 3.13.18, mac 3.13.18
  tzdata: lambda 2026.5, mac 2026.5
  zone path: mac ["/usr/share/zoneinfo", "/usr/lib/zoneinfo", "/usr/share/lib/zoneinfo", "/etc/zoneinfo"], read before the tzdata package; the dry run's note holds none (its summary's tzpath does)
  stored result: none
  text SHA-256: lambda c3546c676a6dfc510fda1a8ae651b4e2887fb9832a712a3b63ade245f13e4795, mac c3546c676a6dfc510fda1a8ae651b4e2887fb9832a712a3b63ade245f13e4795
  exit code: lambda 0, mac 0
  identical: the record's text, byte for byte, and its exit code
  ```

  Exit 0: the function in AWS and this Mac write the same record from the same model, byte for byte.
- **Drill**, 11:40 UTC: the run failed on purpose with "alert drill of the nightly record: nothing was read or written; test email sent". Only this function's check went red, and the test email arrived. A dry run right after it succeeded.
- **The first real night**, by hand, 11:41 UTC: `recorded` in 6.1 seconds. Read back: one note, `record-v1/nights/20261222T114151Z.json`, one version of it, in governance mode until 2036-12-19 11:41:51 UTC (3,650 days on); no `record-v1/result.json`, since the gate is not reached.
- **Live**, schedule `ENABLED`, 11:45 UTC, from commit 27b8925: only the function and its schedule changed. The drill again at 11:46 UTC, and a dry run at 11:47 UTC, which succeeded.

## The Mac's role

- **Development, and the proof.** `python -m timeline.record` on the Mac writes into a scratch folder. The proof is rerun after any change of DuckDB, Python or processor type, as the other two are.
- **Never the record's files.** From the first real night, the record's files are the bucket's. A `result.json` made on the Mac has no standing, whatever it says and whenever it was made.
- **`scripts/tagged_check.py` and `scripts/nightly_check.py` stay as they are.** They run the record on the Mac to compare two models, into their own work folders.

## Cost

Prices are AWS's public price list for il-central-1 as [nightly-site.md](nightly-site.md) recorded them on 2026-12-10 (`docs/nightly-site.md:488-495`). They were not read again.

- Lambda on arm64: $0.0000140001 a GB-second. At 3,008 MB that is $0.0000411 a second.
- S3: $0.0055 per 1,000 PUT or LIST requests, $0.0044 per 10,000 GETs, $0.025 a GB-month.
- The schedule, the emails and the topic's requests: inside their free allowances.
- Logs: $0.50 a GB taken in; a night writes a few KB.
- healthchecks.io: $0 on its free plan of 20 checks (`docs/nightly-model.md:335`). This function's check is one more of them.

| | Today | A year on (a guess) |
|---|---|---|
| Run length assumed | 20 s | 120 s |
| Lambda, one night | $0.0008 | $0.0049 |
| Requests, one night (one or two puts, one listing, about six reads) | under $0.0001 | under $0.0001 |
| Stored (about 6 KB a night, kept) | under $0.01 | under $0.01 (about 2 MB) |
| **A month, list price** | **about $0.03** | **about $0.15** |
| **A month, if the free allowance covers Lambda's memory time** | **under $0.01** | **under $0.01** |

Lambda's free allowance is 400,000 GB-seconds a month across the account (`docs/nightly-site.md:511`). This function would use about 1,800 of them today.

## Changes to other documents

After the deploy. New wording that speaks for the owner is proposed here for my approval. I approved the four sentences as written on 2026-12-22, and the changes were made that day.

**[flight-lookup.md](flight-lookup.md):**

- The table "What is honest now, and what is public" says twice that the test's running counts "stay in local files" (`:685-686`). Its first row is dated 2026-11-12 and its second is headed "After q27". Neither is rewritten. A sentence under the table, proposed:

  > Since the nightly record ([nightly-record.md](nightly-record.md)) the test's running counts are written each night to a private bucket, not to local files. They are still unpublished.

- "When a later run differs" (`:714`) gains, proposed:

  > The first result is stored once in a private bucket by the nightly record function, which emails me when a later run differs ([nightly-record.md](nightly-record.md)).

- "What makes the freeze checkable" (`:716`) gains, proposed:

  > The nightly record's files change nothing here: they are private, and they prove nothing a reader can check.

- "Why 200, in the row" (`:656`) says which of the gate's two conditions binds. A dated note, proposed, with no figure:

  > The gate's date is not known. Mid-January 2027 is the earliest: the 60 days end at 2027-01-14 22:00 UTC, which is 15 January in Israel.

- "How it is built" (`:740`): "writes a local report" gets a pointer here.

**Others**, plain corrections with no new decisions:

- [nightly-site.md](nightly-site.md): call 7 and the non-goal (`:34`, `:51`), "The frozen record" (`:388`) and "The Mac's role" (`:484`) get a pointer here; "mid-January 2027" becomes "mid-January 2027 at the earliest".
- [nightly-model.md](nightly-model.md): "The record" under what was left open (`:505`) gets a pointer here. Its size label "the gate, mid-January 2027" (`:17`, `:66`, `:176`) stays: it is a size, and `:66` already calls that the earliest day. Its lines `:377` and `:411` already give the row's count on two early dates, in a proof's output. They stay (my call, 2026-12-22).
- [operations.md](operations.md): a "Nightly record" section like the publisher's, and "The order of deploys" (`:162`) gains the third deploy.
- `README.md` and `docs/README.md`: a line for the function and an index line for this document.

## What you might not think to ask

- **A locked object can still be covered.** The lock keeps the first version. It does not keep the name. That is why the function counts versions.
- **The console bypasses the lock by default.** In this bucket, as in the archive's, nothing is deleted in the console.
- **A first result that looks wrong still stands.** That is the rule (call 3). The remedy is a cause written beside it, not a second first result.
- **A run by hand is a real night.** `{}` writes a note, and near the gate it can write the first result.
- **The bucket cannot be emptied for ten years**, short of a deliberate governance bypass. Deleting the stack leaves it, and a few megabytes cost nothing. The lock on the bucket is for good. AWS: "After you enable Object Lock on a bucket, you can't disable Object Lock or suspend versioning for that bucket."
- **The first stored result may not be the first one computed.** If the gate night's put fails, the next night's run is the one stored ("Storage").
- **Seeing the count takes a command.** Nothing countable is in the summary or in an email. The night's note and the log hold it.
- **Three deploys now go together.** A change to the model's code or DuckDB needs the model's stack, then the publisher's and this one, the same day.
- **The gate's email comes once.** After it, only the summary says the gate is reached. A missed email delays the news and loses nothing: the result is stored, and the re-test's clock starts only when a split is uploaded.
- **Email can fail where no check sees it.** The subscription count catches an ended subscription. It does not catch a spam folder. It may not catch a bounce either. AWS: "If a subscribed email address results in a bounce, the address is suppressed from further deliveries for 7 days." The drill's test email is the only check of both.
- **The record grows with the history.** Its memory and its seconds both rise every day, and its loader is frozen.
- **UTC and Israel time.** The schedule is in UTC, so the run moves by an hour on the Israeli clock when the clocks change.

## Designer's calls, for my approval

Each is the designer's because my records leave it open. Each is mine to overturn.

1. **A third function in a stack of its own.** Reason: a role that neither reads the archive nor writes the site, and no change set on the live model or publisher. Rejected: the model's function, the publisher or its stack, the Mac on a timer, a GitHub job. *Changed at review: the lock is no longer a reason, since Object Lock can be switched on for an existing bucket.*
2. **Copy, then run: the stored result is placed where the frozen code looks, and the frozen code is the only judge.** Rejected: the function comparing texts itself, a second copy of a frozen rule.
3. **One note for every run, keyed by its time, with no shortcut and no state file.** Rejected: skipping a night whose model has not moved, which needs an overwritten file.
4. **The note is one JSON object with the text inside it; the result is the file itself, its metadata naming its note.** Rejected: two objects a night, which a killed run could leave as one.
5. **The note copies the archive facts from the model's manifest**, because the model's builds are deleted after 30 days.
6. **The lock is the archive's: governance mode, 3,650 days.** Rejected: compliance mode, which no reader could tell apart and which makes a mistake permanent; no lock.
7. **A nightly check that the result has exactly one version and no delete marker, and that the object read is that version.** Rejected: trusting a plain read. *Changed at review: the version id of the object read is checked against the listing.*
8. **A differing run is a good night, with one email for each differing text.** Rejected: a failed night every night from then on.
9. **An email that is due and cannot be sent fails the night, and so does a topic with no confirmed subscription; the files are stored first.** This departs from my decision of 2026-12-10 for the publisher, where a failed notification is the one fault a good night tolerates. The reason: there the email was a side matter, and here telling the owner is half the job. Rejected: a failed send that leaves the night green. *Changed at review: the departure is named.*
10. **No freshness stop.** Rejected: the publisher's 26 hours, a third alert for one fault.
11. **02:20 UTC, on a schedule of its own.** Rejected: an S3 event; 02:00, which the follow-on would have to move.
12. **3,008 MB, the default disk, 900 s.** Rejected: 1,024 MB, which would run out in two and a half to three months. *Changed at review: the figure.*
13. **The summary sent to healthchecks.io carries no running count, only the gate's state. The emails carry none either.** Nothing countable leaves AWS. Rejected: the gate's two counters in the summary, which the first draft had. *Changed at review; the owner may restore the two counters.*
14. **A model built by other model code is refused**, so three deploys go together.
15. **The re-test's start is a named follow-on**, with the notes' needs written down. This departs from the item as I queued it, which put reading `--first-upload` from the publish notes inside this work. Rejected: a reader for a field nothing writes, and a new note format on the live publisher. *Changed at review: the departure is named.*
16. **This document gives no running count, and nothing that bounds one.** Rejected: giving the 2026-12-16 count and days, as [nightly-model.md](nightly-model.md) gives the row's count on two early dates. *Changed at review: no bound either.*
17. **The proof before the schedule goes on**: a dry run in AWS, and a byte comparison on the Mac. *Changed at review: the comparison with the tag moved to the deploy script (call 22).*
18. **The lock is proved by reading, not by trying to delete.**
19. **The "told" markers are not locked.** A lost marker costs one repeated email.
20. **The memory rule: 2,400 MB on the function's own figure**, proposed, mine to set. It is about eight to ten months away on a straight line. *Changed at review: the figure.*
21. **A result put that fails on the gate night is not made up from the note.** The night fails and alerts. The next night stores what its own run writes, normally the same bytes. Rejected: refusing to store a result when an earlier note recorded a gate. *Added at review.*
22. **The deploy script refuses a checkout whose four frozen timeline files differ from the tag `record-v1`, with no override.** Rejected: hashes recorded only; hashes carried in the function. *Added at review.*

## Left to the plan

- Every name: the stack, the package, the scripts, the keys, the event fields, the note's and the summary's field names.
- Whether the publisher's reader is imported from `publisher` or moved to a shared place.
- The locked put: a helper beside `put_new`, and how the in-memory bucket stands in for versions, delete markers and locks.
- The two emails' exact words, and the test email's.
- The proof script's layout, after `scripts/publish_check.py`.
- The layer's folder, and the pin test's third entry.
- A test that ties the template's `record-v1/` prefix to `record.TAG`.
- A `SystemExit` raised by `main`, which is how its argument parser ends on an error, is caught, so that it still sends the `/fail` ping. The publisher's `run()` catches `Exception` only (`src/publisher/handler.py:258`).
- The mutation entries, picked by target file, and what they add to the run time.
- The rules for acting on the seconds and memory, after the first week.

## Sources

Read or run on 2026-12-16.

- This repository at 55a4616: `src/timeline/record.py`, `load.py` and `counting.py` (read, not changed), `tests/test_record.py`, `tests/test_frozen.py`, `tests/test_publisher_handler.py`, `src/nightly/`, `src/publisher/`, `src/collector/store.py`, `scripts/tagged_check.py`, `scripts/deploy_publish.sh`, `scripts/publish_check.py`, the three templates, and the documents linked above.
- Commands: the four runs under "What was measured"; `cmp` of their outputs; `git diff record-v1` and `git diff --quiet record-v1` on the four frozen timeline files, and on `src/model`, which differs. No AWS command was run.
- S3 Object Lock, its modes, versions and deletes: https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock.html
- S3 Object Lock on a new or an existing bucket: https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock-configure.html
- S3 conditional writes, with versioning: https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html
- S3 `GetObject`, its version id, its permissions and a delete marker: https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html
- S3 `ListObjectVersions` and its permission: https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectVersions.html
- SNS `GetTopicAttributes`: https://docs.aws.amazon.com/sns/latest/api/API_GetTopicAttributes.html
- SNS email subscriptions, confirming, unsubscribing, the 48 hours and bounces: https://docs.aws.amazon.com/sns/latest/dg/sns-email-notifications.html

## Unverified

- **A Lambda's speed and memory for the record.** Nothing here ran in AWS. The 8 s, the 430 MB and the 20 s run are estimates, and the ratio behind them is from the site's build, which is different work.
- **The gate's date.** It is not known. Only its earliest is.
- **The growth figures** are lines through three builds, on a Mac doing other work.
- **What SNS answers when a message is published to a topic with no confirmed subscription.** The page read does not say. The design does not depend on it: it reads the count itself.
- **How soon `SubscriptionsConfirmed` falls after an unsubscribe**, and whether an address suppressed after a bounce still counts in it.
- **Whether the owner's AWS login holds `s3:BypassGovernanceRetention`.** Its permissions were not read.
- **Object Lock's price.** It is taken as none beyond the storage. The request class of a version listing is taken as a LIST.
- **The prices** are the ones recorded on 2026-12-10, not read again.
- **The account's concurrency.** 400, with 399 unreserved, was read on 2026-12-10, before the publisher reserved one (`docs/nightly-site.md:110`). A third reservation of one needs 100 left unreserved (`docs/nightly-model.md:317`).
- **healthchecks.io's free plan**: 20 checks, read again on its pricing page on 2026-12-22. This function's check was created that day.
- **That a version listing always shows the latest write.** Not read today. The read's version id is checked against the listing, which catches a write between the two.
- **Whether DuckDB writes anything during the record's load in a Lambda.** The work folder is the current folder, as in the publisher, and the dry run shows it.
- **That nothing else in the account writes to the record bucket.** The role's limits are in the template. A person's or a script's are not.
