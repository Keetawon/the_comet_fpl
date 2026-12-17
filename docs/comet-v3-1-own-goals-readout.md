# Comet V3.1 · Own goals and forward assists

17 December 2026 · Local paired comparison for GW16–20 with a separate assist study

**Keep the own-goal change in prospective testing.** It reduces aggregate
projected player points by 0.70% and leaves all 40 members of the top tens by
position unchanged over five weeks. That is a difference in forecasts.
The accuracy comparison needs finalized results.

## Does the correction change a decision?

| GW16–20 player | Original xP | Scorer only | Full xP | Change |
|---|---:|---:|---:|---:|
| B. Fernandes | 27.61 | 27.38 | 27.36 | −0.25 |
| Gibbs-White | 27.17 | 26.90 | 26.88 | −0.29 |
| Groß | 26.88 | 26.67 | 26.66 | −0.21 |
| Haaland | 26.74 | 26.23 | 26.22 | −0.52 |
| De Cuyper | 24.83 | 24.65 | 24.61 | −0.22 |
| McBurnie | 11.97 | 11.82 | 11.81 | −0.16 |

Changes use unrounded values. The original is the V3.1 forward-pool research
control from the [attacking study](comet-v3-1-attack-readout.md). It retains
the 16 December availability assumptions, without hypothetical recoveries.
All 50 fixtures, 683 players, 3,415 player-fixtures and 3,415 weeks reproduced.
This study changes no live predictions, team ratings, lineup rules or optimizer.

- **GW16 captaincy.** Haaland at home to Hull goes from 6.383 to 6.251 xP and
  56.45% to 55.44% for a goal or assist. Groß at home to Ipswich goes from
  6.307 to 6.249 xP. The resulting gap of about 0.002 xP is too small to act
  on. De Cuyper stays first overall at 6.355 xP.
- **GW16 defender selection.** Justin replaces O’Nien at tenth, ahead by
  0.008 xP. This is the only change in membership of the four positional top
  tens for the first week. Small differences can reflect sampling variation.
- **Five-week transfers.** The six highest ranked players overall stay in the
  same order. Haaland has the largest absolute adjustment. The full projection
  for his number of weeks with a goal or assist falls from 2.37 to 2.32.

## How the replay works

The [protocol](comet-v3-1-own-goals-protocol.md) separates two effects. In
the first scenario, the credited attacking player loses the goal points and
corresponding BPS. In the second, an opponent on the pitch at the goal minute
also incurs the own-goal deduction. Both recompute bonus across the whole match
with ties, keeping the original BPS residual draws. The score, clean-sheet
consequences, penalty goals, assist decisions and recipients stay fixed.
Actual assist eligibility depends on the underlying play. We cannot reconstruct
that play from player totals. Neither scenario adds any assist the original
simulation omitted.

The 2023/24–2025/26 official archive contains 124 own goals in 3,406 goals
across 1,140 matches. Apply this common marginal rate only through the original
non-penalty branch, dividing by one minus the relevant simulated penalty share.
The 18 own goals observed through GW15 did not determine the probability.
For each selected event, eligible opposing players are weighted by positional
own goals per recorded minute. The official season player files supplied
14 in 205,184 GK minutes, 88 in 843,159 DEF minutes, 19 in 973,063 MID minutes
and 3 in 224,257 FWD minutes. The 2024/25 forward season total exceeds the
deduplicated weekly-file sum by 17 minutes. This study uses season files
consistently. Small position counts limit individual interpretation.

The 2,000 original draws per fixture have 32 paired replicates for own-goal
uncertainty. They share the same match and availability draws. Across the 50
matches this yields 146.13 expected team goals, including 5.32 own goals,
8.31 penalty goals and 126.74 assists in the joint draws. About 4.69 assists
are retained on own goals. These totals use raw counts. Player decision
values instead condition on simulated availability and apply each original
availability probability once.

| Five-week calculation | All-player xP | Change from previous step |
|---|---:|---:|
| Original | 4,678.12 | — |
| Remove attacking credit and recalculate bonus | 4,652.36 | −25.76 |
| Also assign liability and recalculate bonus | 4,645.14 | −7.22 |

The unbounded shift from original to full is −36.42 points. Applying the original
zero floor and upper cap reduces that shift to −32.98. The combined bonus shift
is +0.17 points including ties. The model retains its approximation to BPS
for events it does not observe.

The [FPL scoring guide](https://www.premierleague.com/en/news/2174909/fpl-basics-explained-scoring-points)
describes the two-point deduction and the possibility of a credited assist.
The [Premier League BPS guide](https://www.premierleague.com/en/news/106533)
lists −6 BPS for an own goal. That BPS value is a separate research input. The
bootstrap scoring payload cannot verify it. The existing 2026/27 scoring file
is unchanged. Its vendored official scoring extract from 27 July 2026 at
01:46:09 UTC has canonical SHA-256
`79203f6828a610953c0508acc1687df558347d28c997652c14b8bf072a36ab30`.
The read-only verifier confirmed 17 fields including own goals, with no mismatch.
Seven minute thresholds, units and defensive contribution thresholds are absent
from that extract. The original scoring file documents their separate sources.
This experiment does not validate the entire ruleset.

## The stronger research lead is forward assists

| Season | Forward FPL assists | Share of all assists | Share of recorded xA |
|---|---:|---:|---:|
| 2023/24 | 168 of 1,071 | 15.7% | 10.5% |
| 2024/25 | 115 of 978 | 11.8% | 7.8% |
| 2025/26 | 107 of 942 | 11.4% | 7.4% |
| 2026/27 GW1–15 | 52 of 373 | 13.9% | 6.7% |

Each full season reconciles official player assist totals to the fixture
assist lists before computing these shares. The current period uses the
separate 16 December 03:15 UTC snapshot and GW15 positions. The three full
seasons and the current partial season have different player populations
and potentially different assist definitions. The shares are descriptive.
xA is one of several signals in V3.1. None of these differences measures
the error of a pre-match forecast.

Of 526 forward appearances, 445 had at most 0.05 xA. These accounted for
33 assists, or 7.4 per 100 appearances. The remaining 81 appearances had 19,
or 23.5 per 100. Higher xA still identifies stronger creation. Among the 33,
21 occurred without an own goal or converted penalty for the scoring side.
Eighteen occurred without either club having an own goal or penalty attempt.
Seven forwards repeated across multiple such low-xA games, contributing 19.

Hull's McBurnie recorded four assists and 0.41 xA through GW15. His assists
came against Manchester United, Chelsea, Ipswich and Crystal Palace, in games
where he recorded 0.01–0.04 xA. Those four matches had neither own goals nor
penalty attempts. This suggests investigating how FPL awards assists beyond
the signal captured by recorded xA. It cannot identify a particular action or
demonstrate a counterattacking advantage.

**Next comparison.** Hold the team assist volume and scorer eligibility fixed.
Test allocating some assist probability using independently measured historical
FPL creation by position and playing time, with shrinkage for limited evidence.
Isolate it from own goals and recovery. Check prospective goal-or-assist and
multiple-return calibration as well as points error and rank. Do not use this
season's observed position gap as a multiplier.

## Reproduction and later validation

From the research checkout with `src` on `PYTHONPATH`, supply the pinned
16 December forecast and original checkpoint. Use the archive's original
season CSV files, the prior attack trial, its penalty audit JSON and the
official GW15 package. Never overwrite an earlier run. Only the first command
is restricted to before the opening deadline.

```powershell
python -m scripts.v31_own_goal_trial --forecast original.jsonl --database forecast-source.duckdb --parent GW16-20-joint.json --attacks attack/GW16-20.json --archive ../../data/archive --output own/GW16-20.json
python -m scripts.v31_own_goal_review --trial own/GW16-20.json --history snapshots/player-history/2026-27/gw-15 --penalties attack/penalties.json --archive ../../data/archive --output-dir review-01
```

For a subsequent readout, add all five flags below to the review command with
a new output directory. The database must be the later registered source copy.

```powershell
--parent GW16-20-joint.json --bi later-bi --forecast original.jsonl --latest later.jsonl --database later/forecast-source.duckdb
```

The sealed trial was recorded at 10:26 UTC on 17 December, before the first
deadline on 19 December at 11:00 UTC. SHA-256 including recording time
`5410c5206555997f3578fcf6af8d61d0ed4c7a17177e5cf24224970bf009e16e`.
The follow-up requires an unchanged single-fixture schedule, matching permanent
identities, official finality, and all 683 points observations in a week,
including non-appearances. It reports replayed 2026/27 points, signed error,
MAE, signed and bounded CRPS and positional calibration. Missing goals or
assists withhold return metrics. All five weeks are pending. There is no
scheduled follow-up, fitting, historical model comparison or automatic switch.
