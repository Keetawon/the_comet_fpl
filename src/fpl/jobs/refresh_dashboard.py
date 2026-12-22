"""Capture, optionally refresh forecasts, attach outcomes, build and publish.

Forecast automation is explicit (--refresh-forecasts) and uses the existing
pre-deadline primary/shadow path. Only registered artifacts can reach the export.
"""

from __future__ import annotations

import argparse
import faulthandler
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from fpl.artifacts.optimizer_plan import read_optimizer_artifact
from fpl.config import config_dir, repo_root
from fpl.jobs import daily_pl_sdp
from fpl.jobs.audit_db_archive import compress_audit_database
from fpl.jobs.build_db import _wal_path
from fpl.jobs.build_sdp_dashboard import build
from fpl.jobs.operational_disk import check_disk_space
from fpl.jobs.operational_lock import _pid_alive, operational_lock
from fpl.jobs.operational_retention import _verify_backup, create_recovery, prune_runs
from fpl.storage.db import connect, default_db_path, table_exists
from fpl.storage.outcomes import attach_finalized_outcomes


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def latest_primary(database: Path, forecasts: Path) -> tuple[Path, str, str]:
    """Use the actually registered primary; never select a file by its name or mtime."""
    with connect(database, read_only=True) as con:
        candidates = []
        if table_exists(con, "ledger_sdp_evidence_pair"):
            candidates.append("""SELECT p.primary_artifact_sha256, p.season, p.primary_run_id,
                p.as_of, p.created_at, p.prediction_id
                FROM ledger_sdp_evidence_pair p JOIN ledger_forecast_run r
                ON r.run_id = p.primary_run_id AND r.artifact_sha256 = p.primary_artifact_sha256""")
        if table_exists(con, "ledger_v3_primary"):
            candidates.append("""SELECT r.artifact_sha256, r.season, r.run_id,
                r.as_of, v.registered_at, r.run_id
                FROM ledger_v3_primary v JOIN ledger_forecast_run r
                ON r.run_id = v.run_id AND r.artifact_sha256 = v.artifact_sha256""")
        row = None
        if candidates:
            # Sort by timestamps in DuckDB. Fetching TIMESTAMPTZ would require pytz.
            union = " UNION ALL ".join(candidates)
            row = con.execute(
                f"""SELECT artifact_sha256, season, run_id
                    FROM ({union}) AS candidates(
                        artifact_sha256, season, run_id, as_of, registered_at, tie_id
                    )
                    ORDER BY as_of DESC, registered_at DESC, tie_id DESC LIMIT 1"""
            ).fetchone()
    if row is None:
        raise ValueError("no registered primary forecast; run pre_deadline_forecast first")
    matches = [p for p in sorted(forecasts.glob("*.jsonl")) if digest(p) == row[0]]
    if not matches:
        raise ValueError(
            "latest registered primary artifact unavailable; older forecasts cannot substitute"
        )
    return matches[0], str(row[1]), str(row[2])


def reusable_plan(path: Path, forecast_hash: str) -> bool:
    artifact = read_optimizer_artifact(path)
    policy = artifact.search_policy
    return (
        artifact.provenance.forecast.sha256 == forecast_hash
        and artifact.provenance.squad_rules.sha256 == digest(config_dir() / "squad_2026_27.yaml")
        and policy.plan_origin in (None, "platform")
        and not policy.locked_codes
        and not policy.excluded_codes
        and policy.risk_lambda == 0
        and policy.min_bench_appearance == 0
        and artifact.manager_context is None
    )


def complete(
    database: Path,
    destination: Path,
    forecasts: Path,
    public: Path,
    plan_store: Path,
    *,
    initial_plan: Path | None = None,
    cycle_backup: dict[str, str] | None = None,
) -> dict[str, Any]:
    forecast, season, run_id = latest_primary(database, forecasts)
    forecast_hash = digest(forecast)
    # Outcome attachment is the existing append-only authoritative path.
    with daily_pl_sdp.writer_lock(
        database,
        backup=None if cycle_backup is not None else destination / "before-outcomes.duckdb",
        cycle_backup=cycle_backup,
    ) as con:
        attached = attach_finalized_outcomes(
            con, as_of=datetime.now(UTC), season=season, skip_pending_live=True
        )
        con.execute("CHECKPOINT")
    plan_store.mkdir(parents=True, exist_ok=True)
    candidates = ([initial_plan] if initial_plan else []) + sorted(plan_store.glob("*.json"))
    plan = next((p for p in candidates if reusable_plan(p, forecast_hash)), None)
    reused = plan is not None
    if plan is None:
        plan = plan_store / f"platform-{forecast_hash}-{uuid4().hex[:8]}.json"
        with (destination / "optimizer.log").open("x", encoding="utf-8") as log:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "fpl.jobs.optimize_squad",
                    str(forecast),
                    "--output",
                    str(plan),
                ],
                cwd=repo_root(),
                stdout=log,
                stderr=log,
                check=True,
                timeout=3600,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    if digest(forecast) != forecast_hash or not reusable_plan(plan, forecast_hash):
        raise ValueError("forecast or optimizer binding changed; refuse publication")
    generation = build(
        database,
        destination / "generation",
        base_dashboard=public / "data",
        optimizer_plans=(plan,),
    )
    status = generation["publication_status"]
    if not status["current_platform_plan"] or status["latest_forecast"]["run_id"] != run_id:
        raise ValueError("current platform plan did not reach the public export")
    # Validate first; keep last working preview on any preceding failure.
    from fpl.jobs.build_sdp_dashboard import install_preview

    install_preview(destination / "generation", public)
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if npm is None:
        raise ValueError("npm unavailable: exports updated but preview build was not completed")
    with (destination / "dashboard-build.log").open("x", encoding="utf-8") as log:
        subprocess.run(
            [npm, "run", "build"],
            cwd=public.resolve().parent,
            stdout=log,
            stderr=log,
            check=True,
            timeout=600,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return {
        "dashboard_built": True,
        "forecast_run_id": run_id,
        "forecast_sha256": forecast_hash,
        "plan_sha256": digest(plan),
        "plan_reused": reused,
        "outcomes": asdict(attached),
        "publication_status": status,
        "current_availability": generation["current_availability"],
        "forecast_regenerated": False,
        "preview_updated": True,
    }


def recover_unchanged_capture(
    runs: Path, database: Path | None, backup: Path, receipt: Path, previous: dict[str, Any]
) -> bool:
    """Archive a proven-dead pre-commit capture, preserving its receipt and exact bytes."""
    pin = previous.get("recovery_backup", {})
    if not (
        database is not None
        and previous.get("retention_policy_version") == 2
        and previous.get("status") in ("RUNNING", "FAILED")
        and previous.get("phase") == "capture"
        and "public_publication" not in previous
        and not any(
            (backup.parent / name).exists() for name in ("optimizer.log", "dashboard-build.log")
        )
        and Path(previous.get("database", "")).resolve() == database.resolve()
        and Path(pin.get("path", "")).resolve() == backup.resolve()
        and type(previous.get("pid")) is int
        and previous["pid"] > 0
        and _pid_alive(previous["pid"]) is False
    ):
        return False
    # Clear only a proven-dead capture sidecar under its OS guard. Unknown owners,
    # active writers and WALs still block. The following read lease excludes writes.
    with operational_lock(
        Path(str(database) + ".daily-sdp.lock"),
        wal=_wal_path(database),
        validate_recovery=lambda: daily_pl_sdp.validate_idle_database(database),
    ):
        pass
    daily_pl_sdp.validate_idle_database(database)
    with connect(database, read_only=True):
        daily_pl_sdp.validate_cycle_backup(database, pin, current=True)
        proof = _verify_backup(database, backup)
        review = backup.parent / f"capture-interruption-review-{uuid4().hex}.json"
        with review.open("x", encoding="utf-8") as handle:
            json.dump(
                {
                    "schema": "fpl.unchanged-capture-recovery/v1",
                    "status": "VERIFIED_FOR_ARCHIVE",
                    "verified_at": datetime.now(UTC).isoformat(),
                    "previous_pid": previous["pid"],
                    "original_receipt_sha256": digest(receipt),
                    "backup_path": str(backup.resolve()),
                    "backup_sha256": pin["sha256"],
                    "active_database_sha256": pin["sha256"],
                    "immutable_rows": proof,
                },
                handle,
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        # Existing archiver verifies compressed and decompressed hashes before
        # retiring only this duplicate checkpoint. No database restore or WAL deletion.
        compress_audit_database(backup, runs.parent)
    logging.info("Archived unchanged interrupted capture checkpoint: %s", review)
    return True


def assert_no_inflight_backup(
    runs: Path,
    destination: Path,
    *,
    database: Path | None = None,
    forecasts: Path | None = None,
) -> None:
    """Recover published cleanup or a proven-dead post-capture export interruption.

    Caller holds the cycle lock. No new full copy is allocated until retention
    succeeds; its additive resolution receipt preserves the original failure.
    """
    for backup in sorted(runs.glob("dashboard-*/recovery.duckdb")):
        if backup.parent == destination:
            continue
        receipt = backup.parent / "receipt.json"
        try:
            previous = json.loads(receipt.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"unattributed recovery backup requires review: {backup}") from exc
        if previous.get("retention_policy_version", 1) < 2:
            continue
        if recover_unchanged_capture(runs, database, backup, receipt, previous):
            continue
        interrupted_retention = (
            previous.get("phase") == "retention"
            and previous.get("retention", {}).get("status") == "RUNNING"
        )
        published = (
            previous.get("status") == "COMPLETE"
            and (previous.get("phase") == "finished" or interrupted_retention)
            and previous.get("public_publication", {}).get("status", "COMPLETE") == "COMPLETE"
        )
        if published and previous.get("retention", {}).get("status") == "COMPLETE":
            continue
        resolution_path = backup.parent / "retention-recovery.json"
        if published and resolution_path.exists():
            resolution = json.loads(resolution_path.read_text(encoding="utf-8"))
            if (
                resolution.get("original_receipt_sha256") == digest(receipt)
                and resolution.get("backup_sha256") == digest(backup)
                and resolution.get("status") == "COMPLETE"
                and resolution.get("retention", {}).get("status") == "COMPLETE"
            ):
                continue
            raise ValueError(f"invalid retention recovery receipt: {resolution_path}")
        # A verified resolution stays valid even if Windows later reuses the old PID.
        # Starting recovery still requires proof that its original owner has exited.
        if interrupted_retention and not (
            type(previous.get("pid")) is int
            and previous["pid"] > 0
            and _pid_alive(previous["pid"]) is False
        ):
            raise ValueError(
                f"incomplete cycle recovery requires review before a new copy: {backup}"
            )
        pin = previous.get("recovery_backup", {})
        if (
            previous.get("retention_policy_version") == 2
            and previous.get("status") == "RUNNING"
            and previous.get("phase") in ("dashboard", "forecast")
            and type(previous.get("capture_exit_code")) is int
            and previous["capture_exit_code"] in (0, 1)
            and "public_publication" not in previous
            # Subprocesses may outlive their parent; these phases require review.
            and not any(
                (backup.parent / name).exists() for name in ("optimizer.log", "dashboard-build.log")
            )
            and database is not None
            and Path(previous.get("database", "")).resolve() == database.resolve()
            and Path(pin.get("path", "")).resolve() == backup.resolve()
            and pin.get("sha256") == digest(backup)
            and type(previous.get("pid")) is int
            and previous["pid"] > 0
            and _pid_alive(previous["pid"]) is False
        ):
            # Capture committed before this phase. Never infer that from age alone.
            # Hold a read lease until the old rollback bytes are safely archived;
            # an independent writer cannot change the database during the proof.
            daily_pl_sdp.validate_idle_database(database)
            with connect(database, read_only=True) as con:
                fresh = con.execute(
                    """SELECT count(*) FROM snapshot_capture
                    WHERE mode = 'player-history' AND captured_at >= ? AND captured_at <= ?""",
                    [previous["started_at"], previous["updated_at"]],
                ).fetchone()
                if not fresh or not fresh[0]:
                    raise ValueError("interrupted export has no complete FPL player history")
                proof = _verify_backup(database, backup)
                review = backup.parent / f"interruption-review-{uuid4().hex}.json"
                with review.open("x", encoding="utf-8") as handle:
                    json.dump(
                        {
                            "schema": "fpl.interrupted-dashboard-recovery/v1",
                            "status": "VERIFIED_FOR_ARCHIVE",
                            "verified_at": datetime.now(UTC).isoformat(),
                            "previous_pid": previous["pid"],
                            "original_receipt_sha256": digest(receipt),
                            "backup_path": str(backup.resolve()),
                            "backup_sha256": pin["sha256"],
                            "immutable_rows": proof,
                        },
                        handle,
                        indent=2,
                        sort_keys=True,
                        allow_nan=False,
                    )
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                # Existing archiver verifies compressed AND decompressed hashes,
                # publishes its own receipt, then retires only the original copy.
                compress_audit_database(backup, runs.parent)
            logging.info("Archived interrupted export checkpoint after verification: %s", review)
            continue
        if (
            published
            and database is not None
            and forecasts is not None
            and Path(previous.get("database", "")).resolve() == database.resolve()
            and Path(pin.get("path", "")).resolve() == backup.resolve()
            and pin.get("sha256") == digest(backup)
        ):
            logging.info("Resuming retention only for published cycle: %s", backup.parent)
            retention = prune_runs(
                database,
                runs,
                forecasts,
                recovery=backup,
                recovery_sha=pin["sha256"],
                archive_pins=True,
            )
            if retention["status"] == "COMPLETE":
                with resolution_path.open("x", encoding="utf-8") as handle:
                    json.dump(
                        {
                            "status": "COMPLETE",
                            "resolved_at": datetime.now(UTC).isoformat(),
                            "original_receipt_sha256": digest(receipt),
                            "backup_sha256": pin["sha256"],
                            "retention": retention,
                        },
                        handle,
                        indent=2,
                        sort_keys=True,
                        allow_nan=False,
                    )
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                continue
        raise ValueError(f"incomplete cycle recovery requires review before a new copy: {backup}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--runs", required=True, type=Path)
    parser.add_argument("--forecast-dir", required=True, type=Path)
    parser.add_argument("--preview-public", required=True, type=Path)
    parser.add_argument("--plan-store", required=True, type=Path)
    parser.add_argument("--optimizer-plan", type=Path, help="Already verified initial plan")
    parser.add_argument("--skip-capture", action="store_true", help="Republish retained data only")
    parser.add_argument(
        "--refresh-forecasts",
        action="store_true",
        help="Rebuild after match/schedule changes or 24h, using this capture",
    )
    parser.add_argument("--r2-config", type=Path, help="Optional external R2 publication config")
    args = parser.parse_args(argv)
    if args.refresh_forecasts and args.skip_capture:
        parser.error("--refresh-forecasts requires a fresh capture; cannot use --skip-capture")
    if not args.db.is_file() or args.db.resolve() == default_db_path().resolve():
        raise ValueError("explicit existing non-default operational database required")
    args.runs.mkdir(parents=True, exist_ok=True)
    lock = args.runs / ".dashboard-refresh.lock"
    started = datetime.now(UTC)
    destination = args.runs / f"dashboard-{started.strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}"
    destination.mkdir()
    report: dict[str, Any] = {
        "started_at": started.isoformat(),
        "status": "RUNNING",
        "pid": os.getpid(),
        "phase": "acquire_lock",
        "database": str(args.db.resolve()),
        "retention_policy_version": 2,
        "backup_semantics": "pre_cycle",
    }
    receipt = destination / "receipt.json"

    def save(phase: str | None = None) -> None:
        if phase is not None:
            report["phase"] = phase
        report["updated_at"] = datetime.now(UTC).isoformat()
        temporary = receipt.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, sort_keys=True, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(receipt)

    # This exists BEFORE lock acquisition, including under console-less pythonw.
    logging.basicConfig(level=logging.INFO, handlers=[])
    handler = logging.FileHandler(destination / "refresh.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root_logger = logging.getLogger()
    root_logger.addHandler(handler)
    fatal_enabled = not faulthandler.is_enabled()
    with (destination / "fatal.log").open("x", encoding="utf-8") as fatal_log:
        if fatal_enabled:
            faulthandler.enable(file=fatal_log)
        try:
            save()
            with operational_lock(
                lock,
                wal=_wal_path(args.db),
                validate_recovery=lambda: daily_pl_sdp.validate_idle_database(args.db),
            ) as recovered:
                report["lock_recovery"] = recovered
                save("recovery_backup")
                export_bytes = sum(
                    path.stat().st_size
                    for path in args.preview_public.rglob("*")
                    if path.is_file() and not path.is_symlink()
                )
                report["disk_preflight"] = {
                    "active_database": check_disk_space(args.db, 0),
                    "cycle_allocation": check_disk_space(
                        destination,
                        args.db.stat().st_size * (2 if args.refresh_forecasts else 1)
                        + 2 * export_bytes,
                    ),
                    "estimate_basis": "recovery + optional forecast copy + twice preview bytes",
                }
                assert_no_inflight_backup(
                    args.runs, destination, database=args.db, forecasts=args.forecast_dir
                )
                report["recovery_backup"] = create_recovery(args.db, destination)
                save()
                if not args.skip_capture:
                    save("capture")
                    capture_root = destination / "capture" if args.refresh_forecasts else args.runs
                    report["capture_exit_code"] = daily_pl_sdp.run(
                        database=args.db,
                        runs=capture_root,
                        include_workload=True,
                        player_history=True,
                        cycle_backup=report["recovery_backup"],
                    )
                    # Source gaps may require fallback. FPL history must be fully captured.
                    with connect(args.db, read_only=True) as con:
                        fresh = con.execute(
                            """SELECT count(*) FROM snapshot_capture
                            WHERE mode = 'player-history' AND captured_at >= ?""",
                            [started],
                        ).fetchone()
                    if not fresh or not fresh[0]:
                        raise ValueError(
                            "no fresh complete FPL player history; preview kept unchanged"
                        )
                if args.refresh_forecasts:
                    from fpl.jobs.forecast_refresh import refresh

                    save("forecast")
                    try:
                        report["forecast_refresh"] = refresh(
                            database=args.db,
                            destination=destination,
                            forecasts=args.forecast_dir,
                            capture_root=capture_root,
                            capture_status=report["capture_exit_code"],
                            started_at=started,
                        )
                    except Exception as exc:
                        report["forecast_refresh"] = {
                            "status": "FAILED",
                            "error": f"{type(exc).__name__}: {exc}",
                            "forecast_regenerated": False,
                        }
                        logging.exception("Forecast refresh failed; retaining registered forecast")
                save("dashboard")
                report.update(
                    complete(
                        args.db,
                        destination,
                        args.forecast_dir,
                        args.preview_public,
                        args.plan_store,
                        initial_plan=args.optimizer_plan,
                        cycle_backup=report["recovery_backup"],
                    )
                )
                report["forecast_regenerated"] = report.get("forecast_refresh", {}).get(
                    "forecast_regenerated", False
                )
                report["status"] = "COMPLETE"
                if args.r2_config is not None:
                    from fpl.publish.r2_dashboard import publish_r2_dashboard
                    from fpl.publish.r2_media import sync_r2_media

                    report["public_publication"] = {"status": "RUNNING"}
                    save("r2_publication")
                    try:
                        report["public_publication"] = publish_r2_dashboard(
                            destination / "generation",
                            args.r2_config,
                            destination / "r2-publication",
                        )
                    except Exception as exc:
                        report["public_publication"] = {
                            "status": "FAILED",
                            "error_type": type(exc).__name__,
                            "error": (
                                "R2 publication could not retain its receipt; "
                                "local refresh completed"
                            ),
                        }
                    else:
                        try:
                            report["media_sync"] = sync_r2_media(
                                destination / "generation" / "data",
                                args.r2_config,
                                sdp_dir=destination / "generation" / "sdp",
                            )
                        except Exception as exc:
                            report["media_sync"] = {
                                "status": "FAILED",
                                "error_type": type(exc).__name__,
                            }
                report["finished_at"] = datetime.now(UTC).isoformat()
                save()
                if report.get("public_publication", {}).get("status", "COMPLETE") == "COMPLETE":
                    try:
                        # Retention stays under the cycle lock and retains its own WAL veto.
                        report["retention"] = {"status": "RUNNING"}
                        save("retention")
                        report["retention"] = prune_runs(
                            args.db,
                            args.runs,
                            args.forecast_dir,
                            recovery=Path(report["recovery_backup"]["path"]),
                            recovery_sha=report["recovery_backup"]["sha256"],
                            archive_pins=True,
                        )
                    except Exception as exc:
                        report["retention"] = {
                            "status": "BLOCKED",
                            "error": f"{type(exc).__name__}: {exc}",
                        }
                        logging.exception("Refresh completed but retention was blocked")
                save("finished")
        except Exception as exc:
            report["status"] = "FAILED"
            report["error"] = f"{type(exc).__name__}: {exc}"
            logging.exception("Dashboard refresh failed; inspect retained receipt")
        finally:
            try:
                report["finished_at"] = datetime.now(UTC).isoformat()
                save()
            finally:
                if fatal_enabled:
                    faulthandler.disable()
                root_logger.removeHandler(handler)
                handler.close()
    if sys.stdout is not None:
        print(json.dumps({"receipt": str(receipt), **report}, sort_keys=True))
    published = report.get("public_publication", {}).get("status", "COMPLETE") == "COMPLETE"
    retained = report.get("retention", {}).get("status", "COMPLETE") == "COMPLETE"
    forecast_ok = report.get("forecast_refresh", {}).get("status") != "FAILED"
    return 0 if report["status"] == "COMPLETE" and published and retained and forecast_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
