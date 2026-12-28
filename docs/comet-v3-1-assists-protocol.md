# Comet V3.1 · Who receives the assist?

17 December 2026 · Local paired engineering experiment before opening the new output

## Question and population

Earlier inspection found more FPL assists than the xA share alone would suggest
for forwards. That observation motivated the design. The three earlier seasons
are descriptive inputs. The GW1–15 outcomes and any lineup or event analysis
from this season are excluded from the new allocation rule. Preserve V3.1's
original forecast inputs, including all historical signals known at its cutoff.

Reproduce the forward-pool control from the 16 December 02:44 UTC forecast,
including all team results, players, minutes, availability, score distributions
and the [attacking credit counts](comet-v3-1-attack-protocol.md). Retain the
original 2,000 draws for all 50 fixtures. Keep the own-goal experiment separate.
Record the trial locally before GW16 closes for entries. No fitting, selection
against outcomes, deployment or optimizer change.

## Two independent scenarios

Only change the part of a player's assist weight derived from measured xA.
Creativity already has a positional conversion. Keep that conversion, actual
assists, prices, corners, priors, recency, denominator and team probabilities
fixed. Keep goalkeeper rates, missing xA and history in a different position
unchanged. Retain role-specific estimates only for outfield players with
measured minutes and xA. A measured 0.00 remains distinct from missing.

Pool the six hash-pinned FPL files from 2023/24–2025/26. Check all 1,140 matches
against player totals. For outfield position p let A, X and M be total assists,
xA and minutes. Let R be pooled outfield assists divided by pooled outfield xA.
For a recorded xA x over m minutes, compare these alternatives to x.

- **Position × xA** uses x × (A/X) / R. The historical excess scales with the
  player's own xA. A recorded zero stays zero.
- **Position × minutes** uses (x + (A − X) × m/M) / R. This is a sensitivity
  to spreading the position's excess evenly over past minutes, including
  matches with zero measured xA. The difference A − X is a modelling device.
  It cannot identify the source of an assist. Require nonnegative excess
  in the pinned population. Never clip a negative rate silently.

Shrink each alternative toward the original x with weight X/(X+C) on the
alternative. C is the mean xA of one outfield position in one prior season,
or total outfield xA divided by nine. This fixed conservative choice was not
optimized. Apply the normal model conversion to the resulting historical xA
signal. Only the assist weight can differ. No player can receive credit for
their own goal. Keep all originally unassisted goals and penalty assists fixed.

## Matching control and candidate draws

For each assisted non-penalty goal, normalize the original and alternative
weights over the same eligible on-pitch non-scorers to probabilities p and q.
Given the original recipient j, keep that player with probability
min(1, q[j]/p[j]). Otherwise draw a recipient in proportion to positive
q − p. This moves the minimum probability mass necessary to obtain q.
Choose a uniformly random subset of 32 paired replicates with randomized
rounding of the expected transfer count. Use event-specific seeds independent
of the original simulation. Recalculate bonus jointly after all transfers
in a draw, retaining ties and original score limits. Count assist, return and
multi-return events on the resulting draw including overlaps. One player can
lose and gain credit in the same match. Reconcile transfers within each side.

Report the change to assist shares using joint simulation counts and the
change to player xP using original availability once. Report positional top
tens, actual membership changes and leaders for GW16 and all five weeks.
Break exact ties by permanent code. Conditional simulations add no new
independent fixtures. A change in projected points is not evidence of accuracy.

## Follow-up

Compare only the same original players and fixtures after finality checks.
Require the entire official week and all original player results including
non-appearances. Report signed errors, MAE, CRPS, assist, return and multi-return
calibration and Brier scores by position and lead week. Keep individual role
and event coverage descriptive. Starting formations alone cannot identify a
target forward or second-ball creator. A changed schedule, absent result or
unresolved source identity cannot be treated as zero. No automatic promotion.
