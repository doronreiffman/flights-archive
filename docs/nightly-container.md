# The nightly model build as a container task (q37)

Grade: production for one person's portfolio project. That means cheap and boring: tested code, a mutation check (the code is broken on purpose and a test must fail), a fresh review before anything ships, and no part without a one-sentence reason.

Status: approved by me on 2026-12-25, with the recommended answers to its four questions ([For the owner](#for-the-owner)). Written 2026-12-25 by an agent (Fable 5.2); its quotes, sums and claims about the code checked by another (Opus 5.6). No AWS command and no Docker build was run for the design itself. AWS's rules are quoted from AWS's own pages, read that day ([Sources](#sources)); what could not be sourced is under [Unverified](#unverified). I chose the container task on 2026-12-25, over more memory, narrower statements and AWS CodeBuild (my call), and this document does not reopen that. Built from [nightly-container-plan.md](nightly-container-plan.md) and reviewed on 2026-12-27; what differs from the text below is under [As built](#as-built). **On trial since 2026-12-28, and it will not take over** (my call, that day): a smaller change to the build itself, not live yet, deals with the cause, the temporary files. Until that change has proven itself the task runs every night beside the function, on a bucket the site does not read; then it is removed. What it measured is under [The trial](#the-trial).

Data: Israel Airports Authority, published on data.gov.il (dataset `flydata`). The counts here are of archived boards, not official figures.

## Why

The nightly model build ([nightly-model.md](nightly-model.md)) runs in a Lambda function. Its temporary disk is 10,240 MB, the most AWS gives a function. Over the 31 nights from 2026-11-26 to 2026-12-25 the disk's peak grew 51 to 53 MB a night. On a straight line it is full about 17 to 23 May 2027. Run time is not what ends it: a night grows 2.5 to 3.5 s, and Lambda now allows 1,800 s. More memory is no fix. On this Mac on 2026-12-25, with `model.build.build()` unchanged and 2 threads, DuckDB's temp files at a limit of 1 / 2 / 3 / 4 GB were 5.06 / 4.27 / 4.10 / 3.55 GB on 11,227 boards (made-up beyond 10 December, mostly single runs). That delays the full disk by about a month at best. A container task starts with 20 GiB of disk and can have 200.

## What changes and what does not

Three words first. A container is an ordinary program run with a file system of its own: its own Python and its own libraries. They are packed in one file called an image, built from a recipe file called a Dockerfile. AWS Fargate runs a container on a machine that AWS looks after, so there is no server of ours. One run is called a task. Amazon ECS is the service that starts tasks.

What changes:

- **Where the build runs.** One task a night on Fargate (arm64, 2 processors, 4 GB of memory, 20 GiB of disk), in place of the function.
- **How the code is packed.** An image in a private image store, in place of a zip and the DuckDB layer.
- **Who stops a run that takes too long.** Our own code. ECS has no time limit for such a task.
- **Where it is deployed from.** A new stack with its own deploy script. The stack that holds the model bucket is in no change set of the new parts.
- **Where the ping address is kept.** An encrypted parameter. Today it is a plain setting of the function.

What does not change:

- **The build.** `run()` in `src/nightly/handler.py` is called as it is, and it calls `model.build.build()` as it is. No frozen file (`src/model/`, `src/timeline/load.py`, `counting.py`, `rates.py`, `record.py`) is edited, wrapped or patched.
- **Every night from scratch**, with DuckDB at 1 GB and 2 threads, the same copy and the same checks.
- **What readers see.** The same bucket, the same `models/<build id>/` folders, the same `latest.json` written last and only forward, the same 30-day clean-up. The site publish (02:00 UTC) and the record (02:20) are neither changed nor deployed.
- **The schedule**, 01:40 UTC, and **the alert**: one healthchecks.io check that gets a start, then a success or a failure.
- **The collector and the archive.** The task reads `raw/` and `receipts/` and nothing else there, as the function does.

## 1. The parts in AWS

**Recommended: a stack of its own, `flights-archive-model-task`**, from a template in a folder of its own with its own `samconfig.toml`, deployed only by a script, as the model, publish and record stacks are. It is told the model bucket's name as a parameter and does not import it, as the publish and record stacks are told. Why not add the parts to `flights-archive-model`: that stack holds the model bucket, and every deploy of the new parts would put a change set on it. This way the bucket's stack is deployed only to switch the function's schedule, with the script that exists, and once more to remove the function (section 7).

| Part | What it is | Why it is there |
|---|---|---|
| Image store (an ECR repository) | Where the built image is kept, private | Fargate fetches the image from it at every start. Its tags cannot be moved, and all but the newest five images expire |
| Cluster | A name that tasks are started under. It holds no machines and costs nothing | `RunTask`, the call that starts a task, asks for one |
| Task definition | The recipe for one run: the image, 2 processors, 4 GB, arm64, the two bucket names, where the log goes, where the ping address comes from | It is what the schedule starts. A deploy with a new image makes a new numbered revision, so a night can be traced to a deploy |
| Task role | What our code may call (a role is a set of permissions a service takes on) | The function's six S3 statements, copied ([nightly-model.md](nightly-model.md), section 5). A test holds the two equal while both exist |
| Execution role | What AWS's agent may do before our code starts: fetch the image, write the log, read the ping address | Held to the one repository, the one log group and the one parameter. Its permissions "aren't directly accessible by the containers in the task" |
| Schedule and its role | EventBridge Scheduler, `cron(40 1 * * ? *)`, calling `RunTask`. Its role may start this task definition on this cluster and hand it the two roles above (`iam:PassRole`) | As today, with `ScheduleState` given at every deploy |
| Network | A small private network (a VPC) of the stack's own: two public subnets in two zones, an internet gateway, and a security group (the task's firewall) | Below |
| Log group | `/flights-archive-model-task/nightly`, kept 30 days, created by the stack | The task's output: the summary line, and a traceback when a night fails |
| Ping address | One encrypted parameter (Parameter Store, `SecureString`) | So the secret is in no template, no task definition and no deploy output |
| Trial bucket | A second private bucket, used only until the switch. Everything in it expires after 7 days | So that the task has no permission on the live bucket during the proof (section 6). It leaves the template once it has emptied itself |

**The network: outbound only.** "For a task on Fargate to pull a container image, the task must have a route to the internet." The cheapest route is a public subnet and a public address for the task, $0.005 an hour while it runs. A public address does not make the task reachable. Its security group has no inbound rule, and "no inbound traffic is allowed until you add inbound rules". Its one outbound rule allows HTTPS, which is all the task speaks: the image store, S3, the log, the parameter and healthchecks.io (UNVERIFIED that HTTPS alone is enough, until the first run). Security groups do not filter name lookups or the task's own metadata address. Rejected: the account's default network (the stack would lean on a thing it did not create); a NAT gateway or private endpoints (each is billed by the hour whether or not a task runs; their prices are UNVERIFIED).

**The ping address.** AWS's advice: "Use AWS Secrets Manager or AWS Systems Manager Parameter Store for storing secret materials", and Parameter Store unless secrets must rotate or be shared. The task definition names the parameter under `secrets`, ECS puts its value into the container's `HEALTHCHECK_URL` at start, and `Config.from_env` reads it as today. CloudFormation cannot create it ("Parameters of type SecureString are not supported by AWS CloudFormation"), so the deploy script writes it after its echo-off prompt, and Enter keeps the current one. The standard tier is "No additional charge". Rejected: Secrets Manager (a monthly charge for each secret, its price UNVERIFIED); a plain environment variable (anyone who can read the task definition reads the address, as with the function today).

## 2. The image

- **Base.** Docker's official Python image, the slim kind on Debian 13, named by its Python version and by its digest (the image's SHA-256, so the name can never come to mean other bytes). The Linux stand-in that passed the four checks on 2026-11-19 was Debian 13 with Python 3.13.18 ([nightly-model.md](nightly-model.md), "What was measured"). Rejected: AWS's Lambda base image, which is made to be called by Lambda, not to run a command and exit.
- **Pins.** A requirements file for the image holds `duckdb==1.5.6` and `boto3==1.43.119`. A test holds both equal to what the Mac and CI install, as one does for the layer today. Python 3.13 is the base image's.
- **Contents.** `src/model/` and `src/nightly/`, the only code the build imports. A `.dockerignore` file lets nothing else in: without it the build hands the whole checkout to Docker, `data/` included. The program runs as a user with no special rights.
- **Who builds, and where.** The deploy script, on this Mac (Docker 29.5.0 with Colima 0.10.1; the Mac is arm64, so nothing is emulated). CI gets no AWS access. CI does build the image on every push and runs the drill inside it, pushing nothing, so a Dockerfile that stopped building is found before deploy day.
- **One commit, one image.** The script refuses a tree with changes no commit holds, as the other deploy scripts do. It tags the image with the commit's full hash and pushes it. The repository's tags are immutable: a second push of a tag is refused (`ImageTagAlreadyExistsException`), so an image that is already there is reused, never rebuilt. The template is given the image's digest, and the task definition names the image by it.
- **Old images.** A lifecycle rule keeps the newest five and expires the rest.
- **Security updates** arrive two ways. The machine and Fargate's own software are AWS's: "After a new platform version revision is launched, all new tasks are scheduled on this revision", and every night is a new task. The image never changes by itself. A newer Python or Debian arrives only by a commit that moves the base image's pin, then a deploy, then the comparison of section 6. The function has the same rule today: its runtime changes only on a deploy. What prompts that commit is question 4.

## 3. The code

**Recommended: one new module, `src/nightly/task.py`, run as `python -m nightly.task`.** It does what `handler()` does: it reads the environment, makes one S3 client, builds a `Runtime` and calls `run()` unchanged. It ends with exit code 0 on success and 1 on any error, which is how ECS learns the outcome. `handler()` stays until the function is removed.

| What Lambda gave | What the task uses |
|---|---|
| The request id (the last 8 characters of a build id) | The task's own id, from the address ECS gives every task (`ECS_CONTAINER_METADATA_URI_V4`, path `/task`, field `TaskARN`). The log stream's name carries the same id, so a build in S3 leads to its log. Outside ECS (a test, Docker on the Mac): a random id |
| The memory size | `Limits`, `Memory`, in the same reply |
| The seconds left | Our own limit minus the seconds run (section 5) |
| The timeout | The same limit, kept by the module |
| The event `{"drill": true}` | The argument `--drill` |
| A log handler | Lambda attaches one to Python's logger. A plain program has none, and the summary line would be dropped. The module sends the log to standard output, which ECS ships to the log group |
| A run by hand (`aws lambda invoke`) | `scripts/run_task.sh`, with `--drill` for the drill. It writes to AWS, so it runs on the owner's go |

Two readings change their meaning. The disk figure: `run()` measures the disk that holds its work folder. In a task that disk also holds the image, and such a reading also sees space that Fargate reserves, so the figure starts higher (by how much is UNVERIFIED; the trial nights show it). The manifest's `function_sha256` is a hash of the files in `src/nightly/`, so the new file changes it. No reader compares it. The model's fingerprint, which the publisher does check, does not move.

## 4. Sizes

| Setting | Value | Why | Room |
|---|---|---|---|
| Processors | 2, arm64 | DuckDB runs 2 threads; the function has about 1.7 processors' worth | See the run limit, below |
| Memory | 4 GB, the least that goes with 2 processors | The build's own peak was 1,117 to 1,174 MB on every night tabled in [nightly-model.md](nightly-model.md), and 1,164 MB on 2026-12-25, while the boards doubled | No end in sight on these figures. How Fargate counts memory is UNVERIFIED |
| DuckDB | 1 GB and 2 threads, unchanged | So the proof compares machines, not settings | A higher limit bought about a month of disk on the Mac: a later one-line change, with its own comparison |
| Disk | 20 GiB, the default; nothing is set | The peak was 2,656.5 MB on 2026-12-25 and grows 51 to 53 MB a night | About 320 to 340 nights, to November 2027 on a straight line. After that it is one number, up to 200 GiB: 40 GiB more costs about 6 cents a month at 20 minutes a night |
| Run limit | 1,080 s, and a hard stop at 1,140 s | A build must end before the site publish reads at 02:00 (section 5) | 219.7 s on 2026-12-25, growing 2.5 to 3.5 s a night: about 245 to 345 nights, late August to early December 2027, if a task runs at the function's speed (UNVERIFIED) |

On a straight line the disk and the run limit give out at about the same time, in 8 to 11 months. The disk is then one number to raise. Time is the limit that needs a step of its own: when a night passes 600 s, take it (section 7).

## 5. When things go wrong

**ECS has no time limit and no "one at a time" for a task started by `RunTask`.** The call's request has no field for either; its nearest are `count` and `clientToken`. A search of AWS's pages found neither. So both are ours to decide.

**The limit: 18 minutes, kept by the module.**

- At 1,080 s (`LIMIT_SECONDS`, a setting in the task definition) a timer raises an error in the build. `run()` already catches errors: it logs the error, pings `/fail` and the task exits 1. Nothing is uploaded after an error, and the pointer stays. Tried on this Mac on 2026-12-25 (DuckDB 1.5.6, Python 3.13.18): the timer's error came out of a long join and a long sorted write within a tenth of a second, and out of `model.build.build()` itself, stopped at 22 different moments, as fast. Closing DuckDB's connection afterwards can take longer: up to 5 s for some statements, past 28 s for a join the build does not have. The hard stop below covers that.
- The alert must say why. DuckDB hides our error behind its own: in the same trial `run()` pinged `/fail` with "RuntimeError: Query interrupted", and no word of a limit. So the module gives `run()` a ping function of its own, which adds "stopped at the 18-minute limit" or "stopped by ECS (SIGTERM)" to a failure when one of the two happened. `run()` takes its ping function as an argument already, so it stays as it is.
- The same handler answers SIGTERM, the signal ECS sends when a task is stopped: "This is SIGTERM by default. Then it will send a SIGKILL after waiting the StopTimeout duration", 30 seconds unless set. So a stop from outside also arrives as a failure with its reason.
- At 1,140 s a second timer, Python's `faulthandler`, writes where every thread stands to the log and ends the program. It works even when Python cannot run a handler, which is what a hang inside a library would be.

Why 18 minutes. The build starts at 01:40 and the site publish reads `latest.json` at 02:00. A build that ends later is not wrong, but the site then shows the day before's model and nobody is told: that model's last board is about 24.5 hours old at 02:00, and the site publish raises its alarm past 26. With this limit a night that cannot make 02:00 fails aloud. The figure allows about a minute between the schedule and the first line of our code (UNVERIFIED: no task has run). The trial nights measure that, and the figure is set again from them.

**Two at once: allowed, and harmless.** EventBridge Scheduler "provides at-least-once event delivery to targets", so one night can start twice, and a run by hand can overlap the night's. Each task has its own disk and its own folder in the bucket, every upload is write-once, and the pointer moves only forward ([nightly-model.md](nightly-model.md), section 4). A second run costs what one run costs. Rejected: a lock file in S3 (it needs a rule for a lock left by a killed run); asking ECS at the start whether another task is running (a new permission, and a rule for which of two gives way).

**The schedule retries the start, never the build.** If `RunTask` is refused with an error, Scheduler tries twice more within 5 minutes (`MaximumRetryAttempts: 2`, `MaximumEventAgeInSeconds: 300`) and then drops the night. Once `RunTask` is accepted, Scheduler's part is over: a build that then fails is not run again, and the next night is the retry, as today. Scheduler sends no message of its own. A refusal shows in its metrics (`TargetErrorCount`, `InvocationDroppedCount`), and in a queue only if one is set up for it. What it does with a call that is accepted but lists failures is UNVERIFIED.

**Maintenance.** Fargate stops tasks to replace its own software: "AWS stops the task on or after the task retirement date". It waits 7 days after its notice by default, and new tasks always start on the newest software, so a task that lives under 20 minutes is not reached. Only the account setting `fargateTaskRetirementWaitPeriod` at 0 ("immediately starts to retire the affected tasks") could stop a night in mid-run, and the design leaves it alone. A fault in the machine can still end any task: the fifth row.

| What goes wrong | What happens | What tells the owner | Does that exist today? |
|---|---|---|---|
| The start is refused (a role, a quota, a fault at AWS) | Two more tries, then no task that night | healthchecks.io: no ping for a day and an hour, so an email about an hour after the missed night | The rule exists. The task needs a check of its own, which the owner creates |
| The start is accepted but the container never runs (the image, the parameter, the network, no machine free) | ECS stops the task with a reason. None of our code ran | The same email | The same |
| A run hangs, or is too slow | `/fail` at 18 minutes with the reason; if that cannot run, the hard stop a minute later | An email at once; after a hard stop, within the hour | `/fail` exists in `run()`. The limit and its words are new code |
| Two at once | Both build. The pointer moves only forward | Nothing, and nothing needs to | Exists |
| Killed in mid-run (out of memory, a machine fault, a stop by hand) | SIGTERM leaves 30 seconds for `/fail`. A plain kill leaves none | An email at once, or within the hour: a start with no success | The start-then-silence alert exists. Answering SIGTERM is new code |
| healthchecks.io is down | No alert | Nothing | A known gap, as today |

The emails do not carry AWS's own reason in rows 1, 2 and 5. An out-of-memory kill leaves no line in our log, and "Stopped tasks only appear in the console for 1 hour". Question 3 is whether to keep those reasons.

## 6. The proof and the switch

**The comparison that exists is the proof.** `scripts/nightly_check.py` reads a model bucket's `latest.json`, builds the same boards on this Mac and compares the two models by the four checks of `scripts/tagged_check.py`: columns and types, rows both ways, `timeline.load.load()`, and the record's `progress.json`. The function's model passed it on 2026-11-22. The script takes any model bucket, so the task's model is checked the same way; equal to the Mac's on the same boards is equal to the function's.

**During the proof the task cannot touch the live bucket.** Until the switch the task is told the trial bucket, and its role names that bucket alone. The live `latest.json` is then out of reach by permission, not by a flag in the code, and `run()` needs no trial mode.

The steps, each on the owner's go:

1. Build and merge the module, the template, the Dockerfile and the scripts. Nothing is deployed, and no live stack changes.
2. The owner creates a healthchecks.io check for the task (period 1 day, grace 1 hour). The first deploy: schedule `DISABLED`, the trial bucket.
3. The drill by hand: the task's check alone shows a failure, and its email arrives. Then a run by hand, the first measurement of a task: start-up, seconds, memory, disk.
4. `nightly_check.py` on the trial bucket. Its output goes into this document.
5. Two more runs by hand prove the stops: one with `LIMIT_SECONDS` set to a few seconds, one stopped from the console in mid-build. Each must arrive as a failure with its reason.
6. Deploy `ENABLED`, still on the trial bucket. Both jobs now run every night, and the function alone writes the live bucket. At least five nights in a row must be clean: a success ping, a build under the limit, and the same rows in each table as the function's build whenever both read the same newest receipt. `nightly_check.py` again on the last of them.
7. **The switch.** Deploy the task with the live bucket's name, then run it once by hand: that proves its permissions there, by moving the live pointer to a fresh build hours before anything reads it. The same day, `sh scripts/deploy_nightly.sh DISABLED` switches the function's schedule off, and the owner pauses the function's healthchecks.io check, which would otherwise report a missing night a day later. A night on which both run is harmless. A night on which neither runs is the one to avoid, so the task goes on first.
8. The morning after: the live build's id ends in a task's id, the site publish and the record ran clean, and `nightly_check.py` passes on the live bucket.
9. **Going back** is two commands and no code change: `sh scripts/deploy_nightly.sh ENABLED`, and the task's script with `DISABLED`; the function's check is switched back on. It works for as long as the function exists and its disk still holds a night.

**When to switch: after the forecast model's public test has started** (my call, 2026-12-25). The forecast's rehearsal needs five clean nights in a row before its start ([forecast-model-plan.md](forecast-model-plan.md), Task 26), and this build feeds every one of them: a night with no new model is "unchanged" for the site publish, stores no new chance file, and so is not clean. Steps 1 to 6 touch nothing those nights read, so they can go ahead meanwhile. Step 7 waits.

## 7. The old function, and the stage kept in S3

**The function stays, switched off, as the way back,** until 30 nights of the task have passed clean. Then one deploy of `flights-archive-model` removes the function, its layer, its schedule and its log group. `handler()`, the layer's folder and the function's tests leave the repository; `run()` and the rest of `src/nightly/` stay, since the task uses them. That change set must show removals only, and no line for the bucket. The same template change gives the bucket `DeletionPolicy: Retain` and `UpdateReplacePolicy: Retain`, so that no later mistake in a stack that holds nothing else can delete it. The function is no way back after about May 2027 in any case: its disk is full then.

**The stage kept in S3 ([nightly-stage-plan.md](nightly-stage-plan.md)) stays on hold, and stays wanted.** It was parked because it does nothing for the disk. With the task the disk is a setting, time is the limit that needs work, and staging is most of a night: 129.4 of 219.7 s on 2026-12-25. The plan keeps the stage in S3, so it fits a task as well as a function; its cost figures and its words about Lambda need redoing, and it has been reviewed once. A cheaper step comes before it: start the build earlier than 01:40, one line, which costs the model its newest board or two. When a night passes 600 s, take one of the two.

## 8. Cost

Prices are AWS's public price list files for il-central-1, published 2026-12-10 and 2026-12-14. Fargate on arm64: $0.04145152 a processor-hour and $0.00455168 a GB-hour, so 2 processors and 4 GB with a public address ($0.005 an hour) cost $0.106 an hour. Lambda on arm64: $0.0000140001 a GB-second. The image store: $0.10 a GB-month. S3's request price is the one in [nightly-model.md](nightly-model.md), "Cost". A month is 30.4 nights.

| A month | Now | At 20 minutes a night |
|---|---|---|
| The function's run time | $0.28 (219.7 s a night) | $1.52, a ceiling: its disk is full long before |
| The task's run time, address included | $0.27 (taken as 5 minutes a night, UNVERIFIED) | $1.08 |
| The image store, five images (their size is UNVERIFIED) | under $0.05 | under $0.05 |
| Copying the archive from S3, for each job | $0.15 (10,874 objects on 2026-12-25) | about $0.98 (about 73,000 objects, a straight line) |
| **The function, all in (today)** | **$0.43** | not reached |
| **The task, all in** | **$0.47** | **$2.11** |
| **Both, side by side** | **$0.90** | $4.61, a ceiling |

Fargate bills by the second with a one-minute minimum. The task's "now" assumes it runs as fast as the function, plus about a minute of start-up; neither was measured when this was written ([The trial](#the-trial) has both). If Lambda's free allowance covers the function's run time today, the real change is from about $0.15 to $0.47 a month. The parameter, the cluster, the network and the schedule cost nothing; the logs and the trial bucket, about a cent.

## 9. Left out on purpose

- **A lock for "one at a time"**: two at once are harmless (section 5).
- **A time limit from outside the program** (AWS Batch, or Step Functions around the task): more parts than the harm is worth. A hang that got past both timers costs $0.106 an hour until the email, within the hour, is acted on.
- **AWS access for CI**, and images built there: a new way into the account from a public repository.
- **Python packages pinned by hash, a read-only file system, a scan of each image for known faults.** The task takes no connection, reads its own buckets and calls one address. Each can be added later without changing the design.
- **Spot capacity** (cheaper machines that AWS may take back mid-run), and **a disk that lasts between nights** (EFS).
- **Any change to the site publish, the record or the collector**, their schedules included.

## For the owner

1. **When does the task take over the live bucket?** Recommended: after the forecast model's public test has started. Under that answer: the build, the first deploy and the side-by-side nights go ahead now, the function keeps writing the live pointer until then, and two jobs run for longer, about 47 cents a month. If sooner: the switch falls inside the forecast's rehearsal, and a fault on a switch night breaks its run of five clean nights, which then starts again.
2. **A night that cannot make 02:00: fail aloud at 18 minutes, or finish late?** Recommended: fail aloud. Under that answer: an email at once, the pointer stays, and the site and the record both read the day before's model. If it may finish late (a limit of, say, 35 minutes, kept only against hangs): the model is built and the record at 02:20 reads it, but the site shows the day before's model with no word to anyone, every night once nights are that long.
3. **Keep AWS's own reasons for a night that failed outside our code?** Recommended: yes for a stopped task, no for a refused start. Under yes: one EventBridge rule copies each "task stopped" event (the reason, the exit code, the times) into the task's log group for 30 days, so an out-of-memory kill reads as one (how the rule writes to a log group is UNVERIFIED). A refused start would need a queue for Scheduler's errors; it is left out because the first trial night tests the schedule's own role where a refusal harms nothing, and `TargetErrorCount` shows a later one. If no to both: the emails still arrive, and a reason must be caught in the console within the hour.
4. **What prompts a newer base image?** Recommended: GitHub's Dependabot, once a month. It opens a pull request that moves the pin (UNVERIFIED for a pin by digest); CI builds the image and runs the tests; the owner merges, deploys and runs the comparison when it suits. Under that answer: about one pull request a month to look at, and an image never far behind. If no: the pin moves only at a deploy made for another reason, with less noise and an image that can sit unpatched for months. Under either, nothing reaches AWS without the owner's deploy.

**My answers, 2026-12-25:** the four recommendations as written. The task takes over the live bucket after the forecast model's public test has started; building it, its first deploy and the side-by-side nights may go ahead before. A night that cannot make 02:00 fails aloud at 18 minutes. AWS's reasons for a stopped task are kept for 30 days, a refused start's are not. Dependabot proposes a newer base image once a month.

## Left to the plan

- Names: the stack's folder, the scripts, the parameter, the trial bucket, the image's requirements file. The first deploy's order: the repository must exist before an image is pushed, and the task definition needs an image.
- How the script logs in to the image store without printing a token, and how it reads the pushed image's digest.
- How CI builds an arm64 image (GitHub's arm64 runners are free for public repositories).
- What the module does when the metadata address does not answer. Tests and mutation entries for the module, the template, the Dockerfile's text and the scripts; `cfn-lint` for the new template.
- Everything that rests on the function's 900 s timeout and its end by 01:55: the tests in `tests/test_publish_stack.py` and `tests/test_record_stack.py` that hold the two later jobs' starts after it, the comments in the publish and record templates, [nightly-site.md](nightly-site.md) and [nightly-record.md](nightly-record.md). They move to the task's start and hard stop.
- Other document updates: [nightly-model.md](nightly-model.md) ("What comes after", the status line) and [operations.md](operations.md).
- The rule and its log wiring, if question 3 is a yes.

## Sources

AWS's and GitHub's pages, read 2026-12-25. Each quote was checked against the page's own text.

- No time limit, no "one at a time": the request parameters of `RunTask`, https://docs.aws.amazon.com/AmazonECS/latest/APIReference/API_RunTask.html. They hold no time limit and no bar on a second task; `clientToken` is "An identifier that you provide to ensure the idempotency of the request." Scheduler's ECS target has no such field: https://docs.aws.amazon.com/scheduler/latest/APIReference/API_EcsParameters.html.
- Stop signals: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-lifecycle-explanation.html: "the container agent will send the stop signal defined in your container image ... This is SIGTERM by default. Then it will send a SIGKILL after waiting the StopTimeout duration set in the task definition." `stopTimeout`: "If the parameter isn't specified, then the default value of 30 seconds is used. The maximum value is 120 seconds." (https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_definition_parameters.html, which also gives "2048 (2 vCPU)": "Between 4 GB and 16 GB in 1 GB increments".)
- Maintenance: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-maintenance.html: "For standalone task retirement, AWS stops the task on or after the task retirement date. Amazon ECS doesn't launch a replacement task when a task is stopped."; "After a new platform version revision is launched, all new tasks are scheduled on this revision."; "Can I opt-out of task retirement? No." The wait: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/prepare-task-retirement.html: "The default wait period is 7 days."; "0 - AWS sends the notification, and immediately starts to retire the affected tasks."
- Scheduler: https://docs.aws.amazon.com/scheduler/latest/UserGuide/what-is-scheduler.html: "EventBridge Scheduler provides at-least-once event delivery to targets, meaning that at least one delivery succeeds with a response from the target." Retries: https://docs.aws.amazon.com/scheduler/latest/APIReference/API_RetryPolicy.html: `MaximumEventAgeInSeconds` "Minimum value of 60", `MaximumRetryAttempts` "Minimum value of 0. Maximum value of 185." Metrics: https://docs.aws.amazon.com/scheduler/latest/UserGuide/monitoring-cloudwatch.html: `TargetErrorCount`, "Emitted when the target returns an exception after EventBridge Scheduler calls the target API."; `InvocationDroppedCount`, "Emitted when EventBridge Scheduler stops attempting to invoke the target after a schedule's retry policy has been exhausted." The queue: https://docs.aws.amazon.com/scheduler/latest/UserGuide/configuring-schedule-dlq.html: "When a schedule fails to invoke its target, EventBridge Scheduler delivers a JSON payload containing invocation details and any response received from the target to an Amazon SQS standard queue that you specify." Start times: https://docs.aws.amazon.com/scheduler/latest/UserGuide/troubleshooting.html: "schedule invocations are not clamped to the 0th second of a minute."
- The two roles: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task_execution_IAM_role.html: "The task execution role grants the Amazon ECS container and Fargate agents permission to make AWS API calls on your behalf."; its uses: "pulls a container image from an Amazon ECR private repository", "sends container logs to CloudWatch Logs using the awslogs log driver", "the task definition references sensitive data using Secrets Manager secrets or AWS Systems Manager Parameter Store parameters"; "ssm:GetParameters — Required if you are referencing a Systems Manager Parameter Store parameter in a task definition."; "kms:Decrypt — Required only if your secret uses a customer managed key and not the default key." https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html: "This role allows your application code (running in the container) to use other AWS services."
- The schedule's role: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/CWE_IAM_role.html (written for EventBridge rules): `ecs:RunTask`, and "you must add iam:PassRole permissions for each task execution role, task role, or task role override".
- The secret: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/specifying-sensitive-data.html: "Use AWS Secrets Manager or AWS Systems Manager Parameter Store for storing secret materials"; "To utilize these features, use Secrets Manager. Otherwise, use encrypted parameters in Systems Manager Parameter Store." https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-ssm-parameter.html: "Parameters of type SecureString are not supported by AWS CloudFormation." The standard tier's cost, "No additional charge": https://docs.aws.amazon.com/systems-manager/latest/userguide/parameter-store-advanced-parameters.html.
- The disk: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-task-storage.html: "receive a minimum of 20 GiB of ephemeral storage. The total amount of ephemeral storage can be increased, up to a maximum of 200 GiB."; "The pulled, compressed, and the uncompressed container image for the task is stored on the ephemeral storage."; "Fargate reserves space on disk ... you can see this additional storage in other tools such as df."
- The task's id and memory: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-metadata-endpoint-v4-fargate.html: "an environment variable named ECS_CONTAINER_METADATA_URI_V4 is injected into each container in a task"; its reply's `TaskARN` and `Limits` ("The resource limits specified at the task levels such as CPU (expressed in vCPUs) and memory"): https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-metadata-endpoint-v4-fargate-response.html.
- The network: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-task-networking.html: "For a task on Fargate to pull a container image, the task must have a route to the internet." https://docs.aws.amazon.com/vpc/latest/userguide/security-group-rules.html: "When you first create a security group, it has no inbound rules. Therefore, no inbound traffic is allowed until you add inbound rules to the security group." What security groups do not filter (DNS, "Amazon ECS task metadata endpoints"): https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html.
- The image store: https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-tag-mutability.html: "the ImageTagAlreadyExistsException error is returned if you push an image with a tag that is already in the repository"; https://docs.aws.amazon.com/AmazonECR/latest/userguide/LifecyclePolicies.html: "images become expired within 24 hours after they meet the expiration criteria".
- arm64 on Fargate: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs-arm64.html names one place without it, a zone of US East. Stopped tasks: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/stopped-task-errors.html: "Stopped tasks only appear in the console for 1 hour." Task events: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs_cwe_events.html: "If the state of a task or service changes, an event is generated and is sent to Amazon EventBridge."
- GitHub: https://docs.github.com/en/actions/reference/runners/github-hosted-runners: "Use of the standard GitHub-hosted runners is free and unlimited on public repositories", with `ubuntu-24.04-arm` in its table. Dependabot lists `docker` among the kinds of file it updates: https://docs.github.com/en/code-security/dependabot/ecosystems-supported-by-dependabot/supported-ecosystems-and-repositories.

## The trial

Deployed on 2026-12-28 on its trial bucket, the schedule on since that day at 01:40 UTC, beside the function. Four full runs, three by hand that day and the first scheduled night, by their own summary lines, with the function's scheduled nights of the same dates. Three more tasks that day were stopped early on purpose, to prove the alert, the time limit and a stop by hand.

| Run (UTC) | Boards | Total | Copy | Build | Memory | Temporary disk |
|---|---|---|---|---|---|---|
| Function, 2026-12-28 01:40 | 5,639 | 224.9 s | 34.4 s | 187.9 s | 1,147.6 MB | 2,713.5 MB |
| Task, 2026-12-28 10:00 | 5,672 | 161.5 s | 30.9 s | 127.8 s | 1,143.2 MB | 3,662.5 MB |
| Task, 2026-12-28 10:10 | 5,673 | 169.3 s | 26.3 s | 140.2 s | 1,149.1 MB | 3,435.5 MB |
| Task, 2026-12-28 10:29 | 5,674 | 137.5 s | 22.5 s | 112.6 s | 1,188.5 MB | 3,629.4 MB |
| Function, 2026-12-29 01:40 | 5,734 | 282.9 s | 38.4 s | 241.4 s | 1,151.3 MB | 2,871.7 MB |
| Task, 2026-12-29 01:41 | 5,734 | 165.0 s | 29.6 s | 132.8 s | 1,143.4 MB | 3,727.0 MB |

The task was faster than the function on each date and used more temporary disk; why it used more was not looked into. From its creation to its stop the scheduled task took 212 s, 47 s more than its own total. These runs also settle what the design could not know before them: the schedule's role and an outbound rule for HTTPS alone are enough, and AWS's line on each stopped task reaches the log group.

## As built

Built 2026-12-25 to 27 (the plan's Tasks 1 to 7; every change on the way is in the plan's "Deviations"). It was first deployed on 2026-12-28 ([The trial](#the-trial)). Where the text above says something else, this holds:

- **Two stacks, not one.** The image store and the trial bucket are in `flights-archive-model-task-base`, everything else in `flights-archive-model-task`: a task definition needs an image, and an image needs a store.
- **The task is told its region** (`AWS_DEFAULT_REGION`). Without it boto3 looks in us-east-1.
- **ECS waits 120 seconds after SIGTERM, not 30.** A stop during the copy is reported only once the queued downloads have ended, up to about 35 seconds.
- **The time-limit proof uses 90 seconds, not "a few",** so that it lands in the build and not in the copy.
- **The old function leaves in two deploys, not one** (section 7): the bucket's keep rules first, then the removal.
- **Going back takes both words:** the task's script is given `DISABLED LIVE`, from the commit it was deployed from (section 6, step 9).
- **Two clean-up rules in the image store:** the newest five images, and parts without a tag after a day.
- **A stop in the moment after the pointer has moved** (about 0.1 s of a night) is reported as a failure although `latest.json` already names the new, complete model. The unchanged `run()` does the same with any error there. So "Nothing is uploaded after an error, and the pointer stays" (section 5) does not hold in that moment.
- **Settled from "Unverified" below:** the image's size (347 MB on the disk, about 85 MB packed). How an EventBridge rule writes to a log group (by a policy on the group; seen working on 2026-12-28). That Dependabot moves a tag and its digest together (read in its code; the first pull request shows it). Some of the rest was settled by the first runs ([The trial](#the-trial)); the plan's table "Coverage" says what waits longer.

## Unverified

Each of these is marked UNVERIFIED where the design leans on it, or is an assumption behind a figure.

- **A task's speed and start-up.** Not known when this was written; [The trial](#the-trial) has the first figures. The "5 minutes a night", the room of 8 to 11 months and the 18-minute figure all assume the function's speed and about a minute of start-up.
- **Memory in a task.** In the function, AWS's memory figure grew with the files on the temporary disk and the nights still built. How Fargate counts such files, and whether 4 GB always holds, is not known.
- **The disk reading in a task**: what it counts and what size it reports. The image's size is a guess (about 0.1 GB packed, under 0.5 GB on the task's disk) until one is built.
- **What Scheduler does when `RunTask` answers "accepted" with a list of failures** (no machine free, for one): whether it retries or counts that as delivered. Its default retry policy was not read either; the template sets its own.
- **The schedule's role**: the page quoted is for EventBridge rules, and the same two permissions are assumed for Scheduler. Whether an outbound rule for HTTPS alone is enough. The first runs settle both.
- **This account**: its Fargate quota for a new account, its `fargateTaskRetirementWaitPeriod` (taken as the default), and whether it is inside Lambda's free allowance. No AWS command was run.
- **Prices not read**: Secrets Manager, a NAT gateway, private endpoints, EventBridge's rule for task events, and whether Fargate has any free allowance. Whether the public address is billed by the second or by the whole hour: by the hour it is 15 cents a month, not about one.
- **The archive's size later.** The 73,000 objects are a straight line 307 nights on from the night of 2026-12-25 (5,356 boards and 5,518 receipts, by its summary line).
- **Growth past the measured range.** Every "room" figure is a straight line. Temp files were measured up to 11,227 boards, about two months ahead.
- **One thing the parts above leave out**: the task must be told its region (`AWS_DEFAULT_REGION`), or boto3 looks in us-east-1 (tried 2026-12-25; the plan adds it).
- **Not read or not tried**: that Dependabot moves a digest together with its version; how an EventBridge rule writes to a log group (question 3); that `sam deploy` takes a template with no function in it. That the timer stops DuckDB as promptly on Linux as it did on the Mac; the hard stop covers it if not.
