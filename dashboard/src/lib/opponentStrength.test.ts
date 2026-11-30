// Opponent-strength derivation: index values from the sample lambdas, bucket direction
// (high = strong opponent = the red end), NULL propagation, and the view-aware component
// selection used by the Attack / Defense analytical views.

import { describe, expect, it } from "vitest";
import sample from "@/data/sampleFixtureMatrix.json";
import type { TeamRecord } from "@/data/types";
import {
  buildOpponentStrength,
  OPPONENT_STRENGTH_FORMULA,
  opponentStrengthBucket,
  opponentStrengthForView,
  opponentStrengthLabel,
  scheduleEaseProxy,
  type OpponentStrength,
} from "@/lib/opponentStrength";

const teams = sample.teams as TeamRecord[];

describe("buildOpponentStrength", () => {
  it("rates the club that scores little and concedes lots as weak, the strong club high", () => {
    const strength = buildOpponentStrength(teams);
    // Beta: avgFor 1.35, avgAgainst 1.65 vs league 1.35 -> ~90 (weak)
    expect(strength.get(102)!.index).toBeCloseTo(90.5, 0);
    // Alpha: avgFor 1.5, avgAgainst 1.05 -> ~119.5 (strong)
    expect(strength.get(101)!.index).toBeCloseTo(119.5, 0);
  });

  it("keeps clubs whose lambdas are all-null out of the map entirely", () => {
    const strength = buildOpponentStrength([
      ...teams,
      { ...teams[0], team_code: 999, fixtures: [] },
    ]);
    expect(strength.has(999)).toBe(false);
  });
});

describe("scheduleEaseProxy", () => {
  it("composes the selected-vintage club and opponent averages without a later forecast", () => {
    const strength = buildOpponentStrength(teams);
    const proxy = scheduleEaseProxy(strength.get(101), strength.get(102));
    expect(proxy.attackEase).toBeCloseTo(135.8, 1);
    expect(proxy.defenceEase).toBeCloseTo(128.6, 1);
    expect(proxy.overallEase).toBeCloseTo(132.1, 1);
    expect(proxy.probabilityCleanSheet).toBeCloseTo(Math.exp(-1.05), 6);
  });

  it("preserves missing inputs as null instead of fabricating an average fixture", () => {
    expect(scheduleEaseProxy(undefined, undefined)).toEqual({
      attackEase: null,
      defenceEase: null,
      overallEase: null,
      probabilityCleanSheet: null,
    });
  });
});

describe("opponentStrengthBucket", () => {
  it("reverses the ease direction: a high index is a hard opponent", () => {
    expect(opponentStrengthBucket(84)).toBe("much-easier");
    expect(opponentStrengthBucket(90)).toBe("easier");
    expect(opponentStrengthBucket(100)).toBe("average");
    expect(opponentStrengthBucket(110)).toBe("harder");
    expect(opponentStrengthBucket(125)).toBe("much-harder");
  });

  it("returns null for unmeasured strength, never a fabricated bucket", () => {
    expect(opponentStrengthBucket(null)).toBeNull();
    expect(opponentStrengthBucket(undefined)).toBeNull();
  });
});

describe("opponentStrengthForView", () => {
  // An asymmetric opponent: strong attack, weak defence, composite at the league average.
  const asymmetric: OpponentStrength = {
    index: 101.98,
    attackStrength: 130,
    defenceStrength: 80,
    avgFor: 1.95,
    avgAgainst: 1.875,
    leagueAverage: 1.5,
  };

  it("maps each analytical view onto the opponent component that view evaluates", () => {
    expect(opponentStrengthForView(asymmetric, "overall")).toBe(101.98);
    // Attack asks "can we score against them?" -> the opponent's DEFENCE strength.
    expect(opponentStrengthForView(asymmetric, "attack")).toBe(80);
    // Defense asks "can we keep them out?" -> the opponent's ATTACK strength.
    expect(opponentStrengthForView(asymmetric, "defense")).toBe(130);
  });

  it("keeps every view on the same reversed scale, so the shared bucket thresholds apply", () => {
    // The composite hides the asymmetry; only the view can tell green from red.
    expect(opponentStrengthBucket(opponentStrengthForView(asymmetric, "overall"))).toBe("average");
    expect(opponentStrengthBucket(opponentStrengthForView(asymmetric, "attack"))).toBe("much-easier");
    expect(opponentStrengthBucket(opponentStrengthForView(asymmetric, "defense"))).toBe("much-harder");
  });

  it("selects from the components derived above without touching the composite formula", () => {
    const beta = buildOpponentStrength(teams).get(102)!;
    expect(opponentStrengthForView(beta, "overall")).toBe(beta.index);
    expect(opponentStrengthForView(beta, "attack")).toBe(beta.defenceStrength);
    expect(opponentStrengthForView(beta, "defense")).toBe(beta.attackStrength);
    // The composite is the geometric mean of the two components the views select between.
    expect(beta.index).toBeCloseTo(Math.sqrt(beta.attackStrength! * beta.defenceStrength!), 8);
  });

  it("returns null for a missing record or an unmeasured component, never a stand-in", () => {
    expect(opponentStrengthForView(null, "attack")).toBeNull();
    expect(opponentStrengthForView(undefined, "defense")).toBeNull();
    expect(opponentStrengthForView(undefined, "overall")).toBeNull();
    // A null component must not fall back to the composite or the other component.
    expect(opponentStrengthForView({ ...asymmetric, defenceStrength: null }, "attack")).toBeNull();
    expect(opponentStrengthForView({ ...asymmetric, attackStrength: null }, "defense")).toBeNull();
    expect(opponentStrengthForView({ ...asymmetric, index: null }, "overall")).toBeNull();
  });
});

describe("opponentStrengthLabel", () => {
  it("names the component each view colours on", () => {
    expect(opponentStrengthLabel("overall")).toBe("Opponent strength");
    expect(opponentStrengthLabel("attack")).toBe("Opponent defence strength");
    expect(opponentStrengthLabel("defense")).toBe("Opponent attack strength");
  });
});

it("exposes both factors without changing the composite formula", () => {
  const teams = [
    { team_code: 1, fixtures: [{ lambda_for: 1.8, lambda_against: 1.5 }] },
    { team_code: 2, fixtures: [{ lambda_for: 1.5, lambda_against: 1.2 }] },
    { team_code: 3, fixtures: [{ lambda_for: null, lambda_against: null }] },
  ] as TeamRecord[];
  const all = buildOpponentStrength(teams);
  const opponent = all.get(1)!;
  expect(OPPONENT_STRENGTH_FORMULA).toBe("opponent-strength-v1");
  expect(opponent.attackStrength).toBeCloseTo(120);
  expect(opponent.defenceStrength).toBeCloseTo(100);
  expect(opponent.index).toBeCloseTo(100 * Math.sqrt(1.2));
  expect(all.has(3)).toBe(false);
});
