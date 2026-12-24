# The nightly site publish (q23)

Grade: production-lean, the data model's own grade ([data-model.md](data-model.md)): tested code, a mutation check (the code is broken on purpose and a test must fail), a fresh review before anything ships. Cheap, boring infrastructure: one function, one schedule, one small private bucket, one email topic.

Status: built to [nightly-site-plan.md](nightly-site-plan.md); deployed 2026-12-10, the schedule on since 22:25 UTC that day, the first scheduled night 2026-12-11. Designed 2026-12-10. The design and its measurements are an agent's (Fable 5.2). I answered its questions on 2026-12-10 ("My calls" below). I approved the design that day, with the words, names, numbers and calls listed under "Approved by me". A fact check and a builder's check, each by a fresh agent, read the first draft that day, and their fixes are in this text. Before the build a fresh agent (Opus) read the plan against this revision, and after it another (Fable) read the built branch against it, both on 2026-12-10.

Data: Israel Airports Authority, published on data.gov.il (dataset `flydata`). The counts here are of archived boards, not official figures.

Since 2026-11-22 a function builds the data model in AWS every night ([nightly-model.md](nightly-model.md)). The public site, "Will It Fly?", does not read that model. It is built on the Mac and uploaded by hand ([publishing.md](publishing.md)), so it goes stale between uploads: on 2026-12-10 the live front page carried the board time 2026-11-17 20:32:45 UTC and read "Updated more than 22 days ago". This design makes the site rebuild and publish itself every night from the nightly model, with no person looking first.

## The short answer

- **A second function, once a night, in a stack of its own.** At 02:00 UTC it reads the newest model, builds the site with the same `timeline.build.build()` the Mac runs, checks it and uploads it. That is twenty minutes after the model's function starts and five minutes after the latest moment it can end.
- **A bad build never replaces a good site.** Everything that can make a bad page stops the night before the first file is uploaded. Yesterday's site stays, and the owner is told. A third night in a row without the weather fails its check after the site is published.
- **Each thing the owner did by hand at an upload has a replacement.** The table is under "What the hand upload did, and what replaces it".
- **No reader meets a dead link.** New pages go up first, then the replaced ones with the front page last, then deletions. S3 cannot swap 1,300 files in one step, so for the seconds an upload takes, and up to five minutes of caching after it, a reader can see pages of two nights. Each page says how old it is.
- **Least permission.** The function reads the model bucket, writes the site bucket, reads and writes a small private bucket of its own, and sends to one email topic. It has nothing on the raw archive and nothing on CloudFront.
- **Alerts as the model's function has them**: a healthchecks.io check of its own. A failed night, a killed night and a night that never ran all reach the owner. A good night's summary is readable there and in the log.
- **One email of its own**, only when an airline starts to need a spoken name. Until the name is approved, the page uses the airport's own name, title-cased.
- **A dated note for every publish.** Each night that publishes also writes one small object, once, to the private bucket: when, which model, which code. It outlasts the logs, so the time a change first went public can be read long afterwards (my call 10).
- **The terms page is read once a month, not before each upload**, and a reminder emails the owner when a month passes without a reading.
- **Proof before the schedule goes on.** A dry run in AWS and a build on the Mac of the same model must match file for file.
- **Cost.** About $0.37 a month at list price, $0.22 if Lambda's free allowance covers the run time. Run length is assumed.
- **Not measured: a Lambda.** On the Mac the build takes about 10.5 s and 420 MB, and the wording check about 8 to 13 s. The real figures came from AWS's nights: the table under "Sizing".

## My calls (2026-12-10)

1. **The shape**: a second nightly function in a stack of its own (approach 1 below).
2. **The terms date**: I read it once a month, not before each upload. A reminder emails me when a month passes without a reading. Publishing never stops on it.
3. **The five sentences that rest on the data**: four get a check in the build that stops the night when the sentence no longer holds, and I set each check's number. The first, "no really bad day", is reworded to rest on no data.
4. **An airline with no spoken name**: the page falls back to the airport's own name, title-cased, and the site publishes. The eight names missing today are drafted for my approval as part of the build.
5. **The front-page story**: the picker's choice is trusted. The night's summary names its flight.
6. **How often**: nightly. A second run a day must stay a one-line schedule change.
7. **The record** (the frozen test's progress and result files): not in q23. A separate piece of work moves it to AWS before the gate in mid-January 2027 at the earliest: nightly, to private write-once storage, never the site bucket. The running counts stay unpublished. That work is q33, live since 2026-12-22 ([nightly-record.md](nightly-record.md)).
8. **`noindex`**: it stays through q23. Dropping it is its own one-line change, on my go, after seven clean nightly publishes.
9. **Email from the function**: only when something waits for me. Today that is an airline that needs a spoken name. An email still means "act".
10. **A dated note for every publish**: on every good night the function also writes one small object to its private bucket. Its key carries the publish time, and it holds the time, the model build and the site code's fingerprint; what else it holds is the designer's call. It is written once and never overwritten, as the model's uploads are. My reason: after the gate, the re-test starts at the next Israel midnight after a sign's split is first uploaded ([flight-lookup.md](flight-lookup.md), "The re-test, and the accuracy record"; `retest_start` and `--first-upload` in `src/timeline/record.py`). With a publish every night, nobody watches that moment, and nothing else keeps it: the state file is overwritten every night, the logs last 30 days, and healthchecks.io keeps about fifty nights.

## Goals, non-goals, anti-goals

Goals:

- Every night the public site is rebuilt from the newest model and published without a person.
- A build that fails any check never reaches the public bucket.
- The owner hears about a failed, killed or missing night, and about an airline waiting for a name. Nothing else emails.
- The function's pages are the Mac's pages: the same model and the same weather, chance and verdict files give the same bytes, proved before the schedule goes on.
- Every publish leaves a dated note, written once, that outlasts the logs (my call 10).

Non-goals, each a follow-on of its own:

- **The record in AWS.** `timeline.record` keeps writing its files on the Mac for now. Before the gate it moves to AWS, as my call 7 says. Today the test's running counts "stay in local files" ([flight-lookup.md](flight-lookup.md), "What is honest now, and what is public"). It moved on 2026-12-22 ([nightly-record.md](nightly-record.md)).
- **Dropping `noindex`.** One line, on the owner's go, after seven clean nights.
- **A second run a day.** Designed for below ("Trigger"), not switched on.
- A custom domain, live updates, and the tested model (q28; built since: [forecast-model.md](forecast-model.md)).
- The model function's own open items ([nightly-model.md](nightly-model.md), "Sizing" and "Unverified").

Anti-goals. Each would make this a failure even if the site updates every night:

- The publishing function can read the raw archive. Only derived data is public ([terms.md](terms.md)), so the thing that writes the public bucket must not be able to read the boards.
- A deploy of this stack puts a change on the collector's, the model's or the site's stack.
- A sentence that is no longer true goes live.
- A reader meets a dead link or a cut-short page while a night uploads.
- The site stops being refreshed and every check stays green.
- Anything that is not a page of the site lands in the site bucket. CloudFront serves every key in it.
- The job wraps or patches a frozen module, or calls data.gov.il or iaa.gov.il.
- An email that asks nothing of the owner.
- A dated note is overwritten or deleted, or a night publishes without one and every check stays green.

## Constraints

- **The frozen record.** `src/model/`, `src/timeline/load.py`, `counting.py`, `rates.py` and `record.py` do not change, and no code wraps or patches them, even at run time. Other code reads their outputs ([flight-lookup.md](flight-lookup.md), "The record"; [nightly-model.md](nightly-model.md), "The frozen record").
- **data.gov.il is the only source of flights.** The function reads the model bucket and nothing upstream of it. From the first deploy after 25 December 2026 it also asks Open-Meteo for the weather, once a night ([forecast-model.md](forecast-model.md), "Where it runs"). No script fetches data.gov.il's web pages: the owner reads the terms page in a browser.
- **A stack per live thing.** The collector, the model and the site hosting each have a stack, so a deploy of one cannot change another ([publishing.md](publishing.md), "Rejected"; [nightly-model.md](nightly-model.md), "Stack and permissions").
- **The archive bucket is write-once.** This design does not touch it.
- **No secrets in the repository**: no healthchecks.io address, no credentials, no email address.
- **Every proposal carries a monthly cost.**
- **Deploys are the owner's**, by a script at the terminal. The coding agent's tooling refuses a production deploy even after the owner's go ([nightly-model.md](nightly-model.md), "Deploy and prove").

## What the hand upload did, and what replaces it

What the owner does today is in [publishing.md](publishing.md), "Code changes" and "Deploy, then publish".

| At a hand upload today | After q23 |
|---|---|
| Syncs the archive, builds the model, builds the site | The nightly model, then this function |
| Reads the terms page's update date before the upload | A monthly reading with a reminder (my call 2) |
| Re-reads the five sentences on "How this works" that rest on the data | Four build checks and one reworded sentence (my call 3) |
| `publish.sh`: the AWS identity check | The function's role, which can write only the buckets named here |
| `publish.sh`: the build's marker, what it says of the stored files, and the path characters | The function builds the folder itself in an emptied work folder; an allowlist of file types |
| `publish.sh`: the wording check, `timeline.check` | The same check, run by the function before any upload |
| `publish.sh`: the bucket name must start with `flights-archive-site-sitebucket-` | The same guard, in the function |
| `publish.sh`: five typed uploads with `--delete`, `max-age=300` | The same content types and header; deletions last and limited |
| `publish.sh`: a CloudFront invalidation | None. The pages expire from CloudFront by themselves in five minutes ("Upload") |
| Opens the link and checks a day page, a flight and the search | The proof, once; a listing after every upload; the owner's look moves to before a deploy of new words |
| Approves spoken names at a hand check | The fallback name and an email (my calls 4 and 9) |

One thing no nightly job can do is judge new wording. The wording check is mechanical. After q23 a deploy is what changes the public words, so the owner's hand check moves from "before each upload" to "before each deploy that changes words".

## What was measured, and how

All on 2026-12-10, on the development Mac that [nightly-model.md](nightly-model.md) describes, one run each unless more are given.

- **The model.** Build `20261210T074913Z-6beddde9`, the one `latest.json` named that morning: boards up to 07:46:45 UTC, 24,624 flight rows, 94,608 observation rows, 3,957 boards. The five tables were downloaded and their sizes and SHA-256 hashes checked against the manifest.
- **The site build.** `PYTHONPATH=src python -m timeline.build --model M --out O` under `/usr/bin/time -l`: 10.26 s and 423,135,616 bytes of peak memory in the main session's run; 10.49 s in a second run with `TZ=UTC`, whose peak memory footprint was 418,695,488 bytes and whose resident size peaked at 399,818,752 bytes. The two folders are identical (`diff -rq`), so the build does not depend on the machine's time zone. A third build from only `flights`, `observations` and `snapshots` is identical too: the site reads three of the five tables.
- **What it builds.** 1,321 files to upload, 39,040,922 bytes: 1,313 pages (49 day pages, 1,261 flight pages, 3 others), one style sheet, two scripts, four fonts and their licence. The build's marker file is not uploaded.
- **Against the live site.** The live bucket held 1,117 files, 24,167,084 bytes, all uploaded 2026-11-18 (`aws s3 ls --recursive --summarize`). Against it, today's build has 204 new files, replaces 1,117 and deletes none. That is about 9 new files a day.
- **The wording check.** `python -m timeline.check O`: exit 0 every time. The first run took 13.4 s. Three later runs that day took 7.5, 7.6 and 8.4 s, with the Mac's load average at about 3.4, and the fact check's three runs took 7.8, 10.0 and 10.1 s. So about 8 to 13 s, and about 18 to 24 s with the build.
- **Growth.** On 2026-11-17 the site build of that day's model took 6.13 s with a "peak footprint" of 233 MB ([will-it-fly-plan.md](will-it-fly-plan.md), "Deviations"). By its name that is the reading given here as the second run's peak memory footprint, 419 MB. It was of older code on a smaller model, whose boards ended 23 days earlier. Memory grows with the history, by very roughly 8 MB a day between those two builds.
- **The live page.** `curl` of the front page: `cache-control: max-age=300`, `data-updated="2026-11-17T20:32:45Z"`, the `noindex` tag.
- **The account** (read-only calls): Lambda's concurrency limit is 400, 399 unreserved; the model function is 3,008 MB, 900 s, `python3.13`, arm64.
- **The sentences and the names**: under "The sentence checks" and "A missing spoken name", from scratch scripts that load the model with `timeline.load.load()` and count with the project's own `counting` and `blend` functions. They changed nothing. The sentence counts were run again that day against the definitions as they are written below.
- **The model's copy.** The model bucket deletes a build after 30 days (`KEEP_DAYS` in `src/nightly/output.py`). So the five tables of this build are also kept on the Mac, in `data/model-20261210T074913Z-6beddde9/`, their sizes and SHA-256 hashes checked against the manifest. That folder is local and untracked, like the rest of `data/`, and is not published. It is the plan's reference ("The sentence checks").
- **The model's nights.** The manifests of the scheduled builds of 6 to 10 December, read from the model bucket: each started at 01:40:15 or 01:40:16 UTC, and their newest boards were fetched between 01:30:45 and 01:32:51 UTC.

## Approaches

**1. A second nightly function in a stack of its own. My pick (call 1).** Reads the model bucket, writes the site bucket. About $0.37 a month. It keeps the raw archive and the public site behind different roles, and a wording deploy touches no other stack. It costs one more stack, layer and deploy script to keep.

**2. The model's function also builds and uploads the site.** One function fewer, and about the same money. Not picked: its role reads the raw archive, so the same role would read the boards and write the public bucket, which is the first anti-goal. Every wording change would put a change set on the model's stack. A site failure would have to be kept from failing the model's night. Its memory is also already near its size as AWS counts it (2,993 of 3,008 MB on 2026-12-10, [nightly-model.md](nightly-model.md), "Sizing").

**3. A nightly GitHub Actions job.** The runner is free on a public repository according to [data-model.md](data-model.md) (not re-read; see "Unverified"), and the S3 requests cost the same $0.22. Not picked, for the reason already on record there: "it adds a cross-account trust to the one account that holds the data". GitHub's own documentation adds two more: "The `schedule` event can be delayed during periods of high loads of GitHub Actions workflow runs", and "In a public repository, scheduled workflows are automatically disabled when no repository activity has occurred in 60 days."

## The design

Names in this section (`flights-archive-publish`, `src/publisher/`, `scripts/deploy_publish.sh`, `state/published.json`) are proposals. The plan settles them.

### What one night does

1. Pings `/start` on its healthchecks.io check and empties its work folder under `/tmp`.
2. Reads `latest.json` from the model bucket once, and its own `state/published.json` (missing on the first night).
3. If the pointer names the build already published, by the same site code, there is nothing new: it skips to step 6 with the published board time and uploads nothing.
4. Downloads the three tables the pointer names and checks each one's size and SHA-256.
5. Builds the site into the work folder with `timeline.build.build()`. The build's own stops apply, the sentence checks among them.
6. Checks the board time: older than 26 hours stops the night.
7. Runs the wording check on the built folder.
8. Checks every file's type, lists the site bucket, and checks the guards.
9. Uploads: new files, then replaced files with the front page last, then deletions.
10. Lists the site bucket again. It must match the build, name for name and size for size.
11. Writes the dated note of this publish, once (my call 10).
12. Emails the owner if an airline has started to need a name.
13. Writes `state/published.json`, logs one summary line and sends it as the success ping.

Any error is logged, sent to `/fail` with the reason, and raised. An error before step 9 leaves the public site exactly as it was.

**With the forecast model** ([forecast-model.md](forecast-model.md), "Where it runs"), from the first deploy after 25 December 2026, a night does three things more. The numbers above stay as they are:

- Before step 5 it fetches the night's weather from Open-Meteo and stores it, once, unless it is stored already. It then reads the stored weather, chance and verdict files from its private bucket.
- In step 5 the build works out every chance.
- Before step 9 it writes the night's chance file, once. If it can't, the night stops there.

### 1. Trigger

**A schedule of its own: `cron(0 2 * * ? *)`, 02:00 UTC** (the designer's call). The model's function starts at 01:40 UTC with a 900 s timeout, so it has ended by 01:55. 02:00 UTC is 04:00 in Israel in winter.

- Not an S3 event on `latest.json`, the other way [nightly-model.md](nightly-model.md) left open. An event is set on the model's bucket, in the model's stack, and would tie the two stacks together. It would also publish after every run of the model by hand.
- If the model's night fails or runs late, the pointer has not moved. The function finds nothing new and says so ("Freshness" below).
- A template test reads both templates and holds this start at or after the model's start plus its timeout. If the model's timeout is ever raised, the test fails until this schedule moves.
- No retries, and an event older than 60 s is dropped, as in the model's stack. One run at a time (reserved concurrency 1; the account has 399 unreserved). Two runs at once would be harmless: the second finds nothing new.
- `ScheduleState` is a parameter that defaults to `DISABLED`, and the deploy script always names the state.

**A second run a day** (my call 6) is one line here, for example `cron(0 2,14 * * ? *)`. It also needs one line in the model's template, because the site only changes when the model does: a second site run means a second model run. And both healthchecks.io checks then need a 12-hour period, set on healthchecks.io's side. Today that pair of runs would cost about $0.70 a month more ("Cost").

### 2. Reading the model

The reading rule is the model's ([nightly-model.md](nightly-model.md), "Output and readers"): read `latest.json` once, fetch exactly the keys it names, check each one's size and SHA-256, never list.

- The function fetches `flights`, `observations` and `snapshots`, the three tables `timeline.load.load()` reads, and for the forecast model its own stored weather, chance and verdict files.
- **A model built by other model code is refused** (the designer's call). The manifest carries the fingerprint of the model's source and DuckDB version. The function compares it with the fingerprint of the model code in its own package and stops on a difference. The site's code and the frozen counting rule belong to one version of the model. The price: a deploy that changes `src/model/` or DuckDB must be followed by a deploy of this stack the same day, model first. If the second deploy is forgotten, the night fails, the owner is told, and yesterday's site stays.

### 3. The build and its checks

The function calls `timeline.build.build(model_dir, out_dir)`, unchanged in what it builds. The night needs three facts from it. Two are already worked out inside the build: the board time and the story's flight. The third, the airlines waiting for a name, is not. The build works out a narrower list, `unnamed`: the airlines some page's partner line names that have no kept name. It is empty today, and with the fallback below it becomes the list of airlines whose pages used the fallback. The waiting list comes from `names.needed()`, which only the names tool calls today. The build already holds everything that function takes (the records, the flights table and the counted flights), so calling it there is cheap, but it is new code. The build hands all of these back with its counts, so the tables are loaded once. `build.py` and `names.py` are not frozen. The shape of that return value is the plan's.

**The build's own stops** all stay: a delay figure that differs by time to go (`blend.flat_delays`), flights without a date, the counting rule's stops. On the model measured here, the flat-delays stop is far from firing: the row furthest from its direction's rate is 0.23 of a point away, and the stop is at 1 point.

#### The sentence checks (my call 3)

Five sentences on "How this works" rest on the data. They are numbered here in the order [publishing.md](publishing.md) listed them before q23. Sentence 1 is reworded to rest on no data (below). Sentences 2 to 5 each get a check beside `blend.flat_delays`, called from the same place in the build, reading only what the frozen modules return. A check that fails stops the build, on the Mac as in AWS, and names the sentence and the two counts it measured. Each check's number is **the owner's to set**; the proposals and today's values:

| | Sentence | What the check measures | Today | Proposed stop (the owner sets this) |
|---|---|---|---|---|
| 2 | "A flight that is already cancelled when it first shows up is almost never seen, so the table is about flights that reached the list normally." | Of counted flights, those whose every number already read cancelled at its first listing | 16 of 13,754, or 1 in 860 | more than 1 in 200 |
| 3 | "A flight number's own history is often short: ..." | Of flight pages, those whose number has fewer than 14 flights with a known ending | 631 of 1,261, or 50.0% | under 25% |
| 4 | "Most departures show an expected time 15 to 59 minutes after the scheduled time." | Of counted departures that flew, those whose expected time ended 15 to 59 minutes after the scheduled time | 4,490 of 6,769, or 66.3% | under 55% |
| 5 | "Then it's adjusted for how soon the flight leaves, because the closer a flight gets, the less likely it is to be cancelled." | The front-page table's rows: the 3-hour row's share below the 24-hour row's, and that below the 70-hour row's | 39 of 12,784, 87 of 12,481 and 111 of 12,061 (0.31%, 0.70%, 0.92%) | either comparison failing |

**What each check counts, exactly.** A flight here is one of the counting rule's flights, `counting.flights(table, the last sighting)`: one physical flight with every number it is sold under. The flights table is the model's, with one row for each number.

- **Counted flights** are the flights behind the front page's total: closed (the final scheduled time is at least 48 hours before the last sighting) and with a known result (operated or cancelled, not "unknown"). Today there are 13,754, of which 153 were cancelled.
- **Sentence 2.** The lower count is the counted flights. The upper count is those of them for which `canceled_at_first_sight` is true on the flights-table row of every one of their numbers: each number's first listing already read CANCELED. The flight's result plays no part. The check stops when the upper count times 200 is more than the lower count.
- **Sentence 3.** There is one entry for each flight page, which is each key of `records.numbers`: an airline code, a flight number and a direction. An entry's count is its `flights`: the number's flights whose ending is known by the page's own label (departed, landed or cancelled at the last sighting), closed or not. The upper count is the entries with fewer than 14. The lower count is all the entries. The check stops when the upper count times 4 is less than the lower count.
- **Sentence 4.** The lower count is the flights behind the departures' delay figure, `records.airport.delay["D"].flights`: closed departures whose result is operated. Each one's minutes are the largest `est_minus_sched_min` among its numbers whose outcome is departed or landed. That field is the number's last expected time minus its last scheduled time, in minutes, and the largest value is the reading `blend.delayed` uses for "an hour or more". The upper count is the flights whose minutes are at least 15 and under 60. A flight with no expected time stays in the lower count and out of the upper one. The check stops when the upper count times 100 is less than the lower count times 55.
- **Sentence 5.** The rows are `records.airport.rows[3]`, `[24]` and `[70]`, each with its cancelled count and its flights. All three must clear the floor. Cancelled over flights must be lower at 3 hours than at 24, and lower at 24 than at 70. The two shares are compared in whole numbers, by multiplying across, as `blend.flat_delays` compares. The check stops when a row does not clear the floor or either comparison fails.

**The reference.** Each check hands back its two counts. The plan builds each check to reproduce its "Today" figures on model build `20261210T074913Z-6beddde9`, and a test asserts them exactly on the copy of that build kept on the Mac ("What was measured"). The script that made these counts is kept with it. The copy is local, so that test runs on the Mac and not in CI. In CI each check is tested on small made-up models, just inside and just outside its number.

Notes for setting them:

- **Sentence 2.** 14 of the 16 ended cancelled. The other two were listed as cancelled at first sight and later flew: UA 008, an arrival scheduled for 2 November, and 6H 724, an arrival scheduled for 30 November. 11 of the 16 were first seen on the archive's first board (2026-10-27 18:04:46 UTC) or on the first board after the 42-hour hole of October, where "first seen" is the archive's start and not the flight's. Away from those two boards the count is 5 of 12,134. The simple count is proposed because it needs no extra rule.
- **Sentence 3.** 14 is the number below which a flight page says "Worked out mostly from" its airline. This sentence has a shelf life: histories lengthen every week, so one day its check will stop a night, by design, and the sentence will need new words. Counted only on the pages whose number has a flight scheduled after the last sighting, the share is already 241 of 824, or 29.2%. The owner may prefer that measure, which is nearer its stop.
- **Sentence 4.** Today every counted departure that flew has an expected time, and no flight's numbers disagree on the minutes, so the largest and the smallest reading give the same 4,490. Of the rest, 1,590 are under 15 minutes and 689 are at 60 or more, which is the build's own count of delays of an hour or more.
- **Sentence 5.** All six rows fall in order today (0.92, 0.88, 0.70, 0.49, 0.39, 0.31%), but the 70-hour and 48-hour rows are close. A check on every neighbouring pair would stop a night on noise, so three rows well apart are proposed. The same check covers the nearby sentence "The closer a flight gets, the fewer cancellations are still to come."

**Sentence 1** today reads: "And so far the record holds no really bad day at the airport." No check can hold "really bad", so it is reworded to rest on no data. Proposed, for my approval:

> And the numbers know nothing about the news or the weather.

The sentence after it stays as it is: "A storm, a strike or a security closure is when you'd most want this site, and it's when these numbers are most wrong." The new sentence is true by construction: the airport's list is the site's only input. An alternative: "And nothing here looks at the news or the weather."

A rule for later (the designer's call): a new sentence that rests on the data ships with its check, or is worded to rest on none.

#### A missing spoken name (my call 4)

Inside a sentence an airline takes a spoken name from a list kept by hand in `src/timeline/names.py`. Today the build stops when a page's partner line ("LY 9255 is also sold as LO 155, so the numbers here are worked out from LOT's history") needs an airline that has none. That stop does not fire on today's model: no partner line names one of the airlines without a name. A nightly job cannot wait for it to fire.

- **The fallback.** On such a page the airline's name becomes the airport's own name with runs of spaces closed up and each word given one capital: "FLYDUBAI" becomes "Flydubai", "KENIA AIRWAYS" becomes "Kenia Airways". It is used for that whole page, passes through `views.d()` like a kept name, and takes the same possessive rule. The two stops are removed.
- **An empty name** (my call, 2026-12-10, after the build): when the airport's published name for that airline is empty or only spaces, the fallback has no name to give, so the build stops with an error naming the airline and the number, and the night fails with the site as it was.
- **Nothing else changes** (the designer's call). A page that says "its airline" today still does ([flight-lookup.md](flight-lookup.md), "Words"). The published name in headings stays exactly as the airport writes it ([site-redesign.md](site-redesign.md), "Names").
- **Who is "waiting for a name"**: the names tool's existing rule (`names.needed()`), every airline some flight is grouped under and every airline with 100 or more counted flights, less the kept list. Today that is eight of 68. **The email follows this list.** The airlines whose pages used the fallback are part of it, because a partner line only ever names an airline some flight is grouped under. The night's summary carries both lists.

The eight, drafted for my approval and added to the list as part of the build:

| Code | The airport's name | Counted flights | Draft |
|---|---|---|---|
| AC | AIR CANADA | 12 | Air Canada |
| AI | AIR INDIA | 15 | Air India |
| FZ | FLYDUBAI | 42 | flydubai |
| JU | AIR SERBIA | 113 | Air Serbia |
| KLJ | KLASJET | 3 | KlasJet |
| QF | QANTAS AIRWAYS | 194 | Qantas |
| TG | THAI AIRWAYS | 177 | Thai Airways |
| VN | VIETNAM AIRLINES | 139 | Vietnam Airlines |

"flydubai" and "KlasJet" are the airlines' own spellings as the drafter remembers them, not checked against a source; the kept list already holds "airBaltic" in its airline's spelling. The plain forms are "Flydubai" and "Klasjet". A name can start a sentence ("flydubai cancelled none of its 42 flights."), which may decide it.

#### Freshness

The "Updated" line on a page is not the upload time. It is the time of the board the pages were built from, worked out again on the reader's clock each time ([flight-lookup.md](flight-lookup.md), "Keeping the figures current"). So a missed night shows by itself: the pages read "Updated more than a day ago".

- **Nothing new.** When the pointer names the build already published and the site's code has not changed, the function uploads nothing and reports "unchanged". One missed model night looks like this, and the model's own check has already emailed.
- **Too old.** When the board time is more than 26 hours old, the night fails, new build or not (the designer's call). The model's schedule is set "ten minutes after the 01:30 board is stored" (`model-stack/template.yaml`), and the newest boards of the scheduled builds of 6 to 10 December were fetched between 01:30:45 and 01:32:51 UTC ("What was measured"). So a night's board is about 27 to 29 minutes old at 02:00 UTC and about 24 and a half hours old a night later: one missed night still passes, and the second fails here. This check then goes red even if the model's alert is broken. That has happened: until 2026-12-10 the model's function pinged the wrong check, so a killed night would have been silent ([nightly-model.md](nightly-model.md), "Unverified": the memory line, and the paragraph "Settled by the deploy and the first runs").
- The board time is read from the build's own result, the value the pages carry.

#### The wording check

`timeline.check` runs inside the function on the built folder, both halves: the banned wording and the required lines. Any hit stops the night before the upload. It stays the one wording check, where publication happens ([publishing.md](publishing.md), "Rejected"). Just before it, the night compares the stage of the forecast model's test that the built site shows (a start, a half passed) with its own, and stops when they differ: the wording check reads the stage from the site, so it would pass a whole site of another stage. The night also stops when the build did not follow a verdict stored before it.

### 4. Upload

**Before the first file moves:**

- The bucket's name must start with `flights-archive-site-sitebucket-`, as in `publish.sh`.
- Every file in the build must be one of the five types `publish.sh` sends, or the marker, which is not sent. A new type stops the night until its content type is decided.
- The function lists the site bucket. A night that would delete more than 25 files stops (the number is the owner's to set). Today's build against the live site deletes none, and pages are not expected to disappear: the model keeps every flight it has seen. A deploy that renames many files is published once by hand with `publish.sh`.

**The order** (the designer's call):

1. Files the bucket does not have yet. No live page links to them.
2. Files that replace one, the front page last. Every link in them already resolves.
3. Deletions.

Each file goes with the content type `publish.sh` gives it (`text/html; charset=utf-8`, `text/css; charset=utf-8`, `text/javascript; charset=utf-8`, `font/woff2`, `text/plain; charset=utf-8`) and `Cache-Control: max-age=300`. Every file is uploaded every night: each page carries the board time, so each page changes.

**After the last file** the function lists the bucket again and compares it with the build, by name and size. A difference fails the night.

**What a reader can see mid-upload.** S3 replaces one object in one step: "you will get either the old data or the new data, but never partial or corrupt data". It cannot replace many together: "There is no way to make atomic updates across keys." So no page is ever cut short, and with this order no link is dead, but for the seconds of an upload a reader can move between a page of last night and a page of tonight. CloudFront adds up to five minutes, because it holds each page for its `max-age`. Each page carries its own "Updated" line, so each is true about itself. On a night after a deploy, a page can meet the other version's style sheet for the same few minutes.

A true switch was considered and not taken (the designer's call): each night in a folder of its own, with CloudFront pointed at the new folder in one step. It needs a change to the live site stack and one more moving part, for a window of minutes on a site that states its own age. If the owner wants no mixed window at all, this is the piece to reopen.

**A night killed mid-upload** leaves a mix of two nights' pages, every one whole. The check goes red within the hour, and the next night uploads everything again.

**No invalidation** (the designer's call). The site's cache policy is AWS's "CachingOptimized": "Minimum TTL: 1 second. Maximum TTL: 31,536,000 seconds". For that case CloudFront's documentation says: "If minimum TTL < `max-age` < maximum TTL, then CloudFront caches the object for the value of the `Cache-Control: max-age` directive." Every file is sent with `max-age=300`, which the live front page showed on 2026-12-10. So a new night reaches readers within five minutes with no invalidation, and the function needs no CloudFront permission. `publish.sh` keeps its invalidation.

### 5. Stack and permissions

**A fourth stack, `flights-archive-publish`**, with its own folder, template and `samconfig.toml`, as the model's has. It holds the function, its layer, the schedule, the log group (created first, kept 30 days), a small private state bucket and the email topic. It takes the model bucket's and the site bucket's names as parameters. It imports nothing from another stack and exports nothing, so no stack depends on it. `flights-archive-site`, the collector's stack and the model's stack do not change.

| Where | Action | On what |
|---|---|---|
| the model bucket | `s3:GetObject` | `latest.json` and `models/*` |
| the site bucket | `s3:PutObject`, `s3:DeleteObject` | every key |
| the site bucket | `s3:ListBucket` | the bucket |
| the state bucket | `s3:GetObject`, `s3:PutObject` | `state/*` and `dry-run/*` |
| the state bucket | `s3:GetObject`, `s3:PutObject` | `weather/*` and `chances/*`, the forecast model's weather, chance and verdict files |
| the state bucket | `s3:PutObject` | `published/*`, the dated notes: put only |
| the state bucket | `s3:ListBucket` | so a missing state file answers 404, not 403 |
| the email topic | `sns:Publish` | that one topic |
| logs | write | its own log group |

- Nothing names the archive bucket, and nothing names CloudFront. Template tests assert both.
- Nothing in the role can delete from the state bucket, and no rule expires its objects. Template tests assert both.
- The site bucket's policy does not change. A role's own policy is enough inside one account: the model's function reads the archive bucket that way today.
- No list permission on the model bucket: the reader never lists. A missing pointer then answers 403, which the function treats as "no model" and fails on.
- **The state bucket** is private, with all four public-access blocks. It exists because the function must remember a few things between nights and keep a note of every publish, and the site bucket cannot hold them: CloudFront serves every key there. The template keeps the bucket when the stack is deleted (`DeletionPolicy: Retain`, the designer's call). CloudFormation's documentation: "CloudFormation keeps the resource without deleting the resource or its contents when its stack is deleted."

`state/published.json`, written last on a good night: the model build published, the site code's fingerprint, the board time, the file count, and the airline codes already emailed about.

**The dated note** (my call 10). On every night that publishes, after the listing has matched and before the state file is written, the function writes one small JSON object to the state bucket. Its key carries the publish time in UTC, to the second, in the form `published/<UTC time>.json`.

- **Written once.** It goes up with the model function's `put_new`, which sends `If-None-Match: *`. S3's documentation: "If there's no existing object with the same key name in the bucket, the write operation succeeds", and if there is one, "the write operation fails, resulting in a `412 Precondition Failed` response." The function never overwrites a note, and its role cannot delete one.
- **What it holds.** As I asked: the publish time, the model build and the site code's fingerprint. Added (the designer's call): the time the upload began, the board time, the model's fingerprint, the git commit the function was deployed from, the file count and the bytes, one SHA-256 over the build's file list, and a format number. The publish time is the moment the listing matched, written in the form `timeline.record`'s `--first-upload` takes: "a UTC time ending in Z". Together the fields say what was public from that moment, which is what a question about the re-test's start would turn on.
- **The commit** is new (the designer's call): the deploy script passes `git rev-parse HEAD` to the stack as a parameter. The script already refuses a tree that is not clean and committed, so the commit names the deployed code. A fingerprint shows that two nights ran the same code; a commit says which code.
- **When none is written**: a night that finds nothing new, a dry run, a drill, and a night that fails before or during the upload. A hand upload with `publish.sh` writes none either: the owner notes that time, as `--first-upload` is typed by hand today.
- **If the note cannot be written**, the night fails loudly, although the site is already published. No state is written, the log keeps the time for 30 days, and the next night publishes again and writes its own note.
- **Who reads it**: the owner, and the record's follow-on (my call 7). The format number leaves that work room to add fields, such as which signs' splits a build showed.
- **Kept.** No rule expires the notes, and the bucket outlives the stack. At about 1 KB each, a year of notes is under a megabyte.
- **A stronger lock, left to the plan.** AWS documents that "Bucket owners can use bucket policies to enforce conditional writes for uploaded objects", with the condition key `s3:if-none-match`. A rule on the notes' prefix that refuses any upload without the header would hold write-once even against a bug in the function. Whether such a rule works as wanted from this stack's own bucket policy is not verified. Unless a test in the deployed stack shows that it does, write-once rests on the code, as the model's uploads do.

### 6. Sizing

- **Memory: 3,008 MB** (the designer's call), on arm64. The build needed about 420 MB on the Mac. By the pattern the model's function shows, AWS's own figure also counts the files on the temporary disk and about 100 MB more, so roughly 570 MB is expected. That is a guess until the dry run. 3,008 MB is far more than that, and it is the size the model's function runs at. The extra room costs about 5 cents a month against 2,048 MB: 960 MB more for 120 s on 30 nights, at $0.0000140001 a GB-second, is $0.047. The build's memory grows with the history.
- **Timeout: 900 s.** Assumed run: about 120 s. The Mac needs about 18 to 24 s for the build and the wording check. On its first runs the model's function took 1.3 to 1.7 times as long as the Mac, after allowing for the archive's size: 95.1 and 71.2 s on 2,255 and 2,256 boards, against the Mac's 47.9 s on 1,932 boards, which scales to about 56 s ([nightly-model.md](nightly-model.md), "What was measured, and how" and "Deploy and prove"). By that ratio the build and the check would take about 23 to 41 s here. That is a rough guide, because the two builds do different work, and the upload of 1,321 files was not measured then (the nights' table below has both).
- **Temporary disk: the default 512 MB.** A night puts about 8 MB of tables and 39 MB of pages on it. AWS's reference for the setting: "The size of the function's `/tmp` directory in MB. The default value is 512, but can be any whole number between 512 and 10,240 MB."
- **It will outgrow this, slowly, and the log will say when.** Each night logs its seconds by step, its peak memory, its peak disk use, its files and its bytes beside the limits. The rule for the seconds (my call, 2026-12-22): look into a night that takes more than 300 s in total, then the model build's line too. No alert reports one; the nights are read about weekly, with the model build's. The longest of the twelve scheduled nights to 2026-12-22 took 42.6 s.
- **The memory rule** (approved by me, 2026-12-10): the model's own line, 2,400 MB on the function's own figure. For the model I fixed that reading: "That memory figure is the function's own, and stays so (my call, 2026-12-10)" ([nightly-model.md](nightly-model.md), "Sizing"). This function's own figure starts at about 400 to 420 MB, by the Mac's resident size and footprint. If it keeps growing by the rough 8 MB a day above, it reaches that line in about eight months. That is a guess: a straight line through two builds 23 days apart, of different code.
- The loader holds every row in memory, and it is a frozen file. A night that no longer fits is a question for the owner, not a patch.

The first eight scheduled nights, read from the log group on 2026-12-18 (the plan's checklist, step 11). Every one published, with no error line and nothing deleted. The function was redeployed on 2026-12-16 at 09:09 UTC, so the last two nights ran newer code.

| night (UTC) | files | read | build | check | upload | total | function's memory peak | AWS's "Max Memory Used" | `/tmp` peak |
|---|---|---|---|---|---|---|---|---|---|
| 2026-12-11 | 1,332 | 0.4 s | 18.0 s | 11.0 s | 6.8 s | 36.7 s | 480.4 MB | 580 MB | 48.8 MB |
| 2026-12-12 | 1,334 | 0.4 s | 18.3 s | 11.3 s | 6.4 s | 37.0 s | 486.8 MB | 583 MB | 50.2 MB |
| 2026-12-13 | 1,338 | 0.4 s | 12.2 s | 7.9 s | 6.5 s | 27.4 s | 495.5 MB | 598 MB | 51.3 MB |
| 2026-12-14 | 1,341 | 0.4 s | 12.7 s | 8.0 s | 6.3 s | 27.8 s | 505.7 MB | 608 MB | 52.0 MB |
| 2026-12-15 | 1,344 | 0.4 s | 19.2 s | 11.8 s | 6.8 s | 38.6 s | 514.7 MB | 617 MB | 53.2 MB |
| 2026-12-16 | 1,348 | 0.4 s | 19.8 s | 11.4 s | 6.7 s | 38.8 s | 521.5 MB | 631 MB | 53.6 MB |
| 2026-12-17 | 1,349 | 0.4 s | 20.3 s | 11.8 s | 7.2 s | 40.1 s | 527.9 MB | 632 MB | 53.5 MB |
| 2026-12-18 | 1,356 | 0.4 s | 13.9 s | 8.1 s | 7.0 s | 30.0 s | 539.0 MB | 643 MB | 54.6 MB |

- **Seconds.** The eight nights took 27 to 40 s of the 900 s allowed. Nearly the same work ran at two speeds: 27.4 to 30.0 s on three nights, 36.7 to 40.1 s on the other five. The fast nights also started faster (an "Init Duration" of 0.46 to 0.48 s against 0.58 to 0.60 s), which points to the machine AWS gave the night, not to the site. That is an inference.
- **Memory.** The function's own peak grew from 480.4 to 539.0 MB in seven days, about 8.4 MB a day. On a straight line it reaches the 2,400 MB rule in late July 2027.
- **Upload.** 6.3 to 7.2 s for about 1,350 files, 8 at once (`UPLOAD_WORKERS`). It stays at 8: more at once could save a few seconds at most, on a night that uses less than a twentieth of its time limit.
- **Files.** 1,332 to 1,356 in seven days, about 3.4 a day, against the 9 a day the year-on column under "Cost" assumes. At this pace a year on is about 2,600 files, not 4,600, so that column errs high.

### 7. Alerts and the summary

**One healthchecks.io check of its own**, period 1 day, grace 1 hour, set on healthchecks.io's side, as the model's function has ([nightly-model.md](nightly-model.md), "Alerts"). Its address is a secret parameter typed at the deploy prompt.

- A failed night: the `/fail` ping, with the reason. An email at once.
- A killed night: a start and no success within the grace. An email within the hour.
- A night that never ran: no ping for a day and an hour. An email.
- A ping that cannot be sent is logged and never fails the night.
- The drill event, `{"drill": true}`, fails on purpose before anything is read and names its check, so the owner can see the right check go red. It also sends one test email through the topic ("The email").

**The summary** is one JSON line, logged and sent as the success ping's body, so a good night is readable on healthchecks.io without an email. A sketch, with today's known values:

```
{"action": "published", "model_build_id": "20261210T074913Z-6beddde9", "board_time": "2026-12-10T07:46:45Z",
 "board_age_hours": 18.2, "files": {"total": 1321, "new": 204, "replaced": 1117, "deleted": 0}, "bytes": 39040922,
 "pages": {"day": 49, "flight": 1261}, "story": "6H 972 · New York to Tel Aviv, 11 December",
 "names_waiting": [], "names_fallback": [], "email": "none", "note": "published/<UTC time>.json",
 "seconds": {"read": 0, "build": 0, "check": 0, "upload": 0, "total": 0},
 "seconds_left": 0, "memory_mb": {"peak": 0, "size": 3008}, "tmp_mb": {"peak": 0, "size": 512},
 "model_fingerprint": "...", "site_code_sha256": "...", "commit": "...", "duckdb": "1.5.6", "python": "3.13"}
```

`action` is `published`, `unchanged` or `dry_run`. `story` is the flight the picker put on the front page (my call 5); the one shown is from today's build. `names_waiting` is the whole standing list, every night. `names_fallback` is the airlines whose pages used the fallback name that night. `note` is the key of the night's dated note, and is empty on a night that wrote none.

### 8. The email (my call 9)

Every email today is about a failure or its end: the collector's two alarms email "on ALARM and on OK" ([alarms.md](alarms.md)). This one means "something waits for you": an airline has started to need a spoken name.

- **The channel**: an SNS topic in this stack with one email subscription, the pattern of the collector's `AlertTopic`. The address is a deploy parameter, typed at the prompt and written to no file. AWS sends a confirmation email once: "You must confirm the subscription before the email address can start to receive messages."
- **When: only when the list gains a code, not every night it is non-empty** (the designer's call). The fallback keeps the site correct in the meantime, so a name is not urgent, and the owner may collect several before a deploy. A nightly repeat would be an email that asks nothing new, and would wear down "an email means act". The standing list is in every night's summary.
- **How it remembers**: `state/published.json` holds the codes already emailed about. Tonight's new ones are the waiting list less those. A code is recorded only after its email was accepted. A code that leaves the list and comes back emails again.
- **What it says**: each new airline's code, the airport's name for it, its counted flights, why it is needed, and the fallback the pages show now; then the standing list; then what to do: add the name to `src/timeline/names.py` and deploy.
- **A failed send** is logged and tried again the next night. It never fails the publish.
- **It can rot unseen.** With the eight names approved, the list starts empty, and the next new airline may be months away. An email subscription can be ended from any SNS email in two clicks. AWS: "To unsubscribe, choose the unsubscribe link in the email from Amazon SNS, and then choose **Unsubscribe** on the page that opens in your web browser." So the drill sends a test email, and the drill is run after every deploy of this stack.

Considered and not taken: a healthchecks.io check as the channel. Its email would read as a failure, which this is not.

### 9. The terms reminder (my call 2)

Clause 2 of the terms lets the Office change them at any time ([terms.md](terms.md)). Until now the owner read the terms page's update date before each upload. With a publish every night, that reading becomes monthly.

- **The reminder is a healthchecks.io check** with a period of 30 days and a few days' grace. healthchecks.io allows periods up to 365 days. The owner pings it by opening its address in a browser after reading the date; its ping addresses accept a plain GET. When a month passes without a ping, healthchecks.io emails.
- No code, nothing in AWS, $0. Its address is the owner's to keep, in no file.
- Publishing never waits for it. If the date has moved, the owner reads the terms again and acts; the takedown below takes minutes.
- It runs on the owner's word, as the per-upload reading did. A flag or a script would prove nothing more ([publishing.md](publishing.md), "Rejected").
- No script reads the terms page. The owner reads it in a browser, as before.

### 10. Packaging and time-zone data

- The function's code is `src/`, as the model's is, with its own package beside `timeline/`. It reuses the model function's bucket and ping helpers, which are not frozen.
- **DuckDB as a layer**, the same pinned version as the model's layer. A test holds the two pins and `requirements-dev.txt` equal, because the model fingerprint includes the DuckDB version.
- **Time-zone data in the layer** (the designer's call). The site's code converts times with Python's `zoneinfo`, and whether the Lambda image carries that data is not known ([nightly-model.md](nightly-model.md), "Unverified"). Python's documentation says the lookup "first searches the directories specified in TZPATH for a file matching `key`, and on failure looks for a match in the tzdata package", and "To set the system to ignore the system data and use the tzdata package instead, set `PYTHONTZPATH=""`." So the layer pins `tzdata` and the function sets that variable. The design then does not depend on the image, and the zone data changes only by a deploy.
- **A folder DuckDB can write.** The frozen loader opens DuckDB with its defaults, and a Lambda's code folder is read-only. AWS: "At run time, the file system is read-only, except for `/tmp`." The function makes its work folder under `/tmp` the current folder before the build. Whether DuckDB writes anything at this size was not measured; the dry run shows it.
- The function checks, as the model's does, that DuckDB has installed no extension beyond the built-in ones.

## The frozen record

Nothing under `src/model/` changes, nor `src/timeline/load.py`, `counting.py`, `rates.py` or `record.py`. The function calls `timeline.build.build()`, which calls them as it does on the Mac. The sentence checks and the names fallback are new code in files that are not frozen, and they read what the frozen functions return. The existing tests that hold the frozen files to the `record-v1` tag stay as they are.

The function does not run `timeline.record` (my call 7). Until the follow-on, the record's files are written on the Mac, as today; since 2026-12-22 a function of their own writes them ([nightly-record.md](nightly-record.md)). The dated note (my call 10) keeps the time that `record.py`'s `--first-upload` will one day be given. q23 writes the note and changes nothing in `record.py`.

## Words that change on the site

Each is for my approval before the build ships. Both new sentences passed `timeline.check` in a scratch copy of the "How this works" page.

1. Sentence 1, under "The sentence checks" above.
2. "How it's built" today says: "I upload the pages by hand." It becomes false. Proposed: "A program builds the pages again every night and uploads them. If a night's build fails, the pages from the night before stay up." The next sentence stays: "Before each upload, a check reads every page and refuses the upload if it finds wording that claims more than the airport's list showed."
3. The eight spoken names.
4. A comment in `src/timeline/static/fromhere.js` says "Uploads are by hand". It is served to readers, so it is corrected too.

The opening line "it isn't live: each page says when it was last updated" stays true.

## Tests and mutation checks

In-memory buckets, an injected clock and an injected ping, as the model's function has. Each row gets entries in `scripts/mutation_check.py`.

| Part | Test | Breaks that must be caught |
|---|---|---|
| Reading the model | a table whose size or hash differs; a missing pointer; a model fingerprint that differs | the hash check removed; the fingerprint guard removed |
| Nothing new | same build and same code uploads nothing; same build with new code uploads | the code half of the comparison dropped |
| Freshness | a board 25 hours old passes and one 27 hours old fails, on the "unchanged" path too | the limit removed; the "unchanged" path skipping it |
| Sentence checks | for each, a small model just inside its number and one just outside; the stop names the sentence and its two counts; a test fails when a guarded sentence's words change; on the Mac, each check's "Today" counts on the kept copy of build `20261210T074913Z-6beddde9` | a comparison flipped; a check not called from the build |
| Names fallback | a partner page for an airline with no kept name builds, with the title-cased name and the right possessive; kept names and "its airline" pages unchanged; the build hands back the waiting list (`names.needed()` less the kept list) and the airlines that used the fallback | the fallback returning nothing; the title-casing removed; the waiting list swapped for the fallback list |
| Wording check | a banned phrase or a missing line in the built folder: nothing uploaded, `/fail` | the call removed; its result ignored |
| File types | an unknown type stops; the marker is never sent; each type's content type and `max-age=300`; the list equals `publish.sh`'s | the allowlist widened; a content type swapped |
| Guards | a wrong bucket name; too many deletions | either guard removed |
| Upload order | every new file before any replaced one; the front page the last upload; every deletion after every upload; a failure mid-upload deletes nothing | the order changed |
| The listing after | a bucket that differs from the build fails the night | the comparison removed |
| Dry run | writes nothing to the site bucket, no state, no dated note and no email; writes its file list | an upload in a dry run |
| Email | a new code sends once and is recorded; the same list the next night sends nothing; a failed send leaves the night good and the code unrecorded; a code that returns sends again | "gained a code" replaced by "non-empty"; recorded on failure |
| State | written last; a failed upload writes none | written before the upload |
| Dated note | written only after the listing matched, and before the state; its key carries the publish time; a second write to the same key raises and the first note is unchanged; none on an unchanged night, a dry run, a drill or a failed night; a failed write fails the night and writes no state; its fields | `put_new` replaced by a plain put; written before the upload; written on an unchanged night |
| Pings | start, success with the summary, `/fail` with the reason; an unsendable ping never fails the night | as in the model's tests |
| Drill | fails before reading anything, names its check, sends the test email | |
| Template | no statement names the archive bucket or CloudFront; the site bucket's actions are exactly put, delete and list; the model bucket is read-only on `latest.json` and `models/*`; the state bucket blocks public access, its notes' prefix is put-only, nothing can delete from it, no rule expires it and it is kept when the stack is deleted; no import or export; this start is at or after the model's start plus its timeout; the schedule defaults to `DISABLED`; no retries | each one widened or removed |
| Packaging | the DuckDB pins are equal in both layers and `requirements-dev.txt`; `tzdata` is pinned | a pin changed |
| Deploy script | identity first; the state always given; a clean tree; the commit passed is `HEAD`'s; the stack, template and build folder named on every `sam` call; any other stack refused | as in the model script's tests |
| Proof script | two builds that differ in one byte; a file on one side only; a content type that differs; a code fingerprint that differs | a comparison skipped |

CI lints the new template with the other three and counts the new package in its coverage.

## Deploy and prove (each step on the owner's go)

The owner runs the deploy script at the terminal. `scripts/deploy_publish.sh` follows `scripts/deploy_nightly.sh`: the schedule's state is always given, the tree must be clean and committed, the AWS identity is checked, and the healthchecks.io address and the email address are asked for at the prompt and written to no file. It also passes the commit to the stack, for the dated note.

**A proposal, flagged, not part of the design unless I say so:** the script could also require that the commit is on `origin/main`. The model's script has no such rule. The reason to consider it here: after q23 a deploy decides the public words every night, and the public code would then always be the code that wrote the public pages.

1. Before any deploy: the code is merged with its tests, its mutation entries and a fresh review. The owner reads the Mac's build with the new words and names. This is the last hand check of wording before the nightly job takes over.
2. The owner creates two healthchecks.io checks: the site's (period 1 day, grace 1 hour) and the terms reminder (period 30 days).
3. The deploy script with the schedule `DISABLED`. The change set must show only new resources in a new stack. Afterwards the other three stacks show no change, and the collector's next receipt arrives on time.
4. The owner confirms the email subscription from AWS's message.
5. A dry run by hand: `{"dry_run": true}`. It does everything up to the upload, touches nothing public, and writes one small file to the state bucket: every file's path, SHA-256 and content type. This is the first measurement in a Lambda: seconds by step, memory, disk.
6. The proof script on the Mac. It reads that file, fetches the same model build, builds the site from this checkout, and compares file by file. It also compares the code fingerprints. It exits 0 only when everything matches. Its result goes into this document.
7. The drill: the site's check goes red and its email arrives, the test email arrives, and the other checks stay green.
8. The first real publish, by hand, with the owner watching. Then the owner opens the site: the front page's "Updated" line, a day page, a flight, the search, "How this works" with its new words. The first dated note is in the state bucket, and its time is this publish's.
9. The deploy script with `ENABLED`. The next morning: a start and a success on healthchecks.io, and the pages read "Updated ... hours ago".
10. After seven nights: the seven summaries in a table under "Sizing", the rules for acting set, and the `noindex` follow-on open to decide.

### The first deploy, dry run and proof (2026-12-10)

- **Deploy**, schedule `DISABLED`, from commit 09c210b: the stack `flights-archive-publish` was created, its schedule `PublishFunctionNightly` is off, and the other three stacks' last-update times did not move (collector 2026-11-02 11:50, model 2026-12-10 07:45, site 2026-10-30 09:32 UTC). The collector's next receipt arrived on time (22:16:45Z). Only the site's healthchecks.io check exists so far; the terms reminder waits.
- **Dry run**, 22:15 UTC, the first measurement in a Lambda: model build 20261210T074913Z-6beddde9, board 14.5 hours old; 1,321 files (204 new, 1,117 replaced, none to delete), 39,041,046 bytes; the four sentence checks held with the counts under "The sentence checks"; 28.3 seconds (read 0.4, build 17.0, check 10.5), 871 seconds of the limit left; memory 472.8 MB by the function's own figure and 568 MB by AWS's "Max Memory Used", of 3,008; `/tmp` 47.8 MB; `tzpath` `[]` (the time-zone data is the layer's); DuckDB 1.5.6, Python 3.13.18, tzdata 2026.5.
- **Proof**, on the Mac right after:

  ```
  PYTHONPATH=src .venv/bin/python scripts/publish_check.py --state-bucket <StateBucketName> --model-bucket <ModelBucketName> --work /tmp/publish-proof-1
  ```

  ```
  dry run dry-run/20261210T221517Z.json, read from <StateBucketName>
  model build 20261210T074913Z-6beddde9, read from models/20261210T074913Z-6beddde9/manifest.json in <ModelBucketName>
  board time 2026-12-10T07:46:45Z
  commit 09c210bdcdcdb6b6d095e9c715121bc13b514a30, the one the function was deployed from
  site code SHA-256 643cbb3d8be4ac0563ba728cc16272909a11f2f5328081d8cf5c3494557ea519: this checkout's equals the function's
  model fingerprint 646e2ef55716bf7552aaed86fad754f244ef921737082ef0924e513457aaf7c0: this checkout's equals the function's
  files: lambda 1,321, mac 1,321
  identical: every file's key, size, SHA-256 and content type
  ```

  Exit 0: the function in AWS and this Mac build the same site from the same model, file for file.

## Takedown

Switch the schedule off first: `sh scripts/deploy_publish.sh DISABLED`. Then the two commands in [publishing.md](publishing.md): empty the site bucket and invalidate `/*`. In the other order, the next 02:00 UTC run puts the whole site back. The dated notes stay where they are, in the state bucket.

A faster off-switch was considered and not built (the designer's call): the deploy script is the one switch.

## The Mac's role

The Mac stops being the site's source. It keeps three jobs:

- **Development and the owner's eyes.** A change of words is built and read on the Mac before its deploy.
- **The proof**, after any change to DuckDB, Python or the processor type, as the model's comparison is rerun.
- **The fallback.** `scripts/publish.sh` stays, with one more refusal since the forecast model: a folder built before it. What it uploads lasts until the next night's publish, so a wording change that should stay needs a deploy. It writes no dated note.

The record's files were to be written on the Mac until the follow-on, which is live since 2026-12-22 ([nightly-record.md](nightly-record.md)).

## Cost

Prices are AWS's public price list for il-central-1, read 2026-12-10 (files of 2026-11-25 for Lambda, SNS and EventBridge, 2026-12-08 for CloudWatch, 2026-12-10 for S3).

- Lambda on arm64: $0.0000140001 a GB-second. At 3,008 MB that is $0.0000411 a second.
- S3: $0.0055 per 1,000 PUT or LIST requests, $0.0044 per 10,000 GETs, $0.025 a GB-month.
- The schedule: "$0 for the first 14 million scheduled invocations".
- SNS: "First 1,000 Amazon SNS Email/Email-JSON Notifications per month are free", then $2.10 per 100,000; the first million requests a month are free.
- Logs: $0.50 a GB taken in; a night writes a few KB.
- healthchecks.io: $0 on its free plan, as [nightly-model.md](nightly-model.md) records (not re-read).

| | Today | A year on (a guess) |
|---|---|---|
| Files uploaded a night | 1,321 | about 4,600, at 9 new files a day |
| Run length assumed | 120 s | 300 s |
| Lambda, one night | $0.0049 | $0.0123 |
| Requests, one night (the uploads, the state file and the dated note, the listing requests, five reads) | $0.0073 | $0.0254 |
| A month of nights | $0.37 | $1.13 |
| The site stored | under $0.01 (39 MB) | under $0.01 |
| Emails, schedule, logs, healthchecks.io | $0 | $0 |
| **A month, list price** | **$0.37** | **about $1.13** |
| **A month, if the free allowance covers Lambda's memory time** | **$0.22** | **about $0.76** |

- One night's requests today: 1,321 uploads, 2 small writes (the state file and the dated note) and 4 listing requests, 1,327 at $0.0055 per 1,000, plus five reads. S3 lists "up to 1,000" objects a request, so each of the night's two listings takes two requests today. A year on: about 4,600 uploads, the 2 small writes and 10 listing requests, five for each listing: 4,612.
- The dated note is one of those writes: $0.0000055 a night, about a fifth of a cent a year. A year of notes stores under a megabyte.
- Lambda's free allowance is 400,000 GB-seconds a month across the account. This function would use about 10,600 of them today.
- CloudFront is unchanged: no invalidations, and readers' requests stay inside its free allowance ([publishing.md](publishing.md), "Cost").
- A second run a day adds a second model run, about 1.2 cents today, and a second site run, about 1.2 cents: about $0.70 a month.
- The hand upload cost about half a cent each; [publishing.md](publishing.md) estimated a daily upload at about $0.16 a month when the site had 961 files.

## Changes to other documents

New wording that speaks for the owner is proposed here for my approval.

**[terms.md](terms.md), "What it asks of us", the "Changes (clause 2)" line** becomes:

> Changes (clause 2): once a month I check the terms page's update date in my browser; if it has moved past 30/08/2025, I read the terms again and do what they ask, taking the site down first if they require it. The site publishes itself every night and does not wait for this reading (my call, 2026-12-10); a reminder emails me when a month passes without one ([nightly-site.md](nightly-site.md), "The terms reminder"). Before the nightly publish, I made this check before each upload.

**[publishing.md](publishing.md):**

- "The terms date" becomes:

  > **The terms date** (`docs/terms.md`, clause 2) is not a script flag: anyone could copy it from our own doc. Since the nightly publish I read the date on the live page once a month, not before each upload, and a reminder emails me when a month passes without that reading ([nightly-site.md](nightly-site.md), "The terms reminder"). A changed date stops no upload by itself: I read the terms again and act on them.

- "The sentences on "How this works" that rest on the data" becomes:

  > **The sentences on "How this works" that rest on the data** (my decision at the q27 hand check, 2026-11-17, changed 2026-12-10): the first is reworded to rest on no data, and each of the other four now has a check in the build that stops it when the sentence no longer holds ([nightly-site.md](nightly-site.md), "The sentence checks"). Nothing is re-read by hand before an upload.

- "Deploy, then publish" gains a first line, and its step 3 changes:

  > The site is published every night by the function in [nightly-site.md](nightly-site.md). The steps below are the hand upload, kept as the fallback; what it uploads lasts until the next night's publish.
  >
  > 3. `sh scripts/publish.sh`. The build's own checks hold the "How this works" sentences, and I read the terms date monthly, so my go no longer carries either.

- "Takedown": the schedule goes off first, as above.
- The grade line, "The site is a snapshot" in the opening list, the cost total, and the "Rejected" line "Publishing automatically after each build: left to q23" each get a pointer to this document.

**Others**, plain corrections with no new decisions:

- `README.md`: "The site does not read these tables yet"; the site's line and the flow picture's "a checked upload, by hand"; the cost line; "A site that rebuilds itself every night" under what's next.
- [operations.md](operations.md): a "Nightly site publish" section like the model's (what a night does, deploying, a run by hand, the dry run, the drill, the summary line, the dated notes, the alert, the email), and the "Publishing" paragraph.
- [flight-lookup.md](flight-lookup.md), "Keeping the figures current": "Uploads are by hand". Its table "What is honest now, and what is public" holds one line back "until the site is rebuilt on a schedule". q23 meets that condition and turns nothing on.
- [site-redesign.md](site-redesign.md): "Freshness: the scheduled rebuild comes next".
- [data-model.md](data-model.md), "Nightly run": "the site is still built from the laptop's build".
- [nightly-model.md](nightly-model.md), "What q23 needs": a pointer here.
- `docs/README.md`: an index line for this document.

## What you might not think to ask

- **After q23 a deploy changes the public site.** Today a deploy of code changes nothing a reader sees until the owner uploads. Afterwards the next night publishes whatever was deployed. The hand check of words belongs before the deploy.
- **A hand upload lasts one night.** The function overwrites it at 02:00 UTC.
- **A hand upload leaves no dated note.** After the gate, if a sign's split is first uploaded by `publish.sh`, its time is in the owner's own notes and nowhere else.
- **Two deploys go together.** A change to the model's code or DuckDB needs the model's stack and then this one on the same day, or the next night fails safe.
- **A sentence check will one day stop a night on purpose.** That is the sentence going out of date, not a fault. The fix is new words or a new number, then a deploy; the site ages by a day for each night it waits, and says so.
- **One email, then quiet.** healthchecks.io emails when a check goes down. Whether it repeats for every further failed night is not verified. A site stopped for a week may send one email.
- **The quiet email path.** See "The email": it can rot between uses, so the drill tests it.
- **The owner's look is no longer on every upload.** What catches a bad page now is the wording check, the sentence checks, the build's own stops and the proof that the function builds what the Mac builds. None of them reads a page the way a person does.
- **The site keeps growing.** About 3.4 files and 8.4 MB of memory a day over the first eight scheduled nights ("Sizing"; the design guessed 9 files and 8 MB). The summary carries both beside their limits.
- **Search engines see nothing yet.** `noindex` stays through q23.

## Approved by me (2026-12-10)

I read this design and approved it on 2026-12-10, with each item below as proposed:

1. Sentence 1's new words: "And the numbers know nothing about the news or the weather."
2. The "How it's built" sentence, as proposed under "Words that change on the site".
3. The four stops of the sentence checks (sentences 2 to 5), as in the table under "The sentence checks". Sentence 3's check counts every flight page (631 of 1,261 on the reference build), not only those with a flight still ahead.
4. The eight spoken names as drafted, "flydubai" and "KlasJet" included.
5. The new wording for [terms.md](terms.md) and [publishing.md](publishing.md), as proposed under "Changes to other documents".
6. Each "designer's call", as written: the 02:00 UTC schedule and not an S3 event; the model fingerprint guard; the upload order with a mixed window of minutes and no one-step switch; no invalidation; the 26-hour limit; the 25-deletion limit; 3,008 MB; the email only when the list gains a code, with its state in a private bucket; the fallback name only where the build stops today; time-zone data in the layer; the dry run and the file-by-file proof; no faster off-switch; the dated note's added fields, with the commit passed by the deploy script; the state bucket kept when its stack is deleted.
7. Not taken: the deploy script requiring the commit on `origin/main` stays a proposal and is not built, as for the model's deploy script.
8. Two new healthchecks.io checks, which I create before the deploy. Room for them on the free plan is still to be checked.
9. The memory rule for this function, as proposed under "Sizing".

## Left to the plan

- Every name: the stack, the package, the scripts, the keys, the event fields.
- The shape of what `build()` hands back, and where the sentence checks and the fallback live.
- Whether the upload is one file at a time or a few at once, by the dry run's and the first publish's seconds.
- The exact file-name rule, and how one test holds the function's content types equal to `publish.sh`'s.
- The summary's field names, and the rules for acting on its seconds and memory after the first week.
- The email's exact text.
- The proof script's layout, after `scripts/nightly_check.py`.
- The `tzdata` pin, and whether CI runs one test with `PYTHONTZPATH` empty.
- The mutation entries, picked by target file.
- The dated note's key and field names, and whether a bucket-policy rule also enforces its write-once, proved in a deployed stack.
- Whether the reference counts of the sentence checks are a test that skips where the local copy is missing, or a script beside `scripts/tagged_check.py`.

## Sources

Read or run on 2026-12-10.

- This repository: `site-template.yaml`, `scripts/publish.sh`, `model-stack/template.yaml`, `scripts/deploy_nightly.sh`, `template.yaml` (the collector's `AlertTopic`), `src/nightly/`, `src/timeline/` (`build.py`, `check.py`, `names.py`, `views.py`, `words.py`, `blend.py`, `static/fromhere.js`, and, read and not changed, `load.py`, `counting.py` and `record.py`), `src/model/rules.py` (read and not changed), and the documents linked above.
- Commands: the builds, the wording check and the counts under "What was measured"; `aws s3 ls --recursive --summarize` on the site bucket; `aws s3 cp` of the model bucket's pointer and five builds' manifests to the screen; `aws cloudformation describe-stacks`; `aws lambda get-account-settings` and `get-function-configuration`; `curl` of the live front page.
- AWS's price list: `https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/<service>/current/il-central-1/index.json` for `AWSLambda`, `AmazonS3`, `AmazonSNS`, `AWSEvents` and `AmazonCloudWatch`.
- CloudFront, how long an object is cached: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/Expiration.html
- CloudFront's managed cache policies: https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/using-managed-cache-policies.html
- S3's consistency model (one key in one step, no step across keys): https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html
- S3 `GetObject`, a missing key with and without the list permission: https://docs.aws.amazon.com/AmazonS3/latest/API/API_GetObject.html
- Lambda's temporary disk, "between 512 MB and 10,240 MB": https://docs.aws.amazon.com/lambda/latest/dg/configuration-ephemeral-storage.html
- Lambda's temporary disk, its default ("The default value is 512, but can be any whole number between 512 and 10,240 MB."): https://docs.aws.amazon.com/lambda/latest/api/API_EphemeralStorage.html
- Lambda's files at run time ("At run time, the file system is read-only, except for `/tmp`. This behavior is the same as for other Lambda Event Functions."): https://docs.aws.amazon.com/lambda/latest/dg/cmr-building-images.html
- S3's conditional writes, the `If-None-Match` header: https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html ; enforcing them with a bucket policy: https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes-enforce.html
- S3 `ListObjectsV2` ("Returns some or all (up to 1,000) of the objects in a bucket with each request."): https://docs.aws.amazon.com/AmazonS3/latest/API/API_ListObjectsV2.html
- CloudFormation's `DeletionPolicy`: https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-attribute-deletionpolicy.html
- SNS email subscriptions: https://docs.aws.amazon.com/sns/latest/dg/sns-email-notifications.html
- healthchecks.io, a check's period and grace ("Minimum: 60 (one minute), maximum: 31536000 (365 days)"): https://healthchecks.io/docs/api/ ; its ping addresses accept "HEAD, GET, and POST": https://healthchecks.io/docs/http_api/
- Python's `zoneinfo`, its data sources: https://docs.python.org/3.13/library/zoneinfo.html
- GitHub Actions' `schedule` event: https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows

## Unverified

- **Whether the Python 3.13 Lambda image carries time-zone data.** The design does not depend on it.
- **Whether DuckDB writes temporary files during the site's load.**
- **healthchecks.io's free plan** (20 checks, as recorded on 2026-11-19) was not re-read, and whether the owner's account has room for two more checks is the owner's to see. Whether it repeats an email while a check stays down, and whether the email shows the failure's reason, were not read either.
- **The spellings "flydubai" and "KlasJet"** are from the drafter's memory.
- **Data moved between the function and S3** inside the region (about 47 MB a night) is not priced in the sums.
- **Lambda's temporary disk at its default size** is counted as free; at the listed $0.0000000408 a GB-second it would be under a hundredth of a cent a month.
- **That a GitHub-hosted runner is free for a public repository** is [data-model.md](data-model.md)'s statement, not re-read.
- **The growth figures** (9 files a day, 8 MB a day, the year-on column, the eight months to the memory line) are straight lines through two points.
- **The Lambda's speed against the Mac's** (1.3 to 1.7 times as long) is from the model's build, which is different work from the site's.
- **Megabytes.** The Mac's figures are in megabytes of a million bytes; how [will-it-fly-plan.md](will-it-fly-plan.md) rounded its 233 MB is not recorded. A Lambda's megabyte is 1,048,576 bytes, about 5% larger. The estimates ignore the difference.
- **A bucket-policy rule that enforces write-once on the notes' prefix.** AWS documents the condition key. That a rule built on it works as wanted in this stack is not tested.
