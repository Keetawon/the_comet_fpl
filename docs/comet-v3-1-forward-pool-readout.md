# Comet V3.1 · When two forwards compete for one place

**17 December 2026. GW16–20 offline comparison.** The revised simulator carries the
same starting decision across changes in forward availability. It removes the
switch that occurred when a second forward was eligible. Selection still depends
on teammates. Keep this version experimental until final outcomes are available.

## Original availability across five gameweeks

Only Brentford and Hull had eligible trials. Across the 50 fixtures, all player
distributions in 40 fixtures stayed identical to the previous V3.1 lineup model.
In the other ten, opponent points can change as a result of the simulated lineups.
All team score distributions stayed identical at matching availability.

| Player | Saved V3.0 xP | Previous V3.1 xP | Revised V3.1 xP | Previous min | Revised min |
|---|---:|---:|---:|---:|---:|
| McBurnie, HUL | 12.00 | 9.54 | 11.97 | 242.6 | 303.8 |
| Vaz, HUL | 0.14 | 1.66 | 0.11 | 35.7 | 1.9 |
| Thiago, BRE | 24.01 | 23.05 | 24.24 | 385.0 | 403.4 |
| Ansah, HUL | 4.16 | 3.75 | 2.83 | 82.1 | 45.4 |

Only three of 683 players moved by at least one expected point between the two
V3.1 versions. McBurnie gained 2.43 xP. His expected starts rose from 2.89 to 3.62.
The new rule applied in all 10,000 Hull trials and 2,401 of 10,000 Brentford trials.
Both clubs used one FPL forward in four recent starting lineups and none in the
fifth. The simulator now chooses whether to start a forward using their combined
starting chances and allocates that place among them. No team or player received
a fitted adjustment. The original V3.0 forecast has its own simulation draws.

## Wilson alone becomes available from GW17

These are four-week totals for Thiago. Each method is compared with its own
unchanged-availability control. The Wilson return is a hypothetical assumption.

| Method | Wilson unavailable | Wilson available | Minutes change | xP change |
|---|---:|---:|---:|---:|
| Paired V3.0 | 315.7 min | 314.3 min | −1.4 | −0.29 |
| Previous V3.1 | 307.7 min | 244.3 min | −63.3 | −3.87 |
| Revised V3.1 | 322.4 min | 268.8 min | −53.6 | −3.00 |

The drop shrank by 9.7 minutes and 0.87 xP. The former 46.9-minute diagnostic
compared the old lone-forward rule with a still earlier model. It was never an
estimate of the minutes the correction would recover. The new rule also changes
the baseline. With Wilson available, the revised model gives Thiago 3.11 starts
and Wilson 0.89 over four games. Wilson previously had 0.32. The large difference
from paired V3.0 warrants an independent check of actual rotation.

## Other injury checks

- With Saka alone available from GW18 he projects to 9.53 xP, or 6.69 from GW19.
  His minutes were unchanged. Points moved by 0.001 due to the Brentford fixture.
- In the joint earlier-return scenario Wilson projects to 5.27 xP, compared with
  5.69 when he alone returns. The scenarios include different teammates.
- The [injury coverage audit](comet-v3-1-injury-coverage.md) found revised dates
  in 20 of 73 combinations of player, club and news timestamp. We use the
  capture date of each version. A later same-club record does not establish fitness.
  No probability of recovery has been fitted.

## Reproduction and interpretation

The [experiment](comet-v3-1-forward-pool-experiment.md) uses the 16 December 2026
02:44 UTC cutoff and 2,000 trials per fixture. All 16 earlier variants reproduced
on all fixtures, player-fixtures and player-weeks in each of three replays. The
new original-availability results matched across all three. Entries without an
available trial have no conditional estimate. No GW16–20 outcomes were scored.

From the research checkout with `src` on `PYTHONPATH`, use a retained original
forecast and its matching checkpoint. Supply fresh output paths. Repeat with
`223340` for Saka or `all` for the joint scenario.

```powershell
python -m fpl.jobs.v31_availability_shadow --forecast original.jsonl --database forecast-source.duckdb --lineups --cameo-timing --single-forward --forward-subs --forward-pool --injury-return 75115 --workers 4 --output competition.json
python -m scripts.v31_return_review --report competition.json --output-dir tables
python -m scripts.v31_minutes_review --report competition.json
```

The tables use `baseline`, `early` and `late` for the previous V3.1 method.
The `pool_` prefix identifies the revised method. A return changes the input for
later fixtures only. The early window starts strictly after the listed UK day.
The late window skips one further fixture. The interaction subtracts the previous
response to the return from the revised one. All changes use unrounded values.
The [minutes review](comet-v3-1-minutes-review.md) will compare the original
availability methods at finality. The examples were examined before the change.

### Evidence

- Primary forecast `349da693a89cf284ab1ae7cbf2775bba606bde62e0b021d04a7e9a0de9171fd7`
- Wilson `bc63b0ff6d5dfa92c148b3deea41b0245137c921dca866e9ec8885b5c1c1e6e5`
- Saka `76fd79706199c8f4b6a235858d0f30e21065c66449cb5e7a87f076b1c948e464`
- Joint `81fd1a083c368857aebafbd803f9719882229a8d901d385776a942a37e274484`
