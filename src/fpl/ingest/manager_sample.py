"""Capture a public manager sample: the overall-league top N or a seeded random draw.

Research tooling for transfer-behaviour analysis. It never feeds a model, the prediction
ledger, the BI export or the dashboard; it only answers "what did managers do", from the
same public endpoints any browser can read.

A capture is one directory:

* ``game.json`` -- bootstrap context frozen at the first run: season, ``total_players``,
  event deadlines, chip windows and season-scoped element labels;
* ``sample.json`` -- the frozen sample definition. The overall standings move every
  gameweek, so the top-N list is written once and every resume reuses it rather than
  silently re-ranking mid-capture;
* ``entries.jsonl`` -- one raw record per entry (history, transfers, optional picks),
  appended with flush+fsync so an interrupted run loses at most the line it was writing;
* ``manifest.json`` -- written atomically at the end with counts and content hashes.

Entry ids are public team identifiers, but a sample of them is still a list of people's
teams: captures belong in the gitignored ``data/`` tree and must never sit under a
dashboard/publication directory. Standings names are dropped at the model boundary
(``LeagueStandingRow`` does not declare them), so no manager or team name is persisted.

Requests go through ``FplApiClient`` and so honour ``config/sources.yaml``'s politeness
interval (1 request/second): one entry costs one history call, one transfers call when the
entry has played this season, and one picks call per requested gameweek it played.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import tempfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from fpl.ingest.fpl_api import (
    ApiNotFoundError,
    ApiResponseError,
    BootstrapStatic,
    FplApiClient,
    ManagerEventPicks,
    ManagerHistory,
    ManagerTransfer,
)

#: The FPL "Overall" classic league: every entry in the game, ranked.
OVERALL_LEAGUE_ID: Final[int] = 314
SCHEMA_VERSION: Final[int] = 1
GAME_FILE: Final[str] = "game.json"
SAMPLE_FILE: Final[str] = "sample.json"
ENTRIES_FILE: Final[str] = "entries.jsonl"
MANIFEST_FILE: Final[str] = "manifest.json"
_PUBLICATION_DIR_NAMES: Final[frozenset[str]] = frozenset({"public", "dist", "dashboard"})

SampleKind = Literal["top", "random"]
EntryStatus = Literal["ok", "missing", "error"]


class ManagerSampleError(RuntimeError):
    """The capture directory or its frozen inputs are not usable as asked."""


class _BootstrapChip(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    name: str
    start_event: int = Field(ge=1)
    stop_event: int = Field(ge=1)


@dataclass(frozen=True, slots=True)
class SampleEntry:
    """One sampled entry. ``rank``/``total`` are the standings at sampling time (top only)."""

    entry: int
    rank: int | None = None
    total: int | None = None


@dataclass(frozen=True, slots=True)
class CaptureSummary:
    out_dir: Path
    requested: int
    fetched_this_run: int
    ok: int
    missing: int
    error: int


# --------------------------------------------------------------------------- sampling


def fetch_top_entries(
    client: FplApiClient, n: int, *, league_id: int = OVERALL_LEAGUE_ID
) -> list[SampleEntry]:
    """The first ``n`` entries of a classic league's standings, in standings order."""
    if n < 1:
        raise ValueError("n must be positive")
    rows: list[SampleEntry] = []
    page = 1
    while len(rows) < n:
        block = client.league_standings(league_id, page).standings
        if block.page != page:
            raise ApiResponseError(f"standings page {page} came back labelled {block.page}")
        rows.extend(SampleEntry(row.entry, row.rank, row.total) for row in block.results)
        if not block.has_next or not block.results:
            break
        page += 1
    rows = rows[:n]
    if len({row.entry for row in rows}) != len(rows):
        # Standings can shift between page requests; a duplicate means two pages overlapped.
        raise ApiResponseError("standings pages overlapped: an entry appeared twice")
    return rows


def sample_entry_ids(max_entry_id: int, n: int, seed: int) -> list[int]:
    """``n`` distinct ids drawn uniformly from ``1..max_entry_id``; deterministic in ``seed``.

    Entry ids are allocated densely, so this is a uniform draw over registered teams. Ids of
    deleted teams return 404 and are recorded as ``missing`` rather than resampled, so the
    realised sample stays reproducible from the seed alone.
    """
    if n < 1:
        raise ValueError("n must be positive")
    if n > max_entry_id:
        raise ValueError(f"cannot draw {n} distinct ids from 1..{max_entry_id}")
    return random.Random(seed).sample(range(1, max_entry_id + 1), n)


def season_label(first_deadline: datetime) -> str:
    """``2026-27`` from a first deadline in 2026, matching the snapshot manifests."""
    year = first_deadline.year
    return f"{year}-{str(year + 1)[2:]}"


def game_context(raw_bootstrap: Any, *, captured_at: datetime) -> dict[str, Any]:
    """The bootstrap facts the analysis needs, validated and stripped of everything else."""
    if not isinstance(raw_bootstrap, dict):
        raise ApiResponseError("bootstrap-static did not return an object")
    bootstrap = BootstrapStatic.model_validate(raw_bootstrap)
    total_players = raw_bootstrap.get("total_players")
    if not isinstance(total_players, int) or isinstance(total_players, bool) or total_players < 1:
        raise ApiResponseError("bootstrap-static total_players is missing or not a positive int")
    deadlines = [event.deadline_time for event in bootstrap.events if event.deadline_time]
    if not deadlines:
        raise ApiResponseError("bootstrap-static carries no event deadlines")
    try:
        chips = [_BootstrapChip.model_validate(chip) for chip in raw_bootstrap.get("chips", [])]
    except ValidationError as error:
        raise ApiResponseError(f"bootstrap-static chips are malformed: {error}") from error
    teams = {team.id: team.short_name for team in bootstrap.teams}
    return {
        "schema_version": SCHEMA_VERSION,
        "season": season_label(min(deadlines)),
        "captured_at": captured_at.isoformat(),
        "total_players": total_players,
        "events": [
            {
                "id": event.id,
                "deadline_time": event.deadline_time.isoformat() if event.deadline_time else None,
                "finished": event.finished,
            }
            for event in sorted(bootstrap.events, key=lambda event: event.id)
        ],
        "chips": [
            {"name": chip.name, "start_event": chip.start_event, "stop_event": chip.stop_event}
            for chip in sorted(chips, key=lambda chip: (chip.start_event, chip.name))
        ],
        "elements": [
            {
                "id": element.id,
                "code": element.code,
                "web_name": element.web_name,
                "element_type": element.element_type,
                "team_short_name": teams.get(element.team),
            }
            for element in sorted(bootstrap.elements, key=lambda element: element.id)
            if element.element_type in (1, 2, 3, 4)  # assistant managers are not players
        ],
    }


# --------------------------------------------------------------------------- per entry


def fetch_entry_record(
    client: FplApiClient, entry: int, picks_events: Sequence[int]
) -> dict[str, Any]:
    """Raw history, transfers and picks for one entry, each shape-validated before keeping.

    A 404 on history is data (a deleted or never-created team), not a failure. An entry
    with no current-season rows has nothing to transfer, so its transfers call is skipped.
    Picks are requested only for gameweeks the entry actually played.
    """
    try:
        history_raw = client.raw_manager_history(entry)
    except ApiNotFoundError:
        return {"entry": entry, "status": "missing"}
    history = ManagerHistory.model_validate(history_raw)
    record: dict[str, Any] = {"entry": entry, "status": "ok", "history": history_raw}
    if not history.current:
        record["transfers"] = []
        record["picks"] = {}
        return record
    transfers_raw = client.raw_manager_transfers(entry)
    if not isinstance(transfers_raw, list):
        raise ApiResponseError("manager transfers endpoint did not return a list")
    for item in transfers_raw:
        if ManagerTransfer.model_validate(item).entry != entry:
            raise ApiResponseError(f"transfers for entry {entry} name another entry")
    record["transfers"] = transfers_raw
    played = {row.event for row in history.current}
    picks: dict[str, Any] = {}
    for event in sorted(set(picks_events)):
        if event in played:
            raw = client.raw_manager_event_picks(entry, event)
            if ManagerEventPicks.model_validate(raw).entry_history.event != event:
                raise ApiResponseError(f"picks for entry {entry} GW{event} name another event")
            picks[str(event)] = raw
    record["picks"] = picks
    return record


# --------------------------------------------------------------------------- files


def _refuse_publication_dir(out_dir: Path) -> None:
    if any(part.lower() in _PUBLICATION_DIR_NAMES for part in out_dir.resolve().parts):
        raise ManagerSampleError(
            "manager samples carry entry ids; keep them outside dashboard/publication "
            "directories (use the gitignored data/ tree)"
        )


def _canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def write_json_atomic(path: Path, payload: Any) -> None:
    """Write strict, deterministic JSON via a flushed sibling temp file and ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(payload, sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def repair_partial_tail(path: Path) -> bool:
    """Truncate a trailing line an interrupted run left without its newline."""
    if not path.exists() or path.stat().st_size == 0:
        return False
    with path.open("rb+") as handle:
        data = handle.read()
        if data.endswith(b"\n"):
            return False
        handle.truncate(data.rfind(b"\n") + 1)
    return True


def read_entry_records(path: Path) -> dict[int, dict[str, Any]]:
    """The latest record per entry. A retried error is superseded by its later attempt."""
    records: dict[int, dict[str, Any]] = {}
    if not path.exists():
        return records
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.endswith("\n"):
                raise ManagerSampleError(f"{path}:{number} is a partial line; resume to repair")
            record = json.loads(line)
            if not isinstance(record, dict) or not isinstance(record.get("entry"), int):
                raise ManagerSampleError(f"{path}:{number} is not an entry record")
            if record.get("status") not in ("ok", "missing", "error"):
                raise ManagerSampleError(f"{path}:{number} has an unknown status")
            records[record["entry"]] = record
    return records


# --------------------------------------------------------------------------- capture


def _frozen_sample(
    out_dir: Path, params: dict[str, Any], build: Callable[[], list[SampleEntry]]
) -> list[SampleEntry]:
    path = out_dir / SAMPLE_FILE
    if path.exists():
        stored = json.loads(path.read_text("utf-8"))
        if stored.get("params") != params:
            raise ManagerSampleError(
                f"{path} was frozen with {stored.get('params')}; refusing to resume with "
                f"{params}. Use a new --out-dir for a different sample."
            )
        return [SampleEntry(**row) for row in stored["entries"]]
    entries = build()
    write_json_atomic(
        path,
        {
            "schema_version": SCHEMA_VERSION,
            "params": params,
            "entries": [asdict(entry) for entry in entries],
        },
    )
    return entries


def capture_manager_sample(
    client: FplApiClient,
    out_dir: Path,
    *,
    kind: SampleKind,
    n: int,
    picks_events: Sequence[int] = (),
    seed: int | None = None,
    max_entry_id: int | None = None,
    league_id: int = OVERALL_LEAGUE_ID,
    now: Callable[[], datetime],
    progress: Callable[[int, int], None] | None = None,
) -> CaptureSummary:
    """Capture (or resume capturing) one sample into ``out_dir``.

    Resumable and idempotent: entries whose latest record is ``ok`` or ``missing`` are
    skipped, ``error`` records are retried. The sample definition and game context are
    frozen on the first run. ``EgressBlockedError`` propagates: a policy denial will not be
    cured by recording ten thousand error rows.
    """
    _refuse_publication_dir(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    game_path = out_dir / GAME_FILE
    if not game_path.exists():
        write_json_atomic(game_path, game_context(client.raw_bootstrap_static(), captured_at=now()))
    game = json.loads(game_path.read_text("utf-8"))

    events = sorted({int(event) for event in picks_events})
    params: dict[str, Any] = {"kind": kind, "n": n, "picks_events": events}
    if kind == "top":
        params["league_id"] = league_id
        sample = _frozen_sample(
            out_dir, params, lambda: fetch_top_entries(client, n, league_id=league_id)
        )
    elif kind == "random":
        if seed is None:
            raise ValueError("a random sample needs an explicit seed")
        upper = max_entry_id if max_entry_id is not None else int(game["total_players"])
        params.update({"seed": seed, "max_entry_id": upper})
        sample = _frozen_sample(
            out_dir,
            params,
            lambda: [SampleEntry(entry) for entry in sample_entry_ids(upper, n, seed)],
        )
    else:  # pragma: no cover - Literal guards the type
        raise ValueError(f"unknown sample kind {kind!r}")

    entries_path = out_dir / ENTRIES_FILE
    repair_partial_tail(entries_path)
    done = {
        entry
        for entry, record in read_entry_records(entries_path).items()
        if record["status"] in ("ok", "missing")
    }
    todo = [row for row in sample if row.entry not in done]
    fetched = 0
    with entries_path.open("a", encoding="utf-8") as handle:
        for row in todo:
            try:
                record = fetch_entry_record(client, row.entry, events)
            except (ApiResponseError, ValidationError) as error:
                record = {
                    "entry": row.entry,
                    "status": "error",
                    "error": f"{type(error).__name__}: {error}"[:500],
                }
            record["fetched_at"] = now().isoformat()
            handle.write(_canonical(record).decode() + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            fetched += 1
            if progress is not None:
                progress(fetched, len(todo))

    final = read_entry_records(entries_path)
    sampled = {row.entry for row in sample}
    counts = {"ok": 0, "missing": 0, "error": 0}
    for entry, record in final.items():
        if entry in sampled:
            counts[record["status"]] += 1
    write_json_atomic(
        out_dir / MANIFEST_FILE,
        {
            "schema_version": SCHEMA_VERSION,
            "kind": "manager_sample",
            "season": game["season"],
            "params": params,
            "requested": len(sample),
            "counts": counts,
            "complete": counts["ok"] + counts["missing"] == len(sample),
            "updated_at": now().isoformat(),
            "sha256": {
                name: _sha256(out_dir / name) for name in (GAME_FILE, SAMPLE_FILE, ENTRIES_FILE)
            },
        },
    )
    return CaptureSummary(out_dir, len(sample), fetched, **counts)


def load_capture(out_dir: Path) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """``(game, manifest, records)`` for a capture, verified against its manifest hashes."""
    manifest = json.loads((out_dir / MANIFEST_FILE).read_text("utf-8"))
    for name, expected in manifest["sha256"].items():
        if _sha256(out_dir / name) != expected:
            raise ManagerSampleError(
                f"{out_dir / name} changed since its manifest was written; re-run the capture "
                "to finish it and refresh the manifest"
            )
    game = json.loads((out_dir / GAME_FILE).read_text("utf-8"))
    sample = json.loads((out_dir / SAMPLE_FILE).read_text("utf-8"))
    order: Iterable[int] = (row["entry"] for row in sample["entries"])
    records = read_entry_records(out_dir / ENTRIES_FILE)
    return game, manifest, [records[entry] for entry in order if entry in records]
