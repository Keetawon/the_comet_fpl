# V3.1 forward competition

**17 December 2026. Local experiment, fixed before the replay.** The
[return review](comet-v3-1-injury-readout.md) identified a change of method when a second
forward was eligible. Hold the existing model parameters, draws, schedule, cutoff and
availability cases fixed. The question is whether the number of eligible forwards can
change without discarding the team's choice between a midfielder and a forward.

## Starting XI

Use the previous lone-forward model as the paired control. Change only trials with at
least two eligible starting forwards and feasible observed XIs using both zero and one
FPL forward, and no other forward count. Keep every original draw for a lone forward,
fallback shapes and clubs with a feasible two-forward XI.

1. Obtain each eligible forward's pooled outfield start probability after availability
   is sampled. The chance of using one forward is the sum capped at one. Respect the
   same forced and flexible counts as the lone-forward decision, retaining observed
   duplicates and the defender count. Use the same uniform draw for this choice.
2. If a forward starts, choose the player in proportion to the pooled probabilities.
   A forced increase first uses spare capacity up to each player's healthy cap, in
   proportion to that headroom. Only relax caps when their sum cannot meet the minimum
   feasible chance. Spread the remaining shortfall across unused room up to one.
   Preserve each player's marginal when feasible. Do not apply availability again.
3. In a zero-forward XI, let the eligible forward group compete for one existing
   midfield substitution. Give the group the sum of its bench weights and choose one
   representative proportionally using a separate stream. Leave the remaining forwards
   in the ordinary reserve pool. Never create extra departures or use a player twice.
   Preserve the previous five-substitution limit and complementary playing intervals.

## Readout

Compare original availability and isolated return scenarios for Wilson and Saka
against their matching controls. Include the joint injury case. Show changes across
all clubs, including teams with no return. Check player probabilities, minutes, expected
points and the interaction between forward selection and a return. Require unchanged
team forecasts for identical availability, keeper and defender starts, availability
draws and unaffected fixtures. Linked draws cover 990 minutes in this model.
Preserve prior variants and verify them against their saved replays.

This is a sensitivity check. The examples were already examined. No parameter search,
historical scoring, promotion, change to the live forecasts or schedule is included.
