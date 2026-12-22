# V3 role-change start · development readout

22 December 2026

**INCONCLUSIVE.** The candidate passed 5 of six preregistered gates on 2025–26.
Retain the V3 default. The stable-role failure prevents this candidate from
advancing under the registered protocol.
22,529 eligible outfield rows across 380 fixtures and 38 observed GWs. Full points use 29,747 archive rows. The 60+ analysis omits 3,427 goalkeeper rows and 3,791 outfield rows with short histories.

| Gate | Held-out result | Required | Decision |
| --- | --- | --- | --- |
| Control log-loss lift | +6.1054% | At least 1% | Pass |
| Candidate minus calibration | -0.008628, 95% CI [-0.010706, -0.006601] | Difference and interval below 0 | Pass |
| Position log-loss changes | DEF -8.5947%, FWD -3.7108%, MID -4.5015% | Maximum +0.5% | Pass |
| Stable-role log-loss changes | Five 60+ +1.8900%, zero 60+ -10.0276% | Maximum +1% | Fail |
| Within-GW, within-position AUC | 0.928692 to 0.933767 (+0.005075) | Delta at least 0 | Pass |
| Full-points CRPS change | -1.3784% | Maximum +0.5% | Pass |

## Out-of-fold log loss

| Cohort | n | Observed P(60+) | V3 | Calibration | Candidate | MISSED diagnostic |
| --- | --- | --- | --- | --- | --- | --- |
| 2022-23 | 20170 | 0.296926 | 0.343583 | 0.328426 | 0.323576 | 0.319840 |
| 2023-24 | 22405 | 0.271056 | 0.310409 | 0.298999 | 0.290838 | 0.286615 |
| 2024-25 | 20844 | 0.290491 | 0.324997 | 0.314208 | 0.309032 | 0.306275 |
| 2025–26 held out | 22529 | 0.267522 | 0.306964 | 0.296851 | 0.288222 | 0.283778 |

## Held-out arm results

| Arm | P(60+) mean | Log loss | Brier | Mean AUC | Full-points CRPS | Full-points RMSE |
| --- | --- | --- | --- | --- | --- | --- |
| V3 | 0.264395 | 0.306964 | 0.097020 | 0.928692 | 0.654341 | 1.950907 |
| Calibration | 0.264230 | 0.296851 | 0.095648 | 0.928641 | 0.650266 | 1.943170 |
| Candidate | 0.264236 | 0.288222 | 0.091545 | 0.933767 | 0.645321 | 1.934663 |
| MISSED diagnostic | 0.264147 | 0.283778 | 0.089607 | 0.935292 | 0.642114 | 1.928814 |

The observed 60+ frequency was 0.267522. Full-points CRPS
used signed recomputed labels, including 77 rows
below the simulator's support and 0 above it.

| Cohort | n | Observed P(60+) | V3 | Calibration | Candidate | MISSED diagnostic |
| --- | --- | --- | --- | --- | --- | --- |
| 60+ in all five | 2751 | 0.853144 | 0.410404 | 0.412498 | 0.418160 | 0.413165 |
| MISSED | 1006 | 0.208748 | 0.639673 | 0.616573 | 0.578833 | 0.499287 |
| 60+ in none of five | 13059 | 0.032851 | 0.117941 | 0.106153 | 0.106115 | 0.106028 |
| SUB | 1094 | 0.417733 | 0.751783 | 0.712994 | 0.686010 | 0.686362 |
| WON1 | 1360 | 0.630882 | 0.701640 | 0.686061 | 0.637266 | 0.636207 |
| WON2 | 930 | 0.720430 | 0.660199 | 0.671523 | 0.590795 | 0.588169 |

## Final fit

| Fit | Arm | a | b | WON1 | WON2 | SUB | MISSED |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Final | Calibration | +0.01685392 | +0.66394698 | — | — | — | — |
| Final | Candidate | -0.14953322 | +0.65682438 | +0.73975943 | +1.02267714 | -0.29787507 | — |
| Final | MISSED diagnostic | +0.01157187 | +0.66324818 | +0.57887368 | +0.85971016 | -0.46263805 | -1.01936332 |

The diagnostic includes MISSED for interpretation only. The immutable result
retains all per-GW scores, held-out position rows, leave-one-season-out
coefficients and source hashes.

Exact V3 PMFs for all 211 player-fixtures across three 2023–24 GW12 fixtures. Prefix sample PMF SHA-256 `9125ea7067aa7dadfb10023e1bd0da5b30ec28a327808a05c1a46e3decf55dda`. Max analytic versus simulated error was 0.044397 for starts and 0.036605 for 60+, below the shared 0.069811 tolerance.

Clean preregistration `3e07e672c3802fb92b0a59a1febd9525404c6d15`. Read-only archive SHA-256 `e2b3fd5d62e8196acaf2d55a5dc0b9bfcf6c1e4777d2d98d87041dbc2a7f332e`. Claim SHA-256 `a875b9c5f73d04de64b72955d6e3adb9ccc614d779fe26cefb64275290dd87fa`. Result SHA-256 `034b167e4af9c494678436098cd164481cf3eb637b8c0a6e1bef877ff905ebc7`.

The target-season roster and first kickoff are historical proxies. The replay has no historical availability status or midweek lineups. Raw next-match 60+ frequencies for two patterns had already been viewed in 2025–26. The final coefficients were fit on 2022–23 through 2024–25. The 2026–27 exploratory weeks were outside the run. The result is development evidence under these proxies.

The first unclaimed reproduction attempt stopped because the archive roster lacked the season-local team ID required by the existing minute-evidence adapter. Adding it completed the identity projection without changing the model, statistical design or inputs consumed by the base simulation. No claim or held-out score existed at that point.

See [preregistration](v3-role-change-start-v1-preregistration.md) and the
[immutable result](../results/v3_role_change_start_v1.json).
