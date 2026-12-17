# Can we follow injuries across deadlines?

**17 December 2026. Comet V3.1 offline coverage audit.** The 137 daily bootstrap captures in the workspace snapshot archive span 27 July through 11 December 2026 at 22:53:19 UTC. The archive reaches the GW14 deadline. GW15 was still open at the last capture. Use the archive cutoff when interpreting these numbers.

Of 881 player-week records with injured status and an explicit 0% next-round chance, 214 had a timestamped, interpretable return date on or after the UK day of the selected snapshot. Those records covered 68 players and 73 distinct combinations of player code, permanent club code and news timestamp.

**20 of the 73 combinations showed multiple advisory dates.** A revised date could first appear in a later snapshot while the original news timestamp persisted. Use the observation's capture time for what was knowable at each deadline. Never backdate the revised date to the news timestamp.

Including the advisory day in the key gives 107 notice versions. Starting once at the first selected deadline for each version, 82 had some same-club player record strictly after the advisory day within the next four gameweeks. Versions can describe the same injury. Neither a record nor its absence determines health, return to training, squad eligibility or playing time. The audit supplies no recovery rate.

## Follow-up coverage across all 214 rows

| Later GW | Same club, after date | Same club, on or before date | Changed club | Beyond archive |
|---|---:|---:|---:|---:|
| +1 | 59 | 136 | 1 | 18 |
| +2 | 110 | 69 | 1 | 34 |
| +3 | 129 | 33 | 1 | 51 |
| +4 | 129 | 24 | 1 | 60 |

These are the UK dates of the later **captures**. Fixture-level eligibility in the [injury experiment](comet-v3-1-injury-experiment.md) instead uses scheduled kickoff dates. Overlapping windows in this table cannot serve as independent injury episodes.

## Reproduce locally

From the research checkout with `src` on `PYTHONPATH`, point `--daily` at the workspace root's `snapshots/daily` directory. The research checkout itself has an earlier snapshot cutoff. Supply a fresh output directory.

```powershell
python -m scripts.v31_injury_coverage --daily ../../snapshots/daily --output-dir ./data/coverage-review
```

- The audit reads the 2026–27 daily manifests, checksum lists and bootstrap payloads only. It verifies compressed bootstrap hashes and checks timestamps, counts, unique identities and the original next deadline. It stops on conflicting deadlines or future news. No score, appearance or later status value defines the cohort.
- Select the last capture strictly before each recorded next deadline that has passed by the archive cutoff. Apply the original injury notice parser and local calendar day to each selected roster. Preserve every qualifying deadline row even if there is no later record. A version is counted once even if a date changes and later reappears under the same timestamp.
- `coverage.csv` gives each origin's capture time, stable codes, news timestamp, advisory day, first-for-version flag and the next four coverage classifications. In addition to the table above, `missing_gw` and `missing_player` flag internal gaps. Each target is checked separately against the origin club. No gap or transfer is filled with a healthy status.
- `summary.json` includes capture provenance, selected deadlines and denominators. The archive fingerprint covers the ordered capture timestamps and compressed bootstrap digests. The dated run produced `00a29a90d943743380b8acf25dcedaddd64c188820c58452022328dd018f5ecb`.

Before fitting a recovery model, define a verifiable endpoint, group related revisions into episodes and reserve future deadlines for validation. Keep selection and minutes conditional on availability separate. No parameter, published forecast or optimizer input changed.
