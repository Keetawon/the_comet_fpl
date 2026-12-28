# Comet V3.1 · A doubtful absence can change who starts

**17 December 2026.** Keep the current published forecasts. Take the narrower weight-only
change forward for prospective testing. It distinguishes a plausible injury absence from
a selection zero without automatically reviving an earlier role. This is a candidate for
testing. No accuracy improvement has been demonstrated.

## What changed in the replay

The [protocol](comet-v3-1-doubtful-protocol.md) uses the [earlier return trial](comet-v3-1-return-role-readout.md).
Every scenario assumes availability on or after the listed day in GW17–20. All GW16
forecasts stay fixed. Start probabilities below are conditional on that assumption.
The first column is the existing calculation under that same assumption. The next
three changes are cumulative.

| First eligible game | Current | Weight only | Add absence counts | Add regularity |
|---|---:|---:|---:|---:|
| Saka GW17 | 46.75% | 53.60% | 53.60% | 88.20% |
| McAtee GW19 | 31.40% | 33.80% | 66.10% | 66.10% |
| Wilson GW17 | 18.75% | 20.95% | 17.95% | 17.95% |
| Dominguez GW18 | 12.50% | 14.15% | 20.50% | 20.50% |
| Collins GW17 | 14.10% | 15.40% | 15.40% | 15.40% |
| Hickey GW17 | 22.45% | 23.55% | 23.55% | 23.55% |

Saka's GW8 absence had a doubtful flag and the subsequent seven had injured flags.
Reducing only the influence of that first zero uses the existing 0.08 weight. Counting
it as injured also for the four-match regularity test reactivates the 0.935 minimum
on his starting input. The lineup still has to allocate 11 places. Across GW17–20
Saka moves from 12.85 to 14.56 xP with weighting alone and to 22.44 with the regularity
rule. The separate full prior-role scenario gave 24.10.

McAtee's GW14 reclassification brings the count of consecutive zeros treated as
selection absences below two. The penalty disappears. Wilson reaches three injury
absences, triggering a different penalty. These rules can move in opposite directions.
Collins, Hickey and Wilson compete in the same lineup. Joint changes can also affect
players with unchanged personal inputs.

Six players had a doubtful missed fixture followed by at least one injured 0% missed
fixture with matching injury wording, news timestamp and club. Their controls covered
21 eligible player-fixtures. Okafor and Larsson had different injury descriptions.
Ballard, Leoni and Mundle had no qualifying doubtful zero. Use the original status
version known by kickoff, then only subsequent evidence available at the 16 December
cutoff. The matching labels at kickoffs and at the forecast cannot prove the medical
cause or exclude a change of diagnosis between observations.

## Actual returns available through GW14

Of 204 first observed injury-flagged absence sequences, 99 reached a verified appearance.
The first appearance necessarily involved minutes. The second and third columns of
follow-up include zeros. The same players contribute to all three means in each row.

| Observed misses | First returns | Starts | As sub | 60+ | Matched players | Average minutes on return → next match → third match |
|---|---:|---:|---:|---:|---:|---|
| 1 | 35 | 14 | 21 | 12 | 33 | 43.5 → 41.6 → 43.2 |
| 2–3 | 38 | 15 | 23 | 14 | 36 | 45.7 → 52.9 → 54.0 |
| 4+ | 26 | 4 | 22 | 3 | 25 | 23.6 → 32.6 → 37.6 |

Follow-up ended before a verified return for 105 players. The archive ended on 62
paths, including five after a return. A further 35 ended with an unflagged zero,
11 with an unsupported flag and two with club changes. Injury wording varied within
12 sequences. These counts measure consecutive observed flagged misses. They cannot
identify a single medical condition or how long an injury lasted.

For 136 players the immediate preceding appearance could not be established. In
the restricted group with a preceding appearance, seven returned after four or more
misses and all seven came off the bench. Only six had three follow-up fixtures.
Across the broader group of 25 long-absence paths, only two had three verified prior
unflagged matches available before the injury signal. Only one had started all three.
Do not turn these means into an automatic minutes schedule for a regular starter.

## Reproduce or observe

From the research checkout with `src` on `PYTHONPATH`, the first command requires
the exact retained 16 December forecast and its checkpoint. The second can be run
again after finality with a new output directory. Never replace a saved trial.

```powershell
python -m scripts.v31_doubtful_trial --forecast original.jsonl --database forecast-source.duckdb --parent ../prior/GW16-20.json --output GW16-20.json --workers 5
python -m scripts.v31_doubtful_review --trial GW16-20.json --daily ../../snapshots/daily --history ../../snapshots/player-history/2026-27 --output-dir observations-01
```

Both controls reproduced across 50 matches, 3,415 player-fixtures and 3,415 player-weeks.
The trial was recorded locally on 17 December at 08:57 UTC before the 19 December
11:00 UTC deadline. All 44 later observations are pending. No automated follow-up,
external registration, training, published forecast or optimizer change was made.

Trial digest including creation time
`cd16fec5eecc72c0198b6242480459154bd98a159dfea69b08d58aa301f85490`.
