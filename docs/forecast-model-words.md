# The forecast model's words (q28)

Status: approved by me on 2026-12-24, with my answers to its questions at the end. Written 2026-12-23 by an agent (Opus 5.6) and reviewed the same day by a fresh one; what held up is folded in. The email, the pages' words and the upload check are built; nothing here is on the site yet. It holds the words for the design in [forecast-model.md](forecast-model.md). The build plan's tasks and tests quote them by id.

Grade: the site's own. Every page line is written to my test: a 60-year-old reads it aloud without pausing. Every page line below was run, with sample values in its slots, through `scan` in `src/timeline/check.py` as it stands: no hit.

## How to read this

**From when a line is true.**
- **P**: once the page words are approved and deployed, and the tag is pushed. The lines name the tag and its start, so the push comes first.
- **D**: from the delay half's decision night. **C**: from the cancellation half's. "D or C": from whichever comes first.
- **M**: at the merge (documents and code comments).

**Two names, on "How this works" only.** "The first version" is the blend. "The new version" is the model. A flight page names neither, so it cannot claim a tested version for a chance that comes from the blend.

**Slots.**
- {number}: "LH 697". {airline's}: "Lufthansa's", or "its airline's" when no spoken name is kept. {Airline}: "Lufthansa", else the airport's own name. {city}: the other airport's city. All go through `views.d()`, as today.
- {since}: the day of the first record, "27 October". {upto}: the moment 48 hours before the page's last update, in Israel time. Before 06:00 it reads "early on 21 December", as on every scheduled night; later, "21 December at 09:46". A bare day would claim flights later that day, which are not counted yet.
- {departures}: "departures" or "arrivals", the page's own.
- {n flights}, {a flights}: "22 flights", "1 flight".
- {cancelled}: "none of its 22 flights was cancelled", "1 of its 22 flights was cancelled", "3 of its 22 flights were cancelled" (today's `_bracket`, `src/timeline/words.py:506-511`); for a single flight, "its 1 flight was cancelled" or "its 1 flight was not cancelled".
- {delayed}: "22 flights that flew, none delayed an hour or more", "22 flights that flew, 3 delayed an hour or more", "1 flight that flew, ...".
- {week}: "all between 6 and 9 November" and its other forms (`_all_in`, `src/timeline/words.py:497-503`).

**Whose history leads.** Write n for the number's counted flights, a for its airline's, N and A for that half's learned weights. The three parts of a chance are: its own, n / (n + N); the airline's, N / (n + N) times a / (a + A); all flights', the rest. The part that is half or more leads. When none is, the "mix" form stands (question 1). For the blend, 14 and 100 and today's rule stay.

**Who is named second**, when the flight's own history leads (W-page-1, 2, 3 and 9): {airline's} history when the airline has A counted flights or more, else "all airlines at Ben Gurion" (for a delay, "all {departures} at Ben Gurion"), since those then weigh more than the airline does.

## W-page: a flight page

### The cancellation line, once its new version holds the slot (C)

Counted: closed flights only, so each form says up to when.

**W-page-1. Its own history leads, a flight ahead.** Today, `src/timeline/words.py:542`: "Worked out from this flight's history" and, at `:544`, ", and how soon it leaves."
> Cancellation: Worked out from this flight's history up to {upto} ({cancelled}), {airline's} history, and how soon it leaves.

**W-page-2. The same, one bad week.** Today, `src/timeline/words.py:535`: "Worked out from this flight's history:"
> Cancellation: Worked out from this flight's history up to {upto}: {k} of its {n} flights were cancelled, {week}. Also from {airline's} history, and how soon it leaves.

**W-page-3. No flight ahead.** Today, `src/timeline/words.py:542`, as above, with "and" before the airline.
> Cancellation: Worked out from this flight's history up to {upto} ({cancelled}) and {airline's} history.

**W-page-4. No flight ahead, one bad week.** The last sentence (`src/timeline/words.py:540`: "It hasn't been on the airport's list since.") stands on today's condition, read from the last cancelled flight this line counts, not from the last one known.
> Cancellation: Worked out from this flight's history up to {upto}: {k} of its {n} flights were cancelled, {week}. It hasn't been on the airport's list since.

**W-page-5. Its airline leads.** The same with a flight ahead or none. Today, `src/timeline/words.py:554`: "Worked out mostly from {p}, because {n} {have}."
> Cancellation: Worked out mostly from {airline's} history, because {number}'s own history is still short ({n flights} counted from {since} to {upto}). {Airline} cancelled {k} of its {a} flights in that time, {week}.

No flight counted: "because no flight of {number} could be counted from {since} to {upto}." No cancelled flight: "{Airline} cancelled none of its {a} flights in that time." No bad week: the line ends at "in that time."

**W-page-6. All flights lead.** Today, `src/timeline/words.py:551`: "Worked out mostly from all airlines at Ben Gurion, because {n} {have} and its airline only {a}."
> Cancellation: Worked out mostly from all airlines at Ben Gurion, because {number}'s own history is still short ({n flights} counted from {since} to {upto}) and so is {airline's} ({a flights}).

No flight of the number counted: "because no flight of {number} could be counted from {since} to {upto}, and only {a} of {airline's}."

Flights of the number counted, but none of the airline's (added and approved by me on 2026-12-24, as in W-page-11 and 16): it ends "({n flights} counted from {since} to {upto}) and none of {airline's} could be counted."

**W-page-7. No flights at all.** Today, `src/timeline/words.py:549`: "Worked out from all airlines at Ben Gurion, because {n} and its airline have no flights so far."
> Cancellation: Worked out from all airlines at Ben Gurion, because no flight of {number}, and none of {airline's}, could be counted from {since} to {upto}.

"Could be counted" and "still short" hold for a flight that dropped off the list with no final word, for a new number and for a daily one; "had no flights" and "only" do not.

**W-page-8. None leads (new; question 1).** With no flight ahead, ", and how soon it leaves" goes and "and" stands before "all airlines". A bad week joins the bracket: "(3 of its 12 flights were cancelled, {week})".
> Cancellation: Worked out from a mix: this flight's history up to {upto} ({cancelled}), {airline's} history, all airlines at Ben Gurion, and how soon it leaves.

### The delay line, once its new version holds the slot (D)

Counted: flights that flew. A delay does not depend on the time left, so each form is the same with a flight ahead or none. All are new: today one line, about cancellations, serves both chances.

**W-page-9. Its own history leads.**
> Delay: Worked out from this flight's history ({delayed}) and {airline's} history.

**W-page-10. Its airline leads.** The count is of the airline's departures or its arrivals, so it is smaller than its "so far" count.
> Delay: Worked out mostly from {airline's} {departures}, because {number}'s own history is still short ({n flights} that flew since {since}). {a} of {airline's} {departures} flew, and {k} of them were delayed an hour or more.

Never flown: "because there's no record yet of {number} flying." None delayed: "and none of them was delayed an hour or more." One: "and 1 of them was delayed an hour or more." One departure: "1 of {airline's} departures flew, and it was delayed an hour or more", or "and it wasn't delayed an hour or more".

**W-page-11. All flights lead.**
> Delay: Worked out mostly from all {departures} at Ben Gurion, because {number}'s own history is still short ({n flights} that flew since {since}) and so is {airline's} ({a} {departures} that flew).

Never flown: "because there's no record yet of {number} flying, and only {a} of {airline's} {departures} flew." One flight of the airline: "(1 departure that flew)" or "(1 arrival that flew)".

The number has flown, but none of the airline's {departures} has: it ends "({n flights} that flew since {since}) and there's no record yet of any of {airline's} {departures} flying."

**W-page-12. None has flown.**
> Delay: Worked out from all {departures} at Ben Gurion, because there's no record yet of {number} flying, or of any of {airline's} {departures} flying.

**W-page-13. None leads (question 1).**
> Delay: Worked out from a mix: this flight's history ({delayed}), {airline's} history, and all {departures} at Ben Gurion.

### The two lines together (D or C, for good)

**W-page-14. The lead words.** New. From the night the first half passes, each kind of chance on the page has a line of its own, starting with "Cancellation:" or "Delay:" in bold. They stand under the chances where the one line stands today, the cancellation line first. Until then, and if both halves fail, today's one line stays as it is, with no lead word. The delay line is left out when no day ahead shows a delay chance (a day already DELAYED shows none).

**W-page-15. The delay is new, the cancellation still comes from the first version** (undecided or failed). Today's line, every form unchanged (`src/timeline/words.py:525-560`), with its lead word. It counts every flight whose ending is known, so it has no "up to".
> Cancellation: Worked out from this flight's history ({cancelled}), {airline's} history, and how soon it leaves.

**W-page-16. The cancellation is new, the delay still comes from the first version.** The blend counts the airline's flights in both directions, so "history" and "flights" take the place of "{departures}". It leads by 14 and 100 flights that flew. W-page-9 and W-page-12 serve as they are.
> Delay: Worked out mostly from {airline's} history, because {number}'s own history is still short ({n flights} that flew since {since}). {a} of {airline's} flights flew, and {k} of them were delayed an hour or more.

> Delay: Worked out mostly from all {departures} at Ben Gurion, because {number}'s own history is still short ({n flights} that flew since {since}) and so is {airline's} ({a} flights that flew).

The number has flown, but none of the airline's flights has: as W-page-11, ending "any of {airline's} flights flying." An airline whose only flights were cancelled is on record, so "any of {airline's} flights" alone would be untrue.

### Bad weather (D or C, for a half that kept the weather)

New. Shows on a day whose flag is yes, for a chance that day shows, when that half's yes number is above 1 and above its no number, and the chance is higher with it in every stretch the day shows: one already at the 95% limit is not raised. Otherwise nothing.

**W-page-17. At Ben Gurion.**
> Bad weather is expected at Ben Gurion around this flight's time.

**W-page-18. At the other airport.**
A departure, then an arrival. The other airport is read at the hour the plane is due there, which can be half a day from the flight's time here.
> Bad weather is expected in {city} around the time this flight is due to land there.

> Bad weather is expected in {city} around the time this flight is due to leave there.

**W-page-19. At both.**
> Bad weather is expected at both ends of this flight, Ben Gurion and {city}.

**W-page-20. The sentence after it**, by which chances it raised: the delay, the cancellation, or both.
> Its chance of a delay is higher because of that.

> Its chance of being cancelled is higher because of that.

> Both of its chances are higher because of that.

**W-page-21. The credit.** New. In the footer, straight after "Flight data: Israel Airports Authority, published on data.gov.il." (`src/timeline/words.py:22`), linked to https://open-meteo.com/. On every page where a shown chance used a flag of yes or no, whether or not the weather is mentioned. Where the bad-weather line shows, the same linked words also follow it, after W-page-20: Open-Meteo's licence page asks for a link "next to any location Open-Meteo data are displayed" and gives these words as its example (read 2026-12-23).
> Weather data by Open-Meteo.com.

**W-page-22. What belongs to a day and moves with it.** The pairs of chances (as today) and the bad-weather line. Put inside the day's `.chances`, after its pairs, the weather line moves with its day and hides when the day passes, with no change to `fromhere.js` (`markPassed`, lines 95-100; `showPair`, 86-92). A later day carries its own. The "Worked out from" lines belong to the page: they stay under whichever day is at the top. Each is written twice, with a flight ahead and without, as today, since the script hides the first form when the last day passes (lines 118-122). The credit belongs to the page.

**W-page-23. Unchanged and still true:** both headlines, both "so far" lines, the "also sold as" line, the all-airlines line, "Updated", and the front page but for W-page-24.

**W-page-24. The front page's introduction** (D or C, when a half in the slot kept the weather; question 8). Today, `src/timeline/words.py:456-457`: "Based on every flight at Ben Gurion Airport since 27 October."
> Based on every flight at Ben Gurion Airport since {since}, and on the weather expected.

## W-how: "How this works"

### Lines true in every state, so that no verdict moves them (P)

**W-how-1.** Today, `src/timeline/views.py:599`: "Everything on this site is worked out from those saved versions."
> Every flight on this site, and what happened to it, comes from those saved versions.

**W-how-2. The weather's source**, a new paragraph after the attribution (`src/timeline/views.py:601-602`). "Weather data by Open-Meteo.com" and the licence's name are links.
> One more thing comes from somewhere else: the weather expected at each airport. Weather data by Open-Meteo.com, under the CC BY 4.0 licence. This site changes the data: it takes the wind, the visibility and the snow around a flight's time and turns them into one answer, bad weather or not. Only the new version of the chances can use it (see “The test of the new version”, below).

If both halves drop the weather and the fetch ends, the paragraph becomes:
> One more thing came from somewhere else: the weather expected at each airport, for the test of the new version. Weather data by Open-Meteo.com, under the CC BY 4.0 licence. This site changed the data: it took the wind, the visibility and the snow around a flight's time and turned them into one answer, bad weather or not. The test left the weather out.

**W-how-3.** Today, `src/timeline/views.py:639`: "It's a mix of three histories, using the numbers 14 and 100, which haven't been tested yet." and "In place of a range, the “Worked out from” line at the top of a flight's page says what the chance rests on:"
> It's a mix of several histories, made for one flight.

> In place of a range, the words “Worked out from” at the top of a flight's page say what a chance rests on:

Later in the same paragraph, "The lines below it give plain counts" becomes:
> The lines below give plain counts

**W-how-4.** Today, `src/timeline/views.py:676`: "This site shows only what is worked out from them."
> This site shows what is worked out from them, never the saved versions themselves.

**W-how-5.** Today, `src/timeline/views.py:677`: "The same data always gives the same pages, byte for byte: the build uses no clock and no random numbers."
> The build also reads a few files of its own: the weather, the chances it gave on earlier nights, and the results of the test. The same files always give the same pages, byte for byte: the build uses no clock and no random numbers.

**W-how-6.** Today, `src/timeline/views.py:681`: "The mix behind a flight's chance is separate code and no part of that freeze."
> The two versions behind a flight's chance, and the test between them, are fixed in the code tagged {tag}.

**W-how-7. A heading.** Today, `src/timeline/views.py:666`: "What is being tested next". The new version is under test too, so this one says which.
> Four signs being tested

### How a flight's chance is worked out, by state

**W-how-8. While both chances come from the first version** (P; also after a fail). Today's section stands but for three sentences.
Today, `src/timeline/views.py:608`: "The site doesn't look at the weather or the news." (It will fetch the weather each night, for the test.)
> The chances don't use the weather or the news.

Today, `src/timeline/views.py:611`: "They haven't been tested yet."
> The numbers in the new version, below, are learned from past flights.

Today, `src/timeline/views.py:615`: "A tested version is planned to take this one's place."
> A new version was written to take this one's place. Its test is described below, under “The test of the new version”.

When only the delay is new, the cancellation's text keeps the second of these three, and its first paragraph (`:608`) speaks for that chance alone, since the delay may use the weather:
> The first version only counts what the airport's list has shown. The chance of being cancelled comes from three histories: the flight number's own, its airline's, and all flights at Ben Gurion. Each is a count of flights that flew and flights that were marked cancelled. This chance doesn't use the weather or the news.

**W-how-9. When a chance is new, a first paragraph** (D or C), by state of the two halves. Under it, the block of each chance, the cancellation first.
Delay passed, cancellation undecided:
> The two chances are worked out in different ways. The chance of a delay comes from the new version, which passed its test. The chance of being cancelled still comes from the first version, while the new one is tested.

Delay passed, cancellation failed:
> The two chances are worked out in different ways. The chance of a delay comes from the new version, which passed its test. The chance of being cancelled still comes from the first version, because the new one didn't pass.

Cancellation passed, delay undecided or failed: the same two lines with "a delay" and "being cancelled" changed round. Both passed:
> Both chances come from the new version, which passed its test.

**W-how-10. The delay block, new version** (D). It replaces the paragraph at `src/timeline/views.py:614`: "The chance of a delay is worked out the same way,".
> The chance of a delay is worked out in steps. Only flights that flew are counted.

> 1. All flights. It starts from all departures at Ben Gurion, or all arrivals, whichever the flight is. Among departures that flew, {about 10%} were delayed an hour or more. Among arrivals, {about 6%}.

> 2. The airline. Next comes how often the airline's own departures, or arrivals, were delayed. The site pretends that the airline has {A} more of them, delayed as often as everyone's. An airline with a long history mostly speaks for itself.

> 3. The flight number. Then comes how often this flight number was delayed. The site pretends that it has {N} more flights, delayed as often as its airline's. A flight number with a long history mostly speaks for itself.

> 4. Making the total right. Added up over past flights, the first three steps come out a little too low or too high. So every chance is multiplied by one number, the same for every flight, that corrects this. It's worked out again every night. When this page was last updated, it was {level}.

> 5. The weather. If bad weather is expected at either airport, the chance is multiplied by {yes}. If it isn't, by {no}. These two numbers come from past flights and are worked out again every night. If the weather isn't known, the chance stays as it is.

> It isn't adjusted for how soon the flight leaves, because the chance of a delay is about the same however soon you fly. And it's never more than 95%.

Weather not kept: step 5 is left out, and nothing takes its place (W-how-24 says why).

**W-how-11. The cancellation block, new version** (C). It replaces `src/timeline/views.py:608-611`. The paragraph at `:612` stays, as step 4. The one at `:613` stays at the end, with a new first sentence.
> The chance of being cancelled is worked out in steps. A flight is counted two days after its scheduled time, whether it flew or was cancelled.

> 1. All flights. It starts from all flights at Ben Gurion: {1.1%} of them were cancelled.

> 2. The airline. Next comes how often the airline's flights were cancelled. The site pretends that the airline has {A} more flights, cancelled as often as everyone's.

> 3. The flight number. Then comes how often this flight number was cancelled. The site pretends that it has {N} more flights, cancelled as often as its airline's.

> 4. How soon the flight leaves. (today's paragraph, `:612`)

> 5. Making the total right. (as step 4 of W-how-10, with "the first four steps")

> 6. The weather. (as step 5 of W-how-10)

> A chance is never zero, and never more than 95%.

**W-how-12. The weights** (D or C). It replaces `src/timeline/views.py:611`, "Why 14 and 100.", for a chance that is new.
> Where {N} and {A} come from, for the chance of {a delay}. They were learned from past flights. Seven numbers were tried for each, from 5 to 500, and the pair that came closest to what happened was kept. They were fixed before the test began, and they stay the same for as long as this version is used.

**W-how-13. What bad weather means** (D or C, when a half kept the weather). The limits are slots: the count before the tag may move them.
> What bad weather means here. It means that at least one of three things is expected: gusts of wind of {60} km/h or more, visibility under {1,000} metres, or {1} cm of snow or more in all. The site looks at the hour the plane is due at the airport, the hour before and the hour after. It looks at Ben Gurion and at the other airport, and works out the time there from the distance. It uses the weather outlook made early in the afternoon, Israel time, on the day before the page was updated. The outlook is made by the European weather centre, ECMWF, and comes through Open-Meteo.

**W-how-14. The first version's delay block, when only the cancellation is new** (C). Today's paragraph (`:614`) says "the same way", which would then point at the new version.
> The chance of a delay comes from the first version. It takes how often this flight number was delayed, and pretends that it has 14 more flights, delayed as often as its airline's. The airline's own figure gets 100 more flights, delayed as often as all departures or all arrivals. These two numbers were a starting choice. Only flights that flew are counted.

The last line of W-how-10 follows it, without its second sentence (the first version has no such limit).

**W-how-15. What this can't do.** Today, `src/timeline/views.py:615`: "This is a simple first version, and the record only goes back to {since}." and "And the numbers know nothing about the news or the weather."
When a chance is new (D or C):
> The record only goes back to {since}.

When a half that kept the weather is new (D or C). The first form is for one chance, with "a delay" or "being cancelled"; the second for both:
> The chances know nothing about the news. Only the chance of {a delay} looks at the weather, and only as a yes or no, so a bad storm counts the same as an average one.

> The chances know nothing about the news. They look at the weather only as a yes or no, so a bad storm counts the same as an average one.

The next sentence stays in every state: "A storm, a strike or a security closure is when you'd most want this site, and it's when these numbers are most wrong." The paragraph's last sentence, "A tested version is planned to take this one's place.", goes as soon as either chance is new.

**W-how-16. The opening** (D or C, when a half that kept the weather is new). Today, `src/timeline/words.py:680`: "From that history, this site works out the chance that a flight is cancelled or delayed an hour or more." It stays, with one sentence after it, for one chance ("a delay" or "being cancelled") or for both:
> For the chance of {a delay}, it also looks at the weather expected.

> It also looks at the weather expected.

**W-how-17. Who is counted** (C). Today, `src/timeline/views.py:623`: "A flight's own page doesn't wait. Its counts, for the flight number and for its airline, take in every flight whose ending is known:" and, at the end, "For up to 3 days, that can make an airline's figure too high."
> The “so far” lines on a flight's page don't wait. They take in every flight whose ending is known:

> The chance of being cancelled does wait. It uses only flights counted two days after their time. That's why its “Worked out from” line says up to when it counts, and can give fewer flights than the “so far” lines.

**W-how-18. The same, for the delay** (D), a sentence after it.
> For a flight number and its airline, the chance of a delay counts a flight as soon as it has flown. For an airline it counts only departures, or only arrivals, so that number can be smaller than the airline's “so far” line.

### A new section after it: "The test of the new version" (P)

**W-how-19. What is tested, and that it was fixed first** (P, all states).
> This site began with a simple first version, whose numbers were a starting choice. A new version was written to take its place. Its numbers are learned from past flights, and it was also given the weather to look at.

> The new version and the rules of its test were fixed on {freeze date}, in public, in the code tagged {tag}. It is judged only on flights that first showed up on the airport's list on or after {start date}. So none of those flights was on the list yet when the rules were fixed.

> To take over, it has to do three things on those flights. Its chances must add up to about what happened, or come nearer to it than the first version's. Its average error must be lower. And among the one flight in ten it gives the highest chances, at least as many must have been cancelled or delayed as among the first version's.

> The two chances are tested apart. Each flight is judged by the last chance saved for it at least a day before its time.

**W-how-20. A half that is undecided** (P until its night). The lead is bold.
> Delays: not decided yet. The test needs at least 42 days and 1,000 delayed flights. Until then, nothing works out how the new version is doing. The result will be given here, whichever way it goes.

> Cancellations: not decided yet. The test needs at least 60 days and 200 cancelled flights. Until then, nothing works out how the new version is doing. The result will be given here, whichever way it goes.

While both are undecided, one more:
> For now, both chances on this site come from the first version.

**W-how-21. A verdict** (D, C). For the cancellation half, "Cancellations", "being cancelled", "cancelled" and "flights" take the place of "Delays", "a delay", "delayed an hour or more" and "flights that flew", here and below.
Pass:
> Delays: the new version passed, on {verdict date}. The chance of a delay on this site now comes from it.

Fail:
> Delays: the new version did not pass, on {verdict date}. The chance of a delay on this site still comes from the first version. The new version won't get a second try. A later one would be a new test, on new flights.

Both:
> The test took in {T} flights that flew, scheduled up to {close date}. {K} of them were delayed an hour or more.

**W-how-22. The three results.** One of the first three, then one of each pair. A pass by the nearer total uses the second.
> The total: passed. The new version's chances add up to {E} delayed flights, and {K} were delayed. Luck alone could explain a gap of up to {L}.

> The total: passed, by being nearer. The new version's chances add up to {E} delayed flights, and {K} were delayed. Luck alone could explain a gap of up to {L}, and this one is bigger. But the first version's chances add up to {E1}, which is further off.

> The total: not passed. The new version's chances add up to {E} delayed flights, and {K} were delayed. Luck alone could explain a gap of up to {L}, and this one is bigger. The first version's chances add up to {E1}, which is as near, or nearer.

> The average error: passed. The new version's is {B}, and the first version's is {B1}. Lower is better.

> The average error: not passed. The new version's is {B}, and the first version's is {B1}. It had to be lower.

> The highest chances: passed. Of the {t} flights with the new version's highest chances, {x} were delayed. Of the {t} with the first version's highest chances, {y} were.

> The highest chances: not passed. Of the {t} flights with the new version's highest chances, {x} were delayed. Of the {t} with the first version's highest chances, {y} were.

One line under them, once on the page, under the first half's results:
> An error is the gap between a chance and what happened, multiplied by itself, so that a big miss counts for more.

When a count in the last line is not whole, one more under it:
> Where the one flight in ten ends, some flights had exactly the same chance, so each of them counts as part of a flight. That is why a number here can have a decimal.

Figures print with as many decimals as it takes for the two sides of a comparison to differ, or the page would say "passed" over two equal numbers.

**W-how-23. The luck sentence**, only when the range takes in zero: the new version ahead, the first ahead, or level.
> The new version was ahead on average error, but by so little that it could still be luck.

> The first version was ahead on average error, but by so little that it could still be luck.

> On average error, the two came out level.

**W-how-24. The weather's own result**, in every verdict: kept, left out, or level.
> The weather stayed in the new version. With it, the new version's average error was {Bw}. Without it, it was {Bo}. That's enough to keep it, but it doesn't prove that it helps.

> The weather was left out. With it, the new version's average error was {Bw}. Without it, it was {Bo}. It didn't help, so the results here are for the new version without it.

> The weather was left out. With it or without it, the new version's average error was {Bo}. It made no difference, so the results here are for the new version without it.

**W-how-25. The table**, one for each half, from its night, pass or fail. Its title, the line under it, its headings and its rows:
> Delays: the chances given, and what happened

> Counted up to {upto}. New flights are added every night. The results above don't change.

> The chance given · First version: flights · First version: delayed · New version: flights · New version: delayed

> under 1% · 1% to 2% · 2% to 5% · 5% to 10% · 10% to 20% · 20% to 50% · 50% or more

A cell reads "14 (4.2%)", or "3" below 10. Under it:
> How to read it. In the row “2% to 5%”, between 2 and 5 of every 100 flights should have been delayed. The nearer the table comes to that, the more accurate the chances are. A percentage is given only where 10 or more were delayed. A chance right on an edge is in the higher row.

With two tables: "should have been delayed (in the first table) or cancelled (in the second)" and "only where 10 or more were delayed or cancelled".

> Each flight is in the table once for each version, with the last chance saved for it at least a day before its time. Only flights that first showed up on the list on or after {start date} are in it.

> Both versions are still worked out every night, so the table goes on comparing them.

With two tables on the page, these three paragraphs stand once, under the second.

**W-how-26. A version taken back before its night.** Kept ready, not expected.
> Delays: this version was withdrawn on {date}, before its test was over. That is neither a pass nor a fail.

### Which lines stand in which state

| Delay / cancellation | How a chance is worked out | The test |
|---|---|---|
| Undecided / undecided | 8 | 19, 20 twice and its last line |
| Passed / undecided | 9, today's cancellation text with 8's changes, 10, 12, 15, 18 | 19; delay 21 to 25; cancellation 20 |
| Failed / undecided | 8 | 19; delay 21 to 25; cancellation 20 |
| Undecided / failed | 8 | 19; delay 20; cancellation 21 to 25 |
| Passed / failed | as passed / undecided, 9's second form | 19; both 21 to 25 |
| Passed / passed | 9's last form, 11, 10, 12, 15, 17, 18 | 19; both 21 to 25 |
| Failed or undecided / passed | 9 changed round, 11, 14, 12, 15, 17 | 19; 21 to 25 for a decided half, 20 for one that is not |
| Failed / failed | 8 | 19; both 21 to 25 |

13 and 16 join when a half in the slot kept the weather.

## W-mean: "What the numbers mean" and the footer

**W-mean-1. The footer, every page** (P, all states). Today, `src/timeline/words.py:24`: "The chances on this site are estimates from past flights, not promises."
> The chances on this site are estimates, not promises.

**W-mean-2. The first lead** (P, all states). Today, `src/timeline/words.py:686`: "They're estimates from past flights." The rest of the paragraph stays.
> They're estimates.

**W-mean-3. The end of "How a flight's chance is worked out."** Its first three sentences stay, sentence 5 of the night's check among them. Today, `src/timeline/words.py:693`: "This is a simple first version. A fuller one, with more factors and a public check of how accurate it is, is on the way."
Both undecided (P):
> This is a simple first version. A new one is being tested, on flights that weren't on the airport's list yet when its rules were fixed. The result will be given on this page.

One sentence for each half once either is decided (D or C): passed, failed, undecided.
> The chance of a delay comes from a newer version, which passed its test.

> The chance of a delay comes from a simple first version. A newer one was tested and didn't pass.

> The chance of a delay comes from a simple first version. A newer one is being tested.

For the cancellation: "The chance of being cancelled comes from...". Both the same: "Both chances come from...". When a half in the slot kept the weather, one more, with "a delay", "being cancelled", or "Both chances also depend":
> The chance of a delay also depends on whether bad weather is expected.

## W-check: the upload check

**W-check-1.** `ESTIMATES` takes W-mean-1's words. The check already requires that constant on every page (`src/timeline/check.py:39`), so a page built before the change is refused. (P)

**W-check-2. A line for each chance.** Today, `src/timeline/check.py:129`: a chance on a flight page needs one line matching `\bWorked out (?:mostly )?from\b`. New: when `how-it-works.html` holds "the new version passed", a flight page is refused if
- its text matches `\bchance (?:it's|its next flight is) cancelled\b` and not `\bCancellation: Worked out (?:mostly )?from\b`, or
- its text matches `\bchance (?:it's|its next flight is) delayed\b` and not `\bDelay: Worked out (?:mostly )?from\b`.

Otherwise today's rule stands, and a page holding "Cancellation: Worked out" or "Delay: Worked out" is refused. The first pattern of each pair is read in lower case, as `CHANCE` is today, the second with its capitals. (P; it bites from D or C)

Both rules, today's and the new one, are asked twice: of the page's whole text, and of what it shows without scripts. Every page with a day ahead also carries the lines for later, hidden, and a hidden line does not stand in for a missing one (added 2026-12-24, after the check's review; true of today's site too).

**W-check-3. The credit.** The build marks each day whose chances used a flag with `data-weather="yes"` or `data-weather="no"`; the check cannot tell otherwise. A page whose source holds `data-weather="` must hold the text "Weather data by Open-Meteo.com" and `href="https://open-meteo.com/"`. A page that holds "Bad weather is expected" must hold them once more for each such line, beside the footer's. (D or C) Until a half has passed, a page that holds either is refused.

**W-check-4. "How this works" always** holds the credit, `href="https://creativecommons.org/licenses/by/4.0/"` and "This site changes the data" ("changed", once the fetch has ended). (P)

**W-check-5. The weather line.** "Bad weather is expected" is refused on any page without `data-weather="yes"`, and on any page without "higher because of that". It is read with its capital B: "How this works" says "if bad weather is expected". (P)

**W-check-6. Nothing above is refused today.** No rule is loosened. "Forecast" stays refused on a traveller's page, and "How this works", which is exempt, says "the weather expected" and "outlook". Three near misses to keep away from when editing: "cancelled at" (so never "cancelled at Ben Gurion"), "delayed by", and "stored" or "observed" on a flight page.

**W-check-7. Tests that hold today's words** and change with them: `tests/test_timeline_words.py:30` and `:635-702`; `tests/test_timeline_views.py:1734-1752`, `:1772`, `:1780-1787`, `:1794`, `:1818`, `:1845`, `:1851`, `:1852`, `:1856` `:1861-1863` and `:1972`; `tests/test_timeline_build.py:747`; `tests/test_timeline_check.py:380-413`.

## W-email: the verdict email

One for each half, to me. An exception to my rule that an email asks something of me (decision 11), so it says so. It holds no count and no score, for either half: those are on "How this works". It never says "tonight", since a later night sends it when the first send failed.

**W-email-1. Subjects**: a pass, a pass by the nearer total, a fail. "cancellation" for the other half.
> Will It Fly?: the new delay chance passed its test

> Will It Fly?: the new delay chance passed its test, by the nearer total

> Will It Fly?: the new delay chance did not pass its test

**W-email-2. Body, a pass.** {results} is W-email-4.
> The test of the new delay chance is decided: it passed. The verdict is from the night of {verdict date}. It is stored once and does not change.
>
> {results}
>
> What changed: the chance of a delay on every flight page now comes from the new version. {other half}
>
> Nothing waits for you. The figures and the table are on "How this works", under "The test of the new version".
>
> Verdict file {key}, model build {build id}, commit {commit}. docs/forecast-model.md, "Decision night".

**W-email-3. Body, a fail.** The same, with these two in place of the first and third paragraphs:
> The test of the new delay chance is decided: it did not pass. The verdict is from the night of {verdict date}. It is stored once and does not change.
>
> What changed: "How this works" gives the result. The chance of a delay on the flight pages still comes from the first version. {other half} This version is finished. A new one needs a new tag, a new start and the same bar (docs/forecast-model.md, "Trying again without fishing").

**W-email-4. {results}**, one line. {part} is "passed" or "not passed"; for the total also "passed, by being nearer than the first version's".
> The total: {part}. The average error: {part}. The highest chances: {part}. The weather: {stayed in | left out}. {The {new | first} version's lead in average error could still be luck.}

The last sentence stands on W-how-23's condition; when level, "The two were level on average error."

**{other half}**: "The cancellation chance is not decided yet." / "The new cancellation chance has passed its test." / "The new cancellation chance did not pass its test."

## W-docs: the other documents

Wording that speaks for me is marked (mine). A record of what I decided on an earlier day is not rewritten: it gets a dated note.

**[terms.md](terms.md)**
- **W-docs-1**, line 41: "and we cross-reference it with nothing." True until flights are first set beside the weather. That is the count of flagged flights before the tag, so this line changes before that count is run.
  > Privacy (clause 5): the board holds no personal data (...). Since {date} each flight is set beside two other sources: the weather expected at its two airports (Open-Meteo), and a list of where airports are ({source}). Neither says anything about a person.
- **W-docs-2**, line 3, a sentence added (mine; my reading, and its date). (P)
  > My call, {date}, on the same reading: a chance may also rest on the weather expected at the flight's two airports, from Open-Meteo, credited on every page where a chance used it.
- **W-docs-3**, line 31: "A chance is an estimate from past flights, not a promise." (P)
  > A chance is an estimate, not a promise.
- **W-docs-4**, line 32: "A flight page that gives a chance says what it was worked out from: the flight's own history with its counts, its airline's history, and how soon it leaves." (D or C)
  > A flight page says what each chance was worked out from: whose history, with its counts, how soon the flight leaves for a cancellation, and bad weather when it raised the chance.
- **W-docs-5**, line 40: the estimates line it quotes (W-mean-1), and "a "Worked out from" line on every flight page that gives a chance" (P)
  > a "Worked out from" line on every flight page that gives a chance (one for each kind of chance once a new version has passed), and Open-Meteo's credit on every page where a chance used its data

**[nightly-site.md](nightly-site.md)**
- **W-docs-6**, line 72: "**data.gov.il is the only source.** The function reads the model bucket and nothing upstream of it." (P)
  > **data.gov.il is the only source of flights.** The function reads the model bucket and nothing upstream of it. Since {date} it also asks Open-Meteo for the weather, once a night ([forecast-model.md](forecast-model.md), "Where it runs").
- **W-docs-6a**, lines 17, 128-141, 161, 272-279 and 287: the function's reads and writes. The step list gains the three steps of the design's "Where it runs" (the weather fetched and the stored files read, before the build; every chance worked out, in it; the chance file written, before the upload), and the role's table two prefixes of the state bucket, read and write. Line 287: "the function must remember two things between nights" becomes "the function must remember a few things between nights". (P)
- **W-docs-7**, line 46: "the same model gives the same bytes" (P)
  > the same model and the same weather, chance and verdict files give the same bytes
- **W-docs-8**, line 36, call 9: "**Email from the function**: only when something waits for me." A note after it (mine). The same note at line 66, "An email that asks nothing of the owner.", and at [nightly-record.md](nightly-record.md), line 33. (P)
  > One exception, decided 2026-12-23: one email for each half's verdict on the new version, which asks nothing ([forecast-model.md](forecast-model.md), decision 11).
- **W-docs-9**, line 19: "**One email of its own**, only when an airline starts to need a spoken name." and line 45: "Nothing else emails." (P)
  > **Two kinds of email of its own**: when an airline starts to need a spoken name, and once for each half's verdict on the new version.
- **W-docs-10**, line 14: "Everything that can stop a night stops it before the first file is uploaded." (P)
  > Everything that can make a bad page stops the night before the first file is uploaded. A third night in a row without the weather fails its check after the site is published.
- **W-docs-11**, line 54: "A custom domain, live updates, and the tested model (q28)." Add "(built since: [forecast-model.md](forecast-model.md))". (M)
- **W-docs-12**, line 194: "14 is the number below which a flight page says "Worked out mostly from" its airline." and line 185's count. The sentence it guards stays word for word. The check keeps 14 as a number of its own, no longer the blend's weight (`words.MOSTLY_BELOW_NUMBER` in `src/timeline/sentences.py:60`). (P)
  > 14 flights, two weeks of a daily flight, is what this check calls a short history. It was also the first version's weight; the new version's differs.
- **W-docs-13**, line 202: "The new sentence is true by construction: the airport's list is the site's only input." A dated note. (D or C)
  > Since {date} the weather is an input too, and the sentence stands only while no chance on the site uses it.

**[flight-lookup.md](flight-lookup.md)**
- **W-docs-14**, line 288: "It is a first version, to be replaced in the same slot by a tested model (q28)." and line 301: "They are not tested." (P)
  > Since {date} the tested model is scored against it ([forecast-model.md](forecast-model.md)). Its two chance rules are fixed for that test in the tag {tag}, apart from the frozen record.
- **W-docs-15**, line 375: "Every count on a page uses the same flights: each flight whose ending is known." (D or C)
  > Every "so far" count and the strip use the same flights: each flight whose ending is known. A "Worked out from" line of the new version counts its own: closed flights for a cancellation, with the day they are counted up to; flights that flew for a delay.
- **W-docs-16**, line 426, the table of forms, and line 451: "The line says "mostly from" the airline when the number has fewer than 14 counted flights". Kept for the first version, with a pointer. (D or C)
  > These forms are the first version's. The new version's are in [forecast-model-words.md](forecast-model-words.md), W-page.
- **W-docs-17**, line 533, the disclaimer as quoted: W-mean-2 and W-mean-3 take its place. Line 531 likewise. (P)
- **W-docs-18**, line 573: "with no "Worked out from" line of its own." Still true. Add: "A later day carries its own bad-weather line." (D or C)
- **W-docs-19**, line 598: "the blend, its weights, and that they are not tested yet." (P)
  > how each chance is worked out, by whichever version holds it, and the test of the new version.
- **W-docs-20**, line 670: "That chance is the blend: a first estimate with untested weights, and the pages say so ("This is a simple first version.")." and line 672: "A chance is an estimate from past flights, not a promise." Dated notes; the section says what was honest on 2026-11-17. (P)
- **W-docs-21**, lines 737, 751 and 806: "Same model, same bytes": as W-docs-7. (P)
- **W-docs-22**, line 797: "The counts agree: the "so far" line, the "Worked out from" line and the strip's key give the same number of flights". (D or C)
  > They agree while a chance comes from the first version. The new version's line gives its own count and says what it counts.
- **W-docs-23**, line 829: "The rule is per page, not per chance". (P)
  > Once a half has passed, the rule is per kind of chance: one line for the cancellation, one for the delay.
- **W-docs-23a**, lines 570 ("from the blend for that day's time left"), 836 (one line is enough for a page) and 884 (the airline's count is the one its "so far" line prints): dated notes; each holds while the chance comes from the first version. (D or C)
- **W-docs-24**, line 879: "so that a chance is worked out from the counts the page shows". A dated note: decision 12 changed it for the new version. (D or C)

**[site-redesign.md](site-redesign.md)**
- **W-docs-25**, line 32: "The chance a flight page shows is a simple first blend, and the site says so." (P)
  > The chance a flight page shows comes from a simple first blend or, once it has passed its test, from the tested model ([forecast-model.md](forecast-model.md)).
- **W-docs-26**, line 192 (W-page-24, D or C), line 264 (W-how-16, D or C), line 275 (W-mean-1, P), line 343 "Same model, same bytes" (W-docs-7, P), and line 218: "the two chances and the "Worked out from" line" becomes "and a "Worked out from" line for each" (D or C). Line 296 likewise.

**[publishing.md](publishing.md)**
- **W-docs-27**, line 11: "the site is rebuilt from it and published every night" and line 24: "the site is rebuilt from the model, so there is nothing to keep." (P)
  > the site is rebuilt from it, and from the publisher's stored weather, chance and verdict files, and published every night

  > the site is rebuilt from the model and the publisher's own files, which are kept in its private bucket, so there is nothing to keep here.
- **W-docs-28**, line 32 quotes the estimates line (W-mean-1); line 33: "a "Worked out from" line on every flight page that gives a chance" (W-docs-5). (P)
- **W-docs-29**, line 58: "`scripts/sync.sh`, model build, timeline build." (P)
  > Fetch the last published data model and its weather, chance and verdict files, then the timeline build.

**[operations.md](operations.md)**
- **W-docs-30**, line 153: "Otherwise it downloads the three tables the pointer names" (P)
  > Otherwise it downloads the three tables the pointer names, fetches the night's weather from Open-Meteo for the airports in them, and reads its own stored files
- **W-docs-31**, line 154, a sentence before "It then uploads:" (P)
  > It writes the night's chance file, once; if it can't, the night stops here.
- **W-docs-32**, line 156: "An error before the upload leaves the public site as it was." Stays; add W-docs-10's second sentence. (P)
- **W-docs-33**, line 158: "it never reads the archive bucket and never calls data.gov.il." (P)
  > it never reads the archive bucket and never calls data.gov.il. The one outside service it asks for data is Open-Meteo.
- **W-docs-34**, line 175: "It writes one file," stays true. Add: "It fetches no weather: it uses the night's run when one is stored." (P)
- **W-docs-35**, line 184: "It downloads the three tables of the model build the dry run read" (P)
  > It downloads the three tables of the model build the dry run read, and the weather, chance and verdict files its list names
- **W-docs-36**, line 205: "only when the standing list gains an airline, not every night it is non-empty." (P)
  > A second email goes out once for each half's verdict on the new version. It asks nothing. A failed send never fails the night and is tried again the next night.
- **W-docs-37**, line 348: the check's list, as W-docs-5. (P)

**[README.md](../README.md)** and **[docs/README.md](README.md)**
- **W-docs-38**, README line 42: "from a simple blend of the number's, its airline's and the whole airport's records" (P, then D or C)
  > from a simple blend of the number's, its airline's and the whole airport's records, while a new model is tested against it, by rules fixed in public beforehand

  > the chance of a delay from a model that passed its test ({dates}), the chance it's cancelled from {a simple blend | a model that passed one too}
- **W-docs-39**, README line 63: "**A tested model** in place of the simple blend" (P; it leaves the list at the last verdict)
  > **A verdict on the tested model** that is to take the simple blend's place. It is built, its rules were fixed in public (tag {tag}) before the flights it is judged on were listed, and the result goes on the site either way.
- **W-docs-40**, README line 68, after the flight source (P). The wording is as W-how-2.
  > Weather data by [Open-Meteo.com](https://open-meteo.com/), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), changed: the site turns it into one answer for each flight, bad weather or not.
- **W-docs-41**, docs/README.md line 14: "that is to replace the blend (q28), not built:" becomes "(q28), built and under test:" (P). A new index line for this document (now).

**Code comments and settings** (M), corrected with the code they describe: `src/timeline/words.py:488` and `:530-532`; `src/timeline/blend.py:3`; `src/timeline/check.py:21` ("one per page, not per chance"); `src/timeline/sentences.py:57-58`; `src/timeline/views.py:305-312` and `:369-371`; `src/publisher/handler.py:1-23`; `src/publisher/notes.py:12`; `scripts/publish_check.py:1-16`; `src/timeline/static/fromhere.js:115` (served to readers: "line" becomes "lines"); `publish-stack/template.yaml:28` ("Gets an email when an airline starts to need a spoken name.") and `:61`.

**Read and left as they are**: plans and the figures file (records of their day); [timeline.md](timeline.md) line 20 (v1's goals, as its line 5 says); [nightly-record.md](nightly-record.md) line 54 (its own function); in flight-lookup.md, D11, D12, line 174, the table at 683-687, line 944 and "Left to the builder" beyond the rows above.

## The searches

From the repository root, tracked files only:

`git grep -nE "<pattern>" -- . ':!docs/*-plan.md' ':!docs/forecast-model.md' ':!docs/flight-lookup-figures.md' ':!tests' ':!scripts/mutation_check.py' ':!docs/site-redesign'`

Short names: v = `src/timeline/views.py`, w = `src/timeline/words.py`, b = `src/timeline/blend.py`, fl = flight-lookup.md, ns = nightly-site.md, op = operations.md, pb = publishing.md, sr = site-redesign.md, nr = nightly-record.md.

| Pattern | Hits |
|---|---|
| `[Tt]hree (histories\|records)` | v 608, 639; b 2; fl 288 |
| `14 and 100\|MOSTLY_BELOW\|fewer than (14\|100)\|14 (counted )?flights or more\|14 (more\|or more) (flights\|counted)\|100 more flights\|NUMBER_WEIGHT\|AIRLINE_WEIGHT` | w 494, 527, 532, 547; v 609, 610, 611, 639; ns 177, 185; sentences.py 57, 60; b 21, 22, 167, 168, 179, 180; fl 293, 294, 301, 451, 784, 888, 944 |
| `[Ss]imple (first \|blend)\|first version\|on the way\|tested (version\|model\|forecast)\|haven.t been tested\|not tested\|untested` | w 693, 694; v 611, 615, 639; b 3; ns 54, 628; sr 32; fl 15, 102, 141, 174, 280, 288, 301, 352, 413, 533, 598, 670, 681, 703; README 42, 63; docs/README 10, 14; data-model.md 26, 87; nr 14, 42, 219, 490 |
| `[Ww]eather` | v 608, 615; ns 200, 202, 570; docs/README 14 |
| `saved versions\|[Ff]rom that history\|only source\|only input\|nothing upstream` | w 680; v 599, 676, 677; ns 72, 202; sr 264; collector/core.py 114 |
| `past flights` | w 24, 686, 688; v 635; pb 32; terms.md 3, 31, 40; sr 275; fl 531, 654, 672, 827, 930 |
| `ending is known\|doesn.t wait\|counted at once\|for up to three days\|[Ff]or up to 3 days` | v 623; ns 185; b 7, 34, 62; fl 375, 879 |
| `same flights\|counts agree\|counts its page shows\|counts the page shows` | b 8; fl 53, 375, 643, 797, 879 |
| `same (model\|data)[^.]{0,30}same (bytes\|pages)\|[Ss]ame model, same bytes` | v 677; ns 46; sr 343; fl 737, 751, 806; nr 54; timeline.md 20 |
| `no part of (that\|the) f\|[Nn]ot part of the frozen\|What is frozen` | v 681; b 5; backtest.py 16; display.py 5; fl 288, 697 |
| `[Ww]orked out from. line\|worked-out line\|one per page` | w 488; v 234, 307, 312, 609, 639; check.py 21, 50, 130; fromhere.js 115; style.css 205; pb 33; terms.md 40; op 348; README 57; sr 218, 229, 296; fl 34, 102, 188, 353, 375, 426, 475, 479, 569, 573, 575, 582, 796, 797, 799, 800, 829, 831, 836, 857, 879, 883 |
| `leaves the public site\|before the first file is uploaded\|site as it was\|nothing public` | ns 14, 143, 211, 440; op 156, 175; handler.py 15; publisher/notes.py 83 |
| `cross-reference` | terms.md 41 |
| `[Aa]n? email[^.]{0,40}(means\|asks)\|only when (an airline\|the list\|the standing\|something)\|email that asks` | ns 19, 36, 66, 358, 575; nr 33, 71; op 205, 326; publisher/notes.py 202, 204 |
| `reads? the model bucket\|rebuilt from (it\|the)\|three tables\|same model build\|generated from that model` | v 677; pb 11, 24; ns 17, 43, 72, 132, 161, 441; op 153, 158, 177, 184, 218, 233, 257; README 42; handler.py 6; publish_check.py 8; and the model's and the record's own |
| `never calls data\|calls data\.gov` | op 115, 158, 224; ns 65; nr 138; nightly-model.md 83 |
| `[Nn]othing else emails\|[Oo]ne email\|The email` | ns 3, 17, 19, 45, 213, 337, 353, 357, 560, 561, 587; op 160, 205, 233, 271, 326, 329; handler.py 177; publisher/notes.py 2, 12, 222, 231; deploy_publish.sh 118; publish-stack/template.yaml 61; and the record's and the alarms' own |
| `no range` | v 639 |
| `[Tt]he [Bb]lend\|a simple blend\|blend of` | b 1, 70; backtest.py 1, 2, 9, 16, 147, 172; README 42; docs/README 13, 14, 17; sr 31, 32, 81; fl 29, 102, 113, 124, 141, 165, 169, 173, 174, 180, 190, 202, 205, 286, 288, 301, 317, 341, 348, 570, 598, 670, 681, 686, 745, 751, 783, 831, 879, 894, 897, 920, 979 |
| `Open-Meteo\|open-meteo` | none |

## Lines rewritten after reading them aloud

- "none of its 22 flights that flew was delayed an hour or more": the verb comes too late. Now "22 flights that flew, none delayed an hour or more".
- "none of its 22 flights up to 21 December was cancelled": two numbers run together. The date moved up beside "history".
- "because LH 697 has flown only twice since 27 October": heard as "it flew on 27 October and hardly since", and untrue when a flight dropped off the list with no final word. Now "LH 697's own history is still short (2 flights that flew since 27 October)".
- "up to 21 December": most of that day is not counted yet. Now "up to early on 21 December".
- "Bad weather is expected in Warsaw (WAW)": the code goes.
- "its delay chance was raised": now "Its chance of a delay is higher because of that."
- "around this flight's time", of the weather in New York: now "around the time this flight is due to land there".
- "the riskiest tenth": now "the one flight in ten it gives the highest chances". "The level": now "Making the total right".

Some of them, filled in:
- Delay: Worked out mostly from Lufthansa's departures, because LH 697's own history is still short (2 flights that flew since 27 October). 203 of Lufthansa's departures flew, and 9 of them were delayed an hour or more.
- Cancellation: Worked out from this flight's history up to early on 21 December (none of its 56 flights was cancelled), LOT's history, and how soon it leaves.
- Bad weather is expected in Warsaw around the time this flight is due to land there. Its chance of a delay is higher because of that.

## Questions for me

1. **"Mostly" when no history is half of the chance.** If the airline leads whenever it has A flights, as today with 100, its part can be a third of the chance or less, and "mostly" would not be true. Counted on the model of 10 December, by flights that flew: at weights 20 and 100, 137 of 1,206 flight pages; at 50 and 500, 441. Recommended: the "mix" form (W-page-8 and 13). Otherwise: today's rule, and "mostly" means "more than from any other".
2. **The names.** "The first version" and "the new version". Recommended. Otherwise "the blend" and "the model", which a traveller would have to be told.
3. **The footer.** "The chances on this site are estimates, not promises." It drops "from past flights" and is true in every state. Recommended. Otherwise "...estimates from past flights and the weather, not promises", which would have to switch on a verdict.
4. **"Still short."** On 2026-11-17 I chose "has only 2 flights so far". It stays for the first version's cancellation line. The new lines say "LH 697's own history is still short (2 flights counted from ... to ...)", because a flight can drop off the list with no final word, and because "only" reads oddly over 40 flights, which a learned weight of 50 would bring. Recommended. Otherwise "has only 2 counted flights".
5. **What the undecided page says.** W-how-20 gives what each test needs (42 days and 1,000; 60 days and 200) and no progress. Recommended. Otherwise only "not decided yet".
6. **Where the credit stands.** In the footer, beside the flight data's source, and once more right after the bad-weather line on the pages that show one, because Open-Meteo's licence asks for the link next to the place its data are displayed. Recommended. Otherwise only under the chances, on every page: on most pages the weather is not mentioned, and a credit there would raise a question the page doesn't answer.
7. **The terms.** W-docs-1 and W-docs-2 speak for my reading of the terms. They need my own reading, and its date, before the past weather is set beside any flight. W-docs-1 also names the source of the airports' positions, once chosen.
8. **The front page's introduction.** "Based on every flight at Ben Gurion Airport since 27 October" leaves out the weather once a chance uses it. Recommended: add "and on the weather expected" from that night (W-page-24). Otherwise the sentence stays, and is short of the truth.

**My answers, 2026-12-24:** as recommended to 1 to 6 and to 8, and the words in this document are approved as written. 7 waits for my own reading of data.gov.il's terms (the plan's Task 22). That reading came later the same day: the page's update date is still 30/08/2025, and W-docs-1 and W-docs-2 are approved as written.

**The same day, once the pages were built and read through in every state:** I approved the endings for a number whose airline has no flights yet (W-page-6, 11 and 16; W-page-11, 12 and 16 say "flying", since a cancelled departure is on record) and eight small changes on "How this works", each written into its line above: W-how-3 ("The lines below"), W-how-8 ("The first version only counts"), W-how-21 ("The new version won't get a second try"), W-how-22 (the first version's highest chances, and where the one flight in ten ends), W-how-24 ("stayed in the new version") and W-how-25 (the words under two tables, and "once for each version").
