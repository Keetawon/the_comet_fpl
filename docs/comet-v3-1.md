# Comet V3.1 · Forecast evidence and independent comparisons

V3.1 adds offline checks to the V3 forecasting system. The existing forecast settings, xP calculations, dashboard and scheduled commands stay unchanged. The [input guide](comet-v3-1-inputs.md) covers two more offline commands, separate opt-in penalty corrections and the fixture availability review. The [penalty analysis](comet-v3-1-penalties.md) explains the original evidence. These checks establish input consistency where evidence is available. Forecast accuracy remains an open question.

## 1. Check a copied forecast

Run from the checkout with the package installed or `PYTHONPATH=src`. Use original artifacts and external run records. The audit prints deterministic JSON to standard output.

```powershell
python -m fpl.jobs.audit_v3_forecast --forecast forecast.jsonl --comparison comparison.json
```

The comparison file contains the original ledger identity and the values actually used by the copy. Populate `original` from the registered run and official origin deadline. Populate `copy` from the comparator's own sources. Both run IDs identify the original forecast. Providing the same data twice cannot independently verify that a research dataset used it. The command checks consistency and marks user-declared fields explicitly.

The following schema example is synthetic and abbreviated. Replace the hashes, times, IDs and rows with the actual values. The real file needs every player and every week, including confirmed blank weeks.

```json
{
  "original": {
    "run_id": "example-primary",
    "artifact_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "recorded_at": "2026-12-14T07:31:30Z",
    "official_deadline": "2026-12-19T11:00:00Z"
  },
  "copy": {
    "run_id": "example-primary",
    "season": "2026-27",
    "origin_gw": 16,
    "as_of": "2026-12-14T07:25:24Z",
    "role": "primary",
    "bootstrap_payload_sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "bootstrap_known_at": "2026-12-14T06:13:10Z",
    "bootstrap_next_gw": 16,
    "schedule_capture_ids": ["example-schedule"],
    "rows": [
      {"gw": 16, "code": 101, "fixture_ids": [157], "raw_xp": 4.16, "adjusted_xp": 3.12}
    ]
  }
}
```

Use explicit UTC timestamps, with at most six fractional digits. Supply permanent player codes and all fixture IDs for each week. Leave a confirmed blank's fixture list empty. Use full-precision expected points. Absolute differences above 0.00000001 are reported separately for raw and availability-adjusted xP.

- Exit 0 means the supplied copy matched. Check `fixture_engines` separately. An unknown engine remains unknown even for matching values.
- Exit 1 means the copy failed or some evidence is missing or needs review. Check `reasons`, `missing`, `review`, `counts` and `discrepancies`.
- Exit 2 means a file or field cannot be interpreted safely. Resolve the source error before comparison.

## 2. Preserve score probabilities on a future approved forecast

For an authorized primary V3 forecast that already uses the SDP environment and writes a new output artifact, add `--include-v3-score-evidence` to the existing `fpl.jobs.prospective_points_v1` command. The flag is off by default. Do not regenerate an earlier forecast to backfill the evidence.

This adds the full home-by-away score probability table and home/draw/away probabilities to the existing V3 per-fixture diagnostics in `football_environment.provenance`. The saved record is versioned 3.1. It preserves the exact table used by the player simulation. The last bin on both axes means ten or more goals. V3 counts the joint 10+/10+ cell as a draw. The reader checks the configuration hash, identity, coverage, probabilities and reciprocal team rows. The extra evidence changes the new artifact's hash. It does not alter the simulated points, existing archived files or the shadow.

## 3. Compare permitted offline prices

Use one complete quote set at one UTC observation time from one provider for one regular-time market. Include stoppage time and exclude extra time, shootouts, boosts and conditional settlements. Store only quotes you have permission to use. There is no download or live connection.

```powershell
python -m fpl.jobs.compare_v3_markets --forecast forecast.jsonl --quotes quotes.json --deadline 2026-12-19T11:00:00Z --recorded-at 2026-12-14T07:31:30.727628Z
```

The supplied times must come from the official origin deadline and original recording receipt. Use the selected forecast's exact season, gameweek, fixture and permanent club codes. This example uses fictional prices.

```json
[
  {
    "provider": "example-only", "season": "2026-27", "gw": 16, "fixture": 157,
    "home_code": 14, "away_code": 6, "observed_at": "2026-12-14T07:20:00Z",
    "market": "home_clean_sheet", "prices": {"yes": 2.50, "no": 1.60}
  }
]
```

| Market | All required prices | Earliest supported forecast |
| --- | --- | --- |
| `home_clean_sheet`, `away_clean_sheet` | `yes`, `no` | Primary artifact with complete verified team rows |
| `result` | `home`, `draw`, `away` | V3.1 score evidence |
| `over_2_5`, `both_score` | `yes`, `no` | V3.1 score evidence |

The latest eligible quote wins within a provider, fixture and market. All prices must be finite decimal odds greater than one. Ties at the same eligible time are ambiguous and rejected. The cutoff is the earliest of forecast cutoff, recording and deadline, strictly before kickoff. A price available only at closing time cannot be used retroactively.

Each row gives source information and a status. Overround is the sum of reciprocal prices minus one, expressed as a fraction. The implied probabilities divide each reciprocal by their sum. This proportional adjustment is an estimate. `gap_pp` is Comet minus the implied probability in percentage points. Missing quotes and missing score evidence stay visible. An exit code of zero means the comparison ran successfully. Check `coverage` for how many rows could be compared.

## Verification boundary

The December 14 GW16–20 primary forecast (run `2a205773f829b045b9ad07166affe9e967ebf841015322fcf0851407ce6054ab`) was checked against the retained player-gameweek table, fixture legs, schedule and bootstrap metadata. All 3,415 rows across 50 fixtures matched, including the original availability adjustment. A separate smoke check used fictional prices on this older file. It retained an eligible clean-sheet quote, excluded a later quote and could not supply match-result probabilities. No bookmaker data or realized outcomes entered these checks.

See the [staged requirements](superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md) for subsequent work on player comparisons, venue splits, monitoring and the separate availability experiment.
