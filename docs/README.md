# Design notes

Written while building the project: each note says what was decided and why, the alternatives rejected, and what an independent review changed. Tags like (q7) are items in the project's work queue, kept outside this repository; the review sections name the model that reviewed and record each finding's fate.

- [operations.md](operations.md): how the collector works, deploying and running it, what it costs.
- [receipts.md](receipts.md): the write-once archive and the receipt written after every download.
- [data-model.md](data-model.md): from raw boards to observations and flights; the rules and what is still uncertain about them.
- [data-quality-2026-10-29.md](data-quality-2026-10-29.md): the first report on real snapshots.
- [site-redesign.md](site-redesign.md): the history site's pages, the wording rules that keep it from claiming more than the airport's list showed, its look and the upload check: v2 as built on 2026-10-30, then "Will It Fly?" (q27).
- [timeline.md](timeline.md): the site's first version (v1), the partial-day rule and the decision to publish.
- [terms.md](terms.md): the data.gov.il terms, quoted, and what they ask of the project.
- [publishing.md](publishing.md): hosting the site on S3 and CloudFront, the upload checks, and the cost.
- [flight-lookup.md](flight-lookup.md): the design that put a traveller's own flight first: the counting rules, the table by how soon you fly, the blend behind each flight's chance (q27), and the signs and the gate that keep a sign off the site until it passes its test.
- [forecast-model.md](forecast-model.md): the design of the tested model that is to replace the blend (q28), built but for its start, nothing of it on the site yet: the formula, the one weather factor, the freeze, the bar it must pass on flights it has not seen, and the public accuracy record.
- [forecast-model-plan.md](forecast-model-plan.md): the plan for building it, task by task, approved 2026-12-23, the first four of its five merges built: the owner's steps, the order of the night's writes around a verdict, and what to do if a night goes wrong.
- [forecast-model-words.md](forecast-model-words.md): the words it changes, approved 2026-12-24 and not on the site yet: on the pages, in the verdict email and in the other documents.
- [flight-lookup-figures.md](flight-lookup-figures.md): the queries and results behind that design's figures, cited in it as (A1), (A2) and so on.
- [flight-lookup-plan.md](flight-lookup-plan.md): the plan that built it, task by task, with the deviations found along the way.
- [will-it-fly-plan.md](will-it-fly-plan.md): the plan that built "Will It Fly?" (q27), task by task, with the deviations found along the way and the back-test of the blend.
- [lighter-build.md](lighter-build.md): the design of the lighter model build (q5): what was measured, the staging of each date folder's work, the limits, and the comparison against the tagged code.
- [lighter-build-plan.md](lighter-build-plan.md): the plan that built it, task by task, with the deviations found along the way.
- [nightly-model.md](nightly-model.md): the design of the nightly model build (q2): a function that copies the archive, builds the model once a night and writes it to a bucket of its own; sizing, permissions, the alert and the cost.
- [nightly-model-plan.md](nightly-model-plan.md): the plan that built it, task by task, with the deviations found along the way and the owner's deploy checklist.
- [nightly-stage-plan.md](nightly-stage-plan.md): the plan for keeping each day's prepared data in S3 between nights (q35), on hold since 2026-12-23; it would shorten a night's run, if that is ever needed.
- [nightly-container.md](nightly-container.md): the step after, approved 2026-12-25: the same build as a scheduled container task (ECS on Fargate), since the function's 10 GB disk fills in about May 2027. On trial since 2026-12-28 on a bucket of its own; decided the same day that it will not take over, since a smaller change to the build, not live yet, stops the temporary files that fill it.
- [nightly-container-plan.md](nightly-container-plan.md): the plan that built it, task by task, with the owner's deploy checklist; its last two tasks, the switch and the clean-up after it, fall away with that decision.
- [nightly-site.md](nightly-site.md): the design of the nightly site publish (q23): a function that reads the newest model build, builds the site, checks it and uploads it once a night; the checks, the missing-name fallback, the dated notes, the email, sizing, permissions, the alert and the cost.
- [nightly-site-plan.md](nightly-site-plan.md): the plan that built it, task by task, with the deviations found along the way and the owner's deploy checklist.
- [nightly-record.md](nightly-record.md): the design of the nightly record (q33): a function that runs the frozen statistical test on the newest model each night and keeps its notes and its first result in a private, locked bucket; the gate, the emails, permissions, sizing, the alert and the cost.
- [nightly-record-plan.md](nightly-record-plan.md): the plan that built it, task by task, with the deviations found along the way and the owner's deploy checklist.
