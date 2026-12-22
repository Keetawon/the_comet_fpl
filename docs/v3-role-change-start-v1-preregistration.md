# V3 role-change starting probability · preregistration

22 December 2026 · Owner-authorized development experiment

## Question and scope

Does a player's recent change in 60-minute appearances improve the next-match
start probability beyond a general recalibration? The hypothesis came from the
2026–27 GW4–15 exploratory replay. Neither those weeks nor any other 2026–27 week
enters this experiment. Shortening the global minutes half-life was already
tested. This experiment keeps the V3 value of 4.2 matches.

The control is the committed V3 football and player engines and their
configuration at `f2d5fe5d2a3750eb1e912ec0c5d5191d1b53d629`. All arms use the
same historical proxy inputs and team PMFs. This is a replay of the V3 engine
under archive conditions. Production's SDP serving selector requires versioned
inputs that are unavailable for these historical cutoffs. The archive replay
uses V3 with its existing missing-input behavior.

## Data and identity

Use a checkpointed, write-protected archive copy with the DuckDB connection
opened read-only. Process the actual observed GWs from 2022–23, 2023–24 and
2024–25 for development fitting and leave-one-season-out validation. Fit each
leave-one-season-out model on the other two seasons. Freeze a final fit on all
three seasons before scoring 2025–26 once. Raw next-match 60+ frequencies for
two of the patterns were already viewed in 2025–26. No model was scored on
that season for this experiment before preregistration.

One fold is one observed GW, with cutoff at its first kickoff. Score only
fixtures in that GW, including both legs of doubles, and keep their shared
cutoff. A prediction and actual join use season, fixture and permanent player
code. Club identities are resolved against season-qualified team IDs. Model
history has kickoff strictly before the cutoff, with existing cutoff rules
for versioned observations. Fixture schedule and target roster use
unversioned archive proxies. The target club roster is the union of declared
player fixture rows with measured minutes in the GW, including zero-minute
rows. Only fixture identities with a declared row enter the scored population.
Require a single club and position for every player in a GW. The proxy can
reflect registration information that was unavailable at the first kickoff.

All rostered players use availability 1 because the archive cannot establish
historical injury or suspension status. Midweek lineups are unavailable.
Use the committed competitive kickoff archive for rest and the production
adapter's prior-season set-piece proxy, with no current-season bootstrap
orders. Price is the latest positive archive fixture value strictly before
cutoff, with 5.0 as the no-history input. If the historical database lacks the
optional live competitive version table, provide its empty schema in a
connection-local temporary table. This does not change the database copy.

## Arms and fit

Take the last five measured current-season, current-club player fixture rows
before the cutoff, ordered by kickoff and then fixture ID. Use zeros where
the archive has a measured zero. Feature flags are:

| Flag | Definition |
|---|---|
| WON1 | Last match at least 60 minutes and previous match under 60 |
| WON2 | Last two at least 60 and at most one of the preceding three at least 60 |
| SUB | Last match 1–59 and at least two of the preceding four at least 60 |
| MISSED | Last match zero and at least two of the preceding four at least 60 |

The control uses the original raw states and probability normalization.
For the three fitted arms the input p is the control's club-normalized
start probability. Clip p to [0.000001, 0.999999] before taking the logit.

| Arm | Logit of new raw start input |
|---|---|
| Calibration | a + b logit(p) |
| v3_role_change_start_v1 | a + b logit(p) + c1 WON1 + c2 WON2 + c3 SUB |
| Diagnostic | Candidate specification plus c4 MISSED |

Fit each arm independently by minimizing summed Bernoulli log loss for the
engine's start label `starts > 0 or minutes >= 60`, plus
`0.5 * sum(c_i ** 2)`. Do not penalize a or b. A deterministic Newton
solver begins at (0, 1, 0, …), with the stopping and line-search controls in
the new config. There is no hyperparameter search. MISSED cannot enter the
candidate or be selected. The archive cannot distinguish injury from lost
selection.

The local subclass substitutes only `raw_healthy_start` for eligible
outfield players. Goalkeepers and players with insufficient history retain
their raw V3 inputs. The original starter cap and separate goalkeeper and
outfield normalization apply to every arm, targeting 1 and 10 starters.
Eligible players can alter competition for places within their club. Record
the maximum absolute deviation from the two target totals for every arm,
including the control's numerical error from its finite bisection.

P(60+) is the normalized start probability multiplied by the engine's
conditional probability of 60+ given starting. In unmodified V3 the
substitute branch caps minutes below 60, so this equals the model probability
and avoids draw noise in the primary metric. Before claiming the run, compare
the analytic start and 60+ probabilities with the unchanged engine's actual
simulated frequencies. Use the first three fixtures by kickoff and fixture
ID in 2023–24 GW12, with a simultaneous Hoeffding tolerance at familywise
alpha 0.001 across both probabilities and all players. Require exact team and
player predictions for the original engine versus the identity subclass on
that sample, including exact points PMFs with minute evidence collected.

## Scoring and decision

The primary population is all outfield player-fixtures with five qualifying
observations. Report row-weighted mean binary log loss (floor 1e-12), Brier
score, mean predicted and observed probabilities, and counts. Report each
season out of fold, every observed GW, positions, WON1, WON2, SUB, MISSED,
five 60+ and zero 60+ in the preceding five. Compute within-GW, within-position
AUC with half credit for ties. Average the defined cells equally and exclude
cells where all labels agree.

Score full points once in held-out 2025–26 over the full common
player-fixture population, including goalkeepers and short histories.
Use the unchanged V3 point simulator, 1,400 draws (its prospective minimum),
the production fixture seed derived from base seed 202627, and identical
seeds in all arms. Keep the ordinary V3 random stream. Arms can make
different numbers of subsequent draws within a fixture. The engine's
existing 0–34 points support stays fixed. Score against signed recomputed
2025–26 points, with CRPS integrating any distance beyond the support and
RMSE using the signed label. Do not use recorded FPL total points.
Development leave-one-season-out tables use the analytic minutes
probabilities and do not score full points.

All six checks on held-out 2025–26 must pass for **SUPPORTED**:

1. Candidate mean 60+ log loss is at least 1% lower than control.
2. Candidate log loss is lower than calibration and the 95% paired,
   GW-cluster bootstrap interval for candidate minus calibration lies
   below zero. Resample the nonempty eligible GWs with replacement,
   retaining both legs and every eligible row from each sampled GW.
   Use 10,000 draws, seed 20261222, row-weighted differences and linear
   interpolation at the 2.5th and 97.5th percentiles.
3. Candidate log loss is no more than 0.5% worse in any outfield position.
4. Neither the five-60+ nor the zero-60+ group regresses by more than 1%.
5. Mean within-GW, within-position 60+ AUC is at least as high as control.
6. Candidate full-points CRPS is no more than 0.5% worse than control.
   RMSE is descriptive.

Otherwise record **INCONCLUSIVE**. SUPPORTED permits consideration of a
separately authorized prospective shadow only.

## Execution and provenance

From the clean preregistration commit, verify source identity and reproduction
before reserving an exclusive, synced claim under the shared checkout's
`data/evaluation-claims/`. The claim consumes the run even if execution
stops before a result. Run the held-out predictions once across all four
arms after the claim. Preserve the exact config, runner, source commit
and hashes, archive hash, reproducibility check, coefficients, season
summaries and per-GW results. The immutable result uses exclusive creation.
There is no retuning, second run, arm switching, publication or default change.
