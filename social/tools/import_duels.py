"""Build preview-only, direction-aware portraits from transparent 2x2 PNG atlases.

Run from social/ with python -m tools.import_duels SHEET1 ... SHEET5.
For another GW17 sheet specify --codes TL TR BL BR after the sheet path.
An operator must visually check each cell against the named identity before use.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
from collections.abc import Sequence
from pathlib import Path

from comet_social import assets, demo
from comet_social.sources import Json

# Each row is TL, TR, BL, BR. These permanent player codes match the art brief.
GW17 = (
    (480455, 200834, 474120, 502500),
    (153133, 60307, 491279, 444102),
    (480457, 244851, 540324, 494595),
    (141746, 222531, 201666, 223094),
    (122806, 177815, 209400, 184029),
)
ALPHA_FLOOR = 64


def _split(projection: Sequence[int]) -> int:
    """Require a transparent gutter near the midpoint. Never divide a portrait."""
    mid = len(projection) // 2
    margin = max(1, len(projection) // 10)
    empty = [i for i in range(mid - margin, mid + margin) if not projection[i]]
    if not empty:
        raise ValueError("Atlas requires transparent gutters between cells")
    return min(empty, key=lambda i: abs(i - mid))


def _cells(png: bytes) -> list[tuple[tuple[int, int, int, int], bytes]]:
    sheet = assets._decode(png)
    # Remove near-invisible speckle before identifying gutters and tight bounds.
    alpha = sheet.getchannel("A").point([0 if i < ALPHA_FLOOR else i for i in range(256)])
    sheet.putalpha(alpha)
    x, y = map(_split, alpha.getprojection())
    cells = []
    for top, bottom in ((0, y), (y, sheet.height)):
        for left, right in ((0, x), (x, sheet.width)):
            cell = sheet.crop((left, top, right, bottom))
            bounds = cell.getbbox()
            if not bounds:
                raise ValueError("Atlas contains an empty cell")
            a, b, c, d = bounds
            if c - a < cell.width // 3 or d - b < cell.height // 3:
                raise ValueError("Check the portrait bounds in each atlas cell")
            region = (left + a, top + b, left + c, top + d)
            out = io.BytesIO()
            portrait = sheet.crop(region)
            portrait.info.clear()
            portrait.save(out, format="PNG")
            cells.append((region, out.getvalue()))
    return cells


def _players() -> dict[int, Json]:
    players: dict[int, Json] = {}
    for match in demo.sample():
        for side in ("home", "away"):
            team = match[side]
            for candidate in team["candidates"]:
                if candidate["team_code"] != team["team_code"]:
                    raise ValueError("Candidate is registered with another club")
                code = candidate["code"]
                player = dict(
                    player_code=code,
                    team_code=team["team_code"],
                    season=match["season"],
                    name=candidate["name"],
                    position=candidate["position"],
                )
                if players.setdefault(code, player) != player:
                    raise ValueError("Conflicting player metadata")
    return players


def build(sheets: Sequence[Path], codes: Sequence[Sequence[int]] = GW17) -> list[Json]:
    """Validate all inputs before writing, then atomically install the demo index."""
    if not sheets or len(sheets) != len(codes) or any(len(row) != 4 for row in codes):
        raise ValueError("Supply four player codes per atlas")
    players = _players()
    flat = [code for row in codes for code in row]
    if len(flat) != len(set(flat)) or any(code not in players for code in flat):
        raise ValueError("Use distinct GW17 candidate codes")
    rows = assets._rows(assets.DUELS)
    pending: dict[Path, bytes] = {}
    for sheet, mapping in zip(sheets, codes, strict=True):
        if sheet.stat().st_size > assets.MAX_BYTES:
            raise ValueError("Atlas exceeds PNG size limit")
        blob = sheet.read_bytes()
        source = hashlib.sha256(blob).hexdigest()
        for i, (code, (box, png)) in enumerate(zip(mapping, _cells(blob), strict=True)):
            sha = hashlib.sha256(png).hexdigest()
            prior = [r for r in rows if r["player_code"] == code]
            if prior and prior[-1]["sha256"] == sha and prior[-1]["source_sha256"] == source:
                target = assets.ROOT / prior[-1]["path"]
                if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest() != sha:
                    raise ValueError("Restore the original sample file before reimporting")
                continue
            version = len(prior) + 1
            path = f"duels/{code}.png" if version == 1 else f"duels/{code}-v{version}.png"
            target = assets.ROOT / path
            if target.exists() and target.read_bytes() != png:
                raise ValueError("A different sprite already exists at the destination")
            pending[target] = png
            rows.append(
                {
                    **players[code],
                    "id": f"sample-duel-{code}-v{version}-{sha}",
                    "kind": "portrait",
                    "status": "sample",
                    "pose": "duel",
                    "facing": "right" if i % 2 == 0 else "left",
                    "kit": "home",
                    "source": "AI-generated four-player pixel-art atlas",
                    "source_sha256": source,
                    "source_cell": ("TL", "TR", "BL", "BR")[i],
                    "alpha_floor": ALPHA_FLOOR,
                    "region": list(box),
                    "version": version,
                    "path": path,
                    "sha256": sha,
                    "verified_at": None,
                    "rights": "Illustrative preview only. Check likeness, club, kit and rights before private reimport.",
                }
            )
    for dest, content in pending.items():
        assets._write(dest, content)
    if pending:
        payload = {"schema": "comet.assets.v1", "assets": rows}
        assets._write(
            assets.DUELS, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode()
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sheets", nargs="+", type=Path)
    parser.add_argument(
        "--codes", type=int, nargs=4, action="append", metavar=("TL", "TR", "BL", "BR")
    )
    args = parser.parse_args()
    rows = build(args.sheets, args.codes or GW17)
    print(f"{len(rows)} sample portrait versions. No live assets changed.")


if __name__ == "__main__":
    main()
