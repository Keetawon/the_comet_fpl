# Repository Agent Instructions (`the_comet_fpl`)

These instructions apply to the entire repository and every agent working in it. Local `AGENTS.md` files may add guidance but must never weaken the correctness rules below.

---

## 1. Active Production Architecture & Owner Decisions

- **Live forecast engine (`comet_v3_full_engine`, owner-adopted 2026-10-16 / 2026-12-22):**
  - Primary arm: **V3 football environment (`sdp_v2` with incumbent fallback)** + **V3 player components** (`hierarchical_per90_npxg_explicit_penalty_v3`, `hierarchical_per90_xa_setpiece_v3`, `context_aware_two_stage_minutes_v3`, `opponent_pressure_nb_subcomponents_dc_v3`, `opponent_pressure_gk_saves_v3`, `joint_22_player_2026_27_bps_simulator_v3`). Incumbent `trailing_goals_attack_defence` is retained as operational fallback and prospective shadow comparator (`forecast_role: shadow_incumbent`).
  - **2026-12-22 production repairs:** Both arms apply dated suspension and parent-club clearances per London fixture date; V3 falls back for both sides on SDP data failure; `football_environment.primary` remains the legacy arm selector; player average minutes use the latest 5 finalized fixtures in the run's season by permanent `code`; preserve archived form labels (`docs/v3-production-fixes-2026-12-22.md`).
  - **2026-12-23 GK BPS residual:** Production config v2 subtracts only saves from the GK BPS residual (`player_components.gk_bps_residual: saves_only_v2`); replays resolve config by SHA-256 (holding adoption until GW17 forecast is out).
- **SDP zero-SOT / xGOT production-health repair (2026-11-28):**
  - Data/plumbing repair only (no frozen parameter or verdict changed). `load_sdp_state` and `audit_fallbacks` accept provider-omitted `ontargetScoringAtt` as `0` only under an exact shot partition with zero goals, zero own on-target fields, and zero opponent saves/xGOT-conceded; omitted `attemptsIbox` only when `total == 0` or `attemptsObox == totalScoringAtt`; and xGOT above SOT only up to outfield-blocked on-target shots (`blocked_target_allowance`). Explicit `null`, partial, or contradictory evidence fails closed. Raw payloads and raw sidecar cells stay `NULL`. Corroborated rows carry `normalization_version = sdp_production_health_v2_corroborated_zero_sot` and dashboard `auto_corroborated_zero_display_correction` / `CORROBORATED_VALID` from `2026-11-28T06:00:00Z`.
  - **Preregistered window rule:** Do NOT edit the corroboration rules during the prospective read-out window (`docs/sdp-health-repair-prospective-preregistration.md`).
- **Prospective live data-plumbing & `rostered_decay` default switch (2026-11-21):**
  1. **Prior-season availability rule (`min5_apps_v1`):** Opt-in (`unavailable_prior_min_appearances=5`) on the prospective `rostered_decay` path only — a prior season with `< 5` appearances (e.g., loaned abroad / out all season like N.Jackson's 38 zero-minute rows) carries NO appearance prior. Legacy/seasonal callers keep `None`. Recorded in manifests as `appearance.prior_rule`. Runs with different prior semantics must never share a role or component label (`dashboard/src/lib/forecastAccuracyRuns.ts`).
  2. **Live current-season matches in Stage A:** `trailing_goals_attack_defence` unions finalized live scores (`known_at <= as_of`, `kickoff_time < as_of`, `stg_live_team_version`, NULL xG, archive anti-join).
  3. **`--appearance rostered_decay` default:** $w(n) = 0.7c/(c+n)$ over rostered current-season GWs with $c = 1.0$ and exact $n=0$ anchor (passed all 3 pre-registered gates: held-out 2025-26 log loss `0.43697` vs calendar `0.48159`, `-9.29%`). Switch instant: `APPEARANCE_DEFAULT_SWITCHED_AT = "2026-11-21T08:21:09Z"` (commit `86f4a32`). Era-aware vintage classification keeps pre-switch `v3/coupled/seasonal` vintages labelled `"Prospective default"`. Do not retune `c`.
- **Operations, storage & locking (2026-10-05 / 2026-10-10 / 2026-12-28):**
  - Scheduled refresh (`jobs.refresh_dashboard` / `jobs.forecast_refresh`) runs under `operational_lock` (crash-recoverable via OS process creation time `pid_created_ns` / `started_at` to prevent Windows PID-recycling deadlocks; unresolved DuckDB WAL always vetoes recovery).
  - Storage bounds (`docs/operational-storage-retention-2026-10-10.md`): protect `sdp-primary-v2.duckdb` and immutable `predictions/*.jsonl`; retain 1 verified `recovery.duckdb`, latest 2 dashboard export generations, 48h rolling `.duckdb.gz` archives; disk preflight warn `15 GiB` / block `10 GiB`.
  - No `main` merge, PR, or push without explicit owner request; never dirty `.worktrees/sdp_test`.
- **Dashboard, public scope & AI insight boundaries (2026-09-15 / 2026-09-17):**
  - Hosted static builds (`VITE_HOSTED_STATIC=true`) expose analytical pages only; Next GW suggestion, Optimizer audit, Plan Builder, local Plan Server calls, and private capture handoffs stay local-only.
  - **Owner exceptions (2026-09-17):** Public Squad Draft and the Players page's Manager ID filter may use the read-only public-team Cloudflare Worker to import publicly revealed official FPL picks atomically (15 members matched by season, GW, stable `code`, position, club; never invent bank/selling values/FTs or persist Manager IDs). Membership only filters published rows and never alters xP/forecasts/optimizer inputs.
  - **AI insights:** All 11 routes have deterministic summaries. Optional evidence-bound rendering runs only on the 7 public analytical routes after explicit user click, NEVER in hosted static builds, and is disabled whenever Players' Manager ID squad filter or provisional/multi-select scope is active. Provider keys stay server-side only; `public_dashboard._assert_public_safe` blocks sensitive keys (including prefixed bigrams like `*_api_key`, `*_entry_id`, `*_private_key`), bearer/query tokens, emails, and embedded local filesystem paths.
  - **Current descriptive team form (2026-09-15):** Must come from published finalized/provisional ended-match records joined by `(season, team_code)`; never fall back to the archive-only mart. Short seasons stay short. Observed aggregates never alter forecast inputs or xP.
- **Archived historical research code (owner-approved 2026-12-28):**
  - 149 unreachable Phase 1–4 & V2 retrospective research/eval modules and dedicated tests (`61,706 LOC`) were pruned from the active tree to keep the codebase lean. Every archived file is immutably preserved at git tag **`archive/research-2026-pre-prune`** (`git checkout archive/research-2026-pre-prune -- <path>`). All experiment reports (`docs/`) and JSON result records (`results/`) remain in the repo.

---

## 2. Non-Negotiable Data Correctness Rules

Preserve R1–R6 in `README.md` and their tests:

1. **No `total_points` modelling:** Never use recorded `total_points` as a model feature or cross-season target. Model events/components and apply scoring rules from `config/scoring_<ruleset>.yaml` (never hardcode scoring constants in Python).
2. **Distributions, not point estimates:** Model full PMFs; never reconstruct a distribution from a mean, sum probabilities across GWs (convolve them in Python), or multiply observed per-90 rates by forecast minutes in the browser.
3. **Strict point-in-time (PIT) & event vs knowledge time:** Use timezone-aware UTC instants (`FeatureSource` / `PointInTimeView`). Observed results require `kickoff_time < as_of` AND `known_at <= as_of`. Code under `src/fpl/features/` must NEVER import DuckDB, issue SQL, accept a raw DB connection, read `mart_target_*`, or expose future columns. Any new post-match column on a feature-readable table MUST be registered in `features.pit.OUTCOME_COLUMNS`.
4. **Permanent identities only:**
   - **Players:** Use permanent `code`. `element_id` is reassigned every season (e.g., `308` = Almiron / Aké / Salah / Ward / Heath across 5 seasons) and `web_name` drifts (`Salah` -> `M.Salah`).
   - **Clubs:** Use permanent `mart_dim_team.team_code`. `team_id` shifts and returns across promotions/relegations (e.g., `10` = Leeds / Leicester / Fulham / Ipswich / Fulham).
   - **Mid-season transfers:** Never infer club from `mart_dim_player.team_id` (season-end club only; matches 120/242 transfer stints). Use fact `team_id` or `mart_dim_player_stint` (up to 3 clubs in one season). Attacking *share* travels with a player; team *scale* and DC environment belong to the destination club.
5. **Grain, NULLs & provider integrity:**
   - Player-fixture grain is `(season, code, fixture)` — DGWs are real, duplicate source rows are not. Exclude Assistant Managers (`element_type == 5`).
   - `NULL` means unmeasured/unavailable — NEVER silently convert `NULL` to `0`.
   - Two providers measuring one concept keep two separate columns (never fill one from the other). Unverified provider fields stay `verified_semantics: false` in the tall store until independently reconciled.
   - Fixture reconciliation across providers is deterministic & corroborated (SDP `pulse_id == matchId` is **0/1,900**; season + UTC-resolved kickoff + Home/Away team codes is required plumbing). Fail closed on ambiguity.
6. **Immutable ledger, finalized vs provisional & DuckDB safety:**
   - Prediction runs are append-only immutable facts; never overwrite old vintages. Finalized outcomes attach separately only when `finished = true` (DGWs score only when ALL legs and the official GW are final).
   - Provisional preview facts (`finished_provisional = true`) stay in separate schema-v1 files, keep `total_points_as_recorded` (never replayed as 2026/27 points), and never enter monitoring/calibration/evaluation.
   - Consumers downstream of `publish` never query DuckDB directly; all exports/snapshots/rebuilds must be atomic.
   - **Never project bare `TIMESTAMPTZ` into `fetchall()`/`fetchone()`:** DuckDB invokes `pytz` (not a dependency; we pin `tzdata`). Project `epoch_us(...)` or use Arrow/Polars (`tests/test_no_pytz_dependency.py`).

---

## 3. Historical Experiments Summary (What We Tried & Why It Didn't Work)

All historical evaluation records in `docs/` and `results/` remain immutable; do not retune or re-run failed candidates under old identities. Full archived code lives at git tag `archive/research-2026-pre-prune`.

| Stage / Program | Candidate / Experiment | Result & Verdict | Why It Failed / Key Lesson Learned | Record |
|---|---|---|---|---|
| **Stage A (Team Goals)** | V1 & V2 (`phase1_evaluation` 1.3) | V2 log `1.4939` vs baseline `1.5003` (`+0.43%`, bar `1%`) — **FAIL** | Cross-season + xG helps GW1-9 (`+2.1%`–`+2.6%`) but fails aggregate 1% bar and regresses CRPS in 3/5 seasons (2021-22 lacks xG & prior season). | `docs/phase1-*` |
| **Stage A** | V3 (`dynamic_team_goals_v3`) | `1.4956` — **INVALIDATED** | 4 defects: promoted-prior future-season leakage, frozen 6-GW inner holdout, prediction-only cold prior, dirty worktree accepted. Void for comparison. | `docs/phase1-candidate-v3-invalidation.md` |
| **Stage A** | V4 (`dynamic_team_goals_v4`) | `1.4945` (`+0.39%`, bar `1%`) — **FAIL** | Leakage-safe sequential filter fixes V3's bugs but still falls short of 1% bar and trails V2. | `docs/phase1-candidate-v4-development.md` |
| **Stage A** | League-level recency decay audit | Team log `-0.01%`, CRPS `+0.00%` — **REJECTED** | Lowering `lambda` fixes goals (`+7.2% -> +2.5%`) but breaks clean sheets by the exact same amount (`+5.7% -> +11.5%`); level trades goals vs CS 1-for-1. | `docs/phase4-stage-a-recency-audit.md` |
| **Stage B (Minutes)** | V1 (`shrunk_trailing_5`) | Log `0.74198` (`+29.3%` vs pos prior), Spearman-p60 `0.6909` vs `0.7085` — **DEV ONLY** | Huge proper-score gain, but uniform shrinkage blurs starter ranking and historical proxies (target roster, first-kickoff) are unversioned. | `docs/phase2-stage-b-candidate-v1-development.md` |
| **Stage B** | V2 (`recency_weighted`) & V3 (`concentration_adaptive`) | V2 log `0.72625` (Sp `0.7007`); V3 log `0.71205` (Sp `0.6973`) — **FAIL v1.2 RANK GATE** | **Refuted:** sharpening concentrated histories compresses `P(60+)` among nailed starters (especially GKs: `0.815` vs `0.865`), worsening rank resolution. Also recency over-weights dead-rubber GW38 at season boundaries. | `docs/phase2-stage-b-candidate-v{2,3}-development.md` |
| **Stage C (Goals)** | V1 (`xg_informed_trailing`) | Log `0.13781` (`+3.99%`) — **PROBE ONLY** | Proves xG beats goals where measured, but independent Poisson marginals have no Stage A team scale, no Stage B minutes, and no transfer rescaling. | `docs/phase3-stage-c-attacking-candidate-v1-development.md` |
| **Stage C (Goals)** | V2 (`coupled_team_share`) & V3 (`minutes_gated`) | V2 `-6.75%` (**REFUTED**); V3 `+2.12%` (passes 8/8 dev checks — **BEST DEV**) | V2 allocated team goals to DNPs; minutes-gating (V3) fixed it and became prospective default (historical proxies remain dev-only). | `docs/phase3-stage-c-attacking-candidate-v{2,3}-development.md` |
| **Stage C (Goals/Assists)** | Goals V4 & Assists V2 (`exposure_weighted`) | Goals V4 `-0.44%` (**FAIL**); Assists V2 `+1.85%` vs baseline, `-0.11%` vs V1 (**FAIL H2H**) | Pre-xG seasons (2021-22 `-11%`) drag pooled Goals V4; Assists V2 buys resolution (wins RPS/Brier) but exposes 5–10x more rows to top-bucket over-prediction, losing log score. | `docs/phase3-stage-c-*-design.md` |
| **Stage D (EV Backtest)** | 2025-26 GW29-38 V3 vs V1 (`ev_backtest`) | V1 beat V3 on log/CRPS/NDCG; V3 calibration `1.016` was **error cancellation** — **DIAGNOSTIC** | Exposed 3 real composer bugs (all since fixed forward): `P(play)` double-gating destroyed 11.1% goal/assist mass; full-match conceded penalty overcharged subs 4.2x; raw `k/5` minutes caused PIT-80 under-dispersion (`0.740 -> 0.799`). | `docs/phase4-composer-*` |
| **Stage D (Negatives)** | Unmodelled cards / OG / pen misses | `417 pts` (4.7% of total; 90% yellow cards, `-0.051 pts/row`) — **SKIPPED (OWNER)** | Persistent (`r=0.44`), not rare, but small spread (~1.6 pts / 5 GWs) vs other residuals. Later disciplinary model (`+1.14%` joint NLL) regressed red log/Brier (**INCONCLUSIVE**). | `docs/player-disciplinary-development.md` |
| **V2 Football Engine** | Team Env (Goals+xG), Weekly Inner, Weekly SOT | Goals+xG `+0.29%`; Weekly Inner `+0.19%`; Weekly SOT `+0.07%` — **ALL INCONCLUSIVE (<1%)** | Consistent tiny directional gains below 1% bar; SOT slightly worsened CS Brier (`-0.08%`). Retained SDP operationally by owner direction despite historical inconclusive verdict. | `docs/v2-team-engine-development.md`, `docs/v2-weekly-*` |
| **V2 Football Engine** | Tactical Matchup V1 (`numeric1`) & Chance Creation V1 | Tactical `+0.27%` NLL / `+0.48%` CS; Chance `+0.46%` NLL / `+0.76%` CS — **INCONCLUSIVE** | V1 failed Newton backtracking (fixed in `numeric1`); style deltas improved MSE, but matchup interactions added negligible goal NLL and CIs crossed zero. | `docs/v2-tactical-numeric-development.md`, `docs/v2-chance-creation-development.md` |
| **V2 Player Program** | GK Saves V2 (direct shots), OOS-Shot GK Saves (H) | Direct V2 **REFUTED** (`-1.1%` to `-1.2%` in xG era); H OOS-Shot `+2.22%` NLL (**SUPPORTED** standalone) | Direct shots-faced had lower correlation with reality (`0.279`) than V1's goal-rate identity (`0.310`). H passed standalone, but **H-only Full-Points Synthesis** gave only `+0.057%` NLL & regressed CRPS (**INCONCLUSIVE**). | `docs/player-saves-opportunity-development.md`, `docs/full-player-pmf-development.md` |
| **V2 Player Program** | Broad Role (C), Workload Minutes (D), Opportunity (E), Predicted-Env DC (G) | Role `+33.4%` vs last-role but **-13.8% vs EWMA**; Workload `+0.004%`; DC `+3.57%` overall but **-1.54% on transfers** — **INCONCLUSIVE / INELIGIBLE** | Role transition lost to simpler EWMA persistence; workload minutes had near-zero lift; DC failed transfer guardrail; D/E also had only 114/38 folds vs 181-fold Stage B/C bar. | `docs/football-program-completion-2026-09-07.md` |
| **V3.1 Research (Dec 2026)** | Threat ablation, Penalty attribution, Red-card discounting | Threat weight kept (16/683 moved `>=1pp`); Red-card `0.45` kept (`1.00` only `+0.029%`, CI crosses 0) — **KEEP V3 WEIGHTS** | V3 already uses Threat and discounts red-card matches 55% (`0.45` weight). Verified penalty attribution is a genuine data fix (e.g., Villa GW10 McGinn vs Jackson). Discipline watch stays descriptive-only. | Local research branches `research/comet-v3.1-threat`, `research/v31-red-card-discount` |
| **Key-Player Absence (Dec 2026)** | `key_player_absence_v1` (player credit vs V3 headcount) | Attack slope `0.31` (t `2.3`) held-out — **SUPPORTED**; `0.63%` lower xG loss than the V3 rule — **SUPPORTED BUT SEED-FRAGILE, NOT ADOPTED**; owner chose display-only text in the shareable gameweek preview | Losing the leading creator costs `8.0%` xG (`2.8–13.0%`); team-mates recover ~3/4. Defensive absence did not replicate (V3's defence penalty made xG loss `1.09%` worse, post-hoc). With/without records are noise. | `docs/key-players-game-theory.md` |

---

## 4. Key Measured Empirical Constants (Avoid Repeating Past Traps)

Measured on this repository's 5-season archive (`docs/research-adaptation.md`):

- **4 Pooled-Figure Traps — ALWAYS split by season before acting:** (1) xG vs goals (2021-22 has 0% xG, 2022-23 64%); (2) Home advantage (per-season `0.092–0.416`, SE `0.09`, pooled **`0.268`** — never use 1–2 seasons); (3) Stage A Poisson zero (2023-24 outlier `3.147` goals/match explains the whole pooled surplus; 2025-26 `z = +0.32`); (4) V2 xG inner weights (`0.000` when uncovered, rising `0.362 / 0.579 / 0.645`).
- **Promoted priors:** Attack **`0.719x`** (sd `0.157`), Defence **`1.309x`** (sd `0.228`); defence adapts faster than attack over a season. Team strength is **multiplicative** (`atk * def_opp` `r = 0.439` vs subtractive `0.070`).
- **Player signals (always measure within position):** Finishing (`goals - xG`) does not persist (`FWD 0.138, MID 0.060, DEF -0.103`); DEF attacking signal is **xA (`0.784`), not xG (`0.319`)**; GK save rate is a league constant **`67.3% ± 0.4pp`** (`saves + goals_conceded` = SOT faced); opponent playing style adds nothing beyond strength (`|t| < 0.85`).
- **Minutes & exposure:** Season-boundary trailing-5 MUST be **equal-weighted** (GW38 dead rubbers drop nailed starters `0.95 -> 0.73`). Raw `k/5` is over-confident (`5/5 -> 0.897`, `0/5 -> 0.039` is a separate persistent out-of-side regime); shrink with Dirichlet `alpha = 3.5` toward in-squad frequencies (`models/minutes_shrinkage.py`). Newcomer launch price strongly predicts early starts (`GK r=0.619`, capped behind incumbent at `0.284`). Sub conceded exposure by bin (`1-59 / 60-89 / 90`) is **`0.344 / 0.813 / 0.999`** (35% higher than minutes share for subs).
- **Distributions & metrics:** DC counts are **~2x over-dispersed** vs Poisson (`var/mean: DEF 1.88, MID 2.12, FWD 1.61`), so Poisson threshold probs understate hits badly. Never gate count-distribution 80% coverage on raw `[q0.1, q0.9]` — gate **randomised PIT-80**. Never apply Dixon-Coles `rho` to a marginal (cancels identically `< 3e-17`). `sd / sqrt(EV)` is constant (~1.75), so Sharpe ratio ranks identically to EV (`Spearman 0.919`). Pin `maintain_order=True` on every Polars `group_by` for bit-reproducibility.

---

## 5. Repository Map, Working Protocol & Quality Gates

- `config/`: sources, `scoring_<ruleset>.yaml`, `data_quality.yaml`, `pl_sdp_metrics.yaml`, `squad_2026_27.yaml`.
- `src/fpl/`: `ingest/` (API/SDP clients), `storage/` (DuckDB, ledger, SDP runtime), `transform/` (staging/marts), `features/` (PIT-safe read API only), `models/` (V3/V2/scoring/composer), `artifacts/` (typed contracts), `optimize/` (Stage E ILP/transfer planner), `publish/` (atomic BI/dashboard JSON/R2/sanitizer), `insights/` (deterministic + optional renderer), `jobs/` (orchestration & `plan_server`), `validate/` (core folds/harness/metrics).
- `dashboard/`: React/Vite/TypeScript static dashboard (`src/data/` cached validated loaders, `src/lib/`, `src/pages/`).
- `docs/` & `results/`: immutable design records, runbooks, and historical evaluation verdicts.

### Working Protocol & Local Gates
1. Inspect `git status --short` first and preserve unrelated/user-owned changes. Keep tests deterministic and offline.
2. Separate network clients, transforms, features, models, orchestration, and publish contracts. Update code, tests, config, and docs together when a contract changes.
3. Run targeted tests while iterating, then the full gates before handoff:

```powershell
# Python
.\.venv\Scripts\pytest.exe -q
.\.venv\Scripts\ruff.exe check src tests
.\.venv\Scripts\mypy.exe src

# Dashboard (from dashboard/)
npm run lint
npm run build
npm test
```

### Skill Routing
- `$guard-fpl-point-in-time` (`.claude/skills/guard-fpl-point-in-time/SKILL.md`): feature & backtest leakage.
- `$verify-fpl-scoring-rules` (`.claude/skills/verify-fpl-scoring-rules/SKILL.md`): scoring config & replay.
- `$validate-fpl-walk-forward` (`.claude/skills/validate-fpl-walk-forward/SKILL.md`): walk-forward gates.
- `$audit-fpl-live-snapshots` (`.claude/skills/audit-fpl-live-snapshots/SKILL.md`): live capture, rollover & atomicity.
