# What if an injured player returns?

**Comet V3.1, 17 December 2026.** Compare two possible return windows with the same starting XI and substitution model. A return means the player can compete for minutes. The experiment leaves the live V3 forecast in place.

## GW17–20 transfer exposure

The input forecast carries a next-round zero through all five weeks. We hold GW16 fixed. The first scenario assumes that all qualifying players are fit for their first later fixture strictly after the listed UK date. The second waits one additional fixture per player. Both recompute the teams and the player's role in the lineup. The baseline gives each listed player zero minutes and zero expected FPL points (xP).

| Player | Club | Listed date | Earlier eligible fixtures | Earlier min | Earlier xP | Later min | Later xP |
|---|---|---|---:|---:|---:|---:|---:|
| Saka | ARS | 27 Dec | 3 | 124.8 | 9.53 | 82.6 | 6.69 |
| Larsson | FUL | 26 Dec | 3 | 105.1 | 5.43 | 70.9 | 3.65 |
| Hickey | BRE | 19 Dec | 4 | 86.3 | 4.09 | 64.8 | 2.97 |
| Ballard | SUN | 2 Jan | 1 | 74.4 | 3.24 | 0 | 0 |
| Collins | BRE | 19 Dec | 4 | 57.6 | 3.03 | 43.9 | 2.24 |
| Wilson | BRE | 19 Dec | 4 | 45.2 | 3.00 | 33.6 | 2.19 |
| Okafor | LEE | 1 Jan | 1 | 53.2 | 2.87 | 0 | 0 |
| McAtee | NFO | 2 Jan | 1 | 28.9 | 1.66 | 0 | 0 |
| Dominguez | NFO | 30 Dec | 2 | 21.0 | 1.07 | 13.0 | 0.64 |
| Mundle | SUN | 2 Jan | 1 | 10.7 | 0.63 | 0 | 0 |
| Leoni | LIV | 30 Dec | 2 | 12.1 | 0.58 | 6.5 | 0.29 |

There are 26 changed player-fixtures in the first case and 15 in the second. For four players the delay takes them beyond GW20. The zero in those rows only covers this window. No recovery probability has been estimated.

Of 66 injured players, 50 lacked a usable dated notice, four had no fixture after it and one had an expired date. Sarr's notice had already passed at forecast time. We excluded him from both cases. The 28 doubtful players retain their existing availability. Suspensions and parent-club restrictions are outside this exercise.

## What changes if only Saka returns?

GW17 against Palace is on the listed date. It stays at zero. If Saka is fit for Fulham in GW18, the simulation gives him a 47.4% chance of starting and a 14.8% chance of coming off the bench. His chance of playing 60 minutes is 43.8%. He averages 42.2 minutes and 2.83 xP for that fixture. Delaying his return to GW19 removes those projected points. The small difference from the joint scenario reflects the different opposing lineups.

| Arsenal player | Minutes with original availability | Minutes if Saka is fit from GW18 | Original xP | Fit from GW18 | Fit from GW19 |
|---|---:|---:|---:|---:|---:|
| Saka | 0 | 124.8 | 0 | 9.53 | 6.69 |
| Tzolis | 198.3 | 179.4 | 11.46 | 10.09 | 10.46 |
| Merino | 122.7 | 107.8 | 8.04 | 6.87 | 7.27 |
| Eze | 166.4 | 147.0 | 10.22 | 9.10 | 9.45 |
| Ødegaard | 314.5 | 313.5 | 20.67 | 19.60 | 19.79 |

These are GW17–20 totals. Minutes can remain nearly steady while points change because teammates share attacking opportunities. Monte Carlo variation also affects small differences.

## Why Thiago's change needs a closer look

When all three qualifying Brentford players return together, Thiago loses 63.0 projected minutes across four matches. We repeated this with only Wilson available from GW17. His return alone produces a 63.3-minute reduction. The size depends heavily on how the simulator allocates forward places.

| Method for Thiago | Wilson unavailable | Wilson available | Change in min | Change in xP |
|---|---:|---:|---:|---:|
| Paired V3.0 | 315.7 min | 314.3 min | −1.4 | −0.29 |
| Earlier V3.1 linked XI | 260.8 min | 244.3 min | −16.5 | −0.96 |
| V3.1 with lone-forward rules | 307.7 min | 244.3 min | −63.3 | −3.87 |

The latest rules apply when exactly one forward is eligible and recent starting lineups include both zero and one forward. Brentford met that condition in 6,066 of 8,000 trials across GW17–20 before Wilson's hypothetical return and zero afterwards. The earlier and latest lineup methods then give Thiago identical minutes. The 46.9-minute difference between their responses comes from that rule change. It would be misleading to interpret the full drop as evidence of competition on the pitch.

**Decision.** Keep the lineup changes experimental. The next player test should check whether the probability of using a forward can be estimated consistently as a second forward becomes eligible, then allocate that slot among the available players. Check starts and substitutions across all eligible clubs without fitting to this example.

The later-week tables include `prior_xi_delta` for the earlier lineup method, and `forward_rule_delta` for the difference between the two methods' responses to the same scenario. Together they sum to the latest lineup change apart from rounding. Every method uses its own original-availability control.

## How to repeat the comparison

Use the research checkout with `src` on `PYTHONPATH`, the retained primary forecast and its exact read-only source checkpoint. Choose fresh output names. Replace `all` with a permanent player code for a single return.

```powershell
python -m fpl.jobs.v31_availability_shadow --forecast original.jsonl --database forecast-source.duckdb --lineups --cameo-timing --single-forward --forward-subs --injury-return all --workers 6 --output returns.json
python -m scripts.v31_return_review --report returns.json --output-dir return-tables
python -m scripts.v31_minutes_review --report returns.json
```

The `fixtures.csv` table includes every leg and the unchanged opening week. The `later-weeks.csv` table sums the remaining scheduled legs per player. A total of starts or appearances is an expected count. The control uses the linked lineup model with original availability. The early and late columns show absolute values and changes from that control. A changed flag counts a direct intervention only. Teammates can move while their own flag stays fixed.

The conditional columns describe existing trials in which the player was available. They stay empty where the control had no such trials. They never infer fitness from a return date. The [minutes review](comet-v3-1-minutes-review.md) compares the original-availability methods only. All GW16–20 scores are pending.

## Verification

The original data cutoff was 16 December 2026 at 02:44 UTC. Each comparison used 2,000 trials per fixture across 50 matches, 683 players and 3,415 player-fixtures. The six original methods reproduced the [previous experiment](comet-v3-1-single-forward-readout.md) for every team fixture, player fixture and player week. All unchanged fixtures matched their corresponding controls. Linked lineups cover 990 player-minutes per simulation in a 90-minute match without dismissals.

[Experiment rules](comet-v3-1-injury-experiment.md)

- Forecast SHA-256 `349da693a89cf284ab1ae7cbf2775bba606bde62e0b021d04a7e9a0de9171fd7`
- Joint run `25156a5f34e438bb065c1239a1751854a0cc20afcb72047ec0b25e08af4ce908`
- Saka only, code 223340, run `9a49acb6d7654f9fc7fc22a2261628a2746acf984c65b892753cbdda8a23e396`
- Wilson only, code 75115, run `0dd96330d43b37e0c2f1eced9fc5b1f07d3374c688149e7adbb5944288dd0198`
