"""Standalone review sheets for historical and upcoming match posters."""

from html import escape
from pathlib import Path

from PIL import Image

HEAD = """<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>THE COMET FPL · Pixel match posters</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#050f29;color:#f5f8ff;font:16px/1.5 system-ui,sans-serif}
main{max-width:1220px;padding:30px clamp(14px,3vw,52px);margin:auto}
h1,h2{line-height:1.08;letter-spacing:-.04em;margin:.35em 0}
h1{font-size:clamp(38px,6vw,80px)}
h1 span,b{color:#ffda35}h2{font-size:clamp(27px,3vw,38px)}
a{color:#5cf1ff;text-underline-offset:.2em}
nav{display:flex;flex-wrap:wrap;gap:10px 22px;margin:24px 0}
article{border-top:1px solid #3c5582;padding:30px 0 48px}
section{display:grid;grid-template-columns:1fr 1fr;gap:32px;margin-top:24px}
img{display:block;width:100%;height:auto}
small{display:block;color:#b5c9e8;margin:12px 0}
p{white-space:pre-wrap;overflow-wrap:anywhere;font:17px/1.65 Tahoma,system-ui,sans-serif;margin-top:0}
aside{display:grid;grid-template-columns:repeat(2,1fr);gap:18px;align-items:start;margin-top:18px}
@media(max-width:780px){section{grid-template-columns:1fr}p{font-size:16px}}
@media(max-width:540px){aside{grid-template-columns:1fr}nav{margin:16px 0}article{padding:18px 0}}
</style>
<main id="top">"""

REPLAY_LINKS = """
<nav><a href="calendar.csv">Editorial calendar</a>
<a href="album-study.png">Five-photo feed mockup</a>
<a href="mock-results.json">Simulated approvals, delivery and recovery</a></nav>
"""


def _album_study(out: Path, files: list[str]) -> None:
    """A possible Facebook thumbnail layout, never part of a publishing job."""
    if len(files) != 5:
        raise ValueError("The GW17 album study needs one cover and four fixtures")
    sheet = Image.new("RGB", (1080, 900), "white")
    for i, filename in enumerate(files):
        side, col, top = (540, i, 0) if i < 2 else (360, i - 2, 540)
        with Image.open(out / "album" / filename) as im:
            tile = im.resize((side - 4, side - 4), Image.Resampling.LANCZOS)
        sheet.paste(tile, (side * col + 2, top + 2))
    sheet.save(out / "album-study.png")


def write_gallery(
    out: Path,
    entries: list[tuple[str, str, list[str], str]],
    *,
    upcoming: int | None = None,
    notes: tuple[str, ...] = (),
) -> None:
    if upcoming is None:
        entries.sort(key=lambda row: {"168": 0, "169": 1, "album": 2}.get(row[0], 3))
        title = "HISTORICAL REPLAY · GW17"
        notes = ("26–28 December 2026 · Bangkok time · Dry run only · Sample artwork",)
        menu = REPLAY_LINKS
    else:
        title = f"GW{upcoming} · PREVIEW ONLY"
        menu = '<nav><a href="calendar.csv">Proposed calendar</a><a href="report.json">Source checks</a></nav>'
    head = (
        HEAD + f"<b>★ THE COMET FPL &nbsp; / &nbsp; {title}</b>"
        "<h1>MATCH<span>DAY</span></h1>"
        + "".join(f"<div>{escape(line)}</div>" for line in notes)
        + menu
    )
    nav = []
    sections = []
    for group, title, files, due in entries:
        label = escape(title)
        if upcoming is None and group == "album":
            label = "Matchday album"
            _album_study(out, files)
        nav.append(f'<a href="#g{group}">{label}</a>')
        caption = escape((out / group / "caption.txt").read_text("utf-8"))
        links = []
        for filename in files:
            path = f"{group}/{filename}"
            links.append(
                f'<a href="{path}"><img loading="lazy" alt="{label} · {filename}" src="{path}"></a>'
            )
        extras = ""
        if upcoming is None and group == "168":
            extras = '<nav><a href="168/story.png">Story with a fact</a><a href="168/stats.png">Full comparison</a><a href="168/players.png">FPL spotlight</a></nav>'
        if upcoming is None and group == "album":
            extras = '<nav><a href="album-study.png">View a possible 2 + 3 grid</a><a href="badge-fallback.png">First fixture with club art only</a></nav><small>Facebook can change the crop and number of visible photos. Both studies are for review only.</small>'
        pictures = links[0]
        if len(links) > 1:
            pictures += f"<aside>{''.join(links[1:])}</aside>"
        when = f"Planned for {due} ICT" if upcoming is None else due
        count = "1 image" if len(files) == 1 else f"{len(files)} images"
        sections.append(f"""<article id="g{group}"><h2>{label}</h2>
<small>{escape(when)} · {count} · Tap to view full size</small>
<section><div>{pictures}{extras}</div><div><p lang="th">{caption}</p>
<nav><a href="{group}/caption.txt">Caption</a><a href="{group}/evidence.json">Evidence</a>
<a href="#top">Back to top ↑</a></nav></div></section></article>""")
    (out / "index.html").write_text(
        head + "<nav>" + "".join(nav) + "</nav>" + "".join(sections) + "</main></html>", "utf-8"
    )
