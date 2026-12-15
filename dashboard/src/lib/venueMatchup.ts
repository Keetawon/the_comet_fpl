import type { TeamRecord, VenueMetric, VenueProfile, VenueSample, VenueTier, VenueUnit } from "@/data/types";
import type { MatchPreview, MatchPreviewSide } from "./matchPreview";

export const tiers: VenueTier[] = ["weak", "normal", "strong"];
export const metrics: VenueMetric[] = [
  "expected_goals", "shots_inside_box", "shots_outside_box", "touches_in_opposition_box", "penalty_area_entries",
];

// The publisher writes UTC to microsecond precision. Date.parse alone loses the last three digits.
function micros(value: string): number {
  const match = typeof value === "string" && /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,6}))?(?:Z|\+00:00)$/.exec(value);
  if (!match) return NaN;
  const seconds = Date.parse(match[1] + "Z");
  if (!Number.isFinite(seconds) || new Date(seconds).toISOString().slice(0, 19) !== match[1]) return NaN;
  return seconds * 1000 + Number((match[2] ?? "").padEnd(6, "0"));
}

export function sameVenueRun(teams: readonly TeamRecord[]) {
  const first = teams[0];
  return !!first && teams.every(team => team.run_id === first.run_id && team.season === first.season
    && micros(team.as_of) === micros(first.as_of));
}

const count = (n: number, max = Number.MAX_SAFE_INTEGER) => Number.isSafeInteger(n) && n >= 0 && n <= max;
function sample(s: VenueSample, games: number) {
  return count(s?.measured, games) && (s.measured === 0 ? s.mean === null
    : s.mean !== null && Number.isFinite(s.mean) && s.mean >= 0);
}

function validUnit(unit: VenueUnit) {
  if (!unit?.groups || !unit.measures) return false;
  const { rank, tier, games, groups } = unit;
  if (!count(games, 19) || !count(unit.goals) || (!games && unit.goals)) return false;
  if (rank === null ? tier !== null : games < 3 || !Number.isFinite(rank) || rank < 1 || rank > 20
    || !Number.isInteger(rank * 2) || tier !== (rank <= 7 ? "strong" : rank >= 14 ? "weak" : "normal")) return false;
  if (!count(groups.unclassified) || !tiers.every(t => count(groups[t]))
    || groups.weak + groups.normal + groups.strong + groups.unclassified !== games) return false;
  return metrics.every(key => {
    const m = unit.measures[key];
    if (!sample(m, games) || !tiers.every(t => sample(m.by_tier?.[t], groups[t]))) return false;
    const classified = tiers.reduce((sum, t) => sum + m.by_tier[t].measured, 0);
    return count(m.measured - classified, groups.unclassified)
      && count(m.paired, m.measured) && count(m.references, m.paired * 18)
      && m.references >= m.paired && (m.paired ? Number.isFinite(m.peer_gap) : m.peer_gap === null);
  });
}

function profileFor(match: MatchPreview, side: MatchPreviewSide, venue: "home" | "away") {
  const { team, forecast } = side;
  const p = team.matchup;
  const other = venue === "home" ? match.away : match.home;
  if (!p || p.schema_version !== 1 || p.competition !== "EPL" || p.team_code !== team.team_code
    || p.run_id !== match.run_id || p.season !== match.season || micros(p.as_of) !== micros(match.as_of)
    || team.run_id !== p.run_id || team.season !== p.season || micros(team.as_of) !== micros(p.as_of)
    || !(micros(p.bootstrap_known_at) <= micros(p.as_of)) || !/^[0-9a-f]{64}$/.test(p.source_sha256)
    || forecast.fixture !== match.fixture || forecast.gw !== match.gw || forecast.was_home !== (venue === "home")
    || forecast.opponent_team_code !== other.team.team_code || team.team_code === other.team.team_code
    || !validUnit(p[venue]?.attack) || !validUnit(p[venue]?.defence)
    || p[venue].attack.games !== p[venue].defence.games) return null;
  return p;
}

export interface VenueMatch {
  match: MatchPreview;
  home: VenueProfile;
  away: VenueProfile;
}

/** Only consume reciprocal previews accepted by buildMatchPreviews. League validation stays upstream. */
export function venueMatch(match: MatchPreview): VenueMatch | null {
  const home = profileFor(match, match.home, "home");
  const away = profileFor(match, match.away, "away");
  if (!home || !away || home.source_sha256 !== away.source_sha256 || home.last_final_gw !== away.last_final_gw
    || home.revised_kickoffs !== away.revised_kickoffs || !count(home.revised_kickoffs, 380)
    || micros(home.bootstrap_known_at) !== micros(away.bootstrap_known_at)) return null;
  const last = home.last_final_gw;
  if (last === null ? home.home.attack.games || away.away.attack.games || home.revised_kickoffs
    : !count(last, 38) || !last) return null;
  return { match, home, away };
}
