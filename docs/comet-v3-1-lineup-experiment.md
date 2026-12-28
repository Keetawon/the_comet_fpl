# Comet V3.1 · Starting XIs and linked substitutions

**16 December 2026 · Offline engineering specification 1.** Can a return shift playing
time to plausible competitors while accounting for every minute? The following choices
precede the replay. No coefficients are fitted. This experiment uses no later outcomes
and confers no permission to change the prospective default, dashboard or optimizer.

## Controls

Extend the [availability replay](comet-v3-1-availability-experiment.md) only when the
caller adds `--lineups`. Reconcile the original V3 fixture distributions and adjusted
weekly points first. Keep the original horizon, draws, stable identities, rest chronology,
cutoff and bootstrap. Use the same paired trial seeds as the availability controls.
Add a lineup case to the paired control and each requested availability scenario.
Use independent club streams and separate position streams within each club. Compare
the same availability assumptions across methods. Check identical available trial counts,
identical team forecasts at each setting, unchanged fixtures against their own paired
control, and unchanged opponent minute counts when a binary return affects only one side.

Report minutes and starting chances as the primary structural comparison. Lineup cases
also use the existing shared goal times to credit the players on the pitch at each goal.
Point differences between methods include exposure timing and simulation variability.
A changed absence can change both teams' score distributions through the existing
missing-player adjustment. Within the lineup cases, compare a hypothetical return to
`lineup`, and compare its independent-minute counterpart to `paired_v3`. A return
scenario assumes full availability and establishes neither eligibility nor a start.

## Selection and substitutions

1. Use up to five recent current-season starting XIs per permanent club in the original
   cutoff-selected history. Require eleven distinct observed starters including one keeper.
   Exclude records with inferred starts or inconsistent fixture identity. Sample observed
   DEF, MID and FWD counts uniformly from feasible observations, including repeats and
   zero-forward observations. These are FPL categories. They cannot establish pitch
   coordinates, the coach's tactical system or which winger plays centrally.
2. If none fits, use the available shape nearest 4/5/1 by squared distance with
   lexicographic tie-breaking. The fallback permits 3–5 defenders, 2–6 midfielders and
   1–3 forwards, or up to seven midfielders with no eligible forward. Require a keeper
   and ten outfield players. Abort on an impossible draw. A lone eligible FPL forward
   in a one-forward shape need not start when a spare midfielder can play. Retain that
   slot with the forward's pooled V3 outfield start probability, otherwise give it to
   midfield, up to seven. Count these switches. This is a modelling assumption.
3. Scale existing V3 odds within each position and sample without replacement using
   shuffled systematic sampling. Reconcile the small numerical difference to the exact
   slot count within caps. If caps cannot fill a role, allocate the shortfall in proportion
   to unused headroom. Count trials requiring any such relaxation separately.
4. Use V3 starter exit proposals at 45 minutes for keepers and 52 or 74 for outfielders.
   Pair exits to available substitutes without replacement, weighted by existing bench
   propensities. Match the same position first. Other outfield roles may cover remaining
   outfield exits. Keep a starter on if no replacement is available. Randomly retain
   at most five pairs. These times and limits are assumptions for a 90-minute match
   without dismissals, added time, repeat entries or replacement of substitutes.
5. Check each trial for distinct available players, eleven starters and a goalkeeper,
   balanced exits and entries at each boundary including keeper changes, and continuous
   coverage until minute 90. Verify the raw totals of 990 minutes and 11 starts per
   club per draw. Treat the known availability probability times each player's
   conditional mean separately. Monte Carlo conditioning can make those summed
   estimates differ slightly from the raw total.

## Readout and limits

Report the full retained horizon, observed shape coverage, fallback and cap-relaxation
frequencies, lone-forward switches, cross-position replacements, mean substitutions,
raw minutes, 60-minute probabilities, and projected points. Show the returning player's
minutes and teammate changes by position under both methods. Inspect large selection
changes, particularly for thin positions. Same-role competition and conservation are
designed properties. They do not prove better calibration, team results or FPL decisions.

Before considering adoption, freeze a separate prospective comparison on future unseen
gameweeks. Store both versions before deadlines. Compare starts and 60+ Brier scores,
minute error, full point distributions and adjusted xP errors for the full cohort, thin
roles and returning players against complete final outcomes. Keep gameweeks intact
for uncertainty. Use a timing-only control to isolate the lineup effect on points.
Exclude this replay and the previously explored GW1–15 from confirmatory claims.

## Reproduce locally

Use a fresh output name and the retained source whose digest matches the primary artifact.

```powershell
python -m fpl.jobs.v31_availability_shadow --forecast <primary.jsonl> --database <forecast-source.duckdb> --lineups --what-if-code <player-code> --output <new-report.json>
```

Omit the player option to run controls alone. The same evidence and scenario restrictions
as the availability experiment apply. Each fixture contains a diagnostics map under
`variants[arm].lineups` by permanent club code. The report also records the empirical
role samples and the map from lineup variants to matched availability controls.

## Addendum 1 · Late substitutions

After the fixed-window replay, a descriptive check of GW1–15 found 364 of 1,326
positive-minute substitute appearances lasted under ten minutes. The fixed windows
cannot generate any. This observation motivated the following separate engineering
test. Those gameweeks are development data and cannot establish an accuracy gain.

Add `--cameo-timing` alongside `--lineups` for a second set of paired lineup cases.
Keep every selection and 45/52-minute departure. For each applied 74-minute departure,
draw a substitute duration uniformly, with replacement, from that club's observed
outfield substitute appearances lasting 1–30 minutes in the same up to five starting
XIs. Retain repetitions. Move the starter exit to 90 minus that duration. Use a separate
random stream. Keep the original 16 minutes if the sample is empty. Recorded minutes
are only a proxy for entry time. This experiment can produce multiple distinct exit
times and does not model the number of stoppages or distinguish injury replacements.

Compare each timed arm with its corresponding fixed arm. Require the same starts,
available trials, substitute appearances, 60+ counts and team forecast. Report the
durations used, proportion under ten minutes and the impact on estimated minutes and
points. The earlier rounds overlap the source of the sampled durations. Their aggregate
rates supply context only. The timing test leaves position selection untouched, including
the risk of further discounting a lone forward when recent XIs already lack a forward.

The optional `--workers N` runs independent arms on separate processes using the
same prepared inputs. The default is one. Compare measures by named arm, regardless
of execution order. No worker needs a database connection. Keep the full horizon
together inside each arm for later fixtures' rest calculations.
