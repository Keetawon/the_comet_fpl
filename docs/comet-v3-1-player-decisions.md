# Comet V3.1 player decisions

**Local preview · 15 December 2026**

The Players page compares forecasts for a starting place, captaincy or a transfer. Its numbers come from the original V3 player engine. Switching views only changes which recorded value the table displays. The optimizer, stored distributions, prices and scheduled website stay as they are.

## Recent match statistics

The 17 December 2026 scope decision excludes left, centre and right defensive weakness ratings from V3.1 team and player forecasts, rankings, captaincy and transfer decisions. Home and away records, opponent strength and playing style remain in scope.

Use the player's recent results to see what happened on the pitch. If verified player-level shot locations become available, show them only alongside the completed match in the player's history. The current data lacks that detail. Leave it unavailable and never assign a club's shot locations to individual players.

## How to compare

1. Select a forecast and **All** venues. In a verified V3.1 copy the table opens on **Adjusted**. The original next-round availability input is already included. Sort on a single gameweek or a complete range. A saved sort remains in effect.
2. Select **If available** to see the original estimate conditional on availability. Rotation and playing time still matter. The forecast can change order between these views without any change in player talent or opposition.
3. Open **Compare players** to put two players from the filtered list side by side. Compare the same first gameweek for a start or captaincy, or the same first three or five for a transfer. These are uncaptained points. The comparison shows prices at forecast time. A squad transfer also depends on current cost, transfer rules and your available replacements.
4. Check recent minutes, starts and games with at least 60 minutes. Each count uses measured records in the last five finalized league games for the forecast club, in the same season. Zero minutes is an observation. A missing record reduces the measured denominator. The table’s separate actuals filters may include provisional matches.
5. Check the original flag against any later report. The next-round input is reused in later weeks. To include an unavailable player, clear **Hide unavailable** if it removes that player. A single scheduled return date, suspension or parent-club notice cannot establish eligibility or a start. Kickoffs use the UK match date for these comparisons. A later report leaves the original numbers intact.

| Situation | Reading the display |
| --- | --- |
| A double gameweek | Both fixtures belong to one weekly value. Count it once. |
| A confirmed blank | No match is scheduled. The week contributes its stored zero. |
| Missing gameweek evidence or fixture | A range using that week has no rankable estimate. |
| No available simulation trials | The adjusted score is zero. A stored raw zero remains visible for audit, with no estimate of what the player would score if available. |
| Home or Away only | The entire table uses raw fixture values. A venue filter can split a double, so a weekly adjustment cannot be apportioned safely. |
| An older package | Raw fixture results remain available. The V3 conditional interpretation requires matching evidence. |
| GA≥2 or xP per £m | Goal-involvement probabilities and published raw value ratios retain their original inputs. Switching xP basis never rescales them. |

## What changes a decision

The 15 December forecast for GW16–20 contains 683 players. Official FPL finality had reached GW14. GW15 was still provisional. The table below uses the same five weeks and £5.6m forecast price for both forwards.

| Player | Last five club matches | Starts | Next-round input | If available | Adjusted |
| --- | ---: | ---: | ---: | ---: | ---: |
| McBurnie, HUL | 353 minutes in 5 measured games | 4/5 | 75% | 16.26 | 12.20 |
| Brobbey, SUN | 66 minutes in 5 measured games | 1/5 | 100% | 13.31 | 13.31 |

McBurnie leads by 2.95 points if available. Brobbey leads by 1.12 when the same first-week availability weight is carried across all five games. Brobbey started once in five. Those two facts point to different risks. Recheck the next official report and the likely role before deciding. Gaps use unrounded values.

Among 511 players with positive multipliers, 209 pairs shared position and original price and had different multipliers. A strict change of leader occurred in 37 pairs over one week, 38 over three and 36 over five. Eleven five-week pairs moved by at least one point in each direction. Pairs can share players. These counts describe ranking sensitivity. They do not establish that either ranking is more accurate.

The cutoff was 15 December 2026 at 09:17 UTC. The saved FPL input came from 08:13 UTC, the forecast was registered at 09:21 UTC and the dashboard generation was stamped 09:35 UTC. All 3,415 player-weeks came from run `ad91a793ca793fd90f6e5449bf09cf65641d30901fc96d8b1731289068d8d630`. Of those weeks, 2,732 repeated the next-round input. Eleven players had 34 stored zero fixtures strictly after an advisory date. That is a reason to investigate future availability separately.

## Build a separate preview

Use Python with the project dependencies, with `src` on the Python path. Supply an existing **flat, validated** dashboard directory, its retained BI export, the original primary V3 JSONL and its checkpointed forecast-source database. The output must be a new directory outside the input directories. Example PowerShell from the isolated checkout, with the five paths set to the matching retained inputs and a new output folder.

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
python -m fpl.jobs.build_v31_decisions --dashboard $dashboard --bi $retainedBi --forecast $primaryJsonl --database $forecastSourceCopy --output $previewData
```

The builder reads the database in read-only mode, rejects a pending write-ahead log and checks file and capture hashes. It verifies registration time, source chronology, roster, fixture sides, every stored player-week and the original availability records. The complete dashboard is validated again before the output appears. Only `players.json` and its manifest change. An error leaves the input generation alone. The command has no schedule or publication step.

Use the normal public sanitizer for a hosted-mode rehearsal. Keep both the retained BI export and the database outside any served directory. Only public static data belong in that preview. A public Manager ID can narrow the existing table but its picks and identifiers are never included in the new evidence. Local planning stays private. The optional summary renderer stays disabled for comparisons and other selections it cannot represent.

## Verification and scope

The same 13 files were reproduced byte for byte by three independent builds of the retained copy. All original player fields were preserved, including the 1,334 records from other forecasts. Independently reconstructed minutes and starts agreed across the 683 players, with 3,377 measured player-match records. Four players had no measured minutes in the five-game window. Synthetic checks cover late reports, blanks, partial doubles, clock ordering, tampered input, language switching and ranking changes. The [JSON contract](dashboard-json-contract.md) describes the optional field.

The opt-in copy adds no forecast input. Keep the [availability and penalty checks](comet-v3-1-inputs.md) and [separate experiment proposal](superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md) distinct from the displayed values. At this cutoff the current V3 engine had no finalized opening gameweek in the reviewed data. Its decision accuracy remains unproven.
