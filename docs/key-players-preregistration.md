# Preregistration: key-player absence (`key_player_absence_v1`)

**Status at commit: preregistered, held-out seasons NOT scored.** This document,
`config/key_player_absence_v1.json`, `src/fpl/models/key_players.py` and
`scripts/key_player_study.py` are committed first. The evaluation then runs once from a
clean worktree into `results/key_player_absence_v1.json`. No production default, forecast,
frozen evaluation or optimizer input changes, whatever the outcome.

## Question

When a club loses a key player, does its next match change, and does knowing *who* is
missing beat the rule V3 already uses?

V3 lowers a club's scoring rate by `exp(-0.30 * 0.22 * minutes share)` for every regular
midfielder or forward who is out, and raises the opponent's by `exp(0.22 * 0.25 * minutes
share)` for every defender or goalkeeper. The leading scorer and a holding midfielder cost
the same. No measurement of these constants was found in `docs/` or `results/`.

## Game

The squad is a cooperative game. Credit is additive expected goal involvement (xG + xA per
90, shrunk to V3's price priors, weighted by the share of matches started in the club's own
75-day rating window). The Shapley value of an additive game is each player's own term.
Criticality is the marginal loss `v(N) - v(N \ A)` with `v = (remaining credit)^attack`.

## Arms, frozen on 2022-23 to 2024-25

1,846 team-sides, both clubs with at least four earlier matches that season, measured xG.
Each arm multiplies the same V3 engine rate, refitted before each gameweek's first kickoff on
archive inputs. Every arm gets its own development level so that none is charged for bias.

| Arm | Correction to the log rate | Known before the FPL deadline |
|---|---|---|
| `null` | none | yes |
| `v3_rule` | production constants on V3's own headcount | yes |
| `key_player` | `0.2388 * log(1 - lost credit)`, opponent `+0.0414` per defender start lost | yes |
| `xi_value` | `0.6465 * log(credit of the named XI / usual credit)` | **no** |

`v3_rule` and `key_player` always see the same absentees: V3 regulars (three or more rows
this season, 45% of the last ten matches' minutes) with zero minutes.

## Held-out evaluation, once

2025-26 and 2026-27 GW1–17. Loss: Poisson deviance on team xG (primary, less noisy) and the
negative-binomial log score on goals (`r = 14`, V3's dispersion). Fixture-cluster errors;
10,000 fixture-bootstrap draws, fixed seed.

| Gate | Passes when |
|---|---|
| P1 lineup value is real | held-out slope of `log_xi` has a 95% interval above zero |
| P2 absence moves the match | held-out slope of `log(1 - lost credit)` has a 95% interval above zero |
| P3 credit beats the headcount | paired xG deviance gain over `v3_rule` has a 95% interval above zero and goals do not get worse |

An interval wholly below zero is REFUTED. Anything else is INCONCLUSIVE.

Reported without a gate: each season; the leading-creator event study; and 2026-27 again with
absentees taken from the last daily capture before each real deadline
(`availability_multiplier < 0.25`), the only slice free of hindsight about who missed out.

**Expected power.** Development t statistics of 4.6 and 2.4 shrink to about 3.2 and 1.7 on
half the matches, so P1 should resolve and P2 has roughly a 40% chance. P3 has about 20%. An
inconclusive P3 is the likely result and would not show that the two rules are equal.

## Limits fixed in advance

- Zero minutes is hindsight and mixes injury, suspension and rest. It is not a causal design.
- About 25 feature variants were tried on the development seasons before these were chosen,
  so development fits are optimistic. The held-out seasons were not scored for any of them.
- V3's constants were chosen by an undocumented process that may have seen 2025-26. That
  favours `v3_rule`.
- Archive replay lacks SDP box touches, shots, penalties, cards and rest hours.
- The archive stores `starts = 0` for every player before 2022-23 GW16. The study treats those
  values as unmeasured and uses 60 minutes instead.
- 2021-22 has no xG and is used for ratings only.
