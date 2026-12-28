"""Package the GW17 illustrated samples for offline likeness and kit review."""

import argparse
import json
from pathlib import Path

from comet_social import assets, demo, poster, render


def export(out: Path) -> None:
    """Copy only bundled samples. Never inspect private state or modify a registry."""
    rows = assets.catalog()
    players = {
        r["player_code"]: r for r in rows if r.get("pose") == "duel" and r["status"] == "sample"
    }
    matches = demo.sample()
    sheet = render.Card(1690, "classic", None, True)
    sheet.image(render._comet(), 77, 51)
    sheet.text("MATCHDAY", 137, 50, 490, 68, 60, sheet.gold, align="left")
    sheet.text("GW17   /   2026–27", 1042, 48, 420, 50, 40, align="right")
    sheet.text(
        "AI portrait review   •   Historical examples only   •   Check likeness, kit and rights",
        540,
        109,
        1008,
        43,
        29,
        render.SKY,
        weight="Regular",
    )
    selected = []
    for i, match in enumerate(matches):
        for k, key in enumerate(("home", "away")):
            team = match[key]
            row = next(
                (players[p["code"]] for p in team["candidates"] if p["code"] in players), None
            )
            if (
                not row
                or Path(row["path"]).parent != Path("duels")
                or row["team_code"] != team["team_code"]
                or row["season"] != match["season"]
                or row["facing"] != ("right" if k == 0 else "left")
            ):
                raise ValueError("Check the current GW17 sample assignments before exporting")
            selected.append(row)
            x = 149 + 254 * k + 528 * (i % 2)
            y = 147 + 307 * (i // 2)
            sheet.draw.rectangle((x - 124, y, x + 124, y + 293), sheet.table)
            sheet.draw.rectangle((x - 124, y, x + 124, y + 6), poster.colours(match)[k])
            sheet.art(row, x, y + 207, 245, 197)
            sheet.draw.rectangle((x - 124, y + 207, x + 124, y + 293), render.BLACK)
            sheet.text(row["name"], x, y + 232, 233, 40, 34)
            sheet.text(
                f"{team['short_name']}  •  {row['position']}  •  {row['player_code']}",
                x,
                y + 272,
                238,
                30,
                24,
                sheet.cyan,
            )
    out.mkdir(exist_ok=False, parents=True)
    (out / "duels").mkdir()
    for row in selected:
        (out / row["path"]).write_bytes(assets.read_png(None, row["id"]))
    (out / "duels.json").write_text(
        json.dumps({"schema": "comet.assets.v1", "assets": selected}, ensure_ascii=False, indent=2),
        "utf-8",
    )
    sheet.im.convert("RGB").save(out / "review.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    export(parser.parse_args().output)
