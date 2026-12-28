import { describe, expect, it } from "vitest";
import sample from "@/data/samplePlayers.json";
import type { PlayerRecord } from "@/data/types";
import { decisionRange, eligibleDecision } from "./playerDecisions";
import { cases, decisionPlayer, run as datedRun } from "./__fixtures__/datedAvailability";

const base = sample.players[0] as PlayerRecord;
const run = { ...base, gw_from: 1, gw_to: 2 };
function double(): PlayerRecord {
  return {
    ...base, availability_status: "d", chance_of_playing: 75, availability_multiplier: 0.75,
    fixtures: [1, 2].map(fixture => ({ ...base.fixtures[0], gw: 1, fixture, expected_points: 2.08 })),
    decision: {
      schema_version: 1, player_model: "comet_v3_full_engine", forecast_role: "primary",
      recorded_at: base.as_of, bootstrap_known_at: base.as_of, next_gw: 1,
      notice_kind: null, notice_date: null, recent: null,
      weeks: [
        { gw: 1, schedule: "scheduled", input_role: "next_round", raw_xp: 4.16,
          adjusted_xp: 3.12, if_available_xp: 4.16,
          legs: [1, 2].map(fixture => ({ fixture, date_relation: "unknown" })) },
        { gw: 2, schedule: "blank", input_role: "carried_forward", raw_xp: 0,
          adjusted_xp: 0, if_available_xp: 0, legs: [] },
      ],
    },
  };
}

describe("stored player decisions", () => {
  const unknown = { adjusted: null, conditional: null };
  it.each(cases)("$name", scenario => {
    const player = decisionPlayer(base, scenario);
    expect(eligibleDecision(player, { ...player, ...datedRun }))
      .toBe(scenario.accepted ? player.decision : null);
    expect(decisionRange(player, datedRun.gw_from, datedRun.gw_to).adjusted).toBe(scenario.adjusted);
  });

  it("counts a double once, includes a confirmed blank and rejects an incomplete window", () => {
    const player = double();
    expect(eligibleDecision(player, run)).toBe(player.decision);
    expect(decisionRange(player, 1, 2)).toEqual({ adjusted: 3.12, conditional: 4.16 });
    expect(decisionRange(player, 2, 2)).toEqual({ adjusted: 0, conditional: 0 });
    expect(decisionRange(player, 1, 3)).toEqual(unknown);
    expect(decisionRange(player, 2, 1)).toEqual(unknown);
    player.decision!.weeks.pop();
    expect(decisionRange(player, 1, 2)).toEqual(unknown);
    expect(eligibleDecision(player, run)).toBeNull();
  });
  it("rejects partial doubles, missing schedule and duplicate legs", () => {
    const player = double();
    const week = player.decision!.weeks[0];
    week.legs.pop();
    expect(decisionRange(player, 1, 1)).toEqual(unknown);
    week.legs.push(week.legs[0]);
    expect(decisionRange(player, 1, 1)).toEqual(unknown);
    week.legs[1] = { fixture: 2, date_relation: "unknown" };
    week.schedule = "missing";
    week.if_available_xp = null;
    expect(decisionRange(player, 1, 1)).toEqual(unknown);
  });
  it("preserves the stored adjusted zero without using the raw audit zero as conditional", () => {
    const player = double();
    player.availability_multiplier = 0;
    player.chance_of_playing = 0;
    player.fixtures.forEach(f => { f.expected_points = 0; });
    player.decision!.weeks.forEach(w => Object.assign(w, { raw_xp: 0, adjusted_xp: 0, if_available_xp: null }));
    expect(decisionRange(player, 1, 2)).toEqual({ adjusted: 0, conditional: null });
  });
  it("fails closed on mismatched identity, timing and malformed evidence", () => {
    for (const change of [{ run_id: "other" }, { season: "2025-26" }, { gw_to: 1 }, { as_of: "2026-08-22T00:00:00Z" }]) {
      expect(eligibleDecision(double(), { ...run, ...change })).toBeNull();
    }
    const player = double();
    player.decision!.bootstrap_known_at = "2026-08-22T00:00:00Z";
    expect(eligibleDecision(player, run)).toBeNull();
    Object.assign(player.decision!, { bootstrap_known_at: base.as_of, weeks: [null, {}] });
    expect(eligibleDecision(player, run)).toBeNull();
    expect(decisionRange(player, 1, 1)).toEqual(unknown);
  });
});
