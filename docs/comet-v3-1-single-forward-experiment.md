# Comet V3.1 · One decision for a lone forward

**17 December 2026 · Engineering specification 1.** The [previous replay](comet-v3-1-lineup-readout.md)
showed a structural problem. When the only eligible forward can be replaced by a
midfielder, the timed lineup model first samples an XI with a forward and then
requires a second successful draw at the player's pooled V3 start probability.
With three one-forward XIs out of five and enough midfielders, a 44% starter
becomes a 26.4% starter. A forward on the bench can then miss almost all chances
of playing because the substitution pool prioritizes same-position replacements.

This specification precedes the new replay. Keep the original cutoff, roster,
availability, V3 parameters, history window, explicit starts, sampled exit times,
draw count, score model and per-trial random seeds. This is a sensitivity analysis.
No individual, club or result supplies a fitted parameter. Do not score or tune
on GW1–15, promote a case or modify a live prediction.

## Eligibility and selection

Use the existing [lineup experiment](comet-v3-1-lineup-experiment.md) as the control.
After drawing availability, intervene only when exactly one FPL forward is eligible
to start and the feasible observed XIs include both zero and one forward.
Do not count a fallback as an observed XI. Preserve duplicates. All other draws,
including a second available forward, keep the prior method.

1. Retain the drawn defender count and require one goalkeeper. Exchange at most
   one MID and FWD slot. A new shape must be feasible and have at most seven MIDs.
   Keep a measured shape when there is no permitted exchange.
2. Let p be the lone forward's pooled V3 outfield probability conditional on that
   availability draw. Among feasible observations let a be the share requiring a
   forward and b the share where either choice is possible. The feasible marginal
   is p clipped to [a, a+b]. On flexible observations use one Bernoulli decision
   with probability (clipped p minus a) divided by b. With no flexible observations
   retain all forced assignments. Use the same uniform draw as in the existing model.
   Neither the observed forward frequency nor availability is multiplied in again.
3. Separately, when that decision leaves the forward on the bench, allow him to
   compete for midfield exits at his existing bench weight. Enter the pool once.
   Keep the fallback for an unmatched outfield exit, a maximum of five replacements,
   complementary playing intervals and the same sampled timing method. This can
   change who replaces a midfielder. It cannot create an exit or change starters.
   FPL categories cannot identify who actually plays centrally.

## Checks and interpretation

- Compare `single_lineup` with `timed_lineup` for the selection change. Compare
  `bench_single_lineup` with `single_lineup` for the substitution change.
  Each comparison uses the same availability. Match any optional return scenario
  against its corresponding method. Keep the original V3 control and paired V3.
- Reject different available trial counts, changed team score evidence, changed
  starts for keepers or defenders, any start change in the bench test, any changed
  minutes on ineligible sides, or changed player forecasts in unaffected fixtures.
  Each linked draw must still cover eleven players, one keeper and 990 minutes.
  Opponent points may shift even when their minutes stay fixed.
- Record eligible, flexible, forced, clipped and restored draws, realized starts,
  the sums of pooled and feasible probabilities and applied midfield replacements.
  Divide the sums by mixed draws only. A doubtful second forward can make the
  full-sample estimate different from the eligible-draw estimate.
- Report start, substitute, playing and 60+ probabilities, minutes and xP separately.
  Report teammate changes, including the other midfielders. A closer match to the
  pooled assumption tests implementation only. Accuracy requires independent
  prospective forecasts and finalized outcomes, with affected cases reported
  alongside the full population. Neither V3 nor a small set of players is ground truth.

## Reproduction

```powershell
python -m fpl.jobs.v31_availability_shadow --forecast <primary.jsonl> --database <forecast-source.duckdb> --lineups --cameo-timing --single-forward --forward-subs --workers 3 --output <new-report.json>
```

Use the retained, digest-matched source and a new output path. Omit `--forward-subs`
to run the selection comparison alone. Omitting both forward flags preserves the
earlier simulations. The new specification enters the implementation hash.
