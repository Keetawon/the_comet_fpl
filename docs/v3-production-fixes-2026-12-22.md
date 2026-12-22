# Comet V3 forecast registration and SDP evidence

22 December 2026

The live engine is `comet_v3_full_engine`, adopted on 6 December 2026.
The first public V3 vintage was GW15, run prefix `c51d274e`. V3 vintages
fall outside the preregistered SDP V2 arm, even where an older manifest
names SDP V2 or a pair was already recorded. Leave historical artifacts and
pairs intact. Exclude V3 from any future readout of that experiment.
This repair makes no accuracy claim.

## Reading a forecast

- `football_environment.primary = sdp_v2` remains the legacy primary-arm
  selector. For V3, `football_environment.team_engine` and
  `component.team_clean_sheet` identify the team policy
  `comet_v3_football_engine_with_incumbent_fallback`. The shadow uses
  `trailing_goals_attack_defence`. Older V3 files can be recognized by
  `player_components.model = comet_v3_full_engine`.
- Within `football_environment.provenance`, read
  `football_engine_v3.fixtures[fixture].engine` and `.reason` for the
  actual model and eligibility decision. The original `decisions` and
  selector counts describe the frozen V2 selector only. Its model can
  fail while V3 remains eligible. A global SDP data failure or a gap in
  either club's required recent data sends both clubs and the player
  simulation to the incumbent. Optional V3 joint score evidence requires
  a complete V3 horizon and is withheld on fallback.
- Both arms use `availability.rule = dated_suspension_v1`. Only exact
  suspension or parent-club notices with explicit zero chance reopen a
  player on the named London date, using the cutoff-known bootstrap.
  Blank weeks retain the original overlay. A double with one banned leg
  retains the eligible leg's distribution and a multiplier of one.

## Registration

The SDP evidence command reports `not applicable: V3 team engine`.
The deadline caller additionally requests normal forecast registration
with `--register-v3`. Both immutable forecast vintages and a single
`ledger_v3_primary` pointer are committed atomically after source,
deadline, population and hash checks. The pointer stores the primary run ID,
artifact hash, registration time and deadline witness. It creates no SDP
evidence pair. Refresh selects the latest verified primary across this
registry and historical SDP pairs by cutoff, registration time and ID,
then checks the file hash. Existing databases need no backfill.

## V3.1 replay compatibility

`src/fpl/jobs/v31_replay.py` requires V3 as the recorded team engine for
every fixture. `src/fpl/jobs/v31_availability_shadow.py` replays the saved
forecast with a control that has no fixture availability overrides and
checks its distributions against the saved ones. These tools fail closed
on new vintages with a reopened player or an incumbent fallback. The
sealed GW16–20 forecast is unaffected.
