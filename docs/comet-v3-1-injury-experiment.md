# Comet V3.1 injury returns and playing time

**17 December 2026. Offline sensitivity analysis.** An injury notice is an estimate.
This experiment asks how much a carried zero matters for transfer planning. It assigns
no probability to recovery and leaves the published model, rankings and optimizer alone.

## Rules fixed before the comparison

- Use the original primary V3 forecast, its verified bootstrap and the exact retained
  source copy. Preserve the paired V3 and linked lineup controls at the original
  availability. Use the same trial seeds, roster, schedule, parameters and draw count.
- Restrict the exercise to injured players with an explicit 0% next-round chance, a
  timestamped, unambiguous Expected back notice dated on or after the forecast's UK
  calendar day, and a complete fixture history for the horizon. Exclude stale notices,
  suspensions, parent-club restrictions and ambiguous or missing dates. Leave doubtful
  players at their original weights. Report reasons for excluded injury cases.
- Freeze every opening-week leg. For later weeks, test full availability starting with
  the first scheduled fixture strictly after the advisory day, then with the following
  fixture instead. Sort by kickoff, including each leg of a double. Blanks consume no
  fixture. With no remaining eligible fixture the original inputs apply.
- A single code isolates one player's availability. In the all-player case assume all
  qualifying players return together under the same rule. Changes include their
  interactions. A change in a teammate's points cannot be attributed to one player.
- Recompute the team and both rosters in affected fixtures. In the linked lineup cases
  check 11 starters, 990 minutes in the 90-minute simulation and up to five substitutes.
  Preserve the matched player and team control outside affected fixtures. Report
  starts, substitute appearances, 60+ minutes, minutes and xP. Do not force a start.
- Compare like with like. Use the paired control for each method. Distinguish a flag
  carried into later fixtures from a current flag. Missing conditional support stays
  unknown. Do not mix suspension inputs, later status reports, tactical changes or
  actual scores into this exercise. No accuracy test, parameter fitting or promotion.
