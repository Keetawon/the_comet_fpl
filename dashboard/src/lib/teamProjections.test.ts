import { describe, expect, it } from "vitest";
import type { ScheduleFixture, TeamFixture, TeamRecord } from "@/data/types";
import { buildOpponentStrength } from "@/lib/opponentStrength";
import {
  CS_BUCKET_CLASSES,
  GOAL_BUCKET_CLASSES,
  computeRotationPairSummary,
  gwCellSortValue,
  projectedCsBucket,
  projectedGoalsBucket,
  resolveClubProjectionLegs,
  summarizeTeamProjections,
} from "./teamProjections";

function makeFixture(patch: Partial<TeamFixture> & { gw: number; fixture: number }): TeamFixture {
  return {
    kickoff_time: "2026-12-13T14:00:00+00:00",
    opponent_team_code: 91,
    opponent_short_name: "BOU",
    was_home: true,
    lambda_for: 1.5,
    lambda_against: 1.1,
    probability_clean_sheet: 0.34,
    attack_ease_index: 110,
    defence_ease_index: 115,
    overall_ease_index: 112,
    ease_index_formula_version: "fixture-ease-v1",
    official_fdr: 3,
    stage_a_league_average_team: false,
    ...patch,
  };
}

describe("teamProjections", () => {
  it("classifies projected goals (Blue->Grey) and clean sheets (Green->Red) without zero-filling nulls", () => {
    expect(projectedGoalsBucket(null)).toBeNull();
    expect(projectedGoalsBucket(2.15)).toBe("much-easier");
    expect(projectedGoalsBucket(1.75)).toBe("easier");
    expect(projectedGoalsBucket(1.38)).toBe("average");
    expect(projectedGoalsBucket(1.08)).toBe("harder");
    expect(projectedGoalsBucket(0.82)).toBe("much-harder");

    expect(GOAL_BUCKET_CLASSES["much-easier"]).toContain("bg-blue-800");
    expect(GOAL_BUCKET_CLASSES["much-harder"]).toContain("bg-zinc-300");
    expect(GOAL_BUCKET_CLASSES["much-harder"]).not.toContain("red");

    expect(projectedCsBucket(null)).toBeNull();
    expect(projectedCsBucket(0.42)).toBe("much-easier");
    expect(projectedCsBucket(0.35)).toBe("easier");
    expect(projectedCsBucket(0.27)).toBe("average");
    expect(projectedCsBucket(0.18)).toBe("harder");
    expect(projectedCsBucket(0.12)).toBe("much-harder");

    expect(CS_BUCKET_CLASSES["much-easier"]).toContain("bg-green-600");
    expect(CS_BUCKET_CLASSES["much-harder"]).toContain("bg-red-600");
  });

  it("derives coloured later-GW schedule proxies from selected-vintage team lambdas", () => {
    const strong: TeamRecord = {
      run_id: "r1",
      as_of: "2026-12-06T05:00:00Z",
      season: "2026-27",
      team_code: 3,
      team_name: "Arsenal",
      short_name: "ARS",
      form: null,
      fixtures: [
        makeFixture({ gw: 15, fixture: 1, opponent_team_code: 40, opponent_short_name: "IPS", lambda_for: 2.2, lambda_against: 0.8, probability_clean_sheet: 0.45 }),
      ],
    };
    const weak: TeamRecord = {
      run_id: "r1",
      as_of: "2026-12-06T05:00:00Z",
      season: "2026-27",
      team_code: 40,
      team_name: "Ipswich",
      short_name: "IPS",
      form: null,
      fixtures: [
        makeFixture({ gw: 15, fixture: 1, opponent_team_code: 3, opponent_short_name: "ARS", was_home: false, lambda_for: 0.8, lambda_against: 2.2, probability_clean_sheet: 0.11 }),
      ],
    };
    const strength = buildOpponentStrength([strong, weak]);
    const laterSchedule: ScheduleFixture[] = [
      {
        gw: 20,
        fixture: 200,
        kickoff_time: "2027-01-06T20:00:00+00:00",
        opponent_team_code: 40,
        opponent_short_name: "IPS",
        was_home: true,
        official_fdr: 2,
      },
    ];
    const legs = resolveClubProjectionLegs(
      3,
      strong.fixtures,
      laterSchedule,
      (code) => strength.get(code) ?? null,
    );
    expect(legs).toHaveLength(2);
    const gw20 = legs[1]!;
    expect(gw20.isScheduleProxy).toBe(true);
    expect(gw20.lambda_for).toBeGreaterThan(2.0);
    expect(projectedGoalsBucket(gw20.lambda_for)).toBe("much-easier");
    expect(projectedCsBucket(gw20.probability_clean_sheet)).toBe("much-easier");
  });

  it("sums horizon goals and expected clean sheets and computes best-of-pair rotation", () => {
    const teamA: TeamRecord = {
      run_id: "r1",
      as_of: "2026-12-06T05:00:00Z",
      season: "2026-27",
      team_code: 36,
      team_name: "Brighton",
      short_name: "BHA",
      form: null,
      fixtures: [
        makeFixture({ gw: 15, fixture: 101, opponent_short_name: "EVE", lambda_for: 1.81, probability_clean_sheet: 0.35 }),
        makeFixture({ gw: 16, fixture: 102, opponent_short_name: "MCI", was_home: false, lambda_for: 1.05, probability_clean_sheet: 0.16 }),
      ],
    };
    const teamB: TeamRecord = {
      run_id: "r1",
      as_of: "2026-12-06T05:00:00Z",
      season: "2026-27",
      team_code: 2,
      team_name: "Leeds",
      short_name: "LEE",
      form: null,
      fixtures: [
        makeFixture({ gw: 15, fixture: 201, opponent_short_name: "LIV", was_home: false, lambda_for: 1.11, probability_clean_sheet: 0.278 }),
        makeFixture({ gw: 16, fixture: 202, opponent_short_name: "FUL", lambda_for: 1.45, probability_clean_sheet: 0.404 }),
      ],
    };
    const legsA = resolveClubProjectionLegs(36, teamA.fixtures, [], () => null);
    const legsB = resolveClubProjectionLegs(2, teamB.fixtures, [], () => null);
    const res = computeRotationPairSummary(teamA, legsA, teamB, legsB, [15, 16]);
    expect(res.slots[0]?.selectedTeam?.short_name).toBe("BHA");
    expect(res.slots[1]?.selectedTeam?.short_name).toBe("LEE");
    expect(res.totalBestCs).toBeCloseTo(0.754, 4);
    expect(res.totalBestGoals).toBeCloseTo(3.26, 4);
    expect(gwCellSortValue([], "goals")).toBeNull();
    expect(summarizeTeamProjections(legsA).totalGoals).toBeCloseTo(2.86, 4);
  });
});
