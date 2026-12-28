# Comet V3.1 · Fixture availability and playing time

**16 December 2026 · Offline engineering specification 1.** This is a sensitivity analysis.
The original forecast, model parameters, existing matchup experiment, scoring, optimizer and
schedule stay separate. This work does not select parameters or evaluate forecast accuracy.

## Decision and limits

How much can the *same* next-round zero affect transfer decisions if carried across the
whole forecast? Study suspended players only. Retain all baseline injury, loan and other
status inputs. A date, a news string or the passage of one week cannot establish eligibility.
Use the stored V3 forecast at its cutoff and its exact retained source copy. Reconcile the
original roster, clubs, fixtures, schedule, bootstrap, effective engine and config, and replay
every stored team and player fixture distribution. Stop on a mismatch. Conditional points
require at least one available trial. Label missing support explicitly.

Without external evidence the control remains the only forecast. An analyst may explicitly
request two scenarios for a suspended player with zero availability. Assume the player is
fit and eligible after one or after two scheduled league fixtures in chronological order.
Count no blank as a served fixture. These are hypothetical cases, independent of return
dates, competitions or a claim about the actual ban length. There is no automated clearance.

A separate caller-attested experiment uses the existing V3.1 suspension envelope with full
coverage, a verified fixture chain, dates and known times. Ignore incomplete, contradictory
or stale evidence. Treat a supplied decision as an assertion. This tool cannot authenticate
a disciplinary source or establish health, selection or starts. Label every changed leg and
its assumed input. Never mix the two scenario modes, borrow a later receipt or assign an
injury return probability. Unresolved legs retain the original input.

## Measurements

Compare the original V3 with a synchronized control and each scenario. All use the original
parameters, draw count, horizon and base seed. The original uses the stored random stream.
For isolated differences use the paired V3 control with a separate common seed per trial,
as in the [matchup experiment](comet-v3-1-matchup-experiment.md). Recompute missing starters
and the team grid as well as selection, attacking shares, defence and bonus for the whole
fixture. Hold the player timing repair, penalty changes and tactical pressure terms off.
A different roster can alter the random sequence within a trial. Small differences remain noisy.

Record available trials, starter and substitute counts, 60+ counts, minutes by role, expected
points and the full points distributions. Conditional rates divide by actual available trials.
For the decision distribution, put the unavailable probability at zero and scale the
conditional PMF by the stated availability once. Use the same convention for minutes and
event probabilities. Selection when available includes the risk of never taking the pitch.
Weekly estimates convolve complete fixture legs assuming independent fixture draws including
availability, an approximation for doubles. Blank weeks are point masses at zero. Sum means
over longer horizons without claiming independence of actual injuries or league matches.
Selection, starts and playing at least 60 minutes are distinct.

## Future validation

This replay is excluded from prospective evidence. No historic scores or future outcomes
enter it. A future separately approved protocol must freeze the cohort, sample, guardrails,
thresholds, source receipts and seeds before the first eligible deadline. See the
[stage 4 design](superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md).
Compare later-week squared xP error in the full population and the affected cohort, check
the next-week decisions separately and score minutes, 60+ calibration and player
distributions against complete final official results. Keep whole gameweeks together for
uncertainty estimates. Do not promote a scenario or export it as a live forecast.

## Run locally

Use the Python environment for this checkout and a retained, checkpointed source.
Choose a new output file each time. The command checks the forecast database digest
and rejects a write-ahead log.

```powershell
python -m fpl.jobs.v31_availability_shadow --forecast <primary.jsonl> --database <forecast-source.duckdb> --output <new-report.json>
```

- Without an extra option the report contains only the original and paired controls.
- Add `--what-if-code <stable player code>` for the two hypothetical return windows.
  An unavailable second or third leg means the corresponding scenario is omitted.
- Alternatively supply `--evidence <suspensions.json>` using the [audit envelope](comet-v3-1-inputs.md#optional-suspension-evidence).
  The conditional experiment requires a red or yellow ban with a timestamped original notice,
  a source at least as recent, one decision per scheduled fixture, a first missed match, and
  the count falling by one per scheduled match until zero. Ambiguous intervening competitions,
  unresolved transfers or amended fixtures must remain unverified. Do not infer eligibility
  from a later snapshot. Inspect the explicit scenarios map for applied legs.

The report uses permanent player and club codes. Fixture rows contain both score tables and
the exposure counts used for player estimates. Weekly p60 means at least one fixture of 60+
minutes. Weekly p_start and p_play have the same at-least-one convention. Sub appearances
do not count as starts. The zero-minute, available bench outcome stays in the conditional PMF.
