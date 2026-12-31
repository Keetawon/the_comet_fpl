# THE COMET FPL

[Key players](docs/key-players-game-theory.md) measures what a club loses when a
leading creator is missing and lists the most critical players at all 20 clubs.
The shareable gameweek preview on the Summary page names who is out.
The scheduled forecast is unchanged.

[Comet V3.1 assist allocation](docs/comet-v3-1-assists-readout.md) compares
two position-aware alternatives for 683 players. A separate check reconciles
forward assists and starting roles against the match event and lineup feeds.

[Comet V3.1 own goals and forward assists](docs/comet-v3-1-own-goals-readout.md)
compares two scoring adjustments across 683 players. A separate four-season
study examines the share of FPL assists credited to forwards.

[Comet V3.1 goals and assists](docs/comet-v3-1-attack-readout.md) reconciles
official GW1–15 goals and assists and shows team and player probabilities for
GW16–20 using the original availability assumptions.

[Comet V3.1 doubtful absences](docs/comet-v3-1-doubtful-readout.md) compares
how three lineup rules handle missed matches. It follows 99 observed returns
through GW14 and keeps those observations separate from prospective scenarios.

[Comet V3.1 return dates and starting roles](docs/comet-v3-1-return-role-readout.md)
tests same-day availability and a return to the prior starting role separately.
All GW17–20 results are conditional. Actual appearances are pending.

[Comet V3.1 recovery evidence](docs/comet-v3-1-recovery-readout.md) follows 188
player-fixtures around dated injury notices. It separates FPL status from actual
starts, substitute appearances and 60+ minutes, with 11 later player examples.

[Comet V3.1 forward competition](docs/comet-v3-1-forward-pool-readout.md)
compares Brentford and Hull projections when two or more forwards compete for one
starting place. The [injury notice audit](docs/comet-v3-1-injury-coverage.md)
checks whether the archived return dates can be followed across deadlines.

[Comet V3.1 injury returns](docs/comet-v3-1-injury-readout.md) compares two possible
return windows for GW16–20. The [minutes review](docs/comet-v3-1-minutes-review.md)
checks starts, appearances and minutes once official results are final. Both tools run locally.

[Comet V3.1 lone forwards](docs/comet-v3-1-single-forward-readout.md)
compares starting decisions and substitute chances for clubs with one eligible forward.
Both changes are offline experiments.

[Comet V3.1 starting XIs and linked substitutions](docs/comet-v3-1-lineup-experiment.md)
tests how a returning player changes teammates' minutes. The offline replay checks that
eleven players cover every minute and compares the same team forecasts and availability
assumptions. The scheduled model stays unchanged.
See the [GW16–20 results and limits](docs/comet-v3-1-lineup-readout.md).

[Comet V3.1 availability and minutes](docs/comet-v3-1-availability-experiment.md)
separates selection, starts, 60-minute chances and points for each fixture. Its offline
suspension scenarios keep fitness assumptions separate from the published forecast.

[Comet V3.1 matchup experiments](docs/comet-v3-1-matchup-experiment.md) compare the
original forecast with venue, opponent style and player timing changes on a retained
source copy. The local replay includes a second seed to show simulation noise.

[Comet V3.1 forecast checks](docs/comet-v3-1.md) cover the offline copy audit, optional score
probabilities and independent market comparisons. The [V3.1 input guide](docs/comet-v3-1-inputs.md)
explains how to verify penalty takers and attempts, read availability by fixture and compare
home and away matchups. See also the [penalty attribution review](docs/comet-v3-1-penalties.md).

[Comet V3.1 player decisions](docs/comet-v3-1-player-decisions.md) explains the optional local
Players preview. Compare two players over the same one, three or five gameweeks and see
how the original availability report affects rankings. The live forecast stays on V3.

[Comet V3.1 venue comparisons](docs/comet-v3-1-matchups.md) show the home and away
records behind **GW Matchups**. Compare attacks with opposing defences, see the sample
size and check how the club performed against other opponents in the same tier.

[Comet V3.1 deadline monitoring](docs/comet-v3-1-monitoring.md) shows which forecasts
reached a deadline and which results are final. Compare the two stored player xP values
on the same sample and check team scores separately on the two accuracy pages.

Start here for the active V2 workspace. Open
[THE-COMET.code-workspace](THE-COMET.code-workspace) in your editor; it hides generated
caches and local data without deleting them. On the owner machine the entry path is
`D:/Personal/workspace/the_comet_fpl/.worktrees/v2`.

From that workspace, use the existing-host shortcuts:

```powershell
./scripts/comet.ps1 start    # Dashboard + optimizer, using the registered primary forecast
./scripts/comet.ps1 refresh  # Capture -> forecast if due -> dashboard export -> build
./scripts/comet.ps1 status   # Capture health + next scheduled run
```

`start` serves the dashboard at <http://127.0.0.1:4173/> and the local optimizer API
at <http://127.0.0.1:8765/>. These are local-only services. `refresh` checks for changed
match data, official schedule/next-GW changes, or a forecast at least 24 hours old.
When due, it creates and registers an immutable primary/incumbent-shadow pair before
exporting. See [forecast automation](docs/forecast-automation-2026-10-05.md).
Use `-WhatIf` with `start` or `refresh` to inspect the action without executing it.
The editor's **Run Task** menu exposes the same three commands.

| Location | Purpose |
|---|---|
| `src/fpl/` | Python ingestion, storage, models, jobs and validation |
| `dashboard/` | Existing web application |
| `config/` | Versioned policies and scientific contracts |
| `tests/` | Python regression checks |
| `scripts/` | Host and development shortcuts |
| `docs/` | [Documentation index](docs/README.md) and retained research history |
| `results/`, `snapshots/` | Retained evidence; preserve frozen artifacts |
| `data/` | Local generated artifacts, not the operational database default |

Operational databases, predictions, receipts and private optimizer state live under
`D:/Personal/fpl-operations`. Source code remains in this V2 checkout. The main checkout
and the separate FBref worktree are retained; do not use them for these host commands.
See the [workspace/path guide](docs/workspace-organization-2026-09-16.md),
[operations runbook](docs/sdp-primary-operations.md), and [dashboard guide](dashboard/README.md).

Current scientific boundaries and historical verdicts remain governed by
[AGENTS.md](AGENTS.md); [DEV-ROADMAP.md](DEV-ROADMAP.md) owns delivery order.
The material below is retained development history, not a current startup checklist.

<details>
<summary>Historical development record — retained verbatim</summary>

# FPL points-prediction system

**Descriptive attacking-usage scouting (2026-09-08).** A current-season JSON/CSV export
shows same-position xG/xA usage, long/recent context, observation depth and a defender
watchlist. The frozen predictive V1 verdict remains **REFUTED**; this capability changes
no forecasts or optimizer decisions. See the [scouting guide and commands](docs/player-attacking-usage-scouting-2026-09-08.md).

**Owner-directed architectural adoption (2026-09-07, V2 branch only). SDP-backed V2 is the primary
football-environment architecture. Historical experimental verdict remains INCONCLUSIVE under
its frozen gate. Incumbent retained as operational fallback and prospective shadow comparator.**
This is the explicit operational exception to earlier default-freeze statements below. Player
challengers are not promoted; H saves remains shadow-only. Daily capture and pre-deadline refresh
use actual cutoff-known SDP versions with strict health checks and incumbent fallback.
See the [decision](docs/sdp-primary-architecture-decision-2026-09-07.md) and
[commands/runbook](docs/sdp-primary-operations.md). No main merge or default-branch change is authorized.

The next operational phase audits fixture fallbacks, rechecks required incomplete provider
history, preserves exact pre-deadline replay inputs, and records paired primary/incumbent-shadow
forecasts before official deadlines. See the [remote capture package](docs/sdp-primary-remote-runtime.md)
and [prospective evidence contract](docs/sdp-prospective-evidence.md). Remote deployment awaits an
authorized runtime; no new player-component research is started during this evidence-collection phase.

**Local SDP operations / revision PIT (2026-09-06).** Strict team observations now retain and
select complete stats and fixture-metadata revisions known at the cutoff; tactical features
roll over that selected vintage, never over multiple revisions as separate matches. Latest-only
reporting marts stay separate. The new locked/backed-up `python -m fpl.jobs.daily_pl_sdp`
requires explicit operational `--db` and `--runs`; `--raw-only` preserves capture while staging
is deferred. See [the revision-PIT and local daily runbook](docs/pl-sdp-revision-pit-and-local-daily.md).
No default consumer or frozen model result is changed. The owner permits new model research
without requiring an earlier 1% win; new evaluation criteria must still be frozen beforehand.

Produces, for every FPL player and gameweek, a **full distribution of fantasy points** —
not a point estimate — because the three questions a manager actually asks have three
different answers:

| Question | Statistic |
|---|---|
| Who do I transfer in? | `E[points]` over the next N gameweeks |
| Who do I captain? | `P(total points >= 10)` through an exact cumulative gameweek endpoint |
| Is this differential worth it? | exact cumulative downside/upside probabilities and deadline ownership |

A single `xP` answers only the first.

**V2 (2026-09-04): a football-first prediction engine is implemented development-only, alongside
V1 rather than instead of it.** V1 is untouched — no model, config, frozen result, candidate
document, ledger row or prospective default changed. V2 inserts the layer V1 never had: it models
the football match environment first (`Premier League / FPL data -> football data layer -> football
engine -> fixture environment -> FPL component engine -> full points distribution -> decision`),
with `FixtureEnvironment` as the contract between the two halves. Because the V2 component engine
produces the composer's existing input type, the composer, artifact contract and optimizer are
unchanged. **Both V2 candidates failed their pre-registered gates and are left as committed**: the
team environment reached +0.2867% against a 1% bar with a 2021-22 regression, and GK Saves V2 —
which replaced V1's identity treating shots faced as a deterministic function of goals conceded —
is refuted in the regime that matters, winning the two pre-xG seasons and losing every season after
them. See `docs/v2-architecture.md` and `docs/v2-team-engine-development.md`. The first real Premier
League SDP capture was validated on 2026-09-05: six configured seasons, 1,921 match-stat payloads,
and an exact measured fixture crosswalk now populate the V2 football fact alongside
`fpl_archive`. This new evidence does not reinterpret the frozen V2 evaluations or license a
historical point-in-time rerun; see `docs/pl-sdp-real-provider-validation-2026-09-05.md`.

The first isolated real-SOT successor completed its single retrospective outer evaluation and is
**inconclusive, not promoted**. On 2,280 team-sides / 114 folds, adding REAL SOT to the exact goals+xG
control improves mean log score only 0.0374%, far below the frozen 1% bar, and regresses slightly in
two of three seasons. `RetrospectiveBackfillView` remains validation-only and preserves the original
September 2026 capture time; production PIT, forecasts, dashboards, and optimizer still require
`known_at <= as_of`. See `docs/v2-real-sot-development.md`.

An owner-authorized missing-SOT audit now corroborates all 42 omissions in the scored seasons
without replacing raw NULLs or imputing team averages. A separately named SOT-only successor is
preregistered in `docs/v2-corroborated-zero-sot-design.md`: it uses a validation-only interpreted
column, the unchanged estimator/control/grid, and one new clean-provenance development run.
The first result and every prospective default remain frozen.

That successor has now completed its single clean run: **INCONCLUSIVE**, with only **0.0612%**
log-score lift over goals+xG (1.488525 versus 1.489436), below the unchanged 1% bar and with a
small 2024-25 regression. CRPS improves 0.1298%; overall PIT-80 improves slightly. Raw values,
the old results and all live models remain unchanged. See
`docs/v2-corroborated-zero-sot-development.md`; no territory candidate is licensed by this result.

**Current status: the data foundation, development-only forward pipeline through Stage E,
append-only forecast/outcome ledgers, BI semantic contract version 6, ten established dashboard
files at schema version 9 plus two provisional preview files at schema version 1, atomic static
publish boundary, and eleven-route dashboard are implemented; no forecast component
or squad recommendation is promoted as production-valid.** Player/team deep analytics and exact,
separate player/team prediction-versus-actual monitoring are implemented development-only.
Deterministic insight summaries now appear on all eleven routes, with an optional evidence-bound,
explicit-opt-in server-side language renderer on exactly seven public analytical routes. This P2.4
implementation changes no forecast default or frozen evaluation. Automated contract, test, build,
lint, and HTTP gates pass for the latest analytics/Players refinement; its final interactive
responsive in-browser visual verification remains pending because no controllable browser was
connected to the implementation session.
Phase 1 Candidates V1 and V2 were fitted under the fixed walk-forward contract and correctly not
promoted. Candidate V3's development result was invalidated for leakage; its leakage-safe successor
V4 was evaluated once and also missed the fixed gate, so `trailing_goals_attack_defence` remains the
Stage A model. Phase 2's minutes Candidates V1/V2/V3 are development-only; V2/V3 fail the frozen
starter-ranking gate. Phase 3's team-coupled, minutes-gated attacking Candidate V3 is the best
development-evaluated candidate but remains unpromoted. The exposure-weighted successors have each
now had their single historical development run and neither is promoted: goals V4
(`exposure_weighted_xg_team_share_attacking_goals_v4`) misses its aggregate bar at -0.44% and ties
V3 (-0.01%), though it wins both guardrails and gains monotonically in the xG-covered seasons
(+1.24% / +5.03% / +7.14%) while the two pre-xG seasons drag the pooled figure down; assists V2
(`exposure_weighted_xa_team_share_assists_v2`) clears the baseline bar at +1.85% but is **behind the
V1 already in the composer** (-0.11% log). V2 wins the bounded guardrails by separating players far
more aggressively than V1, but every confident reliability bucket over-predicts in both models and
V2 puts five to ten times as many rows there, which the log score charges for and a bounded
quadratic score does not -- resolution bought with reliability, not a narrower distribution.
Stage D v3 composes the components by seeded Monte-Carlo and awards bonus through a joint
per-fixture BPS simulation across both clubs.

The prospective job now emits a reproducible, provenance-bearing JSONL artifact containing one
full-points distribution per `(season, gw, code)`. Stage E consumes only that artifact and produces
a deterministic legal squad, lineup, captain, bench, and bounded multi-GW transfer plan. Both are
explicitly development-only. The provenance-guarded Stage D EV walk-forward backtest has now been
**run once** under contract 1.2 over the final ten observed gameweeks of 2025/26
(`results/ev_backtest_2025_26_gw29_38.json`). Its headline is negative for the current default: the
**V1 diagnostic comparator outscores the V3/coupled primary on every scored metric** (log 2.0510 vs
2.0899, NDCG@20 0.7926 vs 0.7762), the primary's one apparent win being aggregate calibration
(EV/actual 1.0163 vs 0.9473). It decides nothing -- the comparator is pre-registered as a diagnostic
and not a gate, and the run carried the composer P(play) double-gating defect plus historical
roster and first-kickoff cutoff proxies. **That calibration win has since been measured to be two
errors cancelling**: the composer applied P(play) twice and destroyed 11.11% of all goal and assist
mass, which offset an over-prediction elsewhere; with the defect fixed the same rows give EV/actual
1.0430. The frozen artifact keeps its defective numbers and is not re-run. A component
decomposition then showed the composer accurate to -0.5% across what it actually models, with the
residual bias being the unmodelled cards / own goals / missed penalties, and identified a second
real defect: the goals-conceded penalty was charged in full to short appearances. **That is now
also fixed** -- conceded goals are binomially thinned to a measured per-bin on-pitch exposure
(0.344 / 0.813 / 1.0, which is *not* minutes/90), cutting the clean-sheet and penalty errors by 66%
and 58%. Both repairs move the aggregate total the wrong way, because it was previously near zero
only through offsetting errors; the residual is now concentrated in the unmodelled negative
components (417 points) and a low-scoring-window regime effect. See
`docs/phase4-composer-p-play-double-gating-fix.md`.

**A third defect explained the composer's under-dispersion, and is also fixed.** The frozen run's
PIT-80 coverage of 0.7404 against a nominal 0.80 traced to the trailing-five minutes estimate being
a raw `counts / n` over at most five rows: every marginal took one of six values, and
`P(play) = 1.000` was routine. Measured over 101,306 point-in-time rows, a raw `5/5` actually
predicts appearance **0.897** and a raw `0/5` predicts **0.039**, so nailed starters had no lower
tail and fringe players no upper tail. `models/minutes_shrinkage.py` replaces it with a
point-in-time Dirichlet posterior whose concentration was fitted on 2021-22..2024-25 with 2025-26
held out, plus a separate regime for zero-appearance windows. On the same 8,224 rows:
**PIT-80 0.74538 -> 0.79985**, CRPS +2.46%, mean log score +51.59%, clean-sheet error -0.4%. MAE
regresses 3.73%, which is the expected point-versus-distribution trade and is reported rather than
omitted. Unlike Stage B's shrinkage candidates it *gains* rank resolution (within-position AUC on
`P(60+)` +1.02%), because the raw estimator tied pure-absence and substitute-only windows together.
See `docs/phase4-composer-minutes-shrinkage-fix.md`. On the first live 2026/27 GW1-5 run -- the
cross-summer boundary the estimator was never fitted against -- the degenerate `P(play) = 0.0` is
gone (0 of 570 players, was one on the raw estimator), but the boundary surfaces a bounded, narrow
under-prediction: a nailed starter rested through the May dead rubbers has an all-zero window mapped
to the out-of-side floor, and the `0.7 * prior + 0.3 * recent` blend caps him at ~0.71 (Vicario
0.576 against a 0.816 prior). It is left unfixed before GW1 -- conservative, ~1-7 players, and a
change to a measured-optimal blend -- and recorded in
`docs/phase4-season-boundary-appearance-underprediction.md`. The no-transfer pruning defect is
fixed, and the optimiser now emits an immutable, provenance-bearing decision artifact whose reader
revalidates legality offline. Before operational use, horizon availability semantics and future
price/selling-value handling remain explicit unmeasured scenario gaps. The append-only ledger now
retains player-gameweek, player-fixture, and team-fixture forecast vintages, with finalized outcomes
attached separately. The versioned BI semantic/star export, atomic Parquet/static-JSON publish
boundary, platform/custom-plan separation, lock/exclusion flow, and dashboard are implemented
development-only. Dashboard read-model schema v9 retains the backend-convolved cumulative player
xP, `P(<=2)`, and `P(>=2/4/6/10/15)` endpoints and adds separate exact player/team forecast
monitoring. Player-gameweek comparisons require the complete official gameweek and all forecast
fixture legs; a partial double gameweek is never scored. Team attack CRPS uses its exact stored
goals PMF, defence CRPS uses the opponent's exact stored PMF, and clean-sheet Brier uses the
published clean-sheet probability. xP may be summed in the browser; probabilities never are, and
raw PMFs stay out of the bulk payload. It also publishes normalized finalized player- and team-
fixture actuals only for each published forecast season and its immediate predecessor when observed.
The UI exposes explicit chronological `Actual from` / `Actual to` Season–GW endpoints over only the
selected run's forecast season and its actually published immediate predecessor. It defaults and
resets to the latest five page-wide ended gameweeks, including labelled provisional observations.
At 2026-27 GW1, for example, the range runs from 2025-26 GW35 through
2026-27 GW1. It includes every published key between the selected endpoints without inventing
absent gameweeks. A main-table aggregate crosses the season boundary only when those displayed
endpoints explicitly do so. It retains both double-gameweek legs and joins cross-season player
rows only by stable `code`. It never backfills a player outside the shared range. That observed
scope is shown once above compact stat headers, while a sortable raw
`xP GW{Forecast From}` column defaults descending to support starter/bench review; complete DGW
legs are summed, blanks are zero, and missing evidence remains unavailable. Expand a player to see
the fixtures behind the selected Actual range, newest first. The first five fixtures appear
immediately. **Show all** reveals the remaining fixtures, including any extra double-gameweek legs.
Switch that player's detail to **Latest 5 GWs** to compare recent form without changing the main
table. Player detail includes `Match` (season/GW, fixture-time Club, and kickoff date) plus
`Opp (H/A)`, then observed xG/xA/xGI/DC/BPS. Identities are resolved within each season against the
exact fixture, whose kickoff is the canonical presentation timestamp, so a transferred player is
never labelled from the selected forecast vintage's current club. Fixture Matrix detail includes
opponent, venue, official
GF/GA, source-row xG/xGC, summed BPS, and raw DC actions. Permanent `code` / `team_code` identities
are the only cross-season joins; newcomers and promoted clubs without prior-Premier-League rows
remain shorter rather than receiving substituted history. Future fixture
drill-down stays on Next GW. Possession and shot counts are unavailable in the approved sources,
and the existing unpopulated FBref defensive-actions path cannot supply them, so no proxy is shown.
The forecast values are raw
and availability-unadjusted, with independent gameweeks an explicit composition assumption. The
emitter validates full precision first, then transports named values in six-decimal compact rows;
the browser only decodes their versioned field order. The dashboard exposes nine read-only
analytic/decision routes, including Player/Team analytics and separate Player/Team prediction vs
actual pages, plus Plan Builder and a browser-only Squad Draft sandbox. Analytics charts use
concise edge-aware tooltips and per-view reading notes while retaining full provenance in their
accessible labels and tables. Player analytics excludes only forecast-marked cold starts by
default, with an explicit include control; this changes reporting eligibility, not xP. The legacy
`#forecast-vs-actual` hash aliases the player page only. The local, development-only manager path
now reconstructs
a public manager squad into an immutable private capture, applies current bank/purchase/selling
values and remaining free transfers, and can optimize transfers from the first forecast
gameweek. Squad Draft remains bound to one exact forecast vintage and recorded rules snapshot,
enforces roster shape and club caps, reports deadline-price cost and xP, and deliberately does not
enforce the standard budget; it can now be seeded manually, from an optimized plan, or from an
exact manager capture;
the Players form repair is implemented in code/tests with view-specific starts, xG/90, xA/90,
bonus, BPS, DC, clean-sheet, on-pitch goals-conceded, saves, and xGC columns. Those defensive
fields are backward-looking observed form only; future player-level saves/DC/GC/xGC forecasts
remain unavailable and are never synthesized from club primitives. A failure-atomic local
development database rebuild and atomic BI/static republish completed on 2026-08-19, so the fields
were visible in that local generation; migration alone would leave existing rows NULL. That dated
refresh did not itself satisfy or replace the historical final-deadline capture. Plan Builder
supports both fresh-squad
custom scenarios and local manager-ID own-team transfer planning. The public endpoint does not
expose purchase/selling prices, so the manager path currently supports GW1-started entries only,
reconstructs them from committed GW1 launch prices plus public transfer replay, maps season-scoped
elements to stable player codes, and fails closed on incomplete provenance or a selectable-player
registry mismatch. Authenticated My Team access, hosted manager
accounts, future price changes, and production validation remain open.
The official 2026/27 payload confirms 17 configured scoring fields, and official published
rules now confirm the seven thresholds/units that payload omits. Two edge cases remain
explicitly unexercised, so the ruleset is not described as fully validated. The Phase 1
evaluation contract is defined before model fitting — see [Phasing](#phasing).

---

## Quick start: clone to populated database

```bash
git clone <this repo> && cd the_comet_fpl

# 1. Environment (Python 3.12, uv)
uv venv --python 3.12
uv pip install -e '.[dev]'

# 2. Download the archive and build the database (~2 minutes, ~20 MB downloaded)
uv run python -m fpl.jobs.build_db

# 3. Verify
uv run pytest
```

`build_db` downloads five seasons from the
[vaastav/Fantasy-Premier-League](https://github.com/vaastav/Fantasy-Premier-League)
archive into `data/archive/`, lands them into `data/fpl.duckdb`, and builds every layer.
It is idempotent — rerunning produces the same database — and failure-atomic. The job clones
the existing database into a sibling work file so append-only live snapshots survive, applies
declared additive schema migrations with new historical values left NULL, rebuilds the
archive-derived layers there, and uses one atomic replacement only after success. If the
production database changes during the build, promotion aborts and preserves the newer file.
Add `--refresh` to re-download.

Then:

```bash
uv run python -c "
import duckdb
con = duckdb.connect('data/fpl.duckdb', read_only=True)
con.sql('SELECT * FROM mart_fact_team_match LIMIT 5').show()
"
```

### Requires network access to

- `raw.githubusercontent.com` — the historical archive
- `fantasy.premierleague.com` — the live API, for `daily_snapshot`

If the live API is unreachable, `build_db` and the whole test suite still work: they use
the archive only. **No test requires network access at all** — the suite is skipped or run
against vendored fixtures. See [Snapshots (R5)](#snapshots-r5).

---

## Layout

```
config/       sources, scoring, data quality, and versioned evaluation contracts
src/fpl/
  artifacts/  stable prospective-points and optimizer-decision transport contracts
  ingest/     archive.py, fpl_api.py, live_snapshot.py, snapshot_files.py
  storage/    db.py, schema.sql
  transform/  crosswalk.py, facts.py, quality.py
  features/   pit.py   -- point-in-time access layer (R4)
  models/     scoring plus Stage A team, Stage B minutes, and Stage C attacking models
  optimize/   Stage E squad, lineup, captain, and bounded transfer planning
  validate/   walk-forward folds, metrics, baselines, harnesses, and guarded dev runners
  jobs/       build/load/snapshot plus prospective forecast and optimiser entry points
tests/
.github/workflows/               -- CI plus daily and finalized-history R5 capture
```

V2 adds, without disturbing any of the above:

```
config/pl_sdp_metrics.yaml            football metric dictionary (exact verified keys + fallbacks)
config/v2_*_evaluation.yaml           pre-registered V2 contracts
src/fpl/ingest/pl_sdp.py              Premier League SDP client
src/fpl/transform/pl_sdp.py           landing, staging, measured fixture crosswalk
src/fpl/transform/football_v2.py      the provider-tagged team-match football fact + tactical form
src/fpl/artifacts/fixture_environment.py   the football <-> fantasy contract
src/fpl/models/football_engine_v2.py       one rating system per football signal
src/fpl/models/gk_saves_v2.py              saves from predicted shots faced
src/fpl/models/defensive_environment_v2.py DC as a team environment x role share
src/fpl/models/component_engine_v2.py      adapter onto the UNCHANGED composer input
src/fpl/validate/v2_environment_harness.py walk-forward harness
src/fpl/validate/dev_v2_team_environment.py the development runner
src/fpl/jobs/{backfill,capture,audit}_pl_sdp.py, prospective_environment_v2.py
```

## Storage layers

`raw_` (as landed, immutable) → `stg_` (typed, deduped, crosswalked) → `mart_`
(modelling-ready). DuckDB, single file: five seasons is ~139k rows and a few MB, so a
database server would be unjustified operational cost.

Raw archive tables are **all-VARCHAR** on purpose. `""` and `"0.0"` must stay
distinguishable, because "not measured" and "measured as zero" are different facts and
zero-filling biases every rate. Casting happens once, at the `stg_` boundary.

### The mart is split by table role, not by layer

| Table | Rows | Read by |
|---|---|---|
| `mart_fact_player_fixture` | 138,707 | **the feature builder, only** |
| `mart_fact_team_match` | 3,800 | the feature builder |
| `mart_dim_player` / `mart_dim_team` | 1,777 codes / 100 | the feature builder |
| `mart_fact_player_fixture_live` | versioned current season | the feature builder through `known_at` |
| `mart_team_fixture_live` | versioned current schedule | the feature builder through `known_at` |
| `mart_target_player_fixture` | 138,707 | the validation harness and dashboard |
| `mart_target_completeness` | per season × ruleset | the validation harness |

`mart_fact_player_fixture` holds **components only — no points column of any kind**,
enforced by test. Recorded `total_points` lives at `stg_player_fixture` and nowhere else.

`mart_target_player_fixture` carries `total_points_as_recorded` alongside
`points_under_rules_<ruleset>` recomputed from components by the calculator. The
recomputed column is the point: recorded points are denominated in whichever season's
rules applied at the time, so they are not a cross-season quantity and cannot be a model
target. Models predict, and backtests score against, `points_under_rules_2026_27`. The
recorded column is retained purely to benchmark against FPL's own `ep_next`, which was
produced under contemporaneous rules.

`mart_target_completeness` records which components a ruleset needs that a season never
measured — applying 2026/27 rules to 2021-22 understates defenders, because
`defensive_contribution` did not exist then. The bias is unavoidable; recording it lets
the harness exclude or weight those seasons instead of trusting a broken target.

## Design rules

Violating any of these silently invalidates the model, so each is enforced by test rather
than by discipline.

- **R1 — never model `total_points`.** Scoring rules change between seasons, so recorded
  points from 2022-23 and 2026-27 are different quantities. Model the events, then apply
  the current season's scoring function.
- **R2 — scoring rules are configuration.** Every constant lives in
  `config/scoring_<ruleset>.yaml`. Adding 2027/28 is a new file, not a code change.
- **R3 — model distributions, not expected values.** FPL scoring is a set of step
  functions (clean sheet needs exactly 0 conceded; appearance points jump at exactly 60
  minutes; DC pays at exactly 10 or 12). For all of these `E[f(X)] != f(E[X])`.
- **R4 — point-in-time correctness is enforced by tests.** See below.
- **R5 — snapshot the live API every day, forever.** The API retains only the current
  season at per-gameweek granularity. At rollover it is destroyed permanently.
- **R6 — separate the minutes model from the rate models.** Rates from all history,
  minutes from recent trajectory. A blended points-per-gameweek average rates James Hill
  (27.3 minutes over the first ten gameweeks of 2025-26, 90.0 over the last ten) as a
  fringe player when he is a nailed starter.

### R4: how leakage is prevented

Features never receive a database connection. They receive a `FeatureSource` — a
capability restricted to the component fact tables, which cannot name a `mart_target_*`
table. Four runtime layers plus two static ones:

1. `AsOf` rejects naive datetimes, so timezone cannot silently move the boundary.
2. No caller SQL; column names are validated against a per-table allowlist.
3. `observed_*` appends `kickoff_time < as_of` itself, after any caller filters.
4. Any readable fact carrying `known_at` additionally enforces `known_at <= as_of`; versioned live
   facts and schedules select the latest eligible version.
5. `schedule()` may return future rows but projects only pre-kickoff columns — a future
   outcome is absent, not merely filtered.
6. An **AST scan** fails any module in `features/` that imports duckdb, calls `.execute(`,
   or names a table directly.
7. **Truncation equivalence**: for a sweep of `as_of` values, results built against the
   full database must equal results built against a database physically truncated to
   `as_of`. A forgotten filter returns extra rows and fails.

Layer 6 is the testable form of "shifting `as_of` earlier never changes an already-computed
value": a value computed at `T` is invariant to the existence of data after `T`.

## Snapshots (R5)

The FPL API keeps only the current season at per-gameweek granularity; `history_past`
gives season totals only. At season rollover the per-gameweek data is destroyed
permanently, and **missing a week is unrecoverable**.

Two execution paths:

```bash
# Lightweight daily capture: bootstrap, fixtures, and active event-live.
uv run python -m fpl.jobs.daily_snapshot

# After a gameweek finalises: also capture every authoritative element-summary history.
uv run python -m fpl.jobs.daily_snapshot --player-history

# Proves the full code path without network, against a local stub server.
uv run python -m fpl.jobs.daily_snapshot --dry-run

# Verify and ingest one or more committed workflow snapshot packages.
uv run python -m fpl.jobs.load_snapshots snapshots/daily/2026-08-22/2026-08-22T060000Z
uv run python -m fpl.jobs.load_snapshots snapshots/player-history/2026-27/gw-1
uv run python -m fpl.jobs.load_snapshots \
  snapshots/player-history-provisional/2026-27/gw-2/<timestamp-content-id>
```

`daily_snapshot` **exits non-zero with an explicit diagnostic** when egress is blocked. A
capture header, payload manifest, legacy raw rows, and typed live rows commit in one DuckDB
transaction; a mid-write or loader failure rolls all of them back. Checksums are revalidated
when committed file packages are loaded.

`.github/workflows/snapshot.yml` is the lightweight durable path: a daily 06:00 UTC cron
captures `bootstrap-static`, `fixtures`, and event-live. `player-history.yml` checks daily for
a newly finalized gameweek and then captures every `element-summary` into one compressed,
checksummed package. Element history, not the gameweek-aggregated live feed, supplies the
`(season, code, fixture)` rows needed for double gameweeks. Both workflows are shell-only so
a broken Python environment cannot stop irreplaceable raw capture.

`provisional-player-history.yml` is the separate early-view path. It runs at 01:00 UTC
(08:00 Bangkok) with a 05:00 UTC recovery pass, and captures all supported-player
`element-summary` payloads after at least one fixture leg in the latest played gameweek has both
an official score and either `finished_provisional=true` or `finished=true`. Saturday, Sunday,
and Monday legs can therefore arrive incrementally without being mislabeled as final. A cheap
signal over every scored fixture plus the complete latest-GW event-live payload may avoid the
unchanged 08:00 sweep.
The 12:00 recovery and every manual dispatch always perform the full element-summary sweep and
no-op only when the canonical `content_sha256` is already present. Responses are size-bounded,
season-rollover fixture/deadline skew is rejected, and each eligible fixture must have at least 20
aggregate history rows after the coherent before/after signal check. Changed captures are written under
`snapshots/player-history-provisional/<season>/gw-<gw>/<timestamp>-<content-id>`. The file loader
classifies every package containing `element-summary.tar.gz` as `player-history`; provisional
status remains the captured fixture flag, not the loader mode. These rows are display evidence
only: prediction-ledger outcomes and forecast-vs-actual scoring still require immutable finalized
evidence after `finished=true`. All three workflows share the `api-snapshot` concurrency lock and
pin checkout v4.2.2 by its reviewed commit SHA. See
`docs/provisional-data-refresh.md` for the exact schedule, local loading procedure, and the
local/public publication boundary.

It also logs the **first `kickoff_time` in the fixtures payload** on every run. As of
2026-07-26 that endpoint still returns the completed 2025-26 fixtures while
`bootstrap-static` has already rolled over to 2026/27 teams and deadlines, so the snapshot
history records the exact day the fixtures endpoint rolls over.

## Scoring

```python
calculate_points(stats: PlayerMatchStats, rules: ScoringRules, position: Position) -> int
```

Validated by replaying **all 29,747 player-fixture rows of 2025-26** against that season's
rules and reproducing the recorded total exactly — 29,747/29,747, 100.000%.

Reaching 100% requires that **card penalties are not gated on minutes played**: FPL scores
a booking for an unused substitute. Ashley Barnes, 2025-26 GW22 — 0 minutes, 1 yellow,
recorded −1 — is the row that distinguishes a correct calculator from a 99.997% one, and
it has a named regression test.

`goals_scored.GK` (10 points) is **untested either way**: no goalkeeper scored in 2025-26,
measured across all 29,747 rows, so no replay can exercise it.

For 2026/27, provenance keeps three evidence classes separate: values present in the live
payload, values stated by captured official rule sources, and branches exercised by real-data
replay. The seven payload omissions are now covered by official rules; `goals_scored.GK` and the
zero-valued forward clean-sheet branch remain explicitly unexercised rather than being promoted
by documentation alone.

## Data notes worth knowing

Every one of these is a test.

| Hazard | Detail |
|---|---|
| `element` id is reassigned yearly | Salah is 233 → 283 → 308 → 328 → 381. Stable key is `code` (118748). Match rate 100.000%. |
| Team ids are reassigned yearly | Id 3 = Brentford (2021-22) → Bournemouth → Burnley (2025-26). |
| The grain is `(code, fixture)` | Double gameweeks are real: 2,217 duplicated player-gameweek cells in 2021-22, 409 in 2025-26. |
| 2025-26 has 10 exact duplicate rows | Same player, same fixture, twice — all byte-identical. |
| Schema drift, NULL never zero | `expected_*` and `starts` from 2022-23; `defensive_contribution` family 2025-26 only; `mng_*` 2024-25 only. |
| 2022-23 `expected_*` are present-but-**zero** for GW1–15 | Repaired to NULL via `config/data_quality.yaml`. See below. |
| `AM` is not a position | It is the Assistant Manager element (`element_type` 5), 2024-25 only: 322 rows, 20 managers, all 0 minutes. Excluded, not coerced. |
| Goalkeeper `defensive_contribution` is always 0 | Measured max 0. |
| `xP` is contaminated | Derived from `ep_this` scraped after the gameweek finished. Dropped at ingest; tested absent from every `stg_`/`mart_` table. |
| Player-level home/away and opponent-tier splits | Deliberately excluded — a player faces top-six opposition ~6 times a season. Home advantage is a league constant (1.092 home, 0.908 away, mean 1.463). |

### The 2022-23 expected_* defect

The columns exist from GW1 but are recorded as literal `0.0` until GW16: team xG sums to
exactly zero across gameweeks 1–15 while 344 goals were actually scored. Left alone, the
season's `team_xg` mean is 0.963 against actual goals of 1.426, and
`corr(team_xg, goals)` is 0.332 versus 0.587 / 0.593 / 0.502 for the three later seasons.

This is the "zero vs null" hazard occurring *inside* a season, so a column-presence check
misses it. It is the most likely cause of an xG-trained team model underperforming a
goals-trained one, and it is repaired declaratively in `config/data_quality.yaml` rather
than patched in transform code, so the repair is auditable and its effect is asserted.

## Development

```bash
uv run pytest                      # full suite, no network required
uv run ruff check . && uv run ruff format --check .
uv run mypy                        # strict, on src/
```

Tests marked `archive` need the built database; run `build_db` first or they skip.

## Phasing

| Phase | Deliverable | Status |
|---|---|---|
| **0b** | Historical/live ingestion, PIT facts, scoring calculator, snapshots | **complete** |
| 1 | Stage A team model + validation harness | harness run; **V1/V2 fitted, gate not cleared**; V3 development invalidated; V4 development-only (not promoted) |
| 2 | Stage B minutes model | frozen baselines/metrics/walk-forward harness complete; V1/V2/V3 development-evaluated (development-only, none promoted); V2 and V3 both fail the v1.2 starter-ranking gate — V3 wins every proper score but ranks starters worse, refuting the concentration-adaptive hypothesis |
| 3 | Stages C/D player events + simulation | attacking V1 historical probe and team-coupled V2/V3 development-evaluated; exposure-weighted goals V4 (-0.44% vs baseline, ties V3) and assists V2 (+1.85% vs baseline, -0.11% vs the incumbent V1) each run once, development-only, neither promoted; Stage D v3 composer, prospective forecast, and the GW29-38 EV backtest all run and development-only, with the V1 comparator outscoring the V3 primary |
| 3b | Stage E optimiser + prediction ledger | optimiser, stable input/decision artifacts, no-transfer repair, append-only forecast/outcome ledger, and private public-manager capture plus selling-value/free-transfer-aware transfer planning implemented development-only; horizon availability and future price/selling-value changes remain open |
| 4 | BI semantic export + dashboard | semantic contract v5, atomic Parquet and schema-v9 static JSON, cumulative player endpoints, normalized prior/current-season player/team actuals with season-safe fixture-time player club/opponent identity, selected-range and latest-five player history, player/team deep analytics, exact separate player/team monitoring, platform/custom plan separation, locks/exclusions, nine read-only analytic/decision routes, manager-aware Plan Builder, Squad Draft with optimized/current-team handoffs, and evidence-bound deterministic/optional AI summaries implemented development-only; real-deadline validation and authenticated hosted manager operation remain open |
| 5 | External competition calendar — only if Phase 2 shows lift | not started |

Phase 3b is an addition to the original phasing, which ended Phase 3 at simulation and had no
phase delivering Stage E. The implemented optimiser respects the verified 2026/27 squad, budget,
club, formation, captain, bench, free-transfer, and hit rules. Its fixed-squad ILP is exact; its
multi-GW transfer path is explicitly bounded. See
[`docs/stage-e-squad-optimizer.md`](docs/stage-e-squad-optimizer.md) and
[`docs/prospective-points-artifact.md`](docs/prospective-points-artifact.md).

The immutable forecast ledger retains every recorded pre-deadline player-gameweek,
player-fixture, and team-fixture vintage with its `as_of`, input hashes, and model/component
identities; historical vintages are never overwritten. Finalized outcomes attach through a
separate append-only job. The versioned BI semantic export publishes pivot-friendly Parquet, and
the atomic static publisher derives the dashboard's JSON read models from that export, including
the cumulative player endpoint file introduced in schema v4 and retained in schema v9. Schema v7
normalizes finalized observations in `player_actuals.json`, limits them to each forecast season
and its observed immediate predecessor, carries forecast-owned cold-start provenance, and supports
explicit prior/current-season Players-page actual ranges. Schema v8 adds the parallel normalized
`team_actuals.json` boundary and historical expanded-row semantics. Schema v9 adds fixture-time
club/opponent permanent codes, season-specific short names, and venue to every normalized player
actual. The publisher resolves those identities by season, checks gameweek/side/venue/codes against
`dim_fixture`, and uses that dimension's kickoff as the canonical presentation timestamp. It
changes neither BI semantic contract v5 nor insight request schema v4. Dashboards
and BI tools consume those read-only outputs, never the mutable production DuckDB. The current
eleven dashboard routes are Summary, Fixture matrix, Team analytics, Players, Player analytics,
Next GW suggestion, Player prediction vs actual, Team prediction vs actual, Optimizer audit, Plan
Builder, and Squad Draft. Every route has an immediate network-free deterministic summary. Exactly
seven public analytical routes (Summary, Fixture matrix, Players, both analytics pages, and both
prediction-vs-actual pages) may offer **Explain with AI** through the protected local server; the
four decision/private routes remain deterministic-only. Provider use is explicit opt-in and
evidence-bound, and the hosted static build makes no provider call. See
`docs/dashboard-deep-analytics.md`, `docs/prediction-vs-actual-dashboard.md`, and
`docs/dashboard-ai-summaries.md`. Formal platform default/diagnostic plans remain
separate from user-custom plans and browser-local drafts. The local manager-ID path keeps its
immutable capture and manager context private, while the public pack strips user-custom and
manager data. See `docs/manager-team-suggestions.md`, `docs/bi-semantic-contract.md`,
`docs/bi-export-contract.md`,
`docs/dashboard-json-contract.md`, and `dashboard/README.md`.

`docs/phase0-design.md` records the audit behind the schema decisions, including where
measured values diverged from the original specification and why.

`docs/phase1-evaluation-contract.md` fixes the Stage A entity/grain, point-in-time cutoff,
observed-gameweek walk-forward, required baselines, proper distribution metrics, calibration
outputs, reporting slices, and promotion gates before the first candidate is fitted.

`docs/phase2-evaluation-contract.md` pre-registers the Stage B (player minutes) contract. Version
1.0 froze the registered player population, `(season, code, fixture)` grain, four ordered
minute bins whose 60-minute boundary is cross-checked against the scoring rules, required
baselines, metrics, and promotion gate. The exact baselines, metrics/calibration, and
baselines-only player-fixture walk-forward harness are implemented and offline-tested; see
`docs/phase2-stage-b-implementation.md`. The baseline-only full-archive run is **complete as a
baseline-only development and calibration record** (position prior = lowest mean log score at
1.04916; a future 1% aggregate lift would need ≤ about 1.03867; no baseline dominates, since
`trailing_5_player_minutes` leads on RPS and both Brier margins), recorded in
[`docs/phase2-stage-b-baseline-development.md`](docs/phase2-stage-b-baseline-development.md).
It is a development number under two unversioned historical proxies (target roster, first-kickoff
cutoff), so real-deadline knowledge-time validity is unproven. Additive amendment 1.1
pre-registers Candidate V1 `shrunk_trailing_5_player_minutes_v1` without changing
the frozen v1.0 gate or any comparison policy; see
[`docs/phase2-stage-b-candidate-v1-design.md`](docs/phase2-stage-b-candidate-v1-design.md).
Candidate V1's exact closed-form estimator, true six-observed-gameweek inner selector, and dedicated
development runner are now implemented and deterministically offline-tested. The runner scores the
candidate and four unchanged baselines on identical rows, records fold parameters, opens DuckDB
read-only, rechecks clean Git/config/model-source/database provenance, and emits a complete strict-JSON
reconciliation record only after postflight verification. It has now been run once as a clean
historical development run: Candidate V1 reaches mean log score 0.74198 (+29.28% over the
position-prior comparator) and improves on the best baseline value of every metric **except the
within-position Spearman-p60 starter ranking** (where it regresses, 0.69090 vs 0.70851), but it is
**development-only and not promoted** — the historical target roster and first-kickoff cutoff are
unversioned proxies, so real-deadline knowledge-time validity is unproven; see
[`docs/phase2-stage-b-candidate-v1-development.md`](docs/phase2-stage-b-candidate-v1-development.md).
The baseline number remains a development number, not an upper bound. Additive amendment 1.2
(contract v1.2) tightens the promotion gate for **future** candidates only: each bounded guardrail
(RPS, Brier-any, Brier-60+) is now measured against the best baseline value of its own metric, and a
new `maximum_spearman_p60_relative_regression: 0.0` starter-ranking gate requires a candidate to rank
who starts and plays 60+ at least as well as the best baseline. It evaluates nothing, changes no
v1.0/1.1 policy, and does not re-judge V1. Additive amendment 1.3 (contract v1.3) pre-registers
Candidate V2 `recency_weighted_trailing_player_minutes_v2` — V1 with a geometric recency weight on
the same trailing-5 window (it reduces exactly to V1 at decay = 1.0). V2 and its development runner
are implemented and offline-tested, and V2 has now been run **once** as a clean historical
development run (2026-07-30, against a pristine rebuilt archive): mean log score 0.72625, the best
of the five models on all four bounded scored metrics and an improvement on Candidate V1 on all
five, but it **fails the v1.2 starter-ranking gate** (aggregate Spearman-p60 0.70071 vs the best
baseline 0.70851, −1.10%; nine of ten diagnostics pass). It is development-only and not promoted
(unversioned proxies); see
[`docs/phase2-stage-b-candidate-v2-development.md`](docs/phase2-stage-b-candidate-v2-development.md).
Additive amendment 1.4 (contract v1.4) pre-registers Candidate V3
`concentration_adaptive_shrinkage_player_minutes_v3` — V2 with a shrinkage strength that adapts to
the concentration of the weighted history (`alpha_eff = alpha·(1 − λ·C)`; reduces exactly to V2 at
λ = 0). It is diagnosed from V2's by-position evidence: V2's only gate failure (starter ranking) is
almost entirely goalkeepers, whose near-deterministic histories a uniform shrinkage blurs. V3 and
its development runner are implemented and offline-tested, and V3 has now been run **once** as a
clean historical development run (2026-07-30, against a pristine rebuilt archive whose baselines
reproduce V1/V2 bit-for-bit): mean log score 0.71205 — the best of all five models on every proper
score (log/RPS/Brier-any/Brier-60+) — but it **fails the v1.2 starter-ranking gate** (Spearman-p60
0.69726 vs the best baseline 0.70851, −1.59%, worse than V2). The hypothesis is refuted: goalkeeper
ranking barely moved (0.8153 → 0.8156) and λ > 0 was selected in all 175 selectable folds, so
adaptation sharpens the distribution but does not recover ranking. Development-only and not
promoted; see
[`docs/phase2-stage-b-candidate-v3-development.md`](docs/phase2-stage-b-candidate-v3-development.md).

---

## Development-only weekly-inner SOT follow-up

The owner authorized one new incremental SOT test against the frozen weekly-inner goals+xG
control. The [preregistration](docs/v2-weekly-sot-design.md) keeps goals/xG, population,
weekly selection and grids unchanged, and reuses the verified historical SOT interpretation.
Formal evaluation requires clean committed provenance and exact control reproduction first.
Below 1% relative log-score lift, keep existing defaults; even a pass is not promotion.
The daily operational database/raw collection remains separate from this frozen research DB.

The single run is complete: **INCONCLUSIVE**, only **+0.066134%** log-score lift and a small
2024-25 regression. Pooled clean-sheet Brier worsens slightly; existing defaults stay.
See the [development result](docs/v2-weekly-sot-development.md). Do not rerun or retune it.

## The Stage A bar

```bash
python -m fpl.validate.harness            # every baseline, every fold
python -m fpl.validate.harness --season 2025-26
```

181 walk-forward folds, 3,640 team-fixture predictions, one fold per *observed* gameweek.
These are the fixed comparators both Stage A candidates are judged against.

| baseline | mean log score | mean CRPS | PIT 80% | raw 80% | MAE |
|---|---|---|---|---|---|
| `trailing_goals_attack_defence` | **1.5003** | 0.6393 | 0.798 | 0.930 | 0.943 |
| `trailing_xg_attack_defence` | 1.5107 | 0.6460 | 0.803 | 0.944 | 0.966 |
| `naive_fdr` | 1.5262 | 0.6580 | 0.799 | 0.929 | 0.976 |
| `promoted_team_pooled_prior` | 1.5481 | 0.6739 | 0.794 | 0.929 | 1.012 |
| `league_home_away_goals` | 1.5522 | 0.6764 | 0.794 | 0.929 | 1.016 |

A candidate must reach **1.4853** to clear the contract's 1% relative-lift gate, without
regressing CRPS, in every reported season.

### Candidate V1: a documented non-promotion

`dixon_coles_team_goals` — schedule-adjusted joint Poisson ratings on `team_code`, exponential
time decay with the half-life chosen inside each fold, and a promoted-club prior — scores
**1.4886**, beating every pre-registered baseline. It does not clear the gate:

| gate | result |
|---|---|
| log score lift ≥ 1% | **fail** — +0.78% |
| CRPS does not regress | pass — +1.29% |
| calibration (PIT 80%) | pass — 0.800, error 0.000 |
| ≥ 20 folds | pass — 181 |
| every reported season ≥ 1% | **fail** — 2021-22 −0.24%, 2023-24 +0.80%, 2025-26 +0.47% |

The diagnosis is not "the model is weak", it is *where* its information comes from. Split by
phase of season, it wins exactly where cross-season history and xG exist and loses where they
do not:

| season | GW1–9 | GW10–19 | GW20–38 |
|---|---|---|---|
| 2021-22 (no prior season, no xG) | −0.40% | −0.07% | −0.30% |
| 2022-23 | **+2.09%** | +1.35% | +0.54% |
| 2023-24 | **+2.61%** | +1.04% | −0.12% |
| 2024-25 | +0.10% | **+2.30%** | +1.86% |
| 2025-26 | −0.34% | −0.75% | +1.48% |

2021-22 is the archive's first season, so the model's three advantages — cross-season decay,
the xG signal, and a promoted prior built from earlier seasons — all have nothing to work
with there. Requiring it to beat a trailing ratio by 1% using strictly less information than
the trailing ratio uses is a bar it cannot clear by being better at football.

Per the contract, that is a **documented non-promotion, not a reason to move the bar**. The
gate stays as pre-registered; the baseline ships until a candidate clears it honestly.

### Candidate V2: a documented non-promotion

Contract 1.3 records V1's implementation defects and fixes them in a separately named
`dixon_coles_team_goals_v2`. Its search space was committed before one outer evaluation. No
outer baseline or threshold changed.

| result | Candidate V2 | best required baseline | gate |
|---|---:|---:|---|
| mean log score | **1.4939** | 1.5003 | **fail** -- +0.4284%, needs +1% |
| mean CRPS | **0.6355** | 0.6393 | pass -- +0.5842% |
| PIT 80% coverage | 0.803 | 0.798 | pass -- error 0.003 |
| fixture coverage | 3,640 / 3,640 | 3,640 / 3,640 | pass |
| leakage failures | 0 | 0 | pass |

The evaluation ran on 2026-07-28 over the complete 2021-22 through 2025-26 archive. Percentage
lifts use the unrounded aggregates retained by the harness; the displayed scores are rounded to
four decimals.

The per-season log gate fails in 2021-22 (-0.14%), 2022-23 (+0.15%), 2023-24 (+0.55%),
and 2025-26 (+0.02%); only 2024-25 clears 1% (+1.43%). CRPS also regresses in 2021-22,
2022-23, and 2025-26. All seasons pass calibration, coverage, fold-count, population, and
leakage guardrails.

The exact six-gameweek holdout ran in 171 folds; the first 10 used the declared no-decay,
8-match fallback. Half-life selections were 40/80/160/320/640/no-decay in
27/43/42/18/16/35 folds. Prior selections were 2/4/8/16/32 matches in
72/20/41/24/24 folds. The 2-match boundary is recorded evidence for a future structural
hypothesis, not permission to widen V2 after observing it.

**xG or recorded goals as the training signal?** **xG — wherever xG is measured.** Over the
three seasons with complete coverage it wins by +0.71% relative lift and takes each of them
individually on both proper scores. The pooled five-season figure says the opposite only
because it is measuring xG's absence: 2021-22 carries no xG at all, so the xG baseline
degenerates exactly to the league intercept (1.5736 = 1.5736), and 2022-23 carries it for 64%
of team-fixtures. Quoting the pooled number as "goals win" would be reading a data gap as a
result.

**Contract amendment 1.1 — the calibration gate now names its metric.** The original gate,
`interval_80_maximum_absolute_error`, did not say which 80% interval it meant, and the obvious
one is wrong for counts. The central interval between integer quantiles covers strictly more
than 80% by construction, and the excess measures the discreteness of the distribution rather
than the model. That makes the gate point backwards: at a true rate of 1.80 a *correct* model
misses 80% by 0.164 and fails, while a model predicting 2.40 — 33% too high — misses by 0.002
and passes. Across five true rates the raw measure was closest to nominal at the correct rate
in zero cases; the randomised-PIT band coverage is exactly 0.80 at the truth in all five. The
gate is now `pit_interval_80_maximum_absolute_error`, same 0.05 tolerance, with the raw figure
still reported. Recorded in `config/phase1_evaluation.yaml` under `amendments:` and explained
in [`docs/phase1-evaluation-contract.md`](docs/phase1-evaluation-contract.md#amendments); the
loader rejects a version bump that has no amendment record. Made with zero candidates
evaluated, which is the only condition under which amending a pre-registered gate is honest.

### Candidate V3: development-only result, now INVALIDATED

> **INVALIDATED for comparison.** A review after V3's single development run found four
> defects — one of them leakage: the promoted prior was estimated from full-archive future
> seasons. The inner holdout scored all six gameweeks from one frozen state rather than a true
> walk-forward, and the six-match cold-start prior / returning-promoted count handling, are
> specification/fitting defects; the runner's dirty-worktree acceptance is a provenance defect.
> V3's number (1.4956) and every slice, CRPS, cold-start, and parameter-selection figure are
> therefore **void for comparison or promotion** and are kept only as an audit record. Nothing
> about the Stage A model or any gate changed. Full detail in
> [`docs/phase1-candidate-v3-invalidation.md`](docs/phase1-candidate-v3-invalidation.md). The
> leakage-safe successor `dynamic_team_goals_v4` is pre-registered separately (contract
> amendment 1.5). It had not yet been evaluated when V3 was invalidated; its later
> development-only result is recorded in
> [`docs/phase1-candidate-v4-development.md`](docs/phase1-candidate-v4-development.md). The
> narrative below is the original V3 record.

`dynamic_team_goals_v3` is a **development-only structural probe**, not a promotion candidate.
It tests whether team strength is a slowly time-varying latent quantity best estimated
**sequentially** — a mean-reverting online Poisson filter in log space that carries each
club's strength forward as a state one match can move, with explicit summer shrinkage —
rather than V2's batch re-fit on an expanding window. Amendment 1.4 pre-registers it and its
grid; no baseline, gate, tolerance, eligible row, or the V2 policy changes, and it is never
substituted for V2 by the default harness command (a separate `fpl.validate.dev_candidate_v3`
runner reuses the harness but prints a DEVELOPMENT ONLY report).

Its single historical development evaluation scored **1.4956** against the unchanged
`trailing_goals_attack_defence` baseline (1.5003), a **+0.3128%** lift — better than the
baseline but short of the 1% promotion gate, and a touch behind V2 (1.4939). It improves CRPS
(0.6373 vs 0.6393), passes calibration (PIT-80 error 0.002), and regresses only in 2021-22
and 2025-26. The boundary selections (slowest learning rate in 153/181 folds, strongest
summer shrinkage in 92/181) are recorded as diagnostics for a future hypothesis, not as
permission to widen the grid. Full result and caveats in
[`docs/phase1-candidate-v3-development.md`](docs/phase1-candidate-v3-development.md). The
trailing-goals baseline remains the Stage A model.

### Tactical Matchup numerical-only continuation (2026-09-07)

The owner authorized one separately preregistered numerical-method amendment after Tactical
V1's incomplete execution. The same tactical hypothesis, incumbent, features, population,
Poisson family and dual 1% materiality gates remain frozen; the old failure is not rerun or
rewritten. [Amendment policy](docs/v2-tactical-numerical-amendment.md) specifies the separate
solver, strict clean-provenance one-run guard and durable diagnostics. Development only;
prospective, optimizer and dashboard defaults remain unchanged.

The single clean amended run is now complete: **INCONCLUSIVE**, goal log-score improvement
**0.274885%**, clean-sheet Brier improvement **0.483597%**, both below the 1% bars. Style forecasts
improve but goal/CS value remains too small to replace the incumbent. [Full retained result
and interpretation](docs/v2-tactical-numeric-development.md); no promotion or old-result rewrite.

### Candidate V4: leakage-safe successor, development-only result, not promoted

`dynamic_team_goals_v4` is pre-registered (contract amendment 1.5) as the leakage-safe structural
successor to the invalidated V3. It keeps V3's sequential dynamic filter and fixes all four V3
defects: the inner holdout is a true per-observed-gameweek walk-forward, the six-match cold-start
prior is used in the fitting residual as well as prediction, returning promoted clubs reset their
eligible count, and the promoted prior is estimated fold-locally from earlier promoted cohorts
(no full-archive constant, neutral `1.0/1.0` fallback). The three leakage-safety fixes are pinned
on as frozen config fields.

Its single historical development evaluation scored **1.4945** against the unchanged
`trailing_goals_attack_defence` baseline (1.5003), a **+0.3888%** lift — real but modest, short of
the 1% promotion gate, and fractionally behind V2 (1.4939) on both proper scores. It improves CRPS
(0.6363 vs 0.6393), has exactly nominal PIT-80 calibration (0.800, tied with V1 and better than
V2), regresses only in 2021-22 and 2025-26, and runs leakage-safe (140 cold starts, 0 leakage
failures, all three procedure pins fired in 181/181 folds). **This is a development-only number,
not a promotion verdict**; the structural hypothesis is competitive with — not better than —
the corrected batch candidate V2, and the trailing-goals baseline remains Stage A. Full result
and caveats in
[`docs/phase1-candidate-v4-development.md`](docs/phase1-candidate-v4-development.md). Design and
the frozen grid in [`docs/phase1-candidate-v4-design.md`](docs/phase1-candidate-v4-design.md).

### Football-process research program (development only, 2026-09-07)

The new [chance-creation preregistration](docs/v2-chance-creation-design.md) separates shot volume,
chance quality and strongly pooled conversion, reusing frozen OOS tactical forecasts. Its
coverage-only audit qualifies 2023-24 through2025-26. The independent
[competitive-participation pilot](docs/competitive-participation-pilot.md) validates identities and
derived participation before any workload/role use. Each new model has a separate one-run contract;
none replaces current forecasts, optimizer inputs or dashboard defaults. See the
[incumbent audit](docs/football-development-incumbent-audit.md) for the exact comparator paths and
limitations; frozen tactical numeric1 and every earlier evaluation remain unchanged.

The [single chance-creation run](docs/v2-chance-creation-development.md) is now retained:
NLL+0.4583%,clean-sheet Brier+0.7591%, **INCONCLUSIVE** against both1% gates. Defaults remain
unchanged. The [participation pilot](docs/competitive-participation-pilot-development.md)
captured13matches but found one contradictory lineup, and historical exact-current player
comparison lacks deadline price-registry evidence. The [program handoff](docs/football-program-blocked-2026-09-07.md)
records these hard blockers: later player/component/full-points phases are not claimed complete.

The owner's subsequent [evidence amendment](docs/football-program-evidence-amendment-2026-09-07.md)
licenses an explicitly labelled archive-price proxy for the 821 historical cold-start rows,
plus independent lineup-source resolution and a new participation interpretation boundary.
The original pilot and Phase A result remain frozen. Dependent player research may continue
only under separate clean, single-run development contracts; production defaults do not change.

The [V2 participation pilot](docs/competitive-participation-v2-development.md) now passes its
scoped interpretation checks, and the [minutes proxy reference](docs/retrospective-minutes-proxy-reference.md)
retains114folds/86,755PMFs with821direct proxy rows. These are data/comparator prerequisites,
not new player-model results or production-valid historical forecasts.

The [competitive capture](docs/competitive-workload-capture-development.md) now contains574
matches with both lineup/event payloads. The [current-component reference](docs/development-reference-components.md)
keeps the historical proxy boundary explicit; [broad-role history](docs/player-role-history-v1-design.md)
and [disciplinary modelling](docs/player-disciplinary-design.md) are new unscored development
designs. Source interpretation/coverage and clean formal preregistration remain mandatory.

The subsequent [workload-minutes result](docs/player-workload-minutes-development.md)
and [separate goals/assists results](docs/player-opportunity-development.md) are now
retained. Their full gates remain ineligible at114/181folds. The separately
[preregistered full-points synthesis](docs/full-player-pmf-design.md) therefore
keeps those incumbents and tests only the full-gate-passed GK-saves replacement.
This remains retrospective development with an explicit historical-price proxy,
not a default change or historical deadline-reproduction claim.

The [complete authorized program](docs/football-program-completion-2026-09-07.md)
is now retained. Its [single final points synthesis](docs/full-player-pmf-development.md)
improves NLL only **0.0570%** and slightly worsens CRPS: **INCONCLUSIVE**. Only the
GK-saves component passed its full development gate; this is not a full-pipeline
or production promotion. Every default remains unchanged, and the original
historical-price proxy, participation, coverage and signed-score limitations stay
explicit. No previous frozen experiment was retuned or rerun.

</details>
