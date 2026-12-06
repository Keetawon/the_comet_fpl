// Calibrated football projection buckets, horizon summaries, and 2-club rotation helpers
// for the Goals & %CS fixture tab. Reuses the dashboard's canonical BUCKET_CLASSES tiers
// (GREEN = stronger for the named club, RED = tougher, NULL = unmeasured -> neutral dashed).

import type { ScheduleFixture, TeamFixture, TeamRecord } from "@/data/types";
import type { DifficultyBucket } from "@/lib/difficulty";

export type ProjectionLens = "combined" | "goals" | "cs";
export type ProjectionHorizon = 3 | 5 | 10;
export type ProjectionVenue = "all" | "home" | "away";

/** Projected team goals (lambda_for) per fixture; calibrated around ~1.38 EPL team mean. */
export function projectedGoalsBucket(
  lambdaFor: number | null | undefined,
): DifficultyBucket | null {
  if (lambdaFor == null || !Number.isFinite(lambdaFor)) return null;
  if (lambdaFor >= 2.0) return "much-easier";
  if (lambdaFor >= 1.6) return "easier";
  if (lambdaFor >= 1.25) return "average";
  if (lambdaFor >= 0.95) return "harder";
  return "much-harder";
}

/** Clean-sheet probability (0..1) per fixture; calibrated around ~27% EPL club mean. */
export function projectedCsBucket(
  probabilityCleanSheet: number | null | undefined,
): DifficultyBucket | null {
  if (probabilityCleanSheet == null || !Number.isFinite(probabilityCleanSheet)) return null;
  const pct = probabilityCleanSheet * 100;
  if (pct >= 40) return "much-easier";
  if (pct >= 32) return "easier";
  if (pct >= 23) return "average";
  if (pct >= 16) return "harder";
  return "much-harder";
}

export const COMBINED_PROJECTION_LEGEND: readonly {
  bucket: DifficultyBucket;
  label: string;
}[] = [
  { bucket: "much-easier", label: "≥ 2.00G / ≥ 40% CS" },
  { bucket: "easier", label: "1.60–1.99G / 32–39% CS" },
  { bucket: "average", label: "1.25–1.59G / 23–31% CS" },
  { bucket: "harder", label: "0.95–1.24G / 16–22% CS" },
  { bucket: "much-harder", label: "< 0.95G / < 16% CS" },
];

export const GOALS_PROJECTION_LEGEND: readonly {
  bucket: DifficultyBucket;
  label: string;
}[] = [
  { bucket: "much-easier", label: "≥ 2.00 goals" },
  { bucket: "easier", label: "1.60–1.99 goals" },
  { bucket: "average", label: "1.25–1.59 average" },
  { bucket: "harder", label: "0.95–1.24 low" },
  { bucket: "much-harder", label: "< 0.95 blunt" },
];

export const CS_PROJECTION_LEGEND: readonly {
  bucket: DifficultyBucket;
  label: string;
}[] = [
  { bucket: "much-easier", label: "≥ 40% lockdown" },
  { bucket: "easier", label: "32–39% strong" },
  { bucket: "average", label: "23–31% average" },
  { bucket: "harder", label: "16–22% fragile" },
  { bucket: "much-harder", label: "< 16% exposed" },
];

export function projectionLegendForLens(lens: ProjectionLens) {
  if (lens === "goals") return GOALS_PROJECTION_LEGEND;
  if (lens === "cs") return CS_PROJECTION_LEGEND;
  return COMBINED_PROJECTION_LEGEND;
}

export function matchesProjectionVenue(
  wasHome: boolean | null,
  venue: ProjectionVenue,
): boolean {
  if (venue === "all") return true;
  if (venue === "home") return wasHome === true;
  return wasHome === false;
}

export interface TeamProjectionHorizonSummary {
  totalGoals: number | null;
  avgGoals: number | null;
  goalsFixtures: number;
  totalCleanSheets: number | null;
  avgCleanSheetPct: number | null;
  csFixtures: number;
}

export function summarizeTeamProjections(
  fixtures: readonly TeamFixture[],
): TeamProjectionHorizonSummary {
  const goalValues = fixtures
    .map((f) => f.lambda_for)
    .filter((v): v is number => v != null && Number.isFinite(v));
  const csValues = fixtures
    .map((f) => f.probability_clean_sheet)
    .filter((v): v is number => v != null && Number.isFinite(v));

  const totalGoals = goalValues.length
    ? goalValues.reduce((sum, v) => sum + v, 0)
    : null;
  const totalCleanSheets = csValues.length
    ? csValues.reduce((sum, v) => sum + v, 0)
    : null;

  return {
    totalGoals,
    avgGoals: totalGoals != null ? totalGoals / goalValues.length : null,
    goalsFixtures: goalValues.length,
    totalCleanSheets,
    avgCleanSheetPct:
      totalCleanSheets != null ? (totalCleanSheets / csValues.length) * 100 : null,
    csFixtures: csValues.length,
  };
}

/** Sort value for an individual gameweek column; null means unmeasured/blank (sorted last). */
export function gwCellSortValue(
  fixturesInGw: readonly TeamFixture[],
  lens: ProjectionLens,
): number | null {
  if (!fixturesInGw.length) return null;
  if (lens === "cs") {
    const measured = fixturesInGw
      .map((f) => f.probability_clean_sheet)
      .filter((v): v is number => v != null && Number.isFinite(v));
    return measured.length ? measured.reduce((s, v) => s + v, 0) : null;
  }
  const measured = fixturesInGw
    .map((f) => f.lambda_for)
    .filter((v): v is number => v != null && Number.isFinite(v));
  return measured.length ? measured.reduce((s, v) => s + v, 0) : null;
}

export interface RotationGwSlot {
  gw: number;
  selectedTeam: TeamRecord | null;
  selectedFixtures: TeamFixture[];
  benchTeam: TeamRecord | null;
  benchFixtures: TeamFixture[];
  bestGoals: number | null;
  bestCs: number | null;
  benchCs: number | null;
  benchGoals: number | null;
  scheduleOnlyNote: string | null;
}

export interface RotationPairSummary {
  slots: RotationGwSlot[];
  totalBestGoals: number | null;
  totalBestCs: number | null;
  measuredGws: number;
}

export function computeRotationPairSummary(
  teamA: TeamRecord,
  teamB: TeamRecord,
  scheduleByTeam: ReadonlyMap<number, readonly ScheduleFixture[]>,
  gws: readonly number[],
  modelGwTo: number,
  venue: ProjectionVenue,
  lens: ProjectionLens,
): RotationPairSummary {
  const slots: RotationGwSlot[] = [];
  let sumGoals = 0;
  let hasGoals = false;
  let sumCs = 0;
  let hasCs = false;
  let measuredGws = 0;

  for (const gw of gws) {
    const aFix = teamA.fixtures.filter(
      (f) => f.gw === gw && matchesProjectionVenue(f.was_home, venue),
    );
    const bFix = teamB.fixtures.filter(
      (f) => f.gw === gw && matchesProjectionVenue(f.was_home, venue),
    );

    if (!aFix.length && !bFix.length) {
      let scheduleNote: string | null = null;
      if (gw > modelGwTo) {
        const aSched = (scheduleByTeam.get(teamA.team_code) ?? []).filter(
          (s) => s.gw === gw && matchesProjectionVenue(s.was_home, venue),
        );
        const bSched = (scheduleByTeam.get(teamB.team_code) ?? []).filter(
          (s) => s.gw === gw && matchesProjectionVenue(s.was_home, venue),
        );
        const parts = [
          ...aSched.map(
            (s) => `${teamA.short_name}: ${s.opponent_short_name} (${s.was_home ? "H" : "A"})`,
          ),
          ...bSched.map(
            (s) => `${teamB.short_name}: ${s.opponent_short_name} (${s.was_home ? "H" : "A"})`,
          ),
        ];
        scheduleNote = parts.length ? parts.join(" · ") : null;
      }
      slots.push({
        gw,
        selectedTeam: null,
        selectedFixtures: [],
        benchTeam: null,
        benchFixtures: [],
        bestGoals: null,
        bestCs: null,
        benchCs: null,
        benchGoals: null,
        scheduleOnlyNote: scheduleNote,
      });
      continue;
    }

    const aSum = summarizeTeamProjections(aFix);
    const bSum = summarizeTeamProjections(bFix);
    // In Combined and Clean Sheet lenses, rotation prioritizes Clean Sheet expectation
    // (the primaryGK/DEF rotation use-case), breaking ties by Projected Goals.
    const aScore =
      lens === "goals"
        ? (aSum.totalGoals ?? -1)
        : (aSum.totalCleanSheets ?? -1);
    const bScore =
      lens === "goals"
        ? (bSum.totalGoals ?? -1)
        : (bSum.totalCleanSheets ?? -1);
    const pickA =
      aScore > bScore ||
      (aScore === bScore && (aSum.totalGoals ?? -1) >= (bSum.totalGoals ?? -1));

    const selectedTeam = pickA ? teamA : teamB;
    const selectedFixtures = pickA ? aFix : bFix;
    const selectedSummary = pickA ? aSum : bSum;
    const benchTeam = pickA ? teamB : teamA;
    const benchFixtures = pickA ? bFix : aFix;
    const benchSummary = pickA ? bSum : aSum;

    if (selectedSummary.totalGoals != null) {
      sumGoals += selectedSummary.totalGoals;
      hasGoals = true;
    }
    if (selectedSummary.totalCleanSheets != null) {
      sumCs += selectedSummary.totalCleanSheets;
      hasCs = true;
    }
    if (selectedSummary.totalGoals != null || selectedSummary.totalCleanSheets != null) {
      measuredGws += 1;
    }

    slots.push({
      gw,
      selectedTeam,
      selectedFixtures,
      benchTeam: benchFixtures.length ? benchTeam : null,
      benchFixtures,
      bestGoals: selectedSummary.totalGoals,
      bestCs: selectedSummary.totalCleanSheets,
      benchCs: benchSummary.totalCleanSheets,
      benchGoals: benchSummary.totalGoals,
      scheduleOnlyNote: null,
    });
  }

  return {
    slots,
    totalBestGoals: hasGoals ? sumGoals : null,
    totalBestCs: hasCs ? sumCs : null,
    measuredGws,
  };
}
