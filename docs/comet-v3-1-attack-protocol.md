# Comet V3.1 · Who gets credit for a goal?

17 December 2026 · Local engineering check, no change to the forecast formula

The initial inspection found opponent own goals in the 2026/27 archive and a scorer
for every simulated goal with pitch coverage. This investigation uses those known
facts. It does not reserve these games for an accuracy test.

## Two separate populations

1. Count 2026/27 GW1–15 once in the official GW15 player-history snapshot. Require
   closed, checked events, final scores and reconciled player and fixture records.
   Attribute players to the club in that match. On each side verify that the score
   equals player goals plus opponent own goals. Count actual FPL assists independently.
   Cross-check the retained 16 December penalty audit by fixture, clubs, venue,
   kickoff and score. Use side-level converted kicks only where measured. Never guess
   a scorer or link an assist to a particular kick. The history snapshot was
   captured after forecast origin. It is used for description only.
2. Reproduce the original GW16–20 forward-pool research control
   `81fd1a083c368857aebafbd803f9719882229a8d901d385776a942a37e274484`.
   Require the same 16 December forecast, retained read-only checkpoint, deadline,
   player pool, seed, 2,000 draws per match, match distributions and availability.
   No injury overrides. Do not pass any outcomes from step 1 to the simulator.

## Checks and interpretation

On recorded scorelines compute how many scorer credits the engine would issue
under complete pitch coverage. Show the assist budget at the existing non-penalty
and penalty probabilities assuming at least two eligible players per goal.
This is bookkeeping conditional on observed team scores. The observed assist
count cannot identify two separate assist rates. Report both gaps separately.
Do not net them into an xP correction.

On the replay record each simulated goal once, distinguishing penalty, other goal,
and an uncovered event with no eligible player. Track scorer and optional different
teammate assisting. Check against each draw's score, the engine's 0/1 involvement
probabilities, and the full original control for all fixtures, player legs and weeks.
Raw counts describe the joint simulation. For decisions divide counts by available
trials and apply the original availability once. Include unused substitutes and
absences. Keep a zero-availability player's conditional value undefined. Count
1+ and 2+ contributions directly, retaining same-player overlaps. Show the expected
goal and assist points before bonus and other components, separate from full xP.
Summed weekly probabilities describe expected weeks with returns only.

The forecast window must be recorded before the original deadline. No forecast
scoring, coefficient fitting, default changes or automated follow-up. A future
change to own goal credit must preserve the team score, opponent clean sheets and
an independent FPL assist decision. Any assessment of accuracy requires a separate
prospective comparison with fixed inputs, explicit rules and final outcomes.
