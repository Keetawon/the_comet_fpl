"""Seed a private Matchday library with the 20 reviewed, unlettered hero poses."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from comet_social import assets
from comet_social.config import Settings
from comet_social.sources import Json
from comet_social.store import digest

# Canonical rows of the December 2026 contact sheet, in permanent player code order.
# A new pose, kit, mapping or image needs a new visual review. Never copy an entire
# sample registry into the private library or grant rights based on its metadata.
REVIEWED = "4697008812d59ec4b57f90cebdde29c44e91a8fe6e3d963ffbf86ca7ba57405a"


def _reviewed() -> list[Json]:
    latest = {r["player_code"]: r for r in assets._rows(assets.DUELS)}
    rows = [latest[code] for code in sorted(latest)]
    if digest(rows) != REVIEWED:
        raise ValueError("Hero set changed. Check the portrait sheet and mappings before import.")
    return rows


def install(state: Path, *, rights: str, verified: bool = False) -> int:
    """Validate the full set before committing any rows. Never undo a private decision."""
    registry = Settings(directory=state).registry
    prepared = []
    with TemporaryDirectory() as tmp:
        staging = Path(tmp) / "registry.json"
        for r in _reviewed():
            row = assets.register(
                staging,
                assets.read_png(None, r["id"]),
                kind="portrait",
                season=r["season"],
                team_code=r["team_code"],
                player_code=r["player_code"],
                name=r["name"],
                position=r["position"],
                kit=r["kit"],
                pose="duel",
                facing=r["facing"],
                source=f"{r['source']}, {r['source_sha256']} {r['source_cell']}, {r['id']}",
                rights=rights,
                verified=verified,
            )
            # This exact set was inspected for lettering, numbers and sponsor marks.
            prepared.append({**row, "mirror_safe": True, "review_sheet": REVIEWED})
        added = 0
        with assets._edit(registry) as rows:
            for row in prepared:
                if any(
                    existing.get("pose") == "duel"
                    and all(
                        existing.get(k) == row[k] for k in ("season", "team_code", "player_code")
                    )
                    for existing in rows
                ):
                    continue
                blob = assets.read_png(staging, row["id"])
                assets._write(registry.parent / row["path"], blob)
                rows.append(row)
                added += 1
    return added


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--rights", required=True, help="Usage basis for this private library")
    parser.add_argument(
        "--verified", action="store_true", help="Only after identity and usage review"
    )
    args = parser.parse_args()
    count = install(args.state, rights=args.rights, verified=args.verified)
    status = "verified" if args.verified else "pending"
    print(f"Added {count} {status} portraits. Existing reviews and publishing settings unchanged.")


if __name__ == "__main__":
    main()
