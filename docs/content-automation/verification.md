# Matchday verification · 28 December 2026

The application was exercised locally on Windows with Python 3.12. Facebook delivery and optional caption adapters used mocks. Eight player sheets and two poster stadiums were generated separately for the visual design. The poster renderer uses local assets and deterministic copy. The public read check used existing public football data, with the publishing mode set to `DRY_RUN`, automation disabled and the emergency stop engaged.

| Check | Result |
|---|---|
| `social` test suite | 238 passed. Cases include the ten-fixture replay, poster selection, chronological W/D/L against observed scores, form without xG, real xG and xGC denominators, provisional and short windows, Bangkok midnight, two to nine fixtures, SHA-256 verification of images, Thai shaping, invalid claims, injuries, transfers, duplicated scans, concurrent dispatch, staged albums, permission loss and outcome reconciliation. |
| Source quality | Social Ruff lint and formatting passed. Strict mypy passed for all 21 modules, the upcoming review exporter and both portrait tools using the root mypy executable, the social Python environment and `--ignore-missing-imports` for external stubs. JavaScript syntax passed. |
| Chrome loopback session | Sign-in, desktop and 390 px mobile queue, calendar, history and asset library, pose prompts for both directions with clipboard unavailable, a validated edit, explicit approval and paging to the second of five album images passed. The gallery contained seven entries. All eleven primary images loaded at 1080 pixels wide. |
| Historical replay | Six feed posters and one square schedule plus four square fixture posters, seven Thai caption files and evidence records, one Story graphic, two analytical layouts, one badge-only fallback and a grid study. The 33-file gallery ZIP and 22-file portrait review ZIP passed a CRC read check. The mock exercised one success, one lost response resolved by ID and caption, and one rate limit followed by a single successful retry. |
| Public reads | On 28 December at 08:40 UTC all ten GW18 fixtures were discovered. Each carried `official_capture_stale` and `availability_stale` despite a current GW18 primary. No delivery was attempted. See [capture timings](data.md#live-read-check-on-28-december-2026). |
| [GW18 dry run](data.md#gw18-rehearsal-on-28-december-2026) | The public holds persisted at 09:54 UTC. With a separate 09:43 UTC FPL capture the review exporter rendered 13 PNGs and four Thai drafts. A separate check matched all 100 club results to official scores, 40 means to the published observations, 20 player identities and availability flags to the capture, and all file hashes to the evidence. The 24-file ZIP passed CRC and byte comparison. All images loaded in Chrome. The gallery fit at 1440 and 390 px. |
| Capture and workflow checks | 61 targeted root tests passed across the capture helper, reporting, API and snapshot loader. The helper tests include digest checks, incomplete input, rollback on a second request or write failure, and overwrite protection. Both new workflows passed YAML parsing, pin and read-permission checks and Bash syntax validation. The preview workflow is manual only. No GitHub workflow was dispatched. |
| Existing integration boundaries | Eleven targeted tests for the official feed, sanitized R2 generation and rejection of tampered republication inputs passed. Root `ruff check src tests` and `mypy src` passed. |
| Deployment | A clean temporary copy containing only the Docker context allowlist passed migration, Studio initialization and a neutral-art render without demo assets. The Compose configuration was parsed. Docker was unavailable on the workstation. The PR workflow includes an actual build and network-disabled migration check, still to be run on Linux. |

## Repository-wide gate

The existing root test suite produced **4,786 passed, 20 failed, 17 setup errors and 5 skipped**. These are outside the isolated social test set.

- Fourteen BI export tests reached the Windows symlink privilege restriction (`WinError 1314`). An isolated repeat using a fresh workspace temp directory outside the sandbox reproduced this OS error.
- Five failures were frozen-file or provenance checks involving `AGENTS.md`, `config/pl_sdp_metrics.yaml` and the workload-minutes pins. One prospective adapter test could not find `stg_live_team_version` in its DuckDB fixture.
- The 17 setup errors shared the existing assertion in `tests/test_development_reference_components.py:174`. It expected one fitted minutes estimator and observed two. An isolated test reproduced this result.
- The root format check flagged seven unrelated files. The social directory passed the same format check. The football source, reference tests, protected pins, existing schedules and user-owned work were left untouched.

## Before operational sign-off

Run the container build on the intended Linux host, test a volume restore in dry run, resolve freshness of the public official feed and confirm the next forecast release. Verify rights, Page ID, token grants and the app's access requirements. Activate only on explicit owner authorization. A live Page write and the meaning of each available Insights field remain unverified. Use [the operator checklist](admin-th.md) for the first approved real fixture.
