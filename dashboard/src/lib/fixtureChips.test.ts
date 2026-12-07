// Team chip semantics under the opponent source: the caller passes the view's opponent
// component (through opponentStrengthForView) and the tooltip names exactly that component;
// the bucket keeps the same reversed thresholds for every view, so the number a user reads
// always matches the tier colour. Club ease and Official FDR never take that component.

import { describe, expect, it } from "vitest";
import sample from "@/data/sampleFixtureMatrix.json";
import type { TeamFixture, TeamRecord } from "@/data/types";
import { chipBucket, chipMetric, sourceMetricValue } from "@/lib/fixtureChips";
import {
  buildOpponentStrength,
  opponentStrengthBucket,
  opponentStrengthForView,
} from "@/lib/opponentStrength";

// Alpha vs Beta (GW1): Beta concedes heavily (defence strength ~82), scores at the league
// rate (attack strength exactly 100), and reads ~90 on the composite.
const alphaVsBeta = sample.teams[0].fixtures[0] as TeamFixture;
const primitives =
  "lambda for 2.10, lambda against 0.90, CS 41%, ease a/d/o 128/131/130, FDR 2";

describe("chipMetric under the opponent source", () => {
  it("names the overall index in Overall view and keeps every primitive in the tooltip", () => {
    const metric = chipMetric(alphaVsBeta, "overall", "opponent", 90);
    expect(metric.value).toBe(90);
    expect(metric.display).toBe("90");
    expect(metric.title).toBe(`selected opponent strength 90; ${primitives}`);
  });

  it("names the opponent defence strength in Attack and the attack strength in Defense", () => {
    const attack = chipMetric(alphaVsBeta, "attack", "opponent", 82);
    expect(attack.display).toBe("82");
    expect(attack.title).toBe(`selected opponent defence strength 82; ${primitives}`);
    const defense = chipMetric(alphaVsBeta, "defense", "opponent", 100);
    expect(defense.display).toBe("100");
    expect(attack.title).toMatch(/^selected opponent defence strength 82; /);
    expect(attack.title).not.toMatch(/selected opponent strength|opp strength/);
    expect(defense.title).toMatch(/^selected opponent attack strength 100; /);
    expect(defense.title).not.toMatch(/selected opponent strength|opp strength/);
  });

  it("reports an unmeasured component as unavailable instead of a zero", () => {
    const metric = chipMetric(alphaVsBeta, "attack", "opponent", null);
    expect(metric.value).toBeNull();
    expect(metric.display).toBe("—");
    expect(metric.title).toMatch(/^selected opponent defence strength —; /);
  });

  it("never applies the view component to Club ease or Official FDR", () => {
    // Exact equality: the passed opponent component (82 / 130) appears nowhere in either title.
    const ease = chipMetric(alphaVsBeta, "attack", "ease", 82);
    expect(ease.display).toBe("128");
    expect(ease.title).toBe(`selected club attack ease index 128; ${primitives}`);
    const fdr = chipMetric(alphaVsBeta, "defense", "fdr", 130);
    expect(fdr.display).toBe("FDR 2");
    expect(fdr.title).toBe(`selected official FDR 2; ${primitives}`);
    expect(chipBucket(alphaVsBeta, "attack", "ease", 82)).toBe("much-easier");
    expect(chipBucket(alphaVsBeta, "defense", "fdr", 130)).toBe("easier");
  });

  it("keeps chipBucket and sourceMetricValue on the same component and thresholds in every view", () => {
    for (const view of ["overall", "attack", "defense"] as const) {
      expect(chipBucket(alphaVsBeta, view, "opponent", 80)).toBe(opponentStrengthBucket(80));
      expect(chipBucket(alphaVsBeta, view, "opponent", 80)).toBe("much-easier");
      expect(chipBucket(alphaVsBeta, view, "opponent", 130)).toBe("much-harder");
      expect(sourceMetricValue(alphaVsBeta, view, "opponent", 130)).toBe(130);
      expect(chipBucket(alphaVsBeta, view, "opponent", null)).toBeNull();
      expect(sourceMetricValue(alphaVsBeta, view, "opponent", null)).toBeNull();
    }
  });

  it("moves the sample's Beta across tiers with the view, exactly as the page resolves it", () => {
    const beta = buildOpponentStrength(sample.teams as TeamRecord[]).get(102)!;
    const overall = opponentStrengthForView(beta, "overall")!;
    expect(chipMetric(alphaVsBeta, "overall", "opponent", overall).display).toBe("90");
    expect(chipBucket(alphaVsBeta, "overall", "opponent", overall)).toBe("easier");
    // Attack colours on Beta's defence strength (~82) -> one tier greener than the composite.
    const attack = opponentStrengthForView(beta, "attack")!;
    expect(chipMetric(alphaVsBeta, "attack", "opponent", attack).display).toBe("82");
    expect(chipBucket(alphaVsBeta, "attack", "opponent", attack)).toBe("much-easier");
    // Defense colours on Beta's attack strength (100) -> league average.
    const defense = opponentStrengthForView(beta, "defense")!;
    expect(chipMetric(alphaVsBeta, "defense", "opponent", defense).display).toBe("100");
    expect(chipBucket(alphaVsBeta, "defense", "opponent", defense)).toBe("average");
  });
});
