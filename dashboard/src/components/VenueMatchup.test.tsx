import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import type { TeamRecord, VenueUnit } from "@/data/types";
import { buildMatchPreviews } from "@/lib/matchPreview";
import { VenueMatchup } from "./VenueMatchup";

function previews() {
  const missing = { mean: null, measured: 0 };
  const measure = {
    ...missing, paired: 0, references: 0, peer_gap: null,
    by_tier: { weak: missing, normal: missing, strong: missing },
  };
  const unit: VenueUnit = {
    rank: null, tier: null, games: 0, goals: 0, groups: { weak: 0, normal: 0, strong: 0, unclassified: 0 },
    measures: {
      expected_goals: measure, shots_inside_box: measure, shots_outside_box: measure,
      touches_in_opposition_box: measure, penalty_area_entries: measure,
    },
  };
  const venue = { attack: unit, defence: unit };
  const teams: TeamRecord[] = ["Alpha", "Beta", "Gamma"].map((name, index) => {
    const identity = { team_code: index + 1, season: "2026-27", run_id: "test", as_of: "2026-08-14T12:00:00.123456Z" };
    return {
      ...identity, team_name: name, short_name: name.slice(0, 3), form: null,
      matchup: {
        ...identity, competition: "EPL", schema_version: 1, last_final_gw: null, revised_kickoffs: 0,
        bootstrap_known_at: identity.as_of, source_sha256: "c".repeat(64), home: venue, away: venue,
      },
      fixtures: [],
    };
  });
  for (const away of teams.slice(1)) {
    for (const team of [teams[0], away]) {
      const opponent = team === away ? teams[0] : away;
      team.fixtures.push({
        gw: 1, fixture: away.team_code, was_home: team !== away, kickoff_time: null,
        opponent_team_code: opponent.team_code, opponent_short_name: opponent.short_name,
        lambda_for: 1, lambda_against: 1, probability_clean_sheet: 0.4, official_fdr: 2,
        attack_ease_index: null, defence_ease_index: null, overall_ease_index: null,
        ease_index_formula_version: "v1", stage_a_league_average_team: false,
      });
    }
  }
  return buildMatchPreviews(teams).matches;
}

it("selects distinct fixtures in a double gameweek and withholds unavailable tiers and empty records", () => {
  const matches = previews();
  render(<VenueMatchup matches={matches} />);
  expect(screen.getByText("Beta allow away")).toBeVisible();
  fireEvent.change(screen.getByLabelText("Fixture"), { target: { value: "3" } });
  expect(screen.getByText("Gamma allow away")).toBeVisible();
  expect(screen.queryByText("Beta allow away")).toBeNull();
  expect(screen.getByText(/No final games/)).toBeVisible();
  expect(screen.queryByText("0.00")).toBeNull();
  expect(screen.queryByRole("button", { pressed: true, name: /Weak|Normal|Strong/ })).toBeNull();
});

it.each([
  [-0.005, "-0.01"], [-0.004999, "0.00"], [0, "0.00"], [0.004999, "0.00"], [0.005, "+0.01"],
] as const)("displays %s without a sign if it rounds to zero", (gap, expected) => {
  const [match] = previews();
  const home = match.home.team.matchup!;
  home.last_final_gw = match.away.team.matchup!.last_final_gw = 1;
  const unit = home.home.attack;
  unit.games = unit.groups.unclassified = 1;
  unit.measures.expected_goals = {
    ...unit.measures.expected_goals, mean: 1, measured: 1, paired: 1, references: 1, peer_gap: gap,
  };
  render(<VenueMatchup matches={[match]} />);
  expect(screen.getAllByText(expected)).toHaveLength(2);
  expect(unit.measures.expected_goals.peer_gap).toBe(gap);
});

it.each([
  ["2024-02-29T00:00:00.000001+00:00", true],
  ["2024-02-30T00:00:00.000001+00:00", false],
  ["2023-02-29T00:00:00Z", false],
])("requires a calendar-valid capture time %s", (stamp, valid) => {
  const [match] = previews();
  match.home.team.matchup!.bootstrap_known_at = stamp;
  match.away.team.matchup!.bootstrap_known_at = stamp;
  render(<VenueMatchup matches={[match]} />);
  expect(!!screen.queryByRole("region")).toBe(valid);
});

it.each([
  { run_id: "other" }, { team_code: 4 }, { season: "2025-26" }, { competition: "CUP" },
  { schema_version: 2 }, { source_sha256: "other" }, { last_final_gw: 1 }, { revised_kickoffs: 1 },
  { as_of: "2026-08-14T12:00:00.123455Z" }, { bootstrap_known_at: "2026-08-14T12:00:01Z" },
  { away: {} },
])("removes the previous comparison on an incompatible update %j", patch => {
  const [match] = previews();
  const { rerender } = render(<VenueMatchup matches={[match]} />);
  expect(screen.getByText("Beta allow away")).toBeVisible();
  Object.assign(match.away.team.matchup!, patch);
  rerender(<VenueMatchup matches={[match]} />);
  expect(screen.queryByRole("region")).toBeNull();
});
