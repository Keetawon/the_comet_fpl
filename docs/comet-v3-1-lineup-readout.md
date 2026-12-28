# Comet V3.1 · Who gets the minutes?

**2026/27 · GW16–20 · Offline research · 17 December 2026**

**Keep V3 as the default.** Linked substitutions account for a full XI. The timing experiment also allows short appearances. Starting decisions remain sensitive to the way the model counts FPL positions. Score the forecasts on unseen gameweeks before using these changes for transfers or captaincy.

## 1. Do the minutes add up?

The 16 December, 02:44 UTC forecast covers 50 fixtures, 683 players and 3,415 player fixtures. Each comparison uses 2,000 trials per match. For the same availability scenario, the team score distributions are identical. The player model reallocates playing time and scoring opportunities.

| Method | Team minutes¹ | Starts | Subs | Minutes per sub | Subs under 10 min |
|---|---:|---:|---:|---:|---:|
| Original V3 | 962.06 | 11.000 | 3.44 | 18.56 | Unrecorded |
| V3 with paired draws | 961.97 | 11.000 | 3.44 | 18.55 | Unrecorded |
| V3.1 fixed times | 990.00 | 11.000 | 4.20 | 19.92 | 0% |
| V3.1 sampled times | 990.00 | 11.000 | 4.20 | 19.17 | 23.1% |
| GW1–15 observed² | — | 11 | 4.42 | 18.39 | 27.5% |

¹ Raw player minutes per team and match. Every linked trial has eleven distinct starters, one goalkeeper, balanced exits and entries and 990 minutes in the model’s 90-minute match without dismissals. The two V3 numbers are averages. Rounding the start count can hide occasional missing or extra starts.

Individual decision estimates use the known availability probability multiplied by the mean of available trials. Their team totals average 989.94 in the timed case. The slight difference from 990 comes from Monte Carlo sampling. Use raw counts for conservation.

² Of 1,326 positive-minute non-starters in 300 earlier team appearances, 364 played fewer than ten minutes. This describes the input season. It overlaps the five recent matches used to sample durations, so agreement cannot demonstrate accuracy. Official rounding, dismissals and very late appearances affect comparisons.

## 2. If Murillo returns, who loses minutes?

The original FPL snapshot gives Murillo zero availability. The following cases assume he becomes fully available after one or two scheduled league matches. Neither his health nor his clearance is established. Each row compares against the same method with original availability. Negative entries are net minutes lost by other players.

| Assumed fit | Method | Murillo | Other DEF | MID | FWD | Net team | Murillo xP |
|---|---|---:|---:|---:|---:|---:|---:|
| GW17 | V3 paired | +339.5 | -125.0 | -114.1 | -44.4 | +56.1 | 16.47 |
| GW17 | Fixed | +340.5 | -339.0 | -0.7 | -0.7 | 0.0 | 16.34 |
| GW17 | Sampled | +340.7 | -339.4 | -0.7 | -0.6 | 0.0 | 16.37 |
| GW18 | V3 paired | +254.1 | -92.7 | -86.6 | -32.5 | +42.4 | 12.95 |
| GW18 | Fixed | +254.8 | -253.9 | -0.5 | -0.5 | 0.0 | 12.85 |
| GW18 | Sampled | +255.0 | -254.1 | -0.4 | -0.5 | 0.0 | 12.85 |

The table uses raw simulated minutes. Goalkeeper minutes did not change. The earlier availability report used probability-adjusted individual means, which explains the slight difference in the V3 net.

### Biggest changes for Forest teammates if fit from GW17

| Teammate | Role | Minutes before | Minutes after | Change | Change in xP |
|---|---|---:|---:|---:|---:|
| Milenković | DEF | 322.5 | 164.9 | -157.6 | -6.28 |
| Aina | DEF | 128.0 | 50.6 | -77.4 | -3.38 |
| Diomande | DEF | 420.5 | 370.6 | -49.9 | -2.05 |
| Netz | DEF | 120.7 | 81.8 | -38.9 | -1.59 |
| O.Richards | DEF | 20.3 | 6.7 | -13.6 | -0.67 |

The role concentration comes from the selection rules. It does not establish who the manager will drop. Opponent minutes were unchanged. Points can move for both sides because the absence assumption also changes the team forecast.

## 3. Where selection still looks fragile

These are the largest GW16 changes in expected minutes between paired V3 and the sampled lineup model under original availability. Starts and minutes include the chance of being unavailable.

| Player | Club | Opponent | V3 start | V3.1 start | V3 min | V3.1 min | V3 xP | V3.1 xP |
|---|---|---|---:|---:|---:|---:|---:|---:|
| Milenković | NFO | EVE (H) | 35.65% | 69.85% | 31.6 | 64.5 | 1.32 | 2.72 |
| Welbeck | CHE | AVL (H) | 34.20% | 67.55% | 32.2 | 54.6 | 1.98 | 2.80 |
| Zirkzee | MUN | ARS (A) | 43.65% | 25.75% | 39.0 | 18.8 | 1.82 | 0.81 |
| Aina | NFO | EVE (H) | 7.45% | 26.85% | 5.8 | 25.4 | 0.26 | 1.15 |
| Igor Jesus | NFO | EVE (H) | 60.63% | 36.08% | 50.5 | 31.0 | 2.41 | 1.52 |
| Gonzalo | FUL | LEE (A) | 63.05% | 37.05% | 54.6 | 35.6 | 2.50 | 1.79 |
| Diakité | BOU | COV (H) | 0.10% | 6.85% | 0.7 | 16.1 | 0.07 | 0.86 |
| Thiago | BRE | NEW (H) | 96.90% | 77.85% | 79.0 | 65.0 | 4.68 | 3.85 |
| Strand Larsen | CRY | SUN (A) | 46.20% | 27.10% | 43.1 | 29.2 | 2.08 | 1.83 |
| Giles | HUL | MCI (A) | 67.70% | 50.55% | 59.5 | 46.3 | 1.79 | 1.45 |

**Why Zirkzee moves.** Manchester United started no FPL-classified forward in two of their five sampled XIs. Their only available forward then faces an additional selection draw in a one-forward XI. This can count similar uncertainty twice. Investigate a single joint selection decision before accepting the lower starter estimate. FPL positions cannot identify who actually plays through the middle.

All 20 clubs supplied five observed XIs. In the sampled control the formation fallback was used in 0.00% of team trials. Starter caps had to be relaxed in 14.93%. A midfielder took the lone forward slot in 2.15%. Cross-position changes made up 1.98% of replacements.

## 4. What the timing experiment isolates

The fixed method pairs changes at 45, 52 or 74 minutes. The sampled method replaces the last group with club-specific durations of 1–30 minutes from recent observed outfield substitutes. Teams provided 10–25 such observations. The method retimed 82.2% of all substitutions. It does not enforce a number of stoppages or model added time.

All matched players kept the same starts, substitute appearances and 60+ counts. Across all 3,415 player fixtures, timing alone changed expected minutes by 0.23 and xP by 0.011 on average in absolute terms. The denominator includes unavailable players. Changes in event sampling can add noise to small point differences.

The V3 to V3.1 comparison also changes goal exposure. Players receive scoring or concession credit according to whether they were on the pitch at each goal. Keep the timing-only comparison separate from selection effects.

## Comparison guide

Use **v3** for the original forecast. Compare **if_fit_after_1** and **if_fit_after_2** to **paired_v3**. Compare **lineup_if_fit** cases to **lineup** and **timed_lineup_if_fit** cases to **timed_lineup**. Compare timed variants against the matching fixed cases to isolate timing.

The four-worker replay matched all shared fixtures, player legs and weekly estimates in the earlier availability and single-worker fixed lineup runs. No retrospective score or future status informed these scenarios. Future validation needs paired pre-deadline forecasts and complete final results, including starter and 60+ calibration, minute error and full points distributions.

Run ID `1ac3555b66fb2386f9790e1c5fd02b921ee35a670f1a4319efab85ba6803fc12`

Source forecast `349da693a89cf284ab1ae7cbf2775bba606bde62e0b021d04a7e9a0de9171fd7`

[Experiment design and local invocation](comet-v3-1-lineup-experiment.md).
Reproduce this run with `--lineups --cameo-timing --what-if-code 575476 --workers 4`
on the retained forecast and its matching, checkpointed source. The two explicit
return cases use the original roster and the same reported absence for GW16.

The earlier GW1–15 context uses the same retained source, point-in-time player
history and original finished fixture list. Group by season, permanent club and
fixture. Require the scheduled identity and eleven recorded starters. Count players
with starts equal to zero and positive minutes as substitutes. Include all 300 team
sides, including those with a red card. This comparison did not affect the original
fixed-time specification. See the addendum for its role in the follow-up.
