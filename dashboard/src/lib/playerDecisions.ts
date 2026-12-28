import type { DecisionWeek, ForecastRun, PlayerDecision, PlayerRecord } from "@/data/types";

export type DecisionRun = Pick<ForecastRun, "run_id" | "season" | "as_of" | "gw_from" | "gw_to">;
export type XpBasis = "adjusted" | "conditional" | "raw";

function instant(value: string): number {
  return typeof value === "string" && /T.*(?:Z|[+-]\d\d:\d\d)$/.test(value)
    ? Date.parse(value) : NaN;
}

function integer(value: unknown, min: number, max = Number.MAX_SAFE_INTEGER): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= min && value <= max;
}

function validRecent(recent: PlayerDecision["recent"]): boolean {
  if (recent === null) return true;
  if (!recent) return false;
  const { games, minutes_games, starts_games, starts, minutes, sixty } = recent;
  return integer(games, 1, 5) && integer(minutes_games, 0, games) && integer(starts_games, 0, games)
    && (starts_games ? integer(starts, 0, starts_games) : starts === null)
    && (minutes_games
      ? integer(sixty, 0, minutes_games) && integer(minutes, 60 * sixty, 90 * sixty + 59 * (minutes_games - sixty))
      : minutes === null && sixty === null);
}

function validWeek(player: PlayerRecord, week: DecisionWeek, gw: number, datedBan: boolean): boolean {
  if (week?.gw !== gw || !Array.isArray(week.legs)
    || week.input_role !== (gw === player.decision?.next_gw ? "next_round" : "carried_forward")
    || !Number.isFinite(week.adjusted_xp) || week.adjusted_xp < 0
    || !Number.isFinite(week.raw_xp) || week.raw_xp < 0) return false;
  const fixtures = player.fixtures.filter(f => f.gw === gw);
  const ids = new Set(fixtures.map(f => f.fixture));
  if (ids.size !== fixtures.length || week.legs.length !== fixtures.length) return false;
  for (const leg of week.legs) {
    if (!integer(leg?.fixture, 1) || !ids.delete(leg.fixture)
      || !["before", "on", "after", "unknown"].includes(leg.date_relation)) return false;
  }
  if (week.schedule !== "missing" && week.schedule !== (fixtures.length ? "scheduled" : "blank")) return false;
  if (!fixtures.length && (week.raw_xp !== 0 || week.adjusted_xp !== 0)) return false;
  if (fixtures.some(f => f.expected_points == null || !Number.isFinite(f.expected_points) || f.expected_points < 0)
    || Math.abs(fixtures.reduce((sum, f) => sum + f.expected_points!, 0) - week.raw_xp) > 1e-9) return false;
  // The publisher owns the adjustment. Accept legacy closed weeks and verify any clearance.
  const closed = week.adjusted_xp === 0 && week.if_available_xp === null;
  if (player.availability_multiplier === 0) {
    if (closed) return true;
    return datedBan && week.schedule === "scheduled"
      && week.legs.some(leg => leg.date_relation === "on" || leg.date_relation === "after")
      && week.adjusted_xp === week.raw_xp && week.if_available_xp === week.raw_xp;
  }
  // If the first GW was already cleared, a later blank or earlier-dated fixture can be closed.
  if (player.availability_multiplier === 1 && datedBan && closed
    && week.input_role === "carried_forward" && week.schedule !== "missing"
    && week.legs.every(leg => leg.date_relation === "before")) return true;
  return week.if_available_xp === (week.schedule === "missing" ? null : week.raw_xp);
}

/** Match a whole, unclipped player to the selected forecast before exposing evidence. */
export function eligibleDecision(player: PlayerRecord, run: DecisionRun | null): PlayerDecision | null {
  const d = player.decision;
  if (!run || !d || d.schema_version !== 1 || d.player_model !== "comet_v3_full_engine"
    || d.forecast_role !== "primary" || !run.run_id || run.run_id !== player.run_id
    || !run.season || player.season !== run.season || !integer(player.code, 1) || !integer(player.team_code, 1)
    || !integer(run.gw_from, 1, 38) || !integer(run.gw_to, run.gw_from, 38) || d.next_gw !== run.gw_from
    || !Array.isArray(d.weeks) || d.weeks.length !== run.gw_to - run.gw_from + 1
    || typeof player.availability_status !== "string"
    || player.availability_multiplier == null || !Number.isFinite(player.availability_multiplier)
    || player.availability_multiplier < 0 || player.availability_multiplier > 1
    || (player.chance_of_playing !== null && (!Number.isFinite(player.chance_of_playing)
      || player.chance_of_playing < 0 || player.chance_of_playing > 100))
    || !validRecent(d.recent)) return null;
  const cutoff = instant(run.as_of);
  if (instant(player.as_of) !== cutoff || !(instant(d.bootstrap_known_at) <= cutoff && cutoff <= instant(d.recorded_at))) return null;
  if (d.notice_kind === null) {
    if (d.notice_date !== null) return null;
  } else {
    const noticeByStatus: Record<string, string> = { i: "injury", d: "injury", s: "suspension", n: "parent_club" };
    const date = d.notice_date;
    const year = Number(run.season.slice(0, 4));
    if (!d.notice_kind || d.notice_kind !== noticeByStatus[player.availability_status]
      || typeof date !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(date)
      || !Number.isFinite(Date.parse(date)) || new Date(date).toISOString().slice(0, 10) !== date
      || date < `${year}-07-01` || date >= `${year + 1}-07-01`) return null;
  }
  if (new Set(player.fixtures.map(f => f.fixture)).size !== player.fixtures.length
    || player.fixtures.some(f => !integer(f.gw, run.gw_from, run.gw_to))) return null;
  const datedBan = player.chance_of_playing === 0 && (
    (player.availability_status === "s" && d.notice_kind === "suspension")
    || (player.availability_status === "n" && d.notice_kind === "parent_club")
  );
  return d.weeks.every((week, i) => validWeek(player, week, run.gw_from + i, datedBan)) ? d : null;
}

export function decisionRange(player: PlayerRecord, from: number, to: number): {
  adjusted: number | null;
  conditional: number | null;
} {
  const d = player.decision;
  const unavailable = { adjusted: null, conditional: null };
  if (!d || !Array.isArray(d.weeks) || !integer(d.next_gw, 1, 38)
    || !eligibleDecision(player, { ...player, gw_from: d.next_gw, gw_to: d.next_gw + d.weeks.length - 1 })) return unavailable;
  return sumDecisionWeeks(d, from, to);
}

/** Used after checking the full player once against the page's selected run. */
export function sumDecisionWeeks(d: PlayerDecision | null, from: number, to: number) {
  const unavailable = { adjusted: null, conditional: null };
  if (!d || !integer(from, d.next_gw, 38) || !integer(to, from, 38)) return unavailable;
  let adjusted = 0;
  let conditional: number | null = 0;
  for (let gw = from; gw <= to; gw++) {
    const week = d.weeks[gw - d.next_gw];
    if (week?.gw !== gw || week.schedule === "missing") return unavailable;
    adjusted += week.adjusted_xp;
    conditional = conditional == null || week.if_available_xp == null ? null : conditional + week.if_available_xp;
  }
  return { adjusted, conditional };
}
