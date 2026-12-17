"""Net transfer moves, free-transfer state and aggregate move summaries per manager-gameweek.

Pure functions over the raw records `fpl.ingest.manager_sample` captures; nothing here does
I/O. The aggregate output carries element ids and shares, never an entry id.

Two definitions matter and are measured rather than assumed:

* **Net moves.** The transfers endpoint lists gross transfers, so a manager who sells A for
  B and then B for C made two transfers but one *move* (A -> C), and a buy-back (A -> B,
  B -> A) is no move at all. A gameweek's moves are the set difference of its outs and
  ins; each net out is paired to a net in by following the manager's own transfer chain,
  then any residue is paired within position, then in first-bought order.
* **Free transfers.** Before each deadline an entry holds one more free transfer than it
  had left, capped at five; a wildcard or free-hit week keeps the bank but adds nothing;
  the entry's first event is unlimited. That rule is checked against every recorded hit
  cost (``4 * max(0, used - free)``) and each disagreement is reported as a violation
  rather than corrected, so an upstream rule change shows up in the counts.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

from fpl.ingest.fpl_api import ManagerEventPicks, ManagerHistory, ManagerTransfer

WILDCARD: Final[str] = "wildcard"
FREE_HIT: Final[str] = "freehit"
SQUAD_CHIPS: Final[frozenset[str]] = frozenset({WILDCARD, FREE_HIT})
FREE_TRANSFER_CAP: Final[int] = 5
HIT_COST: Final[int] = 4
#: Gameweek buckets in display order. ``new_entry`` is the entry's first event: its squad
#: was picked, not transferred into, so it is neither a "no move" nor a move week.
WEEK_BUCKETS: Final[tuple[str, ...]] = (WILDCARD, FREE_HIT, "new_entry", "0", "1", "2", "3+")
NORMAL_BUCKETS: Final[frozenset[str]] = frozenset({"0", "1", "2", "3+"})
TIMING_BUCKETS: Final[tuple[str, ...]] = ("<1h", "1-6h", "6-24h", "1-3d", ">3d")
#: Moves per manager-gameweek considered a deliberate "set" (a wildcard-sized rebuild is not).
SET_MOVES: Final[tuple[int, int]] = (2, 5)


@dataclass(frozen=True, slots=True)
class FreeTransferTrace:
    #: Free transfers held before each event's deadline; ``None`` means unlimited.
    available: Mapping[int, int | None]
    #: Events whose recorded hit cost disagrees with the rule.
    violations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class NetMoves:
    pairs: tuple[tuple[int, int], ...]
    net_out: tuple[int, ...]
    net_in: tuple[int, ...]
    gross: int


@dataclass(frozen=True, slots=True)
class ManagerGameweek:
    gw: int
    bucket: str
    chip: str | None
    moves: NetMoves
    hit_cost: int
    free_transfers: int | None
    hours_before_deadline: float | None
    points_net: int
    captain: int | None


@dataclass(frozen=True, slots=True)
class ManagerSeason:
    active: bool
    gameweeks: tuple[ManagerGameweek, ...]
    chips_played: tuple[tuple[int, str], ...]
    ft_violations: int


@dataclass(frozen=True, slots=True)
class GameContext:
    season: str
    labels: Mapping[int, str]
    positions: Mapping[int, int]
    deadlines: Mapping[int, datetime]
    chip_windows: tuple[tuple[str, int, int], ...]


def game_from_capture(game: Mapping[str, Any]) -> GameContext:
    """Labels, positions, deadlines and chip windows from a capture's ``game.json``."""
    return GameContext(
        season=str(game["season"]),
        labels={
            int(e["id"]): f"{e['web_name']} ({e['team_short_name'] or '?'})"
            for e in game["elements"]
        },
        positions={int(e["id"]): int(e["element_type"]) for e in game["elements"]},
        deadlines={
            int(ev["id"]): datetime.fromisoformat(ev["deadline_time"])
            for ev in game["events"]
            if ev.get("deadline_time")
        },
        chip_windows=tuple(
            (str(c["name"]), int(c["start_event"]), int(c["stop_event"])) for c in game["chips"]
        ),
    )


# --------------------------------------------------------------------------- per manager


def simulate_free_transfers(
    history: ManagerHistory, chips: Mapping[int, str] | None = None
) -> FreeTransferTrace:
    chip_by_event = dict(chips) if chips is not None else {c.event: c.name for c in history.chips}
    available: dict[int, int | None] = {}
    violations: list[int] = []
    bank: int | None = None
    for row in sorted(history.current, key=lambda r: r.event):
        if bank is None:
            available[row.event] = None
            bank = 1
            continue
        available[row.event] = bank
        if chip_by_event.get(row.event) in SQUAD_CHIPS:
            continue
        if HIT_COST * max(0, row.event_transfers - bank) != row.event_transfers_cost:
            violations.append(row.event)
        bank = min(FREE_TRANSFER_CAP, max(0, bank - row.event_transfers) + 1)
    return FreeTransferTrace(available, tuple(violations))


def net_moves(transfers: Sequence[ManagerTransfer], positions: Mapping[int, int]) -> NetMoves:
    """One gameweek's gross transfers reduced to paired net moves (see module docstring)."""
    ordered = sorted(transfers, key=lambda t: (t.time, t.element_out, t.element_in))
    outs = [t.element_out for t in ordered]
    ins = [t.element_in for t in ordered]
    out_set, in_set = set(outs), set(ins)
    net_out = tuple(dict.fromkeys(e for e in outs if e not in in_set))
    net_in = tuple(dict.fromkeys(e for e in ins if e not in out_set))
    following: dict[int, int] = {}
    for t in ordered:
        following[t.element_out] = t.element_in
    pairs: list[tuple[int, int]] = []
    used: set[int] = set()
    unpaired: list[int] = []
    for start in net_out:
        current, seen, target = start, set[int](), None
        while current in following and current not in seen:
            seen.add(current)
            current = following[current]
            if current in net_in and current not in used:
                target = current
                break
        if target is None:
            unpaired.append(start)
        else:
            pairs.append((start, target))
            used.add(target)
    remaining = [e for e in net_in if e not in used]
    for out in unpaired:
        match = next(
            (e for e in remaining if positions.get(e) == positions.get(out)),
            remaining[0] if remaining else None,
        )
        if match is not None:
            pairs.append((out, match))
            remaining.remove(match)
    return NetMoves(tuple(pairs), net_out, net_in, len(ordered))


def timing_bucket(hours: float) -> str:
    if hours < 1:
        return "<1h"
    if hours < 6:
        return "1-6h"
    if hours < 24:
        return "6-24h"
    if hours < 72:
        return "1-3d"
    return ">3d"


def week_bucket(chip: str | None, free_transfers: int | None, moves: int) -> str:
    if chip in SQUAD_CHIPS:
        return str(chip)
    if free_transfers is None:
        return "new_entry"
    return str(moves) if moves < 3 else "3+"


def extract_manager(
    record: Mapping[str, Any],
    gameweeks: Sequence[int],
    context: GameContext,
    *,
    active_from: int,
) -> ManagerSeason | None:
    """Per-gameweek rows for one ``ok`` capture record; ``None`` for missing/error records.

    ``active`` means the entry made a transfer or played a chip from ``active_from`` to the
    last analysed gameweek -- the general population is mostly dormant teams, and comparing
    an engaged elite with them answers a different question.
    """
    if record.get("status") != "ok":
        return None
    history = ManagerHistory.model_validate(record["history"])
    transfers = [ManagerTransfer.model_validate(t) for t in record.get("transfers") or []]
    chips = {c.event: c.name for c in history.chips}
    trace = simulate_free_transfers(history, chips)
    rows = {r.event: r for r in history.current}
    by_event: dict[int, list[ManagerTransfer]] = {}
    for t in transfers:
        by_event.setdefault(t.event, []).append(t)
    last = max(gameweeks)
    active = any(active_from <= e <= last for e in (*by_event, *chips))
    weeks: list[ManagerGameweek] = []
    for gw in sorted(gameweeks):
        if gw not in rows:
            continue
        week = by_event.get(gw, [])
        moves = net_moves(week, context.positions)
        free = trace.available.get(gw)
        chip = chips.get(gw)
        hours = None
        if week and gw in context.deadlines:
            latest = max(t.time for t in week)
            hours = (context.deadlines[gw] - latest).total_seconds() / 3600
        captain = None
        raw_picks = (record.get("picks") or {}).get(str(gw))
        if raw_picks:
            picks = ManagerEventPicks.model_validate(raw_picks)
            captain = next((p.element for p in picks.picks if p.is_captain), None)
        weeks.append(
            ManagerGameweek(
                gw=gw,
                bucket=week_bucket(chip, free, len(moves.pairs)),
                chip=chip,
                moves=moves,
                hit_cost=rows[gw].event_transfers_cost,
                free_transfers=free,
                hours_before_deadline=hours,
                points_net=rows[gw].points - rows[gw].event_transfers_cost,
                captain=captain,
            )
        )
    played = tuple(sorted((c.event, c.name) for c in history.chips))
    return ManagerSeason(active, tuple(weeks), played, len(trace.violations))


# --------------------------------------------------------------------------- aggregates


def _pct(part: float, whole: float) -> float:
    return round(100.0 * part / whole, 1) if whole else 0.0


def _mean(values: Iterable[float], digits: int = 2) -> float | None:
    data = list(values)
    return round(statistics.fmean(data), digits) if data else None


def _median(values: Iterable[float]) -> float | None:
    data = list(values)
    return round(statistics.median(data), 1) if data else None


def _ranked[K: (int, tuple[int, int], tuple[tuple[int, ...], tuple[int, ...]])](
    counter: Counter[K], top_k: int
) -> list[tuple[K, int]]:
    # Ties broken by key so the output does not depend on insertion order.
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:top_k]


def _player(element: int, labels: Mapping[int, str]) -> dict[str, Any]:
    return {"element": element, "label": labels.get(element, str(element))}


def _timing(weeks: Sequence[ManagerGameweek]) -> dict[str, Any]:
    movers = [
        w.hours_before_deadline
        for w in weeks
        if w.bucket in NORMAL_BUCKETS and w.moves.pairs and w.hours_before_deadline is not None
    ]
    counts = Counter(timing_bucket(h) for h in movers)
    return {
        "movers": len(movers),
        "pct_of_movers": {b: _pct(counts[b], len(movers)) for b in TIMING_BUCKETS},
        "median_hours_before_deadline": _median(movers),
    }


def summarise_gameweek(
    weeks: Sequence[ManagerGameweek], labels: Mapping[int, str], top_k: int = 10
) -> dict[str, Any]:
    n = len(weeks)
    normal = [w for w in weeks if w.bucket in NORMAL_BUCKETS]
    buckets = Counter(w.bucket for w in weeks)
    hits = [w for w in normal if w.hit_cost > 0]
    chips = Counter(w.chip for w in weeks if w.chip)
    ins: Counter[int] = Counter()
    outs: Counter[int] = Counter()
    pairs: Counter[tuple[int, int]] = Counter()
    sets: Counter[tuple[tuple[int, ...], tuple[int, ...]]] = Counter()
    for w in normal:
        ins.update(w.moves.net_in)
        outs.update(w.moves.net_out)
        pairs.update(w.moves.pairs)
        if SET_MOVES[0] <= len(w.moves.pairs) <= SET_MOVES[1]:
            sets[(tuple(sorted(w.moves.net_out)), tuple(sorted(w.moves.net_in)))] += 1
    chip_ins = {chip: Counter[int]() for chip in (WILDCARD, FREE_HIT)}
    for w in weeks:
        if w.chip in chip_ins:
            chip_ins[w.chip].update(w.moves.net_in)
    captains = Counter(w.captain for w in weeks if w.captain is not None)
    captained = sum(captains.values())

    def players(counter: Counter[int]) -> list[dict[str, Any]]:
        return [
            {**_player(e, labels), "managers": c, "pct": _pct(c, n)}
            for e, c in _ranked(counter, top_k)
        ]

    return {
        "managers": n,
        "bucket_pct": {b: _pct(buckets[b], n) for b in WEEK_BUCKETS},
        "bucket_n": {b: buckets[b] for b in WEEK_BUCKETS},
        "hit_pct": _pct(len(hits), n),
        "avg_hit_cost_when_hit": _mean((w.hit_cost for w in hits), 1),
        "chip_pct": {chip: _pct(c, n) for chip, c in sorted(chips.items())},
        "avg_moves_normal": _mean(len(w.moves.pairs) for w in normal),
        "avg_free_transfers": _mean(
            w.free_transfers for w in normal if w.free_transfers is not None
        ),
        "avg_points_net": _mean((w.points_net for w in weeks), 1),
        "timing": _timing(weeks),
        "top_in": players(ins),
        "top_out": players(outs),
        "top_pairs": [
            {
                "out": _player(o, labels),
                "in": _player(i, labels),
                "managers": c,
                "pct": _pct(c, n),
            }
            for (o, i), c in _ranked(pairs, top_k)
        ],
        "top_sets": [
            {
                "out": [_player(e, labels) for e in out],
                "in": [_player(e, labels) for e in inn],
                "managers": c,
                "pct": _pct(c, n),
            }
            for (out, inn), c in _ranked(sets, top_k)
        ],
        "wildcard_top_in": players(chip_ins[WILDCARD]),
        "freehit_top_in": players(chip_ins[FREE_HIT]),
        "captain_known": captained,
        "captain_top": [
            {**_player(e, labels), "pct_of_known": _pct(c, captained)}
            for e, c in _ranked(captains, 5)
        ],
    }


def summarise_pooled(weeks: Sequence[ManagerGameweek]) -> dict[str, Any]:
    n = len(weeks)
    normal = [w for w in weeks if w.bucket in NORMAL_BUCKETS]
    buckets = Counter(w.bucket for w in weeks)
    return {
        "manager_gameweeks": n,
        "bucket_pct": {b: _pct(buckets[b], n) for b in WEEK_BUCKETS},
        "hit_pct": _pct(sum(1 for w in normal if w.hit_cost > 0), n),
        "avg_free_transfers": _mean(
            w.free_transfers for w in normal if w.free_transfers is not None
        ),
        "avg_free_transfers_when_moving_2plus": _mean(
            w.free_transfers
            for w in normal
            if w.free_transfers is not None and len(w.moves.pairs) >= 2
        ),
        "avg_points_net": _mean((w.points_net for w in weeks), 2),
        "timing": _timing(weeks),
    }


def chips_remaining(
    managers: Sequence[ManagerSeason], windows: Iterable[tuple[str, int, int]], at_gw: int
) -> dict[str, float]:
    """Share of managers who have not yet played each chip in the window covering ``at_gw``."""
    out: dict[str, float] = {}
    for name, start, stop in windows:
        if not start <= at_gw <= stop:
            continue
        unused = sum(
            1
            for m in managers
            if not any(n == name and start <= e <= stop for e, n in m.chips_played)
        )
        out[f"{name}:{start}-{stop}"] = _pct(unused, len(managers))
    return dict(sorted(out.items()))


def summarise_group(
    managers: Sequence[ManagerSeason],
    gameweeks: Sequence[int],
    context: GameContext,
    *,
    top_k: int = 10,
) -> dict[str, Any]:
    weeks = [w for m in managers for w in m.gameweeks]
    by_gw = {gw: [w for w in weeks if w.gw == gw] for gw in sorted(gameweeks)}
    return {
        "managers": len(managers),
        "free_transfer_rule_violations": sum(m.ft_violations for m in managers),
        "gameweeks": {
            str(gw): summarise_gameweek(rows, context.labels, top_k) for gw, rows in by_gw.items()
        },
        "pooled": summarise_pooled(weeks),
        "chips_remaining_pct": chips_remaining(managers, context.chip_windows, max(gameweeks)),
    }
