# Comet V3.1 · Own goals in a paired scoring replay

17 December 2026 · Local engineering protocol before reading the new projections

The 18 opponent own goals through GW15 motivated the investigation. Do not use
this count, any historical forecast residuals or any of the GW16–20 observations
to set the probability or choose the arm. This study checks mechanics and the
size of the change. It has no automatic adoption or accuracy verdict.

## Inputs and limits

Use the 16 December cutoff and original forward pool in the
[attack protocol](comet-v3-1-attack-protocol.md). Reproduce the original 2,000
draws per fixture. Require exact fixture and player control parity including
expected points, distributions, minutes, lineups and attacking contribution counts.
Freeze the experiment before the GW16 deadline. Do not update the live model.

Use 2023/24 through 2025/26 only for the own-goal frequency and positional
exposure. Require 380 final matches per season with official scores reconciled
to player goals and opponent own goals. The fixed aggregate is 124 own goals
per 3,406 scoreboard goals. This descriptive proportion predates the forecast.
No opponent, club or player multiplier is estimated. Preserve penalty goals.
For a side with simulated penalty share q, the non-penalty probability is
(124 / 3406) / (1 − q). Reject an infeasible or unmeasured input. This preserves
the assumed marginal own-goal probability across the original goal draws.

## Paired comparison

1. Keep the original forward-pool control, including its availability assumptions.
2. For a selected non-penalty event, remove the attacking goal and its scoring BPS.
   Preserve the original assist or absence of an assist. Keep the goal minute,
   score and clean-sheet consequences. Repeat bonus allocation for all active
   players and apply the original support bounds. This isolates attacking credit.
3. On those same events, also assign the own goal to an opposing player who
   covered the goal minute. Weight each eligible player by prior positional own
   goals per minute. Apply the configured own-goal deduction and the separate
   research BPS assumption. Repeat the same match-wide bonus and support steps.
   This arm tests the additional effect of defensive liability. No event may
   be assigned to a player who was off the pitch.

The existing assister remains eligible even though the hypothetical attacking
scorer was originally excluded as an assister. The actual pass or deflection
cannot be inferred. Keep the assist mechanism fixed in both arms. No penalty,
lineup, goal time, save, defensive action or card is resampled. Bonus uses the
existing simulated BPS and tie handling. Report changes before and after the
engine's zero floor and upper cap.

Within each draw use 32 equally weighted replicates, with a separate deterministic
random stream per fixture and draw. Randomly round the expected count of selected
replicates for each goal and choose distinct replicates uniformly. Sample each
event independently, allowing multiple own goals in a match. Replicates integrate
the own-goal uncertainty only. They are not additional team simulations or
independent fixtures. For decision estimates divide by available trials and
apply the original availability once.

## Readout and follow-up

Report aggregate goal conservation, the untouched penalty and assist counts,
position, individual and same-position ranking effects, and leaders for GW16
and GW16–20. Use full precision for ordering, then permanent code to break ties.
Do not infer a tactical advantage or choose individual weights from these results.
The separate forward-assist analysis uses final GW1–15 matches for description.

Future comparisons require final checked matches, unchanged fixture and player
identities, the original cohort including non-appearances, and complete legs.
Keep signed actuals separate from bounded-support outcomes. Compare weekly
mean absolute error and distribution scores on the same rows, with return and
multi-return calibration by position. Keep the two adjustments separate.
A single five-week horizon shares players and match outcomes. No production
decision should rest on that one window.
