# Comet V3.1 · What happens when a club has one forward?

**17 December 2026 · GW16–20 · Development replay**

Keep both fixes together for prospective testing. The starting decision corrects a double
discount. The substitution change gives a benched forward a realistic route onto the pitch.
Neither result establishes an accuracy gain. The live V3 default stays unchanged.

## What changed for GW16?

The **prior XI** is the previous V3.1 experiment with sampled substitution lengths.
**One decision** changes the starting lineup only. **Both changes** also lets the benched
forward compete for an existing midfield substitution. V3 paired is the original method
with the comparison's trial seeds. The original V3 forecast uses its own random stream.

| Player | Method | Start | Sub appearance | Any minutes | 60+ min | Expected min | xP |
|---|---|---:|---:|---:|---:|---:|---:|
| Zirkzee | Original V3 | 44.10% | 40.50% | 84.60% | 37.70% | 39.4 | 1.84 |
| Zirkzee | V3 paired | 43.65% | 41.15% | 84.80% | 36.70% | 39.0 | 1.82 |
| Zirkzee | Prior XI | 25.75% | 0.00% | 25.75% | 22.30% | 18.8 | 0.81 |
| Zirkzee | One decision | 42.55% | 0.00% | 42.55% | 36.60% | 30.9 | 1.32 |
| Zirkzee | Both changes | 42.55% | 36.30% | 78.85% | 36.60% | 38.5 | 1.78 |
| Thiago | Original V3 | 96.55% | 2.00% | 98.55% | 87.60% | 79.1 | 4.65 |
| Thiago | V3 paired | 96.90% | 1.45% | 98.35% | 87.50% | 79.0 | 4.68 |
| Thiago | Prior XI | 77.85% | 1.00% | 78.85% | 71.55% | 65.0 | 3.85 |
| Thiago | One decision | 92.30% | 0.45% | 92.75% | 84.75% | 77.0 | 4.58 |
| Thiago | Both changes | 92.30% | 2.55% | 94.85% | 84.75% | 77.3 | 4.60 |

All probabilities include availability. Starting and coming on are mutually exclusive.
The substitute column gives the chance per fixture. It does not condition on being benched.
The 60+ column means playing at least 60 minutes.

**Manchester United.** Zirkzee was the only eligible FPL forward in all 10,000 team
trials across five fixtures. United started one FPL forward in three of their previous
five XIs. The previous method sampled that 60% chance first and then drew the pooled
start probability again. Now the choice between a midfielder and forward happens once.
The resulting target averaged 43.65% across those trials. He started 43.35% of the time.
This small difference is simulation variation. When benched, he could compete for a
midfielder's exit using his existing substitute weight.

**Brentford.** The original input gave Furo 25% availability. Thiago was the sole eligible
forward in 7,599 of the 10,000 team trials. In 1,482 of those, the sampled shape already
had seven midfielders, so a forward was required. The remaining flexible choices
preserved the pooled target in expectation. The target averaged 96.34% across the
eligible trials and Thiago started 7,314 of them. When Furo was available the prior
method stayed in use. This explains why Thiago's full-sample start chance differs
from the target in the eligible subset. Furo's own projections were unchanged.

## Five-week effect

| Player | Original V3 xP | Prior XI xP | One decision xP | Both changes xP | Prior XI min | Both changes min |
|---|---:|---:|---:|---:|---:|---:|
| Zirkzee | 10.24 | 4.68 | 7.71 | 10.21 | 95.5 | 197.0 |
| Thiago | 24.01 | 19.38 | 22.87 | 23.05 | 325.8 | 385.0 |

The large increases are relative to the prior experimental XI. Compared with the original
V3 forecast, the combined estimate moves by about −0.03 xP for Zirkzee and −0.96 xP
for Thiago. Do not add the experimental increases to published V3 points.

| Raw minutes gained or lost | GK | DEF | MID | FWD | Team |
|---|---:|---:|---:|---:|---:|
| Manchester United | 0.0 | +3.0 | −104.6 | +101.5 | 0.0 |
| Brentford | 0.0 | +1.2 | −60.4 | +59.2 | 0.0 |

The table compares both changes to the prior XI. Each row is balanced before rounding.
The largest individual offsets were Andrey Santos (−13.4 minutes), Rashford (−13.2)
and Mount (−12.1) for United and Schade (−10.7) for Brentford. Keepers and defenders
retained their starting counts. Replacement choices can still change their minutes.
The allocations reflect model assumptions about competition for minutes.

## What did teams actually do in GW1–15?

All 300 earlier team appearances reconciled with the same cutoff and starting role
counts used in the earlier descriptive review. **20** had no FPL forward starting.
In **15** of those, an FPL forward recorded positive minutes as a substitute.
United accounted for 12 of the 20 and brought on a forward in 11. Zirkzee himself
came on in eight. Brentford had only one such match and no forward came on.

The evidence supports letting a benched forward compete for minutes. It cannot settle
the exact probability. Positions come from FPL. We cannot identify the direct outgoing
player, bench eligibility for a zero-minute player, or the coach's intended role from
these records. These matches overlap the history used to construct the projections.

## Verification and limits

The replay used the retained 16 December 2026 02:44 UTC cutoff, original availability
and 2,000 trials per fixture. No hypothetical returns were applied. All four shared
methods matched the earlier run on all team fixtures, player fixtures and player weeks.
The comparison covered 50 fixtures, 683 players and 3,415 player fixtures.

- Only Manchester United and Brentford triggered the change. Hull had a prior XI
  without a starting forward but multiple eligible forwards. It retained the prior
  selection method, as did teams with only one observed forward count.
- All 40 unaffected fixtures retained exactly the same player distributions. All team
  score distributions and opponent minute counts matched. Opposing players' points
  can change slightly as scoring opportunities and simulated events move.
- Every linked draw covered 990 minutes in the model's 90-minute match without
  dismissals. The substitution comparison preserved every starter count. A changed
  replacement can affect an individual player's chance of reaching 60 minutes.
- The rule works as designed on this input. A future decision needs paired pre-deadline
  forecasts against complete final outcomes, checking start, substitute and 60+
  calibration, minute error and points distributions across more clubs and gameweeks.

Run ID `bc4717ec16d65c4b5c294a5e947690c22167e236c594cb2728815e3b4b1728e6`

Source forecast `349da693a89cf284ab1ae7cbf2775bba606bde62e0b021d04a7e9a0de9171fd7`

[Experiment design and reproduction](comet-v3-1-single-forward-experiment.md) · [Earlier lineup results](comet-v3-1-lineup-readout.md)
