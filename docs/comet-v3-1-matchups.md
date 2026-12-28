# Comet V3.1 venue and opponent comparisons

**Local preview · 15 December 2026**

A difficult match can mean different things for a forward and a defender. Open **Fixture matrix → GW Matchups → Home & away records**, choose a gameweek and fixture, then choose the team you care about. **Attack** compares what that team creates with what its opponent allows. **Defence** compares what the team allows with what its opponent creates. Each club uses its own venue.

These are observations from the selected season, separate from the published forecast and official fixture difficulty. A matchup does not change a player's minutes, points or price. Avoid adding the displayed differences to expected points. The football model already considers team strength and venue.

## Read the full venue record first

For the GW16 visit to Chelsea in the 15 December snapshot, Villa face the 17th-ranked home defence and the second-ranked home attack. On the goal rates used for these labels, Chelsea are weak defensively and strong in attack at home. Look at the measured chance data alongside that simple classification.

| Box shots per match | Villa away | Chelsea at home | Villa away against the same tier |
| --- | --- | --- | --- |
| Villa attack | 9 created over 6 matches | 8.25 allowed over 8 | 11 created against weak defences in 3 |
| Villa defence | 10.67 allowed over 6 matches | 10.50 created over 8 | 11 allowed against a strong attack in 1 |

The last cell has only one match behind it. A single opponent label would hide the difference between attack and defence in 59 of the 100 upcoming club fixtures in this snapshot. The two labels were opposite extremes in 20. Of the 200 comparisons by club and unit, 49 had no game in the matching group, 133 had one or two, and only 18 had at least three.

## How stable are the labels?

There were six to eight finished games per venue. Leaving out one affected match at a time changed the goals tier in 113 of 560 comparisons. For 44 of the 80 club, venue and unit combinations, at least one such omission changed the label. With the same ranks and thresholds applied to observed xG, 33 of the 80 labels differed from goals. Three moved between opposite groups. Bournemouth's home attack ranked 18th on goals but fourth on xG, for example. The sample and choice of measure matter. The checks describe the snapshot and do not tell us which predicts better.

## How the labels and comparisons work

- **Venue strength.** Rank all 20 clubs on goals per finished game. Rank scoring from high to low and conceding from low to high, separately at home and away. The best rank is 1. Exact ties share their average rank. Ranks up to 7 are strong and ranks of 14 or more are weak. Others are normal. A tie spanning 7 and 8 gives rank 7.5, which is normal. Wait until every club has played at least three games at the venue before assigning any label there. These thresholds describe the league and have no demonstrated forecasting advantage.
- **Past opponents.** Use the last eligible same-season FPL capture strictly before the official deadline for each historical gameweek. Rebuild ranks from the scores then available. Keep early matches and missing classifications in the full record. Never give an early opponent its December label. A one-off kickoff change with the same clubs, venue and gameweek keeps its original label. A missing or moved fixture without a matching deadline record remains unclassified. The December copy had 320 classified units, 240 unclassified units and one delayed kickoff.
- **Comparable games.** For each Villa away game, compare their chances with those created by other visitors to the same host. To assess their defence, compare what the same host created against Villa with what it created against its other visitors. Leave the focal fixture out and use only measured values at the selected cutoff. Each focal match with a reference gets equal weight. Six Villa games, with 36 reference games in all, gave a difference of +1.02 box shots created and +1.49 allowed per game. For defence a positive gap means more chances conceded.
- **Coverage.** Each measure has its own count. A measured zero counts. A missing observation stays unavailable. The sample includes penalties, own goals in the scoreline and games affected by dismissals. Count actual attacking events even when a score comes from an own goal. All 140 games had official scores, with 280 team observations for xG, box shots, touches and entries. Outside shots had 276 observations. Three source cells were missing and one partition disagreed with total shots. Other metrics kept their own observations.
- **Limits.** Only xG has verified provider semantics in this panel. The four additional counts are provider-reported descriptions. The supplied left, centre and right counts added up to box shots for just 40 of 196 complete triplets. No flank-specific weakness follows from that evidence. The team goal-rate labels, other visitors and grouped samples do not control for lineup, penalties, score state or opponent quality within each group.

## Build a separate copy

Use the original primary V3 forecast file, its checkpointed database copy, and a trusted local archive of dated FPL captures. A copy from the [player comparison builder](comet-v3-1-player-decisions.md) works too. With the package installed or `PYTHONPATH=src`, run the following in PowerShell using your own paths.

```powershell
python -m fpl.jobs.build_v31_matchups `
  --dashboard .\input\dashboard `
  --forecast .\input\forecast.jsonl `
  --database .\input\forecast-source.duckdb `
  --archive .\snapshots\daily `
  --output .\output\with-matchups
```

Use a new output folder outside the inputs. The command reads the original FPL bootstrap and fixtures associated with the forecast. It requires the original database digest. The later BI export can have a different database digest after ledger attachment. The reader verifies the latest eligible immutable league stats payload and its staged fields for each exactly matched fixture at the forecast cutoff. Historical archive checksums and clocks determine the historical labels. Missing feed coverage cannot silently turn into zero.

Only the selected run gains one optional `matchup` object per team in `fixture_matrix.json`. Other runs and every forecast field remain intact. The builder updates the file and manifest digests and validates the resulting copy. No raw events, source paths or manager inputs appear in the new fields. See the [dashboard contract](dashboard-json-contract.md). No scheduled command, site publication, optimizer, historical verdict or model input changes.

## Verification

The archive records when the download starts. For this check I also matched all fourteen selected files to the Git commits that added them. Those commits followed the recorded starts by three to four seconds, with at least 140 minutes left before each deadline. The reader does not require this extra proof. If a download starts close to a deadline, verify when it finished before treating it as pre-deadline evidence.

The independent comparison used the hashed December 15 public sidecar, the recorded official results and the fourteen dated pre-deadline fixture archives. It checks 280 team records, 1,400 observations including missing values, 5,040 aggregate values and counts, 200 upcoming comparisons and 1,000 metric rows. These checks establish that the display agrees with the sources. They cannot establish future accuracy.
