# Comet V3.1 · Club matchups and player exposure

Research specification v2, 16 December 2026. Local, opt-in, no change to the scheduled model.
The 2026–27 GW1–15 review informed these questions. It cannot test them independently.
The older tactical experiment, production health rules and evaluation verdicts stay frozen.

## What to test

1. Can a club's home or away pressure, after allowing for its opponents, improve the single
   league-wide home effect? Compare **venue** with the original **V3**.
2. Do particular opponents suit a team? Compare **matchup** with **venue** to isolate an
   opponent profile effect, and with **V3** to judge the total effect. A club can be a good
   matchup for either side. There is no Hull flag, big-club list or universal underdog uplift.
3. Compare **exposure** with **V3** independently. Use the same simulated goal times to
   determine who was on the pitch for attacking events and for goals conceded. The proposed
   change concerns attribution, with the V3 team grid and playing-time model held fixed.
   Keep availability and penalty-policy experiments separate.

## Fixed first probe

Use the next scheduled GW on the original primary V3 source copy at the recorded cutoff.
Reproduce the stored player and team fixture distributions first. Retain the original
roster, availability, model config, primary routing, rest, seed, draws and points support.
The player simulation consumes each variant's joint score table and pressure. Conditional
points and the decision mean are distinct. Apply the original availability probability once.
The only team history added is season-to-date, final, verified paired SDP evidence. Stop on
broken input or identity. New targets must be unplayed at the cutoff.

For each attacking side take log(1 + 0.035 × opposition-box touches + 0.16 × shots on target)
using V3's existing pressure weights. Centre by league venue. On attack subtract the
opponent's average centred pressure allowed in its other matches, shrunk toward zero with
the V3 prior match count. On defence mirror this using pressure produced by opposing attacks.
Measure the club's difference from its own average residual in each relevant group.
Shrink the difference by n / (n + prior_matches). Require at least three group observations
and three outside the group, otherwise use zero. Venue compares home with away.

For the additional term, group opponents separately by possession (≤45%, ≥55%, middle)
and xG strength (top seven, middle six, bottom seven by midrank among all 20, minimum three
games each). Match attackers to defences by xGA and defenders to attacks by xG.
Construct profiles at the forecast cutoff, leaving the compared historical fixture out of
all clubs' profile calculations. These describe the schedule using the knowledge available
today. They are not historical pre-match labels. Blend the two extra contrasts equally,
including zero for insufficient support. Average the attacking and conceding perspectives
in log space. Apply the resulting ratio to opponent pressure and apply only the existing
V3 pressure blend weight to its log effect on non-penalty intensity. Keep the penalty
intensity fixed. Rebuild the score grid before simulating players. No parameter selection.
Exclude unclassified opponents from both sides of a group contrast. As an engineering
noise check only, repeat the unmodified player control with base seed plus one. Report
that variation separately. Do not use it for choosing players, scoring or tuning.
Retain fast-break shots made and allowed over the last five games with measured counts.
An omitted field stays unknown. No direct boost based on possession or a putative winger role.

## Simulation precision amendment

A control sensitivity in the first engineering replay showed that small pressure changes
disrupted the random sequence of *later* lineups. The size of the apparent player changes
was comparable to a different-seed rerun. No outcome was used. Version 2 keeps the original
replayed V3 and the independent seed check. It adds a paired V3 control using the same
parameters with a fresh common random seed for each fixture trial. Venue, matchup and
exposure now use those same per-trial seeds. Compare each player variant with **paired_v3**
to estimate its effect. Compare with **v3** to measure actual production differences.
All paired arms must agree exactly on appearance. Later actions within a trial can still
consume different random numbers. In exposure keep the random stream for unrelated
events aligned by discarding unused concession draws. These remain simulations.

## Prospective validation rule

Engineering replays are never prospective evidence. Before a formal run, freeze code and
the protocol in a clean commit. Collect paired records created before the official deadline
for each observed gameweek starting after that freeze. Use the latest complete pair per
deadline, skip missing weeks explicitly, never backfill. Hold out the first 15 such GWs
as one readout, no intermediate selection. Recompute features only at each fold's cutoff.
Join separate final official outcomes by season, fixture, stable club and player code.
Score all scheduled legs at fixture grain, require the full final GW for any decision ranking.
Disclose missed pairs, postponements, corrections, effective sample sizes and exposure.

Primary team metric is mean negative log probability of the joint score (10+ in the final
cell). Report goal RPS, W/D/L, clean-sheet and 3+ Brier scores and calibration, with 3+
scored and winning by 3+ kept separate. Report venue, strong attack vs weak defence,
low vs high possession and fully observed transition slices descriptively. For players
use mean discrete CRPS on the availability-mixed points distribution versus final official
points, with mean absolute xP error, appearance and 10+ reliability, top-three MID/FWD
returns and captain regret as checks. Report by position including keepers. Keep observations
paired and resample whole GWs for uncertainty. Paired trials reduce but cannot eliminate simulation
noise. Require a positive paired improvement with a 95% interval
excluding zero on the primary metric, no deterioration in the other primary metric or
aggregate guardrails, and an independent review before proposing any change. Otherwise
remain inconclusive. No automatic promotion, public export or optimizer use.

## Using the offline tools

From the research checkout, use its src directory on PYTHONPATH and run
`python -m fpl.jobs.v31_matchup_shadow --forecast <primary.jsonl> --database <path/to/forecast-source.duckdb> --output <new.json>`.
Both inputs must be from the same generation. This checks the source digest and the recorded
bootstrap and schedule, opens DuckDB read-only with external access disabled and writes a
new local research sidecar. Control mismatches, missing evidence or input changes stop the run.
The 11×11 grids use V3's capped tail. The stored conditional player distributions are
replayed on the original bounded support. The sidecar retains availability-mixed PMFs and
labels the original, venue, matchup and exposure variants separately. Never register these
engineering results as pre-deadline evidence.

For an offline single-week measurement, pass the JSON report and two complete lists of
`FinalFixture` and `FinalPlayer` records to `fpl.validate.v31_matchup_scores.score_matchups`.
The caller must independently verify schedule completeness and official finality. This pure
scorer checks the paired population and returns team and player distribution and event
metrics including positional breakdowns. The log floor is 1e-12. Points below zero and above
the support still incur error. Whole-season resampling, ranking and adoption are separate.
Independent substitutions can leave gaps in the simulation, including no replacement
for a keeper who leaves at half-time. No goal is assigned to an absent player in the
exposure arm. Keep exact lineup and availability modelling for a separate test.
