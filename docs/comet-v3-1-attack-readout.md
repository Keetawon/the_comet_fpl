# Comet V3.1 · Who gets the goals and assists?

17 December 2026 · Local analysis of 2026/27 GW1–15 and a separate GW16–20 replay

**Test own-goal handling first.** The engine correctly gives the scoring team a goal.
It awards a player goal whenever someone covers the scoring minute. In 150 final
matches, opponents supplied 18 of the 419 goals. An own goal should keep the
score, clean-sheet consequence and possible FPL assist while withholding attacking
scorer credit. The study leaves player points, team ratings and all defaults unchanged.

## What the official records show

The GW15 archive contains 9,950 unique player-fixtures, including 4,626 appearances.
Players recorded at least one goal or assist on 660 rows and two or more on 100.
The cumulative snapshot was captured at 03:15 UTC on 16 December, after the
forecast cutoff. It enters this descriptive analysis only. We used the club at
kickoff for the 25 rows that differed from a player's later registry club.

| Venue | Team goals | Player goals | Opponent own goals | Penalties scored | FPL assists | Expected assists under the allocation rule |
|---|---:|---:|---:|---:|---:|---:|
| Home | 233 | 221 | 12 | 15 | 209 | 201.74 |
| Away | 186 | 180 | 6 | 13 | 164 | 160.82 |
| Total | 419 | 401 | 18 | 28 | 373 | 362.56 |

On those exact scores with complete pitch coverage the engine would allocate 419
goals to players. The gap is 4.3% of team goals. **It is not a 4.3% error in xP.**
Goal points vary by position. Bonus, assists and opponent scoring also matter.

The final column applies the existing assist probabilities to the same scores,
assuming an eligible teammate on each goal. There were 391 non-penalty scoreboard
goals at 88% and 28 penalties at 66%. The retained source verified the takers on
25 conversions. Three unverified conversions remain in the club totals. The
10.44 extra observed assists do not identify the correct rates separately or show
that either rate should change. Never subtract the assist gap from the goal gap.

In 15 of the 18 affected team performances, FPL assists exceeded player goals.
Fixtures 11, 50, 81 and 114 each had a side whose only goal was an opponent own goal
and which still earned an assist. These are direct counterexamples to deleting
all player credit on an own goal.

## Which positions get the assists?

| Position | Actual assists | Recorded xA | Share of xA | Share of Creativity | Share of assists | Simulated assist share |
|---|---:|---:|---:|---:|---:|---:|
| GK | 1 | 0.72 | 0.3% | 0.3% | 0.3% | 0.3% |
| DEF | 82 | 71.27 | 26.0% | 25.6% | 22.0% | 25.8% |
| MID | 238 | 184.20 | 67.1% | 65.9% | 63.8% | 66.4% |
| FWD | 52 | 18.37 | 6.7% | 8.2% | 13.9% | 7.5% |

The last column uses **different games** in GW16–20. All other columns use GW1–15
and positions at the GW15 capture. The forward share of playing time was 9.3% in
the official sample and about 8.9% in the replay using adjusted minutes. Nine
forward assists and 24 across the league came on player-fixtures with recorded
xA of 0.00. A rounded zero does not explain the type of assist.

The model sets the chance of an assist separately from the choice of assister.
For non-penalty goals, the choice relies on xA, Creativity, historical assists,
priors and roles among on-pitch teammates other than the scorer. A penalty uses
a mixture of goal and assist rates. Increasing the league-wide assist probability
would leave that allocation mechanism in place. Check how official FPL assists
arise in those low-xA rows and whether the discrepancy repeats in matched future
forecasts before proposing a role adjustment. Avoid a blanket forward multiplier.

## GW16 example and player decisions

The dated research replay gives Manchester City a 63.9% home win probability,
a 21.9% draw and a 14.2% Hull win. City have a 34.6% chance of scoring at least
three goals. Hull have a 36.1% chance of avoiding defeat and a 55.8% chance of
scoring. The baseline includes venue and opponent. This example cannot establish
that counterattacking against possession teams explains Hull's chances.
Bournemouth at home to Coventry (42.0%) and Brighton at home to Ipswich (41.9%)
have higher probabilities of scoring three or more. These are team goal totals,
independent of winning margin.

| Player | Opponent | Goal | Assist | 1+ contributions | 2+ contributions | Total xP |
|---|---|---:|---:|---:|---:|---:|
| Haaland | HUL (H) | 52.7% | 8.5% | 56.5% | 22.4% | 6.38 |
| Groß | IPS (H) | 31.1% | 32.8% | 53.0% | 18.9% | 6.31 |
| Evanilson | COV (H) | 38.1% | 15.7% | 46.6% | 14.3% | 5.08 |
| De Cuyper | IPS (H) | 19.9% | 27.2% | 40.5% | 11.6% | 6.41 |
| Belloumi | MCI (A) | 16.8% | 9.4% | 24.2% | 4.7% | 3.71 |

A goal and an assist can occur together. The simulation counts at least one
contribution directly. De Cuyper and Haaland are nearly level in GW16 total
xP but have different attacking profiles. Over five weeks Haaland leads on
expected weeks with a return (2.37) and B. Fernandes on total xP (27.61).
A difference of a few hundredths is too small to make a firm selection from
2,000 draws. The original flags remain fixed throughout. These scenarios cannot
account for later recoveries, changed teams or new information.

## Evidence and reproduction

The [protocol](comet-v3-1-attack-protocol.md) keeps outcomes separate from
simulation. The role and xA breakdown and matchup examples are exploratory.
The 16 December 02:44 UTC inputs reproduced the saved forward-pool control
for 50 matches, 3,415 legs and 3,415 weeks. The parent research replay
supplies the score grids. The original scheduled artifact lacked those grids.
The replay recorded 292,267 scoreboard goals, including 16,628 penalties, and
253,476 assists in 100,000 simulated matches. Every goal had pitch coverage.
No draw gained an additional scorer or an assist from that scorer.

The replay was recorded locally on 17 December at 10:03 UTC, before the
19 December 11:00 UTC deadline. The input snapshot, model configuration,
source hashes, control identity and creation time are bound to the saved trial.
No post-deadline run may replace it. GW16–20 outcomes are pending. No fitting,
historical accuracy comparison, deployment or scheduled job was added.

From the research checkout with `src` on `PYTHONPATH`, use the exact forecast,
read-only checkpoint, parent and the pinned GW15 package at Git revision
`2031f3ba90fcb54013b581d8e9c4bbf519ffd31c`. The first command is time-limited.
The review can use the existing sealed trial later with a new output directory.

```powershell
python -m scripts.v31_attack_trial --forecast original.jsonl --database forecast-source.duckdb --parent GW16-20-joint.json --output GW16-20.json
python -m scripts.v31_attack_review --forecast original.jsonl --database forecast-source.duckdb --history snapshots/player-history/2026-27/gw-15 --parent GW16-20-joint.json --trial GW16-20.json --output-dir review
```

- `history.csv` contains 300 historical team sides. The stored xA and Creativity
  integers are in hundredths and tenths respectively.
- `matchups.csv` covers 100 future team sides. Each row's featured player has
  the highest probability of a return, breaking exact ties by permanent code.
  Score grids group ten or more goals together.
- `fixtures.csv` and `players.csv` use the original availability once. A zero
  available-trial count has no conditional estimate. Counted returns include
  unused bench players in the denominator. Weekly sums are expected counts of
  weeks with returns. Attack points exclude bonus and all other components.
- `draw-totals.csv` and the trial counts use raw joint draws for reconciliation.
  The player decision estimates use different denominators, so summing those
  estimates is unsuitable for exact score reconciliation.
- `summary.json` records both populations and fingerprints. Original trial digest
  `705e6abdafc1bb5c8c041ce293f0739bac47fab247d0cbac0036314cdd9ac9f9`.

The next comparison should keep the same team-score draws, lineups and original
availability. Test an own-goal event with no attacking scorer while preserving
assists where justified. Resolve own-goal probability, defender liability and
bonus treatment before scoring any new arm. Keep any change to assist allocation
separate so its impact can be identified.
