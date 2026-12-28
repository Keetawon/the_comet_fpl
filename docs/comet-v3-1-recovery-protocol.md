# Comet V3.1 · Injury follow-up protocol

**17 December 2026, before inspecting the outcome rates.** This is a local descriptive
model for the [dated injury cohort](comet-v3-1-injury-coverage.md). It uses counts and
empirical frequencies. There is no parameter search, comparative backtest or change to
forecast distributions, player selection, the optimizer or any operational workflow.

## Inputs and timing

- Freeze the daily archive at 11 December 2026 22:53:19 UTC and both sources at GW14.
  Keep GW15 out. Reserve GW16–20 for prospective observation. Verify the daily bootstrap,
  scheduled fixtures and finalized player-history packages separately. Select the final
  capture strictly before each passed deadline. Use permanent player and club codes.
- Apply the original screen for a timestamped, fresh, dated injury with explicit 0%
  next-round chance. A spell spans consecutive same-club injured or doubtful deadlines.
  Anchor once at the first qualifying notice in each spell. Freeze its date even if a
  later capture revises it under the same news timestamp. A gap breaks continuity.
- Look only at fixtures in the next four gameweeks scheduled at that anchor. Split UK
  kickoff relative to the advisory day into before, same day, 1–7 days, 8–14 days,
  and 15+ days. A blank creates no match. Keep distinct scheduled legs of a double.
  Select at most one observation per permanent player per band, earliest anchor then
  earliest scheduled kickoff and fixture ID. Select **before** checking any later
  evidence. Do not replace censored observations. Count duplicates separately.
- Keep gaps, changed club, missing player, unavailable follow-up and schedule changes
  visible. Require same club throughout, exact fixture, gameweek and kickoff, and
  finalized history known by the fixed cutoff for playing time. Preserve the separate
  pre-deadline status endpoint even when the match result is unavailable.

## Measurements

1. FPL listed available at the target deadline means status `a` with absent or 100%
   next chance. Other recognized flags remain distinct in the detail. An inconsistent
   available flag or unknown status supplies no status estimate. True fitness, being
   named on the bench and selection eligibility are unobserved.
2. Measure appearance (>0 minutes), start, appearance off the bench, 60+ and mean
   minutes from completed player-fixtures, zeros included. Repeat separately within
   the listed-available subset. Include the number who played despite a flag.
3. For a pre-injury workload reference require three consecutive unflagged single-match
   weeks preceding the first observed flag, same club, each finalized and captured
   before the first flag observation and no later than its timestamped news. Require
   a positive median. Count minutes at or above that median in the target fixture.
   This is one match at the previous workload, without a claim of sustained recovery.
4. Report numerators and denominators. Show descriptive 95% Wilson intervals for binary
   rates. These cannot capture schedule or team dependence, and the same player may
   occur in multiple bands. Empty cells remain unknown. For a later case remove that
   player's entire history before showing the reference group.

## Future cases

Use the verified V3.1 forward-pool replay at the 16 December cutoff. Preserve GW16.
Show later reference rates alongside the separate linked-lineup scenario conditional
on assumed availability strictly after the notice. Identify joint versus isolated
assumptions, keep actual status unknown, and leave counts with no trial support blank.
No multiplication by a flag rate, xP update or calibration claim. A later accuracy
comparison needs its own approved [protocol](superpowers/specs/2026-12-15-comet-forecast-and-matchups-design.md).
