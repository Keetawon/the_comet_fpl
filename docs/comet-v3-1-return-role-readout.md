# Comet V3.1 · Return dates and starting roles

**17 December 2026. Local conditional trial for 2026–27 GW17–20.** All 44 later
player-fixtures are pending. The comparison measures sensitivity to assumptions.
No forecasting accuracy result is available.

**Keep full role restoration experimental.** If Saka is available at Crystal Palace
in GW17, changing only the starting role takes his start chance from 46.75% to 95.25%.
His expected minutes move from 42.0 to 79.5 and his xP from 3.32 to 6.13. The model
still gives Arsenal 990 minutes. Eze loses 7.0 projected minutes, Tzolis 6.5 and Rice 6.4.

## What changed

The [protocol](comet-v3-1-return-role-protocol.md) separated two questions. First,
assume eligibility on the advisory day as well as after it. That opens eight
player-fixtures in seven matches. Second, at identical eligibility, restore only the
earlier starting input for players with three verified prior records. This applies
to 16 player-fixtures in nine matches. Keep all of GW16 fixed.

| Player | Prior starts out of three | Strictly after, xP | On or after, xP | On or after with prior role, xP |
|---|---:|---:|---:|---:|
| Saka | 3 | 9.53 | 12.85 | 24.10 |
| Ballard | 3 | 3.24 | 7.24 | 7.40 |
| Hickey | 2 | 4.08 | 4.08 | 4.86 |
| Collins | 0 | 3.00 | 3.00 | 3.39 |
| Mundle | 0 | 0.63 | 1.33 | 1.44 |
| Wilson | Unknown | 5.27 | 5.27 | 5.08 |

Totals sum the four later weeks under the assumed schedule. Inactive fixtures
contribute zero, with no conditional estimate. Under the original carried availability
all 11 injured players have zero xP. These are joint scenarios. Wilson's own starting
input stays fixed. His minutes can change when Hickey and Collins compete in the same
team. The changes for Ballard and Mundle also interact.

## Why the difference is so large

The three matches verify eligibility for the experiment. The healthy-start formula
still uses the whole prior history, including its original start-or-60-minute signal.
Only the start input is recalculated through the last verified match. Substitution,
duration and attack inputs stay fixed. The lineup sampler still allocates starts across
a feasible XI, so the raw input differs from the final start probability.

Saka started all seven matches before this spell. His first missed match, GW8, carried
a doubtful status at kickoff. That zero retained full weight and broke the regularity
rule requiring 70+ minutes in each of four recent qualifying matches. Seven later
absences were marked unavailable. Restoring the earlier history changes the raw start
input from 0.532 to 0.975. Ballard's ten missed matches all carried unavailable flags.
The same regularity rule survived and his raw input changes from 0.935 to 0.945.
The intervention also changes the absence adjustment and prior weighting. This
comparison cannot assign the whole effect to one doubtful status.

Five players lacked the prior final history at the initial injury signal. Leoni's
spell began too early for three prior matches. The initial signal uses the first
observed flag and its own news timestamp. Later notices do not rewrite the boundary.
There is a 98.8-hour gap between the daily archive and the original bootstrap. The
club and latest news timestamp must agree across that gap. A matching timestamp
cannot establish continuous injury or medical clearance.

**Next test.** Track on-day appearances, starts versus cameos and 60+ after finality.
Study doubtful non-appearances with subsequent injury evidence known at forecast time
before adopting a blanket restoration. The eight same-day cases cannot establish a
general recovery rate. A comparison of unconditional accuracy requires a separate
prospective protocol. No attacking or team parameters were tuned.

## Local reproduction and follow-up

Use the research checkout with `src` on `PYTHONPATH`. The first command accepts a new
output file only, before the original deadline. Supply the exact primary forecast,
retained source copy and corresponding joint forward-pool replay. The second command
can be repeated in fresh output directories, including after later deadlines.

```powershell
python -m scripts.v31_return_trial --forecast original.jsonl --database forecast-source.duckdb --prior GW16-20-joint.json --daily ../../snapshots/daily --history ../../snapshots/player-history/2026-27 --output GW16-20.json --workers 4
python -m scripts.v31_return_tables --trial GW16-20.json --daily ../../snapshots/daily --history ../../snapshots/player-history/2026-27 --output-dir follow-up-01
```

Both controls reproduced on all 50 fixtures, 3,415 player-fixtures and 3,415 player-weeks.
Each simulation used 2,000 draws per match. The sealed trial includes creation time and
source digests. The local recording at 17 December 08:25 UTC precedes the 19 December
11:00 UTC deadline. It has no independent external registration.

- Prior joint replay ID `81fd1a083c368857aebafbd803f9719882229a8d901d385776a942a37e274484`
- Trial SHA-256 including creation time `14f8ea65de653c4d4fedd8941359cde65dd71e130b3e94a446d5a35f857cfb6b`
- `fixtures.csv` contains the supported conditional measurements. `players.csv`
  sums the scenario decisions. `observations.json` and `follow-up.csv` keep later
  statuses and final outcomes separate from the trial. Missing observations stay empty.
