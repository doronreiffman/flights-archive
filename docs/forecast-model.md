# The forecast model (q28)

Grade: it runs unattended every night and shows public figures, so it gets tested code, a mutation check (the code is broken on purpose and a test must fail) and a fresh review before it ships. It stays small and cheap: nothing beyond the decisions below is built.

Cost: about 19 cents a month added at list price, about 40 cents a year on ("Cost"). No new stack, function, schedule or dependency.

Status: a design, approved by me on 2026-12-23. Written that day by an agent (Fable 5.2) to my decisions of that day and reviewed the same day by a fresh one (Opus 5.6), then by a second outside reader whose findings another agent (Fable 5.2) checked. What held up is folded in, with my answers to the questions the reviews left. Both halves, their test, decision night and their pages are built; the weights were learned on 2026-12-24 ("What is learned, and when"). Until the start of the test no page changes. "(designer's call)" marks what the design chose by itself.

Data: flights from the Israel Airports Authority, published on data.gov.il (dataset `flydata`); weather from Open-Meteo. Counts are of archived boards, not official figures. (M) marks a count made for this design on model build `20261210T074913Z-6beddde9` ("Sources").

"Will It Fly?" gives each flight a chance that it is cancelled and a chance that it is delayed an hour or more. Both come today from the blend ([flight-lookup.md](flight-lookup.md), "The blend"), whose weights, 14 and 100, were never tested. This is the tested model for the same slot.

## Decided by me

On 2026-12-23 unless dated.

1. **Shape** (2026-11-17): partial pooling. A flight's own record counts for more as it grows; until then it leans on its airline's record, then the airport's. The airport's time-left curve stays. It is tested on flights it has not seen.
2. **No sign.** The four frozen signs (S1 to S4, [flight-lookup.md](flight-lookup.md), "Signs") stay out until the frozen record's test has finished. Until then nothing computes, fits on or shows a sign's relation to cancellations or delays. A sign that passes may join a later version.
3. **Delays first.** The delay half ships alone; the cancellation chance stays on the blend until its model passes.
4. **Frozen before scored.** The recipe is frozen as tagged code and scored only on flights first listed after the freeze.
5. **The bar**: the predicted total fits what happened; the average error is lower than the blend's; the riskiest tenth holds at least as many cancellations (or delays) as the blend's. The page says when the lead could still be luck.
6. **Weather.** Open-Meteo is the second data source, for one factor: bad weather forecast at either airport. data.gov.il stays the only source of flights.
7. **A public accuracy record** on "How this works", by band of chance, for the blend and the model, from decision day whether the model wins or loses, updated nightly.

After the reviews, the same day:

8. **The 200 cancellations** are counted only among flights first listed after the model's own start.
9. **One freeze for both halves**, on one day. Delays still ship first and alone. The cancellation half does not wait for the delay result, and cannot learn from it.
10. **Part 1 of the bar is also met** when the model's total is nearer to what happened than the blend's.
11. **The site switches by itself** on decision night, with every outcome's words approved before the freeze and one email to me: an exception to my rule that an email asks something of me.
12. **The cancellation records hold closed flights only**; the delay records count a flight once it has flown. A page's "Worked out from" counts may then be smaller than its "so far" counts, and say what they count, which changes my call of 2026-11-17 that the two agree.
13. **The weather must earn its place.** The model is scored with it and without it, and keeps it only if it helps. A page mentions bad weather only when it raised the chance.
14. **The level** (step 4 of the formula) is in.
15. **The time of day** waits for the delay half's next version.

## The formula

For a delay of an hour or more:

1. Start from all departures at Ben Gurion, or all arrivals: the share that was delayed.
2. Take the airline's own share in that direction, pulled towards step 1 as if the airline had A more flights at step 1's rate.
3. Take the flight number's own share, pulled towards step 2 as if the number had N more flights at step 2's rate.
4. Multiply by the level: one number for all flights, so that together they add up to what happened.
5. Multiply by the weather figure.

For a cancellation: steps 1 to 3 over both directions, counting cancelled flights; then the airport's time-left curve as the blend applies it (the frozen table's row for the time left, over the rate for all flights); then the level and the weather figure of that half.

In symbols, with k of n flights for the number (f), its airline (a) and the airport (0): r_0 = k_0 / n_0; r_a = (k_a + A × r_0) / (n_a + A); r_f = (k_f + N × r_a) / (n_f + N). The delay chance is r_f × m × w; the cancellation chance is r_f × r_h / r_0 × m × w, with r_h the row's rate, m the level and w the weather figure. A chance is held at 95% at most. With no closed flight to start from, or no cancelled one for the curve, there is no chance.

It is the blend's formula with five changes: A and N are learned, a cancellation record counts closed flights only, the airline's delay record is by direction, the level, and the weather. Flights, results and airlines are the frozen counting's (C1, C2, C8), read and not changed. A delay is the blend's reading, among flights that flew.

**Which flights a record holds** (decision 12). For cancellations, a flight once it is closed: 48 hours past its scheduled time, with a known result (C4). The blend counts a flight as soon as its ending is known, so one marked cancelled yesterday, or still ahead, is already in its counts (`known` in `src/timeline/blend.py`). The model waits: such flights are what signs S2 and S3 read, and counting them early leans a rate high.

For delays, a flight once the list has shown it departed or landed, as the blend counts it; the airport's share in step 1 stays on closed flights, as the blend's does. The reasons for waiting are about cancelled flights. As each night stood on the model of 10 December, at the blend's weights and without level or weather, the delay formula scored slightly worse than the blend with the wait and slightly better without it, in each of four overlapping stretches of days. Only one of those eight gaps was clear of luck (M). So the delay half's gain over the blend may well be small.

## What is learned, and when

**Once, before the tag: the weights A and N**, one pair for each half (designer's call). Each past flight in the 24-hour row gets the chance the formula without the level and the weather would have given it on the last night before its 24-hour point, from the records as they stood then. The Brier score, the average squared gap between a chance and what happened (1 or 0), is taken over them; lower is better. Each weight is tried at 5, 10, 20, 50, 100, 200 and 500, and the pair with the lowest score wins (on a tie, the larger). The blend's own formula is scored beside the winner on the same nights. If 5 or 500 wins, or the winner is not ahead of the blend, I am told before the tag. The cancellation half's scores stay out of the repository until the frozen record's gate. The winning pair is written into the tagged code and stays for the whole version, so a chance never moves overnight because a weight did.

Learned on 2026-12-24, on the lists up to 01:32 UTC that day, and accepted by me: for delays 20 for the airline and 10 for the number; for cancellations 500 and 200. The delay pair's score was 0.070309 and the blend's 0.070474, over 17,300 flights from the records of 53 nights. That lead is small enough to be luck: over nights drawn again at random it runs from 0.00004 behind to 0.00038 ahead (95%), and it was ahead on 34 of the 53. None of those flights was already an hour late on its night's list. For cancellations 500 is the highest value tried. I was told, as the rule asks, and went on.

**Every night, from that night's data model:**

- **The counts** in every record, and the time-left curve (the frozen table's rows).
- **The level** (decision 14). One number for each half: over all past flights of the 24-hour row, the delayed ones (cancelled, for that half), over the number the formula expects before steps 4 and 5, each flight by its lead number. Without it the sum comes out too low: on the model of 15 November 2026, 48 cancelled where 39 were expected; for delays 1,014 against 960 (M). Most of it is step 2, where small airlines that cancel often are pulled down and big ones keep their own rate. The shortfall would otherwise sit in the "no bad weather" number and pass for weather.
  - *Its limit.* It raises every flight alike, so it overshoots where the shortfall is not. On the 15 November model it put airlines with 100 flights or more at 33 expected against 28, and the rest at 15 against 20 (M): 48 flights, too few to build more on. A starting rate that weighs airlines more evenly was tried and still leaves the row 12% short (M).
  - *At the learned weights* the same model puts airlines with 100 flights or more at 34 expected against 28, and the rest at 14 against 20. The three biggest, half the row's flights, stand at 20 against 9: they cancel earlier than the one time-left curve says, and a weight of 500 pulls them up towards all flights (M).
  - *A day of mass cancellations stays in the record.* No flight weighs less for being old, so such a day is only thinned out as the record grows. On the same model, a made-up day on which every flight of the 49 smaller airlines was cancelled in its last 24 hours took the three biggest airlines from 19.8 expected in the row to 61.5, though none of their flights was touched. At the blend's weights the same day takes them from 16.0 to 29.2 (M).
- **The weather figure**: two numbers, each "happened over expected". Among past flights of the 24-hour row flagged yes: the delayed ones (cancelled, for that half), over the number the formula expects with the level and without weather, with 10 added to each side so that a thin record stays near 1. The same among flights flagged no. An unknown flag takes 1.
  - Neither number goes below 0.5 or above 2. One bad day could otherwise set it: 6 December had 149 delayed flights where about 37 were expected (M).
  - A past flight's flag is read from the run of the last night before its 24-hour point. The run is 38 to 62 hours old by the time a scored flight is due. A flag read two or three days ahead is less sure and takes the same number.

"Expected", for the level and the weather, uses tonight's records, the ones the chance itself uses. With the records as they stood back then, the late-November rise in delays would read as a lasting one: 1.36 times expected, against 1.06 with tonight's (M, delays, at the blend's weights).

**What the model may learn from** (designer's call): every flight its records hold in that night's model, back to the first board of 27 October 2026, flights from before the freeze and scored flights included; and the stored weather replies. Never anything later than that night's last board, a cancelled flight not yet closed, a sign, or the stored chance files, which are for scoring only.

## Bad weather: the one new factor

**The source.** Open-Meteo's Single Runs API returns one run of a weather model, chosen by its start time. The model is ECMWF's 9 km one (IFS HRES), whose runs are kept from March 2024 (designer's call). Each night the job asks for the 12:00 UTC run of the day before the newest board, for every airport with a flight ahead: gusts, visibility and snowfall by the hour. The raw reply is stored once. A past night's run can be asked for later by the same start time, so the model learns from the forecast the nightly job had, never a fresher one. Before the tag, each night since 27 October 2026 is fetched that way, on my go. If those runs are gone, the figure learns from the nights on file.

**Bad weather** (designer's call). In the hour the plane is due at an airport, the one before or the one after, the run shows gusts of 60 km/h or more, visibility under 400 metres (1,000 before the count below), or 1 cm of snow or more over the three. At Ben Gurion the due time is the scheduled time. At the other airport it is that time plus (a departure) or minus (an arrival) a flight time: the distance at 800 km/h, plus half an hour. The flag is yes when either airport shows bad weather, no when both were read and neither does, unknown otherwise. A weather value below 0 or above 1,000,000 is read as missing.

**The limits must mean bad, not cold.** More than a third of closed flights go to or come from countries with cold winters (M), where a trace of snow is an ordinary day. So after the past runs are fetched and before the tag, the share of its flights that each airport flags itself is counted, with no outcome beside it, for every airport with 20 flights or more. If one is above 1 in 5, the limit that flags most there goes up a step for all (10 km/h more, 200 metres less, 1 cm more), and the count is run again. The airport with the highest share goes first. No limit moves more than three steps: if an airport is still above 1 in 5 then, I am told. The count was run on 2026-12-24, on 18,591 flights and the forecasts of 58 nights. Visibility moved its three steps, from 1,000 metres to 400; gusts and snow did not move. Four airports were still above 1 in 5: Grenoble (8 of 20 flights), San Francisco (12 of 47), Geneva (11 of 46) and Venice (18 of 78). On my call that day the limits stand where the rule ended, and on 2026-12-25 I made them final: a review had by then set the delays beside them, so a later move would be a choice made after seeing results.

**Positions.** The airport's list gives none. A table in the repository holds each airport's latitude and longitude (106 today, M) and Ben Gurion's, filled once from a public list the file names: OurAirports, released to the public domain, on 2026-12-24. On my call that day it holds every airport the list calls large and every medium one with scheduled flights, 3,264 in all, so that nearly any route added during a test has its weather too. Its small airports are not in it; none was on Ben Gurion's list that day. One of the list's codes is left out, UUB, used for one flight: it is another name of Moscow's ZIA. A missing airport reads unknown and is named in the night's summary.

**A calm winter.** Until a half's flights flagged yes clear C8's floor (for delays 10 delayed flights, for cancellations 10 cancelled ones, from 5 airlines and 5 days), its two weather numbers are 1 and no page mentions the weather. The model is then the records and the level alone and is tested as such: the floor is part of the recipe.

## Factors kept, and left out

Chosen by reasoning (designer's call where no decision is named). After they were chosen, a review set the hour of day and the day of the week beside delays; what it found is in the table.

| Factor | Ruling | Why |
|---|---|---|
| The flight number's own record | Kept | Decision 1. |
| Its airline's record | Kept | Decision 1. By direction for delays: 10.2% of departures and 6.1% of arrivals were delayed (M). |
| All flights at Ben Gurion | Kept | Decision 1. |
| Time left | Kept, cancellations only | Delays are flat across it; the build stops if that changes (`flat_delays`). |
| Bad weather forecast | Kept | Decision 6. |
| The other end's airport | Out | Nearly every number flies one route (all but 47 of 1,261, M), so a long record holds it. A short one leans on its airline, whatever the route. |
| Hour of day | Out, for now | Decision 15. A long record holds its number's hour; a short one does not: departures from 16:00 to 20:00 ran about one and a half times what the formula expected, set against all departures (M). A figure for it lowered the average delay error a little and did not improve the riskiest tenth (M). |
| Day of week | Out | Six or seven of each in the record, and bad days come in runs. |
| Terminal, desks, how many numbers it is sold under | Out | They follow the flight number: all but 7 of 1,261 kept one terminal (M). |
| Status, expected time or a retime on the list now | Out | A day already showing DELAYED has no delay chance. A retime known a day ahead is rare (80 of 12,394 flights, M). Anything fresher needs the list as it is now; pages are built nightly. |
| Season, holidays | Out | The record is about two months long. |
| Trouble at the airport or airline that day or week | Out | Its airline part is S3, which reads cancelled listings. No record holds one sooner than 48 hours after its time, and a delay record holds only flights that flew. |
| The matching inbound flight | Out | Cancelled: S1. Late: needs the list as it is now. |
| The number's previous flight | Out | S2. |
| Added late to the list | Out | S4. No input reads when a flight was first listed. |

**The flight's own record and S2.** Every flight in the pooled record weighs the same: no term for the latest, no weight for recency, and none may be added. In the cancellation half the two overlap when a number's previous flight was three to four days or more before, about 1 flight in 9 (M): that flight is in the record, as one among all. Taking it out would take out the flight's own record, which decision 1 requires.

The new files import nothing from `timeline.record`, where the signs live, and a test holds that.

## As it stood then

Every input must be what the nightly build knew when it made the page. Three rules see to that, and tests must show each.

1. **One calculation.** A night's chances are worked out once, inside the nightly site build, from that night's model (its newest board is from about 01:30 UTC) and the stored weather. The pages and the stored copy come from the same result.
2. **Stored before shown.** Before the first page is uploaded, the night writes its chance file to the publisher's private bucket: one row for each flight number and day ahead (about 1,400, M), with the data model's own `flight_id`, by which it is matched later, the blend's chance and the model's, with and without the weather figure, for every stretch still ahead, the 24-hour one included, and their inputs; and once for the night the model build, the board time and the commit. It is written once (`If-None-Match`; the role cannot delete). If it cannot be written, the night stops and yesterday's site stays.
3. **Scored from the file.** The test and the accuracy table read a flight's chances from the stored files and nowhere else. Only the outcome comes from a later model.

The weights are learned from rebuilt nights: what the list had shown by 01:30 UTC of each, the file taken as written at 02:05 UTC, so that learning and scoring pick the same night. After a slow weather fetch the real file can come a minute or two later. The few flights whose 24-hour point falls in between then read another night's weather in the learning; nothing else changes. The rebuild is not exact, since which numbers make one flight, and a late change of result, are read at the end ([flight-lookup.md](flight-lookup.md), "The record", condition 3). That can make the fit worse. It cannot flatter the score, because every scored chance was stored before its outcome existed.

## The test

**The freeze.** The recipe is the code for everything above with its weights and limits, the scoring below, and the blend's two chance rules. A tag (a name fixed to one commit) is pushed on my go. The start, written into the tagged code, is the first Israel midnight after the push, as for `record-v1`; the push starts a public test run that GitHub dates. The plan lists the recipe's files, the whole of `blend.py` among them, and a test holds them to the tag for as long as that version is scored or shown. A new version of one half lives in files of its own. The files with page words (`display.py`, `words.py`, `views.py`) stay free to change: only the rules the recipe uses, `display.label`, `display.delayed_an_hour` and `views.page_flight` (which airline a page takes), are held, by their results on a small made-up model kept with the tests, so the public test run checks them. The airports' table is part of the recipe: an airport it does not hold reads unknown until the next version. The weather fetch is not: it may be repaired during a test, since what a night stored is what counts. Both halves share the tag and the start (decision 9), so both are built, and both halves' words approved, before it.

A change to the data model's code during a test is the frozen record's housekeeping ([flight-lookup.md](flight-lookup.md), "The record", condition 2) and needs its proof. One is due: [nightly-model.md](nightly-model.md) puts the night the model build's disk is full at late May 2027.

**Scored flights.** A flight is scored when all of these hold:

- Each of its numbers was first listed at or after the start.
- It is in the 24-hour row of the frozen counting (C6): still listed, and not cancelled, 24 hours before the scheduled time shown then.
- It is closed with a known result. For delays, it flew.
- A chance file written at least 24 hours before that scheduled time gave it a chance from both the blend and the model. The newest such file counts, read for the 24-hour row and the flight's lead number (C8).

So what is scored is the chance worked out and stored 24 to 48 hours ahead (half of them more than 35, M), up to 72 after a night with no file, which the page of the flight's lead number showed unless that night's upload failed or a hand upload replaced it. A day already showing DELAYED had no delay chance and is not scored for delays.

**The three parts**, for cancellations. For delays, read "delayed" for "cancelled". Figures are compared after rounding to 12 significant digits, so equal means equal as stored.

1. **The total fits.** For each flight take what happened (1 or 0) minus the model's chance. The sum must lie within two standard errors of zero, or be nearer to zero than the same sum for the blend, whichever side each is on; equal does not count (decision 10). "How this works" says which of the two it was. A standard error says how far a figure wanders by luck. It is the frozen record's formula for a mean (`_se_of_mean` in `src/timeline/rates.py`) on these gaps, times the number of flights. It is worked out with flights grouped by airline and week, and again by Israel day, which allows for bad weeks and bad days; the larger is used.
2. **Lower average error.** The model's Brier score is lower than the blend's on the same flights. Equal fails.
3. **The riskiest tenth.** Rank the scored flights by the model's chance and take the top tenth, rounded up. Count its cancelled flights. Do the same by the blend's chance. The model's count must be at least the blend's. Flights tied at the cut share the places left, each counting as that fraction.

**The weather goes first** (decision 13). On decision night the model is scored with the weather figure and without it, on the same flights. If the average error with it is lower, the model is the one with it. If it is equal or higher, the model is the one without it, and for that half no page mentions the weather. Once both halves have dropped it, the fetch ends. "How this works" gives both scores either way. A figure that stayed at 1 for every scored flight ("A calm winter") scores equal, so it stays off. The three parts are then read for whichever the model is. This is a filter, not proof: on the December record a made-up flag with no meaning still scored better in 5% to 32% of trials, less often the stronger its effect (M).

**The luck sentence.** For each flight take the blend's squared gap minus the model's. The mean gets a range of two of the same standard errors either side. When the range includes zero, "How this works" says the lead could still be luck (designer's call: a flight page carries no range).

**When each half is decided.** Times here are the scheduled time shown at the 24-hour point, as the gate's are. Days here are 24 hours. The delay test closes at the first such time that is at least 42 days after the start and by which 1,000 scored flights were delayed. The cancellation test: 60 days, and 200 scored flights cancelled. The verdict waits while any flight first listed at or after the start, with such a time at or before the close, is not yet closed. It reads no flight after the close, so the night it runs does not change it.

**Why 42 days and 1,000** (designer's call). In the 24-hour row (M), 1,014 of 12,394 flights that flew over 41 days were delayed. But they come in bad days: 6 December held 149 of them, and five days held a third. The grouped error is 4.3 times the textbook one, against 2.07 for cancellations (C8). So 1,000 delays carry the information of about 54 independent ones, where 200 cancellations carry about 47. In a calm month, at 19 to 20 delays a day (M), 1,000 take about 55 days from the start, the first three nearly empty; a stormy month is quicker. Part 1 then lets the total be off by about a quarter either way.

**How long 200 cancellations take** is not known. The gate's estimate for the same count, about 56 days, was made in November from two weeks of data. The counts the site itself shows since then point to more than twice that.

**Decision night** (decision 11). On the first night the test has closed, the build takes the verdict and the site follows it that night. The verdict is stored before the upload, as the chance file is, and every later night follows the stored one, as for the record. The email goes after the upload, and a marker is written once it was accepted; a night that finds a verdict and no marker sends it. A failed send does not fail the night. A dry run works the verdict out and stores nothing. On a pass the model's chance takes the slot; on a fail the blend keeps it. "How this works" gives the three results and the table either way.

**Trying again without fishing.** A failed version is finished: more flights never reopen it. A new version is a new tag, with its reason written into this document first, a new start, the same bar, and only flights first listed after that start. One version of each half is under test at a time, measured against whatever holds the slot then. Nothing computes the comparison before decision night: no summary line, no log line, no script. A version withdrawn early is listed as withdrawn, and every version's result stays on "How this works".

**What the bar cannot do.** A model no better than the blend can still pass: part 2 alone is then near a coin toss, and one that only sits a little higher everywhere passes if the blend runs low. A model that is a little better can fail, since the riskiest tenth turns on a few flights. One stormy week can throw any total off: on the kept model's 24-hour row the same formula, at the blend's weights and without level or weather, was 54 delays under what happened to 30 November and 267 under by 8 December, past the limit of 256 (M). Part 1 may then pass by being nearer than the blend's, the better of two poor totals. No day is left out, because choosing days after seeing them is fishing.

## The public accuracy record

One table for each half, on "How this works", from that half's decision night.

- **Rows:** under 1%, 1 to 2%, 2 to 5%, 5 to 10%, 10 to 20%, 20 to 50%, 50% or more. A chance on an edge goes to the band above.
- **Columns**, for the blend and for the model: the flights given a chance in the band, and how many of them were cancelled (or delayed). A band's share is printed only when 10 or more were.
- **Over it:** the test's dates, the three results and, when it applies, the luck sentence, which names whichever was ahead. These are decision night's and never change. The table's own line says up to when its flights are counted, and moves with it.
- It covers scored flights only and grows nightly. The blend goes on being worked out and stored after a pass, and the model after a fail.

**What it must not give away.**

- *A sign.* Nothing is split by a sign. The count of unscored flights is not printed: most were listed late, which is S4's ground.
- *The frozen record's running count.* The delay table counts only flights that flew, so it holds no cancelled flight. The cancellation table first appears on that half's decision night, which cannot come before the gate: scored flights are a part of the record's counted flights, so 200 of them cancelled, 60 days after a later start, means the gate's days and count were reached earlier. No code reads the record to know this.
- *Through the alerts.* A night's summary leaves AWS for healthchecks.io. For the cancellation half it says "not decided" or the verdict, with no count, as the record's summary does.

## What the traveller reads

The exact words are mine to approve. What must be said on a flight page, in lines that pass my reading test, with no range and no odds word but "chance":

1. The chance, in the same slot and form ("about 8%", "under 1%").
2. What it was worked out from: whose history leads, by the learned weights and no longer by 14 and 100, and how many flights were counted. The cancellation line counts closed flights, so it gives that count and says up to when. The delay line gives the flights that flew, and says so; when the airline leads, that is the airline's departures or its arrivals, fewer than its "so far" count.
3. From the night a half ships, each chance has a "Worked out from" line of its own, for good, because the halves have different weights and count different flights (designer's call). Nothing claims the weather, or the tested version, for a chance that still comes from the blend.
4. Bad weather, only when the model holds the figure, the flag is yes, the yes number is above 1 and above the no number, and the chance came out higher for it in every stretch the day shows: that it is expected, at which airport, and that it raised the chance. Otherwise nothing about the weather. The line belongs to its day and moves with it.
5. Open-Meteo's credit, as a link, on every page where a chance used its data. Once the figure is on, a flag of no uses it too, so that is nearly every flight page. "How this works" also links the licence and says the data were changed.

The upload check refuses the word "forecast" on a traveller's page (`ODDS_WORDS` in `src/timeline/check.py`): the words avoid it.

On "How this works": the model part by part, with the weights and tonight's level and weather numbers; what bad weather means; that the recipe was fixed, in public, before the flights it was judged on; the results, the luck sentence and the table.

"How this works" keeps its sentence that a storm, a strike or a security closure is when these numbers are most wrong: a strike or a closure is in no input, and a bad storm is rated as an average one.

Before the tag, pages were built from made-up verdicts, for each half: a pass, a pass by the nearer total, and a fail, each with and without the luck sentence, with the weather used and not used, and with the other half undecided, passed and failed; and the page while both are undecided. I read the last of these on 2026-12-25, its section on the test, and left the rest: their sentences were approved the day before, and a page's words can change during a test without a new version.

## Where it runs

**Inside the nightly site publish, at 02:00 UTC** (designer's call). The site build already works out the blend there, and a function of its own would be one more stack to keep. A night gains three steps:

1. Before the build: fetch the weather run, store the raw reply once, and read the stored weather and chance files. The whole fetch has 5 minutes and each call 10 seconds, one airport at a time: the service runs one request at once for an address, and refuses an address with more than five running or waiting (its public code, read 2026-12-25). What has not arrived by then reads unknown.
2. In the build: work out every chance and, after a decision night, the table. The new files sit beside `blend.py` and are not part of the frozen record. They call the frozen modules as the blend does, and wrap or patch nothing.
3. Before the upload: write the night's chance file.

**The files.** A weather file is named by its run and written once, gzipped. A night that finds its run stored reads it and fetches nothing. Otherwise it fetches, and stores what arrived, even if that is nothing. A chance file is named by the second it was written, so a second run the same day adds one. A dry run reads the weather file if the run is stored and fetches nothing. It writes no chance file and no verdict, and its list names the input files it read.

**The same input still gives the same pages.** The input is now the data model and one folder with the weather, chance and verdict files. The proof script (`scripts/publish_check.py`) fetches that folder too. A hand upload uses the last published data model and its files.

Against today's function (900 s, 3,008 MB), a night takes 27 to 43 s and 580 to 643 MB by AWS's count. The weather is estimated to add about 150 s (77 calls on 2026-12-25, one at a time, about 2 s each as on the Mac), the rest a few seconds. The chance files are read one at a time and only the scored rows are kept. No new dependency: Python's own library does it all. A test holds the publisher's code to import no HTTP library (`tests/test_publisher_handler.py`). The weather fetch is the one exception, in a module of its own that the test names; the test goes on refusing any mention of data.gov.il or iaa.gov.il. The publisher's role gains read and write on two prefixes of its private bucket. The code writes each file once, and the role still cannot delete. No other stack changes.

When something fails:

- **The weather cannot be fetched.** The night goes on. Flags read unknown, the page has no weather words, and the summary says so. A refusal is not retried or worked around, and no further call is made that night. A night has failed for weather when Ben Gurion's reply, or more than half of the others', did not arrive. The third in a row fails the night's check, after the site is published and the state written, so it cannot stay broken unseen. One known risk: the free service limits calls by address, and AWS functions share theirs with others. The first night in AWS, 2026-12-25, was refused for a reason of our own: the job asked for eight airports at once. Five arrived. It has asked for one at a time since the fix of that day.
- **The model's code fails, or a stored file cannot be read or written.** The night fails before the first upload, with the alert, as every fault in that function does. Yesterday's site stays and says how old it is.
- **The data model missed a night.** "Unchanged", as today, and no chance file. A flight is scored from the newest file there is. One missed night loses almost no scored flight, since two nights fall between a usual first listing and the 24-hour point; two in a row do.

## Cost

AWS's list prices for il-central-1 as [nightly-site.md](nightly-site.md), "Cost", recorded them on 2026-12-10; not read again, so UNVERIFIED. Run lengths are assumed.

- Lambda, the function's run time: about 150 s more a night at $0.0000411 a second is $0.185 a month; at about 320 s a year on, the scoring included, $0.395.
- Storage (Amazon S3): 2 writes and 2 listings a night, and about 730 reads a night a year on: under $0.001 a month now, about $0.01 then. The files, gzipped, about 80 MB after a year: $0.002.
- Open-Meteo: $0, free for a site with no ads or subscriptions, under 10,000 calls a day, 5,000 an hour and 600 a minute; both fetches ask for one airport at a time and stay under them. Ads or a subscription would end that.
- healthchecks.io, email, schedule: nothing new.

## Changes to other documents

Each needs my words or my reading first.

- [terms.md](terms.md): the clause 4 reading gains a chance that also rests on a weather forecast, with the credit. Its privacy line says the list is cross-referenced "with nothing", which stops being true as written.
- [nightly-site.md](nightly-site.md): "data.gov.il is the only source", "the same model gives the same bytes", and the rule on emails (decision 11). A night can now fail after the site is published (the third without weather).
- [flight-lookup.md](flight-lookup.md), "Words", "Tests and checks" and "Left to the builder": the "so far" line and the "Worked out from" line no longer rest on one count (decision 12).
- "How this works" (`src/timeline/views.py`): the blend's section, and every sentence that says a chance rests on three histories, on the saved lists alone, on 14 and 100, on nothing about the weather, or on code outside any freeze; that a flight's page does not wait two days; and that the same data gives the same pages.
- "What the numbers mean" (`src/timeline/words.py`): "This is a simple first version. A fuller one… is on the way". The night's check on sentence 3 (`src/timeline/sentences.py`), which rests on the 14. [publishing.md](publishing.md) and [operations.md](operations.md), where they describe the build's one input.
- The upload check (`src/timeline/check.py`): a "Worked out from" line for each chance shown, and Open-Meteo's credit wherever a chance used its data.
- The footer on every page, "estimates from past flights", which the upload check requires.

## Suggested, not in scope

- The accuracy table at other distances (two days, six hours), from the same stored files.
- Thunderstorms in the bad-weather rule.
- A re-test after a pass that hands the slot back to the blend by itself.
- Object Lock on the chance files, or publishing them so that a reader could score the model.

## Unverified

- How long Open-Meteo keeps its archived runs. On 2026-12-24 the 58 runs of 27 October to 23 December 2026 were all there: 4,448 of 4,449 calls, for 66 to 87 airports a night, came back with gusts, visibility and snowfall for 120 hours, only the first hour of gusts and snowfall empty; one airport did not answer on one night. The highest gust was 127 km/h, the most snow in an hour 4 cm, and no value looked like a filler. The fallback, dynamical.org's GFS archive, has no gusts or visibility by an agent's reading, so it could not carry this rule.
- Which hours a value covers: Open-Meteo's ECMWF page calls its gusts the most in the 3 hours before.
- The bad-weather numbers (60 km/h, 400 metres, 1 cm, 800 km/h, half an hour, 1 flight in 5) are round figures, checked against no source. The first three passed through the count of 2026-12-24, which says how often each airport is flagged, not what such weather does to its flights.
- The added seconds, memory and file sizes are estimates. "About 54" independent delays assumes later weeks bunch as these 41 days did.

## Sources

Read on 2026-12-23: the documents linked above; [will-it-fly-plan.md](will-it-fly-plan.md) ("Back-test record"), [nightly-record.md](nightly-record.md), [data-model.md](data-model.md) and [site-redesign.md](site-redesign.md); the code under `src/timeline/` and `src/publisher/`; the three nightly stacks' templates; Open-Meteo's pages for the Previous Runs, Single Runs and ECMWF APIs, its terms, licence and pricing.

Counts (M): scripts kept outside the repository, run on a copy of that model build (boards to 2026-12-10 07:46:45 UTC), or for the cancellation figures on the build of 15 November 2026, with the project's own `load`, `counting`, `rates` and `blend` functions. They learn nothing and read no sign. Where they need weights, they use the blend's 14 and 100.
