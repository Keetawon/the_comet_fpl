# Facebook match previews for THE COMET FPL

**Proposed design · 27 December 2026 · One Facebook Page managed by the owner**

Keep the code here. Add **`social/` as an independently deployed Python application**
beside `dashboard/` and `src/fpl/`. Its only football inputs are read-only published
files. Give it its own credentials, scheduler, private database and deployment.
The model, public export, manual Facebook sharing and operating jobs stay unchanged.

The unit of work is **one Page post per selected fixture**. Generate an AI
pixel-art scene, overlay verified statistics locally, then deliver a PNG,
caption and accessible description before kickoff. Compare engagement for
posts of similar age and record which art and copy each one used.
For each match the owner can look up which numbers appeared, why the post
went out or got skipped, and how it performed.

## Repository options

| Option | Benefit | Cost and decision |
|---|---|---|
| New jobs inside `src/fpl/` | Direct reuse of Python readers and CLI setup | Ties graphics and Meta releases to the forecasting environment. Keep the existing jobs focused on football. |
| **Sibling `social/` app here** | Review export changes and consumer tests together. Deploy and roll back independently. | Maintain a small typed JSON reader and compatibility tests. Best fit for one product and owner. |
| Separate repository | Independent access controls and release ownership | Requires coordinating contract versions and test data across repos. Choose this when external editors need source access without the football repo, or several products share the publisher. |

```mermaid
flowchart LR
    A[Sanitized dashboard generation] --> B[Match facts]
    B -->|Colours and scene brief| J[AI pixel art]
    J --> K[Approved scene library]
    K --> C[Local PNG compositor]
    B -->|Verified stats| C
    B --> L[Caption and alt text]
    C --> D[Review and queue]
    L --> D
    D --> E[Send checks]
    F[Official fixture capture] -->|Can veto| E
    E --> G[Facebook Page]
    G -->|Post ID and aggregate metrics| H[Private social SQLite]
    D --> H
    E --> H
    H --> I[Weekly editorial report]
```

The app can later move as a directory. Any new football statistic must first
become a documented, tested public field in the football project. Engagement
can inform topics, timing and templates only.

## Proposed code layout

```text
social/
  pyproject.toml, uv.lock             independent Python 3.12 environment
  config/
    editorial.yaml                    locale, cadence, age limits, approval mode
    art.yaml                          model, prompt version, palette and budget
    metrics.yaml                      versioned Graph field aliases and units
  assets/                             approved fallback art, fonts and licences
  src/comet_social/
    contracts.py                      MatchFactsV1, DraftV1, PostReceipt, MetricSample
    sources/
      dashboard.py                    pin and verify the public release
      official.py                     read-only kickoff and status check
    artwork/
      brief.py                        typed SceneBriefV1 and prompt template
      provider.py                     one image API adapter and request limits
      library.py                      cache, validation and review status
    previews/
      facts.py                        pair sides and select allowed facts
      copy.py                         shared display values, captions and alt text
      render.py                       deterministic image composition
    delivery/
      policy.py                       eligibility, spacing, review and expiry
      outbox.py                       reserve, send once, record or reconcile
    facebook/
      client.py                       version, auth, HTTP limits and error handling
      photos.py                       upload and verify the Page post
      insights.py                     fetch aggregate metrics, handle pagination
    storage/                          SQLite migrations, transactions and artifacts
    analytics/                        normalize samples, compare cohorts, report
    cli.py                            plan, generate-art, review-art, render, approve,
                                      send-due, reconcile, claim-manual, collect,
                                      report, status and pause
  tests/                              offline export samples, fake Graph, golden PNGs
```

Keep `cli.py` thin. The renderer receives only typed display fields and local
assets. Only the Facebook adapter handles Page credentials. Use Pydantic and
HTTPX for the same validation and transport conventions as the main project.
Use standard-library SQLite for the queue and history on one persistent host.
Keep the rendering dependency in the social lockfile. Run independent offline
CI on social changes and on changes to the supplying public contracts. No
imports from the dashboard, model package or private databases at runtime.

## From football files to a trustworthy preview

1. **Pin one release.** Read `https://data.thecometfpl.com/current.json` once
   per planning pass. Validate the schema, inventory digest and exact
   `generations/<generation_sha256>/` base. Use the existing
   [R2 contract](../../../src/fpl/publish/r2_dashboard.py) and
   [verified reader](../../../src/fpl/publish/provisional_republish.py) as
   compatibility references. Bound downloads and decompression, disable
   redirects and validate decoded sizes and SHA-256 before parsing. Fetch only
   the four files below. Reject partial or mixed releases.
2. **Select one run.** Cross-check `data/manifest.json` content identity with
   `sdp/publication_status.json` and the run with `data/summary.json`'s
   `latest_run`. Require matching season, run ID, cutoff and coverage, explicit
   `component_modes.forecast_role == "primary"`, the mode checks below
   and no rollover warning. Hold conflicts, missing roles, synthetic runs and
   future timestamps. A new release may only refresh form. A newer upload time
   cannot freshen an old forecast. Keep the reported development status.
3. **Match by identity.** In `data/fixture_matrix.json`, pair exactly two
   `teams[].fixtures[]` from that run with the same cutoff. Match two
   reciprocal sides in `schedule.teams[].fixtures[]` by season, fixture ID,
   GW, home/away permanent team codes and exact UTC kickoff. Preserve separate
   double-gameweek legs. Omit blanks. Reject duplicates, a moved fixture or
   an unknown kickoff. Never infer “upcoming” from a GW label.
4. **Project only allowed facts.** Keep full source precision in
   `MatchFactsV1`. Attach a field path, file hash and source time to each fact.
   Record release, manifest, run ID, season, fixture, GW, kickoff, club codes,
   forecast cutoff, schedule export time and publication time separately.
   Use exactly the same formatted values for the card, caption and alt text.

**Automatic run selection.** The [forecast writer](../../../src/fpl/jobs/prospective_points_v1.py)
can mark multiple mode combinations primary. Version the following posting
allowlist in `editorial.yaml` for the current season, based on the inspected
25 December export. Require all entries in `latest_run.component_modes`.

| Key | Accepted value for this pilot |
|---|---|
| `football_environment.primary` | `sdp_v2` |
| `attacking_mode`, `assists_mode`, `appearance_mode` | `v3`, `coupled`, `rostered_decay` respectively |
| `appearance.prior_rule` | `min5_apps_v1` |
| `player_components.model` | `comet_v3_full_engine` |
| `football_environment.team_engine` | `comet_v3_football_engine_with_incumbent_fallback` |

Require `publication_status.latest_forecast.run_id` to match the summary and
`publication_status.data_manifest_sha256` to match `manifest.content_sha256`.
Hold a diagnostic, shadow, unrecognized configuration or disagreement for
review. Never substitute a previous run or use hash ordering to break a tie.
This policy governs new posts only. It leaves historical vintage labels,
the football selector and its operational fallback rules intact.

| Card field | Published source and rule |
|---|---|
| Forecast goals | Each side's `lambda_for`, a finite nonnegative mean. Label it separately from observed xG. |
| Team clean sheet | `probability_clean_sheet` in [0, 1], displayed as a percentage. No win odds or exact scores inferred. |
| Recent form | Same-season `form.source == "published_team_actuals"`, `windows.last_5` goals for/against, actual `matches_played`, fixture IDs and provisional count. Exclude legacy form, duplicates and the target fixture. |
| Optional later fields | Show measured xG/xGC denominators separately. Player xP must come from the exact published fixture leg and stable player code. Keep weekly totals out of individual legs. |

Require both forecast means for this template. Omit an unavailable optional
comparison for both clubs, record why, and keep measured zero. Carry selector
and fallback disclosures when applicable. Form can be newer than the forecast.
Label it with its own publication date. Never pass through whole records,
manager information, optimizer output, private captures or unreviewed news.

Use the same synthetic acceptance cases as [match pairing](../../../dashboard/src/lib/matchPreview.test.ts),
[schedule matching](../../../dashboard/src/lib/summaryBriefing.ts) and
[current form](../../../src/fpl/publish/team_form.py). Keep the existing
[manual sharing workflow](../../gw-analysis-social-draft-2026-09-19.md) available.

## AI artwork and a separate statistics overlay

**Make the scene once, then update the numbers locally.** A fixture can have
several forecast revisions. Keep artwork reuse independent of delivery and
forecast identity.

1. **Brief.** Map permanent club codes to reviewed home and away palettes.
   The image adapter receives only a versioned visual brief with colours,
   composition, style and crop. No football numbers, news, player data, private
   selectors or Facebook credentials. Keep this server-side API independent
   of the dashboard's language renderer. A sample brief follows.

   > Retro pixel art, floodlit football ground at dusk, high view from behind
   > the goal. A red-shirted side on the left and a sky-blue side on the
   > right. Keep the players in the central band, with a dark uncluttered sky
   > above and grass below. No lettering, numbers, scoreboard, badges,
   > sponsorship, identifiable people or watermark.

2. **Generate ahead of time.** Queue art only for selected slots in the next
   24 hours after applying the Page cap. Cache by season, fixture, home and away codes,
   visual brief hash, model version, dimensions and variant. Changes to the
   cutoff, stats, locale or post time alone reuse the scene. Reserve a unique
   attempt and its estimated maximum cost in SQLite before calling the image
   API. Permit one attempt per key unless an operator requests a new variant.
   Disable paid generation until a provider, model, credentials and daily
   budget are configured. Timeouts with unknown billing require reconciliation.
3. **Check and retain.** Limit decoded pixels and bytes. Validate format,
   layout and palette, reject visible text, logos and unsuitable content,
   then strip metadata. Save the reviewed scene bytes by SHA-256 alongside
   prompt version, generation settings, provider request ID, actual cost if
   known and review decision. Re-render from stored pixels. A seed alone
   cannot guarantee a replay. Use a provider-specific secret only in this job.
4. **Automate safely.** Start with human approval of new scenes in a batch
   contact sheet. Unattended delivery may reuse approved scenes. On failure,
   budget exhaustion or pending review, use a pre-approved neutral pixel
   stadium, record the fallback and label it separately in analytics. Without
   suitable art, hold. Keep model and provider selection replaceable.

### Local compositor and caption

Use a 1080 × 1350 portrait PNG. Fit the scene into a 216 × 270 pixel grid
with the action in the central band, then scale it by five. Draw the names,
labels and numbers on opaque panels at final resolution. Keep rights-cleared
fonts, licences and fallback assets under `assets/`. Avoid remote downloads
at render time.

Use Pillow, integer nearest-neighbour scaling for the art and measured text boxes
for the labels. Pin the renderer, font files, palette and template version.
Support Thai and English as separate locales, one chosen per post. Require
[proper text shaping](https://pillow.readthedocs.io/en/stable/reference/ImageFont.html)
for Thai. Check for missing glyphs, clipping and contrast on a phone-size preview.
If an image fails checks, hold the post. No image model writes numbers or text.

Use deterministic caption templates keyed by the available comparisons.
For example, lead with recent goals conceded when both clubs have equivalent
coverage, then explain the forecast clean-sheet percentages. If the sample
sizes differ, state each count. If form is missing, use a forecast-only caption.

**Example of the content layout** from the sanitized local 25 December export,
fixture 168. This is a recorded example and carries no live posting clearance.

```text
THE COMET FPL                 2026–27 · GW17
Man Utd               v        Nott'm Forest
        27 Dec 2026 · 23:30 Bangkok

       [AI pixel scene of the fixture]

                 FORECAST
    1.81         Mean goals           1.60
   22.2%         Clean sheet         18.3%

              LAST 5 MATCHES
       7         Goals scored            8
      12         Goals conceded          6

Development forecast · 25 Dec 07:08 UTC
Form exported 25 Dec · 0 provisional
```

> Man Utd conceded 12 goals in their last five league matches. Forest
> conceded six. For this fixture, the model gives United a 22.2% chance
> of keeping a clean sheet and Forest 18.3%. The forecast goals are averages
> across possible outcomes. Which defence would you back?

Append the season, fixture, kickoff with zone, forecast cutoff and separate
form date to the caption. The alt text describes the teams and actual figures.
For this example the sanitized manifest starts `b25d8a47` and the selected
run starts `d8fc6f16`. Two runs shared the forecast cutoff. All 50 fixtures
in that run had reciprocal sides, matching schedule records and both metrics.
This checks input availability only.

Write `facts.json`, `card.png`, `caption.txt`, `alt.txt` and a hash manifest
that also pins the scene, template, font, renderer and editorial policy
to a temporary directory. Validate, then rename on the same volume into an
immutable revision directory. Commit its reference in SQLite last. Orphaned
files cannot trigger delivery. Keep the exact approved bytes for replay.

## How automation works

**Proposed pilot settings** are configurable editorial choices. Plan the next
24 hours every 15 minutes. For the pilot, the owner picks fixtures and approves
each bundle. In automatic mode, select all eligible fixtures subject to a
Page cap and spacing. Start with a target of three hours before kickoff,
a ten-minute worker interval, a hard stop 30 minutes before kickoff, a 30-minute
minimum gap and four posts per Bangkok calendar day. Break simultaneous
kickoffs by fixture ID. Queue later eligible slots inside the window, record
skipped fixtures and never backfill a missed window. Store timestamps in UTC.

1. **Review.** Approval binds the Page, fixture, revision, send window and
   policy version. Edits create new revisions with a reason and require fresh
   human review. An explicitly enabled automatic policy may approve only a
   pinned template with approved art and unedited deterministic copy.
   Default to dry-run. A dry run uses cached or fallback art, never calls
   Meta or the image provider and never consumes a live delivery slot.
2. **Recheck the content.** Read the current pointer again just before sending.
   If it changed, independently rebuild the selected facts from that release.
   If the run, fixture, material facts, displayed dates or output bytes changed, retire
   the pending revision and reapply approval. An unrelated file change can
   pass with a new verification receipt. Reject a missing, future or stale
   forecast. Start with a configurable maximum forecast age of seven days
   and require the target GW to be the run's first GW for automatic mode.
3. **Check the match independently.** The [hourly official job](../../../src/fpl/jobs/refresh_official_fpl.py)
   publishes `live-fpl/current.json`. Its fixture rows carry identity and
   difficulty only. Pin the capture ID and verify the corresponding
   `live-fpl/captures/<capture_id>/fixtures.json.gz` and `bootstrap-static.json.gz`
   against `sources` after bounded decompression. Use the bootstrap only for
   the season and team-ID-to-code mapping. Require matching reciprocal identities,
   GW, exact future kickoff, and explicit false values for `started`,
   `finished`, `finished_provisional` and `provisional_start_time` in the raw
   fixture. Never rely on parser defaults. Reject a capture older than 90 minutes
   or earlier than the schedule it is checking. This check can veto a send.
   It cannot revise the card. Verify public read access and payloads before
   activation. If unavailable, hold until an equivalent validated fixture
   projection is published. An hourly capture still leaves a last-minute
   postponement risk, so provide a persistent Page pause and per-fixture cancel.
4. **Reserve and send.** In one short `BEGIN IMMEDIATE` transaction check
   approval, window, pause, spacing and uniqueness. Claim the exact revision
   and append a dispatch attempt before making a network call. Recheck time and
   pause at dispatch. Never hold the transaction open across HTTP.
5. **Confirm or reconcile.** Record the returned photo ID separately from the
   Page post ID. Verify the post belongs to the intended Page and capture
   its actual publication time. A timeout after dispatch, partial response,
   failed receipt write or abandoned in-flight attempt becomes `uncertain`.
   Block further sends for that fixture. Use read-only reconciliation by
   provider ID or an operator-confirmed match to the Page post. Never blindly
   retry an ambiguous write. Only a confirmed non-delivery can be requeued
   inside the original window. A confirmed post closes the slot even after a
   reschedule, forecast refresh or template change.

**Manual posts share the same slot.** Before pasting a preview into Facebook,
use `claim-manual` to atomically reserve the Page, season, fixture and post
kind, even if planning has yet to run. A pending automatic send is cancelled.
An in-flight, uncertain or already posted slot blocks the manual handoff.
Use `reconcile` to attach the verified Page post ID and time, or leave the
slot suppressed without analytics. For an existing manual post, reserve and
link it before enabling automation. Record it as manual with unknown revision
unless the actual bundle is verified. The dashboard clipboard cannot tell
whether someone pasted a post, so bypassing this step can still cause a duplicate.

## Facebook boundary

Use a version-pinned Graph API adapter. Keep the API version and a single
allowlisted Page ID in deployment configuration. Inject a Page access token
from the worker's secret store at runtime, use an authorization header and
redact request details, response URLs, tokens and paging links. Separate read
and publish permissions where supported. No Facebook credentials in the
dashboard, Git, artifacts, CI tests or browser. The worker needs no R2 write
credentials or Plan Server access.

- **Publish.** The [Page Photos reference](https://developers.facebook.com/docs/graph-api/reference/page/photos/)
  documents `POST /{page-id}/photos`, multipart image upload, `caption`,
  `alt_text_custom` and separate `id` and `post_id` results. Upload the saved
  PNG directly. Target a PNG below 1 MB for quality. Check the Page token,
  `CREATE_CONTENT` task and `pages_show_list`, `pages_read_engagement` and
  `pages_manage_posts` access on the actual app and Page.
- **Measure.** Check `ANALYZE`, `read_insights` and Page read access using
  [Meta's Insights setup](https://developers.facebook.com/docs/insights/get-started).
  Query [post insights](https://developers.facebook.com/docs/graph-api/reference/post/insights/)
  with the verified post ID. Test eligibility independently of posting.
  [Meta's metric catalogue](https://developers.facebook.com/docs/graph-api/reference/insights/)
  flags deprecations, daily update delays and a 100-like threshold for
  Page Insights. Validate the metrics available to this Page before relying
  on them. Keep reporting gaps visible if access is limited.
- **Operate.** Allow only configured HTTPS origins. Bound timeouts, body
  sizes and pages. Retry safe reads with capped backoff and jitter, respect
  throttling and stop on invalid permissions. Reconstruct requests from
  validated cursors. Pause writes on auth failure and alert the operator.
  Collection failures leave confirmed post receipts intact.

## Private database and engagement

Keep `social.sqlite3`, draft bundles and reports outside Git and public assets,
for example under `D:/Personal/fpl-operations/social/` on the existing host.
Use a separate service identity and restricted directory. Follow the
[private news store](../../../src/fpl/storage/public_news.py) transaction
pattern. The queue can change state. Its events and observations are append-only.

| Table | Key and purpose |
|---|---|
| `art_requests` | Unique request key including variant. Reserve budget, track provider status, attempt, spend and receipt. |
| `scenes` | Content SHA, request key, private asset path, review decision and time. A neutral fallback has an explicit origin. |
| `slots` | Unique `(page_id, season, fixture, post_kind)`. Active revision, state, due and expiry times. Locale, run ID, GW and artwork changes never create another match-preview slot. |
| `revisions` | `(slot_id, revision_sha)`. Immutable facts, generation and file hashes, run, scene SHA, art style, template, locale, asset hashes and bundle path. |
| `events` | Append-only event ID, slot, revision, actor, UTC time, reason, policy version, attempt ID and preflight evidence. Includes approvals, cancellations, skips and ambiguous writes. |
| `posts` | Unique slot and unique `(page_id, post_id)`. Exact revision, photo ID, publication time, optional permalink and sanitized receipt. Treat provider IDs as opaque strings. |
| `captures` | One aggregate response per post, logical poll and request group. Record response digest, API version, capture time, provider period, status and restricted sanitized payload. Replay of the same response is idempotent. |
| `metric_samples` | `(capture_id, provider_field, period, end_time_key, breakdown_key)`. Canonical non-null keys for absent dimensions, nullable value, unit, mapping version and availability reason. Preserve unmapped aggregate fields. |

**Collect** only aggregate data for linked Page posts. Poll around 24 hours,
72 hours and seven days after actual publication. Record the real capture time
and any provider window separately. Fetch each response once per logical poll,
validate and commit the capture and samples together. Deduplicate retries,
retain subsequent corrections and preserve failure receipts. Never ingest
comment text, user profiles, reaction identities or credentials. Set retention
and deletion rules for provider data and backups before access is enabled.

Treat `post_media_view`, `post_total_media_view_unique` and
`post_reactions_by_type_total` as candidate provider fields. Track post-level
reaction, comment and share totals only if the API supplies verified aggregate
counts. Keep aliases in `metrics.yaml` with `verified_semantics: false` until
a real response reconciles with the matching definition and period in Meta
Business Suite. Distinguish missing, denied, delayed and deprecated metrics from
measured zero. Never add a total to its breakdown or substitute views for viewers.

**Report** a private weekly Markdown summary and CSV. Compare by template,
art style, locale or posting-time band. Show generation spend, fallback count,
posted count, eligible sample count, missing
coverage, median interactions per post and median interactions per 1,000 unique
viewers. Use one snapshot per post at a common age, initially the first successful
poll between 72 and 78 hours. Report late samples separately. A snapshot is what
Meta reported when polled. It may lag actual engagement.

```text
interactions = reactions + comments + shares
interactions per 1,000 unique viewers = 1,000 × interactions / unique viewers
```

Require all three compatible totals from the same observation window. Require a
positive verified unique-viewer denominator for the rate. Otherwise show the
available components and mark the derived metric unavailable. Never sum lifetime
snapshots. Separate boosted, organic and unknown distribution where evidenced.
For example, 18 reactions, 5 comments, 2 shares and 2,000 unique viewers yield
12.5 interactions per 1,000 viewers. These are illustrative counts. Include
team mix and sample sizes before drawing editorial conclusions. Do not infer
causation or change football forecasts.

## Rollout and acceptance

| Stage | What the owner gets | Evidence before advancing |
|---|---|---|
| 1. Offline preview | One GW of local PNGs, captions, alt text and evidence with a saved scene. No token needed. | Repeated builds agree on a pinned renderer. Test long names, Thai marks, missing vs zero, double fixtures, moved games, paired runs, privacy and corrupt inputs. |
| 2. AI scenes | Batch-generate and review a contact sheet under a fixed budget. | Fake the image API first. Verify a forecast update reuses the scene, concurrent requests spend once and failures select only approved art. |
| 3. Reviewed delivery | Choose fixtures, approve exact revisions and queue them. Send only with explicit live enablement. | Fake Graph tests cover concurrent workers, stale captures, edits, crashes, rate limits and ambiguous POSTs. Then verify one authorized Page post, its IDs and on-phone appearance. |
| 4. Measurement | Collect the reviewed post and produce a weekly report. | Reconcile one real response and test replay, missing metrics, time windows, corrections and snapshot deduplication. |
| 5. Unattended operation | Enable one approved template and policy on the managed Page. | Exercise pause, late startup, schedule change, permission loss, backup restore and duplicate prevention. Keep manual review available. |

Run the pilot under a separate scheduled task. Live unattended operation needs
an always-on host with persistent storage. A sleeping PC misses windows.
Use one worker, SQLite backups and immutable bundle copies. After restoring a
backup, pause sends until the Page and outbox reconcile. Move to managed
PostgreSQL and private object storage if multiple hosts must write concurrently.
No dependency on a dashboard deployment, forecast refresh or ephemeral CI disk.

Expose the last successful run, skipped and expired slots by reason, uncertain
sends, failed polls and oldest queued item through `status`. Roll back by
pausing writes and returning to manual sharing. Never delete published posts
or rewrite prior receipts during rollback.

**Verification boundary.** This document proposes the app. The local export
check and repository tests cover existing inputs. The Page's permissions,
metric availability, replay-file availability over public HTTPS, artwork,
scheduling and actual delivery still require validation during implementation.
No credentials, posting, deployment or schedule changes are part of this design.
