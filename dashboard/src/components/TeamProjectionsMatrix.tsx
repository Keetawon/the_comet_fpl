// Team projections (Goals & %CS) tab on the Fixture matrix page.
// Displays published fixture-level projected goals (lambda_for) and clean-sheet probability
// alongside opponent and venue per gameweek, using the dashboard's canonical BUCKET_CLASSES
// palette so attack and defence signals never conflict inside a single solid-tinted cell.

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
import { BUCKET_CLASSES, NULL_BUCKET_CLASS } from "@/lib/difficulty";
import {
  compactInsightScope,
  formWindowScope,
  insightFact,
  publishedInsightProvenance,
} from "@/lib/insights";
import { fixtureEnvironmentLabels } from "@/lib/opponentStrength";
import {
  teamActualDetailsForGameweeks,
  teamActualGameweekLabel,
  teamFormLabel,
  type TeamActualFixtureDetail,
  type TeamActualGameweek,
} from "@/lib/teamActuals";
import {
  computeRotationPairSummary,
  gwCellSortValue,
  matchesProjectionVenue,
  projectedCsBucket,
  projectedGoalsBucket,
  projectionLegendForLens,
  summarizeTeamProjections,
  type ProjectionHorizon,
  type ProjectionLens,
  type ProjectionVenue,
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

type SortKey = "team" | "sumGoals" | "sumCs" | `gw-${number}`;

interface ProjectionClubRow {
  team: TeamRecord;
  filtered: TeamFixture[];
  scheduleOnly: ScheduleFixture[];
  summary: TeamProjectionHorizonSummary;
  form: TeamFormWindow | null;
  formLabel: string | null;
  actualDetails: TeamActualFixtureDetail[];
}

function ProjectionGwCell({
  fixtures,
  scheduleOnly,
  teamName,
  gw,
  lens,
  modelGwTo,
}: {
  fixtures: TeamFixture[];
  scheduleOnly: ScheduleFixture[];
  teamName: string;
  gw: number;
  lens: ProjectionLens;
  modelGwTo: number;
}) {
  const inGw = fixtures.filter((f) => f.gw === gw);
  const scheduleInGw = scheduleOnly.filter((f) => f.gw === gw);

  if (!inGw.length && !scheduleInGw.length) {
    return (
      <span
        data-testid="projection-blank-slot"
        data-gw={gw}
        title={`GW${gw}: no fixture`}
        className={`inline-flex h-11 w-24 items-center justify-center rounded-md text-[10px] ${NULL_BUCKET_CLASS}`}
      >
        BGW · GW{gw}
      </span>
    );
  }

  return (
    <span
      data-testid="projection-card-stack"
      data-gw={gw}
      className="inline-flex w-24 flex-col items-stretch gap-1"
    >
      {inGw.length > 1 && (
        <span className="rounded bg-secondary px-1 py-0.5 text-center text-[9px] font-semibold text-secondary-foreground">
          DGW · {inGw.length} legs
        </span>
      )}
      {inGw.map((f) => {
        const venue = venueLabel(f.was_home);
        const goalBucket = projectedGoalsBucket(f.lambda_for);
        const csBucket = projectedCsBucket(f.probability_clean_sheet);
        const envLabels = fixtureEnvironmentLabels(f);
        const kickoff = f.kickoff_time
          ? f.kickoff_time.replace("T", " ").slice(0, 16) + " UTC"
          : "Kickoff TBC";
        const ariaSummary =
          `${teamName} GW${f.gw} vs ${f.opponent_short_name} ${venue}: ` +
          `projected goals ${fmt(f.lambda_for, 2)}, clean sheet ${fmtPct(f.probability_clean_sheet)}`;

        const cardBody =
          lens === "combined" ? (
            <button
              type="button"
              data-testid="projection-chip"
              data-gw={f.gw}
              data-goal-bucket={goalBucket ?? "null"}
              data-cs-bucket={csBucket ?? "null"}
              aria-label={ariaSummary}
              className="w-full overflow-hidden rounded-md border bg-card text-center shadow-2xs focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring"
            >
              <span className="flex items-center justify-center gap-0.5 border-b bg-muted/50 px-1 py-0.5 text-[10px] leading-tight">
                <span className={f.was_home ? "font-semibold text-foreground" : "font-medium text-muted-foreground"}>
                  {f.opponent_short_name}
                </span>
                {venue && <span className="text-[9px] text-muted-foreground">{venue}</span>}
              </span>
              <span className="grid grid-cols-2 divide-x border-border text-[10px] leading-tight tabular-nums">
                <span
                  className={`px-1 py-1 font-semibold ${
                    goalBucket ? BUCKET_CLASSES[goalBucket] : NULL_BUCKET_CLASS
                  }`}
                >
                  {fmt(f.lambda_for, 2)}
                </span>
                <span
                  className={`px-1 py-1 font-semibold ${
                    csBucket ? BUCKET_CLASSES[csBucket] : NULL_BUCKET_CLASS
                  }`}
                >
                  {fmtPct(f.probability_clean_sheet)}
                </span>
              </span>
            </button>
          ) : lens === "goals" ? (
            <button
              type="button"
              data-testid="projection-chip"
              data-gw={f.gw}
              data-goal-bucket={goalBucket ?? "null"}
              aria-label={ariaSummary}
              className={`flex w-full flex-col justify-center rounded-md px-1.5 py-1 text-center focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring ${
                goalBucket ? BUCKET_CLASSES[goalBucket] : NULL_BUCKET_CLASS
              }`}
            >
              <span className="flex items-center justify-between text-[9px] leading-tight">
                <span className="font-semibold">
                  {f.opponent_short_name} {venue}
                </span>
                <span className="opacity-85">{fmtPct(f.probability_clean_sheet)}</span>
              </span>
              <span className="mt-0.5 text-xs font-bold leading-tight tabular-nums">
                {fmt(f.lambda_for, 2)} <span className="text-[9px] font-normal">G</span>
              </span>
            </button>
          ) : (
            <button
              type="button"
              data-testid="projection-chip"
              data-gw={f.gw}
              data-cs-bucket={csBucket ?? "null"}
              aria-label={ariaSummary}
              className={`flex w-full flex-col justify-center rounded-md px-1.5 py-1 text-center focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring ${
                csBucket ? BUCKET_CLASSES[csBucket] : NULL_BUCKET_CLASS
              }`}
            >
              <span className="flex items-center justify-between text-[9px] leading-tight">
                <span className="font-semibold">
                  {f.opponent_short_name} {venue}
                </span>
                <span className="opacity-85">{fmt(f.lambda_for, 2)}G</span>
              </span>
              <span className="mt-0.5 text-xs font-bold leading-tight tabular-nums">
                {fmtPct(f.probability_clean_sheet)} <span className="text-[9px] font-normal">CS</span>
              </span>
            </button>
          );

        return (
          <Tooltip key={f.fixture}>
            <TooltipTrigger asChild>{cardBody}</TooltipTrigger>
            <TooltipContent side="top" className="block max-w-72 space-y-1 p-3 text-xs">
              <p className="font-semibold">
                {teamName} vs {f.opponent_short_name} {venue} · GW{f.gw}
              </p>
              <p>{kickoff}</p>
              <p className="tabular-nums">
                Projected goals: <strong>{fmt(f.lambda_for, 2)}</strong> · Goals conceded:{" "}
                <strong>{fmt(f.lambda_against, 2)}</strong>
              </p>
              <p className="tabular-nums">
                Clean sheet:{" "}
                <strong>
                  {f.probability_clean_sheet == null
                    ? "–"
                    : `${(f.probability_clean_sheet * 100).toFixed(1)}%`}
                </strong>{" "}
                · Official FDR: {f.official_fdr ?? "–"}
              </p>
              {envLabels.map((note) => (
                <p key={note} className="text-muted-foreground">
                  {note}
                </p>
              ))}
            </TooltipContent>
          </Tooltip>
        );
      })}

      {scheduleInGw.map((s) => {
        const venue = venueLabel(s.was_home);
        const kickoff = s.kickoff_time
          ? s.kickoff_time.replace("T", " ").slice(0, 16) + " UTC"
          : "Kickoff TBC";
        const note =
          `GW${s.gw} vs ${s.opponent_short_name} ${venue}: official schedule beyond ` +
          `modelled GW${modelGwTo} horizon (FDR ${s.official_fdr ?? "–"}, ${kickoff}); ` +
          `no fixture-specific projected goals or %CS published.`;
        return (
          <span
            key={s.fixture}
            data-testid="projection-schedule-chip"
            data-gw={s.gw}
            title={note}
            aria-label={note}
            className="inline-flex h-11 w-full flex-col justify-center rounded-md border border-dashed bg-muted/50 px-1 text-center text-muted-foreground"
          >
            <span className="text-[10px] font-semibold leading-tight text-foreground">
              {s.opponent_short_name} <span className="font-normal text-muted-foreground">{venue}</span>
            </span>
            <span className="text-[9px] leading-tight tabular-nums">
              Sched · FDR {s.official_fdr ?? "–"}
            </span>
          </span>
        );
      })}
    </span>
  );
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
  const [lens, setLens] = useState<ProjectionLens>("combined");
  const [horizon, setHorizon] = useState<ProjectionHorizon>(5);
  const [venue, setVenue] = useState<ProjectionVenue>("all");
  const [sortKey, setSortKey] = useState<SortKey>("sumGoals");
  const [sortDesc, setSortDesc] = useState(true);
  const [pairCodes, setPairCodes] = useState<number[]>([]);
  const [expandedCodes, setExpandedCodes] = useState<Set<number>>(new Set());

  const gwFrom = fixtureStartGw;
  const gwTo = Math.max(gwFrom, Math.min(gwFrom + horizon - 1, scheduleMaxGw));
  const visibleGws = useMemo(
    () => Array.from({ length: gwTo - gwFrom + 1 }, (_, idx) => gwFrom + idx),
    [gwFrom, gwTo],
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

  const validTeamCodes = useMemo(
    () => new Set(teams.map((t) => t.team_code)),
    [teams],
  );
  const activePairCodes = useMemo(
    () => pairCodes.filter((c) => validTeamCodes.has(c)).slice(0, 2),
    [pairCodes, validTeamCodes],
  );

  const clubRows = useMemo<ProjectionClubRow[]>(() => {
    return teams
      .filter(
        (t) =>
          selectedTeamCodes.length === 0 || selectedTeamCodes.includes(t.team_code),
      )
      .map((team) => {
        const filtered = team.fixtures
          .filter(
            (f) =>
              f.gw >= gwFrom &&
              f.gw <= gwTo &&
              matchesProjectionVenue(f.was_home, venue),
          )
          .sort(
            (a, b) =>
              a.gw - b.gw ||
              (a.kickoff_time ?? "").localeCompare(b.kickoff_time ?? "") ||
              a.fixture - b.fixture,
          );
        const scheduleOnly = (scheduleByTeam.get(team.team_code) ?? [])
          .filter(
            (s) =>
              s.gw > runBounds.to &&
              s.gw >= gwFrom &&
              s.gw <= gwTo &&
              matchesProjectionVenue(s.was_home, venue),
          )
          .sort(
            (a, b) =>
              a.gw - b.gw ||
              (a.kickoff_time ?? "").localeCompare(b.kickoff_time ?? "") ||
              a.fixture - b.fixture,
          );
        return {
          team,
          filtered,
          scheduleOnly,
          summary: summarizeTeamProjections(filtered),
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
    scheduleByTeam,
    runBounds.to,
    formWindow,
    actualByTeamCode,
    actualGameweeks,
  ]);

  const sortedRows = useMemo(() => {
    const metricOf = (row: ProjectionClubRow): number | null => {
      if (sortKey === "sumGoals") return row.summary.totalGoals;
      if (sortKey === "sumCs") return row.summary.totalCleanSheets;
      if (sortKey.startsWith("gw-")) {
        const gw = Number(sortKey.slice(3));
        return gwCellSortValue(
          row.filtered.filter((f) => f.gw === gw),
          lens,
        );
      }
      return null;
    };

    return [...clubRows].sort((left, right) => {
      if (sortKey === "team") {
        const cmp =
          left.team.team_name.localeCompare(right.team.team_name) ||
          left.team.team_code - right.team.team_code;
        return sortDesc ? -cmp : cmp;
      }
      const lVal = metricOf(left);
      const rVal = metricOf(right);
      // Null / unmeasured rows always sink below measured rows regardless of direction.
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
  }, [clubRows, sortKey, sortDesc, lens]);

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
        teamB,
        scheduleByTeam,
        visibleGws,
        runBounds.to,
        venue,
        lens,
      ),
    };
  }, [activePairCodes, teams, scheduleByTeam, visibleGws, runBounds.to, venue, lens]);

  const toggleSort = (nextKey: SortKey) => {
    if (sortKey === nextKey) {
      setSortDesc((prev) => !prev);
    } else {
      setSortKey(nextKey);
      setSortDesc(nextKey !== "team");
    }
  };

  const togglePairClub = (teamCode: number) => {
    setPairCodes((prev) => {
      const clean = prev.filter((c) => validTeamCodes.has(c));
      if (clean.includes(teamCode)) {
        return clean.filter((c) => c !== teamCode);
      }
      if (clean.length >= 2) {
        return [clean[1], teamCode];
      }
      return [...clean, teamCode];
    });
  };

  const toggleExpand = (teamCode: number) => {
    setExpandedCodes((prev) => {
      const next = new Set(prev);
      if (next.has(teamCode)) next.delete(teamCode);
      else next.add(teamCode);
      return next;
    });
  };

  const exportCsv = () => {
    const esc = (s: string) =>
      `"${(/^[=+@\-\t\r]/.test(s) ? "'" + s : s).replaceAll('"', '""')}"`;
    const header = [
      "Club",
      `Proj Goals (GW${gwFrom}-GW${Math.min(gwTo, runBounds.to)})`,
      "Avg Goals/m",
      `Exp CS (GW${gwFrom}-GW${Math.min(gwTo, runBounds.to)})`,
      "Avg CS %",
      ...visibleGws.map((gw) => `GW${gw}`),
    ];
    const body = sortedRows.map((row) => [
      row.team.team_name,
      fmt(row.summary.totalGoals, 2),
      fmt(row.summary.avgGoals, 2),
      fmt(row.summary.totalCleanSheets, 2),
      row.summary.avgCleanSheetPct == null
        ? "–"
        : `${row.summary.avgCleanSheetPct.toFixed(1)}%`,
      ...visibleGws.map((gw) => {
        const inGw = row.filtered.filter((f) => f.gw === gw);
        if (inGw.length) {
          return inGw
            .map(
              (f) =>
                `${f.opponent_short_name} ${venueLabel(f.was_home)} | ${fmt(f.lambda_for, 2)}G | ${fmtPct(f.probability_clean_sheet)} CS`,
            )
            .join(" / ");
        }
        const sched = row.scheduleOnly.filter((s) => s.gw === gw);
        if (sched.length) {
          return sched
            .map(
              (s) =>
                `${s.opponent_short_name} ${venueLabel(s.was_home)} (Schedule FDR ${s.official_fdr ?? "–"})`,
            )
            .join(" / ");
        }
        return "BGW";
      }),
    ]);
    const csv = "\uFEFF" + [header, ...body].map((r) => r.map(esc).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `team-goals-cs-${activeRunMeta.season}-GW${gwFrom}-GW${gwTo}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  // Deterministic insight facts for this projection view
  const modelledPairs = sortedRows.flatMap((row) =>
    row.filtered.map((fixture) => ({ team: row.team, fixture })),
  );
  const topGoalsClub = [...clubRows]
    .filter((r) => r.summary.totalGoals != null)
    .sort((a, b) => (b.summary.totalGoals ?? 0) - (a.summary.totalGoals ?? 0))[0];
  const topCsClub = [...clubRows]
    .filter((r) => r.summary.totalCleanSheets != null)
    .sort((a, b) => (b.summary.totalCleanSheets ?? 0) - (a.summary.totalCleanSheets ?? 0))[0];
  const singleBestGoalFixture = [...modelledPairs]
    .filter((p) => p.fixture.lambda_for != null)
    .sort((a, b) => (b.fixture.lambda_for ?? 0) - (a.fixture.lambda_for ?? 0))[0];

  const insightFacts = [
    insightFact(
      "coverage.projection_rows",
      "coverage",
      `${modelledPairs.length} modelled team-fixture projections are visible across GW${gwFrom}–GW${gwTo}.`,
      ["fixture_matrix.json"],
    ),
    ...(topGoalsClub && topGoalsClub.summary.totalGoals != null
      ? [
          insightFact(
            "rank.highest_total_goals",
            "rank",
            `${topGoalsClub.team.team_name} leads projected goals in this window at ${topGoalsClub.summary.totalGoals.toFixed(2)} (${fmt(topGoalsClub.summary.avgGoals, 2)}/match).`,
            ["fixture_matrix.json"],
          ),
        ]
      : []),
    ...(topCsClub && topCsClub.summary.totalCleanSheets != null
      ? [
          insightFact(
            "rank.highest_expected_cs",
            "rank",
            `${topCsClub.team.team_name} leads expected clean sheets in this window at ${topCsClub.summary.totalCleanSheets.toFixed(2)} (${Math.round(topCsClub.summary.avgCleanSheetPct ?? 0)}% avg).`,
            ["fixture_matrix.json"],
          ),
        ]
      : []),
    ...(singleBestGoalFixture && singleBestGoalFixture.fixture.lambda_for != null
      ? [
          insightFact(
            "rank.highest_single_fixture_goals",
            "rank",
            `${singleBestGoalFixture.team.team_name} vs ${singleBestGoalFixture.fixture.opponent_short_name} (GW${singleBestGoalFixture.fixture.gw}) has the highest single-fixture projected goals at ${singleBestGoalFixture.fixture.lambda_for.toFixed(2)}.`,
            ["fixture_matrix.json"],
          ),
        ]
      : []),
  ];

  const insightCaveats = [
    "Projected goals (λ for) and clean-sheet probabilities (%CS) come directly from the selected immutable forecast vintage.",
    "Horizon totals (Σ Goals and Exp. CS) sum all measured modelled fixtures in the visible range so Double and Blank Gameweeks weight naturally; unmodelled schedule-only fixtures beyond the forecast horizon are never zero-filled.",
    "2-club rotation totals pick the higher clean-sheet (or projected-goals in Attack lens) club in each gameweek as a planning aid and do not alter underlying probabilities.",
  ];

  const multiTeamInsightUnavailableReason =
    selectedTeamCodes.length > 1
      ? "AI explanation is unavailable while multiple teams are selected because the renderer accepts only one club. Deterministic facts remain available."
      : undefined;

  const legend = projectionLegendForLens(lens);
  const sortArrow = (key: SortKey) =>
    sortKey === key ? (sortDesc ? " ↓" : " ↑") : "";

  return (
    <section className="space-y-3" aria-label="Team projected goals and clean sheets">
      {/* Control & Legend Card */}
      <div className="space-y-3 rounded-lg border bg-card p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="font-semibold">Team projections · Goals &amp; %CS</h2>
            <p className="text-xs text-muted-foreground">
              {activeRunMeta.season} · GW{gwFrom}–GW{gwTo} · Directly published team goal
              expectations and clean-sheet probabilities per opponent.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {activePairCodes.length > 0 && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setPairCodes([])}
              >
                Clear pair ({activePairCodes.length}/2)
              </Button>
            )}
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setLens("combined");
                setHorizon(5);
                setVenue("all");
                setSortKey("sumGoals");
                setSortDesc(true);
                setPairCodes([]);
                onSelectedTeamCodesChange([]);
              }}
            >
              <RotateCcw className="size-3.5" /> Reset
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={exportCsv}
              disabled={!sortedRows.length}
            >
              <Download className="size-3.5" /> CSV
            </Button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
          <div className="flex items-center gap-2 text-muted-foreground">
            <span className="text-xs font-medium">Display</span>
            <ToggleGroup
              type="single"
              size="sm"
              variant="outline"
              value={lens}
              onValueChange={(value) => {
                if (!value) return;
                const next = value as ProjectionLens;
                setLens(next);
                if (next === "goals") {
                  setSortKey("sumGoals");
                  setSortDesc(true);
                } else if (next === "cs") {
                  setSortKey("sumCs");
                  setSortDesc(true);
                }
              }}
              aria-label="Projection display lens"
            >
              <ToggleGroupItem value="combined">Combined</ToggleGroupItem>
              <ToggleGroupItem value="goals">Projected goals</ToggleGroupItem>
              <ToggleGroupItem value="cs">Clean sheet %</ToggleGroupItem>
            </ToggleGroup>
          </div>

          <MultiSelectFilter
            label="Team"
            ariaLabel="Team filter"
            allLabel="All teams"
            options={teamOptions}
            selected={selectedTeamCodes}
            onChange={(codes) => {
              onSelectedTeamCodesChange(codes);
              setExpandedCodes(new Set());
            }}
            searchable
            searchLabel="Search teams"
            emptyLabel="No teams match that search"
            className="text-sm text-muted-foreground"
          />

          <div className="flex items-center gap-2 text-muted-foreground">
            <span className="text-xs font-medium">Venue</span>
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
              <ToggleGroupItem value="all">All</ToggleGroupItem>
              <ToggleGroupItem value="home">Home</ToggleGroupItem>
              <ToggleGroupItem value="away">Away</ToggleGroupItem>
            </ToggleGroup>
          </div>

          <div className="flex items-center gap-2 text-muted-foreground">
            <span className="text-xs font-medium">Horizon</span>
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
              {([3, 5, 10] as const).map((n) => (
                <ToggleGroupItem key={n} value={String(n)}>
                  {n} GWs
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </div>

          <div className="flex items-center gap-2 text-muted-foreground">
            <span className="text-xs font-medium">Form</span>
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
            <div className="flex items-center gap-2 text-muted-foreground">
              <span className="text-xs font-medium">Actual scope</span>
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

        {/* Legend & Environment Strip */}
        <div className="flex flex-wrap items-center gap-2 border-t pt-2 text-xs">
          <span className="font-medium text-muted-foreground">
            {lens === "combined"
              ? "Split-pill tiers (Left = Goals, Right = %CS):"
              : lens === "goals"
                ? "Projected goals tiers:"
                : "Clean sheet % tiers:"}
          </span>
          {legend.map((item) => (
            <span
              key={item.bucket}
              className={`rounded px-2 py-0.5 font-medium ${BUCKET_CLASSES[item.bucket]}`}
            >
              {item.label}
            </span>
          ))}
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
        </div>

        <p className="text-xs text-muted-foreground">
          Click <strong>Proj. Goals</strong>, <strong>Exp. CS</strong>, or any{" "}
          <strong>GW</strong> header to sort clubs. Tick any two clubs in the table to
          simulate a <strong>2-club GK/DEF rotation pair</strong> across the horizon.
          {gwTo > runBounds.to &&
            ` Beyond GW${runBounds.to}, fixtures show the official schedule opponent only (no unmodelled xG/%CS).`}
        </p>
      </div>

      {/* 2-Club Rotation Pair Banner */}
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
                · Best-of-pair rotation ({lens === "goals" ? "by Goals" : "by %CS"})
              </span>
            </div>
            <div className="font-semibold tabular-nums">
              Combined best:{" "}
              {rotationSummary.result.totalBestCs != null
                ? `${rotationSummary.result.totalBestCs.toFixed(2)} Exp. CS`
                : "–"}{" "}
              ·{" "}
              {rotationSummary.result.totalBestGoals != null
                ? `${rotationSummary.result.totalBestGoals.toFixed(2)} Proj. Goals`
                : "–"}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-5">
            {rotationSummary.result.slots.map((slot) => {
              if (!slot.selectedTeam) {
                return (
                  <div
                    key={slot.gw}
                    className="rounded-md border border-dashed bg-card/70 p-2 text-xs text-muted-foreground"
                  >
                    <div className="font-semibold text-foreground">GW{slot.gw}</div>
                    <div className="mt-0.5 text-[11px]">
                      {slot.scheduleOnlyNote ?? "No matching fixture"}
                    </div>
                  </div>
                );
              }
              const tier =
                lens === "goals"
                  ? projectedGoalsBucket(slot.bestGoals)
                  : projectedCsBucket(slot.bestCs);
              const oppText = slot.selectedFixtures
                .map((f) => `${f.opponent_short_name} ${venueLabel(f.was_home)}`)
                .join(", ");
              return (
                <div
                  key={slot.gw}
                  className={`rounded-md border p-2 text-xs ${
                    tier ? BUCKET_CLASSES[tier] : "bg-card text-foreground"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1 font-semibold">
                    <span>
                      GW{slot.gw}: {slot.selectedTeam.short_name}
                    </span>
                    <span className="font-normal">{oppText}</span>
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[11px] tabular-nums">
                    <span className="font-semibold">
                      {fmt(slot.bestGoals, 2)}G · {fmtPct(slot.bestCs)} CS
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

      {/* Main Projections Table with Fullscreen + PNG Capture */}
      <DecisionTableFullscreen
        label="Goals & %CS table"
        captureContext={`${activeRunMeta.season} · Goals & %CS (${lens}) · GW${gwFrom}–GW${gwTo} · Forecast as of ${activeRunMeta.as_of ?? "unavailable"}.`}
      >
        {({ isFullscreen }) => (
          <div
            className={`${
              isFullscreen ? "min-h-0 max-h-none flex-1" : "max-h-[calc(100vh-14rem)]"
            } overflow-auto overscroll-contain rounded-lg border bg-card`}
          >
            <TooltipProvider delayDuration={180}>
              <Table
                aria-label="Team projected goals and clean sheets"
                containerClassName="overflow-visible"
              >
                <TableHeader>
                  <TableRow>
                    <TableHead className="sticky top-0 left-0 z-30 h-10 w-16 bg-muted px-2 text-xs">
                      <span className="sr-only">Expand and pair controls</span>
                    </TableHead>
                    <TableHead
                      className="sticky top-0 left-16 z-30 h-10 min-w-36 border-r bg-muted px-2 text-xs whitespace-nowrap"
                      aria-sort={
                        sortKey === "team"
                          ? sortDesc
                            ? "descending"
                            : "ascending"
                          : "none"
                      }
                    >
                      <button
                        type="button"
                        onClick={() => toggleSort("team")}
                        className="inline-flex items-center gap-0.5 text-left font-semibold"
                      >
                        Team{sortArrow("team")}
                      </button>
                    </TableHead>
                    <TableHead
                      className="sticky top-0 z-20 h-10 bg-muted px-2.5 text-right text-xs whitespace-nowrap"
                      aria-sort={
                        sortKey === "sumGoals"
                          ? sortDesc
                            ? "descending"
                            : "ascending"
                          : "none"
                      }
                    >
                      <button
                        type="button"
                        onClick={() => toggleSort("sumGoals")}
                        title={`Total and per-match projected goals across modelled fixtures in GW${gwFrom}–GW${Math.min(gwTo, runBounds.to)}`}
                        className="inline-flex flex-col items-end leading-tight"
                      >
                        <span className="font-semibold">
                          Proj. Goals{sortArrow("sumGoals")}
                        </span>
                        <span className="text-[10px] font-normal text-muted-foreground">
                          Σ / match
                        </span>
                      </button>
                    </TableHead>
                    <TableHead
                      className="sticky top-0 z-20 h-10 border-r bg-muted px-2.5 text-right text-xs whitespace-nowrap"
                      aria-sort={
                        sortKey === "sumCs"
                          ? sortDesc
                            ? "descending"
                            : "ascending"
                          : "none"
                      }
                    >
                      <button
                        type="button"
                        onClick={() => toggleSort("sumCs")}
                        title={`Expected clean sheets (sum of CS probabilities) and average CS % across modelled fixtures in GW${gwFrom}–GW${Math.min(gwTo, runBounds.to)}`}
                        className="inline-flex flex-col items-end leading-tight"
                      >
                        <span className="font-semibold">
                          Exp. CS{sortArrow("sumCs")}
                        </span>
                        <span className="text-[10px] font-normal text-muted-foreground">
                          Σ / avg %
                        </span>
                      </button>
                    </TableHead>
                    {visibleGws.map((gw) => {
                      const colKey: SortKey = `gw-${gw}`;
                      const isModelled = gw <= runBounds.to;
                      return (
                        <TableHead
                          key={gw}
                          data-column-kind="gameweek"
                          className="sticky top-0 z-20 h-10 w-28 min-w-28 bg-muted px-1.5 text-center text-xs whitespace-nowrap"
                          aria-sort={
                            isModelled
                              ? sortKey === colKey
                                ? sortDesc
                                  ? "descending"
                                  : "ascending"
                                : "none"
                              : undefined
                          }
                        >
                          {isModelled ? (
                            <button
                              type="button"
                              onClick={() => toggleSort(colKey)}
                              className="inline-flex flex-col items-center leading-tight"
                            >
                              <span className="font-semibold">
                                GW{gw}
                                {sortArrow(colKey)}
                              </span>
                              <span className="text-[10px] font-normal text-muted-foreground">
                                {lens === "combined"
                                  ? "Goals | %CS"
                                  : lens === "goals"
                                    ? "Proj. Goals"
                                    : "Clean Sheet"}
                              </span>
                            </button>
                          ) : (
                            <span className="inline-flex flex-col items-center leading-tight">
                              <span className="font-semibold">GW{gw}</span>
                              <span className="text-[10px] font-normal text-muted-foreground">
                                Schedule
                              </span>
                            </span>
                          )}
                        </TableHead>
                      );
                    })}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {sortedRows.map((row) => {
                    const isExpanded = expandedCodes.has(row.team.team_code);
                    const isPaired = activePairCodes.includes(row.team.team_code);
                    const obsXg = row.form?.team_xg_per_match ?? null;
                    const obsXgc = row.form?.team_xgc_per_match ?? null;
                    const deltaGoals =
                      row.summary.avgGoals != null && obsXg != null
                        ? row.summary.avgGoals - obsXg
                        : null;

                    return (
                      <Fragment key={row.team.team_code}>
                        <TableRow className={isPaired ? "bg-secondary/25" : undefined}>
                          <TableCell className="sticky left-0 z-10 w-16 bg-card px-2 py-1.5">
                            <div className="flex items-center gap-1">
                              <Button
                                variant="ghost"
                                size="icon"
                                className="size-6"
                                aria-label={
                                  isExpanded
                                    ? `Collapse ${row.team.team_name} recent results`
                                    : `Expand ${row.team.team_name} recent results`
                                }
                                onClick={() => toggleExpand(row.team.team_code)}
                              >
                                {isExpanded ? (
                                  <ChevronDown className="size-4" />
                                ) : (
                                  <ChevronRight className="size-4" />
                                )}
                              </Button>
                              <input
                                type="checkbox"
                                checked={isPaired}
                                onChange={() => togglePairClub(row.team.team_code)}
                                aria-label={`Compare ${row.team.team_name} in rotation pair`}
                                title="Select up to 2 clubs to compare best-of-pair rotation"
                                className="size-3.5 accent-primary"
                              />
                            </div>
                          </TableCell>
                          <TableCell className="sticky left-16 z-10 min-w-36 border-r bg-card px-2 py-1.5 text-xs whitespace-nowrap">
                            <div className="flex items-center gap-1.5">
                              <TeamBadge
                                teamCode={row.team.team_code}
                                shortName={row.team.short_name}
                              />
                              <span className="font-medium">{row.team.team_name}</span>
                            </div>
                          </TableCell>
                          <TableCell className="px-2.5 py-1.5 text-right text-xs tabular-nums whitespace-nowrap">
                            <div className="font-semibold text-foreground">
                              {fmt(row.summary.totalGoals, 2)}
                            </div>
                            <div className="text-[10px] text-muted-foreground">
                              {row.summary.avgGoals != null
                                ? `${row.summary.avgGoals.toFixed(2)}/m`
                                : "–"}
                            </div>
                          </TableCell>
                          <TableCell className="border-r px-2.5 py-1.5 text-right text-xs tabular-nums whitespace-nowrap">
                            <div className="font-semibold text-foreground">
                              {fmt(row.summary.totalCleanSheets, 2)}
                            </div>
                            <div className="text-[10px] text-muted-foreground">
                              {row.summary.avgCleanSheetPct != null
                                ? `${Math.round(row.summary.avgCleanSheetPct)}%`
                                : "–"}
                            </div>
                          </TableCell>
                          {visibleGws.map((gw) => (
                            <TableCell
                              key={gw}
                              data-column-kind="gameweek"
                              className="px-1.5 py-1 text-center align-middle whitespace-nowrap"
                            >
                              <ProjectionGwCell
                                fixtures={row.filtered}
                                scheduleOnly={row.scheduleOnly}
                                teamName={row.team.team_name}
                                gw={gw}
                                lens={lens}
                                modelGwTo={runBounds.to}
                              />
                            </TableCell>
                          ))}
                        </TableRow>

                        {isExpanded && (
                          <TableRow>
                            <TableCell
                              colSpan={4 + visibleGws.length}
                              className="bg-muted/40 p-3"
                            >
                              <div
                                className="max-w-3xl space-y-2"
                                data-testid={`projection-actual-details-${row.team.team_code}`}
                              >
                                <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md border bg-card px-3 py-2 text-xs">
                                  <span className="font-semibold">
                                    {row.team.team_name} · Form ({FORM_WINDOW_LABEL[formWindow]}) vs
                                    Projected:
                                  </span>
                                  <span className="tabular-nums">
                                    Observed xG <strong>{fmt(obsXg, 2)}/m</strong> · xGC{" "}
                                    <strong>{fmt(obsXgc, 2)}/m</strong>
                                    {row.formLabel ? (
                                      <span className="ml-1 text-muted-foreground">
                                        ({row.formLabel})
                                      </span>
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
                                  {actualScope === ROLLING_ACTUAL_SCOPE
                                    ? "Rolling 5"
                                    : actualScope}
                                  {actualGameweeks.length > 0
                                    ? ` · shared window ${actualGameweeks
                                        .map(teamActualGameweekLabel)
                                        .join(", ")}`
                                    : ""}
                                </p>

                                {actualScopeIncludesProvisional && (
                                  <p className="rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
                                    Includes provisional live results captured{" "}
                                    {provisionalCapturedAt
                                      ? new Date(provisionalCapturedAt)
                                          .toISOString()
                                          .replace("T", " ")
                                          .slice(0, 16)
                                      : "recently"}{" "}
                                    UTC.
                                  </p>
                                )}

                                {row.actualDetails.length === 0 ? (
                                  <p className="py-1 text-xs text-muted-foreground">
                                    No ended results are available for this club in the selected
                                    Actual scope and shared five-gameweek window.
                                  </p>
                                ) : (
                                  <Table
                                    aria-label={`${row.team.team_name} recent results`}
                                  >
                                    <TableHeader>
                                      <TableRow>
                                        <TableHead className="h-7 px-2 text-[11px]">
                                          Season / GW / date
                                        </TableHead>
                                        <TableHead className="h-7 px-2 text-[11px]">
                                          Opponent
                                        </TableHead>
                                        <TableHead className="h-7 px-2 text-[11px]">
                                          Status
                                        </TableHead>
                                        <TableHead className="h-7 px-2 text-[11px]">GF</TableHead>
                                        <TableHead className="h-7 px-2 text-[11px]">GA</TableHead>
                                        <TableHead className="h-7 px-2 text-[11px]">xG</TableHead>
                                        <TableHead className="h-7 px-2 text-[11px]">xGC</TableHead>
                                        <TableHead className="h-7 px-2 text-[11px]">
                                          BPS sum
                                        </TableHead>
                                        <TableHead className="h-7 px-2 text-[11px]">
                                          DC sum
                                        </TableHead>
                                      </TableRow>
                                    </TableHeader>
                                    <TableBody>
                                      {row.actualDetails.map((actual) => (
                                        <TableRow key={`${actual.season}-${actual.fixture}`}>
                                          <TableCell className="px-2 py-1 text-[11px] tabular-nums">
                                            {actual.season} GW{actual.gw} ·{" "}
                                            {actual.kickoff_time.slice(0, 10)}
                                          </TableCell>
                                          <TableCell className="px-2 py-1 text-[11px]">
                                            {actual.opponent_short_name} (
                                            {actual.was_home ? "H" : "A"})
                                          </TableCell>
                                          <TableCell className="px-2 py-1 text-[11px]">
                                            {actual.outcome_status === "provisional" ? (
                                              <span className="rounded border border-amber-400 bg-amber-50 px-1 text-[9px] font-medium text-amber-800 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200">
                                                Provisional
                                              </span>
                                            ) : (
                                              <span className="text-muted-foreground">
                                                Final
                                              </span>
                                            )}
                                          </TableCell>
                                          <TableCell className="px-2 py-1 text-[11px] tabular-nums">
                                            {actual.goals_for}
                                          </TableCell>
                                          <TableCell className="px-2 py-1 text-[11px] tabular-nums">
                                            {actual.goals_against}
                                          </TableCell>
                                          <TableCell className="px-2 py-1 text-[11px] tabular-nums">
                                            {fmt(actual.team_xg, 2)}
                                          </TableCell>
                                          <TableCell className="px-2 py-1 text-[11px] tabular-nums">
                                            {fmt(actual.team_xgc, 2)}
                                          </TableCell>
                                          <TableCell className="px-2 py-1 text-[11px] tabular-nums">
                                            {fmt(actual.team_bps, 0)}
                                          </TableCell>
                                          <TableCell className="px-2 py-1 text-[11px] tabular-nums">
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
                        )}
                      </Fragment>
                    );
                  })}
                </TableBody>
              </Table>
            </TooltipProvider>
          </div>
        )}
      </DecisionTableFullscreen>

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
            view:
              lens === "goals"
                ? "attack"
                : lens === "cs"
                  ? "defence"
                  : "overall",
            venue,
            form_window: formWindowScope(formWindow),
          }),
          localScopeKey: JSON.stringify({
            tab: "projections",
            runId: activeRunMeta.run_id,
            lens,
            horizon,
            venue,
            formWindow,
            sortKey,
            sortDesc,
            selectedTeamCodes,
          }),
          unavailableReason: multiTeamInsightUnavailableReason,
        }}
      />
    </section>
  );
}
