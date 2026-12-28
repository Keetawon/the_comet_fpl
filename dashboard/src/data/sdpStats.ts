// Independently versioned observed sidecar. No forecast/optimizer read models enter these pages.
import { resolveDataUrl } from "./publicData";

export type SdpScope = "team" | "player";
export type SdpSource = "sdp" | "fpl";
export type SourceAvailability = "AVAILABLE" | "PARTIAL" | "UNAVAILABLE";
export type DashboardTeamStatus = "PROVIDER_VALID" | "OWNER_CONFIRMED_VALID" | "CORROBORATED_VALID" | "INCOMPLETE";

export interface SdpMetric {
  key: string;
  label: string;
  group: string;
  source: SdpSource;
  scope: SdpScope | "both";
  unit: string;
  aggregation: "sum" | "mean";
  per90_denominator: "minutes_sdp" | "minutes_fpl" | null;
  verified_semantics: boolean;
  description?: string;
  provider_field?: string | null;
  omitted_zero_display?: boolean;
}

export const OMITTED_ZERO_POLICY_RECORDED_AT = "2026-09-09T02:47:16.006705+00:00";
export const OMITTED_ZERO_DISPLAY_FIELDS = new Set([
  "shots_inside_box", "shots_outside_box", "shots_blocked",
  "big_chances_created", "big_chances_scored", "big_chances_missed",
  "accurate_crosses", "corners", "blocks", "saves",
  "possession_won_attacking_third", "yellow_cards", "red_cards", "offsides",
]);

export interface SdpDisplayAssumption {
  value: 0;
  evidence_class: "owner_directed_omitted_count_assumption";
  policy_recorded_at: string;
  source_known_at: string;
  provider_match_id: number;
  provider_field: string;
  provider_field_state: "omitted";
  raw_payload_sha256: string;
}

export const AUTO_CORROBORATED_ZERO_POLICY_RECORDED_AT = "2026-11-28T06:00:00+00:00";
const CORRECTION_PROVIDER_FIELDS: Record<string, string> = {
  shots_on_target: "ontargetScoringAtt", shots_on_target_allowed: "ontargetScoringAtt",
  shots_blocked: "blockedScoringAtt", expected_goals_on_target: "expectedGoalsOnTarget",
  shots_inside_box: "attemptsIbox",
};

export type SdpDisplayCorrection = {
  correction_id: string;
  value: 0;
  source_known_at: string;
  provider_match_id: number;
  provider_field: "ontargetScoringAtt" | "blockedScoringAtt" | "expectedGoalsOnTarget" | "attemptsIbox";
  provider_field_state: "omitted";
  raw_payload_sha256: string;
  relation: "direct" | "opponent_mirror";
  subject_team_code: number;
} & ({
  evidence_class: "owner_confirmed_display_correction";
  owner_confirmation_recorded_at: string;
  corroboration: "shot_accounting_and_fpl_goalkeeper_proxy_zero" | "owner_confirmed_xgot_with_corroborated_zero_sot";
} | {
  evidence_class: "auto_corroborated_zero_display_correction";
  policy_recorded_at: string;
  corroboration: "shot_partition_and_zero_goals_v1";
});

export interface FplXgSupplement {
  value: number;
  source: "fpl_archive_player_sum";
  evidence_class: "retrospective_descriptive";
  season: string; fixture: number; gw: number; kickoff_time: string;
  subject_team_code: number; opponent_team_code: number; was_home: boolean;
  source_known_at: string;
  player_rows: number; appeared_players: number; starters: 11;
  source_sha256: Record<string, string>;
  records_sha256: string;
}

export interface SdpMatch {
  goal_patterns?: GoalPatterns | null;
  season: string;
  gw: number;
  fixture: number;
  kickoff_time: string;
  team_code: number;
  team_name: string;
  team_short_name: string;
  opponent_team_code: number;
  opponent_name: string;
  opponent_short_name: string;
  was_home: boolean;
  status: string;
  dashboard_status?: DashboardTeamStatus;
  known_at: string;
  provider_match_id?: number | null;
  source_version?: string | null;
  sdp: Record<string, number | null>;
  display_corrections?: Record<string, SdpDisplayCorrection>;
  display_assumptions?: Record<string, SdpDisplayAssumption>;
  display_supplements?: Record<string, FplXgSupplement>;
  // Player fields are absent on team rows. Unknown identities and measurements stay NULL.
  code?: number | null;
  provider_player_id?: number | null;
  web_name?: string | null;
  position?: string | null;
  provider_position?: string | null;
  provider_sub_position?: string | null;
  started?: boolean | null;
  bench?: boolean | null;
  appeared?: boolean | null;
  minutes_sdp?: number | null;
  nominal_minutes_sdp?: number | null;
  minutes_fpl?: number | null;
  fpl?: Record<string, number | null>;
}

interface GoalPatternCounts {
  open_play_goals: number;
  set_piece_goals: number | null;
  confirmed_set_piece_goals: number;
  own_goals_received: number;
  unclassified_goals: number;
  total_goals: number;
  source_version: string;
  raw_payload_sha256: string;
  source_known_at: string;
  evidence_urls: string[];
}

export type GoalPatterns = GoalPatternCounts & (
  | { method: "audited_goal_accounting_v1"; audited_at: string; interpreted_at?: never }
  | { method: "source_goal_accounting_v1"; interpreted_at: string; audited_at?: never }
);

export interface SdpStatsData {
  schema: "fpl.sdp-stats";
  json_schema_version: 2 | 3 | 4 | 5 | 6 | 7 | 8;
  as_of: string;
  source_status: {
    team_stats: SourceAvailability;
    player_stats: SourceAvailability;
    player_lineups: SourceAvailability;
    fpl_enrichment: SourceAvailability;
    latest_sdp_known_at: string | null;
    latest_fpl_known_at: string | null;
    latest_completed_kickoff: string | null;
    notes: string[];
  };
  coverage: {
    team_matches: number;
    player_matches: number;
    sdp_lineup_player_matches: number;
    fpl_player_matches: number;
    team_failures: number;
    unmapped_players: number;
    seasons: string[];
  };
  metrics: SdpMetric[];
  gameweeks: { season: string; gw: number; finished: boolean; fixtures_total: number; fixtures_completed: number; source_known_at: string }[];
  team_matches: SdpMatch[];
  player_matches: SdpMatch[];
}

const object = (v: unknown): v is Record<string, unknown> =>
  v != null && typeof v === "object" && !Array.isArray(v);
const positiveId = (v: unknown) => typeof v === "number" && Number.isSafeInteger(v) && v > 0;
const nullableNumber = (v: unknown) => v === null || (typeof v === "number" && Number.isFinite(v));
const TZ_SUFFIX_RE = /(?:Z|[+-]\d\d:\d\d)$/;
const SHA256_RE = /^[0-9a-f]{64}$/;
const CORRECTION_ID_RE = /^[a-z0-9-]+$/;
const VALID_AVAILABILITY = new Set(["AVAILABLE", "PARTIAL", "UNAVAILABLE"]);
const VALID_ROW_STATUS = new Set(["FINAL", "PROVISIONAL", "UNAVAILABLE"]);
const VALID_UNAVAILABLE_DASHBOARD_STATUS = new Set(["INCOMPLETE", "OWNER_CONFIRMED_VALID", "CORROBORATED_VALID"]);
const GOAL_PATTERN_COUNTS = ["open_play_goals", "confirmed_set_piece_goals", "own_goals_received", "unclassified_goals", "total_goals"] as const;
const SDP_CORE_KEYS = ["expected_goals", "shots", "shots_on_target", "shots_inside_box", "touches_in_opposition_box", "possession", "passes", "accurate_passes"] as const;
const AUTO_CORROBORATED_POLICY_EPOCH = Date.parse(AUTO_CORROBORATED_ZERO_POLICY_RECORDED_AT);
const parseTimestamp = (v: unknown): number => {
  if (typeof v !== "string" || !TZ_SUFFIX_RE.test(v)) return Number.NaN;
  return Date.parse(v);
};
const timestamp = (v: unknown) => Number.isFinite(parseTimestamp(v));
function validNumericMap(source: unknown): boolean {
  if (!object(source)) return false;
  for (const key in source) {
    if (Object.hasOwn(source, key) && !nullableNumber(source[key])) return false;
  }
  return true;
}

export function parseSdpStats(payload: unknown): SdpStatsData {
  const fail = () => { throw new Error("The observed SDP file is invalid or incompatible. Republish its source data."); };
  if (!object(payload) || payload.schema !== "fpl.sdp-stats" || ![2, 3, 4, 5, 6, 7, 8].includes(payload.json_schema_version as number) ||
      !timestamp(payload.as_of) || !object(payload.source_status) || !object(payload.coverage) ||
      !Array.isArray(payload.metrics) || !Array.isArray(payload.team_matches) ||
      !Array.isArray(payload.player_matches) || !Array.isArray(payload.gameweeks)) return fail();
  const asOf = parseTimestamp(payload.as_of);
  const schemaVersion = Number(payload.json_schema_version);
  const status = payload.source_status;
  for (const key of ["team_stats", "player_stats", "player_lineups", "fpl_enrichment"]) {
    if (!VALID_AVAILABILITY.has(String(status[key]))) return fail();
  }
  for (const key of ["latest_sdp_known_at", "latest_fpl_known_at", "latest_completed_kickoff"]) {
    if (status[key] !== null) {
      const ts = parseTimestamp(status[key]);
      if (!Number.isFinite(ts) || ts > asOf) return fail();
    }
  }
  if (!Array.isArray(status.notes) || status.notes.some(v => typeof v !== "string")) return fail();
  for (const key of ["team_matches", "player_matches", "sdp_lineup_player_matches", "fpl_player_matches", "team_failures", "unmapped_players"]) {
    const value = payload.coverage[key];
    if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0) return fail();
  }
  if (
    payload.team_matches.length !== payload.coverage.team_matches ||
    payload.player_matches.length !== payload.coverage.player_matches
  ) {
    return fail();
  }
  if (!Array.isArray(payload.coverage.seasons) || payload.coverage.seasons.some(v => typeof v !== "string")) return fail();
  const gameweeks = new Set<string>();
  for (const gw of payload.gameweeks) {
    if (!object(gw) || typeof gw.season !== "string" || !positiveId(gw.gw) ||
        typeof gw.finished !== "boolean") return fail();
    const gwKnownAt = parseTimestamp(gw.source_known_at);
    if (!Number.isFinite(gwKnownAt) || gwKnownAt > asOf ||
        typeof gw.fixtures_total !== "number" || !Number.isSafeInteger(gw.fixtures_total) || gw.fixtures_total < 0 ||
        typeof gw.fixtures_completed !== "number" || !Number.isSafeInteger(gw.fixtures_completed) ||
        gw.fixtures_completed < 0 || gw.fixtures_completed > gw.fixtures_total) return fail();
    const key = `${gw.season}:${gw.gw}`;
    if (gameweeks.has(key)) return fail();
    gameweeks.add(key);
  }
  const catalog = new Set<string>();
  const corrections = new Map<string, { row: Record<string, unknown>; metric: string; correction: Record<string, unknown> }[]>();
  const teamFixtures = schemaVersion >= 5 ? new Map<string, SdpMatch[]>() : null;
  for (const m of payload.metrics) {
    if (!object(m) || !["team", "player", "both"].includes(String(m.scope)) ||
        !["sdp", "fpl"].includes(String(m.source)) ||
        !["sum", "mean"].includes(String(m.aggregation)) ||
        ![null, "minutes_sdp", "minutes_fpl"].includes(m.per90_denominator as null | string) ||
        typeof m.verified_semantics !== "boolean" ||
        (schemaVersion >= 3 && typeof m.omitted_zero_display !== "boolean") ||
        typeof m.key !== "string" || typeof m.label !== "string" || typeof m.group !== "string" || typeof m.unit !== "string") return fail();
    if (m.per90_denominator !== null && m.per90_denominator !== `minutes_${m.source}`) return fail();
    const key = `${m.scope}:${m.source}:${m.key}`;
    if (catalog.has(key)) return fail();
    catalog.add(key);
  }
  for (const scope of ["team", "player"] as const) {
    const seen = new Set<string>();
    const rows = payload[`${scope}_matches`] as unknown[];
    for (let idx = 0; idx < rows.length; idx += 1) {
      const row = rows[idx];
      if (!object(row) || !positiveId(row.fixture) || !positiveId(row.gw) ||
          !positiveId(row.team_code) || !positiveId(row.opponent_team_code) ||
          row.team_code === row.opponent_team_code || typeof row.was_home !== "boolean" ||
          typeof row.season !== "string" ||
          typeof row.team_name !== "string" || typeof row.team_short_name !== "string" ||
          typeof row.opponent_name !== "string" || typeof row.opponent_short_name !== "string" ||
          typeof row.status !== "string" || !VALID_ROW_STATUS.has(row.status) || !validNumericMap(row.sdp)) return fail();
      const kickoffMs = parseTimestamp(row.kickoff_time);
      const knownAtMs = parseTimestamp(row.known_at);
      if (!Number.isFinite(kickoffMs) || !Number.isFinite(knownAtMs) || kickoffMs >= asOf || knownAtMs > asOf) return fail();
      if (row.fpl !== undefined && !validNumericMap(row.fpl)) return fail();
      if (scope === "team") {
        if (teamFixtures !== null) {
          const fk = `${row.season}:${row.fixture}`;
          let pair = teamFixtures.get(fk);
          if (!pair) { pair = []; teamFixtures.set(fk, pair); }
          pair.push(row as unknown as SdpMatch);
        }
        if (schemaVersion < 7 && row.goal_patterns !== undefined) return fail();
        if (schemaVersion >= 7 && row.goal_patterns !== null) {
          const p = row.goal_patterns;
          const sourceAccounting = object(p) && p.method === "source_goal_accounting_v1";
          const interpretedAt = object(p) ? p[sourceAccounting ? "interpreted_at" : "audited_at"] : null;
          if (!object(p) ||
              (sourceAccounting ? schemaVersion < 8 || p.audited_at !== undefined : p.method !== "audited_goal_accounting_v1" || p.interpreted_at !== undefined) ||
              p.source_version !== row.source_version ||
              typeof p.source_version !== "string" || !SHA256_RE.test(p.source_version) ||
              typeof p.raw_payload_sha256 !== "string" || !SHA256_RE.test(p.raw_payload_sha256)) return fail();
          let sumParts = 0;
          for (let ci = 0; ci < GOAL_PATTERN_COUNTS.length; ci += 1) {
            const v = p[GOAL_PATTERN_COUNTS[ci]];
            if (typeof v !== "number" || !Number.isSafeInteger(v) || v < 0) return fail();
            if (ci < 4) sumParts += v;
          }
          const srcKnownMs = parseTimestamp(p.source_known_at);
          const interpMs = parseTimestamp(interpretedAt);
          if (!Number.isFinite(srcKnownMs) || !Number.isFinite(interpMs) ||
              interpMs < srcKnownMs || (sourceAccounting && interpMs > asOf) ||
              srcKnownMs > knownAtMs || srcKnownMs <= kickoffMs ||
              !Array.isArray(p.evidence_urls) || p.evidence_urls.some(u => typeof u !== "string" || !u.startsWith("https://")) ||
              p.open_play_goals !== (row.sdp as Record<string, unknown>).open_play_goals || !object(row.fpl) || p.total_goals !== row.fpl.goals_scored ||
              sumParts !== p.total_goals ||
              p.set_piece_goals !== (p.unclassified_goals ? null : p.confirmed_set_piece_goals)) return fail();
        }
        if (schemaVersion < 6 && row.display_supplements !== undefined) return fail();
        if (schemaVersion >= 6) {
          if (!object(row.display_supplements)) return fail();
          for (const key in row.display_supplements) {
            if (!Object.hasOwn(row.display_supplements, key)) continue;
            const s = row.display_supplements[key];
            const opponent = key === "expected_goals_allowed";
            if ((key !== "expected_goals" && key !== "expected_goals_allowed") || (row.sdp as Record<string, unknown>)[key] !== null || !object(s) ||
                typeof s.value !== "number" || !Number.isFinite(s.value) || s.value < 0 ||
                s.source !== "fpl_archive_player_sum" || s.evidence_class !== "retrospective_descriptive" ||
                s.season !== row.season || s.fixture !== row.fixture || s.gw !== row.gw ||
                s.subject_team_code !== row[opponent ? "opponent_team_code" : "team_code"] ||
                s.opponent_team_code !== row[opponent ? "team_code" : "opponent_team_code"] ||
                s.was_home !== (opponent ? !row.was_home : row.was_home)) return fail();
            const sKickoffMs = parseTimestamp(s.kickoff_time);
            const sKnownMs = parseTimestamp(s.source_known_at);
            if (!Number.isFinite(sKickoffMs) || sKickoffMs !== kickoffMs ||
                !Number.isFinite(sKnownMs) || sKnownMs > (asOf < knownAtMs ? asOf : knownAtMs) || sKnownMs < kickoffMs ||
                typeof s.player_rows !== "number" || typeof s.appeared_players !== "number" ||
                !positiveId(s.player_rows) || !positiveId(s.appeared_players) || s.appeared_players < 11 ||
                s.appeared_players > s.player_rows || s.starters !== 11 ||
                typeof s.records_sha256 !== "string" || !SHA256_RE.test(s.records_sha256) ||
                !object(s.source_sha256) || Object.keys(s.source_sha256).sort().join() !== "raw_fixtures,raw_merged_gw,raw_players,raw_teams" ||
                Object.values(s.source_sha256).some(h => typeof h !== "string" || !SHA256_RE.test(h))) return fail();
          }
        }
        if (schemaVersion < 5 && row.dashboard_status !== undefined) return fail();
        if (schemaVersion >= 5 && !(row.status === "UNAVAILABLE"
          ? VALID_UNAVAILABLE_DASHBOARD_STATUS.has(String(row.dashboard_status))
          : row.dashboard_status === "PROVIDER_VALID")) return fail();
        if (!object(row.display_corrections) ||
            (schemaVersion >= 3 && !object(row.display_assumptions)) ||
            (row.display_assumptions !== undefined && !object(row.display_assumptions))) return fail();
        if (row.display_assumptions) {
          for (const metric in row.display_assumptions) {
            if (!Object.hasOwn(row.display_assumptions, metric)) continue;
            const assumption = row.display_assumptions[metric];
            if (!OMITTED_ZERO_DISPLAY_FIELDS.has(metric) || !object(assumption) ||
                assumption.value !== 0 || assumption.evidence_class !== "owner_directed_omitted_count_assumption" ||
                assumption.provider_field_state !== "omitted" || typeof assumption.provider_field !== "string" ||
                !assumption.provider_field || !positiveId(assumption.provider_match_id) ||
                assumption.provider_match_id !== row.provider_match_id ||
                typeof assumption.raw_payload_sha256 !== "string" || !SHA256_RE.test(assumption.raw_payload_sha256) ||
                assumption.policy_recorded_at !== OMITTED_ZERO_POLICY_RECORDED_AT ||
                (row.sdp as Record<string, unknown>)[metric] !== null ||
                Object.hasOwn(row.display_corrections, metric)) return fail();
            const aKnownMs = parseTimestamp(assumption.source_known_at);
            const aPolicyMs = parseTimestamp(assumption.policy_recorded_at);
            if (!Number.isFinite(aKnownMs) || aKnownMs > asOf || !Number.isFinite(aPolicyMs) || aPolicyMs > asOf) return fail();
          }
        }
        for (const metric in row.display_corrections) {
          if (!Object.hasOwn(row.display_corrections, metric)) continue;
          const correction = row.display_corrections[metric];
          if (!object(correction)) return fail();
          const auto = correction.evidence_class === "auto_corroborated_zero_display_correction";
          const recorded = auto ? correction.policy_recorded_at : correction.owner_confirmation_recorded_at;
          const cKnownMs = parseTimestamp(correction.source_known_at);
          const cRecMs = parseTimestamp(recorded);
          if (!Object.hasOwn(CORRECTION_PROVIDER_FIELDS, metric) ||
              (metric === "shots_inside_box" && !auto) ||
              (metric === "expected_goals_on_target" && schemaVersion < 4) ||
              correction.value !== 0 || (!auto && correction.evidence_class !== "owner_confirmed_display_correction") ||
              correction.provider_field !== CORRECTION_PROVIDER_FIELDS[metric] || correction.provider_field_state !== "omitted" ||
              correction.corroboration !== (auto ? "shot_partition_and_zero_goals_v1" : metric === "expected_goals_on_target" ? "owner_confirmed_xgot_with_corroborated_zero_sot" : "shot_accounting_and_fpl_goalkeeper_proxy_zero") ||
              (correction.relation !== "direct" && correction.relation !== "opponent_mirror") ||
              typeof correction.correction_id !== "string" || !CORRECTION_ID_RE.test(correction.correction_id) ||
              typeof correction.raw_payload_sha256 !== "string" || !SHA256_RE.test(correction.raw_payload_sha256) ||
              !positiveId(correction.provider_match_id) || !positiveId(correction.subject_team_code) ||
              !Number.isFinite(cKnownMs) || !Number.isFinite(cRecMs) ||
              cKnownMs > (auto ? knownAtMs : cRecMs) || cRecMs > asOf ||
              (auto && (cRecMs !== AUTO_CORROBORATED_POLICY_EPOCH ||
                correction.provider_match_id !== row.provider_match_id || Object.hasOwn(correction, "owner_confirmation_recorded_at"))) ||
              (!auto && Object.hasOwn(correction, "policy_recorded_at")) ||
              (row.sdp as Record<string, unknown>)[metric] !== null || row.status !== "UNAVAILABLE" ||
              (metric !== "shots_on_target_allowed" && (correction.relation !== "direct" || row.team_code !== correction.subject_team_code)) ||
              (metric === "shots_on_target_allowed" && (correction.relation !== "opponent_mirror" || row.opponent_team_code !== correction.subject_team_code))) return fail();
          let entries = corrections.get(correction.correction_id);
          if (!entries) { entries = []; corrections.set(correction.correction_id, entries); }
          entries.push({ row, metric, correction });
        }
      }
      if (scope === "player") {
        if (!positiveId(row.code) && !positiveId(row.provider_player_id)) return fail();
        if (row.code != null && !positiveId(row.code)) return fail();
        if (row.provider_player_id != null && !positiveId(row.provider_player_id)) return fail();
        if ((row.web_name != null && typeof row.web_name !== "string") ||
            (row.position != null && typeof row.position !== "string") ||
            (row.provider_position != null && typeof row.provider_position !== "string") ||
            (row.provider_sub_position != null && typeof row.provider_sub_position !== "string")) return fail();
        if ((row.minutes_sdp !== undefined && (!nullableNumber(row.minutes_sdp) || (typeof row.minutes_sdp === "number" && row.minutes_sdp < 0))) ||
            (row.minutes_fpl !== undefined && (!nullableNumber(row.minutes_fpl) || (typeof row.minutes_fpl === "number" && row.minutes_fpl < 0))) ||
            (row.nominal_minutes_sdp !== undefined && (!nullableNumber(row.nominal_minutes_sdp) || (typeof row.nominal_minutes_sdp === "number" && row.nominal_minutes_sdp < 0)))) return fail();
        if ((row.started !== undefined && row.started !== null && typeof row.started !== "boolean") ||
            (row.bench !== undefined && row.bench !== null && typeof row.bench !== "boolean") ||
            (row.appeared !== undefined && row.appeared !== null && typeof row.appeared !== "boolean")) return fail();
      }
      const identity = scope === "team" ? row.team_code : row.code != null ? `fpl:${row.code}` : `sdp:${row.provider_player_id}`;
      const key = `${row.season}:${row.fixture}:${identity}`;
      if (seen.has(key)) return fail();
      seen.add(key);
    }
  }
  for (const entries of corrections.values()) {
    if (entries.length === 1 && ["shots_blocked", "expected_goals_on_target", "shots_inside_box"].includes(entries[0].metric)) continue;
    if (entries.length !== 2 || new Set(entries.map(entry => entry.metric)).size !== 2) return fail();
    const direct = entries.find(entry => entry.metric === "shots_on_target");
    const mirror = entries.find(entry => entry.metric === "shots_on_target_allowed");
    if (!direct || !mirror || direct.row.season !== mirror.row.season || direct.row.fixture !== mirror.row.fixture ||
        direct.row.team_code !== mirror.row.opponent_team_code || direct.row.opponent_team_code !== mirror.row.team_code) return fail();
    if ([direct, mirror].some(entry => entry.correction.evidence_class === "auto_corroborated_zero_display_correction") &&
        Object.keys(direct.correction).some(key => key !== "relation" && direct.correction[key] !== mirror.correction[key])) return fail();
  }
  if (teamFixtures !== null) {
    const teams = payload.team_matches as unknown as SdpMatch[];
    for (let i = 0; i < teams.length; i += 1) {
      const row = teams[i];
      if (row.dashboard_status !== "OWNER_CONFIRMED_VALID" && row.dashboard_status !== "CORROBORATED_VALID") continue;
      const pair = teamFixtures.get(`${row.season}:${row.fixture}`);
      if (!pair || pair.length !== 2 || pair[0].dashboard_status !== row.dashboard_status || pair[1].dashboard_status !== row.dashboard_status ||
        pair[0].team_code !== pair[1].opponent_team_code || pair[1].team_code !== pair[0].opponent_team_code ||
        !pair.some(r => ["shots_on_target", "shots_inside_box"].some(key => {
          const correction = r.display_corrections?.[key];
          return correction?.relation === "direct" && correction.evidence_class ===
            (row.dashboard_status === "CORROBORATED_VALID" ? "auto_corroborated_zero_display_correction" : "owner_confirmed_display_correction");
        }))) return fail();
      for (let k = 0; k < SDP_CORE_KEYS.length; k += 1) {
        const key = SDP_CORE_KEYS[k];
        const value = row.display_corrections?.[key]?.value ?? row.sdp[key];
        if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return fail();
      }
    }
  }
  return payload as unknown as SdpStatsData;
}

const sdpCacheByFetch = new WeakMap<typeof fetch, Map<string, Promise<SdpStatsData>>>();

export async function loadSdpStats(): Promise<SdpStatsData> {
  const fetcher = globalThis.fetch;
  const url = await resolveDataUrl("sdp/sdp_stats.json");
  let byUrl = sdpCacheByFetch.get(fetcher);
  if (!byUrl) {
    byUrl = new Map();
    sdpCacheByFetch.set(fetcher, byUrl);
  }
  const hit = byUrl.get(url);
  if (hit) return hit;
  const pending = (async () => {
    const response = await fetcher(url);
    if (!response.ok) throw new Error("Observed SDP statistics have not been published for this dashboard.");
    return parseSdpStats(await response.json());
  })();
  byUrl.set(url, pending);
  pending.catch(() => byUrl.delete(url));
  return pending;
}
