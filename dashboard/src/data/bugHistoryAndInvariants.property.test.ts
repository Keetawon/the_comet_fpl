import { afterEach, describe, expect, it, vi } from "vitest";
import { parseSdpStats, loadSdpStats } from "./sdpStats";
import { parseRestSummary, loadRestSummary, type RestSummary } from "./restSummary";
import { resolveDataUrl } from "./publicData";
import { selectSdpEntities, shotShare, metricValue } from "@/lib/sdpStats";
import {
  APPEARANCE_DEFAULT_SWITCHED_AT,
  accuracyComponentLabel,
  accuracyRunRole,
} from "@/lib/forecastAccuracyRuns";
import { sdpFixture } from "@/test/sdpFixture";

/** Deterministic PRNG (mulberry32) for reproducible property-based fuzzing. */
function makeRng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function round6(x: number): number {
  return Number(x.toFixed(6));
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.resetModules();
});

// =============================================================================
// MISSION [3]: Historical Bug Fixes Turned Into Property-Based Tests
// =============================================================================

describe("Mission [3] — Historical bug regressions as property-based tests", () => {
  it("Property 1 (commit bfb8ace): player_horizons wire monotonicity holds in exact 1e-6 micro-units", async () => {
    const rng = makeRng(20261228);
    for (let trial = 0; trial < 80; trial += 1) {
      vi.resetModules();
      vi.stubEnv("VITE_PUBLIC_DATA_POINTER", "");
      // Generate valid monotone cumulative probabilities with exact 6-decimal rounding.
      const nGws = 3 + Math.floor(rng() * 4);
      let xp = 0;
      let pLe2 = 0.9 + rng() * 0.1;
      let pGe2 = Math.max(1 - pLe2, rng() * 0.25 + (1 - pLe2));
      pGe2 = Math.min(1, pGe2);
      let pGe4 = pGe2 * rng();
      let pGe6 = pGe4 * rng();
      let pGe10 = pGe6 * rng();
      let pGe15 = pGe10 * rng();

      const horizons: number[][] = [];
      for (let g = 1; g <= nGws; g += 1) {
        xp = round6(xp + rng() * 5);
        pLe2 = round6(pLe2 * (0.6 + rng() * 0.4));
        const minGe2 = Math.max(pGe2, 1 - pLe2);
        pGe2 = round6(Math.min(1, minGe2 + (1 - minGe2) * rng() * 0.5));
        pGe4 = round6(Math.min(pGe2, pGe4 + (pGe2 - pGe4) * rng() * 0.5));
        pGe6 = round6(Math.min(pGe4, pGe6 + (pGe4 - pGe6) * rng() * 0.5));
        pGe10 = round6(Math.min(pGe6, pGe10 + (pGe6 - pGe10) * rng() * 0.5));
        pGe15 = round6(Math.min(pGe10, pGe15 + (pGe10 - pGe15) * rng() * 0.5));
        horizons.push([g, xp, pLe2, pGe2, pGe4, pGe6, pGe10, pGe15]);
      }

      const payload = {
        schema: "fpl.dashboard-player-horizons",
        json_schema_version: 9,
        semantics: {
          grain: ["run_id", "season", "code", "gw_to"],
          cumulative_from: "dim_forecast_run.gw_from",
          distribution_combination: "independent-gameweek-convolution-v1",
          availability: "raw-model-distribution-unadjusted",
          thresholds: { p_le: [2], p_ge: [2, 4, 6, 10, 15] },
          value_decimal_places: 6,
          probability_boundary_policy: "preserve-exact-zero-one-v1",
        },
        horizon_fields: ["gw_to", "xp", "p_le_2", "p_ge_2", "p_ge_4", "p_ge_6", "p_ge_10", "p_ge_15"],
        players: [{ run_id: `run-${trial}`, season: "2026-27", code: 100 + trial, horizons }],
      };

      // Valid monotone payload MUST pass (including exact 1-micro-unit boundary tolerance).
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(payload), { status: 200 })));
      const { loadPlayerHorizons } = await import("./load");
      const loaded = await loadPlayerHorizons();
      expect(loaded.players).toHaveLength(1);

      // Corrupting by >= 2 micro-units MUST fail closed.
      if (horizons.length >= 2 && horizons[0][1] > 0.00001) {
        vi.resetModules();
        const broken = structuredClone(payload);
        broken.players[0].horizons[1][1] = round6(Math.max(0, broken.players[0].horizons[0][1] - 0.000005));
        vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(broken), { status: 200 })));
        const { loadPlayerHorizons: loadBroken } = await import("./load");
        await expect(loadBroken()).rejects.toThrow(/not ordered/);
      }
    }
  });

  it("Property 2 (2026-11-21 era switch): vintage role classification is timezone-invariant around APPEARANCE_DEFAULT_SWITCHED_AT", () => {
    const switchMs = Date.parse(APPEARANCE_DEFAULT_SWITCHED_AT);
    const rng = makeRng(20261121);
    const offsets = [
      { label: "Z", mins: 0 },
      { label: "+07:00", mins: 420 },
      { label: "-05:00", mins: -300 },
      { label: "+01:00", mins: 60 },
    ];
    for (let i = 0; i < 200; i += 1) {
      // Sample deltas from -30 days to +30 days, including exact boundary -1s, 0s, +1s
      const deltaSec = i < 3 ? i - 1 : Math.floor((rng() - 0.5) * 60 * 86400);
      const instantMs = switchMs + deltaSec * 1000;
      const expectedEra = instantMs < switchMs ? "seasonal" : "rostered_decay";
      const wrongEra = expectedEra === "seasonal" ? "rostered_decay" : "seasonal";

      for (const off of offsets) {
        const local = new Date(instantMs + off.mins * 60_000);
        const iso = local.toISOString().replace("Z", off.label);
        expect(
          accuracyRunRole(
            { attacking_mode: "v3", assists_mode: "coupled", appearance_mode: expectedEra },
            iso,
          ),
        ).toBe("prospective_default");
        expect(
          accuracyRunRole(
            { attacking_mode: "v3", assists_mode: "coupled", appearance_mode: wrongEra },
            iso,
          ),
        ).toBe("recorded_sensitivity");
        expect(
          accuracyRunRole(
            { attacking_mode: "v1", assists_mode: "v1", appearance_mode: expectedEra },
            iso,
          ),
        ).toBe("diagnostic_comparator");
        // Incumbent shadow always wins regardless of era
        expect(
          accuracyRunRole(
            {
              attacking_mode: "v3",
              assists_mode: "coupled",
              appearance_mode: expectedEra,
              forecast_role: "shadow_incumbent",
            },
            iso,
          ),
        ).toBe("incumbent_shadow");
      }
    }
  });

  it("Property 3 (2026-11-28 SDP health repair): corroborated zero-SOT never mutates raw NULL and always rejects backdated/asymmetric proofs", () => {
    const rng = makeRng(20261128);
    for (let trial = 0; trial < 50; trial += 1) {
      const data = sdpFixture();
      data.json_schema_version = 5;
      data.as_of = "2026-11-29T06:00:00+00:00";
      data.metrics.forEach((m) => { m.omitted_zero_display = false; });
      data.team_matches.forEach((r) => {
        r.display_assumptions = {};
        r.dashboard_status = "PROVIDER_VALID";
      });
      const direct = data.team_matches[0];
      direct.status = "UNAVAILABLE";
      direct.dashboard_status = "CORROBORATED_VALID";
      direct.provider_match_id = 1000 + trial;
      direct.sdp.shots_on_target = null;
      Object.assign(direct.sdp, {
        shots_inside_box: Math.floor(rng() * 10),
        touches_in_opposition_box: Math.floor(rng() * 30),
        passes: 200 + Math.floor(rng() * 300),
        accurate_passes: 150 + Math.floor(rng() * 200),
      });
      const shared = {
        correction_id: `auto-sot-${trial}`,
        value: 0 as const,
        evidence_class: "auto_corroborated_zero_display_correction" as const,
        policy_recorded_at: "2026-11-28T06:00:00+00:00",
        source_known_at: direct.known_at,
        provider_match_id: direct.provider_match_id,
        provider_field: "ontargetScoringAtt" as const,
        provider_field_state: "omitted" as const,
        raw_payload_sha256: "f".repeat(64),
        corroboration: "shot_partition_and_zero_goals_v1" as const,
        subject_team_code: direct.team_code,
      };
      direct.display_corrections = { shots_on_target: { ...shared, relation: "direct" } };
      data.team_matches.push({
        ...direct,
        team_code: direct.opponent_team_code,
        team_name: direct.opponent_name,
        team_short_name: direct.opponent_short_name,
        opponent_team_code: direct.team_code,
        opponent_name: direct.team_name,
        opponent_short_name: direct.team_short_name,
        was_home: !direct.was_home,
        sdp: { ...direct.sdp, shots_on_target: 3, shots_on_target_allowed: null },
        display_corrections: { shots_on_target_allowed: { ...shared, relation: "opponent_mirror" } },
      });

      // Valid pair passes & keeps raw NULL
      const parsed = parseSdpStats(data);
      expect(parsed.team_matches[0].sdp.shots_on_target).toBeNull();

      // Replacing raw NULL with explicit 0 MUST fail closed
      const mutatedZero = structuredClone(data);
      mutatedZero.team_matches[0].sdp.shots_on_target = 0;
      expect(() => parseSdpStats(mutatedZero)).toThrow();

      // Dropping opponent mirror MUST fail closed
      const asymmetric = structuredClone(data);
      asymmetric.team_matches.at(-1)!.display_corrections = {};
      expect(() => parseSdpStats(asymmetric)).toThrow();

      // Backdating as_of before 2026-11-28T06:00:00Z MUST fail closed
      const backdated = structuredClone(data);
      backdated.as_of = "2026-11-28T05:59:59+00:00";
      expect(() => parseSdpStats(backdated)).toThrow();
    }
  });

  it("Property 4 (SDP O(N) selector & ratio bounds): selectSdpEntities preserves strict kickoff order and shotShare stays in [0, 100]", () => {
    const rng = makeRng(424242);
    const base = sdpFixture();
    const shotsMetric = base.metrics.find((m) => m.key === "shots")!;
    const sotMetric = {
      ...shotsMetric,
      key: "shots_on_target",
      label: "Shots on target",
    };

    for (let trial = 0; trial < 50; trial += 1) {
      const nMatches = 4 + Math.floor(rng() * 12);
      const rows = [];
      for (let m = 0; m < nMatches; m += 1) {
        const shots = Math.floor(rng() * 25);
        const sot = Math.floor(rng() * (shots + 1));
        const day = 1 + Math.floor(rng() * 28);
        const month = 8 + Math.floor(rng() * 4);
        const dayStr = String(day).padStart(2, "0");
        const monStr = String(month).padStart(2, "0");
        rows.push({
          ...base.team_matches[0],
          fixture: 100 + m,
          gw: 1 + (m % 15),
          kickoff_time: `2026-${monStr}-${dayStr}T15:00:00Z`,
          team_code: m % 2 === 0 ? 3 : 14,
          opponent_team_code: m % 2 === 0 ? 14 : 3,
          was_home: m % 2 === 0,
          sdp: { ...base.team_matches[0].sdp, shots, shots_on_target: sot },
        });
      }
      // Shuffle input order randomly
      rows.sort(() => rng() - 0.5);
      const entities = selectSdpEntities(rows, "team", {
        season: "2026-27",
        from: 1,
        to: 38,
        team: "all",
        venue: "all",
        recent: "all",
        search: "",
        position: "all",
        minMinutes: 0,
      });
      const totalSelectedRows = entities.reduce((sum, e) => sum + e.rows.length, 0);
      expect(totalSelectedRows).toBe(nMatches);
      for (const entity of entities) {
        for (let i = 1; i < entity.rows.length; i += 1) {
          const prev = Date.parse(entity.rows[i - 1].kickoff_time);
          const cur = Date.parse(entity.rows[i].kickoff_time);
          expect(cur > prev || (cur === prev && entity.rows[i].fixture >= entity.rows[i - 1].fixture)).toBe(true);
        }
        const share = shotShare(entity.rows, sotMetric, shotsMetric);
        if (share !== null) {
          expect(share).toBeGreaterThanOrEqual(0);
          expect(share).toBeLessThanOrEqual(100);
        }
        const mv = metricValue(entity.rows, shotsMetric, "total");
        expect(mv.value).toBeGreaterThanOrEqual(0);
      }
    }
  });

  it("Property 5 (Session cache safety & error eviction): warm calls hit cache (1 fetch), errors evict cleanly", async () => {
    vi.stubEnv("VITE_PUBLIC_DATA_POINTER", "");
    const good = sdpFixture();
    let attempt = 0;
    const fetcher = vi.fn(async () => {
      attempt += 1;
      if (attempt === 1) return new Response("unavailable", { status: 503 });
      return new Response(JSON.stringify(good), { status: 200 });
    });
    vi.stubGlobal("fetch", fetcher);

    // 1st attempt fails -> must be evicted
    await expect(loadSdpStats()).rejects.toThrow();
    // 2nd attempt succeeds -> cached
    const first = await loadSdpStats();
    // 3rd–5th calls hit cache -> zero extra network fetches
    const second = await loadSdpStats();
    const third = await loadSdpStats();
    expect(second).toBe(first);
    expect(third).toBe(first);
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
});

// =============================================================================
// MISSION [4]: Executable Counterexamples to Implicit Invariants
// =============================================================================

describe("Mission [4] — Executable counterexamples for discovered implicit invariant gaps", () => {
  it("Counterexample 1: forecastAccuracyRuns shares identical role & label across different appearance.prior_rule semantics (violating AGENTS.md)", () => {
    const createdAt = "2026-12-01T10:00:00Z";
    const withMin5 = {
      attacking_mode: "v3",
      assists_mode: "coupled",
      appearance_mode: "rostered_decay",
      "appearance.prior_rule": "min5_apps_v1",
    };
    const withoutMin5 = {
      attacking_mode: "v3",
      assists_mode: "coupled",
      appearance_mode: "rostered_decay",
      "appearance.prior_rule": "none",
    };
    // WITNESS: Both receive identical role AND identical component label despite opposite prior_rule!
    expect(accuracyRunRole(withMin5, createdAt)).toBe(accuracyRunRole(withoutMin5, createdAt));
    expect(accuracyComponentLabel(withMin5)).toBe(accuracyComponentLabel(withoutMin5));
  });

  it("Counterexample 2: parseSdpStats accepts truncated arrays that contradict declared coverage counts", () => {
    const truncated = sdpFixture();
    truncated.coverage.team_matches = 4140;
    truncated.coverage.player_matches = 11327;
    truncated.team_matches = [];
    truncated.player_matches = [];
    // WITNESS: Claims 15,467 rows in coverage while shipping 0 rows, yet parseSdpStats accepts it!
    const parsed = parseSdpStats(truncated);
    expect(parsed.coverage.team_matches).toBe(4140);
    expect(parsed.team_matches).toHaveLength(0);
  });

  it("Counterexample 3: parseRestSummary accepts inverted kickoff timestamps & contradictory midweek_load='unknown'", () => {
    const counterexample: RestSummary = {
      schema_version: 1,
      semantics: "descriptive_observed_rest_not_forecast",
      season: "2026-27",
      as_of: "2026-12-28T10:00:00Z",
      window_hours: 120,
      midweek_definition: "Tuesday_through_Thursday_UTC",
      duration_definition: "nominal_period_clock_intervals_v1_not_fpl_minutes",
      promotion_permitted: false,
      players: [
        {
          code: 12345,
          team_code: 3,
          verdict: "midweek_played",
          last_appearance: {
            competition_id: 8,
            competition_name: "Premier League",
            provider_match_id: 999,
            kickoff: "2026-12-27T15:00:00Z", // AFTER next_fixture.kickoff!
            opponent_name: "Chelsea",
            nominal_minutes: 90,
          },
          next_fixture: {
            gw: 18,
            fixture_id: 180,
            kickoff: "2020-01-01T15:00:00Z", // 6 years BEFORE last_appearance!
            opponent_name: "Arsenal",
            was_home: true,
          },
          rest_hours: 999999, // Completely fabricated rest_hours!
          rest_days: 9999,
          midweek_appearances: 1,
          midweek_nominal_minutes: 90, // Known 90 minutes...
          midweek_fixtures: 1,
          midweek_load: "unknown", // ...yet contradicts with "unknown" instead of "heavy"!
          international_window_overlap: false,
          unknown_reasons: [],
        },
      ],
    };
    // WITNESS: parseRestSummary accepts both the inverted dates and the contradictory midweek_load!
    const parsed = parseRestSummary(counterexample);
    expect(parsed.players[0].rest_hours).toBe(999999);
    expect(parsed.players[0].midweek_load).toBe("unknown");
  });

  it("Counterexample 4: publicData PAYLOAD_LIMITS omits sdp/sdp_stats.json, allowing 32 MB+ payloads past the mobile guard", async () => {
    vi.resetModules();
    const pointerUrl = "https://data.thecometfpl.com/current.json";
    vi.stubEnv("VITE_PUBLIC_DATA_POINTER", pointerUrl);
    const pointer = {
      schema: "fpl.public-dashboard-current",
      schema_version: 1,
      generation_sha256: "a".repeat(64),
      base_path: `generations/${"a".repeat(64)}`,
      published_at: "2026-12-28T04:44:46Z",
      files: {
        "data/players.json": { sha256: "b".repeat(64), size_bytes: 16_000_000 }, // > 15 MB limit -> REJECTED
        "sdp/sdp_stats.json": { sha256: "c".repeat(64), size_bytes: 100_000_000 }, // 100 MB -> ACCEPTED!
      },
    };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(pointer), { status: 200 })));
    const { resolveDataUrl: resolveFresh } = await import("./publicData");
    await expect(resolveFresh("data/players.json")).rejects.toThrow(/mobile size limit/);
    // WITNESS: 100 MB sdp_stats.json bypasses mobile size guard completely!
    const allowedUrl = await resolveFresh("sdp/sdp_stats.json");
    expect(allowedUrl).toContain("sdp/sdp_stats.json");
  });

  it("Counterexample 5: loadPlayerForecastVsActual accepts inconsistent pending/missing/legacy coverage partition sums", async () => {
    vi.resetModules();
    vi.stubEnv("VITE_PUBLIC_DATA_POINTER", "");
    const brokenCoverage = {
      schema: "fpl.dashboard-player-forecast-vs-actual",
      json_schema_version: 9,
      semantics: { basis: "raw" },
      has_outcomes: false,
      runs: [
        {
          run_id: "r1",
          as_of: "2026-12-28T00:00:00Z",
          created_at: "2026-12-28T00:00:00Z",
          season: "2026-27",
          gw_from: 18,
          gw_to: 22,
          status: "PENDING",
          component_modes: null,
          coverage: {
            forecast_rows: 10,
            pending_rows: 999999, // Impossible: exceeds forecast_rows!
            final_eligible_rows: 10,
            missing_outcome_rows: 50000, // Impossible: exceeds final_eligible_rows!
            legacy_unavailable_rows: 50000,
            scored_rows: 0,
            distribution_scored_rows: 0,
          },
          overall: {
            rows: 0, distribution_rows: 0, forecast_total: null, actual_total: null,
            forecast_mean: null, actual_mean: null, bias: null, mae: null, rmse: null, crps: null,
          },
          by_position: [],
          by_gw: [],
          by_team: [],
          calibration: [],
          observations: [],
        },
      ],
    };
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("manifest.json")) return new Response("{}", { status: 404 });
      return new Response(JSON.stringify(brokenCoverage), { status: 200 });
    }));
    const { loadPlayerForecastVsActual } = await import("./load");
    // WITNESS: pending_rows=999999 > forecast_rows=10 passes validation!
    const loaded = await loadPlayerForecastVsActual();
    expect(loaded.runs[0].coverage.pending_rows).toBe(999999);
  });
});

// Keep loadRestSummary imported & exercised for cache verification
describe("RestSummary session cache property", () => {
  it("caches validated rest summary per (fetch, url) and evicts on error", async () => {
    vi.stubEnv("VITE_PUBLIC_DATA_POINTER", "");
    const valid: RestSummary = {
      schema_version: 1,
      semantics: "descriptive_observed_rest_not_forecast",
      season: "2026-27",
      as_of: "2026-12-28T10:00:00Z",
      window_hours: 120,
      midweek_definition: "Tuesday_through_Thursday_UTC",
      duration_definition: "nominal_period_clock_intervals_v1_not_fpl_minutes",
      promotion_permitted: false,
      players: [],
    };
    let calls = 0;
    const fetcher = vi.fn(async () => {
      calls += 1;
      if (calls === 1) return new Response("{}", { status: 500 });
      return new Response(JSON.stringify(valid), { status: 200 });
    });
    vi.stubGlobal("fetch", fetcher);
    await expect(loadRestSummary()).rejects.toThrow();
    const a = await loadRestSummary();
    const b = await loadRestSummary();
    expect(a).toBe(b);
    expect(fetcher).toHaveBeenCalledTimes(2);
    // Keep resolveDataUrl exercised cleanly
    expect(await resolveDataUrl("sdp/rest_summary.json")).toContain("rest_summary.json");
  });
});
