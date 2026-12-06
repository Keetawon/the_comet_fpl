// Calibrated football projection buckets, colour scales, horizon summaries, and 2-club
// rotation helpers for the Goals & %CS fixture tab.
// - Goal Projection uses a sequential Deep Blue (high) -> Sky -> Grey (low) scale.
// - Clean Sheet % uses the dashboard's canonical Green (high) -> Neutral -> Red (low) scale.

import type { ScheduleFixture, TeamFixture, TeamRecord } from "@/data/types";
import { BUCKET_CLASSES, type DifficultyBucket } from "@/lib/difficulty";

export type ProjectionHorizon = 3 | 5 | 10;
export type ProjectionVenue = "all" | "home" | "away";
export type ProjectionMetricKind = "goals" | "cs";

/** Sequential Deep Blue -> Sky -> Grey palette for Projected Goals (high = deep blue, low = grey). */
export const GOAL_BUCKET_CLASSES: Record<DifficultyBucket, string> = {
  "much-easier": "bg-blue-800 text-white dark:bg-blue-600 dark:text-white",
  easier: "bg-sky-600 text-white dark:bg-sky-700 dark:text-white",
  average:
    "bg-sky-100 text-sky-950 dark:bg-sky-950/90 dark:text-sky-100",
  harder: "bg-zinc-200 text-zinc-700 dark:bg-zinc-700 dark:text-zinc-200",
  "much-harder":
    "bg-zinc-300 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-400",
};

/** Directed Green -> Neutral -> Red palette for Clean Sheet % (high = green, low = red). */
export const CS_BUCKET_CLASSES: Record<DifficultyBucket, string> = BUCKET_CLASSES;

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

export const GOALS_PROJECTION_LEGEND: readonly {
  bucket: DifficultyBucket;
  label: string;
}[] = [
  { bucket: "much-easier", label: "≥ 2.00" },
  { bucket: "easier", label: "1.60–1.99" },
  { bucket: "average", label: "1.25–1.59" },
  { bucket: "harder", label: "0.95–1.24" },
  { bucket: "much-harder", label: "< 0.95" },
];

export const CS_PROJECTION_LEGEND: readonly {
  bucket: DifficultyBucket;
  label: string;
}[] = [
  { bucket: "much-easier", label: "≥ 40%" },
  { bucket: "easier", label: "32–39%" },
  { bucket: "average", label: "23–31%" },
  { bucket: "harder", label: "16–22%" },
  { bucket: "much-harder", label: "< 16%" },
];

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
  kind: ProjectionMetricKind,
): number | null {
  if (!fixturesInGw.length) return null;
  if (kind === "cs") {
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
    const aScore = aSum.totalCleanSheets ?? -1;
    const bScore = bSum.totalCleanSheets ?? -1;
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
