// The shared player pivot table: identity (photo + badge), price/ownership/availability,
// the selected form window's stats as sortable columns, the range's summed xP, and one
// column per upcoming gameweek (the pivot the owner asked for). Rows are compact and
// paginated; expanding a row exposes the per-fixture primitives behind the chip colour,
// ordered by kickoff time -- the detail ignores the main table's sort on purpose.
//
// Used by the Players page (whole roster) and the Next GW page (squad rows beside plan
// EV columns via extraColumns).

import { useEffect, useId, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { flexRender } from "@tanstack/react-table";
import {
  type LegacyColumnDef,
  getCoreRowModel,
  getExpandedRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useLegacyTable,
} from "@tanstack/react-table/legacy";
import type { ExpandedState, SortingState } from "@tanstack/table-core";
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { FixtureChip } from "@/components/FixtureTicker";
import { PlayerPhoto, TeamBadge } from "@/components/Avatars";
import { DecisionTableFullscreen } from "@/components/DecisionTableFullscreen";
import { useLanguage } from "@/lib/i18n";
import type { XpBasis } from "@/lib/playerDecisions";
import { BUCKET_CLASSES, NULL_BUCKET_CLASS } from "@/lib/difficulty";
import type { ColorSource, ViewMode } from "@/lib/difficulty";
import { playerChipBucket, playerChipMetric } from "@/lib/playerChips";
import { currentAvailability } from "@/lib/availability";
import { playerPrice, playerPriceTitle, type PlayerPriceSource } from "@/lib/playerPrice";
import { AvailabilityBadge } from "@/components/AvailabilityBadge";
import type {
  DecisionWeek,
  PlayerFixture,
  PlayerFormWindow,
  PlayerHorizon,
  PlayerRecord,
} from "@/data/types";
import {
  expectedGoalInvolvementsPer90,
  type PlayerHistoricalFixture,
} from "@/lib/playerActuals";

export interface PlayerStatRow {
  player: PlayerRecord;
  /** Venue/GW-filtered fixtures, sorted by (gw, kickoff). */
  filtered: PlayerFixture[];
  /** Only validated evidence from the selected run. Keep the raw price ratio separate. */
  decisionWeeks?: DecisionWeek[];
  decisionFiveGwXp?: number | null;
  /** xP on the selected basis for the forecast-start GW. */
  gwFromXp?: number | null;
  /** Players-only raw xP for five complete GWs from Forecast From, across both venues. */
  fiveGwXp?: number | null;
  /** Exact published probability for the selected start GW, all its fixture legs. */
  goalInvolvementProbability?: number | null;
  /** Python-published arithmetic mean over start..start+4, including blanks. */
  goalInvolvementMean5?: number | null;
  /** Players-only descriptive BPS average over appeared fixtures between the Actual endpoints. */
  bpsPerAppearance?: number | null;
  /** Players-only fail-closed minutes average over played fixtures between the Actual endpoints. */
  minutesPerAppearance?: number | null;
  /** Players-only goalkeeper saves per appeared fixture between the Actual endpoints. */
  savesPerAppearance?: number | null;
  /** Players-only raw defensive-contribution actions per appeared fixture. */
  defensiveContributionPerAppearance?: number | null;
  /** Players-only xGC per measured appeared fixture. */
  expectedGoalsConcededPerAppearance?: number | null;
  /** Observed xG per match with at least 30 minutes played in the active scope. */
  expectedGoalsPer30PlusMatch?: number | null;
  /** Observed xA per match with at least 30 minutes played in the active scope. */
  expectedAssistsPer30PlusMatch?: number | null;
  /** Observed xGI (xG + xA) per match with at least 30 minutes played in the active scope. */
  expectedGoalInvolvementsPer30PlusMatch?: number | null;
  /** Players-only status-aware points productivity over appeared fixtures. */
  observedPointsPerAppearance?: number | null;
  pointsPerAppearanceProvisional?: boolean;
  /** Display-only points: finalized replay plus clearly marked raw provisional FPL points. */
  observedPoints?: number | null;
  actualPointsProvisional?: boolean;
  /** Players-only rolling ended fixture history across this season and its predecessor. */
  actualDetails?: PlayerHistoricalFixture[];
  totalXp: number | null;
  /** Exact backend-published cumulative endpoint; absent under incompatible fixture filters. */
  horizon?: PlayerHorizon | null;
  form: PlayerFormWindow | null;
}

/** One plan-bound summary row rendered after the paginated player rows. */
export interface PlayerStatSummaryRow {
  id: string;
  label: ReactNode;
  /** Values are keyed by the table column id (for example `totalXp` or `gw-1`). */
  values: Readonly<Record<string, ReactNode>>;
  className?: string;
}

export interface PlayerStatTableProps {
  fullscreenLabel: string;
  rows: PlayerStatRow[];
  view: ViewMode;
  colorSource: ColorSource;
  gwFrom: number;
  gwTo: number;
  /** Opponent-strength index for a club code (display-time derivation, may be null). */
  opponentIndexOf: (teamCode: number) => number | null;
  /** e.g. "Last 5" -- names the window the App/G/... columns measure. */
  formHeading: string;
  /** Tooltip for the form columns: anchor season/gameweek of the window. */
  formTitle?: string;
  /** Compact visible scope shared by every observed-stat column. */
  formScopeLabel?: string;
  /** Players uses view-aware form columns; other consumers retain the compact legacy profile. */
  formColumnProfile?: "legacy" | "players";
  /** Players-only sortable xP for the selected Forecast From GW. */
  showGwFromXp?: boolean;
  xpBasis?: XpBasis;
  /** Players shows actual history; other routes retain the forecast-fixture expansion. */
  expandedRowMode?: "forecast" | "historical";
  initialSorting?: SortingState;
  pageSize?: number;
  priceSource?: PlayerPriceSource;
  /** Columns inserted just BEFORE the per-gameweek fixture columns (fixtures stay last). */
  beforeFixtureColumns?: LegacyColumnDef<PlayerStatRow>[];
  extraColumns?: LegacyColumnDef<PlayerStatRow>[];
  /** Badges after the player name (C/V/bench/in-squad on the Next GW page). */
  nameSuffix?: (player: PlayerRecord) => ReactNode;
  /** Per-row conditional formatting (e.g. captain/vice/bench row colours). */
  rowClassName?: (row: PlayerStatRow) => string | undefined;
  /** Plan-bound totals. These do not derive from the visible/filterable table rows. */
  summaryRows?: PlayerStatSummaryRow[];
  summaryNote?: ReactNode;
  emptyMessage?: string;
}

const fmt = (value: number | null | undefined, digits = 1) =>
  value == null ? "–" : value.toFixed(digits);

const price = (value: number | null) => (value == null ? "–" : `£${(value / 10).toFixed(1)}m`);

const HEAD_CLASS = "sticky top-0 z-10 h-8 bg-background px-2 text-xs whitespace-nowrap";
const CELL_CLASS = "px-2 py-1 text-xs whitespace-nowrap";
const DEFAULT_SORTING: SortingState = [{ id: "totalXp", desc: true }];

function fiveGwXpPerCost(row: PlayerStatRow, priceSource: PlayerPriceSource): number | undefined {
  const cost = playerPrice(row.player, priceSource);
  return row.fiveGwXp != null && Number.isFinite(row.fiveGwXp) &&
    cost != null && Number.isFinite(cost) && cost > 0
    ? row.fiveGwXp / (cost / 10) : undefined;
}

const ATTACK_FORM_COLUMN_IDS = new Set([
  "form-goals_scored",
  "form-assists",
  "form-expected_goals",
  "form-expected_assists",
  "form-expected_goal_involvements",
  "form-expected_goals_per_90",
  "form-expected_assists_per_90",
  "form-expected_goal_involvements_per_90",
]);
const DEFENSE_FORM_COLUMN_IDS = new Set([
  "form-clean_sheets",
  "form-goals_conceded",
  "form-saves-per-appearance",
  "form-defensive-contribution-per-appearance",
  "form-expected-goals-conceded-per-appearance",
]);
const VIEW_SPECIFIC_FORM_COLUMN_IDS = new Set([
  ...ATTACK_FORM_COLUMN_IDS,
  ...DEFENSE_FORM_COLUMN_IDS,
]);

/** One per-fixture detail cell: value text plus whether the active view emphasises it. */
interface ForecastDetailColumn {
  key: string;
  label: string;
  value: (fixture: PlayerFixture) => string;
  muted: boolean;
}

/** The expanded per-fixture table: selected-view primitives lead; Overall treats both honestly. */
function forecastDetailColumns(view: ViewMode): ForecastDetailColumn[] {
  const pct = (v: number | null) => (v == null ? "–" : `${Math.round(v * 100)}%`);
  const clubCs = (f: PlayerFixture) => pct(f.team_probability_clean_sheet);
  const base: ForecastDetailColumn[] = [
    { key: "kickoff", label: "Kickoff (UTC)", value: (f) => (f.kickoff_time ? f.kickoff_time.replace("T", " ").slice(0, 16) : "–"), muted: false },
    { key: "gw", label: "GW", value: (f) => String(f.gw), muted: false },
    { key: "opponent_short_name", label: "Opponent", value: (f) => f.opponent_short_name, muted: false },
    {
      key: "venue",
      label: "Venue",
      value: (f) => (f.was_home == null ? "–" : f.was_home ? "H" : "A"),
      muted: false,
    },
    {
      key: "expected_points",
      label: "xP",
      value: (f) => fmt(f.expected_points, 2),
      muted: false,
    },
  ];
  const attack: ForecastDetailColumn[] = [
    { key: "expected_goals", label: "xG", value: (f) => fmt(f.expected_goals, 2), muted: false },
    { key: "expected_assists", label: "xA", value: (f) => fmt(f.expected_assists, 2), muted: false },
    { key: "team_lambda_for", label: "Club λ for", value: (f) => fmt(f.team_lambda_for, 2), muted: false },
    { key: "team_attack_ease_index", label: "Atk ease", value: (f) => fmt(f.team_attack_ease_index, 0), muted: false },
  ];
  const defense: ForecastDetailColumn[] = [
    { key: "probability_appears", label: "P(plays)", value: (f) => pct(f.probability_appears), muted: false },
    { key: "probability_sixty_minutes", label: "P(60+)", value: (f) => pct(f.probability_sixty_minutes), muted: false },
    { key: "probability_clean_sheet", label: "CS (own)", value: (f) => pct(f.probability_clean_sheet), muted: false },
    { key: "team_lambda_against", label: "Club λ against", value: (f) => fmt(f.team_lambda_against, 2), muted: false },
    { key: "team_probability_clean_sheet", label: "Club CS", value: clubCs, muted: false },
    { key: "team_defence_ease_index", label: "Def ease", value: (f) => fmt(f.team_defence_ease_index, 0), muted: false },
  ];
  const tail: ForecastDetailColumn[] = [
    { key: "team_overall_ease_index", label: "Ovr ease", value: (f) => fmt(f.team_overall_ease_index, 0), muted: false },
    { key: "team_official_fdr", label: "FDR", value: (f) => fmt(f.team_official_fdr, 0), muted: false },
  ];
  const muted = (columns: ForecastDetailColumn[]) =>
    columns.map((column) => ({ ...column, muted: true }));
  const viewed =
    view === "attack"
      ? [...attack, ...muted(defense)]
      : view === "defense"
        ? [...defense, ...muted(attack)]
        : [...attack, ...defense];
  return [...base, ...viewed, ...tail];
}

interface HistoricalDetailColumn {
  key: string;
  label: string;
  title?: string;
  headerAriaLabel?: string;
  value: (fixture: PlayerHistoricalFixture) => ReactNode;
  cellTitle?: (fixture: PlayerHistoricalFixture) => string;
  cellAriaLabel?: (fixture: PlayerHistoricalFixture) => string;
}

function kickoffUtcDate(kickoff: string): string {
  return new Date(kickoff).toISOString().slice(0, 10);
}

function kickoffUtcLabel(kickoff: string): string {
  return `${new Date(kickoff).toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

/** Published fixture-grain observations only; no forecast primitive appears in this profile. */
const HISTORICAL_DETAIL_COLUMNS: readonly HistoricalDetailColumn[] = [
  {
    key: "match",
    label: "Match",
    title: "Season, gameweek, fixture-time club, and kickoff date; hover for full UTC kickoff",
    headerAriaLabel: "Match: season, gameweek, fixture-time club, and kickoff date",
    value: (fixture) => (
      <span className="flex flex-col leading-tight">
        <span>
          {fixture.season} GW{fixture.gw} · {fixture.team_short_name}
        </span>
        <span className="text-muted-foreground">
          {kickoffUtcDate(fixture.kickoff_time)}
        </span>
      </span>
    ),
    cellTitle: (fixture) =>
      `${fixture.season} GW${fixture.gw} · ${fixture.team_short_name} · ${kickoffUtcLabel(fixture.kickoff_time)}`,
    cellAriaLabel: (fixture) =>
      `${fixture.season}, gameweek ${fixture.gw}, club ${fixture.team_short_name}, kickoff ${kickoffUtcLabel(fixture.kickoff_time)}`,
  },
  {
    key: "status",
    label: "Status",
    title: "Finalized rows are immutable; provisional rows may still receive FPL corrections",
    value: (fixture) =>
      fixture.outcome_status === "provisional" ? (
        <span className="rounded border border-amber-400 bg-amber-50 px-1 text-[9px] font-medium text-amber-800 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-200">
          Provisional
        </span>
      ) : (
        <span className="text-muted-foreground">Final</span>
      ),
    cellTitle: (fixture) =>
      fixture.outcome_status === "provisional"
        ? "Display-only FPL statistics not yet attached to the immutable final ledger; source values may still change"
        : "Officially finalized fixture statistics",
    cellAriaLabel: (fixture) =>
      fixture.outcome_status === "provisional"
        ? "Provisional fixture statistics"
        : "Finalized fixture statistics",
  },
  {
    key: "opponent",
    label: "Opp (H/A)",
    title: "Opponent and venue; H = home, A = away",
    headerAriaLabel: "Opponent and venue; H means home, A means away",
    value: (fixture) =>
      `${fixture.opponent_short_name} (${fixture.was_home ? "H" : "A"})`,
    cellTitle: (fixture) =>
      `${fixture.opponent_short_name} · ${fixture.was_home ? "Home" : "Away"}`,
    cellAriaLabel: (fixture) =>
      `Opponent ${fixture.opponent_short_name}, ${fixture.was_home ? "home" : "away"}`,
  },
  { key: "minutes", label: "Min", value: (fixture) => fmt(fixture.minutes, 0) },
  { key: "starts", label: "Start", value: (fixture) => fmt(fixture.starts, 0) },
  { key: "goals_scored", label: "G", value: (fixture) => fmt(fixture.goals_scored, 0) },
  { key: "assists", label: "A", value: (fixture) => fmt(fixture.assists, 0) },
  { key: "expected_goals", label: "xG", value: (fixture) => fmt(fixture.expected_goals, 2) },
  { key: "expected_assists", label: "xA", value: (fixture) => fmt(fixture.expected_assists, 2) },
  {
    key: "expected_goal_involvements",
    label: "xGI",
    value: (fixture) =>
      fixture.expected_goals == null || fixture.expected_assists == null
        ? "–"
        : fmt(fixture.expected_goals + fixture.expected_assists, 2),
  },
  { key: "clean_sheets", label: "CS", value: (fixture) => fmt(fixture.clean_sheets, 0) },
  { key: "goals_conceded", label: "GC", value: (fixture) => fmt(fixture.goals_conceded, 0) },
  { key: "saves", label: "Saves", value: (fixture) => fmt(fixture.saves, 0) },
  {
    key: "defensive_contribution",
    label: "DC",
    value: (fixture) => fmt(fixture.defensive_contribution, 0),
  },
  {
    key: "expected_goals_conceded",
    label: "xGC",
    value: (fixture) => fmt(fixture.expected_goals_conceded, 2),
  },
  { key: "bonus", label: "Bonus", value: (fixture) => fmt(fixture.bonus, 0) },
  { key: "bps", label: "BPS", value: (fixture) => fmt(fixture.bps, 0) },
  {
    key: "points_under_rules_2026_27",
    label: "Pts",
    title: "Finalized rows use the 2026/27 replay; provisional rows use raw FPL points from the latest capture",
    value: (fixture) =>
      fmt(
        fixture.outcome_status === "provisional"
          ? fixture.total_points_as_recorded
          : fixture.points_under_rules_2026_27,
        0,
      ),
    cellTitle: (fixture) =>
      fixture.outcome_status === "provisional"
        ? "Raw provisional FPL points as recorded; may change"
        : "Finalized fixture points replayed under the 2026/27 scoring rules",
  },
];

function DecisionDetail({ row, gw }: { row: PlayerStatRow; gw: number }) {
  const { tx } = useLanguage();
  const week = row.decisionWeeks?.find(w => w.gw === gw);
  const { availability_status, chance_of_playing } = row.player;
  if (!week || week.schedule === "missing") {
    return <p className="text-xs">GW{gw} · {tx("Missing weekly evidence", "ข้อมูลรายสัปดาห์ไม่ครบ")}</p>;
  }
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs whitespace-normal tabular-nums">
      <strong>V3 GW{gw}</strong>
      <span>{tx("If available", "ถ้าพร้อมลงเล่น")} {fmt(week.if_available_xp, 2)} xP</span>
      <span>{tx("Adjusted", "ปรับแล้ว")} {fmt(week.adjusted_xp, 2)} xP</span>
      <span>{tx("Original flag", "สถานะตอนคาดการณ์")} {availability_status} · {chance_of_playing == null ? "–" : `${chance_of_playing}%`}
        {week.input_role === "carried_forward" && tx(" (carried forward)", " (ใช้สถานะเดิม)")}</span>
      {week.schedule === "blank" && <span>{tx("Blank gameweek", "ไม่มีนัดใน GW นี้")}</span>}
      {week.schedule === "scheduled" && week.if_available_xp === null && (
        <span>{tx("No available trials this week. Raw audit xP", "ไม่มีรอบจำลองที่พร้อมลงเล่นในสัปดาห์นี้ ค่า xP ดิบที่บันทึกไว้")} {fmt(week.raw_xp, 2)}</span>
      )}
    </div>
  );
}

function GwCell({
  fixtures,
  gw,
  view,
  colorSource,
  opponentIndexOf,
}: {
  fixtures: PlayerFixture[];
  gw: number;
  view: ViewMode;
  colorSource: ColorSource;
  opponentIndexOf: (teamCode: number) => number | null;
}) {
  const inGw = fixtures.filter((f) => f.gw === gw);
  if (!inGw.length) {
    return (
      <span
        data-testid="blank-slot"
        data-gw={gw}
        title={`GW${gw}: no fixture`}
        className={`inline-flex h-8 w-12 items-center justify-center rounded-md text-[10px] ${NULL_BUCKET_CLASS}`}
      >
        GW{gw}
      </span>
    );
  }
  return (
    <span className="inline-flex flex-col items-stretch gap-0.5">
      {inGw.map((f) => (
        <FixtureChip
          key={f.fixture}
          fixture={f}
          metric={playerChipMetric(f, view, colorSource, opponentIndexOf(f.opponent_team_code))}
          bucket={playerChipBucket(f, view, colorSource, opponentIndexOf(f.opponent_team_code))}
        />
      ))}
    </span>
  );
}

function SortableHead({
  sorted,
  canSort,
  onToggle,
  children,
  title,
  pinned = false,
}: {
  sorted: false | "asc" | "desc";
  canSort: boolean;
  onToggle: ((event: unknown) => void) | undefined;
  children: ReactNode;
  title?: string;
  pinned?: boolean;
}) {
  return (
    <TableHead className={`${HEAD_CLASS} ${pinned ? "left-0 z-30 shadow-[1px_0_0_var(--border)]" : ""}`} title={title} aria-sort={
      sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : canSort ? "none" : undefined
    }>
      {canSort ? (
        <button
          type="button"
          onClick={onToggle}
          className="inline-flex cursor-pointer select-none items-center gap-0.5 text-left"
        >
          {children}
          <span aria-hidden>
            {sorted === "asc" ? (
              <ChevronUp className="size-3" />
            ) : sorted === "desc" ? (
              <ChevronDown className="size-3" />
            ) : (
              ""
            )}
          </span>
        </button>
      ) : (
        children
      )}
    </TableHead>
  );
}

export function PlayerStatTable({
  fullscreenLabel,
  rows,
  view,
  colorSource,
  gwFrom,
  gwTo,
  opponentIndexOf,
  formHeading,
  formTitle,
  formScopeLabel,
  formColumnProfile = "legacy",
  showGwFromXp = false,
  xpBasis = "raw",
  expandedRowMode = "forecast",
  initialSorting = DEFAULT_SORTING,
  pageSize = 50,
  priceSource = "forecast",
  beforeFixtureColumns = [],
  extraColumns = [],
  nameSuffix,
  rowClassName,
  summaryRows = [],
  summaryNote,
  emptyMessage = "No players match the current filters.",
}: PlayerStatTableProps) {
  const { tx } = useLanguage();
  const weekly = xpBasis !== "raw";
  const basisLabel = xpBasis === "adjusted" ? tx("Adjusted", "ปรับแล้ว")
    : xpBasis === "conditional" ? tx("If available", "ถ้าพร้อมลงเล่น") : tx("Raw", "ดิบ");
  const xpLabel = weekly ? `${basisLabel} xP` : "xP";
  const formScopeId = useId();
  const [sorting, setSorting] = useState<SortingState>(initialSorting);
  const [expanded, setExpanded] = useState<ExpandedState>({});

  useEffect(() => {
    if (formColumnProfile !== "players") return;
    const visibleViewColumns =
      view === "attack"
        ? ATTACK_FORM_COLUMN_IDS
        : view === "defense"
          ? DEFENSE_FORM_COLUMN_IDS
          : VIEW_SPECIFIC_FORM_COLUMN_IDS;
    setSorting((current) =>
      current.some(
        ({ id }) => (VIEW_SPECIFIC_FORM_COLUMN_IDS.has(id) && !visibleViewColumns.has(id))
          || (id === "decisionFiveGwXp" && !weekly)
          || (id === "totalXp" && showGwFromXp && gwFrom === gwTo),
      )
        ? [...initialSorting]
        : current,
    );
  }, [formColumnProfile, initialSorting, view, weekly, showGwFromXp, gwFrom, gwTo]);

  const columns = useMemo<LegacyColumnDef<PlayerStatRow>[]>(() => {
    const formStat = (
      key: keyof PlayerFormWindow,
      label: string,
      options: {
        digits?: number;
        positions?: readonly string[];
        headerTitle?: string;
      } = {},
    ): LegacyColumnDef<PlayerStatRow> => ({
      id: `form-${key}`,
      header: options.headerTitle
        ? () => <span title={options.headerTitle}>{label}</span>
        : label,
      accessorFn: (row) => {
        if (options.positions && !options.positions.includes(row.player.position)) return undefined;
        const value = row.form?.[key];
        return value == null ? undefined : value;
      },
      sortUndefined: "last",
      cell: ({ row }) => {
        const { player, form } = row.original;
        const applicable = !options.positions || options.positions.includes(player.position);
        const value = applicable ? form?.[key] : null;
        const title = !applicable
          ? `${label} is not applicable to ${player.position}`
          : value == null
            ? form == null
              ? `No observed form is available for ${label}`
              : `${label} is unmeasured in this form window`
            : `Observed ${label}: ${fmt(value, options.digits ?? 0)}`;
        return (
          <span className="tabular-nums" title={title}>
            {fmt(value, options.digits ?? 0)}
          </span>
        );
      },
    });
    const perAppearanceStat = (
      id: string,
      label: string,
      valueOf: (row: PlayerStatRow) => number | null | undefined,
      options: {
        digits?: number;
        positions: readonly string[];
        headerTitle: string;
        unavailableTitle: string;
      },
    ): LegacyColumnDef<PlayerStatRow> => ({
      id,
      header: () => <span title={options.headerTitle}>{label}</span>,
      accessorFn: (row) =>
        options.positions.includes(row.player.position)
          ? valueOf(row) ?? undefined
          : undefined,
      sortUndefined: "last",
      cell: ({ row }) => {
        const applicable = options.positions.includes(row.original.player.position);
        const value = applicable ? valueOf(row.original) : null;
        const title = !applicable
          ? `${label} is not applicable to ${row.original.player.position}`
          : value == null
            ? options.unavailableTitle
            : `Observed ${label}: ${fmt(value, options.digits ?? 1)}`;
        return (
          <span className="tabular-nums" title={title}>
            {fmt(value, options.digits ?? 1)}
          </span>
        );
      },
    });
    const minutesPerGame: LegacyColumnDef<PlayerStatRow> = {
      id: "form-minutes-per-game",
      header: "Min/g",
      accessorFn: (row) => {
        if (row.minutesPerAppearance !== undefined) {
          return row.minutesPerAppearance ?? undefined;
        }
        return row.form?.appearances != null && row.form.appearances > 0 && row.form.minutes != null
          ? row.form.minutes / row.form.appearances
          : undefined;
      },
      sortUndefined: "last",
      cell: ({ row }) => {
        const f = row.original.form;
        const value =
          row.original.minutesPerAppearance !== undefined
            ? row.original.minutesPerAppearance
            : f?.appearances != null && f.appearances > 0 && f.minutes != null
              ? f.minutes / f.appearances
              : null;
        return (
          <span
            className="tabular-nums"
            title={value == null ? "Minutes per appearance is unmeasured" : `Observed Min/g: ${fmt(value, 0)}`}
          >
            {fmt(value, 0)}
          </span>
        );
      },
    };
    const gwColumns: LegacyColumnDef<PlayerStatRow>[] = Array.from(
      { length: gwTo - gwFrom + 1 },
      (_, i) => gwFrom + i,
    ).map((gw) => ({
      id: `gw-${gw}`,
      header: `GW${gw}`,
      enableSorting: false,
      cell: ({ row }) => {
        if (weekly) {
          const week = row.original.decisionWeeks?.find(w => w.gw === gw);
          const missing = !week || week.schedule === "missing";
          const value = missing ? null : xpBasis === "adjusted" ? week.adjusted_xp : week.if_available_xp;
          return (
            <span className="inline-flex flex-col items-stretch gap-0.5 text-center text-[11px] tabular-nums">
              <span className="font-semibold" title={`${xpLabel} GW${gw}`}>
                {missing ? tx("Missing", "ข้อมูลขาด")
                  : week.schedule === "blank" ? `${tx("Blank", "ไม่มีนัด")} ${fmt(value, 2)}`
                  : fmt(value, 2)}
              </span>
              {row.original.filtered.filter(f => f.gw === gw).map(f => {
                const bucket = playerChipBucket(f, view, colorSource, opponentIndexOf(f.opponent_team_code));
                const venue = f.was_home == null ? "" : f.was_home ? "(H)" : "(A)";
                return (
                  <span key={f.fixture} data-testid="chip" data-gw={gw} data-bucket={bucket ?? "null"}
                    className={`rounded px-1 py-0.5 ${bucket ? BUCKET_CLASSES[bucket] : NULL_BUCKET_CLASS}`}>
                    {f.opponent_short_name} {venue}{colorSource === "fdr" ? ` FDR ${f.team_official_fdr ?? "–"}` : ""}
                  </span>
                );
              })}
            </span>
          );
        }
        return <GwCell
          fixtures={row.original.filtered}
          gw={gw}
          view={view}
          colorSource={colorSource}
          opponentIndexOf={opponentIndexOf}
        />;
      },
    }));
    const commonFormColumns = [
      formStat("appearances", "App"),
      formStat("starts", "Starts"),
      minutesPerGame,
    ];
    const expectedGoalsPer30PlusColumn: LegacyColumnDef<PlayerStatRow> = {
      id: "form-expected_goals",
      header: () => (
        <span title="Average observed xG per match with ≥30 minutes played in the selected Actual window; matches under 30 minutes are excluded">
          xG
        </span>
      ),
      accessorFn: (row) => row.expectedGoalsPer30PlusMatch ?? undefined,
      sortUndefined: "last",
      cell: ({ row }) => {
        const value = row.original.expectedGoalsPer30PlusMatch ?? null;
        return (
          <span
            className="tabular-nums"
            title={
              value == null
                ? "xG average is unavailable because no measured match with ≥30 minutes played exists in this scope"
                : `Observed xG/match (≥30m): ${fmt(value, 2)}`
            }
          >
            {fmt(value, 2)}
          </span>
        );
      },
    };
    const expectedAssistsPer30PlusColumn: LegacyColumnDef<PlayerStatRow> = {
      id: "form-expected_assists",
      header: () => (
        <span title="Average observed xA per match with ≥30 minutes played in the selected Actual window; matches under 30 minutes are excluded">
          xA
        </span>
      ),
      accessorFn: (row) => row.expectedAssistsPer30PlusMatch ?? undefined,
      sortUndefined: "last",
      cell: ({ row }) => {
        const value = row.original.expectedAssistsPer30PlusMatch ?? null;
        return (
          <span
            className="tabular-nums"
            title={
              value == null
                ? "xA average is unavailable because no measured match with ≥30 minutes played exists in this scope"
                : `Observed xA/match (≥30m): ${fmt(value, 2)}`
            }
          >
            {fmt(value, 2)}
          </span>
        );
      },
    };
    const expectedGoalInvolvementsColumn: LegacyColumnDef<PlayerStatRow> = {
      id: "form-expected_goal_involvements",
      header: () => (
        <span title="Average observed xGI (xG + xA) per match with ≥30 minutes played in the selected Actual window; matches under 30 minutes are excluded">
          xGI
        </span>
      ),
      accessorFn: (row) => row.expectedGoalInvolvementsPer30PlusMatch ?? undefined,
      sortUndefined: "last",
      cell: ({ row }) => {
        const value = row.original.expectedGoalInvolvementsPer30PlusMatch ?? null;
        return (
          <span
            className="tabular-nums"
            title={
              value == null
                ? "xGI average is unavailable because no match with ≥30 minutes and both xG and xA measured exists in this scope"
                : `Observed xGI/match (≥30m): ${fmt(value, 2)}`
            }
          >
            {fmt(value, 2)}
          </span>
        );
      },
    };
    const expectedGoalInvolvementsPer90Column: LegacyColumnDef<PlayerStatRow> = {
      id: "form-expected_goal_involvements_per_90",
      header: () => (
        <span title="Display-only observed xGI/90: published xG/90 + xA/90; unavailable unless both component rates are measured">
          xGI/90
        </span>
      ),
      accessorFn: (row) => expectedGoalInvolvementsPer90(row.form) ?? undefined,
      sortUndefined: "last",
      cell: ({ row }) => {
        const value = expectedGoalInvolvementsPer90(row.original.form);
        return (
          <span
            className="tabular-nums"
            title={
              value == null
                ? "xGI/90 is unmeasured because observed xG/90 or xA/90 is unavailable"
                : `Observed xGI/90 (xG/90 + xA/90): ${fmt(value, 2)}`
            }
          >
            {fmt(value, 2)}
          </span>
        );
      },
    };
    const attackFormColumns = [
      formStat("goals_scored", "G"),
      formStat("assists", "A"),
      expectedGoalsPer30PlusColumn,
      expectedAssistsPer30PlusColumn,
      expectedGoalInvolvementsColumn,
      formStat("expected_goals_per_90", "xG/90", { digits: 2 }),
      formStat("expected_assists_per_90", "xA/90", { digits: 2 }),
      expectedGoalInvolvementsPer90Column,
    ];
    const defenseFormColumns = [
      formStat("clean_sheets", "CS", {
        positions: ["GK", "DEF", "MID"],
        headerTitle: "Observed clean sheets credited to the player",
      }),
      formStat("goals_conceded", "GC", {
        positions: ["GK", "DEF"],
        headerTitle: "Observed goals conceded while the player was on the pitch",
      }),
      perAppearanceStat(
        "form-saves-per-appearance",
        "Saves/App",
        (row) => row.savesPerAppearance,
        {
          digits: 1,
          positions: ["GK"],
          headerTitle:
            "Average observed goalkeeper saves per appearance between the selected Actual Season–GW endpoints; DNPs are excluded and each played DGW leg counts once",
          unavailableTitle:
            "Saves/App is unavailable because no complete appeared-fixture saves evidence exists",
        },
      ),
      perAppearanceStat(
        "form-defensive-contribution-per-appearance",
        "DC/App",
        (row) => row.defensiveContributionPerAppearance,
        {
          digits: 1,
          positions: ["DEF", "MID", "FWD"],
          headerTitle:
            "Average observed raw defensive-contribution actions per appearance between the selected Actual Season–GW endpoints; this is not fantasy DC points",
          unavailableTitle:
            "DC/App is unavailable because no complete appeared-fixture defensive-contribution evidence exists",
        },
      ),
      perAppearanceStat(
        "form-expected-goals-conceded-per-appearance",
        "xGC/App",
        (row) => row.expectedGoalsConcededPerAppearance,
        {
          digits: 2,
          positions: ["GK", "DEF"],
          headerTitle:
            "Average observed expected goals conceded per measured appearance between the selected Actual Season–GW endpoints; unmeasured xGC rows are not zero-filled",
          unavailableTitle:
            "xGC/App is unavailable because no measured appeared-fixture xGC evidence exists",
        },
      ),
    ];
    const bpsPerAppearanceColumn: LegacyColumnDef<PlayerStatRow> = {
      id: "form-bps-per-appearance",
      header: () => (
        <span title="Average observed BPS per appearance between the selected Actual Season–GW endpoints (total BPS divided by appearances); each played double-gameweek leg counts once and DNPs are excluded">
          BPS/App
        </span>
      ),
      accessorFn: (row) => row.bpsPerAppearance ?? undefined,
      sortUndefined: "last",
      cell: ({ row }) => {
        const value = row.original.bpsPerAppearance;
        const appearances = row.original.form?.appearances;
        const totalBps = row.original.form?.bps;
        const title =
          value == null || appearances == null || appearances <= 0 || totalBps == null
            ? "BPS per appearance is unavailable because no complete appeared-fixture BPS evidence exists"
            : `Observed BPS per appearance: ${fmt(value, 1)} (${fmt(totalBps, 0)} total BPS across ${appearances} ${appearances === 1 ? "appearance" : "appearances"})`;
        return (
          <span className="tabular-nums" title={title}>
            {fmt(value, 1)}
          </span>
        );
      },
    };
    const observedPointsColumn: LegacyColumnDef<PlayerStatRow> = {
      id: "form-points_under_rules_2026_27",
      header: () => (
        <span title="Finalized fixtures use replayed 2026/27 points; provisional fixtures use raw FPL points and are marked P">
          Pts
        </span>
      ),
      accessorFn: (row) => row.observedPoints ?? undefined,
      sortUndefined: "last",
      cell: ({ row }) => {
        const value = row.original.observedPoints;
        const provisional = row.original.actualPointsProvisional === true;
        return (
          <span
            className="inline-flex items-center gap-1 tabular-nums"
            title={
              value == null
                ? "Observed points are unavailable because the selected fixture evidence is incomplete"
                : provisional
                  ? `Observed points: ${fmt(value, 0)}; includes raw provisional FPL points that may change`
                  : `Observed finalized replayed points: ${fmt(value, 0)}`
            }
          >
            {fmt(value, 0)}
            {provisional && value != null && (
              <span
                aria-label="includes provisional raw FPL points"
                className="rounded bg-amber-100 px-1 text-[9px] font-medium text-amber-800 dark:bg-amber-950 dark:text-amber-200"
              >
                P
              </span>
            )}
          </span>
        );
      },
    };
    const observedPointsPerAppearanceColumn: LegacyColumnDef<PlayerStatRow> = {
      id: "form-points-per-appearance",
      header: () => (
        <span title="Average observed points per appearance between the selected Actual Season–GW endpoints; finalized legs use replayed 2026/27 points, provisional legs use raw FPL points, DNPs are excluded, and each played DGW leg counts once">
          Pts/App
        </span>
      ),
      accessorFn: (row) => row.observedPointsPerAppearance ?? undefined,
      sortUndefined: "last",
      cell: ({ row }) => {
        const value = row.original.observedPointsPerAppearance;
        const provisional = row.original.pointsPerAppearanceProvisional === true;
        return (
          <span
            className="inline-flex items-center gap-1 tabular-nums"
            title={
              value == null
                ? "Points per appearance are unavailable because no complete appeared-fixture points evidence exists"
                : provisional
                  ? `Observed points per appearance: ${fmt(value, 1)}; includes raw provisional FPL points that may change`
                  : `Observed finalized replayed points per appearance: ${fmt(value, 1)}`
            }
          >
            {fmt(value, 1)}
            {provisional && value != null && (
              <span
                aria-label="points per appearance include provisional raw FPL points"
                className="rounded bg-amber-100 px-1 text-[9px] font-medium text-amber-800 dark:bg-amber-950 dark:text-amber-200"
              >
                P
              </span>
            )}
          </span>
        );
      },
    };
    const outcomeFormColumns = [
      formStat("bonus", "Bonus"),
      bpsPerAppearanceColumn,
      // Keep the adjacent Pts total immediately before the contractually fixed xP GW column.
      observedPointsPerAppearanceColumn,
      observedPointsColumn,
    ];
    const playerFormColumns =
      view === "attack"
        ? [...commonFormColumns, ...attackFormColumns, ...outcomeFormColumns]
        : view === "defense"
          ? [...commonFormColumns, ...defenseFormColumns, ...outcomeFormColumns]
          : [
              ...commonFormColumns,
              ...attackFormColumns,
              ...defenseFormColumns,
              ...outcomeFormColumns,
            ];
    const legacyFormColumns = [
      formStat("appearances", `${formHeading} App`),
      minutesPerGame,
      formStat("goals_scored", "G"),
      formStat("assists", "A"),
      expectedGoalsPer30PlusColumn,
      expectedAssistsPer30PlusColumn,
      expectedGoalInvolvementsColumn,
      formStat("points_under_rules_2026_27", "Pts"),
    ];
    const visibleFormColumns =
      formColumnProfile === "players" ? playerFormColumns : legacyFormColumns;
    const gwFromXpColumns: LegacyColumnDef<PlayerStatRow>[] = showGwFromXp
      ? [
          {
            id: "gwFromXp",
            header: () => (
              <span
                title={weekly ? `${xpLabel} GW${gwFrom}` : `Raw published xP for the selected Forecast From gameweek, GW${gwFrom}; double-gameweek legs are summed and the availability overlay is not applied`}
              >
                {xpLabel} GW{gwFrom}
              </span>
            ),
            accessorFn: (row) => row.gwFromXp ?? undefined,
            sortUndefined: "last",
            cell: ({ row }) => {
              const value = row.original.gwFromXp;
              return (
                <span
                  className="tabular-nums font-semibold"
                  title={
                    weekly ? `${xpLabel} GW${gwFrom} · ${fmt(value, 2)}` : value == null
                      ? `Published xP for GW${gwFrom} is unavailable`
                      : `Published xP for GW${gwFrom}: ${value.toFixed(1)}`
                  }
                >
                  {value == null ? "–" : value.toFixed(weekly ? 2 : 1)}
                </span>
              );
            },
          },
        ]
      : [];
    const probabilityNote = tx(
      "Published whole-gameweek probabilities stay the same when you switch xP basis.",
      "ความน่าจะเป็นที่เผยแพร่ครอบคลุมทั้ง GW และไม่เปลี่ยนตามวิธีแสดง xP",
    );
    const involvementColumns: LegacyColumnDef<PlayerStatRow>[] = showGwFromXp
      ? ([
          ["goalInvolvementProbability", `GA≥2 GW${gwFrom}`,
            `Chance of at least two combined goals and FPL assists in GW${gwFrom}, across every fixture`],
          ["goalInvolvementMean5", "Avg_GA≥2 5GWs",
            `Average of the five separate gameweek probabilities from GW${gwFrom} to GW${gwFrom + 4}, including blanks; not a cumulative five-gameweek probability`],
        ] as const).map(([key, label, description]) => ({
          id: key,
          header: () => (
            <span title={`${description}. ${probabilityNote} Unavailable for older forecasts, incomplete windows or a venue filter.`}>
              {label}{formColumnProfile === "players" && (
                <>{" "}<span className="block text-[10px] leading-3 text-muted-foreground">{tx("Published", "ค่าที่เผยแพร่")}</span></>
              )}
            </span>
          ),
          accessorFn: (row) => row[key] ?? undefined,
          sortUndefined: "last" as const,
          cell: ({ row }) => {
            const value = row.original[key];
            return <span className="tabular-nums" title={value == null ? "Probability unavailable for this forecast or filter" : description}>
              {value == null ? "–" : `${(value * 100).toFixed(1)}%`}
            </span>;
          },
        }))
      : [];
    const totalXpColumns: LegacyColumnDef<PlayerStatRow>[] =
      showGwFromXp && gwFrom === gwTo
        ? []
        : [
            {
              id: "totalXp",
              header: `${xpLabel} GW${gwFrom}-${gwTo}`,
              accessorFn: (row) => formColumnProfile === "players" || weekly ? row.totalXp ?? undefined : row.totalXp,
              ...(formColumnProfile === "players" || weekly ? { sortUndefined: "last" as const } : {}),
              cell: ({ row }) => (
                <span className="tabular-nums font-semibold">
                  {row.original.totalXp == null ? "–" : row.original.totalXp.toFixed(weekly ? 2 : 1)}
                </span>
              ),
            },
          ];
    return [
      {
        id: "expander",
        header: "",
        cell: ({ row }) => (
          <Button
            variant="ghost"
            size="icon"
            className="size-6"
            aria-label={row.getIsExpanded() ? "Collapse fixtures" : "Expand fixtures"}
            onClick={row.getToggleExpandedHandler()}
          >
            {row.getIsExpanded() ? (
              <ChevronDown className="size-4" />
            ) : (
              <ChevronRight className="size-4" />
            )}
          </Button>
        ),
      },
      {
        accessorKey: "player.web_name",
        header: "Player",
        cell: ({ row }) => {
          const p = row.original.player;
          return (
            <div className="flex items-center gap-1.5">
              <PlayerPhoto code={p.code} name={p.web_name} />
              <div className="min-w-0">
                <div className="flex items-center gap-1 font-medium">
                  <span className="truncate">{p.web_name}</span>
                  {nameSuffix ? nameSuffix(p) : null}
                </div>
                <div className="flex items-center gap-1 text-muted-foreground">
                  <TeamBadge teamCode={p.team_code} shortName={p.team_short_name} />
                  <span>{p.team_short_name}</span>
                  <span aria-hidden>·</span>
                  <span>{p.position}</span>
                </div>
              </div>
            </div>
          );
        },
      },
      {
        id: "player_now_cost",
        accessorFn: (row) => playerPrice(row.player, priceSource) ?? undefined,
        header: "Price",
        sortUndefined: "last",
        sortDescFirst: true,
        cell: ({ row }) => (
          <span className="tabular-nums" title={playerPriceTitle(row.original.player, priceSource)}>
            {price(playerPrice(row.original.player, priceSource))}
          </span>
        ),
      },
      {
        accessorKey: "player.selected_by_percent",
        header: "TS%",
        cell: ({ row }) => {
          const value = row.original.player.selected_by_percent;
          return <span className="tabular-nums">{value == null ? "–" : value.toFixed(1)}</span>;
        },
      },
      {
        id: "availability",
        accessorFn: (row) => currentAvailability(row.player)?.status ?? null,
        header: "Avail",
        cell: ({ row }) => <AvailabilityBadge player={row.original.player} />,
      },
      ...visibleFormColumns,
      ...gwFromXpColumns,
      ...totalXpColumns,
      ...(weekly ? [{
        id: "decisionFiveGwXp",
        header: `5GW ${xpLabel}`,
        accessorFn: (row: PlayerStatRow) => row.decisionFiveGwXp ?? undefined,
        sortUndefined: "last" as const,
        sortDescFirst: true,
        cell: ({ row }: { row: { original: PlayerStatRow } }) => (
          <span className="tabular-nums" title={`${xpLabel} GW${gwFrom}–${gwFrom + 4}`}>
            {fmt(row.original.decisionFiveGwXp, 2)}
          </span>
        ),
      }] : []),
      ...involvementColumns,
      ...(formColumnProfile === "players" ? [{
        id: "fiveGwXpPerCost",
        header: () => (
          <span title={`Published xP for GW${gwFrom}–${gwFrom + 4} divided by current FPL price in £m. Both venues; independent of Forecast To and venue filters. Requires all five GWs.`}>
            {weekly ? `${tx("Raw", "ดิบ")} ` : ""}5GW xP/£m
          </span>
        ),
        accessorFn: (row: PlayerStatRow) => fiveGwXpPerCost(row, priceSource),
        sortUndefined: "last" as const,
        sortDescFirst: true,
        cell: ({ row }: { row: { original: PlayerStatRow } }) => (
          <span className="tabular-nums" title={
            fiveGwXpPerCost(row.original, priceSource) == null
              ? `Unavailable: requires a complete GW${gwFrom}–${gwFrom + 4} forecast and a valid current FPL price.`
              : `${fmt(row.original.fiveGwXp, 2)} xP ÷ ${price(playerPrice(row.original.player, priceSource))}. ${playerPriceTitle(row.original.player, priceSource)}`
          }>
            {fmt(fiveGwXpPerCost(row.original, priceSource), 2)}
          </span>
        ),
      }] : []),
      ...beforeFixtureColumns,
      ...gwColumns,
      ...extraColumns,
    ];
  }, [
    view,
    colorSource,
    gwFrom,
    gwTo,
    formHeading,
    formColumnProfile,
    showGwFromXp,
    tx,
    weekly,
    xpBasis,
    xpLabel,
    nameSuffix,
    beforeFixtureColumns,
    extraColumns,
    opponentIndexOf,
    priceSource,
  ]);

  const table = useLegacyTable({
    data: rows,
    columns,
    ...(formColumnProfile === "players" ? {
      getRowId: ({ player }: PlayerStatRow) => `${player.run_id}/${player.season}/${player.code}`,
    } : {}),
    state: { sorting, expanded },
    onSortingChange: setSorting,
    onExpandedChange: setExpanded,
    getRowCanExpand: () => true,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getExpandedRowModel: getExpandedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    initialState: { pagination: { pageIndex: 0, pageSize } },
  });

  const pageCount = table.getPageCount();
  const pageIndex = table.getState().pagination.pageIndex;

  return (
    <DecisionTableFullscreen label={fullscreenLabel} captureContext={`${showGwFromXp ? `${basisLabel} xP · ` : ""}${view} · GW${gwFrom}–${gwTo} · Page ${pageIndex + 1}/${Math.max(1, pageCount)} · ${rows.length} filtered players · Forecast as of ${rows[0]?.player.as_of ?? "unavailable"}. Prices: ${priceSource === "current" ? "latest captured FPL" : "forecast vintage"}. ${formScopeLabel ? `Observed: ${formScopeLabel}.` : ""} Displayed values; no new forecast.`}>
      {({ isFullscreen }) => (
        <div className={`flex flex-col gap-2 ${isFullscreen ? "min-h-0 flex-1" : ""}`}>
          {formScopeLabel && (
            <p
              id={formScopeId}
              className="flex flex-wrap items-baseline gap-x-2 px-2 text-[11px] text-muted-foreground"
              title={formTitle}
            >
              {showGwFromXp && <strong>{basisLabel} xP</strong>}
              <span className="font-medium text-foreground">Observed stats</span>
              <span>{formScopeLabel}</span>
              {formColumnProfile === "players" && showGwFromXp && (
                <span>{tx("Published GA probabilities cover whole gameweeks and stay the same across xP bases.",
                  "ความน่าจะเป็น GA ที่เผยแพร่ครอบคลุมทั้ง GW และไม่เปลี่ยนตามวิธีแสดง xP")}</span>
              )}
            </p>
          )}
          <div
            className={`${
              isFullscreen ? "min-h-0 max-h-none flex-1" : "max-h-[calc(100vh-12rem)]"
            } overflow-auto overscroll-contain`}
          >
        <Table
          containerClassName="overflow-visible"
          aria-describedby={formScopeLabel ? formScopeId : undefined}
        >
          <TableHeader>
            {table.getHeaderGroups().map((headerGroup) => (
              <TableRow key={headerGroup.id}>
                {headerGroup.headers.map((header) => (
                  <SortableHead
                    key={header.id}
                    pinned={formColumnProfile === "players" && header.column.id === "player_web_name"}
                    sorted={header.column.getIsSorted()}
                    canSort={header.column.getCanSort()}
                    onToggle={header.column.getToggleSortingHandler()}
                    title={
                      header.column.id.startsWith("form-") ? formTitle : undefined
                    }
                  >
                    {flexRender(header.column.columnDef.header, header.getContext())}
                  </SortableHead>
                ))}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.length === 0 ? (
              <TableRow>
                <TableCell colSpan={table.getVisibleLeafColumns().length} className="text-muted-foreground">
                  {emptyMessage}
                </TableCell>
              </TableRow>
            ) : (
              table.getRowModel().rows.flatMap((row) => {
                const cells = (
                  <TableRow key={row.id} className={`group/player-row ${rowClassName?.(row.original) ?? ""}`}>
                    {row.getVisibleCells().map((cell) => (
                      <TableCell key={cell.id} className={`${CELL_CLASS} ${
                        formColumnProfile === "players" && cell.column.id === "player_web_name"
                          ? "sticky left-0 z-20 bg-background group-hover/player-row:bg-muted shadow-[1px_0_0_var(--border)]"
                          : ""
                      }`}>
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </TableCell>
                    ))}
                  </TableRow>
                );
                if (!row.getIsExpanded()) return [cells];
                const player = row.original.player;
                const forecastDetail = forecastDetailColumns(view);
                // Forecast detail follows match time; historical detail is selected and ordered
                // by the Players route's rolling page-wide season/gameweek scope.
                const forecastFixtures = [...player.fixtures].sort(
                  (a, b) =>
                    (a.kickoff_time ?? "9999").localeCompare(b.kickoff_time ?? "9999") ||
                    a.gw - b.gw,
                );
                const historicalFixtures = row.original.actualDetails ?? [];
                return [
                  cells,
                  <TableRow key={`${row.id}-detail`}>
                    <TableCell colSpan={row.getVisibleCells().length} className="bg-muted/40 p-3">
                      <div className="max-w-4xl space-y-1">
                        <AvailabilityBadge player={player} details />
                        {weekly && <DecisionDetail row={row.original} gw={gwFrom} />}
                        <p className="text-xs font-medium">
                          {player.web_name} ({player.position}, {player.team_short_name}) —
                          {expandedRowMode === "historical"
                            ? " rolling latest five ended GWs across forecast and prior season (newest first)"
                            : " forecast per-fixture detail"}
                          {expandedRowMode === "forecast" && player.form
                            ? ` · form anchored ${player.form.season} GW${player.form.as_at_gw}`
                            : null}
                        </p>
                        <Table
                          aria-label={
                            expandedRowMode === "historical"
                              ? `${player.web_name} recent actual fixtures`
                              : `${player.web_name} forecast fixtures`
                          }
                        >
                          <TableHeader>
                            <TableRow>
                              {expandedRowMode === "historical"
                                ? HISTORICAL_DETAIL_COLUMNS.map((column) => (
                                    <TableHead
                                      key={column.key}
                                      className="h-7 px-2 text-[11px]"
                                      title={column.title}
                                      aria-label={column.headerAriaLabel}
                                    >
                                      {column.label}
                                    </TableHead>
                                  ))
                                : forecastDetail.map((column) => (
                                    <TableHead
                                      key={column.key}
                                      className={`h-7 px-2 text-[11px] ${column.muted ? "opacity-50" : ""}`}
                                    >
                                      {column.label}
                                    </TableHead>
                                  ))}
                            </TableRow>
                          </TableHeader>
                          <TableBody>
                            {expandedRowMode === "historical" ? (
                              historicalFixtures.length > 0 ? (
                                historicalFixtures.map((fixture) => (
                                  <TableRow key={`${fixture.season}-${fixture.fixture}`}>
                                    {HISTORICAL_DETAIL_COLUMNS.map((column) => (
                                      <TableCell
                                        key={column.key}
                                        className="px-2 py-1 text-[11px] tabular-nums"
                                        title={column.cellTitle?.(fixture)}
                                        aria-label={column.cellAriaLabel?.(fixture)}
                                      >
                                        {column.value(fixture)}
                                      </TableCell>
                                    ))}
                                  </TableRow>
                                ))
                              ) : (
                                <TableRow>
                                  <TableCell
                                    colSpan={HISTORICAL_DETAIL_COLUMNS.length}
                                    className="px-2 py-2 text-[11px] text-muted-foreground"
                                  >
                                    No ended fixture history exists in the rolling latest-five-GW window.
                                  </TableCell>
                                </TableRow>
                              )
                            ) : (
                              forecastFixtures.map((fixture) => (
                                <TableRow key={fixture.fixture}>
                                  {forecastDetail.map((column) => (
                                    <TableCell
                                      key={column.key}
                                      className={`px-2 py-1 text-[11px] tabular-nums ${column.muted ? "opacity-50" : ""}`}
                                    >
                                      {column.value(fixture)}
                                    </TableCell>
                                  ))}
                                </TableRow>
                              ))
                            )}
                          </TableBody>
                        </Table>
                      </div>
                    </TableCell>
                  </TableRow>,
                ];
              })
            )}
          </TableBody>
          {summaryRows.length > 0 && (
            <TableFooter aria-label="Planned squad xP totals">
              {summaryRows.map((summary) => (
                <TableRow key={summary.id} className={summary.className}>
                  {table.getVisibleLeafColumns().map((column, columnIndex) =>
                    columnIndex === 1 ? (
                      <TableHead
                        key={column.id}
                        scope="row"
                        className={`${CELL_CLASS} h-auto text-left font-semibold`}
                      >
                        {summary.label}
                      </TableHead>
                    ) : (
                      <TableCell key={column.id} className={`${CELL_CLASS} tabular-nums`}>
                        {columnIndex === 0 ? null : summary.values[column.id] ?? null}
                      </TableCell>
                    ),
                  )}
                </TableRow>
              ))}
            </TableFooter>
          )}
        </Table>
          </div>
      {summaryRows.length > 0 && summaryNote != null && (
        <p className="px-2 text-[10px] text-muted-foreground">{summaryNote}</p>
      )}
      {rows.length > pageSize && (
        <div className="flex items-center justify-between text-xs text-muted-foreground">
          <span>
            {pageIndex * pageSize + 1}–{Math.min((pageIndex + 1) * pageSize, rows.length)} of{" "}
            {rows.length}
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="sm"
              onClick={() => table.previousPage()}
              disabled={!table.getCanPreviousPage()}
              aria-label="Previous page"
            >
              <ChevronLeft className="size-4" />
            </Button>
            <span>
              page {pageIndex + 1} / {pageCount}
            </span>
            <Button
              variant="outline"
              size="sm"
              onClick={() => table.nextPage()}
              disabled={!table.getCanNextPage()}
              aria-label="Next page"
            >
              <ChevronRight className="size-4" />
            </Button>
          </div>
        </div>
      )}
        </div>
      )}
    </DecisionTableFullscreen>
  );
}
