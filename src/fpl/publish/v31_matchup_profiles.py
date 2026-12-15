"""Descriptive EPL venue comparisons from one season of reciprocal, finalized results."""

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import fsum, isclose, isfinite
from statistics import fmean
from typing import Any

type TierKey = tuple[int, bool, str]
type Historical = Mapping[tuple[int, int, bool, str], str]
type Data = dict[str, Any]
type Index = dict[TierKey, list[Side]]

MEASURES = (
    "expected_goals",
    "shots_inside_box",
    "shots_outside_box",
    "touches_in_opposition_box",
    "penalty_area_entries",
)
_TIERS = ("weak", "normal", "strong")
_VENUES = {True: "home", False: "away"}
_UNITS = ("attack", "defence")


@dataclass(frozen=True)
class Side:
    fixture: int
    gw: int
    club: int
    opponent: int
    home: bool
    goals: int
    conceded: int
    measures: Mapping[str, float | None]


def _roster(clubs: Iterable[int]) -> list[int]:
    codes = list(clubs)
    if (
        len(codes) != 20
        or any(type(c) is not int or c <= 0 for c in codes)
        or len(set(codes)) != 20
    ):
        raise ValueError("expected twenty distinct permanent club codes")
    return sorted(codes)


def _count(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("expected nonnegative integer count")
    return value


def _number(value: Any) -> float:
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError("expected finite measurement")
    return float(value)


def _index(clubs: list[int], sides: Iterable[Side], historical: Historical) -> Index:
    fixtures: dict[int, list[Side]] = defaultdict(list)
    rows: Index = {(c, h, u): [] for c in clubs for h in _VENUES for u in _UNITS}
    seen: set[tuple[int, int, bool]] = set()
    valid_keys: set[tuple[int, int, bool, str]] = set()
    for s in sides:
        identity = (s.club, s.opponent, s.home)
        if (
            not _count(s.fixture)
            or not 1 <= _count(s.gw) <= 38
            or type(s.home) is not bool
            or _count(s.club) not in clubs
            or _count(s.opponent) not in clubs
            or s.club == s.opponent
            or identity in seen
        ):
            raise ValueError("invalid or duplicate fixture identity")
        seen.add(identity)
        _count(s.goals)
        _count(s.conceded)
        if not isinstance(s.measures, Mapping) or not s.measures.keys() <= set(MEASURES):
            raise ValueError("unknown measures")
        for name, value in s.measures.items():
            if value is not None:
                number = _number(value)
                if number < 0 or (name != "expected_goals" and not number.is_integer()):
                    raise ValueError("invalid attacking measure")
        fixtures[s.fixture].append(s)
        # Both views use this attacker's observations, including any measured zeroes.
        rows[s.club, s.home, "attack"].append(s)
        rows[s.opponent, not s.home, "defence"].append(s)
        valid_keys.update((s.fixture, s.club, s.home, u) for u in _UNITS)
    for pair in fixtures.values():
        if len(pair) != 2:
            raise ValueError("expected exactly two fixture sides")
        a, b = pair
        if (a.club, a.opponent, a.home, a.gw, a.goals, a.conceded) != (
            b.opponent,
            b.club,
            not b.home,
            b.gw,
            b.conceded,
            b.goals,
        ):
            raise ValueError("contradictory fixture sides")
    for key, tier in historical.items():
        if (
            key not in valid_keys
            or type(key[0]) is not int
            or type(key[1]) is not int
            or type(key[2]) is not bool
            or tier not in _TIERS
        ):
            raise ValueError("invalid historical opponent classification")
    return rows


def _ranks(totals: Mapping[TierKey, tuple[int, int]]) -> dict[TierKey, tuple[float, str]]:
    result = {}
    for home in _VENUES:
        for unit in _UNITS:
            group = {k: v for k, v in totals.items() if k[1:] == (home, unit)}
            if any(games < 3 for games, _ in group.values()):
                continue
            sign = -1 if unit == "attack" else 1
            rates = {k: Fraction(sign * goals, games) for k, (games, goals) in group.items()}
            ordered = sorted(rates.values())
            for key, rate in rates.items():
                rank = ordered.index(rate) + (ordered.count(rate) + 1) / 2
                result[key] = (rank, "strong" if rank <= 7 else "weak" if rank >= 14 else "normal")
    return result


def _totals(index: Index) -> dict[TierKey, tuple[int, int]]:
    return {k: (len(rows), sum(s.goals for s in rows)) for k, rows in index.items()}


def tier_labels(clubs: Iterable[int], sides: Iterable[Side]) -> dict[TierKey, str]:
    """Call separately for each historical deadline using only then-known results."""
    ranks = _ranks(_totals(_index(_roster(clubs), sides, {})))
    return {k: tier for k, (_, tier) in ranks.items()}


def _opposing(s: Side, unit: str) -> TierKey:
    if unit == "attack":
        return (s.opponent, not s.home, "defence")
    return (s.club, s.home, "attack")


def _summary(values: list[float]) -> Data:
    return {"mean": fmean(values) if values else None, "measured": len(values)}


def _measure(
    name: str, rows: list[Side], opponents: list[TierKey], labels: list[str], index: Index
) -> Data:
    values = []
    splits: dict[str, list[float]] = {tier: [] for tier in _TIERS}
    gaps = []
    references = 0
    for s, key, label in zip(rows, opponents, labels, strict=True):
        value = s.measures.get(name)
        if value is None:
            continue
        values.append(value)
        if label in splits:
            splits[label].append(value)
        peers = [
            v
            for other in index[key]
            if other.fixture != s.fixture and (v := other.measures.get(name)) is not None
        ]
        if peers:
            gaps.append(value - fmean(peers))
            references += len(peers)
    return {
        **_summary(values),
        "paired": len(gaps),
        "references": references,
        "peer_gap": fmean(gaps) if gaps else None,
        "by_tier": {tier: _summary(split) for tier, split in splits.items()},
    }


def venue_profiles(
    clubs: Iterable[int], sides: Iterable[Side], historical: Historical
) -> dict[int, Data]:
    """Give each measured match one vote, regardless of the number of comparables."""
    codes = _roster(clubs)
    index = _index(codes, sides, historical)
    totals = _totals(index)
    ranks = _ranks(totals)
    result: dict[int, Data] = {c: {"home": {}, "away": {}} for c in codes}
    for key, rows in index.items():
        club, home, unit = key
        opponents = [_opposing(s, unit) for s in rows]
        labels = [
            historical.get((s.fixture, *opp), "unclassified")
            for s, opp in zip(rows, opponents, strict=True)
        ]
        rank, tier = ranks.get(key, (None, None))
        games, goals = totals[key]
        result[club][_VENUES[home]][unit] = {
            "games": games,
            "goals": goals,
            "rank": rank,
            "tier": tier,
            "groups": {t: labels.count(t) for t in (*_TIERS, "unclassified")},
            "measures": {name: _measure(name, rows, opponents, labels, index) for name in MEASURES},
        }
    return result


def _fields(record: Any, *keys: str) -> None:
    if not isinstance(record, dict) or record.keys() != set(keys):
        raise ValueError("unexpected venue profile fields")


def _support(row: Data, limit: int, name: str) -> tuple[int, float]:
    n = _count(row["measured"])
    if n > limit or (row["mean"] is None) != (n == 0):
        raise ValueError("mean and support disagree")
    total = _number(row["mean"]) * n if n else 0.0
    if (
        not isfinite(total)
        or total < 0
        or (name != "expected_goals" and not isclose(total, round(total), abs_tol=1e-10, rel_tol=0))
    ):
        raise ValueError("invalid measured total")
    return n, total


def _check_measure(m: Data, groups: Data, games: int, name: str) -> None:
    _fields(m, "mean", "measured", "paired", "references", "peer_gap", "by_tier")
    measured, total = _support(m, games, name)
    paired = _count(m["paired"])
    refs = _count(m["references"])
    if (
        paired > measured
        or not paired <= refs <= 18 * paired
        or (m["peer_gap"] is None) != (paired == 0)
    ):
        raise ValueError("inconsistent peer counts")
    if paired and _number(m["peer_gap"]) * paired > total + 1e-10:
        raise ValueError("impossible peer gap")
    _fields(m["by_tier"], *_TIERS)
    classified = 0
    subtotal = 0.0
    for t, split in m["by_tier"].items():
        _fields(split, "mean", "measured")
        n, value = _support(split, groups[t], name)
        classified += n
        subtotal += value
    if (
        not 0 <= measured - classified <= groups["unclassified"]
        or subtotal > total + 1e-10
        or (classified == measured and not isclose(subtotal, total, abs_tol=1e-10))
    ):
        raise ValueError("tier splits disagree with total")


def _reconcile(rows: list[Data], opposite: list[Data]) -> None:
    for field in ("games", "goals"):
        if sum(r[field] for r in rows) != sum(r[field] for r in opposite):
            raise ValueError("opposing venue totals disagree")
    for name in MEASURES:
        metrics = [r["measures"][name] for r in rows]
        peers = [r["measures"][name] for r in opposite]
        counts = [m["measured"] for m in peers]
        # Each opposite unit with n observations supplies n*(n-1) references.
        if (
            sum(m["measured"] for m in metrics) != sum(counts)
            or sum(m["paired"] for m in metrics) != sum(n for n in counts if n > 1)
            or sum(m["references"] for m in metrics) != sum(n * (n - 1) for n in counts)
        ):
            raise ValueError("opposing measurement counts disagree")
        # Both lists use the same club order. Each eligible opponent can occur once.
        for i, metric in enumerate(metrics):
            paired = metric["paired"]
            if not paired:
                continue
            eligible = sorted(n - 1 for j, n in enumerate(counts) if j != i and n > 1)
            if paired > len(eligible) or not (
                sum(eligible[:paired]) <= metric["references"] <= sum(eligible[-paired:])
            ):
                raise ValueError("impossible same-opponent reference counts")

        def total(group: list[Data]) -> float:
            return fsum(m["measured"] * m["mean"] for m in group if m["measured"])

        if not isclose(total(metrics), total(peers), abs_tol=1e-10):
            raise ValueError("opposing measurements disagree")
        # Within any same-opponent group the leave-one-out differences sum to zero.
        if not isclose(
            fsum(m["paired"] * m["peer_gap"] for m in metrics if m["paired"]), 0, abs_tol=1e-10
        ):
            raise ValueError("unbalanced peer differences")


def validate_profiles(profiles: Mapping[int, Data]) -> None:
    """Reconcile the serialized league independently of the source fixture index."""
    units: dict[TierKey, Data] = {}
    totals = {}
    for club in _roster(profiles):
        profile = profiles[club]
        _fields(profile, "home", "away")
        for home, venue in _VENUES.items():
            _fields(profile[venue], *_UNITS)
            for unit, r in profile[venue].items():
                _fields(r, "games", "goals", "rank", "tier", "groups", "measures")
                games, goals = _count(r["games"]), _count(r["goals"])
                groups = r["groups"]
                _fields(groups, *_TIERS, "unclassified")
                if (
                    games > 19
                    or (not games and goals)
                    or sum(_count(v) for v in groups.values()) != games
                ):
                    raise ValueError("invalid venue totals")
                _fields(r["measures"], *MEASURES)
                for name, m in r["measures"].items():
                    _check_measure(m, groups, games, name)
                units[club, home, unit] = r
                totals[club, home, unit] = (games, goals)
    ranks = _ranks(totals)
    for key, row in units.items():
        if row["rank"] is not None:
            _number(row["rank"])
        if (row["rank"], row["tier"]) != ranks.get(key, (None, None)):
            raise ValueError("incorrect league rank or tier")
    for home in _VENUES:
        attack = [units[c, home, "attack"] for c in profiles]
        defence = [units[c, not home, "defence"] for c in profiles]
        if any(
            units[c, home, "attack"]["games"] != units[c, home, "defence"]["games"]
            for c in profiles
        ):
            raise ValueError("attack and defence game counts disagree")
        _reconcile(attack, defence)
        _reconcile(defence, attack)
