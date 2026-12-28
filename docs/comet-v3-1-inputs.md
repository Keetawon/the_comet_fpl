# Comet V3.1 · Penalty inputs and fixture availability

15 December 2026 · Offline tools for existing forecasts and isolated development inputs

**Later checkpoint on 15 December.** Recovery preserved the original records. The next scheduled refresh completed and its 17 public files were checked against the release hashes at 09:57 UTC. See [the player comparison](comet-v3-1-player-decisions.md) for the 09:17 UTC forecast. The examples and 06:00 UTC incident record below refer to the earlier checkpoint.

**Keep total xG and non-penalty xG separate.** Estimate the player's non-penalty threat from npxG and model opportunities to take penalties separately. Adding them to a rate that already includes penalty xG would count some chances twice. A player who took no penalties has the same observed xG and npxG under this convention. At least 444 of the 466 players who appeared had no kick in the reviewed sample.

Both audits run locally and print JSON. Each requires the primary V3 mode. An explicit player contract must agree with the V3 engine name, version 1 and any recorded engine configuration hash. Absent optional contract fields in older artifacts do not establish independent verification. They read the original artifact and its inputs. Neither fits a model, scores predictions, changes a stored projection, updates the optimizer or contacts a provider. The optional input corrections are available only through the Python adapter. The scheduled forecast and dashboard retain their existing behavior.

**Freshness.** The December 15 refresh at 06:00 UTC failed while acquiring the database lock because of an unresolved write-ahead log. Treat the examples as a dated snapshot.

## What changed in the input check

I used the **December 14, 07:25 UTC** primary forecast for GW16–20 and its retained source. The penalty counts below cover 140 finalized league matches through GW14. Provisional GW15 results are outside those counts.

| Check | Original V3 | V3.1 with both options enabled |
| --- | ---: | ---: |
| Team penalty attempts | 27 | 29 |
| McGinn, GW10 away, fixture 98, estimated npxG | 0.790 | 0.005 |
| N. Jackson, same fixture, estimated npxG | 0.515 | 1.300 |

- **Takers.** The feed confirmed the scorer for 22 of the 25 penalty goals. Three conversions in fixtures 9, 14 and 18 have no supporting event feed. Their scorer estimates keep the original fallback. The one disagreement among witnessed kicks was McGinn. Correcting it subtracts 0.785 from McGinn’s non-penalty total and restores 0.785 to Jackson’s. Team xG stays unchanged.
- **Attempts.** Two of the four official misses were already counted by V3. Attempts off the post in fixtures 2 and 81 complete the count. Each changes one club's attempts and the corresponding opponent's attempts against. Player histories already include the misses. Recounting them there would be wrong.
- **Coverage.** Of 140 matches, 120 had an event feed. In fixture 40, the team score agreed but the feed credited a second regular goal to one player where FPL credited another player. The resolver withheld the fixture. Neither club scored a penalty. The other 119 matches supplied 238 verified sides.
- **Timing.** In this particular database copy the fixture 98 events were observed on November 9. Its club and fixture crosswalk was resolved at 2026-12-14T07:16:33.740523Z. One microsecond earlier the resolver withheld the taker. That is the first usable time in this copy. Other saved copies may carry different contemporaneous mappings.

The team xG convention remains 0.78 per kick and the player convention remains 0.785, floored at zero after subtraction. These constants are inherited assumptions. The [penalty analysis](comet-v3-1-penalties.md) covers volume, attribution uncertainty and the comparison with previous seasons. Fewer attempts in a partial season do not establish a change in refereeing policy.

## Audit penalty inputs in a saved forecast

Run the commands from the repository with the package installed or `PYTHONPATH=src`. Use the exact primary forecast and its original, checkpointed database copy. Leave the live database alone.

```powershell
python -m fpl.jobs.audit_v3_penalties --forecast forecast.jsonl --database forecast-source.duckdb
```

The [audit](../src/fpl/validate/v3_penalty_audit.py) checks the V3 engine and forecast role, the bootstrap timestamp and the database SHA-256 stored in the forecast. It reads the full database file to compute the digest. It rejects a pending write-ahead log and checks the file identity, size and modification time around the read. These are safeguards against ordinary concurrent writes. Supply trusted, immutable inputs. The command uses a read-only DuckDB connection with external access disabled.

A completed report exits with code 0, even if evidence is missing. Bad inputs exit with code 2. Inspect the following sections.

- `summary` gives coverage and totals. Read unresolved counts together with verified counts. A verified side with zero penalty goals contributes zero to the total. A missing measurement remains unknown.
- `fixtures` contains each final fixture in the forecast season with reconciled club and player history. Each side reports player misses, the measured penalty goal count, a verified scorer map where supported, a separate attempt decision and source receipts. A null `corrected_attempts` can mean the existing total agrees or the evidence is insufficient. Check `attempt_reason`.
- `excluded` gives a reason for each excluded fixture. At the December 14 cutoff, nine fixtures were provisional and 231 had yet to kick off. The latter include one GW15 fixture later that day. Only the 140 finalized matches enter the totals.

The retained database SHA-256 was `c907dac62f58988cc196cf861f973ec0c335568e98b3becbc5db7a855097bd08`. For those 280 club sides, the attempt totals all reconciled. The taker check withheld 40 sides for missing events and two for conflicting events. The three unresolved conversions remain part of the team totals.

## Use the corrections in an isolated input experiment

The optional keyword on [build_v3_runtime](../src/fpl/models/v3_production_adapter.py) is `v31_penalty_policy`. It accepts the following values. The runtime builder normally fits both engines, so use the read-only audit above to inspect inputs without fitting.

| Policy | Taker allocation | Team attempts |
| --- | --- | --- |
| `off` (default) | Original estimate | Original count |
| `takers` | Verified allocation where eligible | Original count |
| `posts` | Original estimate | Corroborated post correction where eligible |
| `both` | Same taker check | Same independent post check |

The [resolver](../src/fpl/storage/v3_penalty_evidence.py) operates only on the requested season and cutoff-known history from `load_player_history`. Supply an aware cutoff. Past kickoffs are strictly earlier. Crosswalk, raw captures and staged records must be known by the cutoff. Match statistics and events use the latest eligible successful versions. A malformed new record cannot revive an older success.

For a fixture with live history, every supplied player must have a matching live record and every live player must appear in the supplied history. A conflicting latest kickoff or missing minutes also blocks both corrections. The resolver still accepts complete, wholly archived history supplied under its separate caller contract. The offline report requires a finalized fixture and an exact match to its live roster. The optional adapter uses the existing history scope, which can include provisional observations. Keep the two denominators separate.

A witnessed taker requires both club identities, regulation goal and own-goal totals, individual scorers and a measured penalty-goal total. The adapter also checks that the validated takers will reach the player engine. Each verified allocation replaces the whole side's estimate. Shootouts are excluded. Missing or contradictory evidence keeps the old estimate and records a reason.

The team attempt path separately checks that a positive post fills the exact gap between measured FPL misses and reported non-post misses, plus both team records, venue, kickoff and scores. A save and post for an already counted miss cannot produce a second kick. Sparse omitted fields remain distinct from explicit nulls.

With a policy enabled, inspect `runtime.v31_penalty_audit.sides[season, fixture, team_code]`. Each entry retains the source receipts, resolution reasons and whether each decision was applied. An applied taker map can agree with the original, including a verified zero. Count actual differences separately. The default has no audit and requires no extra query. There is no live CLI selector for this policy.

## Read the forecast one fixture at a time

```powershell
python -m fpl.jobs.audit_v3_availability --forecast forecast.jsonl --bootstrap bootstrap-static.json
python -m fpl.jobs.audit_v3_availability --forecast forecast.jsonl --bootstrap bootstrap-static.json --code 575476
```

Use the **original uncompressed bootstrap bytes**. Reformatting JSON changes the digest. The audit checks the bootstrap hash, next gameweek, stable identities, status, chance and original multiplier.

The manifest includes schedule capture IDs but lacks individual schedule capture times. The audit checks the saved legs against both team rows. A separate capture or ledger check is needed to establish their original knowledge time or that a run met its official deadline.

Without the bootstrap, stored values remain visible but next-round applicability and suspension decisions are unverified. Use `--code` for a permanent player code. The output keeps one row per player-week, lists each leg and never splits a weekly xP value across a double. A confirmed blank requires a point mass at zero, both stored means at zero and zero expected bonus. A missing player leg when the club has a fixture is incomplete coverage. Both original values remain visible and the conditional estimate stays null.

| Saved value | Interpretation |
| --- | --- |
| `raw_xp` | Exact stored weekly mean for audit |
| `if_available_xp` | Conditional value when supported. Null for incomplete player-week coverage or when no available trials exist |
| `adjusted_xp` | Original availability-adjusted mean. Do not discount it again |
| `input_role` | Original next round, carried forward, or unverified |
| `notice_date`, `date_relation` | An advisory calendar date and each leg's timing in London |
| `eligibility`, `basis` | Evidence for this specific suspension and fixture, or the reason it is unresolved |
| `requires_new_simulation` | A changed eligibility assumption needs fresh player and teammate simulations to estimate its impact |

### What a manager can see

Of 683 players, 25 had different raw and adjusted values in GW16. A further 172 had no available trials, so both stored values were zero. The other 486 had a multiplier of one.

Among the 511 players with nonzero availability, 2,286 unordered pairs shared a position and listed price. Of the 204 pairs with different availability multipliers, the ordering reversed for **30 in GW16, 29 over three weeks and 29 over five**. This counts strict reversals between the two sums, ignoring ties. The overall top 20 stayed in the same order at all three horizons. These comparisons omit individual budget, club and squad rules. They describe sensitivity to availability, without measuring which ranking is more accurate.

Isidor and Delap were both £5.3m. Isidor led by 0.35 xP if available over five weeks. With the original 75% input carried across the horizon, Delap led by 4.08 adjusted xP. This reversal is sensitive to the assumption that the input persists.

The source had 14 players with a matching dated notice. **Eleven had 34 zero-xP fixtures strictly after a listed date.** The [earlier review](superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md) counted injuries and suspensions only. The additional four fixtures come from a distinct parent-club notice.

| Notice in the original source | Players with a later zero | Later zero-xP legs | Example |
| --- | ---: | ---: | --- |
| Injury estimate | 9 | 27 | Saka had a December 27 estimate |
| Suspension | 1 | 3 | Murillo had a December 27 notice |
| Parent-club restriction | 1 | 4 | Garnacho's listed date coincided with the restricted fixture |

The count excludes fixtures on the notice date. It includes a notice already past on December 14. It measures exposure to the carried flag. It provides no evidence of how many players would return or how many points they would earn. Neither an injury date nor the name of a particular opponent automatically clears a player.

### Read venue comparisons separately

For an attacker at home, compare the club's home creation against the visitor's away concessions. For a defender, compare the club's home concessions against the visitor's away creation. An opponent can have a strong attack and a weak defence.

For each unit and venue, rank clubs by goals per match. More goals scored rank higher for attack. Fewer goals conceded rank higher for defence. Average tied ranks. Classify ranks up to seven as strong, 14 and above as weak and the remainder as normal. Historical labels come from a hash-checked daily FPL capture before each deadline. Each club needs three earlier finalized games at that venue before ranking the league. In this sample GW1–6 remains unclassified. The venue record uses GW1–14 and the tier comparison uses GW7–14.

I reproduced all 320 assigned attack and defence labels and all 240 blank labels from the original captures. At the GW13 and GW14 deadlines, the retained forecast database still marked the previous ten fixtures provisional. The daily captures had already recorded them as final. Reconstructing from that database alone would change one GW13 label and six GW14 labels. These are separate scouting inputs. They cannot establish which earlier results a forecast consumed.

Show the full sample first. One or two games in a comparable tier are a small sample. Zero games means no comparison.

For the 100 team fixtures in GW16–20, the median comparable history was **one game** for either unit. Against the opponent’s defensive tier, the club had no venue match in 34 cases and only one or two in another 57. Against the opponent’s attacking tier, those counts were 15 and 76. Each unit had just nine cases with at least three matches. Keep these splits descriptive. The forecast already reflects opponent and venue, so a second untested difficulty adjustment could double-count that information.

In the GW16 example, Palace allowed 13.88 shots in the box per away game over eight matches. Sunderland produced 6.67 per home game over six matches. Sunderland had no qualifying home match classified against a weak defence at the time. The matchup offers context, with no extra multiplier.

Use the attacking club’s reported shots for both views of a fixture. All 280 team sides reported inside-box attempts. The opponent's `attemptsConcededIbox` was higher by one in 15 cases. Each coincided with an official own goal by that opponent. The other 265 matched exactly. This is an observed relationship in this sample, so keep the provider fields separate.

For outside shots, 276 sides had a measured count that reconciled to total attempts. Three were missing. In fixture 62 Brentford reported ten total shots, ten inside and one outside. The comparison retains the reported inside count and withholds the outside value. The location totals cannot resolve which field is wrong.

Only 40 of 196 complete left, centre and right triplets summed to box attempts. Even excluding matches with a penalty attempt, only 32 of 160 did. V3.1 excludes flank ratings from the modelling plan. Any verified player-level locations belong only in [recent match statistics](comet-v3-1-player-decisions.md#recent-match-statistics).

### Optional suspension evidence

The optional `--evidence` file is an audit envelope tied to the exact forecast file. Use source records that were available at or before the forecast cutoff. Treat attestations as caller-supplied. The command can check consistency but cannot authenticate a disciplinary decision. The following example is fictional.

```json
{
  "schema": "v3.1-suspensions",
  "season": "2026-27",
  "forecast_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "versions": [{
    "code": 11,
    "club_code": 105,
    "ban_id": "sample-ban",
    "source_id": "example-only",
    "known_at": "2026-08-20T17:30:00Z",
    "reason": "red_card",
    "competition": "EPL",
    "competition_verified": true,
    "applicable_ban_verified": true,
    "intervening_schedule_verified": true,
    "withdrawn": false,
    "decisions": [
      {"fixture": 1, "opponent_code": 106, "kickoff": "2026-08-22T14:00:00Z", "decision": "suspended", "remaining_before": 1},
      {"fixture": 2, "opponent_code": 106, "kickoff": "2026-08-25T19:00:00Z", "decision": "eligible", "remaining_before": 0}
    ]
  }]
}
```

Use exact fixture IDs, permanent codes and UTC instants. Supply a full replacement version for the player, including all intervening league fixtures up to the last claimed decision. Separately verify the ban's applicability and any other competition or rescheduling that could affect it. The latest version known by the cutoff is considered. Conflicting identities, ambiguous versions, incomplete proof, withdrawals and changed fixture details prevent clearance. An omitted later leg remains unknown.

An eligible leg means the specified suspension no longer excludes the player. Availability for other reasons, selection, start, substitute minutes and 60-minute probability are separate questions. A cleared leg never turns the original zero into a new points estimate. A future experiment must re-simulate the affected fixtures, including teammate roles and club absences, and produce a separately versioned unconditional distribution before any optimizer use.

## Verification boundary

The December 14 primary artifact SHA-256 is `49292c523d8666789a4180b88e47bb1647d3cbceb1826ac6616f879416b320c8`. Its database, bootstrap and complete player-history digests matched. All 50 fixtures and 100 club sides independently matched the original fixtures payload captured on December 14 at 06:13:10 UTC. The run was recorded at 07:31:30 UTC that day, ahead of the December 19 deadline at 11:00 UTC.

I compared inputs against revision `0a7734c` with both engines replaced by observation collectors. The default preserved all 148,573 player observations and 4,098 team sides. Enabling both options changed only the two player records and four team records above. The two options used separately gave the same changes in their respective inputs. The availability audit preserved all 3,415 weekly means on both bases. Of those, 2,732 applied the original next-round input to a later week.

These are input and compatibility checks. No model was fitted to these observations and no prediction was regenerated. There is no accuracy estimate or deployment decision. The [staged requirements](superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md) describe the future evaluation and the remaining display and monitoring work.
