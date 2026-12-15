# Comet V3.1 player decisions implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compare two players with the exact stored if-available and adjusted values and explain minutes and dated news without changing V3.

**Architecture:** Build an opt-in copy of an existing validated dashboard from the exact V3 primary JSONL, forecast-source DuckDB copy and matching BI export. Add one optional, versioned field to each matched players.json record. The browser selects and sums existing values and leaves older data usable. The experiment, venue comparisons and scoring changes are separate increments.

**Tech Stack:** Existing Python, DuckDB, Polars, pytest, React, TypeScript, Vitest and the existing static JSON validators.

**Spec:** docs/superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md, timing and player-engine parts of 0A and Stage 1.

## Global Constraints

- Work on feature/comet-v3.1-evidence only. Follow AGENTS.md. Do not modify the operational checkout, live database, schedule, sanitizer, optimizer, old artifacts, model inputs, app routes or public deployment. No model fitting, evaluation or network dependencies. No package changes.
- Use exact run, season, permanent codes, season-qualified club IDs, original fixture membership and cutoff-known evidence. Final results only for recent minutes. Missing data stays unknown. Preserve every original raw, adjusted, actual, price, flag and probability field. No browser multiplier, new probability or inferred start. A newer report cannot change a forecast.
- Preserve local and public boundaries, private filters, language and accessibility conventions. Disable optional AI for unrepresentable selectors. No current news used as original news. UTC timestamps with offsets. A date is advisory only.
- The optional player field `decision` has schema_version 1, player_model "comet_v3_full_engine", forecast_role "primary", recorded_at, bootstrap_known_at, next_gw, notice_kind (injury, suspension, parent_club or null), notice_date (YYYY-MM-DD or null), recent, weeks. Run ID, as_of, season, code, team_code, original status, chance and multiplier remain on the enclosing player. All times are ISO strings. recent = {games, minutes_games, starts_games, minutes, starts, sixty} for up to five final club fixtures, or null. Totals null when their own denominator is zero. weeks = [{gw, schedule, raw_xp, if_available_xp, adjusted_xp, input_role, legs:[{fixture, date_relation}]}]. Schedule, role and relation literals follow audit_v3_availability. Stored audit numbers never replace null conditional estimates. No free text or private identifiers in the new field.
- Run from the worktree with D:/Personal/workspace/the_comet_fpl/.venv/Scripts/python.exe and PYTHONPATH=src. Use temporary directories outside tracked source. Start with failing offline tests, show their failure and then passing evidence. Controller owns integration, documentation, local commits, full gates and render checks.

## Review Focus

- Cross-run or same-name joins can silently attach a different forecast. Verify the run hash, roster and fixture legs.
- A player missing one record in five has a smaller measured denominator. A missing start cannot be inferred from minutes.
- A double counts once. A blank and a zero-multiplier player have different explanations.
- A partial range, venue or older package cannot mix raw and adjusted totals within a ranking.
- News, player switches, private filters and links must not leave stale evidence, labels, or provider requests.

---

### Task 1: Recover the exact recent minutes and original report

**Files** · Create src/fpl/publish/v31_player_history.py and tests/test_v31_player_history.py. Inspect existing snapshot storage, the V3 evidence and availability readers and v3_penalty_audit.py before coding.

**Interface** · `load_player_history_evidence(database: Path, manifest: ForecastArtifactManifest, clubs: Mapping[int, int]) -> tuple[bytes, dict[int, dict[str, int | None] | None]]`. clubs maps permanent player code to forecast permanent team code. Return original bootstrap bytes plus recent by player code per the global contract. No changes to existing readers.

- [ ] Write tests for a later correction, season-ID collisions, a transfer, a double, provisional and future matches, missing and zero minutes, missing starts, conflicting identities, duplicate records, hash change and a pending WAL. Assert 0, 60 and an unmeasured game give 60 minutes across 2 of 3 games, one 60+ and starts measured separately.
- [ ] Run `python -m pytest -q tests/test_v31_player_history.py` and confirm the new tests fail before implementation.
- [ ] Use a trusted, immutable, hash-matched database copy. Verify SHA-256, WAL absence and file stability, open read-only with external access off. Resolve the exact original snapshot by season, capture ID, capture time, bootstrap hash and cutoff. Use its authenticated official fixtures and player histories, verify endpoint/parameter, hashes and size of used payloads. Never assume the newest snapshot is the right one. Separate stable codes from season IDs. No direct fetch of TIMESTAMPTZ. Keep ambiguous or unavailable evidence unknown or refuse contradictory identity.
- [ ] Select the active club's last five league fixtures already final at cutoff, within season, ordered by actual kickoff then ID. Match player identity, club, fixture, opponent, venue and kickoff. Honor blank history, unknown minutes or starts and zero-minute games. Exclude prior clubs from this club window. Check raw coverage against the staged identity where required. Do not manufacture dimensions or fill a missing game with a zero.
- [ ] Re-run the focused tests, Ruff and strict mypy. Report changed files, checks, unresolved assumptions and API details. Controller commits.

### Task 2: Publish a validated opt-in decision copy

**Files** · Create src/fpl/publish/v31_player_decisions.py, src/fpl/jobs/build_v31_decisions.py and tests/test_v31_player_decisions.py. Modify src/fpl/publish/dashboard_json.py only at its validation boundary. Use Task 1's exact interface.

**Interface** · `build_decision_copy(*, dashboard: Path, bi: Path, forecast: Path, database: Path, output: Path) -> dict[str, Any]` and `python -m fpl.jobs.build_v31_decisions --dashboard DIR --bi DIR --forecast FILE --database FILE --output NEW_DIR`. Accept an unzipped valid dashboard, including a compact subset. Keep the existing schema version. Validate optional `decision` records and cross-record consistency, including no mixed partial coverage for one enriched run. Add fields to a single matched run per invocation. Reject reassignment.

- [ ] Test the 4.16 / 3.12 / 75% row with a new 100% report, zero available trials, missing leg, confirmed blank, double, changed season/club/cutoff, unrelated run, changed BI or adjusted value, extra evidence fields, duplicates, malformed metrics, wrong model and a failed write. Assert a legacy copy is unchanged and output is atomic. Include a valid source integration test.
- [ ] Run `python -m pytest -q tests/test_v31_player_decisions.py` before implementation. Verify a specific failure.
- [ ] Parse the primary with read_evidence_forecast and is_primary_v3. Require exact original byte hash, derived run ID, BI manifest content identity, registered timestamps and identities, matching original weekly means, roster and legs through the existing BI and JSON validation contracts. Use audit_availability with the original verified bootstrap and Task 1's recent data. Validate the stored inputs, preserve all rows, redact the audit to the fields in Global Constraints. Make complete and incomplete coverage distinguishable. Never divide weekly estimates or treat current reporting as historical evidence.
- [ ] Use a fresh staged directory, preserve all unrelated files and fields, serialize players compactly, recompute file and content hashes, validate fully, then install atomically. A failed command exits 2 without a partial output or changing the source. Write counts and the run ID to stdout. No live wiring.
- [ ] Run the new tests plus tests/test_dashboard_json.py, tests/test_public_dashboard.py and tests/test_v3_fixture_availability.py, lint, format and strict mypy for changed files. Controller commits.

### Task 3: Show one consistent basis on Players

**Files** · dashboard/src/data/types.ts, dashboard/src/lib/playerDecisions.ts and its tests, dashboard/src/pages/PlayersPage.tsx and tests, dashboard/src/components/PlayerStatTable.tsx and its tests, one new dashboard/src/components/DecisionBasis.tsx if needed. Use existing translation files only for the new copy.

**Interface** · Add optional PlayerRecord.decision matching the global contract. Export `decisionRange(player: PlayerRecord, from: number, to: number)` returning `{ adjusted: number | null, conditional: number | null }`. Export a reusable run/season/horizon decision eligibility check for Task 4. Sum only complete stored weeks from one player and identical forecast. Do not compute model metrics in TypeScript.

- [ ] Test reordered rankings, changed current report, missing week, missing leg, true blank, zero trial, double, vintage switch, filter, saved sort, summary and restricted AI behavior. Verify new tests fail with `npm.cmd test -- playerDecisions PlayersPage PlayerStatTable --maxWorkers=2` in dashboard.
- [ ] Add a small, accessible two-basis selector by the forecast controls. For an enriched V3 run, default to adjusted only in the new opt-in copy with all venues. Keep legacy raw behavior on packages without evidence. Clearly explain raw-only fallback for a venue or unavailable evidence. Label V3 if-available separately from legacy raw and leave unsupported totals unranked. Preserve existing explicit sorting. Keep conditional and adjusted values side by side in the selected week detail with the original flag. Retain raw 0 for audit when there were no available trials. Current flag changes neither.
- [ ] Use one basis for the selected week, total, visible per-week xP columns and five-week xP over complete weeks. Preserve probability and price/value calculations on their existing basis with labels, or hide incompatible displays. Reflect the basis in summaries and any visible export/capture. Null values sort last. Keep local squad filters and disable optional AI for any unrepresentable state. Do not affect other consumers of PlayerStatTable.
- [ ] Re-run focused tests, type checks and scoped lint. Verify English and Thai and report the shared API for Task 4. Controller commits.

### Task 4: Compare two players on the active Players page

**Files** · dashboard/src/pages/PlayersPage.tsx and tests, dashboard/src/components/PlayerDecisionComparison.tsx and tests, scoped styles and new locale entries if needed. Consume the shared helper from Task 3.

- [ ] Write failing tests with `npm.cmd test -- PlayersPage PlayerDecisionComparison --maxWorkers=2`. Cover same-name players, hidden/out-of-scope selection, switch of vintage, newer status, differing denominators, blank vs missing vs double, unverified date, changed leaders, zero trials and old data.
- [ ] Provide two searchable, distinct player choices keyed by code, scoped to the same selected run. Keep explicit choices coherent with existing route selectors and filters. Use the same first 1, 3 or 5 complete weeks when available. Show one paired comparison for starts or captaincy and transfers. Show a compact Compare players disclosure next to the ranking controls without disrupting table access. Read only visible rows from the full forecast objects. Whole-week comparison is available with both venues, with a clear explanation when filtered to one venue. Avoid persisting names, private filters or manager IDs. Reset the pair on a run change. Keep the retired Player Analytics route and redirect untouched. Disable unrepresentable optional AI. Preserve existing routes and privacy. Use concise English and Thai labels and fit phone widths.
- [ ] Show adjusted and if-available xP, forecast time, recording and bootstrap times, original vs updated availability and which input is carried. Show per-week details, per-leg dates and advisory or post-notice zeros without suggesting eligibility or a start. Keep a raw audit zero accessible. Display measured last-five club minutes, starts and 60+ with denominators. Avoid probability or captaincy claims derived from a scalar. When the selected comparison cannot be made, explain why. Keep legacy data functional.
- [ ] Verify focused tests, scoped lint and TypeScript. Report assumptions and edge cases. Controller commits and checks the opt-in preview on both phone and desktop, including local and hosted mode.
