# Comet V3.1 deadline monitoring

**Local preview · 16 December 2026**

Use **Player prediction vs actual** to see how close the original point forecasts came to
the results. Use **Team prediction vs actual** to check the team's goal distribution and
clean-sheet probability. Both pages have a separate V3 deadline report when the saved data
includes one. Changing the existing vintage, player or club selection leaves this report
alone. It covers the full retained V3 history for this export, which may include runs
outside the list available on a phone.

## Read the evidence in order

1. **Count deadlines.** One opening gameweek gives at most one decision. The report takes
   the last eligible primary recorded by the official deadline, including a record at that
   exact time. It rejects tied latest recordings. A refresh recorded after the deadline
   cannot replace the selection. V3 incumbent shadows and earlier player engines have
   their own exclusion counts.
2. **Check the clock.** The reporting FPL capture determines whether a deadline has
   passed. Until then the latest eligible run is a preview. A locked selection can still
   be waiting for official checks. The forecast cutoff describes the inputs that were
   available. Recording time says when the prediction existed. Export time limits the
   results that can be attached. Opening a saved preview next week cannot advance it.
3. **Pick the lead.** Lead 1 means the opening week of the selected run. Lead 2 is the
   following week. The same gameweek can appear in several forecasts at different
   leads. Keep them separate. A refresh, a second fixture in a double and an extra
   player in the same game do not give independent deadline observations.
4. **Look at coverage before error.** The week must be finished and checked by FPL.
   The saved fixtures, current official record and retained export must agree. A blank,
   a changed schedule, a pending week and a missing result are counted separately.
   One missing leg removes that player's entire week. Zero covered records means the
   error is unknown. A confirmed zero-point performance remains a valid result.

For example, the 15 December export held **12 primary V3 forecasts**. Ten covered an
opening GW15 and two opened in GW16. The selected GW15 forecast was recorded on
11 December at 07:55 UTC, before the 12 December 13:30 UTC deadline. The FPL capture
knew checked results through GW14 only. All 679 GW15 player results and 20 team sides
were pending. GW16 was a preview. The older results elsewhere on the pages could not
answer how well V3 performed.

## What the numbers mean

| Question | How to read the answer |
| --- | --- |
| Did the forecast miss high or low? | Mean signed error is actual points minus forecast points. Positive means the players scored more than forecast. Opposite errors can cancel. |
| How big was the miss? | Mean absolute error counts a two-point miss as two in either direction. Both columns use the same players and signed 2026/27 replay points, including negatives. |
| Did availability help? | Compare the stored raw xP and the stored availability-adjusted xP as two means against the same realized scores. Raw xP describes the estimate if available only when the multiplier is positive and the original forecast includes a conditional estimate. With a zero multiplier, the original may store a structural zero and provide no estimate for a healthy player. A lower adjusted error does not establish that availability probabilities are calibrated. |
| How well did transfer rankings hold? | Three- and five-week comparisons use cumulative points for players with scheduled games, a consistent position and complete results in every week. Within-position Spearman correlation compares ranks of adjusted totals with actual totals. Ties share ranks. No variation or too few records leaves the correlation unavailable. |
| What happened to the captain pick? | Among opening-week players with a scheduled match and positive recorded availability, take the highest adjusted xP. Break exact ties by lowest permanent player code. Show that player's undoubled points only once complete. No replacement if the result is missing. This is a league-wide check. A manager may not own the player. |
| Did the team score probabilities hold up? | Each eligible V3 fixture side contributes the discrete version of the continuous ranked probability score (CRPS) for goals scored and a Brier score for a clean sheet. Lower is better. CRPS sums squared differences between forecast and observed cumulative probabilities across goal thresholds. Brier is squared error against 1 for a clean sheet and 0 otherwise. Other and unknown engines are counted separately. |

The two player means do not supply an availability-adjusted distribution. A recent
start, a team clean-sheet probability or an availability notice cannot supply a
forecast of playing or reaching 60 minutes. Both calibration entries remain unavailable.
Any raw distribution scores in the existing views keep their original meaning. There
is no private squad, simulated lineup, change to optimization or automatic model
selection in the report.

## Build a separate copy

Start with a verified dashboard directory, its matching retained BI export, the latest
eligible original primary V3 artifact and its exact checkpointed forecast database.
Supply **every other on-time V3 primary artifact** from that export, including refreshes
that did not win the deadline selection. Omit `--history` when the anchor is the only
eligible primary. Use original files with matching hashes. Do not regenerate an earlier
forecast. Below, the example export has three eligible primaries.

```powershell
python -m fpl.jobs.build_v31_monitor `
  --dashboard .\input\dashboard `
  --bi .\input\bi-retained `
  --forecast .\input\latest.jsonl `
  --database .\input\forecast-source.duckdb `
  --history .\input\first.jsonl .\input\second.jsonl `
  --output .\output\with-monitoring
```

Run from the checkout with the package installed or `PYTHONPATH=src`. Use a new output
directory outside all inputs. The database must be a stable read-only copy without a
write-ahead log. The BI export may come from a later ledger state than that forecast.
The builder verifies both sources separately, matches the dated bootstrap and fixture
inputs, checks original model registrations, and validates the dashboard before and
after adding the report. The same optional field appears in both monitoring files.
All unrelated files retain their original bytes. A failed check leaves the input intact.

For the combined local preview, use the approved sanitized and scoped data **first**,
then build the [player comparison](comet-v3-1-player-decisions.md), the
[matchups](comet-v3-1-matchups.md) and this report into successive fresh directories.
The existing public packaging step rejects the enriched copy. Keep that boundary in
place. A local preview with the SDP sidecar also needs its local publication status
to reference the new manifest digest. Preserve the original sidecar and release.
See the [data contract](dashboard-json-contract.md) and
[staged requirements](superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md).

## Interpretation limits

The report describes saved predictions. It cannot establish an improvement from an
implementation check or a single matchweek. Keep the pre-registered SDP health review
separate. A V3 football-engine fixture paired with an incumbent shadow does not by
itself establish eligibility for the earlier V2 comparison. Future fixture-specific
availability work remains a separate proposal. No model coefficients, projections,
historical verdicts or publication schedule change here.
