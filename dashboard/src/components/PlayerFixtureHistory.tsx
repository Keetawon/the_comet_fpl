import { useMemo, useState, type ReactNode } from "react";
import { AvailabilityBadge } from "@/components/AvailabilityBadge";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { PlayerObservedActualsRecord, PlayerRecord } from "@/data/types";
import { useLanguage } from "@/lib/i18n";
import {
  aggregateObservedPoints,
  aggregatePlayerActuals,
  latestPlayerActualDetails,
  type ActualSeasonGameweek,
  type PlayerHistoricalFixture,
} from "@/lib/playerActuals";

const PREVIEW_SIZE = 5;
const fmt = (value: number | null | undefined, digits: number) =>
  value == null ? "–" : value.toFixed(digits);

function fixturePoints(fixture: PlayerHistoricalFixture) {
  const points = fixture.outcome_status === "provisional"
    ? fixture.total_points_as_recorded
    : fixture.points_under_rules_2026_27;
  if (points == null) return "–";
  const tone = fixture.minutes === 0 && points === 0
    ? "text-muted-foreground"
    : points >= 6
      ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200"
      : points <= 0
        ? "bg-rose-100 text-rose-900 dark:bg-rose-950 dark:text-rose-200"
        : "bg-muted text-foreground";
  return (
    <span className={`inline-block min-w-6 rounded px-1 py-0.5 text-center font-semibold ${tone}`}>
      {fmt(points, 0)}
    </span>
  );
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
  {
    key: "minutes",
    label: "Min",
    value: (fixture) => fixture.minutes === 0
      ? <span className="whitespace-nowrap">0 <span className="text-[9px]">DNP</span></span>
      : fmt(fixture.minutes, 0),
  },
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
    value: fixturePoints,
    cellTitle: (fixture) =>
      fixture.outcome_status === "provisional"
        ? "Raw provisional FPL points as recorded; may change"
        : "Finalized fixture points replayed under the 2026/27 scoring rules",
  },
];

function pinnedColumn(key: string) {
  if (key === "opponent") return "sticky left-0 bg-card shadow-[1px_0_0_var(--border)]";
  if (key === "points_under_rules_2026_27") {
    return "sticky right-0 min-w-14 bg-card text-center shadow-[-1px_0_0_var(--border)]";
  }
  return "";
}

interface HistoryProps {
  player: PlayerRecord;
  selected: readonly PlayerHistoricalFixture[];
  selectedWeeks: readonly ActualSeasonGameweek[];
  latestWeeks: readonly ActualSeasonGameweek[];
  records: readonly PlayerObservedActualsRecord[];
}

/** Mounted only while expanded, keyed by player and selected endpoints at the call site. */
export function PlayerFixtureHistory({
  player,
  selected,
  selectedWeeks,
  latestWeeks,
  records,
}: HistoryProps) {
  const { tx } = useLanguage();
  const [latest, setLatest] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const weeks = latest ? latestWeeks : selectedWeeks;
  const first = weeks[0];
  const last = weeks.at(-1);
  const fixtures = useMemo(() => {
    if (latest) return latestPlayerActualDetails(records, [...latestWeeks].reverse());
    // The aggregate uses chronological GW order, with the newest kickoff first within
    // each double. Stable-sort just the GW groups so both legs keep their kickoff order.
    return [...selected].sort((a, b) =>
      a.season === b.season ? b.gw - a.gw : a.season === player.season ? -1 : 1,
    );
  }, [latest, records, latestWeeks, selected, player.season]);
  const form = useMemo(() => aggregatePlayerActuals(fixtures), [fixtures]);
  const points = useMemo(() => aggregateObservedPoints(fixtures), [fixtures]);
  const visible = showAll ? fixtures : fixtures.slice(0, PREVIEW_SIZE);
  const selectPeriod = (next: boolean) => {
    if (next !== latest) {
      setLatest(next);
      setShowAll(false);
    }
  };

  return (
    <div className="sticky left-3 w-[calc(100cqi-1.5rem)] max-w-6xl space-y-2 whitespace-normal">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">
            {player.web_name}{" "}
            <span className="text-xs font-normal text-muted-foreground">
              ({player.position}, {player.team_short_name})
            </span>
          </h3>
          {first && last && (
            <p className="text-xs text-muted-foreground">
              {first.season} GW{first.gw}
              {first !== last && ` → ${last.season} GW${last.gw}`}
              {" · "}{tx("newest first", "ใหม่สุดก่อน")}
            </p>
          )}
        </div>
        <div
          role="group"
          aria-label={tx("Fixture history", "ช่วงสถิติรายนัด")}
          className="flex rounded-lg border bg-background p-0.5"
        >
          <Button
            type="button"
            size="sm"
            variant={latest ? "ghost" : "default"}
            aria-pressed={!latest}
            onClick={() => selectPeriod(false)}
          >
            {tx("Selected period", "ช่วงที่เลือก")}
          </Button>
          <Button
            type="button"
            size="sm"
            variant={latest ? "default" : "ghost"}
            aria-pressed={latest}
            onClick={() => selectPeriod(true)}
          >
            {tx("Latest 5 GWs", "5 GW ล่าสุด")}
          </Button>
        </div>
      </div>
      {form && (
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-xs tabular-nums">
          <span>{tx("Apps", "ลงเล่น")} <strong>{form.appearances}</strong></span>
          <span>{tx("Min", "นาที")} <strong>{fmt(form.minutes, 0)}</strong></span>
          <span>{tx("Goals", "ประตู")} <strong>{fmt(form.goals_scored, 0)}</strong></span>
          <span>{tx("Assists", "แอสซิสต์")} <strong>{fmt(form.assists, 0)}</strong></span>
          <span>{tx("Pts", "แต้ม")} <strong>{fmt(points.points, 0)}</strong></span>
          {points.includesProvisional && (
            <span className="text-amber-800 dark:text-amber-200">
              {tx("Includes provisional stats", "รวมสถิติที่ยังไม่ยืนยัน")}
            </span>
          )}
        </div>
      )}
      {fixtures.length > PREVIEW_SIZE && (
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span>
            {tx(`${visible.length} of ${fixtures.length} fixtures`, `แสดง ${visible.length} จาก ${fixtures.length} นัด`)}
          </span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-expanded={showAll}
            onClick={() => setShowAll(!showAll)}
          >
            {showAll ? tx("Show less", "ย่อรายการ") : tx("Show all", "ดูทั้งหมด")}
          </Button>
        </div>
      )}
      <Table aria-label={`${player.web_name} recent actual fixtures`}>
        <TableHeader>
          <TableRow>
            {HISTORICAL_DETAIL_COLUMNS.map((column) => (
              <TableHead
                key={column.key}
                className={`h-7 px-2 text-[11px] ${pinnedColumn(column.key)}`}
                title={column.title}
                aria-label={column.headerAriaLabel}
              >
                {column.label}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {visible.length === 0 && (
            <TableRow>
              <TableCell colSpan={HISTORICAL_DETAIL_COLUMNS.length} className="text-xs text-muted-foreground">
                {tx("No ended fixtures in this period.", "ไม่มีข้อมูลนัดที่จบแล้วในช่วงนี้")}
              </TableCell>
            </TableRow>
          )}
          {visible.map((fixture) => (
            <TableRow
              key={`${fixture.season}-${fixture.fixture}`}
              className={fixture.minutes === 0 ? "text-muted-foreground" : undefined}
            >
              {HISTORICAL_DETAIL_COLUMNS.map((column) => (
                <TableCell
                  key={column.key}
                  className={`px-2 py-1 text-[11px] tabular-nums ${pinnedColumn(column.key)}`}
                  title={column.cellTitle?.(fixture)}
                  aria-label={column.cellAriaLabel?.(fixture)}
                >
                  {column.value(fixture)}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <AvailabilityBadge player={player} details />
    </div>
  );
}
