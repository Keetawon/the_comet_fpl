# Manager transfer behaviour: Top 1000 and random-sample captures

Status: research tooling, implemented 2026-12-17. It describes what managers did; it is not
a model, a model input, a BI/dashboard read model or a recommendation, and it changes no
forecast, ledger, optimizer or default.

## What it is for

Comparing how the overall-league elite and the general population use transfers, hits,
chips and timing, gameweek by gameweek: who was sold for whom, which multi-move "sets" were
popular, how many free transfers were banked, how close to the deadline moves were made,
and which captains were chosen.

## Code

| piece | role |
| --- | --- |
| `src/fpl/ingest/fpl_api.py` | `league_standings()`; `ApiNotFoundError` (a 404 subclass of `ApiResponseError`) |
| `src/fpl/ingest/manager_sample.py` | top-N / seeded random sampling, per-entry capture, resumable capture directory |
| `src/fpl/transform/manager_transfers.py` | pure: free-transfer simulation, net moves, buckets, aggregate summaries |
| `src/fpl/jobs/capture_manager_sample.py` | thin CLI for a capture |
| `src/fpl/jobs/summarise_manager_transfers.py` | thin CLI: captures to one aggregate JSON |
| `tests/test_manager_sample.py` | offline tests (`httpx.MockTransport`) |

Endpoints (all public, unauthenticated, in `config/sources.yaml`):
`leagues-classic/314/standings/?page_standings=N` (league 314 is "Overall"),
`entry/{id}/history/`, `entry/{id}/transfers/`, `entry/{id}/event/{gw}/picks/` and
`bootstrap-static/`.

## Running it

```bash
python -m fpl.jobs.capture_manager_sample top --n 1000 --picks 11-15 --out-dir data/manager_sample/2026-27/top1000
```

```bash
python -m fpl.jobs.capture_manager_sample random --n 2000 --seed 20261217 --picks 11-15 --out-dir data/manager_sample/2026-27/random2000-s20261217
```

```bash
python -m fpl.jobs.summarise_manager_transfers --gw-from 11 --gw-to 15 --capture top1000=data/manager_sample/2026-27/top1000 --capture random=data/manager_sample/2026-27/random2000-s20261217 --output data/manager_sample/2026-27/summary_gw11_15.json
```

Re-run the same capture command to resume. Exit status is 0 when every sampled entry is
`ok` or `missing`, 1 when some entries are still `error` (re-run to retry them), 2 on a
policy block or an unusable directory.

**Runtime.** Requests go through `FplApiClient`, so the `config/sources.yaml` politeness
interval applies: about one request per second. An entry costs one history request, one
transfers request if it has played this season, and one picks request per requested
gameweek it played. A top-1000 capture with picks for five gameweeks is about 7,000
requests (~2 hours); without `--picks` about 2,000 (~35 minutes). A random sample is
cheaper per id because dormant teams skip the transfers and picks calls.

## Capture directory contract

| file | written | content |
| --- | --- | --- |
| `game.json` | once, atomically | season, `total_players`, event deadlines, chip windows, season-scoped element labels/positions |
| `sample.json` | once, atomically | sample parameters and the frozen entry list (top-N rank/total at sampling time) |
| `entries.jsonl` | appended, flush+fsync per line | one raw record per entry: `status` `ok`/`missing`/`error`, raw history/transfers/picks |
| `manifest.json` | atomically, every run | params, counts, `complete`, SHA-256 of the three files above |

* The standings move every gameweek, so the top-N list is frozen at the first run; a resume
  with different parameters fails closed (use a new directory).
* A history 404 is a `missing` record (deleted team), not a failure. Other API or shape
  errors become `error` records and are retried on the next run; the latest record per
  entry wins. A policy block (`EgressBlockedError`) aborts the run.
* An interrupted append leaves at most one partial line, which the next run truncates.
* `load_capture` re-verifies every file against the manifest hashes before analysis.
* Every payload is shape-validated with the existing response models before it is kept,
  but the stored record is the raw payload.

## Privacy boundary

Entry ids identify people's teams. Captures belong in the gitignored `data/` tree and the
capture job refuses any directory under a `public`, `dist` or `dashboard` path component.
Standings names (`entry_name`, `player_name`) are not declared on `LeagueStandingRow`, so
they are dropped at the model boundary and never persisted. The summary JSON identifies
players by season-scoped element id and label and carries no entry id (tested); it is the
only artefact meant to be shared. Nothing here enters the BI export, the dashboard or an
insight request.

## Definitions

* **Random sample.** `random.Random(seed).sample(range(1, max_entry_id + 1), n)`, with
  `max_entry_id` defaulting to bootstrap `total_players`. Entry ids are allocated densely, so
  this is a uniform draw over registered teams; ids of deleted teams are recorded `missing`,
  not resampled, so the realised sample is reproducible from the seed. Most registered teams
  are dormant, so the summary adds an `_active` group for random captures: a transfer or a
  chip in the five gameweeks before the window or inside it.
* **Net moves.** The transfers endpoint is gross. A gameweek's moves are the set difference of
  its outs and ins (a buy-back cancels; A->B then B->C is one move A->C). Each net out is
  paired by following the manager's own transfer chain; any residue is paired within
  position, then in first-bought order.
* **Week buckets.** `wildcard`, `freehit`, `new_entry` (the entry's first event: the squad was
  picked, not transferred into), then `0`, `1`, `2`, `3+` net moves. Bench Boost and Triple
  Captain weeks fall in the move buckets and are counted separately as chips.
* **Sets.** Normal weeks with 2-5 net moves, keyed by (sorted outs, sorted ins).
* **Timing.** Hours from the gameweek's last transfer to its deadline, bucketed
  `<1h`, `1-6h`, `6-24h`, `1-3d`, `>3d`, over managers who made at least one net move.
* **Free transfers.** One more than were left before each deadline, capped at five; a wildcard
  or free-hit week keeps the bank without adding one; the entry's first event is unlimited.
  This is *measured*, not assumed: every recorded hit cost is checked against
  `4 * max(0, used - free)` and disagreements are reported as
  `free_transfer_rule_violations`, never corrected. On the 2026-12-17 captures (1,000 top
  plus 1,800 random entries, every event to GW15) the count is **zero**; the variant that adds
  a transfer after a wildcard/free hit produced 80 violations on the top 1000 and 399 on
  the random sample, and was rejected. A future special top-up would surface here as violations.
* **Chips remaining.** For each bootstrap chip window covering the last analysed gameweek, the
  share of managers who have not played that chip inside the window.

## 2026/27 GW11-15 read-out (captured 2026-12-17)

Aggregates from the summary job over the original capture: 1,000 overall top entries and a
seeded random draw of 1,800 ids (seed 20261217), of which 1,797 have a row in the window and
1,305 are active. Picks (captains) were captured for the top 1,000 only.

| pooled GW11-15 | Top 1000 | random, active | random, all |
| --- | --- | --- | --- |
| no move | 31.0% | 55.0% | 67.2% |
| one move | 35.3% | 21.5% | 15.6% |
| two moves | 18.9% | 12.0% | 8.7% |
| three or more | 5.8% | 8.0% | 5.8% |
| wildcard / free hit | 0.6% / 8.4% | 1.1% / 2.1% | 0.8% / 1.5% |
| took a hit | 0.8% | 6.5% | 4.7% |
| average free transfers held | 2.36 | 2.62 | |
| free transfers held when making 2+ moves | 3.10 | 2.47 | 2.47 |
| median hours before deadline | 16.0 | 25.9 | 25.9 |
| last move within the final hour / more than 3 days out | 18.8% / 9.6% | 7.3% / 26.5% | |
| Bench Boost unused in its first-half window | 1.8% | 59.5% | 68.3% |

The elite bank transfers and spend them together, almost never pay hits, move late, and
treat chips as tools to be timed (29.5% of the top 1,000 played the Free Hit in GW14).
Per-gameweek pairs, sets, ins/outs and captains are in the summary JSON. The first ad hoc
analysis required a GW11 row and so counted 1,782 random teams; including later joiners
moves the active figures by at most 0.1 point.

## Not ported

The original ad hoc analysis also tagged each pair with deadline-time context (fixture
difficulty, injury flags, recent points/xGI, price moves) from per-deadline bootstrap
state, and rendered an interactive page. Neither is in the repository: a correct port would
need point-in-time player context joined from the committed daily snapshots at each
deadline, which is separate work. These tools stay descriptive; turning manager behaviour
into a model feature would need its own point-in-time design and preregistration.
