// Team projections (Goals & %CS) tab on the Fixture matrix page.
// Renders two dedicated, ultra-compact full-viewport-ready tables stacked sequentially:
//   1. Goal Projection (sequential Deep Blue = high -> Grey = low)
//   2. Clean Sheet %   (canonical Green = high -> Neutral -> Red = low, with 2-club rotation)
// Beyond `runBounds.to` (10 / 15 GWs), schedule-only fixtures derive display-time Goal & %CS
// proxies from the selected vintage's published team lambdas (`fixture-ease-proxy-v1`), colouring
// every GW column seamlessly while clearly labelling proxy provenance on hover.

import { Fragment, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Download, RotateCcw } from "lucide-react";
import { TeamBadge } from "@/components/Avatars";
import { DecisionTableFullscreen } from "@/components/DecisionTableFullscreen";
import { InsightSummaryPanel } from "@/components/InsightSummaryPanel";
import { MultiSelectFilter } from "@/components/MultiSelectFilter";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import type {
  DashboardManifest,
  FixtureScheduleOverlay,
  ScheduleFixture,
  TeamFixture,
  TeamFormWindow,
  TeamObservedActualsRecord,
  TeamRecord,
  WindowLabel,
} from "@/data/types";
import { WINDOW_LABELS } from "@/data/types";
import { NULL_BUCKET_CLASS } from "@/lib/difficulty";
import { gwShortDayMonthLabels } from "@/lib/competitiveCalendar";
import {
  compactInsightScope,
  formWindowScope,
  insightFact,
  publishedInsightProvenance,
} from "@/lib/insights";
import { formatDisplayDateTime, useLanguage } from "@/lib/i18n";
import {
  SCHEDULE_EASE_PROXY_FORMULA,
  buildOpponentStrength,
} from "@/lib/opponentStrength";
import {
  teamActualDetailsForGameweeks,
  teamActualGameweekLabel,
  teamFormLabel,
  type TeamActualFixtureDetail,
  type TeamActualGameweek,
} from "@/lib/teamActuals";
import {
  CS_BUCKET_CLASSES,
  CS_PROJECTION_LEGEND,
  GOAL_BUCKET_CLASSES,
  GOALS_PROJECTION_LEGEND,
  computeRotationPairSummary,
  gwCellSortValue,
  matchesProjectionVenue,
  projectedCsBucket,
  projectedGoalsBucket,
  resolveClubProjectionLegs,
  summarizeTeamProjections,
  type ProjectionHorizon,
  type ProjectionMetricKind,
  type ProjectionVenue,
  type ResolvedProjectionLeg,
  type TeamProjectionHorizonSummary,
} from "@/lib/teamProjections";

const ROLLING_ACTUAL_SCOPE = "rolling-five";

const FORM_WINDOW_LABEL: Record<WindowLabel, string> = {
  last_3: "Last 3",
  last_5: "Last 5",
  last_10: "Last 10",
  season_to_date: "Season",
};

const fmt = (value: number | null | undefined, digits = 2) =>
  value == null || !Number.isFinite(value) ? "–" : value.toFixed(digits);

const fmtPct = (prob: number | null | undefined) =>
  prob == null || !Number.isFinite(prob) ? "–" : `${Math.round(prob * 100)}%`;

const venueLabel = (wasHome: boolean | null) =>
  wasHome == null ? "" : wasHome ? "(H)" : "(A)";

function legEnvironmentLabels(leg: ResolvedProjectionLeg): string[] {
  const labels: string[] = [];
  if (leg.environment_selector && leg.environment_selector !== "SDP_PRIMARY") {
    const reason = leg.environment_selector
      .replace(/^SDP_|_FALLBACK$/g, "")
      .toLowerCase();
    labels.push(`SDP fallback (${reason})`);
  }
  if (leg.stage_a_league_average_team) labels.push("1.0× cold-start");
  return labels;
}

type TableSortKey = "team" | "total" | `gw-${number}`;

interface ProjectionClubRow {
  team: TeamRecord;
  filteredModelled: TeamFixture[];
  legs: ResolvedProjectionLeg[];
  summary: TeamProjectionHorizonSummary;
  form: TeamFormWindow | null;
  formLabel: string | null;
  actualDetails: TeamActualFixtureDetail[];
}

function ProjectionMetricCell({
  legs,
  teamName,
  gw,
  kind,
  modelGwFrom,
  modelGwTo,
  compactFullscreen = false,
}: {
  legs: ResolvedProjectionLeg[];
  teamName: string;
  gw: number;
  kind: ProjectionMetricKind;
  modelGwFrom: number;
  modelGwTo: number;
  compactFullscreen?: boolean;
}) {
  const { lang, tx } = useLanguage();
  const inGw = legs.filter((f) => f.gw === gw);
  const minWidthClass = compactFullscreen ? "min-w-[78px]" : "min-w-[88px]";

  if (!inGw.length) {
    return (
      <span
        data-testid={`${kind}-blank-slot`}
        data-gw={gw}
        title={`GW${gw}: no fixture`}
        className={`inline-flex h-6 w-full ${minWidthClass} items-center justify-center rounded px-1.5 text-[10px] leading-none ${NULL_BUCKET_CLASS}`}
      >
        BGW
      </span>
    );
  }

  return (
    <span
      data-testid={`${kind}-card-stack`}
      data-gw={gw}
      className={`inline-flex w-full ${minWidthClass} flex-col items-stretch gap-0.5`}
    >
      {inGw.map((leg) => {
        const venue = venueLabel(leg.was_home);
        const bucket =
          kind === "goals"
            ? projectedGoalsBucket(leg.lambda_for)
            : projectedCsBucket(leg.probability_clean_sheet);
        const palette = kind === "goals" ? GOAL_BUCKET_CLASSES : CS_BUCKET_CLASSES;
        const metricDisplay =
          kind === "goals"
            ? fmt(leg.lambda_for, 2)
            : fmtPct(leg.probability_clean_sheet);
        const envLabels = legEnvironmentLabels(leg);
        const kickoff = leg.kickoff_time
          ? formatDisplayDateTime(leg.kickoff_time, lang)
          : tx("Kickoff TBC", "รอยืนยันเวลาเตะ");
        const sourceTag = leg.isScheduleProxy
          ? `display proxy (${SCHEDULE_EASE_PROXY_FORMULA}) from GW${modelGwFrom}–GW${modelGwTo} team lambdas`
          : "published forecast";
        const ariaSummary =
          `${teamName} GW${leg.gw} vs ${leg.opponent_short_name} ${venue} (${sourceTag}): ` +
          `projected goals ${fmt(leg.lambda_for, 2)}, clean sheet ${fmtPct(leg.probability_clean_sheet)}`;

        return (
          <Tooltip key={leg.fixture}>
            <TooltipTrigger asChild>
              <button
                type="button"
                data-testid={
                  leg.isScheduleProxy
                    ? `${kind}-schedule-chip`
                    : `${kind}-projection-chip`
                }
                data-gw={leg.gw}
                data-bucket={bucket ?? "null"}
                data-source={leg.isScheduleProxy ? "proxy" : "modelled"}
                aria-label={ariaSummary}
                className={`inline-flex h-6 w-full items-center justify-between gap-1 rounded px-1.5 text-[11px] leading-none focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring ${
                  bucket ? palette[bucket] : NULL_BUCKET_CLASS
                }`}
              >
                <span className="truncate">
                  <span
                    className={
                      leg.was_home ? "font-semibold" : "font-medium opacity-90"
                    }
                  >
                    {leg.opponent_short_name}
                  </span>
                  {venue && (
                    <span className="ml-0.5 text-[9px] opacity-85">{venue}</span>
                  )}
                </span>
                <span className="font-bold tabular-nums">{metricDisplay}</span>
              </button>
            </TooltipTrigger>
            <TooltipContent side="top" className="block max-w-72 space-y-1 p-3 text-xs">
              <p className="font-semibold">
                {teamName} vs {leg.opponent_short_name} {venue} · GW{leg.gw}
              </p>
              <p>{kickoff}</p>
              <p className="tabular-nums">
                Projected goals: <strong>{fmt(leg.lambda_for, 2)}</strong> · Goals
                conceded: <strong>{fmt(leg.lambda_against, 2)}</strong>
              </p>
              <p className="tabular-nums">
                Clean sheet:{" "}
                <strong>
                  {leg.probability_clean_sheet == null
                    ? "–"
                    : `${(leg.probability_clean_sheet * 100).toFixed(1)}%`}
                </strong>{" "}
                · Official FDR: {leg.official_fdr ?? "–"}
              </p>
              {leg.isScheduleProxy && (
                <p className="text-muted-foreground">
                  Selected-vintage display proxy ({SCHEDULE_EASE_PROXY_FORMULA})
                  derived from GW{modelGwFrom}–GW{modelGwTo} team lambdas; no later
                  fixture-specific venue or rest adjustment.
                </p>
              )}
              {envLabels.map((note) => (
                <p key={note} className="text-muted-foreground">
                  {note}
                </p>
              ))}
            </TooltipContent>
          </Tooltip>
        );
      })}
    </span>
  );
}

function ExpandedActualRow({
  row,
  colSpan,
  formWindow,
  actualScope,
  actualGameweeks,
  actualScopeIncludesProvisional,
  provisionalCapturedAt,
  testIdPrefix,
}: {
  row: ProjectionClubRow;
  colSpan: number;
  formWindow: WindowLabel;
  actualScope: string;
  actualGameweeks: TeamActualGameweek[];
  actualScopeIncludesProvisional: boolean;
  provisionalCapturedAt: string | null;
  testIdPrefix: string;
}) {
  const obsXg = row.form?.team_xg_per_match ?? null;
  const obsXgc = row.form?.team_xgc_per_match ?? null;
  const deltaGoals =
    row.summary.avgGoals != null && obsXg != null
      ? row.summary.avgGoals - obsXg
      : null;

  return (
    <TableRow>
      <TableCell colSpan={colSpan} className="bg-muted/40 p-2.5">
        <div
          className="max-w-3xl space-y-2"
          data-testid={`${testIdPrefix}-actual-details-${row.team.team_code}`}
        >
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md border bg-card px-2.5 py-1.5 text-xs">
            <span className="font-semibold">
              {row.team.team_name} · Form ({FORM_WINDOW_LABEL[formWindow]}) vs Projected:
            </span>
            <span className="tabular-nums">
              Observed xG <strong>{fmt(obsXg, 2)}/m</strong> · xGC{" "}
              <strong>{fmt(obsXgc, 2)}/m</strong>
              {row.formLabel ? (
                <span className="ml-1 text-muted-foreground">({row.formLabel})</span>
              ) : null}
            </span>
            <span className="tabular-nums">
              Upcoming: <strong>{fmt(row.summary.avgGoals, 2)}G/m</strong>
              {deltaGoals != null && (
                <span className="ml-1 text-muted-foreground">
                  ({deltaGoals >= 0 ? "+" : ""}
                  {deltaGoals.toFixed(2)} vs form)
                </span>
              )}{" "}
              ·{" "}
              <strong>
                {row.summary.avgCleanSheetPct != null
                  ? `${Math.round(row.summary.avgCleanSheetPct)}%`
                  : "–"}{" "}
                avg CS
              </strong>
            </span>
          </div>

          <p className="text-xs font-medium">
            Recent results ·{" "}
            {actualScope === ROLLING_ACTUAL_SCOPE ? "Rolling 5" : actualScope}
            {actualGameweeks.length > 0
              ? ` · shared window ${actualGameweeks.map(teamActualGameweekLabel).join(", ")}`
              : ""}
          </p>

          {actualScopeIncludesProvisional && (
            <p className="rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
              Includes provisional live results captured{" "}
              {provisionalCapturedAt
                ? new Date(provisionalCapturedAt).toISOString().replace("T", " ").slice(0, 16)
                : "recently"}{" "}
              UTC.
            </p>
          )}

          {row.actualDetails.length === 0 ? (
            <p className="py-1 text-xs text-muted-foreground">
              No ended results are available for this club in the selected Actual scope and
              shared five-gameweek window.
            </p>
          ) : (
            <Table aria-label={`${row.team.team_name} recent results`}>
              <TableHeader>
                <TableRow>
                  <TableHead className="h-7 px-2 text-[11px]">Season / GW / date</TableHead>
                  <TableHead className="h-7 px-2 text-[11px]">Opponent</TableHead>
                  <TableHead className="h-7 px-2 text-[11px]">Status</TableHead>
                  <TableHead className="h-7 px-2 text-[11px]">GF</TableHead>
                  <TableHead className="h-7 px-2 text-[11px]">GA</TableHead>
                  <TableHead className="h-7 px-2 text-[11px]">xG</TableHead>
                  <TableHead className="h-7 px-2 text-[11px]">xGC</TableHead>
                  <TableHead className="h-7 px-2 text-[11px]">BPS sum</TableHead>
                  <TableHead className="h-7 px-2 text-[11px]">DC sum</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {row.actualDetails.map((actual) => (
                  <TableRow key={`${actual.season}-${actual.fixture}`}>
                    <TableCell className="px-2 py-0.5 text-[11px] tabular-nums">
                      {actual.season} GW{actual.gw} · {actual.kickoff_time.slice(0, 10)}
                    </TableCell>
                    <TableCell className="px-2 py-0.5 text-[11px]">
                      {actual.opponent_short_name} ({actual.was_home ? "H" : "A"})
                    </TableCell>
                    <TableCell className="px-2 py-0.5 text-[11px]">
                      {actual.outcome_status === "provisional" ? (
                        <span className="rounded border border-amber-400 bg-amber-50 px-1 text-[9px] font-medium text-amber-800 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200">
                          Provisional
                        </span>
                      ) : (
                        <span className="text-muted-foreground">Final</span>
                      )}
                    </TableCell>
                    <TableCell className="px-2 py-0.5 text-[11px] tabular-nums">
                      {actual.goals_for}
                    </TableCell>
                    <TableCell className="px-2 py-0.5 text-[11px] tabular-nums">
                      {actual.goals_against}
                    </TableCell>
                    <TableCell className="px-2 py-0.5 text-[11px] tabular-nums">
                      {fmt(actual.team_xg, 2)}
                    </TableCell>
                    <TableCell className="px-2 py-0.5 text-[11px] tabular-nums">
                      {fmt(actual.team_xgc, 2)}
                    </TableCell>
                    <TableCell className="px-2 py-0.5 text-[11px] tabular-nums">
                      {fmt(actual.team_bps, 0)}
                    </TableCell>
                    <TableCell className="px-2 py-0.5 text-[11px] tabular-nums">
                      {fmt(actual.defensive_contribution, 0)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </div>
      </TableCell>
    </TableRow>
  );
}

function sortProjectionRows(
  rows: readonly ProjectionClubRow[],
  sortKey: TableSortKey,
  sortDesc: boolean,
  kind: ProjectionMetricKind,
): ProjectionClubRow[] {
  const metricOf = (row: ProjectionClubRow): number | null => {
    if (sortKey === "total") {
      return kind === "goals" ? row.summary.totalGoals : row.summary.totalCleanSheets;
    }
    if (sortKey.startsWith("gw-")) {
      const gw = Number(sortKey.slice(3));
      return gwCellSortValue(
        row.legs.filter((f) => f.gw === gw),
        kind,
      );
    }
    return null;
  };

  return [...rows].sort((left, right) => {
    if (sortKey === "team") {
      const cmp =
        left.team.team_name.localeCompare(right.team.team_name) ||
        left.team.team_code - right.team.team_code;
      return sortDesc ? -cmp : cmp;
    }
    const lVal = metricOf(left);
    const rVal = metricOf(right);
    if (lVal == null && rVal == null) {
      return left.team.team_name.localeCompare(right.team.team_name);
    }
    if (lVal == null) return 1;
    if (rVal == null) return -1;
    if (lVal !== rVal) {
      return sortDesc ? rVal - lVal : lVal - rVal;
    }
    return left.team.team_name.localeCompare(right.team.team_name);
  });
}

export interface TeamProjectionsMatrixProps {
  teams: TeamRecord[];
  schedule: FixtureScheduleOverlay;
  fixtureStartGw: number;
  scheduleMaxGw: number;
  runBounds: { from: number; to: number; season: string | null };
  teamOptions: { value: number; label: string; searchText: string }[];
  selectedTeamCodes: number[];
  onSelectedTeamCodesChange: (codes: number[]) => void;
  formWindow: WindowLabel;
  onFormWindowChange: (window: WindowLabel) => void;
  actualScope: string;
  actualSeasonOptions: string[];
  onActualScopeChange: (scope: string) => void;
  actualGameweeks: TeamActualGameweek[];
  actualScopeIncludesProvisional: boolean;
  provisionalCapturedAt: string | null;
  actualByTeamCode: ReadonlyMap<number, TeamObservedActualsRecord[]>;
  sdpPrimaryCount: number;
  sdpFallbackCount: number;
  coldStartTeams: string[];
  manifest: DashboardManifest | null;
  activeRunMeta: { run_id: string; season: string; as_of?: string };
}

export function TeamProjectionsMatrix({
  teams,
  schedule,
  fixtureStartGw,
  scheduleMaxGw,
  runBounds,
  teamOptions,
  selectedTeamCodes,
  onSelectedTeamCodesChange,
  formWindow,
  onFormWindowChange,
  actualScope,
  actualSeasonOptions,
  onActualScopeChange,
  actualGameweeks,
  actualScopeIncludesProvisional,
  provisionalCapturedAt,
  actualByTeamCode,
  sdpPrimaryCount,
  sdpFallbackCount,
  coldStartTeams,
  manifest,
  activeRunMeta,
}: TeamProjectionsMatrixProps) {
  const { tx } = useLanguage();
  const [horizon, setHorizon] = useState<ProjectionHorizon>(5);
  const [venue, setVenue] = useState<ProjectionVenue>("all");

  const [goalsSortKey, setGoalsSortKey] = useState<TableSortKey>("total");
  const [goalsSortDesc, setGoalsSortDesc] = useState(true);
  const [goalsExpanded, setGoalsExpanded] = useState<Set<number>>(new Set());

  const [csSortKey, setCsSortKey] = useState<TableSortKey>("total");
  const [csSortDesc, setCsSortDesc] = useState(true);
  const [csExpanded, setCsExpanded] = useState<Set<number>>(new Set());
  const [pairCodes, setPairCodes] = useState<number[]>([]);

  const gwFrom = fixtureStartGw;
  const gwTo = Math.max(gwFrom, Math.min(gwFrom + horizon - 1, scheduleMaxGw));
  const visibleGws = useMemo(
    () => Array.from({ length: gwTo - gwFrom + 1 }, (_, idx) => gwFrom + idx),
    [gwFrom, gwTo],
  );

  const opponentStrength = useMemo(() => buildOpponentStrength(teams), [teams]);
  const strengthOf = useMemo(
    () => (code: number) => opponentStrength.get(code) ?? null,
    [opponentStrength],
  );

  const scheduleByTeam = useMemo(() => {
    const map = new Map<number, ScheduleFixture[]>();
    for (const st of schedule.teams) {
      if (st.season === runBounds.season) {
        map.set(st.team_code, st.fixtures);
      }
    }
    return map;
  }, [schedule.teams, runBounds.season]);

  // Earliest dated kickoff per GW for the GW column subtitle: the current official
  // schedule owns the dates, the vintage's own fixtures backfill GWs it never dates.
  // Undated GWs stay absent rather than being given an invented date.
  const gwDates = useMemo(
    () =>
      gwShortDayMonthLabels(
        [...scheduleByTeam.values()].flat(),
        teams.flatMap((team) => team.fixtures),
      ),
    [scheduleByTeam, teams],
  );

  const validTeamCodes = useMemo(
    () => new Set(teams.map((t) => t.team_code)),
    [teams],
  );
  const activePairCodes = useMemo(
    () => pairCodes.filter((c) => validTeamCodes.has(c)).slice(0, 2),
    [pairCodes, validTeamCodes],
  );

  // Full un-filtered club legs map so 2-club rotation still works even when Team filter is set
  const allClubLegsByCode = useMemo(() => {
    const map = new Map<number, ResolvedProjectionLeg[]>();
    for (const team of teams) {
      const modelled = team.fixtures.filter(
        (f) =>
          f.gw >= gwFrom &&
          f.gw <= gwTo &&
          matchesProjectionVenue(f.was_home, venue),
      );
      const scheduleOnly = (scheduleByTeam.get(team.team_code) ?? []).filter(
        (s) =>
          s.gw > runBounds.to &&
          s.gw >= gwFrom &&
          s.gw <= gwTo &&
          matchesProjectionVenue(s.was_home, venue),
      );
      map.set(
        team.team_code,
        resolveClubProjectionLegs(team.team_code, modelled, scheduleOnly, strengthOf),
      );
    }
    return map;
  }, [teams, gwFrom, gwTo, venue, scheduleByTeam, runBounds.to, strengthOf]);

  const clubRows = useMemo<ProjectionClubRow[]>(() => {
    return teams
      .filter(
        (t) =>
          selectedTeamCodes.length === 0 || selectedTeamCodes.includes(t.team_code),
      )
      .map((team) => {
        const filteredModelled = team.fixtures.filter(
          (f) =>
            f.gw >= gwFrom &&
            f.gw <= gwTo &&
            matchesProjectionVenue(f.was_home, venue),
        );
        const legs = allClubLegsByCode.get(team.team_code) ?? [];
        return {
          team,
          filteredModelled,
          legs,
          summary: summarizeTeamProjections(legs),
          form: team.form ? team.form.windows[formWindow] : null,
          formLabel: teamFormLabel(team.form, formWindow),
          actualDetails: teamActualDetailsForGameweeks(
            actualByTeamCode.get(team.team_code) ?? [],
            actualGameweeks,
          ),
        };
      });
  }, [
    teams,
    selectedTeamCodes,
    gwFrom,
    gwTo,
    venue,
    allClubLegsByCode,
    formWindow,
    actualByTeamCode,
    actualGameweeks,
  ]);

  const sortedGoalRows = useMemo(
    () => sortProjectionRows(clubRows, goalsSortKey, goalsSortDesc, "goals"),
    [clubRows, goalsSortKey, goalsSortDesc],
  );

  const sortedCsRows = useMemo(
    () => sortProjectionRows(clubRows, csSortKey, csSortDesc, "cs"),
    [clubRows, csSortKey, csSortDesc],
  );

  const rotationSummary = useMemo(() => {
    if (activePairCodes.length !== 2) return null;
    const teamA = teams.find((t) => t.team_code === activePairCodes[0]);
    const teamB = teams.find((t) => t.team_code === activePairCodes[1]);
    if (!teamA || !teamB) return null;
    return {
      teamA,
      teamB,
      result: computeRotationPairSummary(
        teamA,
        allClubLegsByCode.get(teamA.team_code) ?? [],
        teamB,
        allClubLegsByCode.get(teamB.team_code) ?? [],
        visibleGws,
      ),
    };
  }, [activePairCodes, teams, allClubLegsByCode, visibleGws]);

  const toggleGoalsSort = (nextKey: TableSortKey) => {
    if (goalsSortKey === nextKey) setGoalsSortDesc((prev) => !prev);
    else {
      setGoalsSortKey(nextKey);
      setGoalsSortDesc(nextKey !== "team");
    }
  };

  const toggleCsSort = (nextKey: TableSortKey) => {
    if (csSortKey === nextKey) setCsSortDesc((prev) => !prev);
    else {
      setCsSortKey(nextKey);
      setCsSortDesc(nextKey !== "team");
    }
  };

  const toggleExpanded = (
    setter: React.Dispatch<React.SetStateAction<Set<number>>>,
    code: number,
  ) => {
    setter((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };

  const togglePairClub = (teamCode: number) => {
    setPairCodes((prev) => {
      const clean = prev.filter((c) => validTeamCodes.has(c));
      if (clean.includes(teamCode)) return clean.filter((c) => c !== teamCode);
      if (clean.length >= 2) return [clean[1], teamCode];
      return [...clean, teamCode];
    });
  };

  const exportTableCsv = (kind: ProjectionMetricKind, rows: ProjectionClubRow[]) => {
    const esc = (s: string) =>
      `"${(/^[=+@\-\t\r]/.test(s) ? "'" + s : s).replaceAll('"', '""')}"`;
    const header =
      kind === "goals"
        ? [
            "Club",
            `Proj Goals (GW${gwFrom}-GW${gwTo})`,
            "Avg Goals/m",
            ...visibleGws.map((gw) => `GW${gw}`),
          ]
        : [
            "Club",
            `Exp CS (GW${gwFrom}-GW${gwTo})`,
            "Avg CS %",
            ...visibleGws.map((gw) => `GW${gw}`),
          ];
    const body = rows.map((row) => [
      row.team.team_name,
      kind === "goals"
        ? fmt(row.summary.totalGoals, 2)
        : fmt(row.summary.totalCleanSheets, 2),
      kind === "goals"
        ? fmt(row.summary.avgGoals, 2)
        : row.summary.avgCleanSheetPct == null
          ? "–"
          : `${row.summary.avgCleanSheetPct.toFixed(1)}%`,
      ...visibleGws.map((gw) => {
        const inGw = row.legs.filter((f) => f.gw === gw);
        if (inGw.length) {
          return inGw
            .map((leg) => {
              const suffix = leg.isScheduleProxy ? " (proxy)" : "";
              return kind === "goals"
                ? `${leg.opponent_short_name} ${venueLabel(leg.was_home)} ${fmt(leg.lambda_for, 2)}${suffix}`
                : `${leg.opponent_short_name} ${venueLabel(leg.was_home)} ${fmtPct(leg.probability_clean_sheet)}${suffix}`;
            })
            .join(" / ");
        }
        return "BGW";
      }),
    ]);
    const csv = "\uFEFF" + [header, ...body].map((r) => r.map(esc).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `team-${kind === "goals" ? "goal-projection" : "clean-sheet-pct"}-${activeRunMeta.season}-GW${gwFrom}-GW${gwTo}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  // Deterministic insight facts (strictly over directly published modelled rows)
  const modelledPairs = sortedGoalRows.flatMap((row) =>
    row.filteredModelled.map((fixture) => ({ team: row.team, fixture })),
  );
  const proxyLegCount = sortedGoalRows.reduce(
    (sum, row) => sum + row.legs.filter((l) => l.isScheduleProxy).length,
    0,
  );
  const topGoalsClub = sortedGoalRows.find((r) => r.summary.totalGoals != null);
  const topCsClub = sortedCsRows.find((r) => r.summary.totalCleanSheets != null);
  const singleBestGoalFixture = [...modelledPairs]
    .filter((p) => p.fixture.lambda_for != null)
    .sort((a, b) => (b.fixture.lambda_for ?? 0) - (a.fixture.lambda_for ?? 0))[0];

  const insightFacts = [
    insightFact(
      "coverage.projection_rows",
      "coverage",
      tx(
        `${modelledPairs.length} modelled team-fixture projections and ${proxyLegCount} later-schedule display-proxy legs are visible across GW${gwFrom}–GW${gwTo}.`,
        `มีตัวเลขจากโมเดลโดยตรง ${modelledPairs.length} นัด${proxyLegCount > 0 ? ` และค่าประมาณการโปรแกรมระยะยาวอีก ${proxyLegCount} นัด` : ""} ในช่วง GW${gwFrom}–GW${gwTo}`,
      ),
      ["fixture_matrix.json"],
    ),
    ...(topGoalsClub && topGoalsClub.summary.totalGoals != null
      ? [
          insightFact(
            "rank.highest_total_goals",
            "rank",
            tx(
              `${topGoalsClub.team.team_name} leads projected goals across GW${gwFrom}–GW${gwTo} at ${topGoalsClub.summary.totalGoals.toFixed(2)} (${fmt(topGoalsClub.summary.avgGoals, 2)}/match).`,
              `${topGoalsClub.team.team_name} นำโด่งเรื่องคาดการณ์ประตูรวมช่วง GW${gwFrom}–GW${gwTo} ที่ ${topGoalsClub.summary.totalGoals.toFixed(2)} ประตู (เฉลี่ย ${fmt(topGoalsClub.summary.avgGoals, 2)} ลูก/นัด)`,
            ),
            ["fixture_matrix.json"],
          ),
        ]
      : []),
    ...(topCsClub && topCsClub.summary.totalCleanSheets != null
      ? [
          insightFact(
            "rank.highest_expected_cs",
            "rank",
            tx(
              `${topCsClub.team.team_name} leads expected clean sheets across GW${gwFrom}–GW${gwTo} at ${topCsClub.summary.totalCleanSheets.toFixed(2)} (${Math.round(topCsClub.summary.avgCleanSheetPct ?? 0)}% avg).`,
              `${topCsClub.team.team_name} เต็งหนึ่งเรื่องโอกาสคลีนชีตรวมช่วง GW${gwFrom}–GW${gwTo} ที่ ${topCsClub.summary.totalCleanSheets.toFixed(2)} นัด (เฉลี่ย ${Math.round(topCsClub.summary.avgCleanSheetPct ?? 0)}% ต่อนัด)`,
            ),
            ["fixture_matrix.json"],
          ),
        ]
      : []),
    ...(singleBestGoalFixture && singleBestGoalFixture.fixture.lambda_for != null
      ? [
          insightFact(
            "rank.highest_single_fixture_goals",
            "rank",
            tx(
              `${singleBestGoalFixture.team.team_name} vs ${singleBestGoalFixture.fixture.opponent_short_name} (GW${singleBestGoalFixture.fixture.gw}) has the highest directly published single-fixture projected goals at ${singleBestGoalFixture.fixture.lambda_for.toFixed(2)}.`,
              `คู่ที่โมเดลมองว่ามีลุ้นยิงกระจายสุดในนัดเดียวคือ ${singleBestGoalFixture.team.team_name} เจอ ${singleBestGoalFixture.fixture.opponent_short_name} (GW${singleBestGoalFixture.fixture.gw}) ที่ ${singleBestGoalFixture.fixture.lambda_for.toFixed(2)} ประตู`,
            ),
            ["fixture_matrix.json"],
          ),
        ]
      : []),
  ];

  const insightCaveats = [
    tx(
      `Within GW${runBounds.from}–GW${runBounds.to}, projected goals (λ for) and clean-sheet probabilities (%CS) come directly from the selected immutable forecast vintage.`,
      `ช่วง GW${runBounds.from}–GW${runBounds.to} ดึงตัวเลขคาดการณ์ประตูและ %CS จากโมเดลโดยตรง`,
    ),
    tx(
      `Beyond GW${runBounds.to}, official schedule cards use the selected-vintage display proxy (${SCHEDULE_EASE_PROXY_FORMULA}) composed from GW${runBounds.from}–GW${runBounds.to} club attack and defence lambdas.`,
      `นัดที่เกิน GW${runBounds.to} ขึ้นไป ใช้ค่าประมาณการความคมเกมรุก/ความเหนียวเกมรับของทีมมาช่วยลงสีให้เห็นแนวโน้มล่วงหน้า`,
    ),
    tx(
      "2-club rotation totals pick the higher clean-sheet club in each gameweek as a planning aid and do not alter underlying probabilities.",
      "โหมดจับคู่สลับ 2 ทีม จะเลือกทีมที่ %CS สูงกว่าในแต่ละ GW มาบวกรวมกันเพื่อช่วยวางแผนสลับโกล/กองหลังงบประหยัด",
    ),
  ];

  const multiTeamInsightUnavailableReason =
    selectedTeamCodes.length > 1
      ? "AI explanation is unavailable while multiple teams are selected because the renderer accepts only one club. Deterministic facts remain available."
      : undefined;

  const arrow = (activeKey: TableSortKey, desc: boolean, col: TableSortKey) =>
    activeKey === col ? (desc ? " ↓" : " ↑") : "";

  const hasProxyGws = gwTo > runBounds.to;

  return (
    <section className="space-y-4" aria-label="Team projected goals and clean sheets">
      {/* Shared Compact Filter Bar */}
      <div className="space-y-1.5 rounded-lg border bg-card px-3 py-2 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <MultiSelectFilter
              label={tx("Team", "ทีม")}
              ariaLabel="Team filter"
              allLabel={tx("All teams", "ทุกทีม")}
              options={teamOptions}
              selected={selectedTeamCodes}
              onChange={(codes) => {
                onSelectedTeamCodesChange(codes);
                setGoalsExpanded(new Set());
                setCsExpanded(new Set());
              }}
              searchable
              searchLabel={tx("Search teams", "พิมพ์ค้นหาทีม")}
              emptyLabel={tx("No teams match that search", "ไม่เจอทีมที่ค้นหา")}
              className="text-sm text-muted-foreground"
            />

            <div className="flex items-center gap-1.5 text-muted-foreground">
              <span className="text-xs font-medium">{tx("Venue", "สนาม")}</span>
              <ToggleGroup
                type="single"
                size="sm"
                variant="outline"
                value={venue}
                onValueChange={(v) => {
                  if (v) setVenue(v as ProjectionVenue);
                }}
                aria-label="Projection venue"
              >
                <ToggleGroupItem value="all">{tx("All", "ทั้งหมด")}</ToggleGroupItem>
                <ToggleGroupItem value="home">{tx("Home", "เหย้า")}</ToggleGroupItem>
                <ToggleGroupItem value="away">{tx("Away", "เยือน")}</ToggleGroupItem>
              </ToggleGroup>
            </div>

            <div className="flex items-center gap-1.5 text-muted-foreground">
              <span className="text-xs font-medium">{tx("Horizon", "ดูล่วงหน้า")}</span>
              <ToggleGroup
                type="single"
                size="sm"
                variant="outline"
                value={String(horizon)}
                onValueChange={(v) => {
                  if (v) setHorizon(Number(v) as ProjectionHorizon);
                }}
                aria-label="Projection horizon"
              >
                {([3, 5, 10, 15] as const).map((n) => (
                  <ToggleGroupItem key={n} value={String(n)}>
                    {n} GWs
                  </ToggleGroupItem>
                ))}
              </ToggleGroup>
            </div>

            <div className="flex items-center gap-1.5 text-muted-foreground">
              <span className="text-xs font-medium">{tx("Form", "ฟอร์ม")}</span>
              <Select
                value={formWindow}
                onValueChange={(v) => onFormWindowChange(v as WindowLabel)}
              >
                <SelectTrigger size="sm" className="w-28" aria-label="Form window">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {WINDOW_LABELS.map((label) => (
                    <SelectItem key={label} value={label}>
                      {FORM_WINDOW_LABEL[label]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {actualSeasonOptions.length > 0 && (
              <div className="flex items-center gap-1.5 text-muted-foreground">
                <span className="text-xs font-medium">{tx("Actual scope", "ผลแข่งย้อนหลัง")}</span>
                <Select value={actualScope} onValueChange={onActualScopeChange}>
                  <SelectTrigger size="sm" className="w-32" aria-label="Actual scope">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={ROLLING_ACTUAL_SCOPE}>Rolling 5</SelectItem>
                    {actualSeasonOptions.map((season) => (
                      <SelectItem key={season} value={season}>
                        {season}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setHorizon(5);
                setVenue("all");
                setGoalsSortKey("total");
                setGoalsSortDesc(true);
                setCsSortKey("total");
                setCsSortDesc(true);
                setPairCodes([]);
                onSelectedTeamCodesChange([]);
              }}
            >
              <RotateCcw className="size-3.5" /> {tx("Reset", "รีเซ็ต")}
            </Button>
          </div>
        </div>
      </div>

      {/* ========================================================================
          TABLE 1: GOAL PROJECTION (Attack — Deep Blue = High, Grey = Low)
         ======================================================================== */}
      <DecisionTableFullscreen
        label={tx("Goal projection table", "โพยคาดการณ์ประตูเกมรุก (Goal Projection)")}
        captureContext={tx(
          `${activeRunMeta.season} · Goal Projection · GW${gwFrom}–GW${gwTo} · Forecast as of ${activeRunMeta.as_of ?? "unavailable"}.`,
          `${activeRunMeta.season} · โพยคาดการณ์ประตูรายนัด (ฟ้าเข้ม = ลุ้นยิงกระจาย) · ช่วง GW${gwFrom}–GW${gwTo} · โมเดลคำนวณเมื่อ ${activeRunMeta.as_of ?? "ไม่ระบุเวลา"}`,
        )}
      >
        {({ isFullscreen }) => (
          <div
            className={
              isFullscreen
                ? "flex min-h-0 flex-1 flex-col overflow-hidden bg-card"
                : "bg-card"
            }
          >
            <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b bg-card px-3 py-1.5 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-semibold whitespace-nowrap">{tx("Goal Projection", "คาดการณ์ประตู (Goal Projection)")}</h2>
                <span className="text-muted-foreground whitespace-nowrap">
                  {tx(
                    `GW${gwFrom}–GW${gwTo} · High = Deep Blue, Low = Grey`,
                    `GW${gwFrom}–GW${gwTo} · ฟ้าเข้ม = มีลุ้นยิงเยอะ, เทา = งานตึงมือ`,
                  )}
                </span>
                <span
                  className="flex flex-wrap items-center gap-1"
                  aria-label="Goal projection colour scale"
                >
                  {GOALS_PROJECTION_LEGEND.map((item) => (
                    <span
                      key={item.bucket}
                      className={`rounded px-1.5 py-0.5 text-[10px] font-semibold whitespace-nowrap ${GOAL_BUCKET_CLASSES[item.bucket]}`}
                    >
                      {item.label}
                    </span>
                  ))}
                </span>
              </div>
              <Button
                data-capture-exclude
                variant="outline"
                size="sm"
                className="h-7 px-2 text-xs"
                onClick={() => exportTableCsv("goals", sortedGoalRows)}
                disabled={!sortedGoalRows.length}
              >
                <Download className="size-3" /> CSV
              </Button>
            </div>

            <div
              className={
                isFullscreen
                  ? "min-h-0 flex-1 overflow-auto overscroll-contain"
                  : "overflow-x-auto"
              }
            >
              <TooltipProvider delayDuration={180}>
                <Table
                  aria-label="Goal projection"
                  className="w-full"
                  containerClassName="overflow-visible"
                >
                  <TableHeader>
                    <TableRow>
                      <TableHead className="sticky top-0 left-0 z-30 h-9 w-8 bg-muted px-1 text-xs">
                        <span className="sr-only">Expand row</span>
                      </TableHead>
                      <TableHead
                        className="sticky top-0 left-8 z-30 h-9 w-36 min-w-36 border-r bg-muted px-2 text-xs whitespace-nowrap"
                        aria-sort={
                          goalsSortKey === "team"
                            ? goalsSortDesc
                              ? "descending"
                              : "ascending"
                            : "none"
                        }
                      >
                        <button
                          type="button"
                          onClick={() => toggleGoalsSort("team")}
                          className="inline-flex items-center gap-0.5 text-left font-semibold"
                        >
                          Team{arrow(goalsSortKey, goalsSortDesc, "team")}
                        </button>
                      </TableHead>
                      <TableHead
                        className="sticky top-0 z-20 h-9 w-28 min-w-28 border-r bg-muted px-2 text-right text-xs whitespace-nowrap"
                        aria-sort={
                          goalsSortKey === "total"
                            ? goalsSortDesc
                              ? "descending"
                              : "ascending"
                            : "none"
                        }
                      >
                        <button
                          type="button"
                          onClick={() => toggleGoalsSort("total")}
                          title={`Total (and per-match average) projected goals across GW${gwFrom}–GW${gwTo}`}
                          className="inline-flex items-center gap-0.5 font-semibold"
                        >
                          Proj. Goals{arrow(goalsSortKey, goalsSortDesc, "total")}
                        </button>
                      </TableHead>
                      {visibleGws.map((gw) => {
                        const colKey: TableSortKey = `gw-${gw}`;
                        const shortDate = gwDates.get(gw);
                        return (
                          <TableHead
                            key={gw}
                            data-column-kind="gameweek"
                            className={`sticky top-0 z-20 h-9 ${
                              isFullscreen ? "min-w-[80px]" : "min-w-[96px]"
                            } bg-muted px-1 text-center text-xs whitespace-nowrap`}
                            aria-sort={
                              goalsSortKey === colKey
                                ? goalsSortDesc
                                  ? "descending"
                                  : "ascending"
                                : "none"
                            }
                          >
                            <button
                              type="button"
                              onClick={() => toggleGoalsSort(colKey)}
                              className="inline-flex flex-col items-center justify-center font-semibold"
                            >
                              <span className="leading-tight">
                                GW{gw}
                                {arrow(goalsSortKey, goalsSortDesc, colKey)}
                              </span>
                              {/* the separator space keeps the accessible name "GW1 22-Aug", not "GW122-Aug" */}
                              {shortDate != null && (
                                <>
                                  {" "}
                                  <span className="block text-[10px] leading-tight font-normal text-muted-foreground tabular-nums">
                                    {shortDate}
                                  </span>
                                </>
                              )}
                            </button>
                          </TableHead>
                        );
                      })}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {sortedGoalRows.map((row) => {
                      const isExpanded = goalsExpanded.has(row.team.team_code);
                      return (
                        <Fragment key={row.team.team_code}>
                          <TableRow>
                            <TableCell className="sticky left-0 z-10 w-8 bg-card px-1 py-0.5">
                              <Button
                                variant="ghost"
                                size="icon"
                                className="size-5"
                                aria-label={
                                  isExpanded
                                    ? `Collapse ${row.team.team_name} goal projection results`
                                    : `Expand ${row.team.team_name} goal projection results`
                                }
                                onClick={() =>
                                  toggleExpanded(setGoalsExpanded, row.team.team_code)
                                }
                              >
                                {isExpanded ? (
                                  <ChevronDown className="size-3.5" />
                                ) : (
                                  <ChevronRight className="size-3.5" />
                                )}
                              </Button>
                            </TableCell>
                            <TableCell className="sticky left-8 z-10 w-36 min-w-36 border-r bg-card px-2 py-0.5 text-xs whitespace-nowrap">
                              <div className="flex items-center gap-1.5">
                                <TeamBadge
                                  teamCode={row.team.team_code}
                                  shortName={row.team.short_name}
                                  size="sm"
                                />
                                <span className="truncate font-medium">
                                  {row.team.team_name}
                                </span>
                              </div>
                            </TableCell>
                            <TableCell className="border-r px-2 py-0.5 text-right text-xs tabular-nums whitespace-nowrap">
                              <span className="font-semibold text-foreground">
                                {fmt(row.summary.totalGoals, 2)}
                              </span>
                              {row.summary.avgGoals != null && (
                                <span className="ml-1 text-[10px] text-muted-foreground">
                                  ({row.summary.avgGoals.toFixed(2)})
                                </span>
                              )}
                            </TableCell>
                            {visibleGws.map((gw) => (
                              <TableCell
                                key={gw}
                                data-column-kind="gameweek"
                                className="px-1 py-0.5 text-center align-middle whitespace-nowrap"
                              >
                                <ProjectionMetricCell
                                  legs={row.legs}
                                  teamName={row.team.team_name}
                                  gw={gw}
                                  kind="goals"
                                  modelGwFrom={runBounds.from}
                                  modelGwTo={runBounds.to}
                                  compactFullscreen={isFullscreen}
                                />
                              </TableCell>
                            ))}
                          </TableRow>
                          {isExpanded && (
                            <ExpandedActualRow
                              row={row}
                              colSpan={3 + visibleGws.length}
                              formWindow={formWindow}
                              actualScope={actualScope}
                              actualGameweeks={actualGameweeks}
                              actualScopeIncludesProvisional={
                                actualScopeIncludesProvisional
                              }
                              provisionalCapturedAt={provisionalCapturedAt}
                              testIdPrefix="goals"
                            />
                          )}
                        </Fragment>
                      );
                    })}
                  </TableBody>
                </Table>
              </TooltipProvider>
            </div>
          </div>
        )}
      </DecisionTableFullscreen>

      {/* Optional 2-Club GK/DEF Rotation Pair Banner right above Clean Sheet % Table */}
      {rotationSummary && (
        <div
          data-testid="rotation-pair-banner"
          className="space-y-2 rounded-lg border border-primary/50 bg-secondary/40 p-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-2 font-semibold">
              <TeamBadge
                teamCode={rotationSummary.teamA.team_code}
                shortName={rotationSummary.teamA.short_name}
                size="sm"
              />
              <span>{rotationSummary.teamA.team_name}</span>
              <span className="text-muted-foreground">+</span>
              <TeamBadge
                teamCode={rotationSummary.teamB.team_code}
                shortName={rotationSummary.teamB.short_name}
                size="sm"
              />
              <span>{rotationSummary.teamB.team_name}</span>
              <span className="font-normal text-muted-foreground">
                · {tx("Best-of-pair GK/DEF rotation", "จับคู่สลับโกล/กองหลัง (เลือกทีมที่โอกาสดีกว่าในแต่ละวีค)")}
              </span>
            </div>
            <div className="flex items-center gap-3 font-semibold tabular-nums">
              <span>
                {tx("Combined best:", "รวมเมื่อสลับลง:")}{" "}
                {rotationSummary.result.totalBestCs != null
                  ? `${rotationSummary.result.totalBestCs.toFixed(2)} Exp. CS`
                  : "–"}{" "}
                ·{" "}
                {rotationSummary.result.totalBestGoals != null
                  ? `${rotationSummary.result.totalBestGoals.toFixed(2)} Proj. Goals`
                  : "–"}
              </span>
              <Button
                variant="outline"
                size="sm"
                className="h-6 px-2 text-xs"
                onClick={() => setPairCodes([])}
              >
                {tx("Clear pair", "ล้างคู่ที่เลือก")}
              </Button>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3 md:grid-cols-5">
            {rotationSummary.result.slots.map((slot) => {
              if (!slot.selectedTeam) {
                return (
                  <div
                    key={slot.gw}
                    className="rounded border border-dashed bg-card/70 px-2 py-1.5 text-xs text-muted-foreground"
                  >
                    <div className="font-semibold text-foreground">GW{slot.gw}</div>
                    <div className="text-[11px]">No matching fixture</div>
                  </div>
                );
              }
              const tier = projectedCsBucket(slot.bestCs);
              const oppText = slot.selectedLegs
                .map((f) => `${f.opponent_short_name} ${venueLabel(f.was_home)}`)
                .join(", ");
              return (
                <div
                  key={slot.gw}
                  className={`rounded border px-2 py-1.5 text-xs ${
                    tier ? CS_BUCKET_CLASSES[tier] : "bg-card text-foreground"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1 font-semibold">
                    <span>
                      GW{slot.gw}: {slot.selectedTeam.short_name}
                    </span>
                    <span className="font-normal">{oppText}</span>
                  </div>
                  <div className="mt-0.5 flex items-center justify-between text-[11px] tabular-nums">
                    <span className="font-semibold">
                      {fmtPct(slot.bestCs)} CS · {fmt(slot.bestGoals, 2)}G
                    </span>
                    {slot.benchTeam && (
                      <span className="opacity-80">
                        Bench {slot.benchTeam.short_name} ({fmtPct(slot.benchCs)})
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ========================================================================
          TABLE 2: CLEAN SHEET (%CS) (Defense — Green = High, Red = Low)
         ======================================================================== */}
      <DecisionTableFullscreen
        label={tx("Clean sheet % table", "โพยโอกาสคลีนชีตเกมรับ (%CS)")}
        captureContext={tx(
          `${activeRunMeta.season} · Clean Sheet % · GW${gwFrom}–GW${gwTo} · Forecast as of ${activeRunMeta.as_of ?? "unavailable"}.`,
          `${activeRunMeta.season} · โพยโอกาสคลีนชีต (%CS) รายนัด (เขียว = ลุ้นคลีนชีตอุ่นใจ) · ช่วง GW${gwFrom}–GW${gwTo} · โมเดลคำนวณเมื่อ ${activeRunMeta.as_of ?? "ไม่ระบุเวลา"}`,
        )}
      >
        {({ isFullscreen }) => (
          <div
            className={
              isFullscreen
                ? "flex min-h-0 flex-1 flex-col overflow-hidden bg-card"
                : "bg-card"
            }
          >
            <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b bg-card px-3 py-1.5 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-semibold whitespace-nowrap">{tx("Clean Sheet (%CS)", "โอกาสคลีนชีต (%CS)")}</h2>
                <span className="text-muted-foreground whitespace-nowrap">
                  {tx(
                    `GW${gwFrom}–GW${gwTo} · High = Green, Low = Red · Tick 2 clubs for rotation`,
                    `GW${gwFrom}–GW${gwTo} · เขียว = ลุ้นคลีนชีตสูง, แดง = เสี่ยงโดนเจาะ · ติ๊ก 2 ทีมเพื่อลองจับคู่สลับโกล/หลังได้`,
                  )}
                </span>
                <span
                  className="flex flex-wrap items-center gap-1"
                  aria-label="Clean sheet colour scale"
                >
                  {CS_PROJECTION_LEGEND.map((item) => (
                    <span
                      key={item.bucket}
                      className={`rounded px-1.5 py-0.5 text-[10px] font-semibold whitespace-nowrap ${CS_BUCKET_CLASSES[item.bucket]}`}
                    >
                      {item.label}
                    </span>
                  ))}
                </span>
              </div>
              <div data-capture-exclude className="flex items-center gap-1.5">
                {activePairCodes.length > 0 && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="h-7 px-2 text-xs"
                    onClick={() => setPairCodes([])}
                  >
                    Clear pair ({activePairCodes.length}/2)
                  </Button>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  className="h-7 px-2 text-xs"
                  onClick={() => exportTableCsv("cs", sortedCsRows)}
                  disabled={!sortedCsRows.length}
                >
                  <Download className="size-3" /> CSV
                </Button>
              </div>
            </div>

            <div
              className={
                isFullscreen
                  ? "min-h-0 flex-1 overflow-auto overscroll-contain"
                  : "overflow-x-auto"
              }
            >
              <TooltipProvider delayDuration={180}>
                <Table
                  aria-label="Clean sheet %"
                  className="w-full"
                  containerClassName="overflow-visible"
                >
                  <TableHeader>
                    <TableRow>
                      <TableHead className="sticky top-0 left-0 z-30 h-9 w-14 bg-muted px-1.5 text-xs">
                        <span className="sr-only">Expand and rotation pair</span>
                      </TableHead>
                      <TableHead
                        className="sticky top-0 left-14 z-30 h-9 w-36 min-w-36 border-r bg-muted px-2 text-xs whitespace-nowrap"
                        aria-sort={
                          csSortKey === "team"
                            ? csSortDesc
                              ? "descending"
                              : "ascending"
                            : "none"
                        }
                      >
                        <button
                          type="button"
                          onClick={() => toggleCsSort("team")}
                          className="inline-flex items-center gap-0.5 text-left font-semibold"
                        >
                          Team{arrow(csSortKey, csSortDesc, "team")}
                        </button>
                      </TableHead>
                      <TableHead
                        className="sticky top-0 z-20 h-9 w-28 min-w-28 border-r bg-muted px-2 text-right text-xs whitespace-nowrap"
                        aria-sort={
                          csSortKey === "total"
                            ? csSortDesc
                              ? "descending"
                              : "ascending"
                            : "none"
                        }
                      >
                        <button
                          type="button"
                          onClick={() => toggleCsSort("total")}
                          title={`Expected clean sheets (sum of CS probabilities) and average CS % across GW${gwFrom}–GW${gwTo}`}
                          className="inline-flex items-center gap-0.5 font-semibold"
                        >
                          Exp. CS{arrow(csSortKey, csSortDesc, "total")}
                        </button>
                      </TableHead>
                      {visibleGws.map((gw) => {
                        const colKey: TableSortKey = `gw-${gw}`;
                        const shortDate = gwDates.get(gw);
                        return (
                          <TableHead
                            key={gw}
                            data-column-kind="gameweek"
                            className={`sticky top-0 z-20 h-9 ${
                              isFullscreen ? "min-w-[80px]" : "min-w-[96px]"
                            } bg-muted px-1 text-center text-xs whitespace-nowrap`}
                            aria-sort={
                              csSortKey === colKey
                                ? csSortDesc
                                  ? "descending"
                                  : "ascending"
                                : "none"
                            }
                          >
                            <button
                              type="button"
                              onClick={() => toggleCsSort(colKey)}
                              className="inline-flex flex-col items-center justify-center font-semibold"
                            >
                              <span className="leading-tight">
                                GW{gw}
                                {arrow(csSortKey, csSortDesc, colKey)}
                              </span>
                              {/* the separator space keeps the accessible name "GW1 22-Aug", not "GW122-Aug" */}
                              {shortDate != null && (
                                <>
                                  {" "}
                                  <span className="block text-[10px] leading-tight font-normal text-muted-foreground tabular-nums">
                                    {shortDate}
                                  </span>
                                </>
                              )}
                            </button>
                          </TableHead>
                        );
                      })}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {sortedCsRows.map((row) => {
                      const isExpanded = csExpanded.has(row.team.team_code);
                      const isPaired = activePairCodes.includes(row.team.team_code);
                      return (
                        <Fragment key={row.team.team_code}>
                          <TableRow className={isPaired ? "bg-secondary/25" : undefined}>
                            <TableCell className="sticky left-0 z-10 w-14 bg-card px-1.5 py-0.5">
                              <div className="flex items-center gap-1">
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="size-5"
                                  aria-label={
                                    isExpanded
                                      ? `Collapse ${row.team.team_name} clean sheet results`
                                      : `Expand ${row.team.team_name} clean sheet results`
                                  }
                                  onClick={() =>
                                    toggleExpanded(setCsExpanded, row.team.team_code)
                                  }
                                >
                                  {isExpanded ? (
                                    <ChevronDown className="size-3.5" />
                                  ) : (
                                    <ChevronRight className="size-3.5" />
                                  )}
                                </Button>
                                <input
                                  type="checkbox"
                                  checked={isPaired}
                                  onChange={() => togglePairClub(row.team.team_code)}
                                  aria-label={`Compare ${row.team.team_name} in rotation pair`}
                                  title="Select up to 2 clubs to compare best-of-pair GK/DEF rotation"
                                  className="size-3.5 accent-primary"
                                />
                              </div>
                            </TableCell>
                            <TableCell className="sticky left-14 z-10 w-36 min-w-36 border-r bg-card px-2 py-0.5 text-xs whitespace-nowrap">
                              <div className="flex items-center gap-1.5">
                                <TeamBadge
                                  teamCode={row.team.team_code}
                                  shortName={row.team.short_name}
                                  size="sm"
                                />
                                <span className="truncate font-medium">
                                  {row.team.team_name}
                                </span>
                              </div>
                            </TableCell>
                            <TableCell className="border-r px-2 py-0.5 text-right text-xs tabular-nums whitespace-nowrap">
                              <span className="font-semibold text-foreground">
                                {fmt(row.summary.totalCleanSheets, 2)}
                              </span>
                              {row.summary.avgCleanSheetPct != null && (
                                <span className="ml-1 text-[10px] text-muted-foreground">
                                  ({Math.round(row.summary.avgCleanSheetPct)}%)
                                </span>
                              )}
                            </TableCell>
                            {visibleGws.map((gw) => (
                              <TableCell
                                key={gw}
                                data-column-kind="gameweek"
                                className="px-1 py-0.5 text-center align-middle whitespace-nowrap"
                              >
                                <ProjectionMetricCell
                                  legs={row.legs}
                                  teamName={row.team.team_name}
                                  gw={gw}
                                  kind="cs"
                                  modelGwFrom={runBounds.from}
                                  modelGwTo={runBounds.to}
                                  compactFullscreen={isFullscreen}
                                />
                              </TableCell>
                            ))}
                          </TableRow>
                          {isExpanded && (
                            <ExpandedActualRow
                              row={row}
                              colSpan={3 + visibleGws.length}
                              formWindow={formWindow}
                              actualScope={actualScope}
                              actualGameweeks={actualGameweeks}
                              actualScopeIncludesProvisional={
                                actualScopeIncludesProvisional
                              }
                              provisionalCapturedAt={provisionalCapturedAt}
                              testIdPrefix="cs"
                            />
                          )}
                        </Fragment>
                      );
                    })}
                  </TableBody>
                </Table>
              </TooltipProvider>
            </div>
          </div>
        )}
      </DecisionTableFullscreen>

      {(hasProxyGws || sdpPrimaryCount > 0 || sdpFallbackCount > 0 || coldStartTeams.length > 0) && (
        <details className="rounded-lg border bg-card p-3 text-muted-foreground">
          <summary className="cursor-pointer text-sm font-medium focus-visible:outline-2">{tx("Model coverage & technical notes", "รายละเอียดโมเดลและที่มาของตัวเลข")}</summary>
          <div className="mt-2 space-y-2">
            {(sdpPrimaryCount > 0 || sdpFallbackCount > 0 || coldStartTeams.length > 0) && (
              <span
                className="rounded-full border px-2 py-0.5 text-xs text-muted-foreground"
                aria-label="Forecast environment coverage"
              >
                {[
                  sdpPrimaryCount + sdpFallbackCount > 0 &&
                    `SDP V2 · ${sdpPrimaryCount} primary · ${sdpFallbackCount} fallback`,
                  coldStartTeams.length > 0 &&
                    `1.0× cold-start · ${coldStartTeams.join(", ")}`,
                ]
                  .filter(Boolean)
                  .join(" | ")}
              </span>
            )}
            {hasProxyGws && (
              <p className="text-xs text-muted-foreground">
                {tx(
                  `GW${runBounds.to + 1}–GW${gwTo} use the selected-vintage display proxy (${SCHEDULE_EASE_PROXY_FORMULA}) derived from GW${runBounds.from}–GW${runBounds.to} club attack/defence lambdas so long-range fixture swings colour consistently. Hover any card for exact provenance.`,
                  `สำหรับนัดไกลตั้งแต่ GW${runBounds.to + 1}–GW${gwTo} ระบบคำนวณค่าประมาณการจากความคมเกมรุก/ความเหนียวเกมรับของแต่ละทีมในช่วง GW${runBounds.from}–GW${runBounds.to} มาลงสีให้เห็นจังหวะเปลี่ยนโปรแกรมล่วงหน้าชัดๆ`,
                )}
              </p>
            )}
          </div>
        </details>
      )}
      <InsightSummaryPanel
        items={insightFacts}
        caveats={insightCaveats}
        remote={{
          page: "fixture_matrix",
          provenance: publishedInsightProvenance(manifest, activeRunMeta),
          scope: compactInsightScope({
            gw_from: gwFrom,
            gw_to: gwTo,
            team_code:
              selectedTeamCodes.length === 1 ? selectedTeamCodes[0] : undefined,
            view: "overall",
            venue,
            form_window: formWindowScope(formWindow),
          }),
          localScopeKey: JSON.stringify({
            tab: "projections-split",
            runId: activeRunMeta.run_id,
            horizon,
            venue,
            formWindow,
            goalsSortKey,
            goalsSortDesc,
            csSortKey,
            csSortDesc,
            selectedTeamCodes,
          }),
          unavailableReason: multiTeamInsightUnavailableReason,
        }}
      />
    </section>
  );
}
