import type { FplXgSupplement, SdpDisplayAssumption, SdpDisplayCorrection, SdpMatch, SdpMetric, SdpScope } from "@/data/sdpStats";

export type SdpMode = "total" | "per_match" | "per_appearance" | "per90";
export interface SdpFilters {
  season: string; from: number; to: number; team: string; venue: "all" | "home" | "away";
  recent: "all" | "3" | "5"; search: string; position: string; minMinutes: number;
}
export interface MetricValue { value: number | null; measured: number; matches: number; minutes: number | null }
export interface SdpEntity {
  id: string; name: string; clubs: string; position: string; code: number | null;
  teamCode: number; rows: SdpMatch[];
}

export const metricId = (m: SdpMetric) => `${m.scope}:${m.source}:${m.key}`;
export const entityId = (row: SdpMatch, scope: SdpScope) => scope === "team"
  ? `team:${row.team_code}` : row.code != null ? `fpl:${row.code}` : `sdp:${row.provider_player_id}`;
export const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
// Older exports have no effective validation receipt: do not upgrade them by inference.
export const dashboardTeamStatus = (row: SdpMatch) => row.dashboard_status ?? (row.status === "UNAVAILABLE" ? "INCOMPLETE" : "PROVIDER_VALID");
export const metricCorrection = (row: SdpMatch, metric: SdpMetric): SdpDisplayCorrection | null =>
  metric.source === "sdp" ? row.display_corrections?.[metric.key] ?? null : null;
export const metricAssumption = (row: SdpMatch, metric: SdpMetric): SdpDisplayAssumption | null =>
  metric.source === "sdp" ? row.display_assumptions?.[metric.key] ?? null : null;
export const metricSupplement = (row: SdpMatch, metric: SdpMetric): FplXgSupplement | null =>
  metric.source === "sdp" && row.sdp[metric.key] == null ? row.display_supplements?.[metric.key] ?? null : null;
export const metricSupplements = (rows: readonly SdpMatch[], metric: SdpMetric) => rows.flatMap(row => metricSupplement(row, metric) ?? []);
export const metricSourceLabel = (metric: SdpMetric, rows?: readonly SdpMatch[]) => {
  if (metric.source === "sdp" && metric.key === "set_piece_goals") {
    if (!rows) return "SDP accounting / audit";
    const audited = rows?.some(row => row.goal_patterns?.method === "audited_goal_accounting_v1");
    const accounting = rows?.some(row => row.goal_patterns?.method === "source_goal_accounting_v1");
    return audited ? accounting ? "SDP accounting + audit" : "SDP + audit" : "SDP accounting";
  }
  return metric.source === "sdp" && ["expected_goals", "expected_goals_allowed"].includes(metric.key) ? "SDP / marked FPL" : metric.source.toUpperCase();
};

// Display reconciliation only: a known score survives a missing origin receipt.
// Zero segments below mean no classified goals, not measured zero source fields.
export function goalPatternDisplay(row: SdpMatch) {
  if (row.goal_patterns) return row.goal_patterns;
  const total = row.fpl?.goals_scored;
  if (!finite(total) || !Number.isSafeInteger(total) || total < 0) return null;
  const open = row.sdp.open_play_goals;
  const knownOpen = finite(open) && Number.isSafeInteger(open) && open >= 0 && open <= total ? open : 0;
  return { open_play_goals: knownOpen, confirmed_set_piece_goals: 0, own_goals_received: 0,
    unclassified_goals: total - knownOpen, total_goals: total };
}

export const goalPatternDescriptions = (rows: readonly SdpMatch[], metric: SdpMetric) =>
  metric.source === "sdp" && ["open_play_goals", "set_piece_goals"].includes(metric.key)
    ? rows.map(row => {
      const p = row.goal_patterns;
      if (p) return `Fixture ${row.fixture}: ${p.open_play_goals} open-play; ${p.confirmed_set_piece_goals} confirmed set-piece (including penalties); ${p.own_goals_received} opponent own goals; ${p.unclassified_goals} unclassified. ${p.method === "source_goal_accounting_v1" ? `SDP accounting interpreted ${p.interpreted_at}` : `Display audit ${p.audited_at}`}; source captured ${p.source_known_at}; raw SHA256 ${p.raw_payload_sha256}. ${p.evidence_urls.join(" ")}`;
      const displayed = goalPatternDisplay(row);
      return `Fixture ${row.fixture}: complete goal-origin classification unavailable. ${displayed ? `${displayed.total_goals} official FPL goals; ${displayed.unclassified_goals} unclassified in the chart. Only explicitly observed SDP open-play goals are shown; no missing goal is assigned to open play or set pieces.` : "Official goal total is also unavailable."} No goal-pattern receipt; captured ${row.known_at}.`;
    }) : [];
export const supplementDescription = (s: FplXgSupplement) =>
  `FPL archive player-sum xG (${s.season}, fixture ${s.fixture}, team ${s.subject_team_code}): ${s.player_rows} measured player rows including GK; ${s.appeared_players} appearances, 11 explicit starts. Actual archive capture ${s.source_known_at}. Retrospective descriptive evidence; no independent substitute-roster completeness witness. Rounded FPL player totals may differ from SDP. Records SHA256 ${s.records_sha256}; source SHA256 ${Object.entries(s.source_sha256).sort().map(([key, hash]) => `${key}=${hash}`).join(", ")}. Raw SDP and core validity unchanged.`;
export const metricRaw = (row: SdpMatch, metric: SdpMetric): number | null => {
  if (metric.source === "sdp" && metric.key === "set_piece_goals") return row.goal_patterns?.set_piece_goals ?? null;
  const correction = metricCorrection(row, metric);
  if (correction) return correction.value;
  const assumption = metricAssumption(row, metric);
  if (assumption) return assumption.value;
  const value = row[metric.source]?.[metric.key];
  return finite(value) ? value : metricSupplement(row, metric)?.value ?? null;
};
export const correctionDescription = (correction: SdpDisplayCorrection) =>
  correction.evidence_class === "auto_corroborated_zero_display_correction"
    ? "Corroborated display zero for omitted " + correction.provider_field +
      "; shot evidence checked under the policy recorded " + correction.policy_recorded_at +
      "; raw payload SHA256 " + correction.raw_payload_sha256 + "."
    :
  `Owner-confirmed display correction recorded ${correction.owner_confirmation_recorded_at}; raw SDP ${correction.provider_field} was omitted; ${correction.provider_field === "expectedGoalsOnTarget" ? "xGOT zero confirmed by the owner, supported by corroborated zero shots on target" : "corroborated by shot accounting and the official FPL goalkeeper proxy"}; raw payload SHA256 ${correction.raw_payload_sha256}. Provider core validity is unchanged.`;
export const assumptionDescription = (assumption: SdpDisplayAssumption) =>
  `Owner-directed display assumption recorded ${assumption.policy_recorded_at}; raw SDP ${assumption.provider_field} was omitted and is shown as zero for this sparse count. This is not a provider-verified zero; raw remains NULL. Raw payload SHA256 ${assumption.raw_payload_sha256}. Provider core validity is unchanged.`;
export function metricCorrections(rows: readonly SdpMatch[], metric: SdpMetric): SdpDisplayCorrection[] {
  const found = rows.flatMap(row => metricCorrection(row, metric) ?? []);
  return [...new Map(found.map(correction => [correction.correction_id, correction])).values()];
}
export function metricAssumptions(rows: readonly SdpMatch[], metric: SdpMetric): SdpDisplayAssumption[] {
  return rows.flatMap(row => metricAssumption(row, metric) ?? []);
}

export const isShotBreakdown = (metric: SdpMetric) => metric.source === "sdp" && metric.scope === "team" &&
  ["shots_on_target", "shots_inside_box", "shots_outside_box", "shots_blocked"].includes(metric.key);

// Ratio of matched totals, never an average of match percentages. Display corrections
// follow the same explicit provenance as the counts; missing evidence stays unavailable.
export function shotShare(rows: readonly SdpMatch[], metric: SdpMetric, shots: SdpMetric): number | null {
  const attackingPair = isShotBreakdown(metric) && shots.key === "shots";
  const concededPair = metric.source === "sdp" && metric.scope === "team" &&
    metric.key === "shots_on_target_allowed" && shots.key === "shots_allowed";
  if (shots.source !== "sdp" || (!attackingPair && !concededPair)) return null;
  let numerator = 0, denominator = 0;
  for (const row of rows) {
    const part = metricRaw(row, metric), total = metricRaw(row, shots);
    if (!finite(part) || !finite(total) || part < 0 || total < part) return null;
    numerator += part; denominator += total;
  }
  return finite(numerator) && finite(denominator) && denominator > 0 ? numerator / denominator * 100 : null;
}

// Observed team outcomes relative to chance value, not a probability or forecast.
// Both totals require every selected fixture; own goals remain in official totals.
export function goalExpectationRatio(rows: readonly SdpMatch[], goals: SdpMetric, expected: SdpMetric): number | null {
  if (goals.scope !== "team" || expected.scope !== "team" || goals.source !== "fpl" || expected.source !== "sdp" ||
      !((goals.key === "goals_scored" && expected.key === "expected_goals") ||
        (goals.key === "goals_conceded" && expected.key === "expected_goals_allowed"))) return null;
  let numerator = 0, denominator = 0;
  for (const row of rows) {
    const actual = metricRaw(row, goals), chance = metricRaw(row, expected);
    if (!finite(actual) || !Number.isSafeInteger(actual) || actual < 0 || !finite(chance) || chance < 0) return null;
    numerator += actual; denominator += chance;
  }
  const ratio = denominator > 0 ? numerator / denominator * 100 : null;
  return Number.isSafeInteger(numerator) && finite(denominator) && finite(ratio) ? ratio : null;
}

export function metricValue(rows: readonly SdpMatch[], metric: SdpMetric, mode: SdpMode): MetricValue {
  // Per-appearance averages require witnessed actual exposure for every selected row.
  // A missing minute value is not a DNP; unknown exposure keeps the average unavailable.
  if (mode === "per_appearance") {
    if (!rows.every(row => finite(row.minutes_fpl) && row.minutes_fpl >= 0)) {
      return { value: null, measured: 0, matches: rows.length, minutes: null };
    }
    rows = rows.filter(row => row.minutes_fpl! > 0);
  }
  const values = rows.map(row => metricRaw(row, metric));
  const measured = values.filter(finite).length;
  const result: MetricValue = { value: null, measured, matches: rows.length, minutes: null };
  if (!rows.length || measured !== rows.length) return result;
  const total = values.reduce<number>((sum, value) => sum + (value as number), 0);
  if (!finite(total)) return result;
  if (metric.aggregation === "mean") return { ...result, value: total / rows.length };
  if (mode === "per90") {
    if (metric.per90_denominator === null) return result;
    const minutes = rows.map(row => row[metric.per90_denominator!]);
    if (!minutes.every(finite)) return result;
    const exposure = minutes.reduce((sum, value) => sum + value, 0);
    const value = exposure > 0 ? total / exposure * 90 : null;
    return { ...result, minutes: finite(exposure) ? exposure : null, value: finite(value) && finite(exposure) ? value : null };
  }
  return { ...result, value: (mode === "per_match" || mode === "per_appearance") ? total / rows.length : total };
}

export function selectSdpEntities(rows: readonly SdpMatch[], scope: SdpScope, filters: SdpFilters): SdpEntity[] {
  const grouped = new Map<string, SdpMatch[]>();
  const wantHome = filters.venue === "home";
  for (let i = 0; i < rows.length; i += 1) {
    const row = rows[i];
    if (row.season !== filters.season || row.gw < filters.from || row.gw > filters.to ||
        (filters.team !== "all" && String(row.team_code) !== filters.team) ||
        (filters.venue !== "all" && row.was_home !== wantHome) ||
        (scope === "player" && filters.position !== "all" && row.position !== filters.position)) continue;
    const id = entityId(row, scope);
    let bucket = grouped.get(id);
    if (!bucket) {
      bucket = [];
      grouped.set(id, bucket);
    }
    bucket.push(row);
  }
  const entities: SdpEntity[] = [];
  const kickoffCache = new Map<string, number>();
  const kickoffMs = (iso: string): number => {
    let ms = kickoffCache.get(iso);
    if (ms === undefined) {
      ms = Date.parse(iso);
      kickoffCache.set(iso, ms);
    }
    return ms;
  };
  for (const [id, allRows] of grouped) {
    const ordered = allRows.sort((a, b) => kickoffMs(a.kickoff_time) - kickoffMs(b.kickoff_time) || a.fixture - b.fixture);
    const selected = filters.recent === "all" ? ordered : ordered.slice(-Number(filters.recent));
    const latest = selected.at(-1)!;
    const name = scope === "team" ? latest.team_name : latest.web_name ?? `SDP player ${latest.provider_player_id}`;
    const clubs = [...new Set(selected.map(row => row.team_short_name))].join(" / ");
    if (!`${name} ${clubs}`.toLocaleLowerCase().includes(filters.search.trim().toLocaleLowerCase())) continue;
    if (scope === "player" && filters.minMinutes > 0) {
      const minutes = selected.map(row => row.minutes_fpl);
      if (!minutes.every(finite) || minutes.reduce((sum, value) => sum + value, 0) < filters.minMinutes) continue;
    }
    entities.push({ id, name, clubs, position: [...new Set(selected.map(r => r.position).filter(Boolean))].join(" / ") || "—", code: latest.code ?? null, teamCode: latest.team_code, rows: selected });
  }
  return entities.sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
}

export function sortSdpEntities(rows: readonly SdpEntity[], metric: SdpMetric | null, mode: SdpMode, ascending: boolean): SdpEntity[] {
  return [...rows].sort((a, b) => {
    if (metric === null) return (ascending ? 1 : -1) * a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
    const x = metricValue(a.rows, metric, mode).value, y = metricValue(b.rows, metric, mode).value;
    if (x === null || y === null) return x === y ? a.id.localeCompare(b.id) : x === null ? 1 : -1;
    return (ascending ? x - y : y - x) || a.id.localeCompare(b.id);
  });
}

const csvCell = (value: unknown) => {
  let text = value == null ? "" : String(value);
  if (typeof value === "string" && /^[=+\-@\t\r]/.test(text)) text = `'${text}`;
  return `"${text.replaceAll('"', '""')}"`;
};
export function sdpCsv(rows: readonly SdpEntity[], metrics: readonly SdpMetric[], mode: SdpMode, shots?: SdpMetric): string {
  const sourceRows = rows.flatMap(row => row.rows);
  const label = (m: SdpMetric) => `${metricSourceLabel(m, sourceRows)} ${m.label}${m.aggregation === "mean" ? " [per-match mean]" : mode === "per_match" ? " [average per match]" : mode === "per_appearance" ? " [average per appearance; FPL minutes > 0]" : mode === "per90" ? " [per 90 actual minutes]" : ""}${m.verified_semantics ? "" : ` [provider observation; not independently reconciled; ${m.provider_field ?? m.key}]`}`;
  const header = ["Name", "Stable identity", "Clubs in selected scope", "Season", "First kickoff", "Last kickoff", "Match rows", "Display mode", ...metrics.flatMap(m => [label(m), ...shots && isShotBreakdown(m) ? [`SDP ${m.label} [% of all shots; matched totals]`] : [], `${label(m)} displayed ${mode === "per_appearance" ? "appearances" : "matches"}`, `${label(m)} display provenance`])];
  const records = rows.map(row => [row.name, row.id, row.clubs, row.rows[0]?.season, row.rows[0]?.kickoff_time, row.rows.at(-1)?.kickoff_time, row.rows.length, mode, ...metrics.flatMap(m => { const value = metricValue(row.rows, m, mode); const corrections = metricCorrections(row.rows, m); const assumptions = metricAssumptions(row.rows, m); return [value.value, ...shots && isShotBreakdown(m) ? [shotShare(row.rows, m, shots)] : [], mode === "per_appearance" && row.rows.some(r => !finite(r.minutes_fpl)) ? "unknown appearances (missing FPL minutes)" : `${value.measured}/${value.matches}${assumptions.length ? ` (${assumptions.length} assumed zero)` : ""}`, [...value.value === null && m.provider_field === null && m.description ? [m.description] : [], ...corrections.map(correctionDescription), ...assumptions.map(assumptionDescription), ...metricSupplements(row.rows, m).map(supplementDescription), ...goalPatternDescriptions(row.rows, m)].join(" | ")]; })]);
  return [header, ...records].map(row => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}
