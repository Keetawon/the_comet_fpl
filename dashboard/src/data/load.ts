// Static read-model data layer. The dashboard reads ONLY these JSON files -- it never
// queries DuckDB and never reads Parquet. Point VITE_DATA_BASE at a copy of the published
// read-model directory (default: the files copied into public/data by the dev setup in
// README.md).

import type {
  DashboardManifest,
  FixtureScheduleOverlay,
  CleanSheetScoreBlock,
  ForecastAccuracyScoreBlock,
  NextGwPlan,
  OptimizerAuditData,
  PlanKind,
  PlayerForecastAccuracyRun,
  PlayerForecastCalibration,
  PlayerForecastCoverage,
  PlayerForecastObservation,
  PlayerForecastVsActualData,
  PlayerActualsData,
  PlayerActualsRecord,
  PlayerProvisionalActualsData,
  PlayerProvisionalActualsRecord,
  PlayerHorizon,
  PlayerHorizonsData,
  PlayerHorizonsRecord,
  PlayerRecord,
  SummaryData,
  TeamAccuracyScoreSet,
  TeamForecastAccuracyRun,
  TeamForecastCalibration,
  TeamForecastCoverage,
  TeamForecastObservation,
  TeamForecastVsActualData,
  TeamActualsData,
  TeamActualsRecord,
  TeamProvisionalActualsData,
  TeamProvisionalActualsRecord,
  TeamRecord,
  FixtureEnvironmentSummary,
} from "./types";
import { PLAYER_HORIZON_FIELDS } from "./types";
import { resolveDataUrl } from "./publicData";
import { validDeadlineReport } from "@/lib/deadlineMonitor";
import { AVAILABILITY_LABEL } from "@/lib/availability";
import { applyLivePlayers, applyLiveTeams, applyLiveSchedule, loadLiveFpl } from "./liveFpl";

// Session caches: each bounded public read model is fetched, parsed, and validated
// once per tab. Failed attempts are evicted for retry; publicData rejects oversized payloads.
const cache = new Map<string, Promise<unknown>>();
const validatedCache = new Map<string, Promise<unknown>>();

function cachedLoader<T>(key: string, loader: () => Promise<T>): Promise<T> {
  const hit = validatedCache.get(key);
  if (hit) return hit as Promise<T>;
  const pending = loader();
  validatedCache.set(key, pending);
  pending.catch(() => validatedCache.delete(key));
  return pending;
}
const DASHBOARD_SCHEMA_VERSION = 9;
const FORECAST_ACCURACY_SCHEMA_VERSION = 9;
const HORIZON_VALUE_DECIMAL_PLACES = 6;
const HORIZON_SCALE = 10 ** HORIZON_VALUE_DECIMAL_PLACES;
const PLAN_KINDS = new Set<PlanKind>([
  "platform_default",
  "platform_diagnostic",
  "user_custom",
]);

function fetchJson<T>(name: string): Promise<T> {
  const hit = cache.get(name);
  if (hit) return hit as Promise<T>;
  const pending = (async () => {
    const url = await resolveDataUrl(`data/${name}`);
    const response = await fetch(url);
    if (!response.ok) {
      throw new Error(
        `could not load ${url} (${response.status}); generate the read models ` +
          `first -- see dashboard/README.md`,
      );
    }
    return (await response.json()) as T;
  })();
  cache.set(name, pending);
  pending.catch(() => cache.delete(name));
  return pending as Promise<T>;
}

function readModelObject(
  payload: unknown,
  filename: string,
  schema: string,
): Record<string, unknown> {
  if (!payload || typeof payload !== "object") {
    throw new Error(`invalid ${filename}: expected a schema-v9 object`);
  }
  const candidate = payload as Record<string, unknown>;
  if (
    candidate.schema !== schema ||
    candidate.json_schema_version !== DASHBOARD_SCHEMA_VERSION
  ) {
    throw new Error(
      `unsupported ${filename} schema: expected ${schema} version ${DASHBOARD_SCHEMA_VERSION}; ` +
        "republish the dashboard read models",
    );
  }
  return candidate;
}

export interface FixtureMatrixData {
  environmentSummary?: Record<string, FixtureEnvironmentSummary>;
  teams: TeamRecord[];
  schedule: FixtureScheduleOverlay;
  manifest: DashboardManifest | null;
  easeIndexFormulaVersion: string;
}

export interface PlayersData {
  players: PlayerRecord[];
  manifest: DashboardManifest | null;
}

/** The manifest is optional metadata; every record repeats run_id/as_of anyway. */
export function loadDashboardManifest(): Promise<DashboardManifest | null> {
  return cachedLoader("manifest", async () => {
    try {
      const payload = await fetchJson<unknown>("manifest.json");
      const manifest = readModelObject(
        payload,
        "manifest.json",
        "fpl.dashboard-read-models",
      );
      if (
        typeof manifest.content_sha256 !== "string" ||
        !/^[0-9a-f]{64}$/.test(manifest.content_sha256) ||
        !Array.isArray(manifest.runs)
      ) {
        throw new Error("invalid manifest.json: published content hash or runs are missing");
      }
      return manifest as unknown as DashboardManifest;
    } catch {
      return null;
    }
  });
}

export function loadFixtureMatrix(): Promise<FixtureMatrixData> {
  return cachedLoader("fixture_matrix", async () => {
    const [payload, manifest, live] = await Promise.all([
      fetchJson<unknown>("fixture_matrix.json"),
      loadDashboardManifest(),
      loadLiveFpl(),
    ]);
    const candidate = readModelObject(
      payload,
      "fixture_matrix.json",
      "fpl.dashboard-fixture-matrix",
    );
    if (!Array.isArray(candidate.teams)) {
      throw new Error("invalid fixture_matrix.json: teams must be an array");
    }
    const teams = candidate.teams as TeamRecord[];
    const schedule = candidate.schedule as Partial<FixtureScheduleOverlay> | undefined;
    if (
      (schedule?.schema_version !== 1 && schedule?.schema_version !== 2) ||
      schedule?.semantics !== "current_at_export_not_forecast_vintage" ||
      typeof schedule.export_created_at !== "string" ||
      typeof schedule.database_sha256 !== "string" ||
      !Array.isArray(schedule.teams)
    ) {
      throw new Error(
        "invalid fixture_matrix.json: current official schedule overlay is missing; " +
          "republish the dashboard read models",
      );
    }
    const versions = new Set(teams.flatMap((t) => t.fixtures.map((f) => f.ease_index_formula_version)));
    return {
      environmentSummary: candidate.environment_summary as FixtureMatrixData["environmentSummary"],
      teams: applyLiveTeams(teams, live, schedule.export_created_at),
      schedule: applyLiveSchedule(schedule as FixtureScheduleOverlay, live),
      manifest,
      easeIndexFormulaVersion: versions.size === 1 ? [...versions][0] : [...versions].join(", "),
    };
  });
}

export function loadPlayers(): Promise<PlayersData> {
  return cachedLoader("players", async () => {
    const [payload, manifest, live] = await Promise.all([
      fetchJson<unknown>("players.json"),
      loadDashboardManifest(),
      loadLiveFpl(),
    ]);
    const candidate = readModelObject(payload, "players.json", "fpl.dashboard-players");
    if (!Array.isArray(candidate.players)) {
      throw new Error("invalid players.json: players must be an array");
    }
    const runById = new Map((manifest?.runs ?? []).map((value) => [value.run_id, value]));
    const sha256Re = /^[0-9a-f]{64}$/;
    for (const rawPlayer of candidate.players) {
      if (
        rawPlayer == null ||
        typeof rawPlayer !== "object" ||
        typeof (rawPlayer as Record<string, unknown>).cold_start_player !== "boolean"
      ) {
        throw new Error(
          "invalid players.json: every player must carry the forecast cold-start provenance flag; " +
            "republish the dashboard read models",
        );
      }
      const player = rawPlayer as PlayerRecord;
      if (player.current_availability != null) {
        const subject = "players.json current_availability";
        const current = objectValue(player.current_availability, subject);
        if (current.source !== "FPL" || current.semantics !== "current_reported_not_forecast" ||
            current.season !== player.season || current.code !== player.code) {
          throw new Error(`invalid ${subject}: source, semantics or player identity mismatch`);
        }
        const status = nullableString(current.status, `${subject}.status`);
        if (status != null && !Object.hasOwn(AVAILABILITY_LABEL, status)) {
          throw new Error(`invalid ${subject}: unrecognized FPL status`);
        }
        if (current.chance_of_playing_next_round !== null &&
            (!Number.isInteger(current.chance_of_playing_next_round) ||
             (current.chance_of_playing_next_round as number) < 0 ||
             (current.chance_of_playing_next_round as number) > 100)) {
          throw new Error(`invalid ${subject}: chance must be null or an integer from 0 to 100`);
        }
        if (current.news !== null && typeof current.news !== "string") {
          throw new Error(`invalid ${subject}: news must be text or null`);
        }
        if (current.news_added !== null) timezoneAwareIsoValue(current.news_added, `${subject}.news_added`);
        timezoneAwareIsoValue(current.captured_at, `${subject}.captured_at`);
        stringValue(current.capture_id, `${subject}.capture_id`);
        if (typeof current.source_sha256 !== "string" || !sha256Re.test(current.source_sha256)) {
          throw new Error(`invalid ${subject}: source hash is missing or malformed`);
        }
        if (current.next_gw !== null && integerValue(current.next_gw, `${subject}.next_gw`, 1) > 38) {
          throw new Error(`invalid ${subject}: next gameweek must be at most 38`);
        }
      }
      if (player.current_price != null) {
        const subject = "players.json current_price";
        const current = strictObject(player.current_price, [
          "source", "season", "code", "now_cost", "captured_at", "capture_id", "source_sha256", "semantics",
        ], subject);
        if (current.source !== "FPL" || current.semantics !== "current_reported_not_forecast" ||
            current.season !== player.season || current.code !== player.code) {
          throw new Error(`invalid ${subject}: source, semantics or player identity mismatch`);
        }
        if (current.now_cost !== null) integerValue(current.now_cost, `${subject}.now_cost`, 1);
        timezoneAwareIsoValue(current.captured_at, `${subject}.captured_at`);
        stringValue(current.capture_id, `${subject}.capture_id`);
        if (typeof current.source_sha256 !== "string" || !sha256Re.test(current.source_sha256)) {
          throw new Error(`invalid ${subject}: source hash is missing or malformed`);
        }
        if (player.current_availability != null && (
          player.current_availability.captured_at !== current.captured_at ||
          player.current_availability.capture_id !== current.capture_id ||
          player.current_availability.source_sha256 !== current.source_sha256
        )) throw new Error(`invalid ${subject}: price and availability must share a capture`);
      }
      const run = runById.get(player.run_id);
      if (player.goal_involvement == null) {
        if (run?.goal_involvement_model != null) {
          throw new Error("players.json lost its published goal_involvement block");
        }
        continue;
      }
      const subject = "players.json goal_involvement";
      const event = strictObject(player.goal_involvement, [
        "schema_version", "threshold", "model", "semantics", "gameweeks",
      ], subject);
      if (event.schema_version !== 1 || event.threshold !== 2 ||
          (event.model !== "component_baseline" && event.model !== "trained_event") ||
          event.semantics !== "whole_gameweek_probability_and_mean_next_5" ||
          !Array.isArray(event.gameweeks) || event.gameweeks.length === 0) {
        throw new Error(`invalid ${subject}: unsupported event contract`);
      }
      if (run && (run.goal_involvement_model !== event.model || run.season !== player.season ||
          event.gameweeks.length !== run.horizon_gameweeks ||
          (event.gameweeks[0] as Record<string, unknown>).gw !== run.gw_from)) {
        throw new Error(`invalid ${subject}: event model or horizon differs from its forecast`);
      }
      let previous = 0;
      const gws = event.gameweeks;
      for (let i = 0; i < gws.length; i += 1) {
        const row = strictObject(gws[i], ["gw", "probability_ge_2", "mean_next_5"], subject);
        const gw = integerValue(row.gw, `${subject}.gw`, 1);
        if (gw > 38 || (previous !== 0 && gw !== previous + 1)) {
          throw new Error(`invalid ${subject}: gameweeks must be unique and consecutive`);
        }
        previous = gw;
        const pGe2 = row.probability_ge_2;
        if (typeof pGe2 !== "number" || !Number.isFinite(pGe2) || pGe2 < 0 || pGe2 > 1) {
          throw new Error(`invalid ${subject}: probability_ge_2 must be a probability`);
        }
        const mean5 = row.mean_next_5;
        if (mean5 !== null && (typeof mean5 !== "number" || !Number.isFinite(mean5) || mean5 < 0 || mean5 > 1)) {
          throw new Error(`invalid ${subject}: mean_next_5 must be a probability`);
        }
        const complete = i + 4 < gws.length;
        if ((mean5 !== null) !== complete) {
          throw new Error(`invalid ${subject}: five-GW mean needs exactly five published gameweeks`);
        }
      }
    }
    return { players: applyLivePlayers(candidate.players as PlayerRecord[], live), manifest };
  });
}

const PLAYER_ACTUAL_KEYS = [
  "gw",
  "fixture",
  "kickoff_time",
  "team_code",
  "team_short_name",
  "opponent_team_code",
  "opponent_short_name",
  "was_home",
  "minutes",
  "starts",
  "goals_scored",
  "assists",
  "clean_sheets",
  "goals_conceded",
  "saves",
  "bonus",
  "bps",
  "defensive_contribution",
  "expected_goals",
  "expected_assists",
  "expected_goals_conceded",
  "points_under_rules_2026_27",
] as const;

const PLAYER_ACTUAL_METRIC_KEYS = PLAYER_ACTUAL_KEYS.slice(8);
const PLAYER_RECORD_KEYS = ["season", "code", "actuals"] as const;
const TEAM_RECORD_KEYS = ["season", "team_code", "actuals"] as const;

function compareIdentityOrder(prevSeason: string | null, prevId: number, season: string, id: number): number {
  if (prevSeason === null) return 1;
  if (season !== prevSeason) return season < prevSeason ? -1 : 1;
  return id - prevId;
}

function compareFixtureOrder(
  prevGw: number,
  prevKickoffMs: number,
  prevFixture: number,
  gw: number,
  kickoffMs: number,
  fixture: number,
): number {
  if (gw !== prevGw) return gw - prevGw;
  if (kickoffMs !== prevKickoffMs) return kickoffMs - prevKickoffMs;
  return fixture - prevFixture;
}

/** Load normalized finalized observations; the browser only filters and aggregates these facts. */
export function loadPlayerActuals(): Promise<PlayerActualsData> {
  return cachedLoader("player_actuals", async () => {
    const payload = await fetchJson<unknown>("player_actuals.json");
    const candidate = readModelObject(
      payload,
      "player_actuals.json",
      "fpl.dashboard-player-actuals",
    );
    if (!Array.isArray(candidate.players)) {
      throw new Error("invalid player_actuals.json: players must be an array");
    }
    let prevSeason: string | null = null;
    let prevCode = 0;
    const players: PlayerActualsRecord[] = new Array(candidate.players.length);
    for (let playerIndex = 0; playerIndex < candidate.players.length; playerIndex += 1) {
      const value = candidate.players[playerIndex];
      const record = strictObject(value, PLAYER_RECORD_KEYS, `player_actuals.json.players[${playerIndex}]`);
      const season = stringValue(record.season, `player_actuals.json.players[${playerIndex}].season`);
      const code = integerValue(record.code, `player_actuals.json.players[${playerIndex}].code`, 1);
      const rawActuals = record.actuals;
      if (!Array.isArray(rawActuals) || !rawActuals.length) {
        throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals: expected a non-empty array`);
      }
      if (compareIdentityOrder(prevSeason, prevCode, season, code) <= 0) {
        throw new Error("invalid player_actuals.json: identities are duplicated or unordered");
      }
      prevSeason = season;
      prevCode = code;
      const fixtures = new Set<number>();
      let prevGw = -1;
      let prevKickoffMs = -Infinity;
      let prevFixture = -1;
      for (let actualIndex = 0; actualIndex < rawActuals.length; actualIndex += 1) {
        const actual = rawActuals[actualIndex];
        if (!actual || typeof actual !== "object" || Array.isArray(actual) || !hasExactKeys(actual, PLAYER_ACTUAL_KEYS)) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}]: expected exact keys ${PLAYER_ACTUAL_KEYS.join(", ")}`);
        }
        const row = actual as JsonObject;
        const gw = row.gw;
        const fixture = row.fixture;
        if (!Number.isInteger(gw) || (gw as number) < 1) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].gw: expected an integer >= 1`);
        }
        if (!Number.isInteger(fixture) || (fixture as number) < 1) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].fixture: expected an integer >= 1`);
        }
        const kickoffMs = timezoneAwareIsoEpoch(
          row.kickoff_time,
          `player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].kickoff_time`,
        );
        if (!Number.isInteger(row.team_code) || (row.team_code as number) < 1) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].team_code: expected an integer >= 1`);
        }
        if (typeof row.team_short_name !== "string" || !row.team_short_name.trim()) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].team_short_name: expected a non-empty string`);
        }
        if (!Number.isInteger(row.opponent_team_code) || (row.opponent_team_code as number) < 1) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].opponent_team_code: expected an integer >= 1`);
        }
        if (typeof row.opponent_short_name !== "string" || !row.opponent_short_name.trim()) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].opponent_short_name: expected a non-empty string`);
        }
        if (typeof row.was_home !== "boolean") {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].was_home`);
        }
        if (fixtures.has(fixture as number)) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}]: duplicate fixture ${fixture}`);
        }
        fixtures.add(fixture as number);
        if (prevGw !== -1 && compareFixtureOrder(prevGw, prevKickoffMs, prevFixture, gw as number, kickoffMs, fixture as number) < 0) {
          throw new Error(`invalid player_actuals.json.players[${playerIndex}]: actuals are not ordered`);
        }
        prevGw = gw as number;
        prevKickoffMs = kickoffMs;
        prevFixture = fixture as number;
        for (let k = 0; k < PLAYER_ACTUAL_METRIC_KEYS.length; k += 1) {
          const key = PLAYER_ACTUAL_METRIC_KEYS[k];
          const metric = row[key];
          if (metric !== null && (typeof metric !== "number" || !Number.isFinite(metric))) {
            throw new Error(`invalid player_actuals.json.players[${playerIndex}].actuals[${actualIndex}].${key}`);
          }
        }
      }
      players[playerIndex] = {
        season,
        code,
        actuals: rawActuals as PlayerActualsRecord["actuals"],
      };
    }
    return {
      schema: "fpl.dashboard-player-actuals",
      json_schema_version: DASHBOARD_SCHEMA_VERSION,
      players,
    };
  });
}

const TEAM_ACTUAL_KEYS = [
  "gw",
  "fixture",
  "kickoff_time",
  "opponent_team_code",
  "opponent_short_name",
  "was_home",
  "goals_for",
  "goals_against",
  "team_xg",
  "team_xgc",
  "team_bps",
  "defensive_contribution",
] as const;

function validateTeamActualRow(
  actual: unknown,
  keys: readonly string[],
  subject: string,
  actualIndex: number,
  requireTzIso: boolean,
): { row: TeamActualsRecord["actuals"][number]; gw: number; fixture: number; kickoffKey: string | number } {
  const actualSubject = `${subject}.actuals[${actualIndex}]`;
  const row = strictObject(actual, keys, actualSubject);
  const gw = integerValue(row.gw, `${actualSubject}.gw`, 1);
  const fixture = integerValue(row.fixture, `${actualSubject}.fixture`, 1);
  const kickoffKey = requireTzIso
    ? timezoneAwareIsoEpoch(row.kickoff_time, `${actualSubject}.kickoff_time`)
    : stringValue(row.kickoff_time, `${actualSubject}.kickoff_time`);
  integerValue(row.opponent_team_code, `${actualSubject}.opponent_team_code`, 1);
  stringValue(row.opponent_short_name, `${actualSubject}.opponent_short_name`);
  if (typeof row.was_home !== "boolean") {
    throw new Error(`invalid ${actualSubject}.was_home`);
  }
  integerValue(row.goals_for, `${actualSubject}.goals_for`);
  integerValue(row.goals_against, `${actualSubject}.goals_against`);
  for (const key of ["team_xg", "team_xgc"] as const) {
    const metric = nullableFinite(row[key], `${actualSubject}.${key}`);
    if (metric !== null && metric < 0) {
      throw new Error(`invalid ${actualSubject}.${key}: expected a non-negative number`);
    }
  }
  for (const key of ["team_bps", "defensive_contribution"] as const) {
    if (row[key] !== null) wholeValue(row[key], `${actualSubject}.${key}`);
  }
  return { row: row as unknown as TeamActualsRecord["actuals"][number], gw, fixture, kickoffKey };
}

/** Load normalized finalized club observations; no forecast primitive is accepted here. */
export function loadTeamActuals(): Promise<TeamActualsData> {
  return cachedLoader("team_actuals", async () => {
    const payload = await fetchJson<unknown>("team_actuals.json");
    const candidate = readModelObject(
      payload,
      "team_actuals.json",
      "fpl.dashboard-team-actuals",
    );
    if (!Array.isArray(candidate.teams)) {
      throw new Error("invalid team_actuals.json: teams must be an array");
    }
    let prevSeason: string | null = null;
    let prevTeamCode = 0;
    const teams = candidate.teams.map((value, teamIndex): TeamActualsRecord => {
      const subject = `team_actuals.json.teams[${teamIndex}]`;
      const record = strictObject(value, TEAM_RECORD_KEYS, subject);
      const season = stringValue(record.season, `${subject}.season`);
      const teamCode = integerValue(record.team_code, `${subject}.team_code`, 1);
      if (!Array.isArray(record.actuals) || !record.actuals.length) {
        throw new Error(`invalid ${subject}.actuals: expected a non-empty array`);
      }
      if (compareIdentityOrder(prevSeason, prevTeamCode, season, teamCode) <= 0) {
        throw new Error("invalid team_actuals.json: identities are duplicated or unordered");
      }
      prevSeason = season;
      prevTeamCode = teamCode;
      const fixtures = new Set<number>();
      let previousOrder = "";
      const actuals = record.actuals.map((actual, actualIndex) => {
        const { row, gw, fixture, kickoffKey } = validateTeamActualRow(
          actual,
          TEAM_ACTUAL_KEYS,
          subject,
          actualIndex,
          false,
        );
        if (fixtures.has(fixture)) {
          throw new Error(`invalid ${subject}: duplicate fixture ${fixture}`);
        }
        fixtures.add(fixture);
        const order = `${String(gw).padStart(3, "0")}/${kickoffKey}/${String(fixture).padStart(8, "0")}`;
        if (previousOrder && order < previousOrder) {
          throw new Error(`invalid ${subject}: actuals are not ordered`);
        }
        previousOrder = order;
        return row;
      });
      return { season, team_code: teamCode, actuals };
    });
    return {
      schema: "fpl.dashboard-team-actuals",
      json_schema_version: DASHBOARD_SCHEMA_VERSION,
      teams,
    };
  });
}

const PLAYER_PROVISIONAL_ACTUAL_KEYS = [
  ...PLAYER_ACTUAL_KEYS.filter((key) => key !== "points_under_rules_2026_27"),
  "total_points_as_recorded",
] as const;

const TEAM_PROVISIONAL_ACTUAL_KEYS = [...TEAM_ACTUAL_KEYS] as const;

function provisionalEnvelope(
  payload: unknown,
  filename: string,
  schema: string,
  recordsKey: "players" | "teams",
): {
  capturedAt: string | null;
  records: unknown[];
} {
  const envelope = strictObject(
    payload,
    ["schema", "json_schema_version", "captured_at", recordsKey],
    filename,
  );
  if (envelope.schema !== schema || envelope.json_schema_version !== 1) {
    throw new Error(`unsupported ${filename}: expected ${schema} version 1`);
  }
  const capturedAt =
    envelope.captured_at === null
      ? null
      : timezoneAwareIsoValue(envelope.captured_at, `${filename}.captured_at`);
  const records = envelope[recordsKey];
  if (!Array.isArray(records)) {
    throw new Error(`invalid ${filename}.${recordsKey}: expected an array`);
  }
  if (records.length > 0 && capturedAt === null) {
    throw new Error(`invalid ${filename}: non-empty provisional history requires captured_at`);
  }
  return { capturedAt, records };
}

const PLAYER_PROVISIONAL_METRIC_KEYS = PLAYER_ACTUAL_METRIC_KEYS.filter(
  (key) => key !== "points_under_rules_2026_27",
);

/** Load ended player fixtures from one latest live capture; these rows remain mutable. */
export function loadPlayerProvisionalActuals(): Promise<PlayerProvisionalActualsData> {
  return cachedLoader("player_provisional_actuals", async () => {
    const filename = "player_provisional_actuals.json";
    const payload = await fetchJson<unknown>(filename);
    const envelope = provisionalEnvelope(
      payload,
      filename,
      "fpl.dashboard-player-provisional-actuals",
      "players",
    );
    let prevSeason: string | null = null;
    let prevCode = 0;
    const players = envelope.records.map(
      (value, recordIndex): PlayerProvisionalActualsRecord => {
        const subject = `${filename}.players[${recordIndex}]`;
        const record = strictObject(value, PLAYER_RECORD_KEYS, subject);
        const season = stringValue(record.season, `${subject}.season`);
        const code = integerValue(record.code, `${subject}.code`, 1);
        if (!Array.isArray(record.actuals) || !record.actuals.length) {
          throw new Error(`invalid ${subject}.actuals: expected a non-empty array`);
        }
        if (compareIdentityOrder(prevSeason, prevCode, season, code) <= 0) {
          throw new Error(`invalid ${filename}: identities are duplicated or unordered`);
        }
        prevSeason = season;
        prevCode = code;
        const fixtures = new Set<number>();
        let prevGw = -1;
        let prevKickoffMs = -Infinity;
        let prevFixture = -1;
        const actuals = record.actuals.map((actual, actualIndex) => {
          const actualSubject = `${subject}.actuals[${actualIndex}]`;
          const row = strictObject(actual, PLAYER_PROVISIONAL_ACTUAL_KEYS, actualSubject);
          const gw = integerValue(row.gw, `${actualSubject}.gw`, 1);
          const fixture = integerValue(row.fixture, `${actualSubject}.fixture`, 1);
          const kickoffMs = timezoneAwareIsoEpoch(
            row.kickoff_time,
            `${actualSubject}.kickoff_time`,
          );
          integerValue(row.team_code, `${actualSubject}.team_code`, 1);
          stringValue(row.team_short_name, `${actualSubject}.team_short_name`);
          integerValue(row.opponent_team_code, `${actualSubject}.opponent_team_code`, 1);
          stringValue(row.opponent_short_name, `${actualSubject}.opponent_short_name`);
          if (typeof row.was_home !== "boolean") {
            throw new Error(`invalid ${actualSubject}.was_home`);
          }
          if (row.total_points_as_recorded !== null) {
            wholeValue(row.total_points_as_recorded, `${actualSubject}.total_points_as_recorded`);
          }
          for (let k = 0; k < PLAYER_PROVISIONAL_METRIC_KEYS.length; k += 1) {
            const key = PLAYER_PROVISIONAL_METRIC_KEYS[k];
            const metric = row[key];
            if (metric !== null && (typeof metric !== "number" || !Number.isFinite(metric))) {
              throw new Error(`invalid ${actualSubject}.${key}`);
            }
          }
          if (fixtures.has(fixture)) {
            throw new Error(`invalid ${subject}: duplicate fixture ${fixture}`);
          }
          fixtures.add(fixture);
          if (prevGw !== -1 && compareFixtureOrder(prevGw, prevKickoffMs, prevFixture, gw, kickoffMs, fixture) < 0) {
            throw new Error(`invalid ${subject}: actuals are not ordered`);
          }
          prevGw = gw;
          prevKickoffMs = kickoffMs;
          prevFixture = fixture;
          return row as unknown as PlayerProvisionalActualsRecord["actuals"][number];
        });
        return { season, code, actuals };
      },
    );
    return {
      schema: "fpl.dashboard-player-provisional-actuals",
      json_schema_version: 1,
      captured_at: envelope.capturedAt,
      players,
    };
  });
}

/** Load ended club fixtures from one latest live capture; every fixture must be reciprocal. */
export function loadTeamProvisionalActuals(): Promise<TeamProvisionalActualsData> {
  return cachedLoader("team_provisional_actuals", async () => {
    const filename = "team_provisional_actuals.json";
    const payload = await fetchJson<unknown>(filename);
    const envelope = provisionalEnvelope(
      payload,
      filename,
      "fpl.dashboard-team-provisional-actuals",
      "teams",
    );
    let prevSeason: string | null = null;
    let prevTeamCode = 0;
    const teams = envelope.records.map(
      (value, recordIndex): TeamProvisionalActualsRecord => {
        const subject = `${filename}.teams[${recordIndex}]`;
        const record = strictObject(value, TEAM_RECORD_KEYS, subject);
        const season = stringValue(record.season, `${subject}.season`);
        const teamCode = integerValue(record.team_code, `${subject}.team_code`, 1);
        if (!Array.isArray(record.actuals) || !record.actuals.length) {
          throw new Error(`invalid ${subject}.actuals: expected a non-empty array`);
        }
        if (compareIdentityOrder(prevSeason, prevTeamCode, season, teamCode) <= 0) {
          throw new Error(`invalid ${filename}: identities are duplicated or unordered`);
        }
        prevSeason = season;
        prevTeamCode = teamCode;
        const fixtures = new Set<number>();
        let prevGw = -1;
        let prevKickoffMs = -Infinity;
        let prevFixture = -1;
        const actuals = record.actuals.map((actual, actualIndex) => {
          const { row, gw, fixture, kickoffKey } = validateTeamActualRow(
            actual,
            TEAM_PROVISIONAL_ACTUAL_KEYS,
            subject,
            actualIndex,
            true,
          );
          if (fixtures.has(fixture)) {
            throw new Error(`invalid ${subject}: duplicate fixture ${fixture}`);
          }
          fixtures.add(fixture);
          if (prevGw !== -1 && compareFixtureOrder(prevGw, prevKickoffMs, prevFixture, gw, kickoffKey as number, fixture) < 0) {
            throw new Error(`invalid ${subject}: actuals are not ordered`);
          }
          prevGw = gw;
          prevKickoffMs = kickoffKey as number;
          prevFixture = fixture;
          return row as unknown as TeamProvisionalActualsRecord["actuals"][number];
        });
        return { season, team_code: teamCode, actuals };
      },
    );

    const fixtureSides = new Map<string, Array<TeamProvisionalActualsRecord["actuals"][number] & { team_code: number }>>();
    for (const record of teams) {
      for (const actual of record.actuals) {
        const key = `${record.season}/${actual.fixture}`;
        const sides = fixtureSides.get(key) ?? [];
        sides.push({ ...actual, team_code: record.team_code });
        fixtureSides.set(key, sides);
      }
    }
    for (const [fixture, sides] of fixtureSides) {
      if (sides.length !== 2) {
        throw new Error(`invalid ${filename}: provisional fixture ${fixture} does not have two sides`);
      }
      const [first, second] = sides;
      if (
        first.team_code !== second.opponent_team_code ||
        second.team_code !== first.opponent_team_code ||
        first.was_home === second.was_home ||
        first.gw !== second.gw ||
        first.kickoff_time !== second.kickoff_time ||
        first.goals_for !== second.goals_against ||
        first.goals_against !== second.goals_for
      ) {
        throw new Error(`invalid ${filename}: provisional fixture ${fixture} sides are not reciprocal`);
      }
    }

    return {
      schema: "fpl.dashboard-team-provisional-actuals",
      json_schema_version: 1,
      captured_at: envelope.capturedAt,
      teams,
    };
  });
}

function sameArray<T extends string | number>(value: unknown, expected: readonly T[]): boolean {
  return (
    Array.isArray(value) &&
    value.length === expected.length &&
    value.every((item, index) => item === expected[index])
  );
}

function hasExactKeys(value: object, expected: readonly string[]): boolean {
  let count = 0;
  for (const key in value) {
    if (Object.hasOwn(value, key)) count += 1;
  }
  if (count !== expected.length) return false;
  for (let i = 0; i < expected.length; i += 1) {
    if (!Object.hasOwn(value, expected[i])) return false;
  }
  return true;
}

// Match the publisher's one-unit tolerance on the six-decimal wire format.
// Subtracting 0.000001 in binary floating point can reject an exact one-unit step.
function horizonUnits(value: number): number {
  return Math.round(value * HORIZON_SCALE);
}

function exceedsHorizonBound(value: number, upper: number): boolean {
  return horizonUnits(value) > horizonUnits(upper) + 1;
}

const HORIZON_PLAYER_KEYS = ["run_id", "season", "code", "horizons"] as const;

/** Load only precomputed cumulative summaries. This boundary never accepts a PMF. */
export function loadPlayerHorizons(): Promise<PlayerHorizonsData> {
  return cachedLoader("player_horizons", async () => {
    const payload = await fetchJson<unknown>("player_horizons.json");
    if (!payload || typeof payload !== "object") {
      throw new Error("invalid player_horizons.json: expected a schema-v9 object");
    }
    const candidate = payload as Record<string, unknown>;
    const semantics = candidate.semantics as Record<string, unknown> | undefined;
    const thresholds = semantics?.thresholds as Record<string, unknown> | undefined;
    if (
      !hasExactKeys(payload, [
        "schema",
        "json_schema_version",
        "semantics",
        "horizon_fields",
        "players",
      ]) ||
      candidate.schema !== "fpl.dashboard-player-horizons" ||
      candidate.json_schema_version !== DASHBOARD_SCHEMA_VERSION ||
      !semantics ||
      !hasExactKeys(semantics, [
        "grain",
        "cumulative_from",
        "distribution_combination",
        "availability",
        "thresholds",
        "value_decimal_places",
        "probability_boundary_policy",
      ]) ||
      !thresholds ||
      !hasExactKeys(thresholds, ["p_le", "p_ge"]) ||
      !sameArray(semantics.grain, ["run_id", "season", "code", "gw_to"]) ||
      semantics.cumulative_from !== "dim_forecast_run.gw_from" ||
      semantics.distribution_combination !== "independent-gameweek-convolution-v1" ||
      semantics.availability !== "raw-model-distribution-unadjusted" ||
      semantics.value_decimal_places !== HORIZON_VALUE_DECIMAL_PLACES ||
      semantics.probability_boundary_policy !== "preserve-exact-zero-one-v1" ||
      !sameArray(thresholds.p_le, [2]) ||
      !sameArray(thresholds.p_ge, [2, 4, 6, 10, 15]) ||
      !sameArray(candidate.horizon_fields, PLAYER_HORIZON_FIELDS) ||
      !Array.isArray(candidate.players)
    ) {
      throw new Error(
        `unsupported player_horizons.json schema: expected version ${DASHBOARD_SCHEMA_VERSION} cumulative raw-model ` +
          "probabilities; republish the dashboard read models",
      );
    }

    const identities = new Set<string>();
    const endpointsByRun = new Map<string, string>();
    const rawPlayers = candidate.players;
    const players: PlayerHorizonsRecord[] = new Array(rawPlayers.length);
    for (let playerIndex = 0; playerIndex < rawPlayers.length; playerIndex += 1) {
      const player = rawPlayers[playerIndex] as Record<string, unknown>;
      if (
        !player ||
        typeof player !== "object" ||
        !hasExactKeys(player, HORIZON_PLAYER_KEYS) ||
        typeof player.run_id !== "string" ||
        !player.run_id ||
        typeof player.season !== "string" ||
        !player.season ||
        typeof player.code !== "number" ||
        !Number.isInteger(player.code) ||
        player.code <= 0 ||
        !Array.isArray(player.horizons) ||
        player.horizons.length === 0
      ) {
        throw new Error(`invalid player_horizons.json: player ${playerIndex} has no valid identity/horizons`);
      }
      const identity = `${player.run_id}\0${player.season}\0${player.code}`;
      if (identities.has(identity)) {
        throw new Error(`invalid player_horizons.json: repeated player ${JSON.stringify([player.run_id, player.season, player.code])}`);
      }
      identities.add(identity);
      let previousGw = 0;
      let previousXp = -Infinity;
      let previousLe2 = Infinity;
      let prevGe2 = -Infinity;
      let prevGe4 = -Infinity;
      let prevGe6 = -Infinity;
      let prevGe10 = -Infinity;
      let prevGe15 = -Infinity;
      const rawHorizons = player.horizons;
      const horizons: PlayerHorizon[] = new Array(rawHorizons.length);
      let endpoints = "";
      for (let hIdx = 0; hIdx < rawHorizons.length; hIdx += 1) {
        const wireHorizon = rawHorizons[hIdx];
        if (!Array.isArray(wireHorizon) || wireHorizon.length !== PLAYER_HORIZON_FIELDS.length) {
          throw new Error(
            `invalid player_horizons.json: ${String(player.run_id)}/${String(player.code)} horizon must be an eight-number six-decimal tuple`,
          );
        }
        for (let f = 0; f < 8; f += 1) {
          const val = wireHorizon[f];
          if (typeof val !== "number" || !Number.isFinite(val) || !hasAtMostDecimalPlaces(val, HORIZON_VALUE_DECIMAL_PLACES)) {
            throw new Error(
              `invalid player_horizons.json: ${String(player.run_id)}/${String(player.code)} horizon must be an eight-number six-decimal tuple`,
            );
          }
        }
        const [gw_to, xp, p_le_2, p_ge_2, p_ge_4, p_ge_6, p_ge_10, p_ge_15] = wireHorizon as number[];
        if (
          !Number.isInteger(gw_to) ||
          gw_to <= previousGw ||
          (previousGw > 0 && gw_to !== previousGw + 1) ||
          xp < 0 ||
          exceedsHorizonBound(previousXp, xp) ||
          exceedsHorizonBound(p_le_2, previousLe2)
        ) {
          throw new Error(
            `invalid player_horizons.json: ${player.run_id}/${player.code} horizons are not ordered cumulative values`,
          );
        }
        if (
          p_le_2 < 0 || p_le_2 > 1 ||
          p_ge_2 < 0 || p_ge_2 > 1 || exceedsHorizonBound(prevGe2, p_ge_2) ||
          p_ge_4 < 0 || p_ge_4 > 1 || exceedsHorizonBound(prevGe4, p_ge_4) ||
          p_ge_6 < 0 || p_ge_6 > 1 || exceedsHorizonBound(prevGe6, p_ge_6) ||
          p_ge_10 < 0 || p_ge_10 > 1 || exceedsHorizonBound(prevGe10, p_ge_10) ||
          p_ge_15 < 0 || p_ge_15 > 1 || exceedsHorizonBound(prevGe15, p_ge_15)
        ) {
          const badField =
            p_le_2 < 0 || p_le_2 > 1
              ? "p_le_2"
              : p_ge_2 < 0 || p_ge_2 > 1 || exceedsHorizonBound(prevGe2, p_ge_2)
                ? "p_ge_2"
                : p_ge_4 < 0 || p_ge_4 > 1 || exceedsHorizonBound(prevGe4, p_ge_4)
                  ? "p_ge_4"
                  : p_ge_6 < 0 || p_ge_6 > 1 || exceedsHorizonBound(prevGe6, p_ge_6)
                    ? "p_ge_6"
                    : p_ge_10 < 0 || p_ge_10 > 1 || exceedsHorizonBound(prevGe10, p_ge_10)
                      ? "p_ge_10"
                      : "p_ge_15";
          throw new Error(
            `invalid player_horizons.json: ${player.run_id}/${player.code} ${badField} is not a cumulative probability`,
          );
        }
        if (
          exceedsHorizonBound(p_ge_4, p_ge_2) ||
          exceedsHorizonBound(p_ge_6, p_ge_4) ||
          exceedsHorizonBound(p_ge_10, p_ge_6) ||
          exceedsHorizonBound(p_ge_15, p_ge_10)
        ) {
          throw new Error(
            `invalid player_horizons.json: ${player.run_id}/${player.code} threshold tails are not ordered`,
          );
        }
        if (horizonUnits(p_le_2) + horizonUnits(p_ge_2) < HORIZON_SCALE - 1) {
          throw new Error(
            `invalid player_horizons.json: ${player.run_id}/${player.code} violates inclusive score-2 overlap`,
          );
        }
        previousGw = gw_to;
        previousXp = xp;
        previousLe2 = p_le_2;
        prevGe2 = p_ge_2;
        prevGe4 = p_ge_4;
        prevGe6 = p_ge_6;
        prevGe10 = p_ge_10;
        prevGe15 = p_ge_15;
        endpoints = hIdx === 0 ? String(gw_to) : `${endpoints},${gw_to}`;
        horizons[hIdx] = { gw_to, xp, p_le_2, p_ge_2, p_ge_4, p_ge_6, p_ge_10, p_ge_15 };
      }
      const runKey = `${player.run_id}\0${player.season}`;
      const expectedEndpoints = endpointsByRun.get(runKey);
      if (expectedEndpoints != null && endpoints !== expectedEndpoints) {
        throw new Error(
          `invalid player_horizons.json: ${JSON.stringify([player.run_id, player.season])} players do not share exact endpoints`,
        );
      }
      endpointsByRun.set(runKey, endpoints);
      players[playerIndex] = {
        run_id: player.run_id as string,
        season: player.season as string,
        code: player.code as number,
        horizons,
      };
    }
    return {
      schema: "fpl.dashboard-player-horizons",
      json_schema_version: DASHBOARD_SCHEMA_VERSION,
      semantics: semantics as unknown as PlayerHorizonsData["semantics"],
      horizon_fields: PLAYER_HORIZON_FIELDS,
      players,
    };
  });
}

function hasAtMostDecimalPlaces(value: number, decimalPlaces: number): boolean {
  return Number(value.toFixed(decimalPlaces)) === value;
}

export function loadNextGw(): Promise<{ plans: NextGwPlan[] }> {
  return cachedLoader("next_gw", async () => {
    const payload = await fetchJson<unknown>("next_gw.json");
    const candidate = readModelObject(payload, "next_gw.json", "fpl.dashboard-next-gw");
    if (!Array.isArray(candidate.plans)) {
      throw new Error("invalid next_gw.json schema v4: plans must be an array");
    }
    for (const [index, rawPlan] of candidate.plans.entries()) {
      if (!rawPlan || typeof rawPlan !== "object") {
        throw new Error(`invalid next_gw.json schema v4: plan ${index} must be an object`);
      }
      const plan = rawPlan as {
        optimizer_run_id?: unknown;
        plan_kind?: unknown;
        display_label?: unknown;
        policy?: unknown;
      };
      const runId =
        typeof plan.optimizer_run_id === "string" && plan.optimizer_run_id
          ? plan.optimizer_run_id
          : `index ${index}`;
      if (typeof plan.plan_kind !== "string" || !PLAN_KINDS.has(plan.plan_kind as PlanKind)) {
        throw new Error(
          `invalid next_gw.json schema v4: plan ${runId} has no valid plan_kind; ` +
            "ownership is never inferred from model architecture",
        );
      }
      if (typeof plan.display_label !== "string" || !plan.display_label.trim()) {
        throw new Error(
          `invalid next_gw.json schema v4: plan ${runId} has no display_label`,
        );
      }
      if (!plan.policy || typeof plan.policy !== "object") {
        throw new Error(`invalid next_gw.json schema v4: plan ${runId} has no policy`);
      }
    }
    return { plans: candidate.plans as NextGwPlan[] };
  });
}

export function loadSummary(): Promise<SummaryData> {
  return cachedLoader("summary", async () => {
    const payload = await fetchJson<unknown>("summary.json");
    return readModelObject(
      payload,
      "summary.json",
      "fpl.dashboard-summary",
    ) as unknown as SummaryData;
  });
}

type JsonObject = Record<string, unknown>;

const SCORE_KEYS = [
  "rows",
  "distribution_rows",
  "forecast_total",
  "actual_total",
  "forecast_mean",
  "actual_mean",
  "bias",
  "mae",
  "rmse",
  "crps",
] as const;
const CLEAN_SHEET_SCORE_KEYS = ["rows", "predicted_mean", "observed_rate", "brier"] as const;
const PROVENANCE_KEYS = [
  "run_id",
  "as_of",
  "created_at",
  "season",
  "gw_from",
  "gw_to",
  "status",
  "component_modes",
] as const;

function strictObject(value: unknown, keys: readonly string[], subject: string): JsonObject {
  if (!value || typeof value !== "object" || Array.isArray(value) || !hasExactKeys(value, keys)) {
    throw new Error(`invalid ${subject}: expected exact keys ${keys.join(", ")}`);
  }
  return value as JsonObject;
}

function objectValue(value: unknown, subject: string): JsonObject {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(`invalid ${subject}: expected an object`);
  }
  return value as JsonObject;
}

function stringValue(value: unknown, subject: string): string {
  if (typeof value !== "string" || !value.trim()) {
    throw new Error(`invalid ${subject}: expected a non-empty string`);
  }
  return value;
}

const TIMEZONE_AWARE_ISO_PATTERN =
  /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;
const DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31] as const;

function timezoneAwareIsoEpoch(value: unknown, subject: string): number {
  const text = stringValue(value, subject);
  const match = TIMEZONE_AWARE_ISO_PATTERN.exec(text);
  const parsed = Date.parse(text);
  if (!match || !Number.isFinite(parsed)) {
    throw new Error(
      `invalid ${subject}: expected a timezone-aware ISO datetime ending in Z or an offset`,
    );
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = Number(match[6]);
  const maxDay = month === 2 && year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
    ? 29
    : DAYS_IN_MONTH[month - 1];
  if (
    month < 1 ||
    month > 12 ||
    day < 1 ||
    day > maxDay ||
    hour > 23 ||
    minute > 59 ||
    second > 59
  ) {
    throw new Error(`invalid ${subject}: expected a valid ISO calendar datetime`);
  }
  return parsed;
}

function timezoneAwareIsoValue(value: unknown, subject: string): string {
  timezoneAwareIsoEpoch(value, subject);
  return value as string;
}

function nullableString(value: unknown, subject: string): string | null {
  if (value === null) return null;
  return stringValue(value, subject);
}

function integerValue(value: unknown, subject: string, minimum = 0): number {
  if (!Number.isInteger(value) || (value as number) < minimum) {
    throw new Error(`invalid ${subject}: expected an integer >= ${minimum}`);
  }
  return value as number;
}

function wholeValue(value: unknown, subject: string): number {
  if (!Number.isInteger(value)) {
    throw new Error(`invalid ${subject}: expected an integer`);
  }
  return value as number;
}

function finiteValue(value: unknown, subject: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`invalid ${subject}: expected a finite number`);
  }
  return value;
}

function nullableFinite(value: unknown, subject: string): number | null {
  return value === null ? null : finiteValue(value, subject);
}

function probabilityValue(value: unknown, subject: string): number {
  const result = finiteValue(value, subject);
  if (result < 0 || result > 1) {
    throw new Error(`invalid ${subject}: probability must fall in [0, 1]`);
  }
  return result;
}

function nullableProbability(value: unknown, subject: string): number | null {
  return value === null ? null : probabilityValue(value, subject);
}

function validateComponentModes(value: unknown, subject: string): void {
  if (value === null) return;
  const modes = objectValue(value, subject);
  if (!Object.values(modes).every((mode) => mode === null || typeof mode === "string")) {
    throw new Error(`invalid ${subject}: component modes must be strings or null`);
  }
}

function validateProvenance(record: JsonObject, subject: string): void {
  stringValue(record.run_id, `${subject}.run_id`);
  nullableString(record.as_of, `${subject}.as_of`);
  nullableString(record.created_at, `${subject}.created_at`);
  stringValue(record.season, `${subject}.season`);
  const gwFrom = integerValue(record.gw_from, `${subject}.gw_from`, 1);
  const gwTo = integerValue(record.gw_to, `${subject}.gw_to`, 1);
  if (gwTo < gwFrom) throw new Error(`invalid ${subject}: gw_to precedes gw_from`);
  nullableString(record.status, `${subject}.status`);
  validateComponentModes(record.component_modes, `${subject}.component_modes`);
}

function validateScoreFields(record: JsonObject, subject: string): ForecastAccuracyScoreBlock {
  const rows = integerValue(record.rows, `${subject}.rows`);
  const distributionRows = integerValue(
    record.distribution_rows,
    `${subject}.distribution_rows`,
  );
  if (distributionRows > rows) {
    throw new Error(`invalid ${subject}: distribution_rows exceeds rows`);
  }
  for (const key of [
    "forecast_total",
    "actual_total",
    "forecast_mean",
    "actual_mean",
    "bias",
    "mae",
    "rmse",
    "crps",
  ] as const) {
    nullableFinite(record[key], `${subject}.${key}`);
  }
  for (const key of ["mae", "rmse", "crps"] as const) {
    const value = record[key];
    if (typeof value === "number" && value < 0) {
      throw new Error(`invalid ${subject}.${key}: score must be non-negative`);
    }
  }
  return record as unknown as ForecastAccuracyScoreBlock;
}

function validateScoreBlock(value: unknown, subject: string): ForecastAccuracyScoreBlock {
  return validateScoreFields(strictObject(value, SCORE_KEYS, subject), subject);
}

function validateCleanSheetFields(record: JsonObject, subject: string): CleanSheetScoreBlock {
  integerValue(record.rows, `${subject}.rows`);
  if (record.predicted_mean !== null) probabilityValue(record.predicted_mean, `${subject}.predicted_mean`);
  if (record.observed_rate !== null) probabilityValue(record.observed_rate, `${subject}.observed_rate`);
  const brier = nullableFinite(record.brier, `${subject}.brier`);
  if (brier != null && brier < 0) throw new Error(`invalid ${subject}.brier: score must be non-negative`);
  return record as unknown as CleanSheetScoreBlock;
}

function validateCleanSheetBlock(value: unknown, subject: string): CleanSheetScoreBlock {
  return validateCleanSheetFields(strictObject(value, CLEAN_SHEET_SCORE_KEYS, subject), subject);
}

function validatePlayerCoverage(value: unknown, subject: string): PlayerForecastCoverage {
  const keys = [
    "forecast_rows",
    "pending_rows",
    "final_eligible_rows",
    "missing_outcome_rows",
    "legacy_unavailable_rows",
    "scored_rows",
    "distribution_scored_rows",
  ] as const;
  const coverage = strictObject(value, keys, subject);
  for (const key of keys) integerValue(coverage[key], `${subject}.${key}`);
  const forecastRows = coverage.forecast_rows as number;
  const pendingRows = coverage.pending_rows as number;
  const finalEligibleRows = coverage.final_eligible_rows as number;
  const missingOutcomeRows = coverage.missing_outcome_rows as number;
  const legacyUnavailableRows = coverage.legacy_unavailable_rows as number;
  const scoredRows = coverage.scored_rows as number;
  const distributionScoredRows = coverage.distribution_scored_rows as number;
  if (
    scoredRows > finalEligibleRows ||
    finalEligibleRows > forecastRows ||
    distributionScoredRows > scoredRows ||
    pendingRows + finalEligibleRows !== forecastRows ||
    scoredRows + missingOutcomeRows + legacyUnavailableRows !== finalEligibleRows
  ) {
    throw new Error(`invalid ${subject}: scored/final/distribution coverage is inconsistent`);
  }
  return coverage as unknown as PlayerForecastCoverage;
}

function validatePlayerCalibration(value: unknown, subject: string): PlayerForecastCalibration {
  const row = strictObject(
    value,
    ["event", "threshold", "bucket", "rows", "predicted_mean", "observed_rate"],
    subject,
  );
  const event = row.event;
  const threshold = row.threshold;
  if (
    (event !== "points_le" && event !== "points_ge") ||
    !Number.isInteger(threshold) ||
    (event === "points_le" ? threshold !== 2 : ![2, 6, 10].includes(threshold as number))
  ) {
    throw new Error(`invalid ${subject}: unsupported inclusive calibration event/threshold`);
  }
  stringValue(row.bucket, `${subject}.bucket`);
  integerValue(row.rows, `${subject}.rows`);
  probabilityValue(row.predicted_mean, `${subject}.predicted_mean`);
  probabilityValue(row.observed_rate, `${subject}.observed_rate`);
  return row as unknown as PlayerForecastCalibration;
}

function validatePlayerObservation(value: unknown, subject: string): PlayerForecastObservation {
  const row = strictObject(
    value,
    [
      "gw",
      "code",
      "web_name",
      "position",
      "team_id",
      "team_code",
      "team_name",
      "team_short_name",
      "forecast_xp",
      "actual_points",
      "residual",
      "absolute_error",
      "crps",
      "p_le_2",
      "p_ge_2",
      "p_ge_6",
      "p_ge_10",
    ],
    subject,
  );
  integerValue(row.gw, `${subject}.gw`, 1);
  integerValue(row.code, `${subject}.code`, 1);
  stringValue(row.web_name, `${subject}.web_name`);
  stringValue(row.position, `${subject}.position`);
  integerValue(row.team_id, `${subject}.team_id`, 1);
  if (row.team_code !== null) integerValue(row.team_code, `${subject}.team_code`, 1);
  stringValue(row.team_name, `${subject}.team_name`);
  stringValue(row.team_short_name, `${subject}.team_short_name`);
  const forecast = finiteValue(row.forecast_xp, `${subject}.forecast_xp`);
  const actual = wholeValue(row.actual_points, `${subject}.actual_points`);
  const residual = finiteValue(row.residual, `${subject}.residual`);
  const absoluteError = finiteValue(row.absolute_error, `${subject}.absolute_error`);
  if (
    Math.abs(residual - (actual - forecast)) > 1e-6 ||
    Math.abs(absoluteError - Math.abs(residual)) > 1e-6
  ) {
    throw new Error(`invalid ${subject}: residual fields do not reconcile`);
  }
  const crps = nullableFinite(row.crps, `${subject}.crps`);
  if (crps != null && crps < 0) throw new Error(`invalid ${subject}.crps: score must be non-negative`);
  for (const key of ["p_le_2", "p_ge_2", "p_ge_6", "p_ge_10"] as const) {
    nullableProbability(row[key], `${subject}.${key}`);
  }
  return row as unknown as PlayerForecastObservation;
}

function validatePlayerSplit(
  value: unknown,
  identityKeys: readonly string[],
  subject: string,
): JsonObject {
  const row = strictObject(value, [...identityKeys, ...SCORE_KEYS], subject);
  validateScoreFields(row, subject);
  return row;
}

function validatePlayerRun(value: unknown, index: number): PlayerForecastAccuracyRun {
  const subject = `player_forecast_vs_actual.json run ${index}`;
  const keys = [
    ...PROVENANCE_KEYS,
    "coverage",
    "overall",
    "by_position",
    "by_gw",
    "by_team",
    "calibration",
    "observations",
  ];
  const run = strictObject(value, keys, subject);
  validateProvenance(run, subject);
  const coverage = validatePlayerCoverage(run.coverage, `${subject}.coverage`);
  const overall = validateScoreBlock(run.overall, `${subject}.overall`);
  if (overall.rows !== coverage.scored_rows || overall.distribution_rows !== coverage.distribution_scored_rows) {
    throw new Error(`invalid ${subject}: overall score rows do not reconcile with coverage`);
  }
  if (!Array.isArray(run.by_position) || !Array.isArray(run.by_gw) || !Array.isArray(run.by_team)) {
    throw new Error(`invalid ${subject}: score splits must be arrays`);
  }
  for (const [splitIndex, value] of run.by_position.entries()) {
    const row = validatePlayerSplit(value, ["position"], `${subject}.by_position[${splitIndex}]`);
    stringValue(row.position, `${subject}.by_position[${splitIndex}].position`);
  }
  for (const [splitIndex, value] of run.by_gw.entries()) {
    const row = validatePlayerSplit(value, ["gw"], `${subject}.by_gw[${splitIndex}]`);
    integerValue(row.gw, `${subject}.by_gw[${splitIndex}].gw`, 1);
  }
  for (const [splitIndex, value] of run.by_team.entries()) {
    const row = validatePlayerSplit(
      value,
      ["team_id", "team_code", "team_name", "team_short_name"],
      `${subject}.by_team[${splitIndex}]`,
    );
    integerValue(row.team_id, `${subject}.by_team[${splitIndex}].team_id`, 1);
    if (row.team_code !== null) integerValue(row.team_code, `${subject}.by_team[${splitIndex}].team_code`, 1);
    stringValue(row.team_name, `${subject}.by_team[${splitIndex}].team_name`);
    stringValue(row.team_short_name, `${subject}.by_team[${splitIndex}].team_short_name`);
  }
  if (!Array.isArray(run.calibration)) throw new Error(`invalid ${subject}.calibration: expected an array`);
  run.calibration.forEach((row, rowIndex) =>
    validatePlayerCalibration(row, `${subject}.calibration[${rowIndex}]`),
  );
  if (!Array.isArray(run.observations)) throw new Error(`invalid ${subject}.observations: expected an array`);
  const identities = new Set<string>();
  run.observations.forEach((row, rowIndex) => {
    const observation = validatePlayerObservation(row, `${subject}.observations[${rowIndex}]`);
    const identity = `${observation.gw}/${observation.code}`;
    if (identities.has(identity)) throw new Error(`invalid ${subject}: duplicate observation ${identity}`);
    identities.add(identity);
  });
  if (run.observations.length !== coverage.scored_rows) {
    throw new Error(`invalid ${subject}: observation count does not reconcile with coverage`);
  }
  return run as unknown as PlayerForecastAccuracyRun;
}

function validateTeamCoverage(value: unknown, subject: string): TeamForecastCoverage {
  const keys = [
    "forecast_rows",
    "pending_rows",
    "missing_outcome_rows",
    "invalid_fixture_rows",
    "scored_rows",
    "attack_distribution_scored_rows",
    "defence_distribution_scored_rows",
    "clean_sheet_scored_rows",
  ] as const;
  const coverage = strictObject(value, keys, subject);
  for (const key of keys) integerValue(coverage[key], `${subject}.${key}`);
  if (
    (coverage.scored_rows as number) > (coverage.forecast_rows as number) ||
    (coverage.attack_distribution_scored_rows as number) > (coverage.scored_rows as number) ||
    (coverage.defence_distribution_scored_rows as number) > (coverage.scored_rows as number) ||
    (coverage.clean_sheet_scored_rows as number) > (coverage.scored_rows as number)
  ) {
    throw new Error(`invalid ${subject}: scored/distribution coverage is inconsistent`);
  }
  return coverage as unknown as TeamForecastCoverage;
}

function validateTeamScoreSet(value: unknown, subject: string): TeamAccuracyScoreSet {
  const set = strictObject(value, ["attack", "defence", "clean_sheet"], subject);
  validateScoreBlock(set.attack, `${subject}.attack`);
  validateScoreBlock(set.defence, `${subject}.defence`);
  validateCleanSheetBlock(set.clean_sheet, `${subject}.clean_sheet`);
  return set as unknown as TeamAccuracyScoreSet;
}

function validateTeamSplit(
  value: unknown,
  identityKeys: readonly string[],
  subject: string,
): JsonObject {
  const row = strictObject(value, [...identityKeys, "attack", "defence", "clean_sheet"], subject);
  validateScoreBlock(row.attack, `${subject}.attack`);
  validateScoreBlock(row.defence, `${subject}.defence`);
  validateCleanSheetBlock(row.clean_sheet, `${subject}.clean_sheet`);
  return row;
}

function validateTeamCalibration(value: unknown, subject: string): TeamForecastCalibration {
  const row = strictObject(
    value,
    ["event", "threshold", "bucket", "rows", "predicted_mean", "observed_rate"],
    subject,
  );
  if (
    (row.event === "goals_ge" && ![1, 2, 3].includes(row.threshold as number)) ||
    (row.event === "clean_sheet" && row.threshold !== null) ||
    (row.event !== "goals_ge" && row.event !== "clean_sheet")
  ) {
    throw new Error(`invalid ${subject}: unsupported calibration event/threshold`);
  }
  stringValue(row.bucket, `${subject}.bucket`);
  integerValue(row.rows, `${subject}.rows`);
  probabilityValue(row.predicted_mean, `${subject}.predicted_mean`);
  probabilityValue(row.observed_rate, `${subject}.observed_rate`);
  return row as unknown as TeamForecastCalibration;
}

function validateTeamObservation(value: unknown, subject: string): TeamForecastObservation {
  const row = strictObject(
    value,
    [
      "fixture",
      "gw",
      "kickoff_time",
      "team_id",
      "team_code",
      "team_name",
      "team_short_name",
      "opponent_team_id",
      "opponent_team_code",
      "opponent_team_name",
      "opponent_team_short_name",
      "was_home",
      "lambda_for",
      "actual_goals_for",
      "attack_residual",
      "lambda_against",
      "actual_goals_against",
      "defence_residual",
      "probability_clean_sheet",
      "actual_clean_sheet",
      "attack_crps",
      "defence_crps",
      "clean_sheet_brier",
      "stage_a_league_average_team",
    ],
    subject,
  );
  for (const key of ["fixture", "gw", "team_id", "opponent_team_id"] as const) {
    integerValue(row[key], `${subject}.${key}`, 1);
  }
  for (const key of ["team_code", "opponent_team_code"] as const) {
    if (row[key] !== null) integerValue(row[key], `${subject}.${key}`, 1);
  }
  for (const key of [
    "team_name",
    "team_short_name",
    "opponent_team_name",
    "opponent_team_short_name",
  ] as const) {
    stringValue(row[key], `${subject}.${key}`);
  }
  nullableString(row.kickoff_time, `${subject}.kickoff_time`);
  if (typeof row.was_home !== "boolean") throw new Error(`invalid ${subject}.was_home: expected boolean`);
  const lambdaFor = finiteValue(row.lambda_for, `${subject}.lambda_for`);
  const goalsFor = integerValue(row.actual_goals_for, `${subject}.actual_goals_for`);
  const attackResidual = finiteValue(row.attack_residual, `${subject}.attack_residual`);
  const lambdaAgainst = finiteValue(row.lambda_against, `${subject}.lambda_against`);
  const goalsAgainst = integerValue(row.actual_goals_against, `${subject}.actual_goals_against`);
  const defenceResidual = finiteValue(row.defence_residual, `${subject}.defence_residual`);
  if (
    lambdaFor < 0 ||
    lambdaAgainst < 0 ||
    goalsFor < 0 ||
    goalsAgainst < 0 ||
    Math.abs(attackResidual - (goalsFor - lambdaFor)) > 1e-6 ||
    Math.abs(defenceResidual - (goalsAgainst - lambdaAgainst)) > 1e-6
  ) {
    throw new Error(`invalid ${subject}: goal/residual fields do not reconcile`);
  }
  probabilityValue(row.probability_clean_sheet, `${subject}.probability_clean_sheet`);
  if (typeof row.actual_clean_sheet !== "boolean") {
    throw new Error(`invalid ${subject}.actual_clean_sheet: expected boolean`);
  }
  if (row.actual_clean_sheet !== (goalsAgainst === 0)) {
    throw new Error(`invalid ${subject}: clean-sheet outcome disagrees with goals against`);
  }
  for (const key of ["attack_crps", "defence_crps"] as const) {
    const score = nullableFinite(row[key], `${subject}.${key}`);
    if (score != null && score < 0) throw new Error(`invalid ${subject}.${key}: score must be non-negative`);
  }
  const brier = finiteValue(row.clean_sheet_brier, `${subject}.clean_sheet_brier`);
  if (brier < 0) throw new Error(`invalid ${subject}.clean_sheet_brier: score must be non-negative`);
  if (typeof row.stage_a_league_average_team !== "boolean") {
    throw new Error(`invalid ${subject}.stage_a_league_average_team: expected boolean`);
  }
  return row as unknown as TeamForecastObservation;
}

function validateTeamRun(value: unknown, index: number): TeamForecastAccuracyRun {
  const subject = `team_forecast_vs_actual.json run ${index}`;
  const run = strictObject(
    value,
    [
      ...PROVENANCE_KEYS,
      "coverage",
      "attack",
      "defence",
      "clean_sheet",
      "by_gw",
      "by_team",
      "by_venue",
      "by_fallback",
      "calibration",
      "observations",
    ],
    subject,
  );
  validateProvenance(run, subject);
  const coverage = validateTeamCoverage(run.coverage, `${subject}.coverage`);
  const scores = validateTeamScoreSet(
    { attack: run.attack, defence: run.defence, clean_sheet: run.clean_sheet },
    `${subject}.scores`,
  );
  if (
    scores.attack.rows !== coverage.scored_rows ||
    scores.defence.rows !== coverage.scored_rows ||
    scores.attack.distribution_rows !== coverage.attack_distribution_scored_rows ||
    scores.defence.distribution_rows !== coverage.defence_distribution_scored_rows ||
    scores.clean_sheet.rows !== coverage.clean_sheet_scored_rows
  ) {
    throw new Error(`invalid ${subject}: score rows do not reconcile with coverage`);
  }
  for (const key of ["by_gw", "by_team", "by_venue", "by_fallback", "calibration", "observations"] as const) {
    if (!Array.isArray(run[key])) throw new Error(`invalid ${subject}.${key}: expected an array`);
  }
  const byGw = run.by_gw as unknown[];
  const byTeam = run.by_team as unknown[];
  const byVenue = run.by_venue as unknown[];
  const byFallback = run.by_fallback as unknown[];
  const calibration = run.calibration as unknown[];
  const observations = run.observations as unknown[];
  byGw.forEach((value, splitIndex) => {
    const row = validateTeamSplit(value, ["gw"], `${subject}.by_gw[${splitIndex}]`);
    integerValue(row.gw, `${subject}.by_gw[${splitIndex}].gw`, 1);
  });
  byTeam.forEach((value, splitIndex) => {
    const row = validateTeamSplit(
      value,
      ["team_id", "team_code", "team_name", "team_short_name"],
      `${subject}.by_team[${splitIndex}]`,
    );
    integerValue(row.team_id, `${subject}.by_team[${splitIndex}].team_id`, 1);
    if (row.team_code !== null) integerValue(row.team_code, `${subject}.by_team[${splitIndex}].team_code`, 1);
    stringValue(row.team_name, `${subject}.by_team[${splitIndex}].team_name`);
    stringValue(row.team_short_name, `${subject}.by_team[${splitIndex}].team_short_name`);
  });
  byVenue.forEach((value, splitIndex) => {
    const row = validateTeamSplit(value, ["venue"], `${subject}.by_venue[${splitIndex}]`);
    if (row.venue !== "home" && row.venue !== "away") {
      throw new Error(`invalid ${subject}.by_venue[${splitIndex}].venue`);
    }
  });
  byFallback.forEach((value, splitIndex) => {
    const row = validateTeamSplit(
      value,
      ["stage_a_league_average_team"],
      `${subject}.by_fallback[${splitIndex}]`,
    );
    if (typeof row.stage_a_league_average_team !== "boolean") {
      throw new Error(`invalid ${subject}.by_fallback[${splitIndex}].stage_a_league_average_team`);
    }
  });
  calibration.forEach((row, rowIndex) =>
    validateTeamCalibration(row, `${subject}.calibration[${rowIndex}]`),
  );
  const identities = new Set<string>();
  const byFixture = new Map<number, TeamForecastObservation[]>();
  observations.forEach((row, rowIndex) => {
    const observation = validateTeamObservation(row, `${subject}.observations[${rowIndex}]`);
    const identity = `${observation.fixture}/${observation.team_id}`;
    if (identities.has(identity)) throw new Error(`invalid ${subject}: duplicate observation ${identity}`);
    identities.add(identity);
    const sides = byFixture.get(observation.fixture) ?? [];
    sides.push(observation);
    byFixture.set(observation.fixture, sides);
  });
  for (const [fixture, sides] of byFixture) {
    if (sides.length !== 2) {
      throw new Error(`invalid ${subject}: finalized fixture ${fixture} does not have two sides`);
    }
    const [first, second] = sides;
    if (
      first.opponent_team_id !== second.team_id ||
      second.opponent_team_id !== first.team_id ||
      first.was_home === second.was_home ||
      first.gw !== second.gw ||
      first.kickoff_time !== second.kickoff_time ||
      first.actual_goals_for !== second.actual_goals_against ||
      first.actual_goals_against !== second.actual_goals_for ||
      Math.abs(first.lambda_for - second.lambda_against) > 1e-6 ||
      Math.abs(first.lambda_against - second.lambda_for) > 1e-6
    ) {
      throw new Error(`invalid ${subject}: finalized fixture ${fixture} sides are not reciprocal`);
    }
  }
  if (observations.length !== coverage.scored_rows) {
    throw new Error(`invalid ${subject}: observation count does not reconcile with coverage`);
  }
  return run as unknown as TeamForecastAccuracyRun;
}

function forecastAccuracyEnvelope(
  payload: unknown,
  manifest: DashboardManifest | null,
  filename: string,
  schema: string,
): JsonObject {
  const keys = ["schema", "json_schema_version", "semantics", "has_outcomes", "runs"];
  if (payload && typeof payload === "object" && Object.hasOwn(payload, "deadline_monitor")) {
    keys.push("deadline_monitor");
  }
  const { deadline_monitor, ...envelope } = strictObject(payload, keys, filename);
  if (envelope.schema !== schema || envelope.json_schema_version !== FORECAST_ACCURACY_SCHEMA_VERSION) {
    throw new Error(`unsupported ${filename} schema: expected ${schema} version ${FORECAST_ACCURACY_SCHEMA_VERSION}; republish the dashboard read models`);
  }
  objectValue(envelope.semantics, `${filename}.semantics`);
  if (typeof envelope.has_outcomes !== "boolean" || !Array.isArray(envelope.runs)) {
    throw new Error(`invalid ${filename}: has_outcomes must be boolean and runs must be an array`);
  }
  if (validDeadlineReport(deadline_monitor, envelope.runs, manifest)) envelope.deadline_monitor = deadline_monitor;
  return envelope;
}

export function loadPlayerForecastVsActual(): Promise<PlayerForecastVsActualData> {
  return cachedLoader("player_forecast_vs_actual", async () => {
    const filename = "player_forecast_vs_actual.json";
    const [payload, manifest] = await Promise.all([
      fetchJson<unknown>(filename),
      loadDashboardManifest(),
    ]);
    const envelope = forecastAccuracyEnvelope(
      payload,
      manifest,
      filename,
      "fpl.dashboard-player-forecast-vs-actual",
    );
    const runs = (envelope.runs as unknown[]).map(validatePlayerRun);
    if (envelope.has_outcomes !== runs.some((run) => run.coverage.scored_rows > 0)) {
      throw new Error(`invalid ${filename}: has_outcomes does not reconcile with scored coverage`);
    }
    return { ...envelope, runs, manifest } as unknown as PlayerForecastVsActualData;
  });
}

export function loadTeamForecastVsActual(): Promise<TeamForecastVsActualData> {
  return cachedLoader("team_forecast_vs_actual", async () => {
    const filename = "team_forecast_vs_actual.json";
    const [payload, manifest] = await Promise.all([
      fetchJson<unknown>(filename),
      loadDashboardManifest(),
    ]);
    const envelope = forecastAccuracyEnvelope(
      payload,
      manifest,
      filename,
      "fpl.dashboard-team-forecast-vs-actual",
    );
    const runs = (envelope.runs as unknown[]).map(validateTeamRun);
    if (envelope.has_outcomes !== runs.some((run) => run.coverage.scored_rows > 0)) {
      throw new Error(`invalid ${filename}: has_outcomes does not reconcile with scored coverage`);
    }
    return { ...envelope, runs, manifest } as unknown as TeamForecastVsActualData;
  });
}

export function loadOptimizerAudit(): Promise<OptimizerAuditData> {
  return cachedLoader("optimizer_audit", async () => {
    const payload = await fetchJson<unknown>("optimizer_audit.json");
    return readModelObject(
      payload,
      "optimizer_audit.json",
      "fpl.dashboard-optimizer-audit",
    ) as unknown as OptimizerAuditData;
  });
}
