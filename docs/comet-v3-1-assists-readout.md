# Comet V3.1 · Who gets the assist?

17 December 2026 · Local comparison of two assist allocation rules for GW16–20

**Keep the original forecast in use. Watch the position × xA rule first.**
It preserves more of the original allocation while testing the historical
forward pattern. The minutes rule changes about three times as many assist
recipients. No GW16–20 results were available to establish accuracy.

## How much changes?

| Measure | Original V3.1 control | Position × xA | Position × minutes |
|---|---:|---:|---:|
| Forward share of simulated assists | 7.54% | 8.16% | 8.36% |
| Midfielder share | 66.36% | 66.35% | 66.33% |
| Defender share | 25.77% | 25.14% | 24.98% |
| Goalkeeper share | 0.34% | 0.34% | 0.34% |
| Assists changing recipient | — | 0.83% | 2.76% |
| Players moving by at least 0.10 xP over five weeks | — | 12 | 79 |
| Players retained in the four positional top tens over five weeks | 40 | 40 | 40 |

The 0.10 xP threshold describes the scale of the changes. It is not an
accuracy or adoption criterion. All three calculations use the original
forward-pool research control with fixed availability. Team scores, goal
scorers, assist counts, penalty events, substitutions and minutes are identical.
The own-goal study is separate. There is no additional tactical adjustment.

### Captaincy and transfers

For GW16 De Cuyper leads Haaland by 0.026 xP in the control. Haaland then
leads by 0.041 xP under the xA rule and 0.110 under the minutes rule.
These gaps are too small for a confident decision. As a scale check, the
two original distributions imply standard errors near 0.113 and 0.115 xP
for the two means, or 0.161 xP for the original gap assuming independent
fixture draws. Both availability inputs were one. This measures Monte Carlo
noise only. It is not an interval for model quality or for the paired change.

Over five weeks B. Fernandes leads all three calculations. The minutes
rule moves Haaland from fourth to second overall. Both rules keep the
same positional top ten members in GW16 and for the five-week total.

| Player | Original GW16–20 xP | xA rule | Minutes rule |
|---|---:|---:|---:|
| B. Fernandes | 27.612 | 27.603 | 27.296 |
| Groß | 26.877 | 26.895 | 26.629 |
| Haaland | 26.740 | 26.875 | 26.932 |
| De Cuyper | 24.826 | 24.707 | 24.520 |
| Thiago | 24.243 | 24.489 | 24.419 |
| Evanilson | 21.110 | 21.318 | 21.305 |
| Damsgaard | 17.741 | 17.700 | 17.365 |
| McBurnie | 11.975 | 12.024 | 12.064 |

Thiago gains the most under the xA rule (+0.246). The minutes rule gives
Damsgaard the largest absolute change (−0.375). It shifts probability toward
players with playing time but little measured creation. That requires future
evidence, especially for the midfielders and defenders whose credit falls.

## What we tested

The [protocol](comet-v3-1-assists-protocol.md) defines both alternatives.
The engine already converts Creativity by position. We kept that signal,
past FPL assists, penalty eligibility, set pieces and player priors intact.
Only the measured xA contribution to non-penalty assist weights can change.

The prior uses 1,140 historical matches and 2,991 reconciled assists
in 2023/24–2025/26. Goalkeepers are excluded from the positional calculation.
The outfield pooled conversion was 1.387 recorded assists per xA. We pulled
each role estimate toward the original by one average position-season of xA.
For forwards the resulting weight on the alternative was 43.7%. This is a
design choice without fitted hyperparameters. Missing xA, a recorded zero
and a historical appearance in another position are handled separately.

- **Position × xA** scales the creation signal using the role's historical
  ratio relative to the pooled ratio. The forward xA input rises about 22.7%
  after shrinkage. That factor affects only one part of the player's assist
  weight. A recorded zero stays zero.
- **Position × minutes** allocates the role's historical excess of FPL assists
  over xA in proportion to historical minutes before scaling and shrinkage.
  This can assign more weight to a low-xA player who regularly plays.
  It does not alter future minute projections.

We reproduced the control for 683 players across 50 fixtures in five
gameweeks, covering 3,415 player-fixtures. The 100,000 original draws contained 292,267
goals, 253,476 assists and 10,894 penalty assists. Each original draw was
reused in 32 paired allocation replicates. Only an existing non-penalty assist
can move, among teammates on the pitch other than the scorer. Every club
retains its raw assist total in each fixture. The decision values condition
on available draws and apply the availability probability once. Summed xP
can move slightly due to bonus ties, score limits and availability weighting.

## What the event feed can establish

The GW1–15 audit compares official FPL player-fixtures with provider events
using permanent player, club and fixture identities. The provider's event and lineup feeds lack GW1–2.
The event comparison withholds fixture 40 for inconsistent scorers. The separate
lineup comparison withholds fixture 126 for inconsistent starter tags. Each
covers 129 matches. They have different exclusions.

| Forward assists in verified event matches | FPL | Also in provider data | Only in FPL |
|---|---:|---:|---:|
| Player recorded at most 0.05 xA | 25 | 16 | 9 |
| Player recorded more than 0.05 xA | 15 | 12 | 3 |
| All verified matches | 40 | 28 | 12 |

The remaining 12 of 52 official forward assists have missing or conflicting
provider evidence. A credit in FPL alone cannot establish the play type or
reason for the disagreement. A provider match indicates that the same player
received the credit in that fixture. The shared cases show that the pattern
extends beyond differences between the two sources.

McBurnie recorded four FPL assists in games with 0.01–0.04 xA. The provider
also credits him in GW4 at Chelsea (34th minute), GW9 at home to Ipswich
(58th) and GW12 at Crystal Palace (80th). GW1 against Manchester United has
no matching source. All three verified lineups list him alone in the front row.

Of 257 verified FPL forward starts, 230 were alone in front, seven in a pair,
five in a front three and 15 in a deeper row. Starting position is too coarse
to measure aerial hold-up play or second-ball creation. The records lack
individual headed passes, lay-offs and possession sequences. Club-level counts
cannot be assigned to individual players. Leave those labels out of selection.

The role study uses a separate official capture at 03:15 UTC on 16 December
and retained provider data available by 02:44 UTC. This later official capture
never enters the new forecast rules. The earlier GW1–15 assist evidence
motivated the study, so it cannot serve as independent validation.

## Reproduce and score later

Run from the research checkout with `src` on `PYTHONPATH`. Use the original
forecast, its retained checkpoint, the paired lineup parent and attack trial
from the [attacking study](comet-v3-1-attack-readout.md). The first command
must complete before the original deadline. Never replace a recorded trial.

```powershell
python -m scripts.v31_assist_trial --forecast original.jsonl --database forecast-source.duckdb --parent GW16-20-joint.json --archive ../../data/archive --attacks attack/GW16-20.json --output assists/GW16-20.json
python -m scripts.v31_assist_review --trial assists/GW16-20.json --parent GW16-20-joint.json --output-dir review-01
```

The separate role check takes the pinned GW15 player-history folder and the
retained original 16 December checkpoint. Supply fresh output paths.

```python
from pathlib import Path
from scripts.v31_assist_roles import report
from fpl.jobs.v31_replay import write_report

roles = report(Path("snapshots/player-history/2026-27/gw-15"), Path("forecast-source.duckdb"))
write_report(Path("roles.json"), roles)
```

The sealed comparison was created at 10:47 UTC on 17 December, before the
19 December 11:00 UTC opening deadline. Its SHA-256 including creation time is
`2def2fee3df6ff17a13f39cbf7195718a9ad982f9dd8f2724ff617def1ff94a5`.

For a later review add `--bi later-bi --forecast original.jsonl --latest later.jsonl
--database later/forecast-source.duckdb` to the review command with a new
output directory. The scorer checks the whole week, registered inputs, team
and player identities, fixture schedule and finality. It includes players
with zero minutes. Any missing points, goals or assists holds the week pending.
It reports signed errors, MAE, signed and bounded CRPS, within-position
ranking and Brier scores for assists and one or multiple attacking returns.
The single origin cannot validate a general seasonal improvement. No automatic
promotion, scheduled run, forecast publication or live database change occurred.
