# THE COMET MATCHDAY

An independent [Python application](../../social/) in the existing repository turns published Premier League data into reviewable Thai pre-match posts for a single managed Facebook Page. **Publishing is disabled.** Nothing here installs a schedule, changes the live website or grants a Page permission.

[Thai operator guide](admin-th.md) · [Sources and calculations](data.md) · [Artwork and prompts](visuals.md) · [Album formats and research](album-formats.md) · [Private deployment and costs](deployment.md) · [Meta setup and recovery](meta.md) · [Verification](verification.md)

**Matchday poster** (`poster`) is the default layout for new jobs. Two players face off against full-bleed pixel artwork in their clubs' colours. At the bottom, each side shows its recent league results from oldest to newest, then average xG and xGC across those matches. The window covers up to five matches in the current season. Choose **Full analysis** (`single`) in Studio for published projections and FPL details.

## Review the upcoming gameweek

The prepared GW18 pack is in `exports/Comet-GW18-Review/index.html`. Open the ZIP after extraction. The gallery contains ten matches across four proposed posts, Thai copy, the Bangkok calendar and a source report. Every image says **ฉบับร่าง**. Nothing enters Studio, its approval ledger or Facebook.

After the local setup below, run this from `social/` to check the published primary gameweek over the next seven days. It uses the public dashboard and FPL reporting feed, with normal freshness limits. Choose a new output directory on each run.

```powershell
.\.venv\Scripts\python.exe -m tools.upcoming --output ../exports/next-gameweek
```

If public availability or fixtures are stale, open `report.json` to see the affected fixture IDs. A held group has no caption or images. For an isolated rehearsal with an independent FPL read, run both commands below **from the repository root** with both virtual environments installed.

```powershell
.\.venv\Scripts\python.exe social/tools/capture_official.py --output .tmp/review-inputs
Set-Location social
.\.venv\Scripts\python.exe -m tools.upcoming --capture ../.tmp/review-inputs --output ../exports/next-gameweek-check
```

The [capture helper](../../social/tools/capture_official.py) uses the existing FPL client and reporting validator. The [review tool](../../social/tools/upcoming.py) verifies the two raw digests, season and receipt, then checks eligibility again at the current time. It refuses a capture older than the public one. Neither command updates the public feed. The local copy is strictly for review and cannot fix a stale worker. The report preserves both source clocks and the original public holds.

The calendar shows the requested target and the earliest time that respects the daily limit, editorial windows, spacing and kickoff cutoff for this batch alone. Actual worker ticks, earlier posts and decisions can delay or prevent a send. The seven-day planning window has no effect on the worker's 24-hour policy.

**Optional cloud run.** Once the [manual workflow](../../.github/workflows/matchday-preview.yml) is available on the default branch, select **Actions → Matchday preview pack → Run workflow**. The unchecked default reads public releases only. Select **Read a separate official FPL capture** to rehearse with a new pair of FPL reads. Download the three-day review artifact and open `index.html`. The workflow has no schedule, production environment or Page secrets. It uploads only the review folder. People who can read the workflow artifact can see the sample artwork. Run it only where that audience is appropriate.

## Review it locally

The app has its own lockfile. Use CPython 3.12 and uv. Linux requires `libfribidi0`. On x64 Windows, the helper below installs the digest-pinned MSYS2 FriBidi runtime and licence in this app's virtual environment. Rendering checks shaping support and refuses unsupported characters.

```powershell
Set-Location social
uv sync --frozen --python 3.12
# Windows x64 only
uv run --no-project --with zstandard python tools/windows_shaping.py

uv run --frozen python -m pytest
uv run --frozen ruff check .
uv run --frozen ruff format --check .
uv run --frozen python -m comet_social demo --output ../exports/my-matchday-preview
uv run --frozen python -m tools.review_duels --output ../exports/my-portrait-review
```

Use a new output directory each time. Open `index.html` directly. The prepared local gallery is at `exports/Comet-Matchday-Form/index.html` from the repository root. The command above creates its own copy in `exports/my-matchday-preview/`.

For a likeness and kit check, open `exports/Comet-Matchday-Form-Portraits/review.png`. The second command recreates this contact sheet, the 20 transparent PNGs and their sample-only manifest under `exports/my-portrait-review/`. See [private import and verification](visuals.md#private-asset-workflow) before using any artwork for real fixtures.

The [portable fixture set](../../social/examples/gw17.json.gz) replays all ten 2026–27 GW17 fixtures at 25 December 10:00 UTC, with a retained official capture from 22 December. It uses a longer discovery window and age allowance, and prepares final versions early for inspection. The demo preselects the first eligible player with matching portrait art on each side. The [32 cutouts for 20 players](../../social/assets/duels.json) are historical demo samples only. The replay grants no asset or live post approvals. The separate approval and delivery simulation uses only a local mock.

| Output | What to inspect |
|---|---|
| `168/168.png`, `169/169.png`, `166/166.png` | 1080 × 1350 posters for Manchester United–Forest, Newcastle–Manchester City and Hull–Liverpool. Compare the club colours, head-to-head poses and [form and averages](data.md#poster-averages) overlaid on the artwork. |
| `album/` | Five 1080 × 1080 PNGs for 26 December at 22:00 Bangkok time. The schedule cover precedes fixtures 164, 165, 167 and 170, with one caption and one publication slot. |
| `album-study.png` | A 2+3 layout study for the gallery. It stays outside the publishing path. Facebook chooses how to display the individual photos. |
| `badge-fallback.png` | Compare Everton–Sunderland without player art with `album/164.png`. Neither the schedule nor the measured numbers change. |
| `168/story.png`, `168/stats.png`, `168/players.png` | Vertical, comparison and spotlight variants. |
| `caption.txt` and `evidence.json` per post | Thai copy, source digests, selected insight records, version and image hashes. |
| `calendar.csv`, `mock-results.json` | Local publishing times, exact approvals, simulated success, lost response with readback, throttling followed by recovery and simulated engagement. |

To try the protected editor, inject a random `CONTENT_ADMIN_TOKEN` of at least 32 ASCII characters into the process environment via a password manager. No Facebook or AI credentials are needed.

```sh
uv run --frozen python -m comet_social serve --demo
```

Open [Content Studio on loopback](http://127.0.0.1:8787/admin/content-studio). Demo uses a [separate directory](../../social/comet_social/__main__.py) under `CONTENT_STATE`, a frozen clock, a separate identity namespace and no worker. Existing drafts retain their rendered images. Use **Regenerate** on a draft to apply the current template after reviewing any manual edits. The **Queue** offers an image viewer, download, caption copy, theme, layout, players, insight and caption style. The **Calendar** shows each Bangkok publication slot and kickoff. **History** shows post links, revisions, attempts, errors, events and engagement. **Assets** lists missing or conflicting portraits, provides pose prompts and manages new versions.

1. Select Newcastle–Manchester City. In **Featured players**, change a player or restore **Automatic**. Regenerate and review the new PNG and copy. Changing the layout to **Full analysis** restores the longer format.
2. In **Matchday poster**, remove the closing question or optional highlight. Save and approve. The fixture order, dates, statistics, sample labels, provisional notes and footer must stay intact. A new number or invented claim fails validation.
3. Change the time or regenerate again. The old approval remains in the audit history and the new version returns to review. Inspect the album using its paging buttons. Approval in demo has no effect on Facebook.
4. For a repeatable Chrome check with a temporary token and database, run `uv run --no-project --with playwright python tools/qa_studio.py ../exports/studio-check` after installation. This needs a local Chrome installation and exercises the private loopback app only.

## Architecture and repository audit

The earlier [proposal](../superpowers/specs/2026-12-27-facebook-match-preview-design.md) explains the repository choice. This guide describes what shipped in the working tree. The application reuses the project's public data boundary, immutable observation model and verified scoring configuration. Separate packaging lets us patch Meta, rendering and authentication without touching the forecast environment. A new repository would be useful if a different team needed separate source access or release ownership.

```mermaid
flowchart LR
    subgraph Football[Existing football project]
        D[Local DuckDB and versioned inputs] --> P[Prospective forecast and evidence]
        P --> X[Sanitized dashboard generation]
        A[Official reporting and provisional jobs] --> X
        A --> F[Official FPL capture]
        N[News publisher]
    end
    subgraph Public[Read-only public R2]
        X --> R[Current pointer and immutable generation]
        F --> L[Hourly reporting pointer]
        N --> U[Optional news]
    end
    subgraph Private[One private Studio host]
        W[Ten-minute worker] --> V[Verify inputs and select fixtures]
        V --> I[Observed insights and published projections]
        I --> C[Thai copy and validated local PNGs]
        B[Reviewed art library] --> C
        C --> S[(SQLite revisions and outbox)]
        H[Authenticated Studio] <--> S
        S --> G[Fresh read and dispatch guards]
        G --> M[Page API adapter]
        M --> S
    end
    R & L & U --> V
    M <-->|Posts and aggregate measurements| FB[Managed Facebook Page]
```

| Existing capability | Reuse decision |
|---|---|
| `src/fpl/ingest/`, `src/fpl/storage/`, `snapshot.yml`, `pl-sdp-capture.yml` | Keep HTTP ingestion, versioned DuckDB storage and raw evidence in the football system. The social service has no write path into them. |
| [Pre-deadline forecasts](../../src/fpl/jobs/pre_deadline_forecast.py), [SDP operations](../sdp-primary-operations.md) | Consume already published primary, fixture-specific estimates and the provider/fallback label. Keep the incumbent comparison, frozen defaults, forecast-vs-actual ledger and research records isolated. |
| [R2 release](../../src/fpl/jobs/publish_r2_dashboard.py), [official feed](../../.github/workflows/official-fpl-refresh.yml), [provisional updates](../../.github/workflows/provisional-republish.yml) | Read public HTTPS objects with generation, schema and capture checks. Use the existing synchronization path without duplicating FPL requests. Matchday cannot publish a new forecast or advance a stale feed. |
| [News](../../src/fpl/jobs/publish_public_news.py), workload, injuries and FDR | Read optional dated metadata and official flags. Only validated current FPL indicators enter copy. Unsupported lineups, press claims and player recovery estimates stay out. See [data contracts](data.md). |
| [Dashboard](../../dashboard/README.md), [briefing share](../../dashboard/src/components/ShareBriefing.tsx), [Worker](../../dashboard/worker/wrangler.jsonc) | Capture and share remain user-triggered. The hosted build and read-only public import Worker have no suitable privileged editorial session. The new private origin owns its auth, files, database and credentials. |
| [Existing CI](../../.github/workflows/ci.yml) and delivery | Add an [offline check](../../.github/workflows/content-studio.yml) scoped to relevant PRs and manual runs. It never starts the live worker. No existing workflow or public release contract changes. |

**Cloud readiness.** A workstation is unnecessary for planning, rendering, approval, publication and measurements while the existing public authorities are current. This was checked by reading a real published generation and official capture independently of the local DB. The public capture was stale on the observed run. See the [read check and remaining upstream work](data.md#live-read-check-on-27-december-2026). Future forecast vintages still need the established operational input store, forecast job and sanitized release. If that process currently runs only on the owner's PC, move those existing operations to a trusted host or publish each approved vintage before relying on unattended coverage. The worker cannot silently work through a missed rollover.

### Implementation order and dependencies

1. Verify each source before selecting the fixture. [sources.py](../../social/comet_social/sources.py) owns bounded HTTPX reads. [facts.py](../../social/comet_social/facts.py) checks identities, source clocks, publication role, coverage and null handling.
2. Rank evidence in [insights.py](../../social/comet_social/insights.py) and produce exact display values. [assets.py](../../social/comet_social/assets.py) handles season-aware licensing and identity. [render.py](../../social/comet_social/render.py) uses Pillow, Kanit and local art. [captions.py](../../social/comet_social/captions.py) supplies five Thai styles. Optional OpenAI selection is constrained to fact IDs. No paid provider is required.
3. [config.py](../../social/comet_social/config.py) validates YAML and runtime settings with Pydantic. [series.py](../../social/comet_social/series.py), [engine.py](../../social/comet_social/engine.py) and [worker.py](../../social/comet_social/worker.py) handle grouping, rendering, revisions and the schedule. UTC and IANA zones use `zoneinfo` and `tzdata`.
4. [Studio](../../social/comet_social/studio.py) uses Starlette and Uvicorn with static same-origin [HTML, CSS and JavaScript](../../social/studio/). No frontend build or public admin route is required. Use one server process behind an SSH tunnel. A new login replaces the previous session. Cookies are HTTP-only, strict same-site and secure on HTTPS. The server checks host, origin, content type and a custom write header. No browser receives the Page token.
5. [delivery.py](../../social/comet_social/delivery.py), [facebook.py](../../social/comet_social/facebook.py) and [metrics.py](../../social/comet_social/metrics.py) isolate external writes, reconciliation and aggregate readback. [Offline tests](../../social/tests/) use local evidence, simulated dates, isolated SQLite files, a mock publisher and fake HTTP responses.
6. Deploy the [opt-in Compose service](../../social/compose.yaml) on one always-on private host. One volume keeps transactional state, hash-addressed PNGs and verified assets together. This avoids an extra queue, database service, public image bucket or R2 write credentials. The persistent worker can check sign-off just before sending, even when a scheduled CI job would be late.

### Scheduling and recovery

The [per-series policy](../../social/editorial.yaml) defines all offsets in minutes, a Bangkok clock for daily limits and preferred windows, and age gates for each source. Store UTC instants throughout. Grouping sorts by UTC kickoff then fixture ID within a season and GW. Exact ties form one album by default. A positive `group_minutes` groups within a window anchored on its earliest kickoff, without chaining. The default cap is six fixtures per album plus cover. Priority orders work. Standalone and exclusion lists override grouping. Keep these lists current each season.

| Checkpoint | Behaviour |
|---|---|
| T−24 h | Discover jobs, bind club and player identities and make asset coverage visible. Unknown kickoffs stay ineligible. |
| T−6 h | Read current evidence and build an initial draft. |
| T−3 h | Refresh news and eligibility. Create the final review version. |
| T−2 h | Re-read public inputs, regroup and check guards before sending. One post per hour and five per Bangkok day by default. Missed scans catch up until T−15 minutes. |
| T−60 min | Record that a reliable confirmed-lineup source is unavailable. No follow-up is fabricated. |
| T+120 min onward | Only explicit finality records a checkpoint for a future recap. There is no recap publication. |

```mermaid
stateDiagram-v2
    [*] --> planned
    planned --> draft
    draft --> review
    review --> approved: exact version before due
    approved --> review: change or reschedule
    review --> publishing: eligible unattended version
    approved --> publishing: due and rechecked
    review --> rejected: exclude fixtures
    review --> blocked: validation failed
    blocked --> review: fresh evidence
    approved --> superseded: kickoff removed or regrouped
    approved --> expired: missed cutoff
    publishing --> published: confirmed Page post ID
    publishing --> uncertain: lost result or abandoned claim
    uncertain --> published: matching Page post verified
    publishing --> retry: definite transient rejection
    retry --> publishing: backoff and eligibility
    publishing --> failed: definite failure
    failed --> blocked: operator reopens for a new scan
```

- `DRY_RUN` prepares data and review artifacts only. `REVIEW_REQUIRED` requires a version- and time-bound approval. `FULL_AUTO` applies to untouched eligible versions only. Manual intervention keeps review mandatory. A late approval needs a new future slot before the cutoff. A new heartbeat with identical facts preserves approval and records fresh send evidence. A changed fixture, player, fact, policy, registry, image template or caption invalidates the affected approval.
- The scheduler rescans every ten minutes. A postponed or missing fixture supersedes the previous grouping. Expired jobs stay in history. Excluding a fixture records a season-scoped veto. Rejection vetoes every fixture in the group. Check these choices carefully, as there is no undo button.
- A confirmed transient rejection may be retried after 5 then 10 minutes within the valid window. A definite failure requires **Reopen**, another scan and review. A timeout, incomplete write response, abandoned claim or ambiguous media upload leaves the slot reserved. Even a missed success after a process crash cannot create another automatic send.
- For an uncertain post, pause first. Check Business Suite for the exact Page, media order, time, fixtures and caption. Use `python -m comet_social reconcile JOB_ID PAGEID_POSTID` only after a positive match. Readback must validate the Page, publication status and caption hash. If no match is established, leave it held. There is no force-retry command. See [recovery cases](meta.md#recovery).
- Set the operator pause with the Studio button or `python -m comet_social pause`. `resume` clears that pause only. The environment stop is independent. Pausing cannot recall a request already accepted by Meta. Check [health, host alarms and backups](deployment.md#operations). No outbound notification provider is configured.

## State, retention and verification

Run `python -m comet_social migrate` against a dedicated `CONTENT_STATE` directory before one-off operations. Server and CLI startup also apply the idempotent [schema](../../social/comet_social/schema.sql) and [metrics migration](../../social/comet_social/metrics.py). Newer unknown schemas are refused. SQLite runs with WAL, foreign keys and full synchronization. A short `BEGIN IMMEDIATE` claim checks capacity and inserts unique fixture reservations before releasing the database lock for network I/O.

| Records | Durable meaning |
|---|---|
| `jobs`, `versions`, `png`, `reviews` | Current queue, immutable facts, source IDs, insight evidence, policy, content hashes, exact image bytes and time-bound decisions. A group key is derived from sorted platform, Page, series, purpose, season and fixture identities. Regeneration changes only its version. |
| `attempts`, `reservations`, `posts` | Actual preflight inputs, write result, per-fixture locks across group changes, unique Page post IDs, timestamps and receipts. Simulations have separate identities. |
| `excluded`, `checkpoints`, `events`, `settings`, `ai` | Editorial vetoes, follow-up observations, audit trail, pause, heartbeat and AI reservations, estimates and selections. Unknown usage retains its budget reservation. |
| `social_captures`, `social_metrics` | Dated aggregate measurements. Compare only matching ages. Store unavailable values as null. Live normalized rates stay hidden until field semantics are checked against this Page. |

Keep posted identities, reservations, uncertain attempts, approvals and evidence for the life of the Page automation. Retain published PNGs and aggregate observations for at least two seasons where permitted. Suggested review periods are 90 days for superseded unpublished images, 30 days for service logs and 30 daily encrypted backups. No automatic deletion is installed. Before any compaction, test a restore, preserve audit and deduplication keys, check rights and ensure no referenced image is removed. Never run two independent ledgers for the same Page.

```sh
# With the safe defaults in a dedicated state directory
python -m comet_social tick
python -m comet_social status
python -m comet_social export JOB_ID --output /private/new-preview-folder
python -m comet_social metrics
```

`tick` makes public read requests even with publishing disabled. It saves eligible drafts to the private ledger. `status` includes per-fixture hold reasons. Export requires an existing generated version. `metrics` reads the ledger offline. Check the [deployment runbook](deployment.md) and [Meta setup](meta.md) before enabling any external action.

## Adding a future series

Implement the `Series` protocol and register a stable ID in `SERIES`. Define a distinct purpose, source selection, grouping, validated choices, graphic renderer, copy validator and accessible image descriptions. Add its own policy and choose the series with `CONTENT_SERIES`. The only registered series is Matchday. For post-match or non-fixture series, add their own identity grain, finality rules, timing and editor controls before enabling them. Reuse the outbox, receipts, security and monitoring. Never use engagement to modify football forecasts or reinterpret prior research.
