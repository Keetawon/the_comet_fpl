import type { DashboardManifest, DeadlineCoverage, DeadlineErrors, DeadlineOrigin, DeadlineReport, ForecastAccuracyRunProvenance } from "@/data/types";

const finite = (n: unknown): n is number => Number.isFinite(n);
const count = (n: number) => Number.isSafeInteger(n) && n >= 0;
const week = (n: number) => count(n) && n >= 1 && n <= 38;
const digest = (s: string) => typeof s === "string" && /^[a-f0-9]{64}$/.test(s);

function exact(row: object, keys: string) {
  const expected = keys.split(" ");
  return Object.keys(row).length === expected.length && expected.every(key => Object.hasOwn(row, key));
}

// Preserve microseconds when comparing the published UTC instants at a deadline.
function instant(value: string) {
  const match = typeof value === "string" && /^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,6}))?(?:Z|\+00:00)$/.exec(value);
  if (!match || new Date(value).toISOString().slice(0, 19) !== match[1]) throw Error("Invalid UTC");
  return match[1] + (match[2] ?? "").padEnd(6, "0");
}

function coverage(c: DeadlineCoverage, complete: boolean) {
  return exact(c, "total blank changed pending missing scored")
    && [c.total, c.blank, c.changed, c.pending, c.missing, c.scored].every(count)
    && c.total === c.blank + c.changed + c.pending + c.missing + c.scored
    && (complete ? c.pending === 0 : c.scored + c.missing === 0);
}

function errors(e: DeadlineErrors, n: number) {
  const pair = (bias: number | null, mae: number | null) => n === 0
    ? bias === null && mae === null
    : finite(bias) && finite(mae) && mae >= 0 && Math.abs(bias) <= mae + 1e-12
      && (n !== 1 || Math.abs(bias) === mae);
  return exact(e, "raw_bias adjusted_bias raw_mae adjusted_mae")
    && pair(e.raw_bias, e.raw_mae) && pair(e.adjusted_bias, e.adjusted_mae);
}

function validOrigin(o: DeadlineOrigin, r: DeadlineReport, statuses: Map<number, string>) {
  const preview = instant(r.bootstrap_known_at) < instant(o.deadline);
  if (!exact(o, "gw deadline status eligible_count run_id as_of created_at leads horizons captain")
    || o.status !== (preview ? "preview" : "locked") || !week(o.gw) || !digest(o.run_id)
    || !count(o.eligible_count) || !o.eligible_count || instant(o.as_of) > instant(o.created_at)
    || instant(o.created_at) > instant(o.deadline) || instant(o.as_of) > instant(r.as_of)
    || !Array.isArray(o.leads) || !o.leads.length || o.leads.length > 5) return false;

  const first = o.leads[0].players;
  for (const [i, l] of o.leads.entries()) {
    const complete = l.status === "complete";
    if (!exact(l, "lead target_gw status engines players teams errors goal_crps clean_sheet_brier")
      || !exact(l.engines, "v3 unknown other") || l.lead !== i + 1 || !week(l.target_gw) || l.target_gw !== o.gw + i
      || l.status !== (preview ? "preview" : complete ? "complete" : "pending")
      || (complete && l.target_gw > (r.last_checked_gw ?? 0))
      || !coverage(l.players, complete) || l.players.total !== first.total || !errors(l.errors, l.players.scored)
      || !coverage(l.teams, complete) || l.teams.blank || l.teams.total !== l.engines.v3
      || ![l.engines.v3, l.engines.other, l.engines.unknown].every(n => count(n) && n % 2 === 0)) return false;
    if (!preview) {
      if (statuses.has(l.target_gw) && statuses.get(l.target_gw) !== l.status) return false;
      statuses.set(l.target_gw, l.status);
    }
    if (l.teams.scored) {
      if (!finite(l.goal_crps) || l.goal_crps < 0 || !finite(l.clean_sheet_brier)
        || l.clean_sheet_brier < 0 || l.clean_sheet_brier > 1) return false;
    } else if (l.goal_crps !== null || l.clean_sheet_brier !== null) return false;
  }

  const lengths = [3, 5].filter(n => n <= o.leads.length);
  if (!Array.isArray(o.horizons) || o.horizons.length !== lengths.length) return false;
  for (const [i, h] of o.horizons.entries()) {
    const leads = o.leads.slice(0, h.weeks);
    if (!exact(h, "weeks eligible scored missing errors positions") || h.weeks !== lengths[i] || ![h.eligible, h.missing, h.scored].every(count)
      || h.eligible !== h.scored + h.missing || !errors(h.errors, h.scored)
      || h.eligible < first.total - leads.reduce((n, l) => n + l.players.blank, 0)
      || h.missing > leads.reduce((n, l) => n + l.players.changed + l.players.pending + l.players.missing, 0)
      || leads.some(l => h.eligible > first.total - l.players.blank || h.scored > l.players.scored)
      || !Array.isArray(h.positions) || h.positions.length !== 4
      || h.positions.reduce((n, p) => n + p.scored, 0) !== h.scored
      || h.positions.reduce((n, p) => n + p.eligible, 0) !== h.eligible) return false;
    for (const [j, p] of h.positions.entries()) {
      const prior = o.horizons[i - 1]?.positions[j];
      if (!exact(p, "position eligible scored spearman") || p.position !== ["GK", "DEF", "MID", "FWD"][j] || !count(p.eligible) || !count(p.scored)
        || p.scored > p.eligible || (prior && (p.eligible > prior.eligible || p.scored > prior.scored))
        || (p.spearman !== null && (p.scored < 2 || !Number.isFinite(p.spearman) || Math.abs(p.spearman) > 1))) return false;
    }
  }
  const c = o.captain;
  if (!exact(c, "eligible code adjusted_xp points") || !count(c.eligible) || (preview && c.eligible) || c.eligible > first.total - first.blank) return false;
  return c.code === null
    ? c.points === null && c.adjusted_xp === null && (!c.eligible || first.scored < first.total - first.blank)
    : c.eligible > 0 && first.scored > 0 && count(c.code) && c.code > 0
      && Number.isSafeInteger(c.points) && finite(c.adjusted_xp) && c.adjusted_xp >= 0;
}

// Optional JSON must never take down the existing vintage view. The publisher
// verifies the full source and manifest, which can exceed the visible run list.
export function validDeadlineReport(
  input: unknown,
  runs?: ForecastAccuracyRunProvenance[],
  manifest?: DashboardManifest | null,
): input is DeadlineReport {
  if (!input || typeof input !== "object" || Array.isArray(input)) return false;
  const r = input as DeadlineReport;
  try {
    if (!exact(r, "schema_version season player_model anchor_run_id as_of bootstrap_known_at export_created_at " +
      "source_sha256 last_checked_gw primary_count excluded_shadow excluded_older excluded_late " +
      "appearance_calibration minutes_60_calibration origins")) return false;
    if (r.schema_version !== 1 || r.season !== "2026-27" || r.player_model !== "comet_v3_full_engine"
      || !digest(r.source_sha256) || r.appearance_calibration !== null || r.minutes_60_calibration !== null
      || (r.last_checked_gw !== null && !week(r.last_checked_gw))
      || ![r.primary_count, r.excluded_shadow, r.excluded_older, r.excluded_late].every(count)
      || !Array.isArray(r.origins) || !r.origins.length || r.origins.length > 38) return false;
    const anchor = r.origins.at(-1)!;
    if (manifest) {
      const visible = new Map(manifest.runs.map(run => [run.run_id, run]));
      const exported = instant(r.export_created_at);
      if (exported !== instant(manifest.source.export_created_at) || exported > instant(manifest.generated_at)
        || visible.size > r.primary_count + r.excluded_older + r.excluded_shadow
        || visible.size !== manifest.runs.length || !visible.has(r.anchor_run_id)
        || !Array.isArray(manifest.run_ids) || manifest.run_ids.length !== visible.size
        || [...visible.keys()].sort().some((id, i) => id !== manifest.run_ids[i])) return false;
      for (const o of r.origins) {
        const run = visible.get(o.run_id);
        if (run && (run.season !== r.season || run.gw_from !== o.gw || run.gw_to !== o.leads.at(-1)?.target_gw
          || run.horizon_gameweeks !== o.leads.length || instant(run.as_of) !== instant(o.as_of)
          || ("created_at" in run && (typeof run.created_at !== "string"
            || instant(run.created_at) !== instant(o.created_at))))) return false;
      }
    }
    if (runs) {
      const visible = new Map(runs.map(run => [run.run_id, run]));
      if (visible.size !== runs.length || !visible.has(r.anchor_run_id)) return false;
      for (const o of r.origins) {
        const run = visible.get(o.run_id);
        if (!run) continue;
        if (run.season !== r.season || run.gw_from !== o.gw || run.gw_to !== o.leads.at(-1)?.target_gw
          || run.component_modes?.forecast_role !== "primary"
          || run.component_modes["player_components.model"] !== r.player_model
          || !run.as_of || !run.created_at || instant(run.as_of) !== instant(o.as_of)
          || instant(run.created_at) !== instant(o.created_at)) return false;
      }
    }
    const statuses = new Map<number, string>();
    for (const o of r.origins) if (o.status === "preview") statuses.set(o.gw, "pending");
    return anchor.run_id === r.anchor_run_id && instant(anchor.as_of) === instant(r.as_of)
      && instant(r.bootstrap_known_at) <= instant(r.as_of) && instant(anchor.created_at) <= instant(r.export_created_at)
      && new Set(r.origins.map(o => o.run_id)).size === r.origins.length
      && r.origins.every((o, i) => (!i || r.origins[i - 1].gw < o.gw)
        && instant(o.created_at) <= instant(anchor.created_at) && validOrigin(o, r, statuses))
      && r.primary_count === r.origins.reduce((sum, o) => sum + o.eligible_count, r.excluded_late);
  } catch {
    return false;
  }
}
