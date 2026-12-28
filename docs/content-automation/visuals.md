# Matchday artwork, graphics and asset review

[Poster renderer](../../social/comet_social/poster.py) ·
[Shared renderer](../../social/comet_social/render.py) ·
[Library](../../social/comet_social/assets.py) ·
[Palettes](../../social/assets/themes/palettes.json) ·
[Club colours](../../social/assets/themes/clubs.json) ·
[Original samples](../../social/assets/examples.json) ·
[Generated cutouts](../../social/assets/duels.json) ·
[Album research](album-formats.md)

**Matchday poster** places two opposing portraits over full-bleed pixel
art in both clubs' colours. Warm flames and cool electrical effects or
stadium lightning frame the players. The artwork extends behind the
statistics at the bottom. Each club's recent league results sit above its
average xG and xGC. The renderer draws the result letters, numbers,
wordmark, club identities and kickoff locally. Commission reusable assets
separately using the English prompts at the end of this guide.

## Approved Matchday design

On 28 December 2026 the Page owner approved the GW18 visual direction.
Use the ten fixture posters and three album covers in the GW18 review
pack as the design reference. Keep the head-to-head pixel portraits,
club-coloured lighting and bottom overlay with five league results
from oldest to newest above per-match xG and xGC.

The reviewed archive is `exports/Comet-GW18-Review.zip` with SHA-256
`1b18ad89f7316fa1076a4de3287076913c42e3c6773de3b3368549f0f3fcd633`.
This approval covers the visual design only. Artwork rights, current
match data and approval to publish remain separate checks. The review
pack stays in dry run.

For a local comparison, open `exports/Comet-Matchday-Form/index.html` or
[regenerate the GW17 gallery](README.md#review-it-locally). Compare the
Manchester United–Forest poster, where the clubs share a primary colour,
with Newcastle–Manchester City. The stadium keeps the home team's first
colour and tries the away team's alternate when the two primary colours
clash. The lighting leaves shirt artwork unchanged. Check the silhouettes,
shirt contrast and legibility at phone width before approving a version.

## From the examples to a reusable library

The six supplied PNGs include an illustrated captain card, two labelled
leaderboards, two portrait sheets and a 20-club badge sheet. The leaderboards
provide names for the first three and the first six portraits respectively.
Only these nine labelled portraits were mapped. The other six faces have no
verified name in the examples. The club sheet was checked against the 20
permanent team codes for 2026–27. Each imported sample retains its sheet name,
source SHA-256, exact crop coordinates, extracted file hash, season and identity.
The examples supply artwork only. Their prices, claims and predictions are
never read into the statistics.

Eight AI-generated four-player sheets supply 32 transparent
[head-to-head cutouts](../../social/assets/duels/). The first set covers
one player per club in the historical GW17 replay. Twelve players also
have an over-the-shoulder pose. The review sheet shows the latest version
of each of the 20 players. [`duels.json`](../../social/assets/duels.json) binds
each PNG to its source hash, cell, crop, image hash, season, club, player,
position, pose and direction. These are illustrative likenesses. The demo
preselects the first eligible candidate with matching portrait art on each
side. This is a display choice and has no effect on forecast rankings.

Sample images are **preview only**. They appear in the labelled historical replay and upcoming draft gallery. The demo inventory has no authority to grant usage rights
and cannot be promoted by clicking Verify. To use licensed assets for real
posts, import them separately into private storage and confirm the mapping,
season, kit, fidelity and rights. Check any depiction of club insignia against
the original and confirm the right to use it. Retire incorrect or superseded
versions in Content Studio.

## Private asset workflow

For missing portraits, open **Assets → Verified portraits → Missing**.
**Copy pose prompt** fills the [English cutout prompt](#english-prompts-for-new-assets)
with the player name, club, season and viewing direction for the fixture.
Choose **home** for a player looking right or **away** for a player looking
left. Both buttons appear if a player has upcoming fixtures on both sides.
If clipboard access is unavailable, Studio selects the text for manual copying.
Review the name and supply your own approved reference when creating the
artwork. This control only prepares text locally. It makes no external
request and grants no approval.

1. Open **Assets** in the authenticated Studio. Verify the permanent club and
   player codes against the current fixture, including position and season.
   FPL element IDs are season-scoped. Do not use them in this registry.
2. Upload a single transparent PNG, at most 8 MB and eight million pixels,
   with a source reference and licence or rights record. Leave credentials,
   private URLs and local file paths out of these fields. Use `portrait`,
   `shirt`, `badge`, `stadium`, `icon` or `decoration`. Portraits require
   a name, permanent player code and GK, DEF, MID or FWD position. The last
   three asset types are available for curation and future templates.
   Choose **Front** for a conventional portrait or **Head-to-head** for
   a duel. For a duel, set **Facing in image** to the direction the player
   looks from the viewer's perspective. A home player on the left ideally
   looks right. The away player on the right ideally looks left.
3. Inspect the actual pixels. Reject an incorrect colourway, badge, shirt or
   subject. Check the right to publish on the Page, then verify the exact
   asset in Studio. This records the current UTC verification time.
4. Regenerate and inspect the draft. Its rendered bytes and existing approval
   remain tied to one exact revision. An asset registry change can require
   reapproval on the next pass. Previous drafts retain their own images.

Each deployment keeps its own `$CONTENT_STATE/assets/registry.json` and a
private `library/<sha256>.png` next to it. Back these up with the social
database. Upload and review serialize through `registry.lock` and an atomic
registry replacement. If the process stops mid-write, inspect the lock and
stop all writers before removing a stale lock. An unreferenced blob cannot
be selected. A hash mismatch stops generation. Restore original bytes from
backup or retire the damaged asset.

The selection order is a verified player portrait for the exact club,
season, player code and position, a verified shirt for that club and
home/away/GK context, a verified badge, then a neutral club monogram.
Portraits represent club identity and can show the club's home shirt at an
away match. They never claim a matchday kit or confirmed lineup. Shirt-only
fallbacks support `any` for deliberately generic artwork. A transferred
player requires a new portrait in their current colours.

In **Featured players**, **Automatic** searches each club's ranked featured
list (up to three players) and uses the first eligible player with matching
portrait art. A manual choice pins one player. When that portrait is
unavailable, the club artwork fallback applies even if another player's
portrait is available. Regenerate to see the result.

For the same player and club, poster rendering favours a duel pose facing
inward. Only demo samples may be mirrored. Supply both directions for a
private portrait if you need it to face inward at home and away. Portraits
without direction metadata count as front views. The analytical layouts
use front portraits. For each requested player, the resolver prefers
verified private work to demo samples. Artwork never approves a content
revision.

### Import a single asset or a sprite region

Run commands from `social/` in the same environment as Studio. The example
uses a hypothetical rights-cleared atlas with a first cell 724 pixels square.
Provide the real source and licence reference for the file before use.

```powershell
uv run python -m comet_social.assets "$env:CONTENT_STATE/assets/registry.json" .\atlas.png `
  --kind portrait --season 2026-27 --team-code 1 --player-code 141746 `
  --name "B.Fernandes" --position MID --kit home --box 0 0 724 724 `
  --pose duel --facing right `
  --source "Art department, sheet A" --rights "Internal review pending"
```

Box coordinates are left, top, right and bottom in source pixels, with the
right and bottom edges excluded. Transparent borders are trimmed on sprite
extraction. Omit `--box` to preserve a standalone PNG. A duel requires
`--facing left` or `--facing right`. Omit both pose and facing for a
standard front view. The CLI creates a pending row by default.
Use `--verified` only after completing the rights
and identity review yourself.

## Rendering and quality checks

| Layout | Default use |
|---|---|
| `poster` | Default. One 1080 × 1350 Matchday poster or a square schedule cover followed by one 1080 × 1080 poster per match |
| `single` | Full analysis at 1080 × 1350, two featured names, fixture xP, goal means, clean-sheet chances, form and the chosen insight |
| `stats` | Additional measured per-match rates when space permits |
| `spotlight` | Up to three eligible players per club, prices, ownership and fixture xP |
| `cover` | 1080 × 1080 album schedule with Bangkok dates and kickoff times |
| `session` | Multiple fixtures with projected goal means if row height permits |

Read the [league form and averages](data.md#poster-averages) under each
team from left to right. The oldest result comes first on both sides.
`W` means win, `D` draw and `L` loss. Check that the letters and the two
averages below them stay legible over the artwork at phone width. A short
season shows its actual sample. Incomplete xG or xGC coverage on either
side omits the averages for that fixture. The vertical Story graphic and
the Thai Storytelling caption can each include a short verified fact.

In the demo album, `album/cover.png` and the four fixture tiles are all
1080 × 1080. The gallery's `album-study.png` models two images above three
for a composition check. It stays out of the publishing queue. Feed crops
and arrangements vary, so check each tile independently.

The renderer accepts portrait or square `size=(width, height)`. Width starts
at 720, height is at most 4096 and the maximum height-to-width ratio is 2.
For Story graphics use `(1080, 1920)`. Square fixture posters retain form
and measured averages. Fixtures grouped across Bangkok midnight receive
dates per row. In analytical layouts, unmeasured figures use a dash or the
entire unavailable row disappears.
The xG and xGC comparisons require each respective measurement to cover the
stated sample. Forecast means are labelled separately from observed xG.

The five bundled palettes are `classic`, `daydream`, `night`, `christmas` and
`new_year`. Add a new key to the palette JSON with the same fields as an
existing theme. The tint uses an 8-bit alpha value. Re-render all sizes to
check contrast after changes.

Kanit uses the bundled [SIL Open Font License](../../social/assets/fonts/OFL.txt).
Pillow must report RAQM support. On Windows, after `uv sync --frozen`,
run `uv run --no-project --with zstandard python tools/windows_shaping.py`.
The Linux image supplies FriBidi. A missing glyph, invalid source value,
unshaped Thai, text overlap or clipping fails generation. Full analysis can split
a long insight into comparison and spotlight PNGs with the full claim in
the caption. If even these layouts cannot fit, select a shorter verified
insight. Inspect real graphics on a phone before approval.

```powershell
uv run python -m pytest -q tests/test_render.py tests/test_assets.py tests/test_poster_stats.py
```

## English prompts for new assets

**Head-to-head cutout**

> Draw one original retro 16-bit football sprite of [player] for [club],
> [season]. Use the approved reference for likeness and kit colours. Show
> the upper torso in three-quarter profile looking to the viewer's [left /
> right], jaw set, shoulders angled forward as if meeting a rival's gaze.
> Keep the hairstyle and both shoulders inside the canvas. Use a deep navy
> outline, visible square pixels, stepped skin and fabric shadows, and a
> narrow stadium rim light. Isolate the player on a transparent PNG. Leave
> room around the silhouette for cropping. No other people, lettering, kit
> numbers, sponsor marks, logos, scenery, statistics or watermark.

**Over-the-shoulder variation**

> Use the same pixel scale, lighting, transparency and verified kit colours.
> Turn the player's back three-quarters toward the viewer, with the near
> shoulder in the foreground. Turn the head back toward the [right / left]
> edge in a natural profile, eyes level with the opponent. Leave the back
> of the shirt unlettered. Keep both the jawline and the shirt collar clear.

**Player portrait**

> Make a single retro 16-bit football portrait from the approved reference
> for [player], wearing the verified [season] [club] [kit] shirt. Frontal
> head and shoulders, full hair and both shoulders in frame. Semi-realistic
> facial proportions, visible square pixel clusters, rich stepped shading,
> a crisp dark navy outline, cool rim light and warm skin highlights.
> Transparent background, square PNG. No numbers, text, sponsor or watermark.
> Leave the badge area plain for a separately approved crest.

**Club shirt or crest**

> Use the supplied rights-cleared [club] [season] reference. Produce a
> single centred [home shirt / away shirt / goalkeeper shirt / crest] as
> a transparent PNG sprite. Preserve its exact silhouette, palette and
> approved markings. Use a dark navy pixel outline, isolated highlights
> and three-step shading. No extra lettering, sponsor, player or background.
> Keep a clear margin on all sides.

**Stadium**

> Draw an original panoramic 2:1 football stadium for a premium retro sports
> videogame. Luminous royal blue night sky, deep navy terraces, symmetrical
> floodlights at the sides and a green pitch in the lower quarter. Visible
> square pixels, clean stepped shadows, tiny cyan crowd lights and one
> golden shooting comet. Keep the top centre quiet for a local title overlay.
> No players, brands, scoreboard, letters, numbers or watermark.

**Fire and lightning variation**

> Draw a 4:5 portrait pixel-art stadium under storm clouds. Bring amber fire
> from the left and branching electric-blue lightning from the right to a
> small white burst at centre, two-fifths of the way down. Frame it with
> floodlights. Keep the lower third a dark, textured navy pitch for local
> type. Use crisp square pixels, stepped highlights and deep ink shadows.
> No players, club crests, titles, text, numbers or watermark.
