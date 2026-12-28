# Running Content Studio privately

The Compose service is opt-in. Leave Facebook disabled until the Page owner explicitly authorizes activation. A new checkout has no credentials, a dry-run policy and the emergency stop engaged. There is no automatic deployment.

## Choose a host

Use one always-on, trusted Linux host with persistent local disk, UTC clock synchronization and Docker Engine 28 or newer with a recent Compose plugin supporting [raw env files](https://docs.docker.com/reference/compose-file/services/#env_file). Start with 2 GiB RAM and monitor actual image-rendering peaks. Use an existing private host if available. A small cloud VM also works. The worker does not need a workstation, DuckDB, a public IP for Studio or write access to R2. Fresh upstream forecasts are a separate dependency. See [data and current coverage](data.md).

The host should allow outbound TLS to `data.thecometfpl.com` and, only when enabled, `graph.facebook.com` and `api.openai.com`. Building requires access to the configured container, Python and Debian package registries. Restrict inbound connections to private administration via SSH. Leave port 8787 closed at the cloud firewall. Use the default Docker bridge and [loopback port binding](https://docs.docker.com/engine/network/port-publishing/#publishing-ports), with no direct container routing or public proxy. Keep Docker access restricted to trusted operators. Docker administrators can inspect a running container's environment.

## Start a cloud dry run

Use a clean, reviewed checkout and a dedicated deployment account. Work from the repository root. Create a different private env file and volume for each environment.

```sh
install -d -m 700 "$HOME/.config/comet"
export CONTENT_ENV_FILE="$HOME/.config/comet/studio.env"
# Run only for a new installation. Preserve existing secrets on upgrade.
test -e "$CONTENT_ENV_FILE" || install -m 600 social/.env.example "$CONTENT_ENV_FILE"
```

Set `CONTENT_ADMIN_TOKEN` to a new, random password-manager secret with at least 32 printable ASCII characters. Use plain raw values and avoid quotes, substitutions and inline comments. Keep this file outside Git, CI artifacts and the Docker build context. Leave Facebook and AI keys blank. Verify these three independent controls before launch.

```dotenv
CONTENT_AUTOMATION_ENABLED=false
CONTENT_EMERGENCY_STOP=true
CONTENT_PUBLISH_MODE=DRY_RUN
```

```sh
docker compose -f social/compose.yaml --profile studio config --quiet
docker compose -f social/compose.yaml --profile studio up -d --build
docker compose -f social/compose.yaml --profile studio ps
```

Use `config --quiet` since expanded Compose output can expose secrets. On the administrator's machine, open an SSH tunnel.

```sh
ssh -N -L 127.0.0.1:8787:127.0.0.1:8787 USER@HOST
```

Open `http://127.0.0.1:8787/admin/content-studio`. The configured origin must match exactly. Confirm dry run, the stop switch, the latest successful data fetch and any quality holds. Check a fixture in the draft window at T−6 h, including Thai text, team identities, current assets and evidence. Keep review and automatic delivery off until upstream captures, forecasts, verified art and Page permissions are ready. Reusable player and club samples are deliberately omitted from this image. Upload rights-cleared artwork to the private library.

The service runs one process with a worker tick every 10 minutes, including on startup. Scheduled delivery uses the host clock, UTC instants and Bangkok editorial windows. `social/editorial.yaml` contains the series policy. Rebuild to pick up YAML changes. Changing the private env file requires `docker compose -f social/compose.yaml --profile studio up -d --force-recreate`. Use `CONTENT_ENV_FILE` in each new shell. Stage separately with `-p comet-staging` on a different host or with a separate loopback port and origin. Never share a state volume between staging and delivery.

## Operations

- The Dockerfile copies an allowlist, builds locked dependencies, checks Pillow's RAQM support, and runs as UID 10001 with a read-only root. Compose creates a dedicated writable `/state` volume. It holds the SQLite ledger, PNG versions and private registry. Do not mount the repository, Docker socket or a network filesystem. If the volume is unwritable, check the owner and permissions before restarting.
- Keep one instance per Page. A second independent ledger cannot enforce the first one's send history. For a stop, engage Studio's stop switch and stop the service with `docker compose -f social/compose.yaml --profile studio stop`. Set the three safe defaults above before recreating. A stop cannot recall a request Meta already received.
- Monitor the last successful tick, source age, held jobs, unresolved attempts, restart count and disk. Compose polls `/health` for errors, missed heartbeats and unresolved failed or uncertain jobs. In enabled review or automatic mode, a blocked final preview also reports unhealthy. Connect host monitoring to its health status. Earlier holds and dry runs remain visible in Studio. Correct a bad upstream publication through the normal runbook. Never edit a published generation or reset the ledger to force a send.
- Before upgrades and on a regular schedule, stop the worker and take an encrypted, access-controlled snapshot of the entire private volume, including SQLite side files. Keep a separate copy of runtime secrets in a secret manager. Rehearse a restore on an isolated dry-run host. Never run `down -v` or prune the volume as part of deployment. On restore, reconcile every uncertain post and every Page post made since the snapshot before lifting the stop. Keep old images and schema-compatible backups together for rollback.

## Incremental monthly estimate in USD

| Item | Example budget | Assumption |
| --- | ---: | --- |
| Private worker, Studio and local disk | $0 or $12 | Existing spare capacity or one 2 GiB, 1 vCPU Basic VM with 50 GiB SSD at [DigitalOcean](https://www.digitalocean.com/pricing/droplets). Benchmark peak memory before scaling. |
| Public data reads | $0 within allowance | About 15 GETs × 144 ticks × 30 days = 64,800 reads, before retries and final checks. [R2 Standard](https://developers.cloudflare.com/r2/pricing/) includes 10 million monthly Class B operations across the account, then $0.36 per million subject to billing increments. Egress is free. |
| Rendering and deterministic Thai captions | $0 | Local composition with licensed reusable assets. Artwork creation and licensing are separate. |
| Optional AI selector | $0 disabled | For example, 100 selections at 1,000 input and 100 output tokens each would cost $0.15 at illustrative rates of $1 and $5 per million respectively. Check the [actual selected model's rates](https://developers.openai.com/api/docs/pricing) and set both rates plus a positive daily cap. |

A dedicated dry-run installation therefore starts at about **$12/month** under these assumptions. Allow separately for backups, taxes, monitoring, operator time, any upstream forecast runner and existing infrastructure. No paid automation platform is needed.
