# Do penalties still matter to Comet V3.1?

15 December 2026 · Descriptive audit of finalized matches through 2026–27 GW14 · No change to forecasts

**Keep non-penalty expected goals (npxG) separate from penalty opportunities.** For a player who takes no penalties, xG and npxG are identical under V3's subtraction. Removing the separation would chiefly affect a small group of takers, where the difference can be large. A change in penalty frequency would call for checking the team penalty rate separately.

## How often were penalties taken?

The comparison uses the first 140 finalized league matches in each season, ordered by kickoff and fixture ID. This avoids losing fixtures in seasons with postponements or a missing round.

| Season | Scored | Missed, including saves and posts | Recorded attempts | Matches with an attempt |
| --- | ---: | ---: | ---: | ---: |
| 2022–23 | 30 | 8 | 38 | 36 |
| 2023–24 | 40 | 3 | 43 | 36 |
| 2024–25 | 25 | 6 | 31 | 27 |
| 2025–26 | 27 | 8 | 35 | 32 |
| 2026–27 | 25 | 4 | 29 | 27 |

There were **20.7 attempts per 100 matches** this season versus **26.25** over the preceding 560 matches. That is about 21% fewer, or roughly eight fewer penalty kicks over 140 matches. An approximate 95% interval for the rate ratio is 0.53 to 1.18 under an independent Poisson count model, using log ratio ± 1.96 × √(1/29 + 1/147). It includes an unchanged rate. Team schedules and match conditions also vary. These data cannot establish a permanent change in refereeing.

The provider reported 31 penalties won in 2026–27. Two lacked a matching attempt, in fixtures 20 and 62. The reason is unresolved. Two misses hit the post and are already counted in the four FPL misses. Those posts are omitted from the current V3 team attempt calculation. This can bias both the subtraction from team xG and the attempt rate. Keep “won”, “attempted”, “missed” and “scored” distinct.

## Who is affected?

**At least 444 of the 466 players who appeared (95%) had no penalty attempt in this period.** We identified 19 distinct takers from 26 kicks. Even if all three unresolved penalty goals came from three other takers, there could be at most 22. For the other players, removing penalties leaves their own observed xG unchanged. Team rates and competition for chances can still affect their projected points.

For at least 10 of those 19 confirmed takers, the verified penalties account for a quarter or more of their observed xG under V3's assumption. For each player appearance, V3 estimates npxG as the larger of zero and total xG minus 0.785 per penalty attempt. The team model uses 0.78. These are model assumptions. The retained player xG values are rounded. The table uses the player assumption and verified takers. Non-penalty set pieces remain included.

| Player | Attempts | Total xG | Estimated npxG | Approximate penalty share |
| --- | ---: | ---: | ---: | ---: |
| E. Le Fée | 4 | 3.99 | 0.85 | 79% |
| McGinn | 2 | 3.46 | 1.89 | 45% |
| Saka | 1 | 3.63 | 2.85 | 22% |
| Haaland | 1 | 9.82 | 9.04 | 8% |
| N. Jackson | 0 | 4.22 | 4.22 | 0% |

The league total was 419.02 player xG over 9,267 player-fixture rows. At 0.785 per attempt the 29 kicks account for about 22.77 xG, or **5.4%**. That is a small fraction of total chance creation and a large fraction of some individuals' numbers. A player losing penalty duty could retain essentially the same non-penalty threat. Past penalty attempts should not automatically follow him as future non-penalty chances.

## Confirmed attribution problem

In GW10, fixture 98, the away-side events show **N. Jackson scoring a regular goal in minute 4 and McGinn scoring a penalty in minute 48**. The current [attribution code](../src/fpl/models/v3_production_adapter.py) has to infer the taker from a list of scorers. Both pass its 0.72 xG preference. Jackson's ranking signal is 1.30 − 0.015 × 40 = 0.70. McGinn's is 0.79 − 0.015 × 17 = 0.535. The heuristic selects Jackson.

| Player, fixture 98 only | xG | npxG under current attribution | npxG using witnessed taker |
| --- | ---: | ---: | ---: |
| McGinn, code 122806 | 0.79 | 0.790 | 0.005 |
| N. Jackson, code 517052 | 1.30 | 0.515 | 1.300 |

The error shifts 0.785 npxG in each player's history and changes which player appears to have taken a penalty. It leaves club xG unchanged. This audit measured no resulting change in points. The [player model](../src/fpl/models/player_engine_v3.py) uses scaled npxG in both its long and short windows and separately allocates penalties, so adding total xG to that allocation risks double counting.

Of 140 finalized fixtures, 120 had a retained match-event record. Those records identified 22 of the 25 penalty goals. The heuristic disagreed on one of those 22. Three earlier goals lack a comparable event record. All four misses were observed in player histories. Each example in the table was checked for unobserved team penalty goals. The observed discrepancy rate cannot be generalized to all seasons.

## Proposed correction and regression checks

**Implementation update, December 15.** The [V3.1 input guide](comet-v3-1-inputs.md) describes the offline report and the two opt-in corrections that follow from this review. The original attribution and attempt conventions remain the default. The penalty constants and future calibration still need independent evidence.

1. Resolve verified event versions known by the forecast cutoff. Require unique season, fixture, side, permanent club and player, with goal counts matching the official histories. Prefer witnessed scorers. Label any fallback explicitly. A correction arriving later cannot alter an earlier forecast.
2. Reconcile scored, saved, off-target and post attempts to independent evidence. Do not silently replace missing data with zero. Check whether the 0.78 and 0.785 assumptions match the relevant provider definitions.
3. Pin the observed fixture as a regression case. With event evidence available, the penalty goes to code 122806 and the regular goal stays with 517052. Before the event's known time, the test must not use it. Add multiple takers, a shootout exclusion, a missing feed and a saved attempt that hits a post.
4. Keep the rate and taker changes separate. Check future calibration of team penalty opportunities and player returns before considering any weight change. This document does not authorize fitting or changing the model.

## Reproduction notes

Use the December 14 retained forecast source at cutoff 2026-12-14T07:25:24.941938Z and the associated finalized BI tables. Select the latest cutoff-known SDP team-side version per fixture, require the season-specific crosswalk by then and count reported positive `attPenGoal` values. Add FPL `penalties_missed` once per stable player and fixture. In the first three seasons the provider omitted many zero-like fields. Unmeasured values stay unknown. Historical counts reflect reported events and may have incomplete coverage. In 2026–27 all 280 team sides reported `attPenGoal`, and no player xG or miss values were missing. GW15 was excluded.

Match the latest hash-checked successful `match_events` payload by the same fixture, team and player codes. Verify that each penalty scorer also has a goal in the official player history. Replay only the taker ranking from revision `9f35370`. No forecasts or historical performance evaluations were regenerated.

- BI manifest SHA-256 `0c1560cc3ea5fc3f59660a1a02213b36a306ac12a553db68ae0059ee8b6e3a65`
- Fixture 98 SDP match 2645292, event payload captured 2026-11-09T05:08:21.277868Z, SHA-256 `54dea7357ec3278b179595a3affac113594ce7dd7c533139be3b738af2730b79`.
