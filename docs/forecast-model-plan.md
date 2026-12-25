# The forecast model (q28) Implementation Plan

> **For agentic workers:** execute with the subagent-driven-development skill (or inline), task by task. Steps use checkboxes (`- [ ]`). Any implementer or reviewer may argue against a rule in this plan, the spec or the project's files: name the rule, why it is wrong here and what to do instead, and keep following it until the owner decides.

**Grade (quoted from the design):** "it runs unattended every night and shows public figures, so it gets tested code, a mutation check (the code is broken on purpose and a test must fail) and a fresh review before it ships. It stays small and cheap: nothing beyond the decisions below is built."

**Goal:** The nightly site publish works out a second, tested chance beside today's blend (the simple mix behind each flight's chance), stores both before it shows either, judges them by rules fixed in public beforehand, and puts the better one on the pages by itself: delays first, then cancellations.

**Cost (the design's):** about 8 cents a month added at list price, about 30 cents a year on. Open-Meteo, the weather service, is free for a site with no ads. No new stack, function, schedule or dependency.

**Architecture:** The rules sit in seven small files beside `src/timeline/blend.py`, held with it to a tag (a name fixed to one commit) from the day the test starts. `timeline.build` calls them once a night and gets every chance from that one result: the pages and the stored copy both come from it. `src/publisher/` fetches the weather, keeps the stored files in its private bucket, and writes the night's chance file and any verdict before the first page goes up. Everything new is switched by two values in `src/timeline/recipe.py`, the learned weights and the start; until both weight pairs are filled in, a night does exactly what it does today, and until the start is set, no page changes.

**Tech stack:** Python 3.13.18 (its standard library makes the weather calls), DuckDB 1.5.6, boto3 1.43.119, pytest 9.2.0, cfn-lint 1.58.0, Node 24.13.1 for the page script's tests, POSIX `sh`. Read in this checkout on 2026-12-23. Nothing is added.

**Spec:** [forecast-model.md](forecast-model.md) at a1dfaa8, approved by the owner on 2026-12-23 with its 15 decisions. Executors read it whole; its words win over any paraphrase here. The words come from [forecast-model-words.md](forecast-model-words.md), approved by the owner on 2026-12-24. Tasks name its lines by id (W-page-1, W-how-19) and never repeat them. Like that document, "the first version" is the blend and "the new version" the model, on "How this works" only.

**Reviewed** on 2026-12-23, the plan and the words each by a fresh agent (Opus 5.6). What held up against the code is folded in; nothing in the design was reopened.

## What a deploy shows at each merged state

The publisher may be redeployed for another reason while this is being built. The work reaches `main` in five merges and one small document change, each on the owner's go, and each safe to deploy:

| Merge | What is in it | What a deploy then shows and does |
|---|---|---|
| M1, after Task 11 | The delay half: rules, stored files, the night's new steps, the tools | The same pages, byte for byte. No weather call, no new file: the weights are empty, so the new steps are off. The role gains two prefixes it does not use yet |
| M2, after Task 13 | The cancellation half, and decision night | The same as M1 |
| M3, after Task 17, only once the owner has approved the words | The pages' new forms, the upload check's new rules, the deploy script's tag check | The same pages: the lines marked P in the words document name the tag and its start, so all of them wait for the start. Only the style sheet and one comment in the page script differ. (As built, the style sheet also gives "How this works" the space between its paragraphs, the upload check is stricter on today's pages too, and its nightly error is worded more clearly: Deviations 37, 38 and 40) |
| The privacy line, in Task 22 | `docs/terms.md` alone (W-docs-1), before the count it speaks of | Nothing: a document |
| M4, after Task 25 | The airports' positions, the weather limits, both weight pairs. No start | The same pages as M3. The night fetches weather and writes chance files marked "rehearsal", which no test ever reads. The documents say so |
| M5, the tagged commit | The start | Every line marked P: the footer, "What the numbers mean", and "How this works" with its two running tests. The chances shown are still the blend's, until each half's decision night |

## Premises checked (2026-12-23)

| Premise | Result | Source |
|---|---|---|
| The design is the approved one, and nothing of it is built | True: `main` is at a1dfaa8, clean | `git log`, `git status` |
| Baseline | 2,568 tests collected; 1,225 mutation entries; the four frozen timeline files equal tag `record-v1` | `pytest --collect-only`, `len(MUTATIONS)`, `git diff --quiet record-v1` |
| A night returns "unchanged" before it fetches or builds anything when both the model build and the site code are the published ones | True, so a verdict's unsent email needs its own check on that path | `src/publisher/handler.py:295-301` |
| The site code's fingerprint covers all of `src/timeline/` and `src/publisher/` | True: any change here means a new dry run and proof | `src/publisher/site.py:88` |
| The publisher may import no HTTP library, and the guard also walks `sentences.py` | True | `tests/test_publisher_handler.py:770-771`, `:819` |
| The role can read and write `state/*`, put into `dry-run/*` and `published/*`, list the state bucket, and delete nothing | True: `weather/*` and `chances/*` need a statement of their own | `publish-stack/template.yaml:140-166`, `tests/test_publish_stack.py:30`, `:217` |
| A failed night is not retried by AWS | True (`MaximumRetryAttempts: 0`) | `publish-stack/template.yaml` |
| The state file, the dated note and the dry run's file share one format number, and a state of another number is refused | True: the number stays 1, and the dry run's file only gains a field | `src/publisher/notes.py:28`, `:110` |
| The chances are worked out inside the page function today | True, for each page by itself; they move out (Task 6) | `src/timeline/views.py:402-404` |
| CI clones without tags | True: a test compares the held files with SHA-256 values written into it; the deploy script compares with the tag itself | `.github/workflows/ci.yml`, `tests/test_model_tagged.py:175` |
| Airports in the list | 106 codes, Ben Gurion's own among them (three odd rows give TLV as the other airport), so the table holds 105 others and Ben Gurion | counted on model build `20261210T074913Z-6beddde9` |
| Nights and calls to fetch | 44 nights from 28 October to 10 December, 66 to 87 airports each with Ben Gurion, 3,327 calls; the last 14 nights average 80. So about 4,370 calls through the night of 23 December, and 80 for each night after | counted on the same build: for each night, the airports of the numbers that the list of 01:30 UTC showed with a time still ahead |
| Which nights past flights read | The 24-hour points fall on 44 nights: seven flights on the night of 27 October, before the first saved list (they get no chance and are not scored), none on 28 October, then every night from 29 October. A run is 38.1 to 62.0 hours old at the scheduled time | counted on the same build |
| The weather reply's shape | One JSON object: `utc_offset_seconds` 0, `hourly_units` km/h, m and cm, `hourly` with `time` and three lists of 120, the first hour of gusts and of snowfall null | the one reply of 2026-12-23 (Ben Gurion, the run of 28 October 2026 12:00 UTC) |
| The request | Host `single-runs-api.open-meteo.com`, path `/v1/forecast`, `latitude`, `longitude`, `run=2026-12-22T00:00`, `hourly`, `models=ecmwf_ifs`; one location is one call when it asks for at most 10 variables and two weeks | Open-Meteo's Single Runs and pricing pages, read 2026-12-23 |
| `forecast_days=5` works on that address | UNVERIFIED: the reply held 120 hours, but the request that gave it is not on record. The first call of Task 21 shows it | |
| How long the runs are kept; whether other airports and nights answer | UNVERIFIED (the design's own list) | Task 21 |
| The 12:00 UTC run can be fetched by 02:00 UTC the next day | UNVERIFIED | Task 26, Step 6: `arrived` on the first scheduled night |
| The licence wants the credit as a link where the data is shown, a link to CC BY 4.0, and a note of changes | True | Open-Meteo's licence page, read 2026-12-23 |
| A source and licence for the airports' positions | UNVERIFIED; candidates in Task 20 | |
| AWS prices | as the design records them, not read again: UNVERIFIED | the design, "Cost" |

## Owner-run steps

No implementer or reviewer runs these. Each is a stop: nothing after it starts before the owner's go.

| Step | What it is | Task | Cost | Where | Go point |
|---|---|---|---|---|---|
| 1 | Approve the words: read forecast-model-words.md aloud and answer its own eight questions | before 13 | $0 | the document | Before Task 13 starts: it writes the verdict's email |
| 2 | Approve a source and licence for the airports' positions, and download its file in the browser | 20 | $0 | the owner's browser | Before the table is filled |
| 3 | Fetch the past nights' weather: about 4,370 calls through the night of 23 December and 80 a night after, one every 0.75 seconds, so 80 a minute and 4,800 an hour, under the service's 600, 5,000 and 10,000 a day; then upload one file a night | 21 | $0 for the calls; under $0.001 for about 60 to 90 uploads | the owner's terminal, on the Mac | The script prints the count of nights and calls first, and calls nothing without `--go` |
| 4 | Read data.gov.il's terms page again and approve the privacy line (W-docs-1) and the reading (W-docs-2); then set the bad-weather limits by the design's stepping rule | 22 | $0 | the owner's browser, then terminal | The count is the first time a flight is set beside weather, so the privacy line is public before it runs. Its table is read before the limits are written |
| 5 | Learn the weights, delays then cancellations | 23 | $0 | the owner's terminal, never an agent's session | The two pairs are read before they are written |
| 6 | Read the pages built from made-up verdicts | 24 | $0 | the owner's browser | Before M4 |
| 7 | Read the outcome of the fresh-eyes review of the factors and of the whole branch | 25 | $0 | the session | Before M4 |
| 8 | Rehearsal: deploy, dry run, proof, drill, then some nights that count for nothing (Question 1) | 26 | about a quarter of a cent a night | the owner's terminal | A clean run of nights before the tag |
| 9 | The start date, the tag, its push, the deploy | 27 | $0 | the owner's terminal and the session | The last stop: from here the rules cannot change |
| 10 | Every push and merge: M1 to M5, and the privacy line | 11, 13, 17, 22, 25, 27 | $0 | the session, after `gh auth status` shows `doronreiffman` | Each on its own go |

## Parallel work

- Task 1 first, alone: every later task reads its names.
- Wave 1: Task 2 on the build branch; Task 5 in a worktree. They share only `scripts/mutation_check.py`, each adding its own block.
- Then Tasks 3, 4, 6, 7, one after the other: each needs the reviewed output of the one before, and 6 and 7 rewrite `build.py` and `handler.py`.
- Wave 2: Task 8 on the build branch; Task 9 in a worktree. Then Tasks 10, 11, 12, 13 one after the other: they share `pooled.py`, `learn.py` and `trial.py`.
- The owner approves the words before Task 13. Wave 3: Task 14 then 15 on the build branch; Task 17 in a worktree. Task 16 after 15, since it reads both tasks' markup.
- Tasks 20 to 27 run in order. Task 19 runs before every merge, Task 18's rows with the merge each names.
- At most two builders at once: a slowed machine can cut off a mutation run, and the check counts a cut-off run as caught. A worktree has no `.venv/`: its builder uses the main checkout's by absolute path.
- One build branch for each merge (`q28-m1` to `q28-m5`), cut from `main`.

## Global Constraints

- **The frozen record.** No task edits `src/model/`, `src/timeline/load.py`, `counting.py`, `rates.py` or `record.py`; no code or test wraps, patches or assigns to anything in them. New code calls them and reads what they return, as `blend.py` does. `git diff --quiet record-v1 -- src/timeline/load.py src/timeline/counting.py src/timeline/rates.py src/timeline/record.py` exits 0 at every commit. A task that needs a change there stops and reports.
- **No sign.** No new file imports `timeline.record`, reads `first_seen_at` for anything but the start test of a scored flight, or weighs a flight by how recent it is.
- **No count leaks.** Until the frozen record's gate, no cancellation score, count or total from flights first listed from 16 November 2026 is printed, logged, pinged, committed, or put in an exception's message, a test, a document or an agent's report. No agent runs the learning or scoring of cancellations on a model later than the one of 15 November 2026. Before a half's decision night nothing anywhere states how its two chances compare.
- **The recipe's files (what the tag holds)**, exactly: `src/timeline/recipe.py`, `airports.py`, `weather.py`, `pooled.py`, `chances.py`, `trial.py`, `learn.py`, `blend.py` (whole), and `tests/test_forecast_free_rules.py`. Everything else stays free, the weather fetch among them. How a stored reply is read is held (`weather.hours_of`): if the service changes its form mid-test, its replies count as not arrived, and the third night says so. A free file that feeds the held ones (`build.py`, `forecast.py`, `inputs.py`) opens files and passes them on; it holds no rule that decides a stored chance, a scored flight or a verdict (`forecast.py` also holds a few that choose words).
- **Free rules held by their results.** `display.label`, `display.delayed_an_hour`, `views.page_flight` and, added here, `words.main_label` (it decides which day ahead is UPCOMING and so carries a chance) are held by what they return on the small made-up model of Task 1; so is `build.days_ahead` (Task 6), which hands the held files each day's facts.
- **Same input, same pages, byte for byte.** The input is the model folder and the inputs folder. No clock and no random number in `src/timeline/`; every time comes from the model, a stored file or its name.
- **Times.** The model's times and `src/timeline/`'s are naive UTC; `src/publisher/`'s are aware UTC. Mark, never convert blindly; a test that touches a date runs under the `israeli_machine` fixture too (`tests/test_timeline_words.py`).
- **Words.** An implementer writes no sentence a traveller, the owner or a document's reader reads: it comes from the line whose id the task names, verbatim, as approved, or the task stops and asks. A flight page names neither version. On travellers' pages every rule of `src/timeline/check.py` stands: no "forecast", no odds word but "chance".
- **Outside the repository.** No implementer calls Open-Meteo, data.gov.il, iaa.gov.il or AWS, pushes, or uses `gh`. Tests use made-up replies. The User-Agent sent to Open-Meteo is `flights-archive`, with no name, address or email.
- **LOCAL** in this plan is the git-ignored folder at the repository's root that already holds the copied archive and the models (`.gitignore`). Everything the one-time steps write goes under `LOCAL/forecast/`.
- **Coverage command**, unchanged (new files sit in packages it names): `PYTHONPATH=src .venv/bin/pytest --cov=collector --cov=model --cov=nightly --cov=timeline --cov=publisher --cov=recorder --cov-fail-under=95`.
- **The cycle.** Every implementer task: write the named tests; run them and see them fail for the missing name; implement; run them, then the whole suite, green; add the mutation entries; run the stale check, then the entries of the files touched, alone; commit exactly the files named; then a fresh Opus reviewer reads the diff. Entries go into `COLLECTOR_MUTATIONS` with a target constant for each new file, each naming its break in the same words as here.

  ```sh
  PYTHONPATH=scripts .venv/bin/python -c 'import mutation_check as m
  stale = [n for n, ((f, _), old, _) in m.MUTATIONS.items() if (m.ROOT / f).read_text().count(old) != 1]
  print(stale or "every entry found once")'
  PYTHONPATH=scripts .venv/bin/python -c 'import sys, mutation_check as m
  names = [n for n, ((f, _), _, _) in m.MUTATIONS.items() if f in sys.argv[1:]]
  sys.exit(m.main(names) if names else "no entries target " + " ".join(sys.argv[1:]))' <files the task changed>
  ```

  Expected: "every entry found once"; then every entry CAUGHT, none STALE, none ERROR. Never while anything else runs from that checkout.
- **Models.** Opus for implementation, reviews and re-reviews; Fable for Task 11 (the scoring cannot be repaired once tagged) and for Task 25's reviews; never Haiku. No task here is pure transcription, so none is marked Sonnet.
- **Documents are public:** plain words, "I" only for what the owner decided or did, no em dashes, no pointer outside the tracked tree. `.md` files are written by the main session.

## Review Focus

1. **A page read a day after it was built.** The top day has passed and the script moves the next one up. A bad-weather line must go away with its own day, and the next day must show its own or none; the "Worked out from" lines belong to the page and stay. The script needs no new code for it, so a test must hold that it still works. Test: `test_a_later_day_takes_the_top_with_its_own_weather` (Task 14).
2. **A flight whose lead number or `flight_id` changed after its chance was stored** (a partner number appears later; a number leaves the list and comes back). No row matches it: it is not scored, and nothing fails. Test: `test_a_flight_with_no_row_in_its_file_is_not_scored` (Task 11).
3. **A failure's reason that carries a count.** The `/fail` ping leaves AWS. No error raised in `pooled`, `chances`, `trial` or `forecast` may hold a cancellation figure. Test: `test_no_error_text_carries_a_cancellation_figure` (Task 13).
4. **The owner's Mac, whose zone is Asia/Jerusalem.** The run asked for, the night a past flight belongs to, a file's name and the start must be the UTC instants. Tests under `israeli_machine` in Tasks 2, 4 and 11.
5. **A weather reply that is valid JSON and wrong**: mph for km/h, an offset other than 0, three lists of different lengths. Read as it stands it would raise flags silently. It counts as not arrived. Test: `test_a_reply_in_other_units_or_with_an_offset_did_not_arrive` (Task 2).

## Files

| File | Responsibility | Task |
|---|---|---|
| `src/timeline/recipe.py` | the version's name, start, weights and limits: the two switches | 1, 22, 23, 27 |
| `src/timeline/airports.py` | each airport's latitude and longitude | 1, 20 |
| `src/timeline/weather.py` | which run a night reads; a stored reply turned into hours; the plane's due time; is it bad weather | 2 |
| `src/timeline/pooled.py` | the model's counts, steps 1 to 3, the level, the weather figure, the chance | 3, 12 |
| `src/timeline/chances.py` | every chance of a night, and the chance file written and read | 4, 12 |
| `src/timeline/learn.py` | the weights: past nights rebuilt, the ladder scored; a local command | 10, 12 |
| `src/timeline/trial.py` | scored flights, the closing, the weather's own test, the three parts, the luck, the table, the verdict file | 11, 12 |
| `src/timeline/inputs.py` (free) | the inputs folder: names, the weather file written and read | 4 |
| `src/timeline/forecast.py` (free) | puts it together for the build, and says which chance holds each slot | 6, 13, 14, 15 |
| `src/publisher/open_meteo.py` (free) | the one module that calls the weather service | 5 |
| `src/publisher/forecast_files.py` (free) | the stored files in the state bucket: what a night needs, downloads, the write-once puts, the emailed markers | 7, 13 |
| `scripts/fetch_published.py` | the last published model and its inputs, for a hand upload and the one-time steps | 8 |
| `scripts/past_weather.py`, `scripts/weather_limits.py` | the one-time fetch and upload; the count that sets the limits | 9 |
| `scripts/verdict_pages.py` | pages from made-up verdicts | 24 |
| Modified | `build.py`, `views.py`, `words.py`, `sentences.py`, `check.py`, `static/fromhere.js` (one comment), `static/style.css`; `publisher/handler.py`, `notes.py`; `publish-stack/template.yaml`; `scripts/publish.sh`, `publish_check.py`, `deploy_publish.sh`, `mutation_check.py`; their tests | 6 to 17 |

## What this plan decided

The design leaves these open, or two of its sentences needed one reading.

1. **Names.** Version and tag `forecast-v1`. Files in the state bucket: `weather/<YYYYMMDD>T1200Z.json.gz`, `chances/<YYYYMMDDTHHMMSSZ>.json.gz`, `chances/verdicts/forecast-v1-<half>.json` (so verdicts sit under the second of the design's two prefixes), and the emailed markers `state/told-forecast-v1-<half>.json`. The halves are `delays` and `cancellations`.
2. **Which stored file scores a flight.** The newest file written at or before the flight's 24-hour point decides alone. If it holds no row for the flight's lead number, or no chance from either formula, the flight is not scored; an older file is not tried. "The newest such file counts" could also mean "the newest one that gave a chance", but then a day that turned DELAYED on the last night would be scored on a chance 48 to 72 hours old, against "a day already showing DELAYED had no delay chance and is not scored for delays" (Question 3).
3. **Zero cases.** No closed flight at the airport, or none cancelled: no cancellation chance. No departure (or arrival) that flew: no delay chance. A number or an airline with no flights takes the step before it. A level whose top or bottom is zero is 1, so no level ever makes every chance zero. No row of the time-left table above the floor: the chance is not scaled, as the blend does.
4. **The 95% cap** applies to a chance, never inside "expected".
5. **Ties.** Weights: the larger A, then the larger N. Riskiest tenth: exact fractions. Total and average error: a tie is not a win; equal average errors have a line of their own (W-how-23). Band edges: the band above. Two chance files never share a second: the second put is refused and that night fails.
6. **The hour a plane is due** is the clock hour that holds its due time; the reply's entries stamped with that hour, the one before and the one after are read. Snow is the sum of the three. One known bad value is enough for yes; no needs all nine values. (By its pages, Open-Meteo's gust value is the most in the 3 hours before its stamp and its snowfall the hour before's, so the three stamps lean early by an hour or more. The rule keeps the design's words.)
7. **A past flight's weather** is read at the scheduled time shown at its 24-hour point; a flight ahead, at the time the list shows tonight.
8. **The level and the weather numbers** of a half are on "How this works" only while its new version holds the slot (W-how-10, W-how-11), and never in the summary.
9. **The sentence check on short histories keeps its 14**, as a number of its own (W-docs-12). If it followed the learned weight, the first night of a new version could stop on it, with nobody watching.
10. **The third bad weather night** is read from the three newest weather files, tonight's the newest. Every scheduled night after it fails the check too, until a good one; a second run the same day says "unchanged" and turns the check green, since the state is already written. An "unchanged" night fetches nothing and does not count.
11. **The verdict's email is sent after the state is written**, not beside the airline-name email, so a crash at any later point is mended by the next run, "unchanged" or not (Task 13's table).
12. **Who leads a "Worked out from" line** for the new version, as the words document has it: of the three parts n / (n + N), N / (n + N) times a / (a + A), and the rest, the one that is half or more, compared in whole numbers, looked at in that order; when none is, the mix form. For a chance still from the blend, today's 14 and 100. (The words document's question 1; the other answer changes one function of Task 14.)
13. **The date the rules were fixed** (W-how-19) is the Israel day before the start, since the start is the first Israel midnight after the push. No second date is kept.
14. **A count in the riskiest tenth can be a fraction** when flights tie at the cut (W-how-22's {x} and {y}). It prints whole when it is, else to one decimal, or to as many as it takes for two different counts to differ.
15. **A version withdrawn early (W-how-26), a second version, and the list of past versions** are not built: the design's rules for them stand, and a second version is new files and a new plan.

---

### Task 1: The recipe's values, and what holds the free rules (Opus)

**Files:** Create `src/timeline/recipe.py`, `src/timeline/airports.py`, `tests/test_forecast_recipe.py`, `tests/test_forecast_free_rules.py`. Modify `scripts/mutation_check.py`.

**Interfaces, produced:**
- `recipe.py`: `TAG = "forecast-v1"`; the line `START: datetime | None = None` exactly (Task 17's script reads it); `HALVES = ("delays", "cancellations")`; `class Weights(NamedTuple): airline: int; number: int` (the design's A and N); `class Limits(NamedTuple): gust_kmh: int; visibility_m: int; snow_cm: int`; `LIMITS = Limits(60, 1000, 1)`; `WEIGHTS: dict[str, Weights] = {}`; `@dataclass(frozen=True) class Recipe` with `weights: Mapping[str, Weights]`, `limits: Limits`, `start: datetime | None`, the properties `on -> bool` (a pair for both halves) and `version -> str` (`TAG` with a start, else `"rehearsal"`), and a `ValueError` for a start without both pairs; `LIVE = Recipe(WEIGHTS, LIMITS, START)`.
- `airports.py`: `POSITIONS: dict[str, tuple[float, float]] = {}`, filled in Task 20.
- `tests/test_forecast_recipe.py`: `HELD`, the nine paths of "The recipe's files", and `HELD_SHA256: dict[str, str] = {}`, filled in Task 27.

- [ ] **Step 1: Tests**, in `tests/test_forecast_recipe.py`:
  - `test_the_recipe_is_off_until_both_pairs_are_set`: `not Recipe({}, LIMITS, None).on`; one pair is not enough; two are; `version == "rehearsal"` without a start, `"forecast-v1"` with one; a start with one pair raises `ValueError`.
  - `test_a_start_is_an_israel_midnight` (with `israeli_machine`): `LIVE.start is None or words.il_time(LIVE.start).time() == time(0)`.
  - `test_the_held_files_are_the_tags`: with `LIVE.start is None`, `HELD_SHA256 == {}`; else its keys are `HELD` and each file's SHA-256 is its value. Its docstring says it stands for as long as this version is scored or shown.
  - `test_no_recipe_file_imports_the_signs_a_page_or_the_publisher`: an `ast` walk of the held files under `src/`, skipping those not written yet: apart from the standard library they import only `recipe`, `airports`, `weather`, `pooled`, `chances`, `trial`, `blend`, `counting`, `rates` and `load`; `blend.py` keeps its own imports; none imports `timeline.record`. `inputs.py` and `forecast.py`, skipped until written, are walked for `timeline.record` alone.
- [ ] **Step 2: Tests of the free rules**, in `tests/test_forecast_free_rules.py`, on one small made-up table written in the file with `counting_helpers.number`, each expected value a literal:
  - `test_display_label_on_the_made_up_model`: one flight for each of the six labels; a flight with one number cancelled and another departed is DEPARTED; one cancelled and one still listed is UPCOMING ahead of the last sighting and NO NEWS YET at it.
  - `test_delayed_an_hour_on_the_made_up_model`: `est_minus_sched_min` of 59 is not, 60 is, `None` is not.
  - `test_main_label_on_the_made_up_model`: a number still listed ahead is UPCOMING; one cancelled ahead is CANCELLED.
  - `test_page_flight_on_the_made_up_model`: the nearest day ahead decides whatever its label; with none ahead the newest day; a number sold with a lower-numbered partner takes the partner's airline.
- [ ] **Step 3: Entries**: "forecast: on with one pair" and "forecast: a start without weights accepted" (`recipe.py`); "forecast: label order changed", "forecast: an hour is 61 minutes", "forecast: the page's airline from the newest day" (`display.py`, `views.py`, caught by the free-rules file).
- [ ] **Step 4: Commit.** `q28: the recipe's values and switches, and the free rules held by their results`

### Task 2: Bad weather (Opus; wave 1)

**Files:** Create `src/timeline/weather.py`, `tests/test_forecast_weather.py`. Modify `scripts/mutation_check.py`.

**Interfaces, produced:**
- `HOME = "TLV"`, `WRITTEN = time(2, 5)`, `BOARD = time(1, 30)`, `KMH = 800`, `EARTH_KM = 6371.0`; `Hours = dict[datetime, tuple[float | None, float | None, float | None]]` (naive UTC hour to gust, visibility, snowfall).
- `night_of(moment: datetime) -> date`: the latest date whose 02:05 UTC is at or before `moment`. `run_of(night: date) -> datetime`: 12:00 UTC of the day before. Tonight's run is `run_of(board.date())`, `board` being the last sighting.
- `distance_km(a, b) -> float` (great circle, haversine); `flight_time(km: float) -> timedelta` (km at 800 km/h plus 30 minutes).
- `tripped(hours: Hours, due: datetime, limits: Limits) -> tuple[str, ...]`, a subset of `("gusts", "visibility", "snow")` in that order; `reads(hours, due, limits) -> bool | None`.
- `hours_of(text: str) -> Hours | None`: `None` unless it is a JSON object with `utc_offset_seconds` 0, the units `km/h`, `m`, `cm`, and `hourly` lists `time`, `wind_gusts_10m`, `visibility`, `snowfall` of one length, not empty, each value a number or null. It sits here, in a held file, because every stored reply is read again each night.
- `class Flag(NamedTuple): value: str; at: tuple[str, ...]`: `"yes"`, `"no"` or `"unknown"`, and the airports with bad weather, Ben Gurion first. `flag(direction: str, airport: str, sched_utc: datetime, run: Mapping[str, Hours] | None, limits: Limits, positions=POSITIONS) -> Flag`.

- [ ] **Step 1: Tests:**
  - `test_the_night_and_its_run`, plain and under `israeli_machine`: 2026-12-11 02:04:59 belongs to 10 December, 02:05:00 to 11 December; `run_of(date(2026, 12, 11)) == datetime(2026, 12, 10, 12)`; 2027-01-01 gives 2026-12-31 12:00.
  - `test_distance_and_flight_time`: `distance_km((0, 0), (0, 90)) == pytest.approx(10007.543, abs=0.001)`; `flight_time(800) == timedelta(minutes=90)`; `flight_time(0) == timedelta(minutes=30)`.
  - `test_the_three_hours`: due 10:00, 10:20 and 10:59 all read 09:00, 10:00 and 11:00; a bad 08:00 or 12:00 changes nothing.
  - `test_each_limit_at_its_edge`: gusts 60 yes, 59.9 no; visibility 999 yes, 1000 no; snow 0.4 + 0.3 + 0.3 yes, 0.21 + 0.70 + 0.09 yes, 0.4 + 0.3 + 0.2 no.
  - `test_a_null_hour`: one null among nine good calm values is `None`; a null beside a gust of 70 is `True`; snow of 1.2 beside two nulls is `True`; an hour missing from the reply is a null.
  - `test_the_other_airports_time`: with made-up positions 800 km apart, a departure at 10:00 reads the other airport at 11:30 and an arrival due 10:00 at 08:30; Ben Gurion at 10:00 for both.
  - `test_the_flag`: either bad is yes and names it; both bad name both, TLV first; one calm and one unread is unknown; one bad and one unread is yes; no run at all, or an airport with no position, is unknown; an airport of TLV itself reads the one reply.
  - `test_a_good_reply`: the shape of the reply under "Premises", 120 hours, the first hour's two nulls kept as `None`.
  - `test_a_malformed_reply_did_not_arrive`, over: `""`, `"{"`, `"[]"`, `{"error": true, "reason": "..."}`, a list cut short, a text among the numbers, no `hourly`. `test_a_reply_in_other_units_or_with_an_offset_did_not_arrive`.
- [ ] **Step 2: Implement.** Snow is `round(math.fsum(known), 6)` over the values that are known: 0.21, 0.70 and 0.09 add up to a hair under 1 without the rounding.
- [ ] **Step 3: Entries** (`weather.py`): "forecast: gusts over 60 only", "forecast: visibility of 1000 bad", "forecast: snow by the hour, not the three", "forecast: a null hour reads calm", "forecast: only the due hour read", "forecast: an arrival's flight time added", "forecast: no half hour", "forecast: one airport calm is no", "forecast: tonight's own 12:00 run", "forecast: the night from 01:30", "forecast: any units accepted", "forecast: an offset accepted".
- [ ] **Step 4: Commit.** `q28: the bad-weather rule: the hour a plane is due at each end, three hours, three limits, and unknown where the reply does not say`

### Task 3: The records, the formula, the level and the weather figure, for delays (Opus)

**Files:** Create `src/timeline/pooled.py`, `tests/test_forecast_pooled.py`. Modify `scripts/mutation_check.py`.

**Interfaces, consumed:** `blend.Records`, `blend.Airport`, `blend.delayed`, `blend.lead`, `rates.rate`, `rates.Counted`, `recipe.Weights`.
**Produced:**
- `CAP = 0.95`, `ROW = 24`, `ADDED = 10`, `LOWEST, HIGHEST = 0.5, 2.0`; `Key = blend.Key`; `class Count(NamedTuple): k: int; n: int`.
- `@dataclass(frozen=True) class Records`: `numbers: dict[str, dict[Key, Count]]` by half, `airlines: dict[str, dict[tuple[str, str], Count]]` by half (for delays keyed airline and direction; for cancellations airline and `""`), `airport: blend.Airport`, `closed_until: datetime`.
- `records(table, flights_: list[counting.Flight], blended: blend.Records, last: datetime) -> Records`. The delay count of a number is the blend's own tally (`flew`, `delayed`); an airline's is over its flights of that direction whose result is operated (C2: the list has shown one of its numbers departed or landed), closed or not; step 1 is `airport.delay[direction]`, closed flights.
- `pooled(number: Count, airline: Count, start: Count, w: Weights) -> float | None`: steps 1 to 3; `None` when `start.n == 0`.
- `raw(half: str, r: Records, key: Key, airline: str, h: int, w: Weights) -> float | None`: the chance before level and weather (Task 12 adds the cancellation half; until then it raises `ValueError` for it).
- `class Past(NamedTuple): key: Key; airline: str; day: date; y: int; flag: str`: a closed flight of the 24-hour row by its lead number, `day` its `Flight.day`; for delays only those that flew.
- `class Figures(NamedTuple): level: float; yes: float; no: float; on: bool`; `figures(half, r, past: Sequence[Past], w) -> Figures`.
- `chance(raw_: float | None, f: Figures, flag: str, weather: bool) -> float | None`.

- [ ] **Step 1: Tests:**
  - `test_the_three_steps`: `pooled(Count(2, 10), Count(3, 20), Count(100, 1000), Weights(100, 14)) == pytest.approx(0.1465277778)`; `pooled(Count(0, 0), Count(0, 0), Count(100, 1000), w) == pytest.approx(0.1)`; an airline with none and a number with some leans on the airport; `pooled(..., Count(0, 0), w) is None`; none delayed anywhere gives `0.0`.
  - `test_an_airlines_delays_are_by_direction`; `test_a_delay_record_counts_a_flight_once_it_has_flown`: one that landed an hour before the last sighting is in, one still ahead is not, one marked cancelled is not; the airport's share leaves out a flight closed less than 48 hours.
  - `test_a_flight_under_two_numbers_counts_once_for_each_and_once_for_its_airline`.
  - `test_the_level`: 48 happened over 40.0 expected is 1.2; 0 happened is 1.0; 0.0 expected is 1.0; "expected" uses tonight's records, each flight by its lead number, with no cap inside it.
  - `test_the_weather_figure`: below the floor (9 delayed among the yes flights, or 10 from 4 airlines, or from 4 days) it is `(1.0, 1.0)`, off; at the floor, yes is `(happened + 10) / (expected with the level + 10)` and no the same over its own; 120 over 40.0 is held at 2.0, 2 over 40.0 at 0.5; an unknown flag is in neither.
  - `test_the_chance`: raw 0.9 at level 1.2 is 0.95; an unknown flag takes 1; `weather=False` leaves the flag out; `raw_` of `None` stays `None`; with both numbers at 1, with and without weather are equal exactly.
- [ ] **Step 2: Implement.** Sums with `math.fsum`, flights in key order.
- [ ] **Step 3: Entries** (`pooled.py`): "forecast: weights swapped", "forecast: airline's delays both ways", "forecast: a delay record waits two days", "forecast: airport's share not closed", "forecast: a zero level", "forecast: capped inside expected", "forecast: weather on below the floor", "forecast: figure not held at 2", "forecast: figure not held at 0.5", "forecast: nothing added to each side", "forecast: weather figure without the level", "forecast: unknown takes the no number", "forecast: no cap".
- [ ] **Step 4: Commit.** `q28: the delay half's records and formula: learned weights, airlines by direction, the level, the weather figure`

### Task 4: The stored files: weather and chances (Opus)

**Files:** Create `src/timeline/inputs.py`, `src/timeline/chances.py`, `tests/test_forecast_files.py`. Modify `scripts/mutation_check.py`.

**Interfaces, produced:**
- `inputs.py`: `WEATHER, CHANCES, VERDICTS = "weather/", "chances/", "chances/verdicts/"`; `weather_key(run) -> str`, `chances_key(written) -> str`, `verdict_key(half, tag=TAG) -> str`, `parse_key(key) -> tuple[str, datetime | str]`. It raises `chances.InputError`, so that no held file imports this free one.
  - `asked(table, obs, at: datetime) -> list[str]`: Ben Gurion first, then in code order the airports of every number whose newest observation at or before `at` shows a scheduled time after `at`.
  - `weather_body(run, asked: Sequence[str], replies: Mapping[str, str], refused: str | None) -> bytes`: gzipped JSON with `mtime=0`: `format` 1, `run`, `asked`, `refused`, `replies` (each airport's reply as the text that arrived).
  - `@dataclass(frozen=True) class Weather: run: datetime; asked: tuple[str, ...]; hours: dict[str, Hours]; refused: str | None`, with `failed -> bool`: Ben Gurion's reply missing, or more than half of the other airports asked; `read_weather(body: bytes) -> Weather`.
  - `needed(keys: Iterable[str], recipe: Recipe) -> list[str]`: every weather file; the chance files written at or after the start, none without a start; this version's verdicts. A key under the two prefixes in no known form is an `InputError` naming it.
  - `class Folder(path: Path | None)`: `weathers() -> Iterator[Weather]` (oldest first, one read at a time), `weather(run) -> Weather | None`, `chance_times() -> list[datetime]`, `chance_file(written) -> chances.Stored`, `verdict(half) -> bytes | None`. `None` is an empty folder.
- `chances.py`: `class InputError(Exception)`; `@dataclass(frozen=True) class DayAhead: flight_id: str; key: Key; airline: str; airport: str; sched_utc: datetime; upcoming: bool; delayed: bool` (`airline` is the page's, by `views.page_flight`); `class Three(NamedTuple): blend: float | None; model: float | None; plain: float | None` (`plain` is the model without its weather figure); `@dataclass(frozen=True) class Day: ahead: DayAhead; cancel: dict[int, Three]; delay: Three; flag: Flag`, `cancel` keyed by the checkpoint of each stretch still ahead (`blend.STRETCHES`).
  - `work_out(days: Sequence[DayAhead], last: datetime, blended: blend.Records, pooled_: pooled.Records | None, figures: Mapping[str, Figures], hours: Callable[[datetime], Mapping[str, Hours] | None], recipe: Recipe) -> tuple[Day, ...]`. Tonight's run is `hours(run_of(last.date()))`, chosen here and nowhere else. A day not `upcoming` has no chance of either kind; a `delayed` one no delay chance; with the recipe off, `model` and `plain` are `None`.
  - `past_flights(table, obs, snaps, flights_: list[counting.Flight], hours: Callable[[datetime], Mapping[str, Hours] | None], recipe) -> dict[str, list[Past]]`, by half: the closed flights of the 24-hour row that feed the level and the weather figure (for delays those that flew), each flagged by `run_of(night_of(t))`, `t` its 24-hour moment and the scheduled time `t` + 24 h. `hours` gives one stored run's readings, or `None`.
  - `next_chance(half, blended, pooled_, figures, key: Key, airline: str, recipe) -> Three`: a page with no flight ahead, on the 70-hour row, the level applied, the flag unknown.
  - `body(days, *, version: str, written, build_id, board_time, commit, run, blended, pooled_, figures, recipe) -> bytes`: gzipped JSON, `format` 1. Once for the night: version, written, model build, board time, commit, weather run, weights, limits, the airport's counts and rows, each half's figures. For each day: `flight_id`, number, airline, scheduled time, flag, the counts used, `cancel` by checkpoint and `delay`, each `[blend, model, plain]` or null.
  - `class Stored(NamedTuple): version: str; written: datetime; rows: dict[str, dict]`; `read(body: bytes) -> Stored`.

- [ ] **Step 1: Tests:**
  - `test_the_keys` (plain and `israeli_machine`): `weather/20261210T1200Z.json.gz`, `chances/20261211T020105Z.json.gz`, `chances/verdicts/forecast-v1-delays.json`; each parses back; `chances/notes.txt` is an `InputError`.
  - `test_a_failed_night`: Ben Gurion missing with 78 of 78 others is failed; 39 of 78 others missing is not, 40 is; nothing at all is failed; an airport with no position was not asked and does not count.
  - `test_the_weather_file_reads_back`; the same input gives the same bytes; an empty night (`replies={}`) reads back; `format` 2 and a body that is no gzip are an `InputError` naming no content.
  - `test_what_a_night_needs`: without a start, weather only; with one, a chance file one second before the start is left out and one at it is in.
  - `test_a_chance_file_reads_back`: the row's figures equal `work_out`'s exactly; `format` 2 is an `InputError`; an earlier shape (no `format`) too.
  - `test_the_day_and_its_chances`: 30 hours left gives checkpoints 48, 24, 12, 6, 3; a cancelled day has none; a delayed day has no delay; the delay differs between two days of one number when their flags do.
  - `test_a_past_flights_weather_is_its_own_nights`: a flight whose 24-hour point is 02:04 UTC reads the run of two days before, 02:05 the day before's; its flag follows a change in that file and in no other.
  - `test_the_level_and_the_figure_read_closed_flights_of_the_24_hour_row_only`, on `past_flights`: an open flight, one cancelled before its 24-hour point and one with an unknown result are out.
  - `test_the_next_chance`: the 70-hour row for a cancellation, the level in, both weather numbers without effect; for a delay the direction's own.
  - `test_tonights_run_is_the_day_befores`: a board of 2026-12-11 01:30 asks `hours` for 2026-12-10 12:00 and for nothing else.
  - `test_the_airports_asked_tonight_are_those_with_a_flight_ahead`: `asked(table, obs, last)` equals the airports of the rows with `sched_utc_final > last`, with TLV first.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Entries**: "forecast: Ben Gurion's reply not needed", "forecast: half missing is failed", "forecast: rehearsal files read", "forecast: a stray key ignored", "forecast: another format read" (`inputs.py`); "forecast: a cancelled day given a chance", "forecast: a delayed day given a delay chance", "forecast: an open flight in the level", "forecast: a past flight reads tonight's run", "forecast: tonight's chances read another run", "forecast: the page's next flight with weather", "forecast: one delay chance for every day", "forecast: plain with weather" (`chances.py`).
- [ ] **Step 4: Commit.** `q28: the stored weather and chance files, written once and read back exactly`

### Task 5: The one module that calls the weather service (Opus; wave 1, worktree)

**Files:** Create `src/publisher/open_meteo.py`, `tests/test_publisher_open_meteo.py`. Modify `tests/test_publisher_handler.py` (the import guard), `scripts/mutation_check.py`.

**Interfaces, produced:** `HOST = "single-runs-api.open-meteo.com"`; `TOTAL_S, CALL_S, WORKERS = 90, 10, 8`; `url(position: tuple[float, float], run: datetime) -> str` (https, the parameters of "Premises", `hourly=wind_gusts_10m,visibility,snowfall`, `forecast_days=5`); `class Reply(NamedTuple): status: int; content_type: str; body: bytes`; `get(url: str, timeout: float) -> Reply` (no redirect followed; the body read in pieces against one deadline, so a slow drip ends too; at most 1 MB); `class Fetched(NamedTuple): replies: dict[str, str]; refused: str | None; missing: dict[str, str]`; `fetch(run, places: Sequence[tuple[str, tuple[float, float]]], get=get, clock=time.monotonic, workers=WORKERS) -> Fetched`.
- A refusal is any status from 400 to 499, or a reply that is not JSON by its content type where the status is 200: no further call starts that night, nothing is retried, and what had arrived is kept. A timeout, a broken connection, a redirect (300 to 399) or a status of 500 or more loses that airport alone. At 90 seconds nothing more starts or is waited for.

- [ ] **Step 1: Tests**, with a made-up `get`:
  - `test_the_address`: the exact string for one position and `datetime(2026, 12, 10, 12)`; Ben Gurion is called first.
  - `test_a_refusal_stops_the_calls`, over 400, 401, 403, 429 and an HTML page with status 200: `refused` names the status; with `workers=1` the third airport is never called; the first one's reply is kept.
  - `test_a_timeout_a_broken_connection_and_a_500_lose_one_airport`; `test_an_empty_body_is_kept_as_it_came` (`weather.hours_of` reads it as not arrived).
  - `test_the_90_seconds`: with a made-up clock, no call starts at or after 90 s; a call begun at 85 s gets a timeout of 5; the function returns while a call still hangs.
  - `test_get_refuses_another_host_and_a_redirect`, `test_a_slow_drip_ends_at_its_deadline` and `test_the_user_agent_names_nobody`, against a local server on 127.0.0.1 (the host given to a private helper).
- [ ] **Step 2: The guard.** In `tests/test_publisher_handler.py`: `HTTP_MODULE = PUBLISHER / "open_meteo.py"`. For that file alone `urllib` and `http` leave the banned list; `collector`, `timeline.record` and `requests` stay. New `test_only_the_weather_module_may_call_out`: the same source text `import urllib.request` is refused as `handler.py` and allowed as `open_meteo.py`; `open_meteo.py`'s only host text is `HOST`; no file names data.gov.il or iaa.gov.il, as today.
- [ ] **Step 3: Implement**, with `urllib.request` and a `ThreadPoolExecutor` shut down without waiting.
- [ ] **Step 4: Entries** (`open_meteo.py`): "forecast: calls go on after a refusal", "forecast: a refusal asked again", "forecast: a 404 is not a refusal", "forecast: no total limit", "forecast: redirects followed", "forecast: Ben Gurion not first", "forecast: one lost airport ends the fetch".
- [ ] **Step 5: Commit.** `q28: the weather service's one module: eight calls at once, 10 s each, 90 s in all, stopped by the first refusal; the import guard names it`

### Task 6: One calculation a night, in the build (Opus)

**Files:** Create `src/timeline/forecast.py`, `tests/test_forecast_build.py`. Modify `src/timeline/build.py`, `src/timeline/views.py` (`flight_page`, `_chances`), `tests/test_timeline_views.py`, `tests/test_timeline_build.py`, `tests/test_timeline_sentences.py`, `tests/test_sentences_reference.py`, `tests/test_forecast_free_rules.py`, `tests/publisher_helpers.py` (`fake_build` and `quiet_build` take the third argument), `tests/conftest.py`, `scripts/mutation_check.py`.

**Interfaces, produced:**
- `forecast.py`: `@dataclass(frozen=True) class Result: days: dict[str, chances.Day]` by `flight_id`; `figures: dict[str, Figures]`; `run: datetime | None`; `no_position: tuple[str, ...]`; and what `chances.body` needs, reached by `Result.body(written, build_id, commit) -> bytes`; `verdicts`, `taken` and `tables`, empty until Task 13. `work_out(table, obs, snaps, flights_, blended, ahead: Sequence[chances.DayAhead], folder: inputs.Folder, recipe: Recipe) -> Result`; the build makes `ahead` by `build.days_ahead(by_page, page_flights, last) -> list[chances.DayAhead]`, from each page's days ahead, with `views.page_flight`'s airline and `words.main_label`. The past flights and their flags come from `chances.past_flights`, given a function that reads one weather file at a time and keeps none; this file adds no rule of its own.
- `forecast.slot(result, half) -> str`: `"blend"` here; Task 13 adds `"model"` and `"plain"`.
- `class PageChances(NamedTuple): days: Mapping[str, chances.Day]; next: Mapping[str, chances.Three] | None; slots: Mapping[str, str]`; `views.flight_page(..., by_id, shown: PageChances)` prints what it is given and calls `blend.cancel_chance` and `delay_chance` no more. `next` is for the page with no flight ahead, by half, from `chances.next_chance`.
- `build.render(table, obs, snaps, *, inputs: Folder = Folder(None), recipe: Recipe = LIVE, check_sentences=True) -> Site`; `build.build(model_dir, out_dir, inputs_dir: Path | None = None, *, recipe=LIVE, check_sentences=True) -> Built`; `Site` and `Built` gain `forecast: Result`. With the recipe on and no inputs folder, `build` raises `ValueError` naming `--inputs`. `main(argv=None, *, recipe: Recipe = LIVE)` gains `--inputs DIR`. The marker file gains a second line, `inputs: none` or `inputs: <n> files`.

- [ ] **Step 1: Tests:**
  - `test_with_the_recipe_off_every_page_is_as_before`: with no weights, the site of the small model equals, byte for byte, a site whose chances the test works out with `blend.cancel_chance` and `blend.delay_chance` by hand; the existing page tests pass with only their helper changed.
  - `test_with_weights_and_no_start_every_page_is_as_before`: made-up weights and an inputs folder, no start: the same bytes again.
  - `test_the_days_ahead_on_the_made_up_model`, in `tests/test_forecast_free_rules.py`: the exact list of `DayAhead` (upcoming, delayed, airline, airport, time) as literals.
  - **The switch in the tests.** `OFF = Recipe({}, LIMITS, None)` in `tests/publisher_helpers.py`. Every existing test that builds, renders or runs a night passes `recipe=OFF` (`make_site`, `quiet_build`, `BUILD_UNCHECKED`, `build.main`, and from Task 7 `World.night` and, in Task 8, the `run` call at `tests/test_publish_check.py:51`, both with a `fetch` that raises): defaults are bound at import, so a later patch of `recipe.LIVE` would not reach them, and once Task 23 fills the weights these tests would ask for inputs and call the weather service. An autouse fixture in `tests/conftest.py` refuses any socket connection but to 127.0.0.1.
  - `test_the_page_and_the_file_come_from_one_result`: with made-up weights, change one number in `Result.days`; the page's figure and the file's row both follow it.
  - `test_a_missing_weather_file_gives_unknown`; `test_an_airport_with_no_position_is_named_once`.
  - `test_the_build_needs_its_inputs_once_the_recipe_is_on`; `test_the_marker_says_which_inputs`.
  - `test_the_same_model_and_inputs_give_the_same_bytes`, in two processes with different `PYTHONHASHSEED`, as `tests/test_timeline_build.py:832`.
- [ ] **Step 2: Implement.** The model's records are worked out only with the recipe on.
- [ ] **Step 3: Entries**: "forecast: the page works its own chance out", "forecast: built without its inputs", "forecast: a delayed day handed on as on time" (`forecast.py`, `views.py`, `build.py`).
- [ ] **Step 4 (main session):** build the kept copy of model build `20261210T074913Z-6beddde9` at a1dfaa8 and at this commit, both into scratch folders: `diff -rq` names the marker file and nothing else.
- [ ] **Step 5: Commit.** `q28: a night's chances worked out once in the build, for the pages and the stored file alike; pages unchanged`

### Task 7: The night (Opus)

**Files:** Create `src/publisher/forecast_files.py`, `tests/test_publisher_forecast.py`. Modify `src/publisher/handler.py`, `src/publisher/notes.py` (`dry_run_body`), `publish-stack/template.yaml`, `tests/test_publisher_handler.py`, `tests/test_publisher_notes.py`, `tests/test_publish_stack.py`, `scripts/mutation_check.py`.

**Interfaces, produced:**
- `forecast_files.py`: `class Item(NamedTuple): key: str; size: int; sha256: str`; `fetch_inputs(state: Bucket, dest: Path, recipe: Recipe) -> list[Item]` (lists the two prefixes, downloads `inputs.needed`, 8 at once, to paths that mirror the keys); `weather_step(state, model_dir, positions, fetch, publish: bool) -> dict`, the summary's weather part: `run`, `source` (`"fetched"`, `"stored"`, `"not stored"`), `asked`, `arrived`, `refused`, `no_position`; `failed_in_a_row(folder: Folder, run: datetime) -> int`, over the newest weather files back from tonight's, 0 when tonight's is not there; `class WeatherFailed(Exception)`.
- `handler.run(..., extensions=..., fetch=open_meteo.fetch, recipe: Recipe = recipe.LIVE)`; `build` is now called as `build(model_dir, out_dir, inputs_dir)`, with `inputs_dir` `None` while the recipe is off. The summary's `seconds` gains `weather` and `inputs`, and the summary one key, `forecast`: `None` with the recipe off, else `{"weather": {...}, "weather_failed_in_a_row": n, "chances": key, "delays": "not decided", "cancellations": "not decided", "verdict_email": "none"}`. On an "unchanged" night with the recipe on, `weather`, `weather_failed_in_a_row` and `chances` are `None` and the rest as stored.
- `notes.dry_run_body(..., inputs: Sequence[Item] | None = None)` writes `inputs` as `{"key", "size", "sha256"}`, an empty list included, and leaves the field out for `None` (the recipe off); `FORMAT` stays 1.
- The template: one statement, `KeepTheForecast`, `s3:GetObject` and `s3:PutObject` on `${StateBucket.Arn}/weather/*` and `${StateBucket.Arn}/chances/*`. Nothing deletes.

**The night's order, with the recipe on:** read the pointer and the state; "unchanged" as today; the three tables; the weather step (tonight's run by the newest board; if its file is stored, no call; else fetch and `put_new` what arrived, even nothing); download the inputs; build; the age check; the emails' words; the wording check, the plan and the guard; [a dry run stops here: it has fetched no weather and stored nothing but its own list, which names its inputs]; the chance file, `put_new`; the upload and all that follows it today; the state; last, `WeatherFailed` when `failed_in_a_row` is 3 or more. `run()` logs the summary line first, then the error, so the log keeps the night's figures; healthchecks.io gets `/fail` with the reason.

- [ ] **Step 1: Tests**, in `tests/test_publisher_forecast.py` with a made-up `fetch` and `recipe`:
  - `test_with_the_recipe_off_a_night_is_todays`: the state bucket's calls equal today's list exactly, `fetch` is never called, `summary["forecast"] is None`.
  - `test_the_order_of_a_night`: over both buckets, the weather file, then the chance file, then the first page; the state last.
  - `test_a_chance_file_that_cannot_be_written_stops_the_night`: a `fail` on its put; no page uploaded, no state; the same for a weather file that cannot be read, and for one of format 2.
  - `test_a_stored_run_is_not_fetched_again`, for a second run the same day (the first one's upload failed): `fetch` called once over the two; two chance files, two names.
  - `test_nothing_arrived_is_stored_and_the_night_goes_on`: `source` `"fetched"`, `arrived` 0, every flag unknown, the site published.
  - `test_a_dry_run_fetches_nothing_and_stores_only_its_list`: with the run stored, its item is in `inputs`; without it, `source` is `"not stored"`.
  - `test_the_third_failed_weather_night_fails_after_publishing`: two failed files stored, tonight's failed too: every page is up, the state names this build, then `WeatherFailed`; the `/fail` reason names the three runs. A fourth fails too; a good one passes. An unchanged night after two failed ones passes.
  - `test_an_unchanged_night_writes_no_chance_file`; `test_a_warm_start_leaves_no_old_input` (a leftover file in the work folder is gone).
  - In `tests/test_publish_stack.py`: `PERMISSIONS` gains the statement; `len(state) == 5`; the no-delete test covers it.
- [ ] **Step 2: Implement.** The step that names the airports loads the three tables with the work folder as the current folder, as the build does (`handler.py:308-317`).
- [ ] **Step 3: Entries**: "forecast: chance file after the upload", "forecast: a stored run fetched again", "forecast: an empty weather night not stored", "forecast: a dry run fetches", "forecast: a dry run writes a chance file", "forecast: the third bad night fails before the state", "forecast: a second bad night fails", "forecast: a fourth bad night passes", "forecast: inputs left out of the dry run's list" (`handler.py`, `forecast_files.py`, `notes.py`); "publish stack: the forecast's prefixes put only", "publish stack: the whole state bucket opened" (`template.yaml`).
- [ ] **Step 4: Commit.** `q28: the night fetches one weather run, reads its inputs and stores every chance before the first page; three nights without weather fail the check after publishing`

### Task 8: The proof and the hand upload take the second folder (Opus; wave 2)

**Files:** Create `scripts/fetch_published.py`, `tests/test_fetch_published.py`. Modify `scripts/publish_check.py`, `scripts/publish.sh`, `tests/test_publish_check.py`, `tests/test_publish.py`, `scripts/mutation_check.py`.

**Interfaces, produced:** `publish_check.fetch_listed(states: Bucket, items: Sequence[dict], dest: Path) -> None`, which refuses (`Refused`) an item that is gone or whose size or SHA-256 differs; `compare` calls `build(work / "model", work / "mac", work / "inputs")` when the dry run's file has the field `inputs`, an empty list included, else `None`. `fetch_published.py --state-bucket B --model-bucket B --out DIR` writes `DIR/model/` (the build `state/published.json` names, by its own manifest, checked as `publisher.source.fetch_tables` checks) and `DIR/inputs/` (`forecast_files.fetch_inputs`); `DIR` new or empty; exit 0, or 2 with a refusal. It writes nothing to AWS.

- [ ] **Step 1: Tests:** `test_the_proof_builds_from_the_listed_inputs` (one byte changed in a stored weather file gives exit 2, naming the key; a chance file written after the dry run changes nothing); `test_a_dry_run_without_inputs_compares_as_before`; for `fetch_published`: the two folders and their files, a model the 30-day clean-up removed is refused, a folder in use is refused before any bucket is opened; for `publish.sh`: a marker without a line starting `inputs: ` is refused with `nothing uploaded` (a folder built before this change would put the old pages back), a marker with it uploads.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Entries**: "publish check: inputs not fetched", "publish check: an input's hash not checked", "publish: a folder from before the inputs", "fetch published: the newest model, not the published one".
- [ ] **Step 4: Commit.** `q28: the proof script and the hand upload take the model and its inputs; a script fetches what was last published`

### Task 9: The one-time tools: past weather, and the count that sets the limits (Opus; wave 2, worktree)

**Files:** Create `scripts/past_weather.py`, `scripts/weather_limits.py`, `tests/test_past_weather.py`, `tests/test_weather_limits.py`. Modify `scripts/mutation_check.py`.

**Interfaces, produced:**
- `past_weather.py fetch --model DIR --out LOCAL/forecast/inputs [--since YYYY-MM-DD] [--go]`: for each night from 28 October 2026 (or `--since`) to the model's last board, `inputs.asked(table, obs, that night at 01:30 UTC)` and `run_of(night)`. Without `--go` it prints the nights, the calls and the time at one call each 0.75 s, and calls nothing. With it: one call at a time through `open_meteo.get`, starts at least `PACE_S = 0.75` apart, at most `DAY_CALLS = 9000` in one run; a night already on disk is skipped; a night is written, whole, in `inputs.weather_body`'s form, only when it has not failed (`Weather.failed`), so running it again asks for the missing nights alone; a refusal ends the run at once, naming the night, the status and the service's own reason.
- `past_weather.py upload --from LOCAL/forecast/inputs --state-bucket B [--go]`: `put_new` for each weather file the bucket does not have, as profile flights-sam after `nightly_check.open_bucket`'s identity check; without `--go` it prints how many would go up and how many are there, and writes nothing; with it, how many went up.
- `weather_limits.py --model DIR --inputs DIR`: prints the count and the steps, writes nothing.
  - Counted: every flight (C1) with a 24-hour moment while listed and not cancelled (`counting.passings`), read by its own night's run; for each airport, its flights whose own reading is known, and those it flags. No result is read. Ben Gurion is one of the airports.
  - The rule: among airports with 20 such flights or more and a share above 1 in 5 (`5 * flagged > flights`), take the highest share (then more flights, then the code). The limit that trips most of its flagged flights (`weather.tripped`; ties: gusts, visibility, snow) moves one step for all: gusts +10, visibility -200, snow +1. Count again. When that limit has already moved three times, stop and say so. It ends with the three limits, or with the airports still above.

- [ ] **Step 1: Tests:** the plan's count without `--go` and no call made; the pace with a made-up clock (no two starts closer than 0.75 s; the 9,001st call is not made); a refusal at the third call writes no file for that night and ends; a second run asks only for what is missing; an upload never replaces a file, and without `--go` writes nothing; `--since` skips the nights before it; a refusal prints the night, the status and the reason; for the limits: no airport above gives `Limits(60, 1000, 1)`; 4 of 20 is not above and 5 of 20 is; 19 flights are not counted; two airports above, the higher goes first; a tie of limits takes gusts; a fourth step of one limit stops; `test_no_result_is_read`: the output is the same when every flight's outcome in the made-up table is swapped.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Entries**: "past weather: no pace", "past weather: calls without the go", "past weather: goes on after a refusal", "past weather: a failed night written", "past weather: uploads without the go", "limits: 1 in 5 itself is above", "limits: every airport steps at once", "limits: a fourth step", "limits: airports under 20 flights counted".
- [ ] **Step 4: Commit.** `q28: the one-time tools: the past nights' weather, paced and resumable, and the count that sets the limits with no result beside it`

### Task 10: Learning the weights, for delays (Opus)

**Files:** Create `src/timeline/learn.py`, `tests/test_forecast_learn.py`. Modify `scripts/mutation_check.py`.

**Interfaces, produced:** `LADDER = (5, 10, 20, 50, 100, 200, 500)`; `flown_at(table, obs, flights_) -> dict[tuple, datetime]`: the first list that showed one of a flight's numbers DEPARTED or LANDED, or 48 hours after its time when none did; `stood(half: str, night: date, table, obs, snaps, flights_: list[counting.Flight], ended: Mapping[tuple, datetime]) -> tuple[pooled.Records, blend.Records]` (`ended` from `flown_at`): the records as the list had shown them by 01:30 UTC of that night; `class Learned(NamedTuple): weights: Weights; score: float; blend_score: float; flights: int; nights: int; scores: dict[Weights, float]`, with `at_an_end` and `ahead`; `learn(half, table, obs, snaps) -> Learned`; `python -m timeline.learn --model DIR --half delays|cancellations --out DIR` (required).
- Each past flight of the 24-hour row takes the records of `night_of(t)`: for delays a number's and an airline's flights with `flown_at` at or before 01:30, the airport's share closed 48 hours by then. Its chance is `pooled.raw` with no level and no weather. The blend's own formula is scored on the same flights from the same nights. A flight with no chance from any of them is left out of all.
- For delays it prints the pair, both scores, the flights and nights, whether 5 or 500 won and whether the pair is ahead of the blend. It writes the whole ladder to `<out>/<model folder>/<half>.json`. (Cancellations: Task 12.)

- [ ] **Step 1: Tests**, on small made-up models:
  - `test_a_night_knows_only_what_the_list_had_shown`: a flight that landed at 01:29 is in that night's record, one at 01:31 is not; a later result changes no earlier night.
  - `test_a_flight_reads_the_night_that_scoring_would`: a 24-hour point at 02:04 reads the night before, at 02:05 that morning's.
  - `test_the_ladder_picks_the_lowest_score`: a made-up record where two airlines differ and numbers do not gives a small A and N of 500; the score equals a hand sum over four flights.
  - `test_a_tie_takes_the_larger_airline_weight_then_the_larger_number_weight`: a record in which every pair scores the same gives `Weights(500, 500)`.
  - `test_an_end_of_the_ladder_and_a_pair_behind_the_blend_are_said`; `test_no_flight_to_score_is_an_error_that_says_so`.
- [ ] **Step 2: Implement.** Each flight's own facts (when it ended, its result, its delay) are worked out once; `stood` makes one night's records from them.
- [ ] **Step 3: Entries**: "learn: the end's records", "learn: the day's own night", "learn: highest score wins", "learn: a tie to the smaller", "learn: level in the score", "learn: the blend scored on other flights".
- [ ] **Step 4: Commit.** `q28: the weights are learned from nights rebuilt as the list stood, each pair and the blend on the same flights`

### Task 11: The trial (Fable)

**Files:** Create `src/timeline/trial.py`, `tests/test_forecast_trial.py`. Modify `scripts/mutation_check.py`.

**Interfaces, produced:**
- `NEED = {"delays": (42, 1000), "cancellations": (60, 200)}` (days, and flights delayed or cancelled); `EDGES = (0.01, 0.02, 0.05, 0.10, 0.20, 0.50)`; `SHARE_FLOOR = 10`.
- `class Scored(NamedTuple): key: tuple; airline: str; day: date; at: datetime; y: int; blend: float; model: float; plain: float` (`at` is the time shown at the 24-hour point; `day` is `Flight.day`, as the frozen record groups).
- `scored(half, table, obs, snaps, flights_, folder, start) -> list[Scored]`, in `(at, key)` order; `folder` is anything with `chance_times()` and `chance_file()`, so this held file imports no free one. A flight is in when `Flight.first_seen >= start`, it is a cell of the 24-hour row, and the newest chance file written at or before `t` holds a row for its lead number's `flight_id` with a chance from the blend and from the model at checkpoint 24 (delays: the row's delay, and the flight flew). Files are read one at a time, in time order, and only the matched figures are kept. A file of another version is passed over as if it were not there.
- `closes_at(half, scored_, waiting: Sequence[datetime], start) -> datetime | None`: the first `at` that is at least the days after the start and by which the count is reached; `None` until then, and while a flight first listed at or after the start, not yet closed, has such a time at or before it (`waiting`, from `counting.passings`, as the frozen record's own guard reads it).
- `waiting(table, obs, snaps, flights_, start) -> list[datetime]`: that time for each flight first listed at or after the start and not yet closed. `closes_at` takes its list from here and nowhere else.
- `@dataclass(frozen=True) class Verdict`: `version`, `half`, `start`, `close`, `board_time`, `flights`, `happened`, `weather: tuple[float, float]` (average error with, without), `weather_kept: bool`, `total: str` (`"fits"`, `"nearer"`, `"neither"`), `gaps: tuple[float, float]` (happened minus expected, model and blend), `se: float | None`, `errors: tuple[float, float]`, `error_lower: bool`, `tenth: tuple[Fraction, Fraction]`, `tenth_holds: bool`, `passed: bool`, `tenth_size: int`, `lead: tuple[float, float | None, float | None]`, `ahead: str` (`"model"`, `"blend"` or `"level"`), `luck: bool`.
- `take(half, scored_, close, start, board_time) -> Verdict`; `body(v) -> bytes` (JSON, keys sorted, floats cut to 12 significant digits, fractions as text); `read_verdict(body: bytes) -> Verdict`. The build always works from `read_verdict(body(v))`, so the night that takes a verdict and every later one print the same page.
- `@dataclass(frozen=True) class Table: rows: tuple[tuple[int, int, int, int], ...]` (for each of the seven bands: the blend's flights and happened, the model's), `flights: int`; `table(scored_, weather_kept: bool) -> Table`. "The model" is `model` or `plain` by the verdict.

- [ ] **Step 1: Tests:**
  - Which flights: first listed a second before the start is out, at it is in; a chance file written exactly at the 24-hour point counts, a second later does not; of two files the same day the later one decides; a file with a null chance decides too and the older is not tried (decision 2); `test_a_flight_with_no_row_in_its_file_is_not_scored`; a file marked `rehearsal` or another version is passed over; one of this version in another format is an `InputError`; no file at all gives an empty list, no verdict and no table.
  - The closing: 41 days with enough is not yet, 42 is; 999 is not, 1,000 is; every flight at the closing minute is read and none after; one flight not yet closed at or before the closing holds it back, one after does not.
  - `test_the_waiting_list_is_every_open_flight_since_the_start`: a flight first listed at the start and not closed is in, with the time shown at its 24-hour point; one from a second before is not, a closed one is not.
  - Part 1: a gap of exactly 2 standard errors fits; beyond it but nearer than the blend's is `"nearer"`; equal distance is `"neither"`; the larger of the two groupings is used (one case where each is larger); one group only gives no standard error and can pass only as nearer.
  - Part 2: equal fails. Part 3: 21 flights make a tenth of 3; four flights tied for two places count half each, as `Fraction(1, 2)`; equal counts pass.
  - The weather first: lower with it keeps it; equal drops it, as for a figure that was 1 all along; the three parts are then those of the kept one.
  - Luck: a range that touches zero is luck; equal errors are `"level"` and fail part 2.
  - The table: 0.0099 in the first band, 0.01 in the second, 0.5 in the last; happened of 9 and 10 on each side of `SHARE_FLOOR`.
  - `test_the_verdict_reads_back_and_prints_the_same`; `test_the_bytes_do_not_hang_on_the_order_of_the_flights`.
  - Under `israeli_machine`: the start and the closing are UTC instants.
- [ ] **Step 2: Implement.** The standard error is `rates._se_of_mean`, called unchanged, times the number of flights.
- [ ] **Step 3: Entries** (`trial.py`), one for each rule above: "trial: an older file tried", "trial: a file at the point left out", "trial: flights from before the start", "trial: a flight after the close read", "trial: closes while a flight waits", "trial: the waiting list misses a flight", "trial: one short of the count", "trial: days not needed", "trial: the smaller error used", "trial: grouped by airline only", "trial: equal distance is nearer", "trial: equal error passes", "trial: ties at the cut taken whole", "trial: a tenth rounded down", "trial: fewer in the tenth passes", "trial: weather kept on a tie", "trial: the parts read with the dropped weather", "trial: luck at one error", "trial: an edge to the band below", "trial: another version's file read", "trial: verdict floats uncut".
- [ ] **Step 4: Commit.** `q28: the trial: flights scored from the stored files alone, the closing, the weather's own test, the three parts, the luck and the table`
- [ ] **Step 5 (main session): merge M1**, after Task 19, on the owner's go.

### Task 12: The cancellation half (Opus)

**Files:** Modify `src/timeline/pooled.py`, `chances.py`, `learn.py`, their tests, `tests/test_forecast_trial.py`, `scripts/mutation_check.py`.

**Interfaces:** `pooled.records` fills `cancellations`: a number's and an airline's flights that are closed with a known result, both directions, the cancelled ones as `k`. `pooled.raw("cancellations", r, key, airline, h, w)`: steps 1 to 3 from `airport.total`, times `blend.scaling(airport, h)`, a `None` factor leaving it unscaled; `None` when the total has no flight or no cancelled one. Learning: records closed 48 hours by 01:30 of the night, the time-left rows as they stood then (`counting.flights(table, that moment)` and `counting.cells`), checkpoint 24; the blend's from the flights whose ending the list had shown by then, a cancelled one from the latest first CANCELED listing among its cancelled numbers: `ended` is then `flown_at` with each cancelled flight's time replaced by that one.
- **What the cancellation learning says.** It prints the pair, whether 5 or 500 won, whether it is ahead of the blend (yes or no), and the path of its file. It prints no score, no count of flights and no count of nights. Any error it raises names no figure. The file, with the whole ladder, stays under `LOCAL/forecast/learn/`. The owner tells the session the pair and the two yes-or-no answers; only the pair goes into the code, and the commit message says nothing more.

- [ ] **Step 1: Tests:**
  - `test_a_cancelled_flight_waits_its_48_hours`: one marked cancelled yesterday is in the blend's count and not in the model's; at 48 hours it is in both; one with an unknown result is in neither.
  - `test_the_time_left_curve_is_the_blends`: with weights 100 and 14 and records made equal, `raw` equals `blend.cancel_chance` for each of the six checkpoints and with no row above the floor.
  - `test_no_cancelled_flight_at_the_airport_gives_no_chance`; an airline with none cancelled and a number with none still give a chance above zero.
  - `test_the_expected_number_has_the_curve_in`: the level divides by the sum with the 24-hour factor applied; none cancelled in the row gives a level of 1.
  - In the trial: the same three parts on cancelled flights; a flight cancelled after its scheduled time counts as cancelled; a flight that flew counts 0.
  - `test_the_cancellation_learning_prints_no_score_and_no_count`: every number in the output is one of the pair's two or part of the path; an empty record's error names none.
  - `test_as_it_stood_on_a_cut_model`: on the small archive of `tests/test_record_cut.py`, a night's rebuilt records equal those of a model built from the archive cut at 01:30, but for the cases the frozen record already states.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Entries**: "forecast: a cancellation counted early", "forecast: an unknown result counted", "forecast: the curve left out", "forecast: the curve at 70 hours for the level", "forecast: a chance with none cancelled", "learn: the cancellation score printed", "learn: curve from the end's rows".
- [ ] **Step 4: Commit.** `q28: the cancellation half: closed flights only, the blend's time-left curve, the same trial; its learning prints the pair alone`

### Task 13: Decision night (Opus; after the owner's yes to the words)

**Files:** Modify `src/timeline/forecast.py`, `build.py`, `src/publisher/handler.py`, `forecast_files.py`, `notes.py`, `publish-stack/template.yaml` (a description), their tests, `scripts/mutation_check.py`. Words: W-email-1 to W-email-4.

**Interfaces, produced:**
- `Result.verdicts: dict[str, Verdict]` (the stored one if there is one, else tonight's), `Result.taken: tuple[str, ...]` (halves whose verdict is new tonight), `Result.tables: dict[str, Table]` for decided halves alone. `forecast.slot(result, half)`: `"blend"` while undecided or failed; after a pass `"model"`, or `"plain"` when the weather was dropped. `forecast.fetch_over(verdicts) -> bool`: both halves decided with `weather_kept` false; the weather step then makes no call and says `source: "ended"`, and `failed_in_a_row` is 0. With no start nothing is scored and no verdict key is read. With one, the night reads this version's two verdict keys right after the state, before "unchanged" returns and before the weather step.
- `notes.verdict_email(v: Verdict, other: Verdict | None, key: str, build_id: str, commit: str) -> tuple[str, str]`, words W-email-1 to W-email-4, no count and no score in either half's; `forecast_files.told_key(half) -> str`; `untold(state, recipe) -> list[Verdict]`: this version's stored verdicts with no marker.
- The summary's `delays` and `cancellations` are `"not decided"`, `"passed"` or `"failed"`; `verdict_email` is `"none"`, `"sent: delays"` or `"failed: <error type>"`.

**The order around a verdict**, and what each stop leaves:

| The run stops after | What is stored | The next run |
|---|---|---|
| the build | the weather file | works the verdict out again |
| the chance file | that file | a second chance file; the verdict worked out again |
| the verdict, before the upload | both | follows the stored verdict, publishes, emails |
| the upload, before the state | both, and tonight's site | publishes again, emails |
| the state, before the email is accepted | all but the marker | emails, also on a run that says "unchanged" |
| the email, before its marker | all but the marker | sends that email once more |
| the marker | everything | nothing |

- [ ] **Step 1: Tests:**
  - `test_each_stop_around_a_verdict`, one case for each row, a `fail` planted at that call and a second night run after it: exactly one verdict is ever stored; its bytes never change; at least one email goes out, two only in the sixth row.
  - `test_an_unchanged_run_sends_a_waiting_verdicts_email`: state and build the same, a verdict with no marker: one email, one marker, no upload; `action` stays `"unchanged"`.
  - `test_a_failed_send_does_not_fail_the_night`; `test_a_fault_in_the_emails_words_stops_the_night_before_the_upload`; one exact-text test for each W-email form (a pass, a pass by the nearer total, a fail; the other half undecided, passed, failed; luck, level, neither), and `test_the_verdict_email_holds_no_count_and_no_score`; the comments at `handler.py:1-23`, `notes.py:12` and `template.yaml:28` and `:61` say there are two kinds of email.
  - `test_a_dry_run_on_decision_night_shows_the_verdict_and_stores_nothing`; `test_a_second_run_the_same_day_keeps_the_stored_verdict`, with a chance file or a model that would now give another.
  - `test_the_site_follows_the_verdict_that_night`: a pass shows the model's chance; a pass without weather shows `plain`; a fail the blend's; the other half never moves.
  - `test_both_halves_go_on_being_stored_after_a_verdict`; `test_the_fetch_ends_when_both_halves_dropped_the_weather` and not when one did.
  - `test_nothing_is_said_before_decision_night`: no log line, ping, summary or page of an undecided half holds a count of its scored flights, a score or a level, at 999 delays and at 199 cancellations; the cancellation half says only "not decided", "passed" or "failed" ever.
  - `test_no_error_text_carries_a_cancellation_figure`: made-up models with figures such as 217 and 61.5; every error `pooled`, `chances`, `trial`, `forecast` and `inputs` can raise is raised, and none holds one.
- [ ] **Step 2: Implement.** The email is composed before the wording check, sent after the state.
- [ ] **Step 3: Entries**: "forecast: verdict after the upload", "forecast: verdict taken again", "forecast: email before the upload", "forecast: marker without an accepted email", "forecast: an unchanged run keeps quiet", "forecast: a failed send fails the night", "forecast: a dry run stores the verdict", "forecast: a fail shows the model", "forecast: a dropped weather still shown", "forecast: the fetch ends with one half", "forecast: a count in the summary".
- [ ] **Step 4: Commit.** `q28: decision night: the verdict stored before the upload, the site follows it, one email after, and every stop between them mended by the next run`
- [ ] **Step 5 (main session): merge M2**, after Task 19, on the owner's go.

### Task 14: The flight page (Opus; wave 3)

**Files:** Modify `src/timeline/forecast.py`, `views.py` (`layout`, `_chances`, `_support`, `flight_page`; the comments at `:305-312`, `:369-371`), `words.py` (and `:488`, `:530-532`), `static/fromhere.js` (the comment at `:115` alone), `static/style.css`, `tests/test_timeline_views.py`, `test_timeline_words.py`, `test_timeline_fromhere.py`, `test_timeline_style.py`, `scripts/mutation_check.py`. Words: W-page-1 to W-page-23.

**The facts the words are given** (`PageChances` gains them; a word function takes no other figure):
- `@dataclass(frozen=True) class Basis: half: str; new: bool; leads: str; number: words.History; airline: words.History; spoken: str | None; second: str; direction: str; since: date; upto: datetime | None; ahead: bool; listed_since: bool`. `leads` is `"number"`, `"airline"`, `"airport"` or `"mix"`, by `forecast.leads(n: int, a: int, w: Weights) -> str` (decision 12). `second` is `"airline"` when the airline has A counted flights or more, else `"airport"`: whom the line names after the flight's own history. `listed_since` is read, for a new chance, from the last cancelled flight that this line counts, not from the last one known. With `new`, the counts are the model's own: closed flights, their cancelled ones and their bad week, with `upto` the moment 48 hours before the last sighting, naive UTC, printed by `words.counted_to`; or flights that flew, the airline's in the page's direction, with `upto` `None`. Without `new`, today's `words.worked_out` for the cancellation; for the delay, the blend's counts of flights that flew, the airline's in both directions, led by 14 and 100 (W-page-16), and never `"mix"`.
- `class WeatherNote(NamedTuple): city: str | None; arrival: bool; home: bool; raised: tuple[str, ...]`: the other airport's city when it is bad there, whether Ben Gurion is, and which of the chances that day shows it raised. It exists only when the flag is yes and, for a half in `raised`, the slot is `"model"`, the figure is on, and the yes number is above 1 and above the no number.
- `credit: bool`: a chance the page shows used a flag of yes or no (slot `"model"`, the figure on, the flag known).
- `words.counted_to(upto: datetime) -> str`, from naive UTC, used by Task 15 too: the words document's {upto}.

**The markup.** Until a half has passed, and if both fail, the page is today's, byte for byte, but for the footer's estimates line once there is a start (Task 15). From the first pass:
- one line for each kind of chance, the cancellation first (W-page-14), each written twice: with a flight ahead, and as `none-ahead`. The delay's first form is left out when no day ahead shows a delay chance; its `none-ahead` form stays;
- `data-weather="yes"` or `"no"` on each day whose shown chances used a flag;
- the bad-weather line, with the credit's link after it, inside its day's `.chances` after the pairs, so it leaves with its day and `fromhere.js` needs no new code (W-page-22);
- the credit in the footer after the flight data's source (W-page-21), by `layout(..., credit: bool = False)`.

- [ ] **Step 1: Tests:**
  - `test_until_a_half_passes_the_page_is_todays`, byte for byte: no verdict; one failed; both failed.
  - One page for each of: the delay alone new; the cancellation alone new; both. Each shows the right figure in each slot, its two lines in order, and nothing about the weather for a chance of the blend. With the cancellation alone new, the delay's line gives the blend's counts, the airline's both directions (W-page-16).
  - `test_who_leads`, with N 20 and A 100: 20 flights lead; 19 do not; 5 flights and an airline of 400 give `"airline"`; none and an airline of 100 `"airline"`, of 99 `"airport"`; 15 flights and an airline of 100 `"mix"`; the blend's delay at 13, 14, 99 and 100. `test_who_is_named_second`: an airline of 99 and of 100.
  - `test_counted_to`, also under `israeli_machine`: 2026-12-21 03:59 UTC is "early on 21 December", 04:00 UTC is "21 December at 06:00".
  - `test_listed_since_reads_the_flights_the_line_counts`: cancelled on the 18th and 20th, both closed, and again on the 22nd, not closed: no "hasn't been on the list since".
  - `test_the_next_flights_chance_follows_its_halfs_slot`: no flight ahead, after a pass: the model's figure, not the blend's.
  - `test_the_weather_line_only_where_it_raised_a_chance`: flag no; unknown; a yes number of 1.0; yes 1.1 with no 1.2; the weather dropped; the figure off; a DELAYED day when only the delay is new: no line. Yes 1.4 with no 0.98: the line, at Ben Gurion, at the other city, at both (W-page-17 to 20).
  - `test_every_day_that_used_a_flag_is_marked_and_the_credit_stands`: a flag of no marks the day and puts the credit in the footer, with no line; a day with a line has the credit twice on the page; the page with no flight ahead has neither.
  - Under Node: `test_a_later_day_takes_the_top_with_its_own_weather`: a stormy top day that has passed hides its line with its chances, the next day shows its own or none, and both page lines stay; with every day passed both `none-ahead` forms show. `fromhere.js` differs from today's in its comment alone.
  - One exact-text test for each W-page line in each of its forms, singular and none included.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Entries**: "views: the first version's rule leads a new chance", "views: a mix called mostly", "views: a weather line at a number of 1", "views: a weather line for the first version's chance", "views: one line for two new chances", "views: no mark on a flag of no", "views: the credit left out of the footer", "views: the weather line outside its day's chances", "views: the airline's one direction in the first version's delay line", "views: an airline of few flights named second", "views: the next flight on the first version after a pass".
- [ ] **Step 4: Commit.** `q28: each chance on a flight page follows its half's verdict, with its own worked-out line, the weather where it raised the chance, and the credit`

### Task 15: "How this works", "What the numbers mean" and the footer (Opus; wave 3)

**Files:** Modify `src/timeline/forecast.py`, `views.py` (`front_page`, `how_it_works_page`, `layout`), `words.py`, `sentences.py`, `build.py`, `tests/test_timeline_views.py`, `test_timeline_words.py`, `test_timeline_build.py`, `test_timeline_sentences.py`, `scripts/mutation_check.py`. Words: W-how-1 to W-how-25, W-mean-1 to W-mean-3, and W-page-24 (`views.front_page`, `words.intro`: the front page's introduction once a half in the slot kept the weather).

**The facts:** `@dataclass(frozen=True) class HalfFacts: half: str; weights: Weights; slot: str; verdict: Verdict | None; table: Table | None; figures: Figures | None` (`figures` only while its new version holds the slot); `@dataclass(frozen=True) class HowFacts: tag: str; fixed_on: date; start: date; upto: datetime; limits: Limits; weather_over: bool; delays: HalfFacts; cancellations: HalfFacts`. The build makes `HowFacts` only when the recipe has a start; without one every page, footer included, is today's.
- The words document's table "Which lines stand in which state" is the rule; `forecast.lines(facts) -> tuple[str, ...]` returns the ids that stand, and a test holds it to that table, row by row.
- From the `Verdict`: the results and the luck, which never change: expected is `happened` minus the gap, "luck alone" is twice `se`. `words.apart(a: float, b: float) -> tuple[str, str]` prints two figures with as many decimals as it takes for them to differ (W-how-22).
- `words.intro(since: date, weather: bool = False)`; `views.front_page` takes the same `weather`, true when either half's slot is `"model"`.
- `sentences.py` keeps `SHORT_HISTORY = 14` of its own (decision 9; the comment at `:57-58`).

- [ ] **Step 1: Tests:**
  - `test_without_a_start_every_page_is_todays`, the footer and "What the numbers mean" among them.
  - `test_every_made_up_verdict_builds_its_page`: for each half, a pass, a pass by the nearer total and a fail, each with and without luck, with the weather used and not used, and the other half undecided, passed and failed: 72 pages, and one with both undecided. Each holds the lines its state calls for. (That each passes the upload check is Task 16's test: the check still asks for today's footer here.)
  - `test_the_lines_are_the_words_documents_table`; `test_a_half_that_is_not_new_shows_no_level_and_no_weather_number`; `test_an_undecided_half_shows_no_result_and_no_table`.
  - `test_the_results_stay_and_the_table_grows`: the same verdict on a later night changes the table and its line alone.
  - `test_two_figures_never_print_alike_when_they_differ`: 0.08214 and 0.08209; 12.5 and 12; two equal figures print alike.
  - `test_a_share_from_ten_only`; `test_the_weather_is_over` (W-how-2's second form); one exact-text test for each W-how and W-mean line. The tests of today's words that W-check-7 lists in `test_timeline_words.py`, `test_timeline_views.py` and `test_timeline_build.py` stay for the pages without a start and gain the case with one.
  - `test_the_front_page_names_the_weather_only_while_a_slot_uses_it`: undecided, failed, and passed without the weather give today's sentence; passed with it gives W-page-24.
  - `test_the_shared_lines_stand_once`: with both halves decided, "An error is" stands once, under the first half's results, and the three paragraphs under the table once, under the second. The line about flights at the cut stands only when a count is not whole.
  - `test_the_guarded_sentences_are_on_the_page_in_every_state`; `sentences.short_histories` counts at 14 whatever the weights.
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Entries**: "views: the test's section without a start", "views: an undecided half's table shown", "views: the results follow tonight's flights", "views: the other half's verdict", "views: a share under 10", "views: the front page's weather before a pass", "words: two different figures printed alike", "words: the footer changed before the start", "sentences: short histories by the learned weight".
- [ ] **Step 4: Commit.** `q28: with a start, "How this works" gives each half's test, result and table, and the footer and "What the numbers mean" follow`

### Task 16: The upload check (Opus; wave 3)

**Files:** Modify `src/timeline/check.py` (and its docstring, `:21`), `tests/test_timeline_check.py` (the lines W-check-7 lists, `:380-413`), `scripts/mutation_check.py`. Rules: W-check-1 to W-check-6, each this task's to build.

**One addition.** The publisher runs for a while with this check and no start, so the check first reads `how-it-works.html`. While it has no heading "The test of the new version" (W-how-19), today's rules and today's estimates line hold, and any page with `data-weather=`, "Bad weather is expected", "Cancellation: Worked out" or "Delay: Worked out" is refused. With the heading: W-mean-1's estimates line on every page (W-check-1), W-check-3 to W-check-5; and once the page says "the new version passed", W-check-2.

- [ ] **Step 1: Tests**, each rule on both sides of its edge:
  - without the heading: today's site passes; the new footer is refused, and each of the four new texts;
  - with it: today's footer is refused; W-check-4's three texts are each missed when taken out; the page of Task 15's `test_the_weather_is_over`, which says "This site changed the data", passes;
  - W-check-2: with no pass, today's one line is enough and a lead word is refused; with one, a page with both headlines and one line is refused, naming the missing kind; a delay line with no delay headline passes; the first pattern read in lower case, the second with its capitals;
  - W-check-3: `data-weather="no"` with no credit is refused; a bad-weather line with the footer's credit alone is refused, with two it passes; two lines need three;
  - W-check-5: the line with no `data-weather="yes"`, and with no "higher because of that";
  - W-check-6: "forecast" is still refused on a traveller's page;
  - W-check-5 reads its capital B: "if bad weather is expected" on "How this works" is no hit;
  - `test_the_73_pages_pass`: `check.scan` and `check.missing_notices` are empty for each page of Task 15's test.
- [ ] **Step 2: Implement.** **Step 3: Entries**: "check: the old footer after the start", "check: new words before the start", "check: one line for two chances", "check: a lead word with no pass", "check: the credit not needed", "check: the credit beside a line not needed", "check: the licence not needed", "check: the licence line only while the fetch runs", "check: bad weather without its mark", "check: bad weather read in any case".
- [ ] **Step 4: Commit.** `q28: the upload check: a line for each chance, Open-Meteo's credit wherever a chance used its data, and nothing new before the start`

### Task 17: The deploy script refuses a recipe that is not the tag's (Opus; wave 3, worktree)

**Files:** Modify `scripts/deploy_publish.sh`, `tests/test_deploy_publish.py`, `scripts/mutation_check.py`.

**Rule.** When `src/timeline/recipe.py` holds the line `START: datetime | None = None`, no check. Otherwise the script stops unless `git diff --quiet refs/tags/forecast-v1 -- <the nine held files>` exits 0: after the clean-tree check and before any AWS call, and again just before the commit is read, as `scripts/deploy_record.sh:61-73` does for `record-v1`. A tag that cannot be read stops it. Its message names the design's "The freeze" and says nothing was deployed.

- [ ] **Step 1: Tests**, with the file's made-up checkout: without a start it deploys, tag or no tag; with one: each of the nine files changed in a later commit is refused with no AWS call; no tag is refused; a branch named `forecast-v1` is not the tag; a change to `views.py` or `open_meteo.py` deploys; a held file changed while the prompts wait is refused; `test_the_scripts_list_is_the_tests_list` compares it with `test_forecast_recipe.HELD`.
- [ ] **Step 2: Implement.** **Step 3: Entries**: "deploy publish: recipe not checked", "deploy publish: one held file left out", "deploy publish: a branch read as the tag", "deploy publish: recipe checked only once".
- [ ] **Step 4: Commit.** `q28: the publisher deploys only the tagged recipe once a start is set`
- [ ] **Step 5 (main session): merge M3**, after Task 19, on the owner's go and only with every word approved.

### Task 18: The other documents (main session)

- [ ] **Step 1:** Each row in the approved words of its ids, with the merge that makes it true. The words document marks the function's own steps P; the rehearsal makes them true first, so they go with M4.

| File and section | Lines | With |
|---|---|---|
| `docs/terms.md`, the privacy line (clause 5) | W-docs-1 | before Task 22's count |
| `docs/terms.md`, the opening calls; "What it asks of us" (clause 4, the check's list) | W-docs-2, 3, 5; then 4 | M5; then the first pass |
| `docs/nightly-site.md`, "The short answer", "What one night does", "Stack and permissions", "Constraints", "Goals" | W-docs-6, 6a, 7, 10, 11 | M4 |
| `docs/nightly-site.md`, "My calls" 9, "Anti-goals", "The sentence checks" | W-docs-8, 9, 12; then 13 | M5; then the first pass |
| `docs/flight-lookup.md`, "The blend", "Words", "How this works", "What is honest now", "How it is built" | W-docs-14, 17, 19, 20, 21, 23 | M5 |
| `docs/flight-lookup.md`, "How numbers are written", the forms, "Tests and checks", "Left to the builder" | W-docs-15, 16, 18, 22, 23a, 24 | the first pass |
| `docs/site-redesign.md`, non-goals, "Flight page", "How this works", "Footer" | W-docs-25, 26 | M5, then the first pass |
| `docs/publishing.md`, "What might not be obvious", "Deploy, then publish" step 2; the check's list | W-docs-27, 29; 28 | M4; M5 |
| `docs/operations.md`, "Nightly site publish", steps, dry run, proof; its email; "Timeline" | W-docs-30 to 35; 36; 37 | M4; M5; M5 |
| `docs/operations.md`, the summary line | the new `forecast` key and seconds, each field in one line | M4 |
| `README.md`, `docs/README.md` | W-docs-38 to 41; the index lines of this plan and the words; the counts | M1, M5, each verdict |
| `docs/forecast-model.md`, the status line and "Unverified" | what the one-time steps settled; the tag and the start | M4, M5 |
| "How this works", "What the numbers mean", the footer, the upload check, the sentence check's comment | Tasks 14 to 16 | M3 |
| Comments in `blend.py:3` and `publish_check.py:1-16` | the words document's list | M4 (`blend.py` is held from the tag on), M1 |

- [ ] **Step 2:** An Opus reviewer checks each changed claim against the code or its source. Commit with each merge. The rows "the first pass" and "each verdict" are done the day after a decision night.

### Task 19: Verification before each merge (main session)

- [ ] **Step 1:** the coverage command; then `.venv/bin/python scripts/mutation_check.py`, alone, on a detached worktree of the commit: "Every mutation was caught."; then `.venv/bin/cfn-lint --regions il-central-1 -- template.yaml site-template.yaml model-stack/template.yaml publish-stack/template.yaml record-stack/template.yaml`, silent; then the frozen diff of Global Constraints, exit 0.
- [ ] **Step 2:** At M1, M2, M3 and M4, Task 6's `diff -rq` again; at M4, the first merge with the recipe on, built with `--inputs` on the fetched folder. The differences are the marker file and, from M3, `style.css` and `fromhere.js`; no page.
- [ ] **Step 2a, at M3:** in a detached worktree, the whole suite twice more: with made-up weights in `recipe.py`, then with a made-up `START` and its `HELD_SHA256` too. Both green before Task 20 starts, so that no old test breaks on the day of the tag.
- [ ] **Step 3:** The counts into `README.md` and `docs/operations.md`. The push and the merge on the owner's go; CI green before the next stage starts.

### Task 20: The airports' positions (main session and owner)

- [ ] **Step 1 (owner):** choose the source. Candidates, from memory and not checked, each UNVERIFIED until its licence is read in the browser: OurAirports' `airports.csv` (public domain; one row an airport, with its three-letter code), Wikidata (CC0), GeoNames (CC BY 4.0, with a credit), OpenFlights (a database licence with conditions). Recommended: OurAirports, for the licence and the codes (Question 2). The owner downloads the file and notes its address and date.
- [ ] **Step 2:** Fill `POSITIONS` for the 106 codes of today's model, sorted, four decimals. The module's docstring names the source, its licence, the date and the file's SHA-256. Compare each row's country with the list's own; name to the owner every code with no row or another country.
- [ ] **Step 3: Tests** in `tests/test_forecast_recipe.py`: TLV is there; keys are three capital letters; latitudes within 90 and longitudes within 180; no two airports share a position; three known by hand (TLV near 32.0, 34.9; JFK near 40.6, -73.8; ATH near 37.9, 23.9). Commit, naming the source.

**The word LOCAL is never typed.** In Tasks 21 to 24 the session gives the owner each command with LOCAL already replaced by the real folder. Typed as printed, it would make a folder git does not ignore, in a public repository.

### Task 21: The past nights' weather (owner)

- [ ] **Step 1:** Fetch the published model: `PYTHONPATH=src .venv/bin/python scripts/fetch_published.py --state-bucket <StateBucketName> --model-bucket <ModelBucketName> --out LOCAL/forecast/published`.
- [ ] **Step 2: The stop.** `PYTHONPATH=src .venv/bin/python scripts/past_weather.py fetch --model LOCAL/forecast/published/model --out LOCAL/forecast/inputs` prints the nights and the calls and calls nothing. A good result: 44 nights and 3,327 calls to 10 December, and about 80 more for each night since.
- [ ] **Step 3:** The same with `--go`. At 0.75 s a call, 4,370 calls are 55 minutes. A good result: every night written. "Refused" and a status: stop, tell the session, run nothing again that day. A list of failed nights: the same command once more asks for those alone. If the reason says that run is not kept, start again from the next night with `--since`: the figure then learns from the nights there are (the design's fallback).
- [ ] **Step 4 (main session):** Read three files: 120 hours a reply (`forecast_days=5` settled), units and offset right, a northern airport with snow above 0 somewhere. The findings go into the design's "Unverified".
- [ ] **Step 5 (owner):** Upload: `... scripts/past_weather.py upload --from LOCAL/forecast/inputs --state-bucket <StateBucketName>`, then the same with `--go`. The files stay in the publisher's private bucket for good; no role can delete them.

### Task 22: The bad-weather limits (owner, then main session)

- [ ] **Step 1 (owner, then main session):** Until now no flight has been set beside weather, and `docs/terms.md` says so. The owner reads data.gov.il's terms page in the browser, notes its update date, and approves W-docs-1 and W-docs-2. W-docs-1 is committed and, on the owner's go, pushed before the next step.
- [ ] **Step 2 (owner):** `PYTHONPATH=src .venv/bin/python scripts/weather_limits.py --model LOCAL/forecast/published/model --inputs LOCAL/forecast/inputs`. A good result: each step named, and at the end no airport above 1 in 5, with three limits. An airport still above after three steps of one limit: the owner decides before anything goes on.
- [ ] **Step 3 (main session):** The three numbers into `recipe.LIMITS`; the airports and shares, with no outcome beside them, into the design's "The limits must mean bad, not cold". Commit.

### Task 23: The weights (owner, then main session)

- [ ] **Step 1 (owner):** `PYTHONPATH=src .venv/bin/python -m timeline.learn --model LOCAL/forecast/published/model --half delays --out LOCAL/forecast/learn`. A good result: a pair inside the ladder, ahead of the blend. The design wants the owner told if 5 or 500 wins or the pair is not ahead; the owner then says go on, or stop.
- [ ] **Step 2 (owner):** The same with `--half cancellations`, in a terminal window of the owner's own, not through the session. It prints the pair, two yes-or-no answers and a path. The owner tells the session those and does not open or paste the file: its scores stay unread until the frozen record's gate.
- [ ] **Step 3 (main session):** Both pairs into `recipe.WEIGHTS`, which turns the new steps on. The delay scores may go into the design; for cancellations the pair alone. Commit.

### Task 24: Pages from made-up verdicts (Opus, then the owner)

**Files:** Create `scripts/verdict_pages.py`, `tests/test_verdict_pages.py`.

- [ ] **Step 1:** `verdict_pages.py --model DIR --out LOCAL/forecast/pages` calls `views.how_it_works_page` and `views.flight_page` directly, with made-up `HowFacts` and `PageChances`: the start, verdicts, tables, level and weather numbers are all made up, so no real cancellation figure stands on them. It builds "How this works" for the 73 states of Task 15's test; one flight page each for a storm, calm weather, unknown weather, a DELAYED day, no flight ahead and a partner's number, for each of the nine pairs of slots; the front page with W-page-24; and an index that lists each distinct section once, so nobody reads the same words 73 times. Every page reads "made-up" in its title. Test: the 73 states are there, each passes `timeline.check`, and nothing is written outside `--out`. An agent runs it on the model of 15 November 2026 only; the owner runs it on the published one. Commit.
- [ ] **Step 2 (owner):** Read them aloud from the index, on a phone's width and a desktop's. A word to change goes back through forecast-model-words.md and Tasks 14 to 16. The owner's yes covers every outcome, since on decision night nobody looks first.

### Task 25: The fresh-eyes reviews (Fable, main session)

- [ ] **Step 1:** A fresh Fable reviewer, given the design, the held files and this plan but no opinion, reads the factors: does each input exist when the night runs; could any of them be a sign, or something learned after the flight; is anything in "Factors left out" back by another door; do the limits, the positions and the delay weights match their files. The owner checks the cancellation pair against what the terminal printed: no agent opens the cancellation file, which holds the scores.
- [ ] **Step 2:** A second fresh Fable reviewer reads the whole of the work since a1dfaa8 against the design: the coverage table below, the order of writes, the leaks, the tests that would not notice a break.
- [ ] **Step 3:** Each finding is checked against its source, then fixed by an Opus implementer and read again. The owner hears the outcome. Then Task 19, and **M4** on the owner's go.

## Deploy and prove: the owner's checklist

Every AWS command uses `--profile flights-sam --region il-central-1`, after `aws sts get-caller-identity --profile flights-sam` shows account 137953273942 and user doron-admin. The invoke is `aws lambda invoke --function-name <PublishFunctionName> --invocation-type Event --payload '<payload>' --cli-binary-format raw-in-base64-out /tmp/publish-out.json --profile flights-sam --region il-central-1`; its summary is in the check's ping and the log group `/flights-archive-publish/publish`.

### Task 26: The rehearsal (owner)

- [ ] **Step 1:** Task 21's fetch and upload once more, for the nights since.
- [ ] **Step 2:** From a clean, pushed `main`, in a terminal window: `sh scripts/deploy_publish.sh ENABLED`. Press Enter at both prompts: the publisher's next deploy, this one or one for another reason, is the first that keeps the saved healthchecks.io address that way. The change set may show the function, its role's policy and the layer; no new resource and no other stack. Confirm.
- [ ] **Step 3: The drill,** payload `{"drill": true}`. Good: **the site publish's own check goes red, and only that one**, its reason saying "test email sent"; the test email arrives. Another check red, or none: the kept address is not this check's. Deploy again and paste the right one.
- [ ] **Step 4: A dry run,** payload `{"dry_run": true}`; it clears the red. Good: `forecast.weather.source` `"not stored"` or `"stored"`, both halves `"not decided"`, a file under `dry-run/`.
- [ ] **Step 5: The proof:** `PYTHONPATH=src .venv/bin/python scripts/publish_check.py --state-bucket <StateBucketName> --model-bucket <ModelBucketName> --work <a new folder>`. Good: "identical: every file's key, size, SHA-256 and content type", exit 0.
- [ ] **Step 6:** The scheduled nights. Good, each morning: a success ping; `source` `"fetched"`; `arrived` equal to `asked` or nearly; `refused` null; `chances` a new key; the added seconds near the design's 150 and the total under 300; memory far under 2,400 MB; the pages as before. Once, by the session: the rehearsal's chance files are fetched and each read back with `chances.read`, which no night does before the test has started, and their names lie before 02:05 UTC, the time the learning takes a night as written, or a minute or two after it when the fetch was slow, which is no fault. A refusal here is the design's named risk (AWS functions share addresses): three nights of it, and the owner decides about the weather before any tag.

### Task 27: The start, the tag and the deploy (owner, with the main session)

- [ ] **Step 1 (main session):** On a day with hours to spare before Israel's midnight: `START` becomes that coming midnight as naive UTC (`record-v1`'s, `datetime(2026, 11, 15, 22)`, is 16 November, 00:00 in Israel); `HELD_SHA256` the nine files' values. The whole of Task 19. Commit: `q28: the start of forecast-v1`.
- [ ] **Step 2:** The push of `main` on the owner's go. CI green on that commit. Not green in time: a new start date and this step again; no tag exists yet, so nothing is lost.
- [ ] **Step 3: The last stop.** The owner says go. `git tag -a forecast-v1 -m "<what it holds, in words>"` and `git push origin forecast-v1`, before that midnight. The push starts a public run that GitHub dates. From here a change to a held file is a new version, and only now may the lines marked P go live: they name the tag.
- [ ] **Step 4 (owner):** `sh scripts/deploy_publish.sh ENABLED`, Enter twice, before 02:00 UTC; then the drill, the dry run and the proof, as in Task 26. If the deploy slips past one 02:00 UTC, nothing is broken: the night before it leaves a rehearsal file, and a flight listed about three days ahead still meets two nights before its 24-hour point.
- [ ] **Step 5:** The next morning: `chances` a new key, both halves "not decided", "How this works" with its two tests, the new footer on every page. The documents' M5 rows (Task 18).
- [ ] **Decision nights** need nobody. The email says what happened; the owner opens the site, and answers nothing.

## If a night goes wrong

- **The first night after a deploy fails before the upload:** yesterday's site is up. Read the `/fail` reason; fix and deploy, or go back (below).
- **The site is up and wrong:** go back to the last good commit: `git switch --detach <commit>`, `sh scripts/deploy_publish.sh ENABLED`, one invoke with `{}`, then `git switch main`. Code from before M1 ignores the new prefixes and the state's format has not changed, so it runs. It shows the blend everywhere and today's words. Going back past a change to `src/model/` or DuckDB is not possible this way: the function refuses a model of other code.
- **What that does to the test:** code from before the tag stores no chance the test reads (a rehearsal file, or none), so those nights score fewer flights and the closing comes later. One such night loses almost none, two or more in a row lose the flights that met no other night. If the fix is in a free file, the version goes on. If it is in a held file, `forecast-v1` ends as withdrawn, said so on "How this works", and a second version starts with its own tag and start.
- **After a verdict:** the stored verdict stands; nobody deletes or edits it. A wrong page is a free file: go back at once to a commit from before M4, whose code reads no verdict and shows the blend in both slots, then repair forward, and the stored verdict takes its slot again. A wrong verdict is a held file: the version ends as withdrawn.
- **The weather service is down or refuses:** the night goes on without it, and the third such night in a row turns the check red with the site published. A second run that day says "unchanged" and turns it green again: green then does not mean the weather is back. Its module is free and may be repaired mid-test. A stored weather or chance file that cannot be read or written is another matter: it stops the night before the upload.
- **The check goes red on decision night with the site published:** the email went out, but the note that it did could not be written. The next run sends that email once more and writes the note.
- **Every night stops and the reason names a stored verdict:** the file cannot be read, says it is another version's or half's, or does not name the build it was taken on. Yesterday's site stays up. Nobody edits the file: the session finds out how it came to be there first.
- **Every night stops and the reason says that the build left out a stored verdict, or that the built site shows another stage of the test than the recipe or the verdicts give:** the stored files are good and the build is at fault, on a decision night too, with no deploy before it. Nothing was uploaded, and no chance, verdict or email went out that night. It would stop every night until the code is mended. Go back to the last good commit, then repair forward.
- **To stop everything:** `sh scripts/deploy_publish.sh DISABLED`. What is stored stays.

## Coverage: the design's sections

| Design | Task |
|---|---|
| Decisions 1, 13, 14; "The formula" | 3, 12 |
| Decisions 2, 12; "Which flights a record holds"; "Factors kept, and left out"; the import test | 1, 3, 12, 25 |
| Decisions 3, 9; "Trying again" | the merges; 17, 27; a second version is not built ("What this plan decided", 15) |
| Decisions 4, 8; "The freeze", its files and free rules | 1, 17, 27 |
| "What is learned": the weights, once | 10, 12, 23 |
| "What is learned": the level and the weather figure, nightly; "A calm winter" | 3, 4, 6 |
| "Bad weather": source, rule, limits, positions | 2, 5, 9, 20, 21, 22 |
| "As it stood then", rules 1, 2, 3 | 6; 7; 11 |
| Decisions 5, 10; "The test": scored flights, three parts, weather first, luck, when decided | 11, 12 |
| Decision 11; "Decision night" | 13 |
| Decision 7; "The public accuracy record"; what it must not give away | 11, 13, 15 |
| "What the traveller reads"; the made-up verdicts | 14, 15, 16, 24 |
| "Where it runs": steps, files, same input, permissions, the import guard | 4, 5, 7, 8 |
| "When something fails" | 5, 7, 13; "If a night goes wrong" |
| "Cost" | the top; 7 (nothing new in the stack); 26, Step 6 |
| "Changes to other documents" | 18 |
| "Unverified" | 20, 21, 26 |
| Decisions 6, 15; "Suggested, not in scope" | 2 and 5; nothing built |

## Deviations

(During the build, each change reality forced on the plan, dated, with its reason.)

**2026-12-23, before Task 1.** A fresh agent (Opus) read the plan against the design and the code and found 22 things. The ones that change what a task says:

1. **The cancellation formula moves from Task 12 to Task 3** (its records, `raw`, four tests, five mutation entries). A recipe is on only with both weight pairs, so from Task 4 on every test with made-up weights would have run into a half that raises an error. It is the formula alone, on made-up models. Task 12 keeps the learning, the trial's cancellation cases and `test_as_it_stood_on_a_cut_model`.
2. **Task 1 also holds `flights.make_rows` by its result.** It sets a day's label and whether it shows as delayed, which decide whether a day carries a chance.
3. **`weather.py` exports two more rules**, so that nobody writes them twice: `due`, the hour a plane is due at the other airport (Task 9 needs it), and `tonights_run` (Tasks 4, 6 and 7). `open_meteo.py` exports `refusal`, what counts as one (Task 9).
4. **An airport with no position makes its own reading unknown, not the flag.** The design says yes when either airport is bad.
5. **The snow example of Task 2 did not test the rounding:** 0.21, 0.70 and 0.09 add up to exactly 1 with `math.fsum`. 0.01, 0.29 and 0.70 do not, and are added.
6. **Task 4 reads each weather file once a night**, not once a flight. One file takes about 13 ms to read and the 24-hour row holds over 12,000 flights.
7. **A chance file is named by the clock just before it is written**, not by the start of the night, and says the same time inside. Task 11 refuses one whose two times differ.
8. **Task 6's byte-for-byte tests use two larger made-up models.** No page of the small one holds a chance, so the tests would have passed whatever the code did. The page's next-flight chances are filled on every page, since the page script shows them once the days ahead have passed.
9. **The learned weights' file is named by the model's last board**, not by its folder, which is always called `model` (Task 10).
10. **Task 14 may change `pooled.py`**, to add the days a record's flights were cancelled. Its line needs them, and the file is not held to a tag before Task 27.
11. **Task 26, Step 1** fetches the published model into a new folder and passes `--since` when Task 21 had to. In Task 21, a reply that says a run is not kept is the one refusal after which the script may run again the same day.
12. **The rule that a builder writes no sentence the owner reads** covers the pages, the email and the documents. Error reasons and a script's own output are the builder's.

**2026-12-23, after Task 2's review.**

13. **A weather value below 0 or above 1,000,000 reads as missing**, like an empty one: a filler such as -999 for visibility would otherwise flag every flight at that airport. A reply that gives an hour twice, or times that are not on the hour, counts as not arrived. The one real reply on file has no such value. Task 21, Step 4 looks for fillers in the real replies, high ones too, before the tag.
14. **A reply with no hour in which all three values are given does not count as arrived** for the "third night in a row" alarm (Tasks 4 and 7). A service that answers with nothing but empty values would otherwise never set it off. The flags read such a reply as it is.

**2026-12-23, after the reviews of Tasks 4 and 10.**

15. **Task 12's rebuilt nights** take, for the airport's total and its time-left rows, only flights whose ending the list had shown by 01:30 of that night. `counting.flights(table, that moment)` alone takes each result from the end of the record, so a flight whose ending came later would get in. The delay half does this already.
16. **A chance file says its own version from the recipe** (`chances.body` takes none), its rows also hold the other airport, and `chances.read` gives them back in the types they were written from. A row in another shape, or a weather file whose run is not its name's, stops the night: read in silence, it would leave flights unscored or set flags from another night.
17. **Order.** Task 10 was built beside Task 4, and Tasks 11 and 9 beside Tasks 6 and 7: none of them reads the other's output, and they share only `scripts/mutation_check.py`.

**2026-12-23, after the reviews of Tasks 6 and 9.**

18. **`chances.night` puts a night's chances together** (the moment, each half's past flights with its own weights, the figures), in the held file; Task 6 had these lines in the free `forecast.py`, which now only opens the files and passes them on.
19. **The past-weather fetch stops by itself when nobody answers** (Task 9): it leaves a night once Ben Gurion's reply is lost, and ends after three failed nights in a row, the design's own number for the nightly alarm. As first built it would have made every one of 3,327 calls to a silent service. The upload refuses a bucket that does not hold the publisher's state file.

**2026-12-23, after the reviews of Tasks 7 and 11.**

20. **`failed_in_a_row` is empty, not 0, when there is no weather file for tonight** (Task 7): a dry run before the night would otherwise read as "all well". Task 13 settles what it says once the fetch has ended.
21. **A verdict's figures are cut to 12 significant digits before anything is decided by them** (Task 11), not only when they are stored: the stored answers are then the ones the stored figures give. The 42 and 60 days are days of 24 hours, as the frozen record's gate counts its own, so a test that ends after the clocks change on 26 March 2027 can close at 01:00 in Israel. A second program, written from the design's words alone, gave the same verdicts on about 4,000 made-up trials.

**2026-12-23, after the whole-branch review of the first merge** (Fable; ready with fixes, no serious fault found).

22. **`chances.moment` alone chooses the moment of a night's chances:** the last sighting, the flights and the blend's records as of it, with the three tables, in one object. `chances.night` takes that object, and so does `forecast.work_out`, whose arguments are now `(now, ahead, folder, recipe)`. Until then the free `build.py` chose it, and only a free test held it. `inputs.Folder.weathers`, which nothing used, is gone.
23. **Which stored files a night downloads** (`inputs.needed`) is held by its result in `tests/test_forecast_free_rules.py`, beside the other free rules: a wrong cut would score a flight from an older file without an error.
24. **Notes for later tasks.** Task 13 puts `scored`, `waiting`, `closes_at` and `take` together in one function of `trial.py`, not in `forecast.py`, and adds a test of two nights through the handler, from a stored file to a verdict. After Task 21's look at the real replies, lower ceilings for gusts and snow than 1,000,000 are considered in `weather.py` (the count script marks 500 km/h and 100 cm as fillers).

**2026-12-24, before Task 12 was built.**

25. **In a rebuilt night, a cancelled flight counts for the blend once it was cancelled for good:** from the latest of its cancelled numbers' last unbroken stretch of CANCELED and the first list that no longer showed its other numbers. The plan said the latest first CANCELED listing. For a flight whose partner number stayed listed, or one put back on the list and cancelled again, that let the flight's own result into the records it was scored from, which would flatter the blend. The learned pair does not hang on this, since the new formula's records wait 48 hours; only the answer "ahead of the blend" could. The price: such a flight is missing from the blend's records during its first cancelled stretch, one of the late changes of result the design accepts.

**2026-12-24, after Task 13's review.**

26. **A verdict's file also says which model build and commit it was taken on.** The email took them from the night that sends it, which is false when the first send failed and a later night sends it. The night that takes a verdict writes them in; nothing is decided by them and no page reads them. `notes.verdict_email` takes the verdict, the other half's and the file's key.
27. **`trial.decide` is a night's whole reading of a half's test:** the scored flights, the close, the stored verdict or tonight's, and the table, in the held file. For an undecided half it returns nothing at all. `forecast_files.untold` takes the verdicts already read.
28. **Each half reads every chance file, so a night a year on takes about a minute more on the Mac**, at most about 110 seconds on Lambda by the measured ratio, of its 900. The design said "a few seconds". Accepted: one pass for both halves would change scoring code that has just been checked twice. At the design's price that is at most about 14 cents a month more, a year on. The made-up year peaked at 1.6 GB of memory.

**2026-12-24, after the whole-branch review of the second merge** (Fable; ready with small fixes, no fault found in the code; a version's whole life was played through on made-up data, with rollbacks).

29. **The learned scores of each half go to a folder of their own**, `<out>/<half>/<last sighting>.json`, so that nobody sent to read the delay scores opens the cancellation ones. This replaces the path in the ninth entry of these Deviations.
30. **When the weather fetch ends (`forecast.fetch_over`)** is held by its result in `tests/test_forecast_free_rules.py`, beside `slot`: ended too early, it would take the weather from a half still under test. The refusal of a stored verdict that names no build sits in the free `forecast_files.py`, since nothing is decided by the name.

**2026-12-24, during Task 14.**

31. **One form of words was missing**, and I approved it that day (W-page-6, 11 and 16): the number has flights on record and the airline its page takes has none yet. It happens when a number starts to be sold with a new partner. No page of the two models on file, 1,261 and 1,064 of them, was in that case.
32. **The days a record's flights were cancelled stand beside its counts, not in them** (`pooled.Records`): the two counts are written into the chance file, whose form stays as it is. A test compares the file's text with the one from before.
33. **A flight page can give two different bad weeks.** The new cancellation line counts closed flights, the "so far" line every flight whose ending is known. The "so far" line leaves its dates out only when the line above gives the same ones.
34. **The bad-weather line also asks whether the chance is higher** (Task 14's review). The plan read the two weather numbers alone. A chance already at the 95% limit without the weather, on a route cancelled day after day, would then be called higher when it is not, against decision 13 of the design. It now has to be higher in every stretch the day shows.
35. **W-page-16's new ending is "any of {airline's} flights flying"**, my words of that day: an airline whose only flights were cancelled is on record, and the same page says so.

**2026-12-24, after Task 15's review.**

36. **Eight small changes of words on "How this works"**, mine, after the page was read through in every state (the words document lists them): some sentences were true alone and misleading beside another state's.
37. **The page's paragraphs and headings get their space back**, on my yes: since the page was split into sections, the style sheet's rules for space reached none of them, on the live site too. So this merge changes how that page looks at the next deploy, and no word of it.

**2026-12-24, after Task 16's review.**

38. **The upload check reads what a reader sees.** Every flight page with a day ahead also carries its "Worked out from" lines for later, hidden, and the check took them for the shown ones: with every shown line cut, all 823 pages of the real site with a chance ahead passed. The design asks for a line "for each chance shown". The rule is now asked of the shown text too, for today's one line as well, so the next deploy brings a stricter check to the live site; it was run over the whole real site and 46 other built sites, and refused no good page. A page that loses only its hidden lines still passes.
39. **No page may show the weather before a half has passed**, not only before the start: until then the site says that its chances don't use it.
40. **The nightly error says "missing the ..."** for a missing line, as the command does. It used to name the line as if it had been found.

**2026-12-24, after the whole-branch review of the third merge** (Fable; ready to merge, no fault found in the code; a version's life was played through on made-up data, night by night, twice).

41. **W-page-11 and 12 end in "flying" too**, my words of that day, for the reason in 35.
42. **For M4: the night's function should stop when the site it built is at another stage of the test than the one it knows of** (no start, a start, a half passed). The upload check reads the stage from the site itself, so a whole site of before the start would pass after it.

**2026-12-24, during Task 20.**

43. **The positions come from OurAirports**, whose page says "All data is released to the Public Domain" (read that day). The published model of that day has 110 airports, four more than the plan counted on 10 December. 109 have a row, each in the country the airport's list gives. UUB has none: it is Ramenskoye, another name of ZIA, used once, for one flight on 30 November. It stays out, so such a flight's weather reads unknown. The list's own code for Luanda, LAD, stands for the older of the city's two airports; the file says it has no scheduled flights now, and the newer one is about 36 km away. The list's code decides.
44. **The table holds every large airport, and every medium one with scheduled flights**, my call: 3,264 rows. It first held the 1,147 large ones with scheduled flights and the five others on the list. 25 airports joined the list after its first week, so a table of today's alone would leave each new route without its weather until the next version, and the first table still left out Mykonos and Skiathos. The same day I added the other 2,093 medium ones with scheduled flights, and the 19 large ones the file marks as having none now, Kyiv among them. Left out are the 890 small airports, seaplane bases and heliports with scheduled flights: none has been on the list. No weather is asked for an airport with no flight ahead, so the rows cost nothing.

**2026-12-24, after Task 21's fetch, and the two pieces built beside it.**

45. **Task 24's script and the stage check of 42 were built while the past weather was fetched**, out of the plan's order: neither reads anything of Tasks 21 to 23.
46. **The fetch took about two hours, not one:** the service answered in a little under two seconds a call. No night failed; one airport did not answer on one night. No lower limits for impossible values were added (24): 4,448 real replies hold none that needs them.
47. **The night's stage check** compares what the built site shows (a start, a half passed) with the recipe and the verdicts, and also stops when the build did not follow a verdict stored before it, a pass or a fail: such a site would say "not decided yet" of a test that is over. By hand, `python -m timeline.check` refuses a site that shows a start when the live recipe has none, or none when it has one; `publish.sh`'s own marker did not see it. The start's date is not compared.
48. **The made-up pages** (Task 24) show more than the plan's 73 states: a half that fails on one part alone, the likeliest fail, and 73 fixed cases for the flight page's lines, so that every approved form is read whatever the day's data holds. No folder they are in can be uploaded by `publish.sh`. The script grew past what the task asked (it says when each line stands, puts them in the page's order and cuts what was already read), so that the reading can be done once and in one sitting. On a phone, the bad-weather line got space under it (`style.css`).

**2026-12-24, during Task 22.**

49. **The bad-weather limits stand at gusts of 60 km/h, visibility under 400 metres and 1 cm of snow**, my call for now: they can move until the tag. The count stopped where its rule says I decide: visibility had moved three times and four airports were still above 1 in 5. Grenoble's eight flights fall on two foggy days; without Grenoble the count takes the same three steps to the same end. A step more, to 200 metres, would leave only Grenoble above, and flag 3.5% of the flights at the airports counted, Ben Gurion aside, instead of 5.3%. The tests that spelled out the old limit now hold limits of their own, so that the recipe's can move.

**2026-12-24, during Task 23.**

50. **The weights are 20 for the airline and 10 for the number for delays, 500 and 200 for cancellations**, accepted by me that day. 500 is the highest value the design tries, so I was asked whether to go on, and did; the range was not widened after a result had been seen. With weights this large a cancellation's chance rests mostly on its airline and on all flights: a number's own history leads only from 200 closed flights, and the longest that day held 59 flights that flew. For delays the lead over the blend is small, as the design expected.

**2026-12-25, Task 24's reading.**

51. **I read one section of the made-up pages, not all of them**: "The test of the new version" as it stands while both halves are undecided, which is what the site says from the start of the test until the first verdict. It is fine as it is. The pages for the verdicts I skipped, so on a decision night a page goes live that I have not read as a whole. I had approved its sentences on 2026-12-24, and the page code is not among the files the tag holds, so a sentence that reads badly can be changed the next day without a new version.
52. **The script that made those pages, and its tests, are removed before the merge**, my call, once the reading was done: about 1,800 lines and 61 planted bugs that every push would have run. The files table and Task 24 name them as they were built; the last commit that holds them is 6ffb75c. What they changed on the site stays: the space under the bad-weather line on a phone (`style.css`).

**2026-12-25, after the two fresh-eyes reviews of Task 25** (Fable; neither found a fault in the code).

53. **What the reviews changed.** Tests now hold the learned values, that the weather is still fetched for a half that failed and had kept it, and that nothing in `src/timeline/` reads a clock, a random number or the network. The held test file has its own copies of its helpers. A site built by hand refuses to take a verdict, which only the night may do. Task 26 gained two looks at the rehearsal's files.
54. **The design says two things more about the weights**: how far the big airlines' expected cancellations stand above what happened at 500 and 200, and that one day of mass cancellations by other airlines, made up on the record of 15 November, raises them about threefold. Such a day never leaves the record; it is only thinned out as the record grows.
55. **The limits are final and the weights stay**, my calls of that day. The limits no longer wait for the tag (49), since the review had set the delays beside them. I kept 500 and 200 knowing what 54 says: they won by the rule set beforehand, and they reach a page only by passing the test.
56. **"No count leaks" is about the flights the test scores.** It says that nothing states how a half's two chances compare before its decision night; the design all the same prints the delay half's learning scores, over flights from before the test. For cancellations nothing is printed.

**2026-12-25, the rehearsal's first night.**

57. **The nightly weather fetch asks for one airport at a time and has five minutes**, my yes of that day; it had eight at once and 90 seconds. On its first night in AWS 5 of 77 airports arrived and the service then refused: "Too many concurrent requests". Its public code runs one request at once for an address and refuses an address with more than five running or waiting. The plan had set eight after reading the limits by the minute, the hour and the day alone. That night's site and chances were published and stored as they should be; its weather file, with five airports, stays as it is. The five clean nights are counted from the first night after the fix.

## Questions for the owner

1. **Should the new steps run for some nights before the rules are frozen?** Recommended: yes, until five nights in a row are clean, whatever that takes. It costs about a quarter of a cent a night and moves the start by those nights. Without it the first real night is also the first time AWS calls the weather service and writes a chance file, and a fault then found in a held file costs a whole version. During those nights "How this works" still says "The site doesn't look at the weather or the news": true of every chance it shows, though the site is already fetching weather. If you would rather change it first, W-how-8's first line names no tag and can go live with M4. If you say no to the rehearsal, Task 26 shrinks to its deploy, drill, dry run and proof.
2. **Where do the airports' positions come from?** Recommended: OurAirports, if its page says public domain when you read it. If it does not: Wikidata.
3. **Which stored chance counts when the last night before the 24-hour point gave none?** This happens when a day turns DELAYED, or marked cancelled and later put back. Recommended: the last night decides, and the flight is not scored. The other reading takes the night before's chance, 48 to 72 hours old. It must be settled before the tag.
4. **Five merges, or one at the end?** Recommended: five. No page changes before the start whichever is deployed, each is read in a size a person can read, and finished work shows on GitHub as it is done.
5. **The words document's eight questions** come before Task 13. The one that changes code is its first, who leads a "Worked out from" line. Recommended there and here: the part that is half or more, else the mix form; "mostly" would otherwise stand over a part that is a third of the chance.

The owner's answers go beneath, dated.

**2026-12-23:** the plan is approved as written, its recommended answers to 1 to 4 with it, to be built with a fresh agent for each task, a review after each and a whole-branch review at the end. Under 2, the source still waits for the owner's own reading of its licence (Task 20). Under 5, the words stay a draft until the owner has read them aloud: that stop, before Task 13, stands.

**2026-12-24:** the words are approved as written, with the recommended answers to seven of their eight questions, so the stop before Task 13 is passed. The seventh question, the owner's own reading of data.gov.il's terms, stays with Task 22. The first merge (M1) is on `main` (1ee33c3).
