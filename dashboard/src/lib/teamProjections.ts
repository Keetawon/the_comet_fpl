// Calibrated football projection buckets, colour scales, horizon summaries, later-GW
// display proxies, and 2-club rotation helpers for the Goals & %CS fixture tab.
// - Goal Projection uses a sequential Deep Blue (high) -> Sky -> Grey (low) scale.
// - Clean Sheet % uses the dashboard's canonical Green (high) -> Neutral -> Red (low) scale.

import type { ScheduleFixture, TeamFixture, TeamRecord } from "@/data/types";
import { BUCKET_CLASSES, type DifficultyBucket } from "@/lib/difficulty";
import {
  SCHEDULE_EASE_PROXY_FORMULA,
  type OpponentStrength,
} from "@/lib/opponentStrength";

export type ProjectionHorizon = 3 | 5 | 10 | 15;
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

export interface ScheduleProjectionProxy {
  lambdaFor: number | null;
  lambdaAgainst: number | null;
  probabilityCleanSheet: number | null;
  formula: string;
}

/**
 * Display-only later-schedule projection proxy (`fixture-ease-proxy-v1`), composing the
 * selected vintage's average club attack and defence lambdas for schedule-only gameweeks
 * beyond `runBounds.to`. Never mutates published forecast records.
 */
export function scheduleProjectionProxy(
  own: OpponentStrength | null | undefined,
  opponent: OpponentStrength | null | undefined,
): ScheduleProjectionProxy {
  const unavailable: ScheduleProjectionProxy = {
    lambdaFor: null,
    lambdaAgainst: null,
    probabilityCleanSheet: null,
    formula: SCHEDULE_EASE_PROXY_FORMULA,
  };
  const league = own?.leagueAverage;
  if (
    own == null ||
    opponent == null ||
    league == null ||
    !Number.isFinite(league) ||
    league <= 0 ||
    own.avgFor == null ||
    own.avgAgainst == null ||
    opponent.avgFor == null ||
    opponent.avgAgainst == null
  ) {
    return unavailable;
  }

  const lambdaFor = (own.avgFor * opponent.avgAgainst) / league;
  const lambdaAgainst = (own.avgAgainst * opponent.avgFor) / league;
  if (
    !Number.isFinite(lambdaFor) ||
    lambdaFor < 0 ||
    !Number.isFinite(lambdaAgainst) ||
    lambdaAgainst < 0
  ) {
    return unavailable;
  }

  return {
    lambdaFor,
    lambdaAgainst,
    probabilityCleanSheet: Math.exp(-lambdaAgainst),
    formula: SCHEDULE_EASE_PROXY_FORMULA,
  };
}

export interface ResolvedProjectionLeg {
  gw: number;
  fixture: number;
  kickoff_time: string | null;
  opponent_team_code: number;
  opponent_short_name: string;
  was_home: boolean | null;
  official_fdr: number | null;
  lambda_for: number | null;
  lambda_against: number | null;
  probability_clean_sheet: number | null;
  isScheduleProxy: boolean;
  environment_selector?: string | null;
  stage_a_league_average_team?: boolean;
}

export function resolveClubProjectionLegs(
  teamCode: number,
  modelledFixtures: readonly TeamFixture[],
  scheduleOnlyFixtures: readonly ScheduleFixture[],
  strengthOf: (code: number) => OpponentStrength | null,
): ResolvedProjectionLeg[] {
  const ownStrength = strengthOf(teamCode);
  const modelled: ResolvedProjectionLeg[] = modelledFixtures.map((f) => ({
    gw: f.gw,
    fixture: f.fixture,
    kickoff_time: f.kickoff_time,
    opponent_team_code: f.opponent_team_code,
    opponent_short_name: f.opponent_short_name,
    was_home: f.was_home,
    official_fdr: f.official_fdr ?? null,
    lambda_for: f.lambda_for,
    lambda_against: f.lambda_against,
    probability_clean_sheet: f.probability_clean_sheet,
    isScheduleProxy: false,
    environment_selector: f.environment_selector,
    stage_a_league_average_team: f.stage_a_league_average_team,
  }));

  const proxied: ResolvedProjectionLeg[] = scheduleOnlyFixtures.map((s) => {
    const proxy = scheduleProjectionProxy(
      ownStrength,
      strengthOf(s.opponent_team_code),
    );
    return {
      gw: s.gw,
      fixture: s.fixture,
      kickoff_time: s.kickoff_time,
      opponent_team_code: s.opponent_team_code,
      opponent_short_name: s.opponent_short_name,
      was_home: s.was_home,
      official_fdr: s.official_fdr ?? null,
      lambda_for: proxy.lambdaFor,
      lambda_against: proxy.lambdaAgainst,
      probability_clean_sheet: proxy.probabilityCleanSheet,
      isScheduleProxy: true,
    };
  });

  return [...modelled, ...proxied].sort(
    (a, b) =>
      a.gw - b.gw ||
      (a.kickoff_time ?? "").localeCompare(b.kickoff_time ?? "") ||
      a.fixture - b.fixture,
  );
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
  legs: readonly Pick<
    ResolvedProjectionLeg,
    "lambda_for" | "probability_clean_sheet"
  >[],
): TeamProjectionHorizonSummary {
  const goalValues = legs
    .map((f) => f.lambda_for)
    .filter((v): v is number => v != null && Number.isFinite(v));
  const csValues = legs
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
  legsInGw: readonly Pick<
    ResolvedProjectionLeg,
    "lambda_for" | "probability_clean_sheet"
  >[],
  kind: ProjectionMetricKind,
): number | null {
  if (!legsInGw.length) return null;
  if (kind === "cs") {
    const measured = legsInGw
      .map((f) => f.probability_clean_sheet)
      .filter((v): v is number => v != null && Number.isFinite(v));
    return measured.length ? measured.reduce((s, v) => s + v, 0) : null;
  }
  const measured = legsInGw
    .map((f) => f.lambda_for)
    .filter((v): v is number => v != null && Number.isFinite(v));
  return measured.length ? measured.reduce((s, v) => s + v, 0) : null;
}

export interface RotationGwSlot {
  gw: number;
  selectedTeam: TeamRecord | null;
  selectedLegs: ResolvedProjectionLeg[];
  benchTeam: TeamRecord | null;
  benchLegs: ResolvedProjectionLeg[];
  bestGoals: number | null;
  bestCs: number | null;
  benchCs: number | null;
  benchGoals: number | null;
}

export interface RotationPairSummary {
  slots: RotationGwSlot[];
  totalBestGoals: number | null;
  totalBestCs: number | null;
  measuredGws: number;
}

export function computeRotationPairSummary(
  teamA: TeamRecord,
  legsA: readonly ResolvedProjectionLeg[],
  teamB: TeamRecord,
  legsB: readonly ResolvedProjectionLeg[],
  gws: readonly number[],
): RotationPairSummary {
  const slots: RotationGwSlot[] = [];
  let sumGoals = 0;
  let hasGoals = false;
  let sumCs = 0;
  let hasCs = false;
  let measuredGws = 0;

  for (const gw of gws) {
    const aFix = legsA.filter((f) => f.gw === gw);
    const bFix = legsB.filter((f) => f.gw === gw);

    if (!aFix.length && !bFix.length) {
      slots.push({
        gw,
        selectedTeam: null,
        selectedLegs: [],
        benchTeam: null,
        benchLegs: [],
        bestGoals: null,
        bestCs: null,
        benchCs: null,
        benchGoals: null,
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
    const selectedLegs = pickA ? aFix : bFix;
    const selectedSummary = pickA ? aSum : bSum;
    const benchTeam = pickA ? teamB : teamA;
    const benchLegs = pickA ? bFix : aFix;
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
      selectedLegs,
      benchTeam: benchLegs.length ? benchTeam : null,
      benchLegs,
      bestGoals: selectedSummary.totalGoals,
      bestCs: selectedSummary.totalCleanSheets,
      benchCs: benchSummary.totalCleanSheets,
      benchGoals: benchSummary.totalGoals,
    });
  }

  return {
    slots,
    totalBestGoals: hasGoals ? sumGoals : null,
    totalBestCs: hasCs ? sumCs : null,
    measuredGws,
  };
}
