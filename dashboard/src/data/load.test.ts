// The static read-model boundary fails closed: schema v9, cumulative-horizon semantics,
// and explicit plan ownership are
// required before any page can render optimizer plans.

import { afterEach, describe, expect, it, vi } from "vitest";
import sample from "@/data/sampleNextGw.json";
import fixtureSample from "@/data/sampleFixtureMatrix.json";
import horizonsSample from "@/data/samplePlayerHorizons.json";
import playerActualsSample from "@/data/samplePlayerActuals.json";
import playerProvisionalActualsSample from "@/data/samplePlayerProvisionalActuals.json";
import playerAccuracySample from "@/data/samplePlayerForecastVsActual.json";
import playersSample from "@/data/samplePlayers.json";
import optimizerAuditSample from "@/data/sampleOptimizerAudit.json";
import summarySample from "@/data/sampleSummary.json";
import teamAccuracySample from "@/data/sampleTeamForecastVsActual.json";
import teamActualsSample from "@/data/sampleTeamActuals.json";
import teamProvisionalActualsSample from "@/data/sampleTeamProvisionalActuals.json";

async function loadPayload(payload: unknown) {
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => payload,
    })),
  );
  const { loadNextGw } = await import("./load");
  return loadNextGw();
}

async function loadHorizonsPayload(payload: unknown) {
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => payload,
    })),
  );
  const { loadPlayerHorizons } = await import("./load");
  return loadPlayerHorizons();
}

async function loadPlayersPayload(payload: unknown, manifest?: unknown) {
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string | URL | Request) => {
      const url = String(input);
      return url.endsWith("/manifest.json")
        ? { ok: manifest != null, status: manifest == null ? 404 : 200, json: async () => manifest }
        : { ok: true, status: 200, json: async () => payload };
    }),
  );
  const { loadPlayers } = await import("./load");
  return loadPlayers();
}

async function loadPlayerActualsPayload(payload: unknown) {
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, status: 200, json: async () => payload })),
  );
  const { loadPlayerActuals } = await import("./load");
  return loadPlayerActuals();
}

async function loadTeamActualsPayload(payload: unknown) {
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, status: 200, json: async () => payload })),
  );
  const { loadTeamActuals } = await import("./load");
  return loadTeamActuals();
}

async function loadPlayerProvisionalActualsPayload(payload: unknown) {
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, status: 200, json: async () => payload })),
  );
  const { loadPlayerProvisionalActuals } = await import("./load");
  return loadPlayerProvisionalActuals();
}

async function loadTeamProvisionalActualsPayload(payload: unknown) {
  vi.resetModules();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: true, status: 200, json: async () => payload })),
  );
  const { loadTeamProvisionalActuals } = await import("./load");
  return loadTeamProvisionalActuals();
}

function decodedHorizonsSample() {
  return {
    ...horizonsSample,
    players: horizonsSample.players.map((player) => ({
      ...player,
      horizons: player.horizons.map(
        ([gw_to, xp, p_le_2, p_ge_2, p_ge_4, p_ge_6, p_ge_10, p_ge_15]) => ({
          gw_to,
          xp,
          p_le_2,
          p_ge_2,
          p_ge_4,
          p_ge_6,
          p_ge_10,
          p_ge_15,
        }),
      ),
    })),
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("published whole-gameweek goal involvement", () => {
  function payload() {
    return {
      ...structuredClone(playersSample),
      players: [{
        ...structuredClone(playersSample.players[0]),
        goal_involvement: {
          schema_version: 1,
          threshold: 2,
          model: "component_baseline",
          semantics: "whole_gameweek_probability_and_mean_next_5",
          gameweeks: [0.2, 0, 0.3, 0.1, 0.4].map((p, i) => ({
            gw: i + 1, probability_ge_2: p, mean_next_5: i === 0 ? 0.2 : null,
          })),
        },
      }],
    };
  }

  it("loads published values including a true blank, while legacy vintages remain usable", async () => {
    const data = payload();
    expect((await loadPlayersPayload(data)).players[0].goal_involvement)
      .toEqual(data.players[0].goal_involvement);
    expect((await loadPlayersPayload(playersSample)).players[0].goal_involvement).toBeUndefined();
  });

  it.each([-0.01, 1.01, Number.NaN, Number.POSITIVE_INFINITY])(
    "rejects invalid event probability %s", async (value) => {
      const data = payload();
      data.players[0].goal_involvement.gameweeks[0].probability_ge_2 = value;
      await expect(loadPlayersPayload(data)).rejects.toThrow("must be a probability");
    },
  );

  it("binds a new event block to its exact manifest model and horizon", async () => {
    const data = payload();
    const run = {
      run_id: data.players[0].run_id, season: data.players[0].season,
      gw_from: 1, gw_to: 5, horizon_gameweeks: 5,
      goal_involvement_model: "component_baseline",
    };
    const manifest = {
      schema: "fpl.dashboard-read-models", json_schema_version: 9,
      content_sha256: "a".repeat(64), runs: [run],
    };
    expect((await loadPlayersPayload(data, manifest)).players[0].goal_involvement)
      .toEqual(data.players[0].goal_involvement);
    const missing = { ...data, players: [{ ...data.players[0], goal_involvement: null }] };
    await expect(loadPlayersPayload(missing, manifest)).rejects.toThrow("lost its published");
    await expect(loadPlayersPayload(data, { ...manifest, runs: [{ ...run, gw_from: 2 }] }))
      .rejects.toThrow("differs from its forecast");
    await expect(loadPlayersPayload(data, {
      ...manifest, runs: [{ ...run, goal_involvement_model: "trained_event" }],
    })).rejects.toThrow("differs from its forecast");
  });

  it.each(["duplicate", "gap", "shortened", "missing_mean", "wrong_threshold"])(
    "rejects %s event coverage", async (defect) => {
      const data = payload();
      const event = data.players[0].goal_involvement;
      if (defect === "duplicate") event.gameweeks[1].gw = 1;
      if (defect === "gap") event.gameweeks[1].gw = 3;
      if (defect === "shortened") event.gameweeks.pop();
      if (defect === "missing_mean") event.gameweeks[0].mean_next_5 = null;
      if (defect === "wrong_threshold") event.threshold = 1;
      await expect(loadPlayersPayload(data)).rejects.toThrow(/goal_involvement/);
    },
  );
});

describe("atomic schema-v9 generation", () => {
  it("loads every current sample envelope and shares its genuine manifest provenance", async () => {
    vi.resetModules();
    const manifest = {
      schema: "fpl.dashboard-read-models",
      json_schema_version: 9,
      generated_at: "2026-08-26T00:00:00Z",
      ease_index_formula_version: "fixture-ease-v1",
      run_ids: [],
      runs: [],
      source: {},
      files: {},
      content_sha256: "a".repeat(64),
    };
    const payloads: Record<string, unknown> = {
      "manifest.json": manifest,
      "fixture_matrix.json": fixtureSample,
      "players.json": playersSample,
      "player_actuals.json": playerActualsSample,
      "team_actuals.json": teamActualsSample,
      "player_provisional_actuals.json": playerProvisionalActualsSample,
      "team_provisional_actuals.json": teamProvisionalActualsSample,
      "player_horizons.json": horizonsSample,
      "next_gw.json": sample,
      "summary.json": summarySample,
      "optimizer_audit.json": optimizerAuditSample,
      "player_forecast_vs_actual.json": playerAccuracySample,
      "team_forecast_vs_actual.json": teamAccuracySample,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string | URL | Request) => {
        const filename = String(input).split("/").at(-1) ?? "";
        const payload = payloads[filename];
        return payload == null
          ? { ok: false, status: 404, json: async () => ({}) }
          : { ok: true, status: 200, json: async () => payload };
      }),
    );
    const loaders = await import("./load");
    const [manifestResult, fixture, players, actuals, teamActuals, playerProvisional, teamProvisional, horizons, nextGw, summary, audit, playerAccuracy, teamAccuracy] =
      await Promise.all([
        loaders.loadDashboardManifest(),
        loaders.loadFixtureMatrix(),
        loaders.loadPlayers(),
        loaders.loadPlayerActuals(),
        loaders.loadTeamActuals(),
        loaders.loadPlayerProvisionalActuals(),
        loaders.loadTeamProvisionalActuals(),
        loaders.loadPlayerHorizons(),
        loaders.loadNextGw(),
        loaders.loadSummary(),
        loaders.loadOptimizerAudit(),
        loaders.loadPlayerForecastVsActual(),
        loaders.loadTeamForecastVsActual(),
      ]);

    expect(manifestResult?.json_schema_version).toBe(9);
    expect(fixture.manifest?.content_sha256).toBe(manifest.content_sha256);
    expect(players.manifest?.content_sha256).toBe(manifest.content_sha256);
    expect(actuals.players).toEqual(playerActualsSample.players);
    expect(teamActuals.teams).toEqual(teamActualsSample.teams);
    expect(playerProvisional.players).toEqual(playerProvisionalActualsSample.players);
    expect(teamProvisional.teams).toEqual(teamProvisionalActualsSample.teams);
    expect(horizons.json_schema_version).toBe(9);
    expect(nextGw.plans).toEqual(sample.plans);
    expect(summary).toMatchObject({ json_schema_version: 9 });
    expect(audit).toMatchObject({ plans: optimizerAuditSample.plans });
    expect(playerAccuracy.manifest?.content_sha256).toBe(manifest.content_sha256);
    expect(teamAccuracy.manifest?.content_sha256).toBe(manifest.content_sha256);
  });

  it("does not expose a stale schema-v5 manifest as publication provenance", async () => {
    vi.resetModules();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        json: async () => ({
          schema: "fpl.dashboard-read-models",
          json_schema_version: 5,
          content_sha256: "a".repeat(64),
          runs: [],
        }),
      })),
    );
    const { loadDashboardManifest } = await import("./load");
    await expect(loadDashboardManifest()).resolves.toBeNull();
  });
});

describe("loadNextGw schema boundary", () => {
  it("accepts the current schema-v9 read model", async () => {
    await expect(loadPayload(sample)).resolves.toEqual({ plans: sample.plans });
  });

  it("rejects stale schema v5 even when architecture fields are present", async () => {
    const stale = { ...sample, json_schema_version: 5 };
    await expect(loadPayload(stale)).rejects.toThrow(
      /expected fpl.dashboard-next-gw version 9/,
    );
  });

  it("rejects a schema-v9 plan with missing ownership instead of inferring from V3", async () => {
    const missingKind = JSON.parse(JSON.stringify(sample)) as {
      json_schema_version: number;
      plans: { plan_kind?: string }[];
    };
    delete missingKind.plans[0].plan_kind;

    await expect(loadPayload(missingKind)).rejects.toThrow(
      /has no valid plan_kind; ownership is never inferred/,
    );
  });
});

describe("shared schema-v9 envelope", () => {
  const currentPrice = {
    source: "FPL", season: playersSample.players[0].season, code: playersSample.players[0].code,
    now_cost: 49, captured_at: "2026-09-17T13:40:49Z", capture_id: "latest",
    source_sha256: "b".repeat(64), semantics: "current_reported_not_forecast",
  };
  it("loads current price independently of the frozen price and keeps null explicit", async () => {
    for (const current_price of [currentPrice, { ...currentPrice, now_cost: null }, null]) {
      const record = { ...playersSample.players[0], now_cost: 48, current_price };
      const loaded = await loadPlayersPayload({ ...playersSample, players: [record] });
      expect(loaded.players[0]).toEqual(record);
      expect(loaded.players[0].now_cost).toBe(48);
    }
  });
  it.each([
    { source: "other" }, { season: "wrong" }, { code: -1 }, { semantics: "forecast" },
    { now_cost: undefined }, { now_cost: 0 }, { now_cost: -1 }, { now_cost: 49.5 },
    { now_cost: "49" }, { now_cost: true }, { captured_at: "yesterday" },
    { capture_id: "" }, { source_sha256: "invalid" },
  ])("rejects malformed current price: %j", async patch => {
    await expect(loadPlayersPayload({ ...playersSample, players: [{
      ...playersSample.players[0], current_price: { ...currentPrice, ...patch },
    }] })).rejects.toThrow(/current_price/);
  });

  const reported = {
    source: "FPL", season: playersSample.players[0].season, code: playersSample.players[0].code,
    status: "d", chance_of_playing_next_round: 75, news: "Unspecified injury", news_added: null,
    captured_at: "2026-09-17T06:34:00Z", capture_id: "latest", source_sha256: "a".repeat(64),
    next_gw: 5, semantics: "current_reported_not_forecast",
  };

  it("loads a current report separately from frozen forecast values and preserves explicit unknowns", async () => {
    for (const current_availability of [reported, { ...reported, status: "x" }, null]) {
      const payload = { ...playersSample, players: playersSample.players.map(player => ({
        ...player, current_availability: current_availability == null ? null : { ...current_availability, code: player.code },
      })) };
      const before = JSON.stringify(payload);
      const loaded = await loadPlayersPayload(payload);
      expect(loaded.players).toEqual(payload.players);
      expect(loaded.players[0].fixtures).toEqual(playersSample.players[0].fixtures);
      expect(loaded.players[0].availability_status).toBe(playersSample.players[0].availability_status);
      expect(JSON.stringify(payload)).toBe(before);
    }
  });

  it.each([
    { source: "other" }, { semantics: "forecast" }, { season: "2025-26" }, { code: -1 },
    { chance_of_playing_next_round: -1 }, { chance_of_playing_next_round: 101 },
    { chance_of_playing_next_round: 50.5 }, { chance_of_playing_next_round: "75" },
    { chance_of_playing_next_round: undefined }, { status: undefined }, { status: "unrecognized" }, { news: {} },
    { captured_at: "2026-09-17T06:34:00" }, { captured_at: "2026-02-30T06:34:00Z" },
    { news_added: "yesterday" }, { capture_id: "" }, { source_sha256: "invalid" },
    { next_gw: 0 }, { next_gw: 39 }, { next_gw: undefined },
  ])("rejects malformed current reporting evidence: %j", async patch => {
    await expect(loadPlayersPayload({ ...playersSample, players: [{
      ...playersSample.players[0], current_availability: { ...reported, ...patch },
    }] })).rejects.toThrow(/current_availability/);
  });

  it("accepts current players and rejects a mixed stale generation", async () => {
    await expect(loadPlayersPayload(playersSample)).resolves.toMatchObject({
      players: playersSample.players,
      manifest: null,
    });
    await expect(
      loadPlayersPayload({ ...playersSample, json_schema_version: 5 }),
    ).rejects.toThrow(/expected fpl.dashboard-players version 9/);
  });

  it("requires explicit player cold-start provenance", async () => {
    const malformed = JSON.parse(JSON.stringify(playersSample)) as typeof playersSample;
    delete (malformed.players[0] as Partial<(typeof malformed.players)[number]>).cold_start_player;
    await expect(loadPlayersPayload(malformed)).rejects.toThrow(
      /cold-start provenance flag/,
    );
  });
});

describe("loadPlayerActuals normalized history boundary", () => {
  it("accepts required fixture-time club, opponent, venue, and timezone-aware kickoff identity", async () => {
    await expect(loadPlayerActualsPayload(playerActualsSample)).resolves.toEqual(
      playerActualsSample,
    );

    const withZuluKickoff = JSON.parse(JSON.stringify(playerActualsSample)) as unknown as {
      players: Array<{ actuals: Array<Record<string, unknown>> }>;
    };
    withZuluKickoff.players[0].actuals[0].kickoff_time = "2026-05-24T15:00:00Z";
    await expect(loadPlayerActualsPayload(withZuluKickoff)).resolves.toEqual(withZuluKickoff);
  });

  it("rejects null, naive, or invalid player-actual kickoff datetimes", async () => {
    for (const kickoff of [
      null,
      "2026-05-24T15:00:00",
      "not-an-iso-datetime+00:00",
      "2026-02-30T15:00:00Z",
    ]) {
      const malformed = JSON.parse(JSON.stringify(playerActualsSample)) as unknown as {
        players: Array<{ actuals: Array<Record<string, unknown>> }>;
      };
      malformed.players[0].actuals[0].kickoff_time = kickoff;
      await expect(loadPlayerActualsPayload(malformed)).rejects.toThrow(
        /invalid .*\.kickoff_time/,
      );
    }
  });

  it("rejects stale or incomplete player match identity", async () => {
    await expect(
      loadPlayerActualsPayload({ ...playerActualsSample, json_schema_version: 8 }),
    ).rejects.toThrow(/expected fpl.dashboard-player-actuals version 9/);

    for (const key of [
      "team_code",
      "team_short_name",
      "opponent_team_code",
      "opponent_short_name",
      "was_home",
    ]) {
      const missing = JSON.parse(JSON.stringify(playerActualsSample)) as unknown as {
        players: Array<{ actuals: Array<Record<string, unknown>> }>;
      };
      delete missing.players[0].actuals[0][key];
      await expect(loadPlayerActualsPayload(missing)).rejects.toThrow(/expected exact keys/);
    }

    const extra = JSON.parse(JSON.stringify(playerActualsSample)) as unknown as {
      players: Array<{ actuals: Array<Record<string, unknown>> }>;
    };
    extra.players[0].actuals[0].opponent_name_from_browser = "Beta";
    await expect(loadPlayerActualsPayload(extra)).rejects.toThrow(/expected exact keys/);
  });

  it("rejects malformed club, opponent, or venue values", async () => {
    const invalidValues: Array<[string, unknown]> = [
      ["team_code", 0],
      ["team_short_name", ""],
      ["opponent_team_code", 0],
      ["opponent_short_name", ""],
      ["was_home", null],
    ];
    for (const [key, value] of invalidValues) {
      const malformed = JSON.parse(JSON.stringify(playerActualsSample)) as unknown as {
        players: Array<{ actuals: Array<Record<string, unknown>> }>;
      };
      malformed.players[0].actuals[0][key] = value;
      await expect(loadPlayerActualsPayload(malformed)).rejects.toThrow(
        new RegExp(`invalid .*\\.${key}`),
      );
    }
  });
});

describe("loadTeamActuals normalized history boundary", () => {
  it("accepts exact finalized team-fixture observations", async () => {
    await expect(loadTeamActualsPayload(teamActualsSample)).resolves.toEqual(
      teamActualsSample,
    );
  });

  it("rejects stale, duplicate, unordered, or non-finite team history", async () => {
    await expect(
      loadTeamActualsPayload({ ...teamActualsSample, json_schema_version: 7 }),
    ).rejects.toThrow(/expected fpl.dashboard-team-actuals version 9/);

    const duplicate = JSON.parse(JSON.stringify(teamActualsSample)) as typeof teamActualsSample;
    duplicate.teams[0].actuals.push({ ...duplicate.teams[0].actuals[0] });
    await expect(loadTeamActualsPayload(duplicate)).rejects.toThrow(/duplicate fixture/);

    const invalid = JSON.parse(JSON.stringify(teamActualsSample)) as typeof teamActualsSample;
    invalid.teams[0].actuals[0].team_xg = Number.POSITIVE_INFINITY;
    await expect(loadTeamActualsPayload(invalid)).rejects.toThrow(/expected a finite number/);
  });
});

describe("provisional actuals latest-capture boundaries", () => {
  it("accepts separate player and reciprocal team provisional files", async () => {
    await expect(
      loadPlayerProvisionalActualsPayload(playerProvisionalActualsSample),
    ).resolves.toEqual(playerProvisionalActualsSample);
    await expect(
      loadTeamProvisionalActualsPayload(teamProvisionalActualsSample),
    ).resolves.toEqual(teamProvisionalActualsSample);
  });

  it("accepts an explicit empty capture without inventing freshness", async () => {
    await expect(
      loadPlayerProvisionalActualsPayload({
        schema: "fpl.dashboard-player-provisional-actuals",
        json_schema_version: 1,
        captured_at: null,
        players: [],
      }),
    ).resolves.toMatchObject({ captured_at: null, players: [] });
    await expect(
      loadTeamProvisionalActualsPayload({
        schema: "fpl.dashboard-team-provisional-actuals",
        json_schema_version: 1,
        captured_at: null,
        teams: [],
      }),
    ).resolves.toMatchObject({ captured_at: null, teams: [] });
  });

  it("rejects replayed points or implicit status fields on a provisional player fixture", async () => {
    for (const [key, value] of [
      ["points_under_rules_2026_27", 6],
      ["outcome_status", "provisional"],
    ] as const) {
      const malformed = JSON.parse(JSON.stringify(playerProvisionalActualsSample)) as {
        players: Array<{ actuals: Array<Record<string, unknown>> }>;
      };
      malformed.players[0].actuals[0][key] = value;
      await expect(loadPlayerProvisionalActualsPayload(malformed)).rejects.toThrow(
        /expected exact keys/,
      );
    }
  });

  it("rejects non-empty rows without capture time and non-reciprocal team sides", async () => {
    await expect(
      loadPlayerProvisionalActualsPayload({
        ...playerProvisionalActualsSample,
        captured_at: null,
      }),
    ).rejects.toThrow(/requires captured_at/);

    const malformed = JSON.parse(JSON.stringify(teamProvisionalActualsSample)) as {
      teams: Array<{ actuals: Array<{ goals_for: number }> }>;
    };
    malformed.teams[1].actuals[0].goals_for = 9;
    await expect(loadTeamProvisionalActualsPayload(malformed)).rejects.toThrow(
      /sides are not reciprocal/,
    );
  });
});

describe("loadPlayerHorizons schema boundary", () => {
  it("decodes exact compact values to named UI records without deriving probabilities", async () => {
    await expect(loadHorizonsPayload(horizonsSample)).resolves.toEqual(decodedHorizonsSample());
  });

  it("rejects a stale schema even when the scalar fields look usable", async () => {
    const stale = { ...horizonsSample, json_schema_version: 5 };
    await expect(loadHorizonsPayload(stale)).rejects.toThrow(/expected version 9 cumulative/);
  });

  it("rejects non-monotone cumulative probability rows", async () => {
    const malformed = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    malformed.players[0].horizons[1][6] = 0.1;
    await expect(loadHorizonsPayload(malformed)).rejects.toThrow(/not a cumulative probability/);
  });

  it("allows only the one-unit six-decimal tolerance for rounded monotonic values", async () => {
    const withinTolerance = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    withinTolerance.players[0].horizons[1][1] = 7.399999;
    withinTolerance.players[0].horizons[1][2] = 0.250001;
    withinTolerance.players[0].horizons[1][7] = 0.099999;
    await expect(loadHorizonsPayload(withinTolerance)).resolves.toBeDefined();

    const outsideTolerance = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    outsideTolerance.players[0].horizons[1][7] = 0.099998;
    await expect(loadHorizonsPayload(outsideTolerance)).rejects.toThrow(
      /not a cumulative probability/,
    );
  });

  it("preserves a one-unit decrease in a published six-point tail without changing the numbers", async () => {
    const payload = structuredClone(horizonsSample);
    payload.players[0].horizons = [
      [16, 0.009, 0.999, 0.001, 0.001, 0.001, 0, 0],
      [17, 0.018, 0.998499, 0.002503, 0.0015, 0.0015, 0.000002, 0.000001],
      [18, 0.021, 0.998493, 0.003505, 0.001501, 0.001499, 0.000004, 0.000001],
    ];
    payload.players = [payload.players[0]];
    const loaded = await loadHorizonsPayload(payload);
    expect(loaded.players[0].horizons.map((row) => row.p_ge_6)).toEqual([0.001, 0.0015, 0.001499]);

    payload.players[0].horizons[2][5] = 0.001498;
    await expect(loadHorizonsPayload(payload)).rejects.toThrow(/p_ge_6 is not a cumulative probability/);
  });

  it.each([
    { field: "xP", column: 1, first: 8.000002, second: 8.000001, bad: 8, error: /ordered cumulative/ },
    { field: "P(≤2)", column: 2, first: 0.250001, second: 0.250002, bad: 0.250003, error: /ordered cumulative/ },
  ])("compares cumulative $field in exact six-decimal units", async ({ column, first, second, bad, error }) => {
    const payload = structuredClone(horizonsSample);
    const rows = payload.players[0].horizons;
    rows[0][column] = first;
    rows[1][column] = second;
    await expect(loadHorizonsPayload(payload)).resolves.toBeDefined();
    rows[1][column] = bad;
    await expect(loadHorizonsPayload(payload)).rejects.toThrow(error);
  });

  it("keeps the one-unit threshold ordering and inclusive score-2 overlap boundaries", async () => {
    const payload = structuredClone(horizonsSample);
    const row = payload.players[0].horizons[0];
    row[2] = 0.749998;
    row[3] = 0.250001;
    row[4] = 0.250002;
    row[5] = 0.250001;
    await expect(loadHorizonsPayload(payload)).resolves.toBeDefined();
    row[4] = 0.250003;
    await expect(loadHorizonsPayload(payload)).rejects.toThrow(/threshold tails are not ordered/);
    row[4] = 0.250002;
    row[2] = 0.749997;
    await expect(loadHorizonsPayload(payload)).rejects.toThrow(/inclusive score-2 overlap/);
  });

  it("rejects threshold-tail values in the wrong order", async () => {
    const malformed = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    malformed.players[0].horizons[0][6] = 0.7;
    await expect(loadHorizonsPayload(malformed)).rejects.toThrow(/threshold tails are not ordered/);
  });

  it("rejects a wrong field dictionary, tuple length, or precision contract", async () => {
    const reordered = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    [reordered.horizon_fields[0], reordered.horizon_fields[1]] = [
      reordered.horizon_fields[1],
      reordered.horizon_fields[0],
    ];
    await expect(loadHorizonsPayload(reordered)).rejects.toThrow(/expected version 9 cumulative/);

    const shortTuple = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    shortTuple.players[0].horizons[0].pop();
    await expect(loadHorizonsPayload(shortTuple)).rejects.toThrow(/eight-number six-decimal tuple/);

    const expanded = JSON.parse(JSON.stringify(horizonsSample)) as unknown as {
      players: Array<{ horizons: unknown[] }>;
    };
    expanded.players[0].horizons[0] = {
      gw_to: 1,
      xp: 7.4,
      p_le_2: 0.25,
      p_ge_2: 0.8,
      p_ge_4: 0.65,
      p_ge_6: 0.5,
      p_ge_10: 0.25,
      p_ge_15: 0.1,
    };
    await expect(loadHorizonsPayload(expanded)).rejects.toThrow(/eight-number six-decimal tuple/);

    const overPrecise = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    overPrecise.players[0].horizons[0][7] = 0.1234567;
    await expect(loadHorizonsPayload(overPrecise)).rejects.toThrow(/eight-number six-decimal tuple/);
  });

  it("requires the six-decimal and exact-boundary semantics", async () => {
    const wrongPlaces = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    wrongPlaces.semantics.value_decimal_places = 5 as 6;
    await expect(loadHorizonsPayload(wrongPlaces)).rejects.toThrow(/expected version 9 cumulative/);

    const wrongBoundary = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    wrongBoundary.semantics.probability_boundary_policy = "rounded-boundaries" as "preserve-exact-zero-one-v1";
    await expect(loadHorizonsPayload(wrongBoundary)).rejects.toThrow(/expected version 9 cumulative/);
  });

  it("rejects raw PMFs or any other unversioned extra field", async () => {
    const malformed = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample & {
      players: Array<(typeof horizonsSample.players)[number] & { distribution?: number[] }>;
    };
    malformed.players[0].distribution = [0.5, 0.5];
    await expect(loadHorizonsPayload(malformed)).rejects.toThrow(/no valid identity\/horizons/);
  });

  it("rejects duplicate identities and negative cumulative xP", async () => {
    const duplicate = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    duplicate.players.push(JSON.parse(JSON.stringify(duplicate.players[0])));
    await expect(loadHorizonsPayload(duplicate)).rejects.toThrow(/repeated player/);

    const negative = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    negative.players[0].horizons[0][1] = -0.1;
    await expect(loadHorizonsPayload(negative)).rejects.toThrow(/not ordered cumulative values/);
  });

  it("rejects a missing endpoint or inconsistent run horizon", async () => {
    const gap = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    gap.players[0].horizons.splice(1, 1);
    await expect(loadHorizonsPayload(gap)).rejects.toThrow(/not ordered cumulative values/);

    const inconsistent = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    inconsistent.players[1].horizons.pop();
    await expect(loadHorizonsPayload(inconsistent)).rejects.toThrow(/do not share exact endpoints/);
  });

  it("keeps both score-two events inclusive", async () => {
    const malformed = JSON.parse(JSON.stringify(horizonsSample)) as typeof horizonsSample;
    malformed.players[0].horizons[0][2] = 0.1;
    await expect(loadHorizonsPayload(malformed)).rejects.toThrow(/inclusive score-2 overlap/);
  });
});
