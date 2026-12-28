"""Private, versioned PNG library. Bundled sample art is preview-only."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

from PIL import Image, UnidentifiedImageError

if TYPE_CHECKING:
    from PIL.PngImagePlugin import PngImageFile

    from .sources import Json

ROOT = Path(__file__).resolve().parents[1] / "assets"
SAMPLES = ROOT / "examples.json"
DUELS = ROOT / "duels.json"
KINDS = ("portrait", "shirt", "badge", "stadium", "icon", "decoration")
POSITIONS = ("GK", "DEF", "MID", "FWD")
MAX_BYTES = 8_000_000


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _rows(path: Path | None) -> list[Json]:
    if not path or not path.exists():
        return []
    data = json.loads(path.read_bytes())
    if data.get("schema") != "comet.assets.v1" or not isinstance(data.get("assets"), list):
        raise ValueError("Unsupported asset registry")
    return cast("list[Json]", data["assets"])


def catalog(registry: Path | None = None) -> list[Json]:
    """Newest private rows first, followed by the read-only demo inventory."""
    return list(reversed(_rows(registry))) + [
        {**row, "status": "sample"} for source in (SAMPLES, DUELS) for row in _rows(source)
    ]


def _write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


@contextmanager
def _edit(registry: Path) -> Iterator[list[Json]]:
    if registry.resolve() in (SAMPLES.resolve(), DUELS.resolve()):
        raise ValueError("Use a private registry for new artwork")
    registry.parent.mkdir(parents=True, exist_ok=True)
    lock = registry.with_suffix(".lock")
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("Asset registry is busy") from exc
    try:
        rows = _rows(registry)
        yield rows
        payload = {"schema": "comet.assets.v1", "assets": rows}
        _write(registry, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode())
    finally:
        lock.unlink(missing_ok=True)


def _decode(png: bytes) -> Image.Image:
    if not 0 < len(png) <= MAX_BYTES:
        raise ValueError("PNG file outside size limits")
    try:
        with Image.open(io.BytesIO(png), formats=["PNG"]) as source:
            original = cast("PngImageFile", source)
            if original.width * original.height > 8_000_000 or original.n_frames != 1:
                raise ValueError("Require one static PNG up to 8 megapixels")
            rgba = original.convert("RGBA")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ValueError("Invalid PNG") from exc
    if not rgba.getbbox():
        raise ValueError("Empty artwork")
    return rgba


def sprite(png: bytes, box: tuple[int, int, int, int] | None = None) -> bytes:
    """Extract a manually identified sprite. Half-open pixel coordinates, no OCR."""
    image = _decode(png)
    if box is not None:
        x, y, x2, y2 = box
        if not (0 <= x < x2 <= image.width and 0 <= y < y2 <= image.height):
            raise ValueError("Sprite outside source image")
        image = image.crop(box)
        if not (bbox := image.getbbox()):
            raise ValueError("Empty sprite")
        image = image.crop(bbox)
    image.info.clear()
    out = io.BytesIO()
    image.save(out, "PNG")
    if out.tell() > MAX_BYTES:
        raise ValueError("PNG exceeds storage limit")
    return out.getvalue()


def register(
    registry: Path,
    png: bytes,
    *,
    kind: str,
    season: str,
    team_code: int,
    player_code: int | None = None,
    name: str = "",
    position: str = "",
    kit: str = "home",
    pose: str = "front",
    facing: str = "front",
    source: str,
    rights: str,
    verified: bool = False,
) -> Json:
    """Import into private storage. A replacement does not overwrite prior bytes."""
    if kind not in KINDS or kit not in {"home", "away", "any", "gk"}:
        raise ValueError("Unsupported asset kind or kit")
    if (pose, facing) != ("front", "front") and not (
        kind == "portrait" and pose == "duel" and facing in ("left", "right")
    ):
        raise ValueError("Only duel portraits accept a left or right facing")
    if not re.fullmatch(r"\d{4}-\d{2}", season) or type(team_code) is not int or team_code < 1:
        raise ValueError("Specify season and permanent club code")
    if kind == "portrait":
        if (
            type(player_code) is not int
            or player_code < 1
            or not name.strip()
            or position not in POSITIONS
        ):
            raise ValueError("Portrait needs permanent player code, name and position")
    elif player_code is not None:
        raise ValueError("Player IDs belong only to portraits")
    if not source.strip() or not rights.strip() or type(verified) is not bool:
        raise ValueError("Specify source, rights and review status")
    if any(len(s) > 512 for s in (name, source, rights)):
        raise ValueError("Asset metadata too long")
    data = sprite(png)
    sha = hashlib.sha256(data).hexdigest()
    key: Json = dict(
        kind=kind, season=season, team_code=team_code, player_code=player_code, kit=kit
    )
    if kind == "portrait":
        key.update(pose=pose, facing=facing)
    with _edit(registry) as rows:
        # Portraits imported before the direction field are front views.
        prior = [r for r in rows if all(r.get(k, "front") == v for k, v in key.items())]
        version = len(prior) + 1
        uid = hashlib.sha256(json.dumps([key, version, sha], sort_keys=True).encode()).hexdigest()
        row: Json = dict(
            **key,
            id=uid,
            version=version,
            sha256=sha,
            path=f"library/{sha}.png",
            name=name,
            position=position,
            source=source,
            rights=rights,
            status="verified" if verified else "pending",
            verified_at=_now() if verified else None,
            imported_at=_now(),
        )
        _write(registry.parent / row["path"], data)
        rows.append(row)
    return row


def review(registry: Path, asset_id: str, *, verified: bool) -> Json:
    if type(verified) is not bool:
        raise ValueError("Specify a boolean review decision")
    with _edit(registry) as rows:
        row = next((item for item in rows if item["id"] == asset_id), None)
        if not row:
            raise ValueError("Unknown private asset")
        row["status"] = "verified" if verified else "rejected"
        row["verified_at"] = _now() if verified else None
        row.setdefault("reviews", []).append({"at": _now(), "status": row["status"]})
    return row


def read_png(registry: Path | None, asset_id: str) -> bytes:
    row = next((r for r in catalog(registry) if r["id"] == asset_id), None)
    if not row:
        raise ValueError("Unknown asset")
    root = ROOT if row["status"] == "sample" or not registry else registry.parent
    target: Path = (root / row["path"]).resolve()
    if not target.is_relative_to(root.resolve()) or target.suffix != ".png":
        raise ValueError("Asset outside registry")
    if target.stat().st_size > MAX_BYTES:
        raise ValueError("Oversize asset")
    data = target.read_bytes()
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        raise ValueError("Asset hash changed")
    return data


def resolve(
    registry: Path | None,
    season: str,
    team_code: int,
    player: Json | None = None,
    *,
    home: bool = True,
    demo: bool = False,
    kind: str | None = None,
    pose: str = "front",
) -> Json | None:
    """Choose only current-club art. No display name joins or previous seasons."""
    if pose not in ("front", "duel"):
        raise ValueError("Unsupported pose")
    rows = [
        r
        for r in catalog(registry)
        if r["season"] == season
        and r["team_code"] == team_code
        and (r["status"] == "verified" or (demo and r["status"] == "sample"))
    ]
    kit = "gk" if player and player.get("position") == "GK" else "home" if home else "away"
    if pose == "duel":
        # Keep approved private portraits ahead of samples even in historical replays.
        direction = "right" if home else "left"
        rows.sort(
            key=lambda r: (
                r["status"] == "sample",
                r.get("pose") != "duel",
                r.get("facing") != direction,
                -r["version"] if r["status"] == "sample" else 0,
            )
        )
    for requested in [kind] if kind else ["portrait", "shirt", "badge"]:
        for row in rows:
            if row["kind"] != requested:
                continue
            if requested == "portrait" and (
                not player
                or player.get("code") != row["player_code"]
                or player.get("team_code", team_code) != team_code
                or player.get("position") != row["position"]
                or (
                    row.get("pose", "front") != "front"
                    and not (
                        pose == row.get("pose") == "duel" and row.get("facing") in ("left", "right")
                    )
                )
            ):
                continue
            if requested == "shirt" and row["kit"] not in {kit, "any"}:
                continue
            return row
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Import a PNG or a labelled atlas region")
    parser.add_argument("registry", type=Path)
    parser.add_argument("file", type=Path)
    parser.add_argument("--box", type=int, nargs=4)
    parser.add_argument("--kind", choices=KINDS, required=True)
    parser.add_argument("--season", required=True)
    parser.add_argument("--team-code", required=True, type=int)
    parser.add_argument("--player-code", type=int)
    parser.add_argument("--name", default="")
    parser.add_argument("--position", default="")
    parser.add_argument("--kit", default="home")
    parser.add_argument("--pose", default="front", choices=["front", "duel"])
    parser.add_argument("--facing", default="front", choices=["front", "left", "right"])
    parser.add_argument("--source", required=True)
    parser.add_argument("--rights", required=True)
    parser.add_argument("--verified", action="store_true")
    params = vars(parser.parse_args())
    data = params.pop("file").read_bytes()
    box = params.pop("box")
    row = register(png=sprite(data, tuple(box)) if box else data, **params)
    print(json.dumps(row))


if __name__ == "__main__":
    main()
