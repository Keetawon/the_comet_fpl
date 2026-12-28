# Matchday data, coverage and evidence

Matchday reads published football facts. Its adapters have no database credentials, manager data, optimizer dependency, forecast writer or fallback to a workstation. A successful public fetch establishes **access**. Fixture-level gates separately establish **eligibility**.

## Read path

```mermaid
flowchart LR
    Runs[Existing prospective run] --> Export[Sanitized dashboard generation]
    Ended[Ended match observations] --> Export
    Official[Hourly official FPL reporting] --> Capture[Immutable official capture]
    Export --> Verify[Verify public inventory and clocks]
    Capture --> Verify
    News[Optional public news] --> Verify
    Verify --> Facts[Matchday facts]
    Facts --> Insights[Rank descriptive evidence]
    Insights --> Draft[PNG and validated Thai caption]
    Facts --> Holds[Quality holds and warnings]
```

`social/comet_social/sources.py` reads HTTPS GETs from [the existing public data origin](https://data.thecometfpl.com/current.json). It pins one generation, requires the inventory hash and path to agree, enforces bounded reads and checks the decompressed JSON bytes against file sizes and SHA-256. Redirects and unsupported schemas fail closed. Repeated read attempts are limited to transient transport errors, throttling and selected server failures. No private plans, IDs or optimizer audits are loaded into Matchday facts.

| Authority | Use and constraints |
| --- | --- |
| `current.json` → `generations/<digest>/data/{manifest,summary,players,fixture_matrix}.json` and `sdp/publication_status.json` | Public read models v9. Verify the manifest digest and export stamp against publication status. Match exactly one run across the summary, status and manifest, including season, horizon, run ID and cutoff. |
| `team_actuals`, `player_actuals` and their `*_provisional_actuals` companions in that generation | Official season observations and separately labelled ended matches. A final record supersedes a provisional one only for the same identity. No archive substitution. |
| `live-fpl/current.json` → `live-fpl/captures/<capture_id>/{bootstrap-static,fixtures}.json.gz` | Check receipt identity, both replay digests and season dimensions. This independent reporting capture controls kickoff, status, club membership, team names, web names, current price, ownership, set-piece order, availability and official FDR. |
| Optional `sdp/rest_summary.json` | Accept witnessed player workload with complete coverage, exact next fixture and observed current club. Exclude unresolved international windows. Elapsed hours between kickoffs do not measure player recovery. |
| Optional `news/current.json` | Keep source and timing metadata for eligible reports, limited to the season, club and roundup GW with healthy source, chronological timestamps and fresh coverage. No automatic quotations, lineups, projected return dates or claims from translated press copy. Prefer current official FPL injury, doubt and suspension indicators. |

### Live read check on 27 December 2026

At 10:35 UTC, public GETs returned dashboard generation `41826c944a1ca9218c4bba14ebaffbca5888e256d81eb3a7a18a4e07d9bb9a85`, exported 07:12:29 UTC. Its published GW17 forecast `d8fc6f169b0bcb1b7e499e522877da69d49dbb65f184d1f034d8444a287b02c5` had a 25 December 07:08:44 UTC cutoff. The mode checks passed and fixtures 162, 168 and 163 all used `SDP_PRIMARY` on both sides. The hourly capture was dated 05:55:18 UTC, approximately 280 minutes old. All three correctly received `official_capture_stale` and `availability_stale` and no featured players. Upcoming GW18 slots needed a GW18 primary vintage. These observations describe one read, with no inference about current feed health or the cause of a delay.

The existing [hourly reporting workflow](../../.github/workflows/official-fpl-refresh.yml) and [provisional republisher](../../.github/workflows/provisional-republish.yml) operate separately from this service. Check their latest successful runs, capture timestamps, branch and production environment configuration before activation. Do not relax the 90-minute safety limits to work around publication lag.

A public export suffices for unattended Matchday use **while its sources remain fresh**. A provisional refresh does not create a new forecast. The [SDP operational runbook](../sdp-primary-operations.md) describes a separate pre-deadline operation with a retained operational database, immutable input versions, receipts and paired evidence. Running only Studio does not move that operation to the cloud. For unattended coverage across gameweeks, operate the existing authorized forecast and sanitized publication jobs on a separate trusted host with those inputs or keep publishing approved vintages via the existing workflow. Never upload DuckDB, planner data or private receipts to public R2. Existing schedules, sanitizer, model logic and scientific evaluation contracts are unchanged.

### Live read check on 28 December 2026

At 08:40 UTC (15:40 Bangkok), the public dashboard had moved to GW18. Generation `019bd6079cc0bdbeed8198029319e12038d9077596d3d0fc47531ae6eb57f773` supplied primary run `8372cb4d016067e27e07421fb16a4acd98fcdf338263fe9ad1dd508ce17a0440`. All ten GW18 fixtures were present. The official snapshot was timestamped 02:53:55 UTC, about 347 minutes old. Every fixture received both `official_capture_stale` and `availability_stale`. No candidate or publishable preview was produced from those rows.

Four scheduled refresh jobs on the preceding main commit completed successfully. Their log timestamps show starts at [13:29](https://github.com/Keetawon/the_comet_fpl/actions/runs/52115770084), [18:54](https://github.com/Keetawon/the_comet_fpl/actions/runs/52155663167) and [22:56](https://github.com/Keetawon/the_comet_fpl/actions/runs/52184409060) UTC on 27 December and [02:53](https://github.com/Keetawon/the_comet_fpl/actions/runs/52212756557) UTC on 28 December. They ran in under 30 seconds each. An 80-day workflow audit (285 runs instead of ~1,920) confirmed that GitHub Actions `on: schedule` drops ~80% of hourly triggers (4–11 hour gaps), whereas `workflow_dispatch` starts immediately.

At 10:42 UTC on 28 December, dispatching `official-fpl-refresh.yml` on `main` ([run 52278227001](https://github.com/Keetawon/the_comet_fpl/actions/runs/52278227001)) completed in 31 seconds and refreshed `live-fpl/current.json` to `10:43:21 UTC` (`capture_id` `3a3640cdb2ad05d1905ac46609d16caa031ce8d75e59815d1451cda816d1ae86`). A subsequent public-only `tools.upcoming` read check at `10:43:55 UTC` (`age_minutes: 0.6`) cleared all staleness holds and rendered all four GW18 sessions (ten fixtures) directly from the public feed without relaxing the 90-minute limit.

For permanent cloud freshness, `dashboard/worker/official-fpl-scheduler.ts` (`wrangler.official-fpl-scheduler.jsonc`) adds a scheduled-only Cloudflare Worker (`17,47 * * * *`) that performs a lightweight `HEAD` check on `live-fpl/current.json` and triggers `workflow_dispatch` on `official-fpl-refresh.yml` (`main`) whenever the feed is >= 25 minutes old or unreadable. See [Hourly official FPL reporting](../hourly-official-fpl-reporting-2026-10-05.md#december-28-freshness-diagnosis--cloudflare-cron-dispatcher) for the three-command owner deployment.

### GW18 rehearsal on 28 December 2026

At 09:54 UTC, generation `412eb04a536de5f5d9cd23fb6c3feefafbdd22a0b109069efd8e2029f94c46b6` supplied primary run `89f5c5947b11447b0b742122c3b030e652d7ef1c177b6ebc315be0c58d6261c5`. The public official feed remained at 02:53:55 UTC, 421 minutes old. Both holds remained across all ten fixtures.

The [separate local rehearsal](README.md#review-the-upcoming-gameweek) used fresh FPL capture `f7c5134da7e0f6fb2a238b6916071804e0ab2e380b5f082b2ac4509420a6b393` at 09:43:22 UTC with 691 players and 380 fixtures. It used the existing published forecast and observed match rows. This read was limited to bootstrap and fixtures for editorial verification. It supplies neither a durable R5 history nor a replacement for the public worker's FPL authority. No cloud pointer, model, capture schedule or delivery ledger changed.

The rehearsal produced three albums and one single. On both 30 and 31 December Bangkok time, the kickoffs are 02:30 and 03:15. Two hours before each would be 00:30 and 01:15. The 60-minute spacing rule makes the second proposal 01:30 at the earliest. Each club had one provisional match in its last five. Both the Thai copy and the poster retain this qualification.

## Eligibility and measurement

- Times are UTC-aware. The official schedule supplies fixtures even when forecast coverage is missing. Require a future confirmed kickoff, valid GW and explicit false start, finish and provisional flags. A missing slot or GW is postponed. A past clock does not prove completion. Accept finished only from explicit confirmation.
- The selected run must be the current GW's published **primary** with SDP V2, V3 attacking, coupled assists, rostered decay, the current prior rule and published full player engine. A comparator, diagnostic, stale vintage or rollover does not qualify. The two official sides must match both the export-time schedule and vintage by fixture, season, GW, permanent club, opponent, venue and kickoff. Each double-gameweek leg stands alone. A documented incumbent fallback inside a primary run stays labelled.
- Projected goals come from `lambda_for`. Clean sheet probability uses `probability_clean_sheet` only. Projected goals and measured historical xG are different quantities. The published ease indices are custom context, separate from official FDR. There is no scoreline rounding, home/draw/away probability reconstruction, unsupported stadium lookup or inferred league position.
- Form uses the season's ended league fixtures only. Require complete official ended-match coverage and reciprocal scores and identities before showing form. Keep season, last five, last five at home and last five away separate. Preserve counts, W/D/L in chronological order, scored/conceded totals and rates, clean sheets, measured xG/xGC counts and totals, plus provisional counts. An incomplete window stays short. Missing measurements are null. Insights never use provisional evidence.
- Match a player by permanent code and current club and position. Rank eligible players by published **fixture** xP with stable ties. Suppress removed, flagged, ineligible and uncertain players. A rerun after a transfer excludes the old shirt and old-club forecast. Keep up to three featured players, with additional editor choices. Recent appearance stats are separate from selection. Exclude zero-minute rows and require continuous current-club records through the latest completed team match. A gap never counts as a blank.
- The observed public export has no fixture expected minutes, and `probability_sixty_minutes` is explicitly null. Do not infer either from ownership, recent minutes or appearance rate. A differential requires measured projected minutes (default at least 45), xP at least 3, eligible status and ownership strictly below 10%. No differential appears unless all are supplied. Big-chance rankings, confirmed lineups and speculative rotation claims are also withheld without sufficient evidence.
- `editorial.yaml` sets independent age limits for official fixtures, availability, forecast cutoff and creation, dashboard publication and export, news, and observed rest. Future timestamps fail freshness checks. Essential failures block generation or delivery. Optional coverage issues are omitted or warned. A held job may recover on a later successful refresh while its kickoff window remains open.

## Poster averages

The poster shows each team's form above its measured averages. Both use the latest one to five ended Premier League fixtures in the same season, home and away combined. Each observation is one match, so two legs in a double gameweek count separately.

- **W/D/L** comes from the observed score from that club's perspective. More goals scored than conceded means a win, equal scores a draw and fewer goals a loss. Read both rows left to right from oldest to newest. In [GW17 fixture 166](../../social/examples/gw17.json.gz), Hull's `W D W W L` ends in a loss and Liverpool's `D W L D W` ends in a win.
- [`recent_form`](../../social/comet_social/poster_stats.py) checks that every letter is valid, the sequence length equals the number played, and the results agree with any supplied totals and historical scores. Missing results leave the sequence empty. A missing match never counts as a draw.
- An explicit official home or away score that contradicts the observed record clears the affected form and blocks the preview with `form_score_mismatch_<club-code>_<fixture>`. Wait for corrected source evidence. Missing official score fields never supply or overwrite a dashboard result.
- **xG** is the team's measured expected goals total divided by matches played in that window. **xGC** uses expected goals conceded over those same matches. A measured zero is valid. Keep full precision until display, then show two decimals.
- The averages require both measurements in every match for both teams. Omit the xG and xGC comparison when coverage is missing. Verified W/D/L results can still appear. Keep other fixtures in the album independent. Never substitute a season average, a venue split or projected goals.
- Check the averages against their totals and denominators. Validate unique historical fixture IDs, exclude the previewed fixture and reconcile the window and provisional count against the history when supplied. Contradictory evidence stops generation.
- Label the actual sample size. If the teams have played different numbers of matches, show both counts. Identify provisional results by club and count.

In [historical fixture 168](../../social/tests/test_poster_stats.py), Manchester United recorded 11.72 xG and 8.63 xGC over five matches. The graphic and caption show 2.34 and 1.73 per match. Forest's 8.90 and 7.79 over five become 1.78 and 1.56. These describe earlier matches. Forecast quality checks remain in force even when the layout omits forecasts.

## Insights and Thai text

`insights.detect` returns ranked, reproducible records with subject IDs, date bounds, evidence, fixture IDs, units, method, source, export timestamp, validation and score breakdown. The evidence hash plus category identifies a claim. Editorial score weights use sample support, pattern magnitude, recency, FPL relevance, ownership, narrative and discussion potential. These are ranking heuristics. There is no significance test, effectiveness claim or model retuning. Prefer distinct subjects for the first three insights.

Team droughts need at least five trailing league matches. Five-match xG comparisons need all five measurements. Attacking blanks require a midfielder or forward without a goal or assist in at least four consecutive appearances, each at least 30 minutes. A full FPL blank is stricter. It excludes returns for goals, assists, bonus, positional clean sheets, defensive contributions or goalkeeper saves under the [season rules](../../config/scoring_2026_27.yaml). Appearance points and deductions are separate. Missing relevant fields, including goalkeeper penalty saves, prevent this claim. Identical point streaks use replayed `points_under_rules_2026_27`, never silently substituted recorded scores.

**Matchday poster** builds short Thai copy locally and skips the AI selector. The caption and alt text use the same result sequence and measured averages as the poster. Five styles vary the closing question. For a standalone fixture, `storytelling` can also add one “รู้หรือไม่?” line when the lead fact is verified, fits on one line and contains at most 80 characters. Albums use the reviewed fixture order and share a kickoff or sample label only where it applies to all entries. The editor can remove the optional fact or question and choose an approved closing. The validator keeps the fixture context, results, averages, qualifications and footer together.

**Analytical layouts** allow the editor to rearrange or remove supported material and substitute approved prompts while retaining fixture context, source caveats and the footer. An edited number, unsupported free-text claim or mismatched fixture fails validation. The optional [structured-output selector](https://developers.openai.com/api/docs/guides/structured-outputs) receives only verified insight IDs and Thai lines. It can choose one supplied ID. Refusal, timeout, extra keys or an unknown ID keep deterministic copy. It receives no artwork, raw reports, private context, credentials in the prompt or authority to generate statistics. The caller reserves a daily budget and records known usage and costs alongside the chosen ID or fallback.

## Historical replay

`sources.load_local(export_dir, official_dir)` reads the same `data/` and `sdp/` paths plus optional `news.json`. Point `official_dir` at a retained daily capture containing `manifest.json`, `SHA256SUMS`, `bootstrap-static.json.gz` and `fixtures.json.gz`. The adapter verifies the original compressed file hashes. Without that argument it looks under `official/` or accepts a complete public `live-fpl/` capture tree in the export. The result always carries `offline=true`.

The bundled GW17 demonstration uses a 25 December 2026 export and the retained 22 December 13:29:53 UTC official capture. Its simulated clock and longer official age limits apply solely to the offline replay. These facts are a historical illustration, unsuitable for a current injury update. The live worker rereads public authorities and rejects offline inputs.
