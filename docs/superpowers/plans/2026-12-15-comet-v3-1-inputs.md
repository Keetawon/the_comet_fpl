# Comet V3.1 input repairs and fixture availability

**Goal** · Correct witnessed penalty takers and corroborated attempts behind separate research switches. Explain the risk of carrying availability into every fixture without changing a saved prediction.

**Spec** · [Forecast and matchup requirements](../specs/2026-12-15-comet-forecast-and-matchups-design.md), stages 0C, 1 and 4, and the [penalty audit](../../comet-v3-1-penalties.md). Owner requested the next increment on 15 December. This develops isolated tools. It grants no permission to compare candidate results or adopt a new forecast.

**Architecture** · A read-only, versioned resolver supplies the V3 runtime only when explicitly requested through Python. A separate offline availability report interprets an existing immutable forecast, versioned status and fixture evidence. No new live CLI switch or artifact schema.

## Global Constraints

- Comet V3.1 on feature/comet-v3.1-evidence. No V4 label, tuning, historical evaluation, real model run, default, config, SDP health, optimizer, scoring, publication or operational job change.
- Python 3.12, strict mypy, existing dependencies. Offline synthetic tests, test first. Preserve raw NULL and distinguish unknown, unsupported, fallback and measured zero. Event time < cutoff, version knowledge <= cutoff, aware timestamps, permanent codes, exact seasons and fixtures. Never read targets or future outcomes.
- Use D:/Personal/workspace/the_comet_fpl/.venv/Scripts/python.exe, PYTHONPATH=src, PYTHONDONTWRITEBYTECODE=1, pytest -p no:cacheprovider with a short, fresh unique --basetemp under D:/Personal/workspace/the_comet_fpl/data. No live database or network. Controller handles commits, integration, retained-input checks and documentation.

## Review Focus

- Late sources, cross-season collisions, incomplete evidence, nulls and conflicting player or team identity cannot unlock a correction.
- A positive post can describe a single missed penalty which has already been counted. Prove every increment with independent FPL misses.
- A suspension date is advisory. A confirmed end of a ban permits consideration, never a guaranteed start, minutes or points.
- Reproduce the existing default with no extra data dependency. No fitted accuracy claim.

### Task 1: Resolve penalty evidence

**Files** · Create src/fpl/storage/v3_penalty_evidence.py and tests/test_v3_penalty_evidence.py. Keep logic small and separate database retrieval from validation. Use the established storage-layer convention.

- [x] Write failing in-memory DuckDB and Polars tests for the GW10 case and late event, late crosswalk, bad digest, stale or conflicting revisions, mismatched or ambiguous identities, goal conflicts, multiple takers, missing feed, shootout exclusion, explicit null, two missed attempts, post-only and overlapping saved/post. Test that deleting future rows reproduces the earlier result.
- [x] Expose resolve_v3_penalty_evidence(con, *, season: str, as_of: datetime, player_history: pl.DataFrame) on caller-supplied cutoff-known V3 player history. Scope to this season and already played kickoffs. Support rows as used by build_v3_runtime, including fixture, code, team_code, was_home, goals_scored, own_goals and penalties_missed. Reject ambiguous player identity, side or duplicate rows. No table or data mutations.
- [x] Read stg_pl_sdp_fixture_crosswalk by resolved_at with corroborated identities, stg_pl_sdp_team_match_stats by known_at and exact payload and side, raw_pl_sdp_payload for pl_sdp match_stats and match_events by fetched_at. Use season, provider match, side and permanent codes. Require unique, coherent latest versions as of cutoff, matching staged totals and raw payload hashes. Do not use an older event after a conflicting or malformed latest success. Explicit invalid evidence fails closed to a labeled unresolved reason. Missing evidence must not silently certify baseline estimates.
- [x] Verify both team IDs and regulation goals in homeTeam and awayTeam, including multiple regular or penalty goals, opposition own goals and shootout exclusion. FirstHalf and SecondHalf are regulation. Each Penalty scorer must match the correct club and player and reconcile team attPenGoal and official player histories. Fixture 98, away 7, N. Jackson 517052 regular and McGinn 122806 penalty must select only McGinn, while a missing event leaves the estimate untouched.
- [x] Independently allow a team attempt correction only when positive attPenPost exactly accounts for a gap between reported non-post misses (attPenTarget and attPenMiss) and complete official penalties_missed. Require measured attPenGoal. Sparse omitted miss categories can be reconciled by an exact partition with official totals, never infer explicit null as zero. A saved shot already counted once cannot add another attempt. Never use penaltyWon as attempts.
- [x] Return deterministic typed per-side decisions keyed by (season, fixture, team_code), distinguishing verified counts from unresolved and no change. Include the verified player counts, corrected team attempts if justified, precondition totals for safe integration, reasons and source provenance (match ID, times, payload IDs and hashes). No model fitting. Run focused tests, lint, format and typing. Report the exact API to the controller.

### Task 2: Apply separately selected penalty corrections to V3 research inputs

**Files** · Modify src/fpl/models/v3_production_adapter.py and create tests/test_v3_penalty_adapter.py. Consume Task 1 through the new storage API.

- [ ] Red tests first. Preserve the default path with no additional tables or queries. Provide an explicit Python-only v31_penalty_policy option with off, takers, posts and both modes. Reject invalid policy. Store version, policy, accepted changes and any fallback reasons and supporting evidence on the opt-in runtime. Do not expose to the scheduled job.
- [ ] Apply verified changes to the requested season and exact fixture, team and player only after matching existing totals. A taker change requires a matching measured baseline goal count independently of unrelated attempt fields. A post change requires both the goal and full attempt preconditions. Reject naive opt-in cutoff times before conversion. Replace all heuristic allocations on the verified side as one unit. Do not accumulate over them. Unknown sides keep the current fallback. Respect both cutoff checks. Keep the 0.785 player and 0.78 team conventions, misses counted once, and use the corrected team attempts for the opponent too.
- [ ] Use synthetic fixtures, intercept model inputs without real fitting, verify both switch directions independently and together including the exact N. Jackson and McGinn npxG values, unavailable evidence, empty and legacy paths. No optimizer or published artifact changes. Run focused tests, lint, format and typing.

### Task 3: Report fixture-specific availability from saved V3 forecasts

**Files** · Create src/fpl/validate/v3_fixture_availability.py, src/fpl/jobs/audit_v3_availability.py and tests/test_v3_fixture_availability.py. Use existing artifact readers and input validation conventions.

- [ ] Write red tests for verified suspension then clearance, doubles, blanks, schedule revisions and club changes, late evidence, contradictory and incomplete coverage, missing proof, injuries with estimated dates, carry forward, roster codes, bad bootstrap identity, two different availability bases and no available trials.
- [ ] Provide an offline JSON command python -m fpl.jobs.audit_v3_availability --forecast FILE with optional --bootstrap FILE (the matching raw JSON verified by its manifest hash) and --evidence FILE (typed, independently supplied suspension evidence). Validate exact season, forecast identity, primary V3 player engine, aware UTC cutoff and source times. Only use the matching next-round status. Treat mismatched or unverified inputs explicitly. Never use later actuals, an unverified status or a new schedule silently.
- [ ] Emit one deterministic record per selected player-week, with separate legs, original stored raw and adjusted xP, original availability, role of the next-GW input, and per-leg date and eligibility status. Mark when a leg is before, on or after an unambiguous original notice date from Suspended until or Expected back. Use a timezone-aware comparison for the league calendar and resolve the year from season context. Ambiguity, invalid dates, incompatible status or unavailable news stay unknown. This marker never determines eligibility. Show blank versus missing, counts and explicit provenance. For a zero multiplier report the conditional estimate unavailable, preserve both stored audit values. Do not assign a gameweek mean to each leg or manufacture adjusted distributions. Include a concise filter by stable player code and useful affected-player summary. Do not publish private data or full news strings.
- [ ] Only accept an explicit versioned suspension decision for an exact EPL fixture, player, club, opponent, scheduled kickoff and applicable ban with verified competition and intervening schedule, reason, remaining-ban evidence, known time and traceable source identity. Label this as caller-supplied evidence. Select the latest applicable version as of the cutoff and block stale identity, conflicts, reschedules, changes of club, partial or withdrawn proof. No inferred clearance by counting gameweeks, free text or a return date. A clearance is eligibility only. Retain the stored projection and flag changed inputs requiring a new simulation. Other injuries and doubtful players retain the original overlay with uncertainty marked. No fitted or simulated outcomes.
- [ ] Return machine-readable JSON and an actionable error with exit 2 for invalid contracts. Run focused tests, lint, format and typing. Document the exact optional input schema in the handoff.

### Task 4: Reproduce penalty checks from a retained forecast

**Files** · Create src/fpl/jobs/audit_v3_penalties.py, src/fpl/validate/v3_penalty_audit.py and tests/test_v3_penalty_audit.py. Expose the Task 1 resolver as a small read-only report with no fitting or candidate run.

- [ ] Test first with a temporary offline source and synthetic forecast. Refuse a changed database hash, WAL file, invalid artifact, wrong role or incompatible player engine. No creation of missing databases.
- [ ] Accept only explicit paths via python -m fpl.jobs.audit_v3_penalties --forecast FILE --database FILE. Validate using read_evidence_forecast, exact primary V3 engine identity and original manifest SHA-256 of the database. Check the local file with a streaming digest. Open an immutable copy in read-only mode at UTC, no external access, reject a pending WAL and check for concurrent changes. Use the artifact cutoff and season only. Do not return raw payloads or expose local paths in JSON.
- [ ] Call load_player_history and the same resolver for finalized current-season fixtures. Derive finality from the latest cutoff-known version of stg_live_fixture_version per season and fixture before filtering. Require reciprocal sides and exact permanent identities and kickoff. Report exclusions including provisional fixtures. No point targets. Include fixture and side evidence status, player codes with verified penalty goals, player miss counts if known, verified team attempt corrections, reasons, source identities and cutoff times. Give coverage, separate verified and unresolved totals, and the original database and artifact hashes. Do not call predict or build_v3_runtime, copy the heuristic or invent results for unknowns.
- [ ] Check zero coverage, future, contradictory and mixed-finality inputs and ensure the CLI exits 2 on invalid contracts, 0 on a completed audit. Preserve source files and use deterministic JSON. Run focused tests, lint, formatting and typing.

## Controller verification

- [ ] Use the retained forecast database read-only and the saved forecast with original bootstrap bytes. Reconcile penalty decisions against the witnessed case and missed attempts. Verify eligibility and carry-forward examples. Do not fit or score a candidate.
- [ ] Check compatibility and run the Python test suite, Ruff and strict mypy. Distinguish known baseline failures. Record exact limitations and offline usage. Review the full branch and leave the work isolated.
