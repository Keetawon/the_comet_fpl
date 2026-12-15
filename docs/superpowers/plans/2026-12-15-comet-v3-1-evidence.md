# Comet V3.1 forecast evidence implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Audit pre-deadline comparisons and preserve enough evidence for a future independent, offline market comparison.

**Architecture:** Keep the existing model and primary forecast contract. Add a read-only copy audit, opt-in diagnostic evidence on the existing V3 provenance and an offline market comparison command. Write deterministic JSON to stdout. No live feeds, no outcomes, no score fitting and no public data changes.

**Tech Stack:** Existing Python 3.12+, Pydantic, pytest, Ruff and strict mypy.

**Spec:** docs/superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md, first assignment 0B plus owner-directed independent comparison preparation. Player UI, experiments and scoring remain later stages.

## Global Constraints

- Name the increment Comet V3.1. Existing config name, version, calculation, selector, model parameters and historical files remain untouched. No rerunning historical research or fitting models.
- Use the existing prospective JSONL reader and source keys. Explicit paths only. No new dependency, database or network. UTC instants, no inferred coverage or missing-to-zero conversions. Preserve doubles, blanks, and both team sides.
- Keep input artifacts immutable. Report unverified evidence separately. Do not assume a model just from a run label. Deterministic synthetic offline tests. CLI contract errors exit 2 with useful messages, completed reports are JSON.
- Run from this branch with Python from D:/Personal/workspace/the_comet_fpl/.venv/Scripts, PYTHONPATH=src. Run focused pytest, Ruff format and lint and mypy. Controller owns integration gates, branch commits and documentation.

## Review Focus

- Original availability-adjusted means may differ while all raw means agree.
- A later snapshot can have identical values or point to the next round.
- Two marginal goal distributions do not identify a joint distribution.
- Reversed clubs, tied quote timestamps or duplicate rows must never silently determine the result.
- The original forecast and simulation must be identical with and without optional evidence, apart from the new diagnostic record.

### Task 1: Forecast copy integrity

**Files:** Create src/fpl/validate/v3_evidence_input.py, src/fpl/validate/v3_forecast_audit.py, src/fpl/jobs/audit_v3_forecast.py and tests/test_v3_forecast_audit.py.

**Interfaces:** `python -m fpl.jobs.audit_v3_forecast --forecast forecast.jsonl --comparison comparison.json`. Use `read_artifact_bytes`. A typed, strict comparison JSON supplied by the caller contains the original run_id, artifact_sha256, recorded_at and official deadline, plus the copied run_id, season, origin GW, as_of, role, bootstrap SHA-256, bootstrap known time, bootstrap next GW and rows. Require an explicit complete copy for the forecast window with gw, permanent code, fixture_ids, raw and adjusted xP. Name the fields clearly in --help and report the exact schema to the controller. Reference role, as_of, source hash, schedule capture IDs and season come from the artifact. Compare schedule capture IDs too. Report the externally asserted run identity as supplied evidence, not independently authenticated. No outcomes accepted.

- [x] Write red tests for a matching pair, wrong hash, late source, wrong next GW, wrong role, unmatched legs, different schedule, duplicate, missing or extra key, missing evidence, reversed ordering and equal projected xP. Include a double and a blank. Verify edited adjusted xP alone is counted independently and values differing only by <=1e-8 pass.
- [x] Run pytest -q tests/test_v3_forecast_audit.py and observe missing behavior.
- [x] Implement a deterministic audit comparing full rows by (season, gw, code) with exact fixture IDs. Report run identifiers, counts, source and recording times, discrepancies, missing or unverified evidence and stable reason codes. Check actual bootstrap known times against cutoff, recording and deadline. Preserve original metadata. Treat as_of after recording as a flagged legacy exception needing review. Fail closed on invalid UTC, nonfinite fields, extra outcome fields or wrong identity. Use code to break equal-xP ties if reporting ranks. Report verified player model from component_modes and per-fixture engine only with direct evidence, otherwise unknown. Separate invalid, incomplete and matched states. CLI reports mismatch or incomplete via exit 1. Never calculate performance.
- [x] Run focused checks and return the input example, tests and results. Controller commits the isolated changes.

### Task 2: Opt-in joint score evidence

**Files:** Modify only src/fpl/models/v3_production_adapter.py and src/fpl/jobs/prospective_points_v1.py. Create tests/test_v3_score_evidence.py and src/fpl/artifacts/v3_score_evidence.py.

**Interfaces:** Add `--include-v3-score-evidence` default false, keyword `include_v3_score_evidence: bool = False` on predict_prospective_points and predict_horizon_v3. Keep the existing artifact schema. Under the per-fixture object in component_modes['football_environment.provenance'] parsed as JSON at football_engine_v3.fixtures[str(fixture)], optionally include `score_evidence` with `version` '3.1', `engine` 'football_engine_v3', `season`, `gw`, `fixture`, `home_code`, `away_code`, `tail_from`, `joint_grid`, `p_home_win`, `p_draw`, `p_away_win`. Use engine probabilities verbatim. Provide `read_score_evidence(artifact: ProspectivePointsArtifact) -> dict[int, ScoreEvidence]` for task 3. ScoreEvidence has the same typed fields. Missing legacy evidence returns an empty dict. Reject malformed, partial or inconsistent evidence.

- [x] Test disabled path unchanged, enabled retains exact simulated table and result probabilities, reciprocal teams, tail and caller identity. Cover inconsistent grid mass, negative or nonfinite cell, wrong shape, different team marginals, false result, malformed metadata and incomplete fixture coverage. Include fallback/legacy behavior.
- [x] Run focused pytest for the expected failing tests.
- [x] Pass the opt-in only to a primary V3 path where exact diagnostics can be recorded. Refuse unsupported modes clearly. Never synthesize a table for legacy/fallback rows, modify the shadow, alter official scoring, change routing, consume RNG or round evidence. Validate metadata and match every grid to the stored reciprocal team goal distributions at absolute tolerance 1e-9 and to the actual per-fixture diagnostics. Require correctly shaped finite probabilities, normalized rows in aggregate and model-consistent 10+ treatment. Reject partial coverage when the evidence is present. Keep old command behavior unchanged.
- [x] Run focused pytest including tests/test_v3_engine_production.py, tests/test_prospective_points_artifact.py and the new tests. Return details to controller for commit.

### Task 3: Independent market comparison

**Files:** Create src/fpl/validate/v3_market_comparison.py, src/fpl/jobs/compare_v3_markets.py and tests/test_v3_market_comparison.py.

**Interfaces:** `python -m fpl.jobs.compare_v3_markets --forecast forecast.jsonl --quotes quotes.json --deadline UTC --recorded-at UTC`. Consume read_score_evidence from task 2. Accept a typed JSON array of complete decimal quote sets with provider, season, gw, fixture, home_code, away_code, observed_at, market and prices. Support regulation-time `home_clean_sheet`, `away_clean_sheet`, `both_score`, `over_2_5` with yes/no prices and `result` with home/draw/away. Record provider separately. Do not assume independent books or combine incomplete prices.

- [x] Write red tests covering overround (2, 3.5, 4), correct clean-sheet direction, correlated draw, both-score and total, no grid for old runs, post-cutoff and in-play exclusions, identity error, duplicate ties, reversed clubs and bad prices.
- [x] Observe expected red. Implement latest eligible complete set per provider/fixture/market known by original as_of, deadline and recorded_at, strictly before kickoff. Exclude wrong dates and identities with counts, reject ambiguous duplicate times, malformed odds, booleans, extra keys and invalid markets. Check the original forecast role and time. Use existing team clean sheets on legacy artifacts. For other markets require exact score evidence. Preserve missing cases, never infer a grid. Normalize inverse prices within each set and show quoted prices, overround, implied and Comet probabilities and signed Comet-minus-market percentage-point gaps. Include forecast digest, source time, lead and coverage. This is a price comparison only. Do not compute accuracy, bet recommendations or feed forecasts.
- [x] Run focused tests, report CLI sample and results. Controller commits the isolated changes.
