# Comet V3.1 · How soon do injured players actually play?

**17 December 2026 · Offline reference for selection decisions**

A dated injury notice helps identify a window to check again. It cannot tell us that a
player will start. In the first seven days after the advisory date, **12 of 33** players
in the sample played. Seven came off the bench. Five started and reached 60 minutes.

## 2026–27 GW1–14

Each row uses the first scheduled match in that window per player, looking up to four
gameweeks ahead of the first qualifying notice in a spell. The original schedule and
date stay fixed. Listed means FPL showed available in the last archived capture before
the target deadline. Minutes include zeroes.

| Kickoff relative to date | Observed | Listed | Played | Started | As sub | 60+ | Mean minutes |
|---|---:|---:|---:|---:|---:|---:|---:|
| Before | 31 | 1 | 1 (3%) | 0 | 1 | 0 (0%) | 1.0 |
| Same day | 46 | 7 | 13 (28%) | 6 | 7 | 6 (13%) | 14.2 |
| 1–7 days later | 33 | 15 | 12 (36%) | 5 | 7 | 5 (15%) | 16.3 |
| 8–14 days later | 38 | 21 | 20 (53%) | 10 | 10 | 10 (26%) | 25.6 |
| 15+ days later | 40 | 19 | 23 (58%) | 12 | 11 | 12 (30%) | 32.5 |

Starts and 60+ happen to coincide in these 188 observations. They are read separately.
In the full 9,267 player-fixture records, 208 starters played under 60 minutes and 10
non-starters reached 60. The Wilson 95% intervals for reaching 60 minutes in the first
two weeks after the notice are wide, **7–31%** for days 1–7 and **15–42%** for days
8–14. The groups overlap in players and differ in composition. These rates describe
matches at each offset, not a cumulative probability of having recovered.

### What the flag misses

- Of the 15 listed available in days 1–7, five started, six appeared off the bench and
  four did not play. In days 8–14 the corresponding counts are ten, eight and three of 21.
- Seven of the 13 same-day appearances came from players still flagged at the latest
  archived pre-deadline capture. A strictly-after scenario misses that possibility.
- Across all windows, 17 appearances came from flagged players. Eleven were still shown
  injured at 0% and ten of those came on as substitutes. Captures preceded deadlines
  by 2.3–24.2 hours. Updates after capture and changes before kickoff remain possible.
  We do not observe medical clearance or unused substitutes.
- Only 29 observations from nine players had a positive pre-injury median over three
  verified unflagged matches. The number reaching that level by window was 0/4, 1/6,
  2/7, 3/6 and 3/6. That is too sparse for a player-specific recovery curve.

The [protocol](comet-v3-1-recovery-protocol.md) fixed the windows and selection rules
before inspecting the rates. Across 68 players and 73 qualifying spells, 77 repeat
player-window observations were set aside before looking up outcomes. Of 215 remaining
targets, 24 lay beyond the archive and three involved a changed club. The other 188
from 66 players have verified results. The 188 do not represent 188 independent injuries.

## GW17–20 reference cases

The [forward-pool experiment](comet-v3-1-forward-pool-readout.md) assumes all qualifying
players become available together under the same timing rule. The 16 December inputs
give 44 later fixtures across 11 players. Each fixture gets a historical reference
excluding that player's own records. The existing simulation has 2,000 trials in each
of the 26 fixtures strictly after the player's listed day. In the other 18 fixtures
there are no if-fit trials. They stay blank. GW16 is unchanged.

| Joint scenario if available | Start | As sub | Play | 60+ | Mean minutes |
|---|---:|---:|---:|---:|---:|
| Wilson, GW17 at Ipswich, +7 days | 18.8% | 27.3% | 46.0% | 16.7% | 20.4 |
| Saka, GW18 at Fulham, +3 days | 47.4% | 14.8% | 62.2% | 43.8% | 42.2 |

Both fixtures fall in the same historical window. They have different competition for
minutes even if both players are fit. Saka's GW17 at Crystal Palace falls on his listed
date. There is no conditional simulation for that match. Multiplying a team's simulated
minutes by the share listed available would ignore flagged appearances and count some
selection risk twice. No rate here adjusts xP, ranks or optimizer inputs.

**Next test.** Preserve the original forecasts and record actual status and minutes
when final. A separately specified prospective test should include same-day appearances
and verify whether pre-injury starting role improves estimates of starts versus cameos.
Use status updates close to deadline where available. Hold off on attacking or team
parameter changes while measuring the playing-time effect. No accuracy claim or live
adoption follows from this descriptive work.

## Reproduction

Run from the research checkout with `src` on `PYTHONPATH`. Use the workspace snapshot
archive. Omit `--report` for historical tables alone. The output directory must be new.

```powershell
python -m scripts.v31_recovery_review --daily ../../snapshots/daily --history ../../snapshots/player-history/2026-27 --report ../../data/artifacts/outputs/comet-20261217-v31-competition/GW16-20-joint.json --output-dir ./data/recovery-review
```

- `observations.csv` keeps target identities, capture times, original fixture details,
  status, minutes and exclusions. Missing outcomes remain empty.
- `rates.csv` gives numerators, denominators and Wilson intervals for each binary measure.
  `summary.json` adds mean minutes, source and table fingerprints and replay identity.
- `cases.csv` keeps reference rates separate from conditional simulated minutes.
  Probabilities are fractions. Start and substitute probabilities share a denominator.
  `if_fit` fields are meaningful only when `if_fit_trials` is positive.
- The historical daily archive digest is
  `00a29a90d943743380b8acf25dcedaddd64c188820c58452022328dd018f5ecb`.
  Joint replay `81fd1a083c368857aebafbd803f9719882229a8d901d385776a942a37e274484`.
