// Page smoke: the Fixture matrix pivot renders from a read model -- one row per club of
// the selected vintage, per-GW chip columns with blank slots, the three colour sources,
// default sort by the selected horizon measure, and opponent-strength colouring direction
// (a weak opponent colours green, a strong opponent red, regardless of the row club).

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { loadFixtureMatrix, loadNextGw, loadSummary, loadTeamActuals, loadTeamProvisionalActuals } from "@/data/load";
import sample from "@/data/sampleFixtureMatrix.json";
import nextGwSample from "@/data/sampleNextGw.json";
import summarySample from "@/data/sampleSummary.json";
import type {
  FixtureScheduleOverlay,
  NextGwPlan,
  ScheduleFixture,
  ScheduleTeam,
  SummaryData,
  TeamActualFixture,
  TeamActualsData,
  TeamFixture,
  TeamRecord,
} from "@/data/types";
import { buildOpponentStrength } from "@/lib/opponentStrength";
import { FixtureMatrixPage } from "./FixtureMatrixPage";

vi.mock("@/data/competitiveSchedule", () => ({ loadCompetitiveSchedule: vi.fn().mockRejectedValue(new Error("No cup snapshot in fixture test")) }));

const plans: NextGwPlan[] = nextGwSample.plans as unknown as NextGwPlan[];

const actual = (patch: Partial<TeamActualFixture> = {}): TeamActualFixture => ({
  gw: 1,
  fixture: 10,
  kickoff_time: "2026-08-22T14:00:00+00:00",
  opponent_team_code: 102,
  opponent_short_name: "BET",
  was_home: true,
  goals_for: 2,
  goals_against: 1,
  team_xg: 1.75,
  team_xgc: 0.91,
  team_bps: 72,
  defensive_contribution: 61,
  ...patch,
});

const teamActuals: TeamActualsData = {
  schema: "fpl.dashboard-team-actuals",
  json_schema_version: 9,
  teams: [
    {
      season: "2025-26",
      team_code: 101,
      actuals: [
        actual({
          gw: 38,
          fixture: 380,
          kickoff_time: "2026-05-24T15:00:00+00:00",
          opponent_team_code: 199,
          opponent_short_name: "OME",
          was_home: false,
          goals_for: 4,
          goals_against: 2,
        }),
      ],
    },
    {
      season: "2026-27",
      team_code: 101,
      actuals: [
        actual({ gw: 1, fixture: 100, kickoff_time: "2026-08-15T14:00:00+00:00" }),
        actual({ gw: 2, fixture: 200, kickoff_time: "2026-08-22T14:00:00+00:00" }),
        actual({ gw: 3, fixture: 300, kickoff_time: "2026-08-29T14:00:00+00:00" }),
        actual({ gw: 4, fixture: 400, kickoff_time: "2026-09-05T14:00:00+00:00" }),
        actual({ gw: 5, fixture: 500, kickoff_time: "2026-09-12T14:00:00+00:00" }),
        actual({
          gw: 6,
          fixture: 601,
          kickoff_time: "2026-09-19T12:00:00+00:00",
          goals_for: 0,
          goals_against: 0,
          team_xg: null,
          team_xgc: null,
          team_bps: null,
          defensive_contribution: null,
        }),
        actual({
          gw: 6,
          fixture: 602,
          kickoff_time: "2026-09-19T18:00:00+00:00",
          opponent_team_code: 103,
          opponent_short_name: "GAM",
          was_home: false,
        }),
      ],
    },
    {
      season: "2026-27",
      team_code: 102,
      actuals: [
        actual({ gw: 1, fixture: 101, opponent_team_code: 101, opponent_short_name: "ALP" }),
        actual({ gw: 3, fixture: 301, opponent_team_code: 101, opponent_short_name: "ALP" }),
        actual({ gw: 6, fixture: 603, opponent_team_code: 101, opponent_short_name: "ALP" }),
      ],
    },
  ],
};
const schedule: FixtureScheduleOverlay = {
  schema_version: 2,
  semantics: "current_at_export_not_forecast_vintage",
  export_created_at: "2026-08-20T12:00:00+00:00",
  database_sha256: "d".repeat(64),
  teams: [
    {
      season: "2026-27",
      team_code: 101,
      team_name: "Alpha",
      short_name: "ALP",
      fixtures: [
        ...sample.teams[0].fixtures,
        ...Array.from({ length: 11 }, (_, index) => {
          const gw = index + 5;
          return {
            gw,
            fixture: gw === 6 ? 600 : 200 + gw,
            kickoff_time: `2026-10-${String(gw).padStart(2, "0")}T14:00:00+00:00`,
            opponent_team_code: 102,
            opponent_short_name: "BET",
            was_home: gw % 2 === 1,
            official_fdr: 2,
          };
        }),
        {
          gw: 6,
          fixture: 906,
          kickoff_time: "2026-10-06T18:00:00+00:00",
          opponent_team_code: 103,
          opponent_short_name: "GAM",
          was_home: true,
          official_fdr: null,
        },
      ],
    },
    {
      season: "2026-27",
      team_code: 102,
      team_name: "Beta",
      short_name: "BET",
      fixtures: [...sample.teams[1].fixtures, ...Array.from({ length: 11 }, (_, index) => {
        const gw = index + 5;
        return {
          gw,
          fixture: gw === 6 ? 600 : 200 + gw,
          kickoff_time: `2026-10-${String(gw).padStart(2, "0")}T14:00:00+00:00`,
          opponent_team_code: 101,
          opponent_short_name: "ALP",
          was_home: gw % 2 === 0,
          official_fdr: 4,
        };
      }).filter((fixture) => fixture.gw !== 7)],
    },
  ],
};

// An asymmetric league for the view-aware opponent colouring. Each row club faces one
// opponent whose attack and defence strengths point in OPPOSITE directions while the
// composite index sits at the league average, so only the analytical view can tell green
// from red. Lambdas are exact multiples of a 1.0 league mean: Asym scores 1.3 and concedes
// 1.25 (attack 130 / defence 80), Bysm scores 0.8 and concedes 1/1.3 (attack 80 / defence
// 130); the two symmetric row clubs balance the mean at exactly 1.0.
const ASYM_ROW_LAMBDA = 0.9701923076923077;
const ASYM_KICKOFFS = [
  "2026-08-22T14:00:00+00:00",
  "2026-08-29T14:00:00+00:00",
  "2026-09-12T14:00:00+00:00",
  "2026-09-19T14:00:00+00:00",
  "2026-09-26T14:00:00+00:00",
];

function asymTeamFixture(
  gw: number,
  fixture: number,
  opponent: number,
  short: string,
  wasHome: boolean,
  lambdaFor: number,
  lambdaAgainst: number,
  ease: number,
  fdr: number,
): TeamFixture {
  return {
    gw,
    fixture,
    kickoff_time: ASYM_KICKOFFS[gw - 1],
    opponent_team_code: opponent,
    opponent_short_name: short,
    was_home: wasHome,
    lambda_for: lambdaFor,
    lambda_against: lambdaAgainst,
    probability_clean_sheet: null,
    attack_ease_index: ease,
    defence_ease_index: ease,
    overall_ease_index: ease,
    ease_index_formula_version: "fixture-ease-v1",
    official_fdr: fdr,
    stage_a_league_average_team: false,
  };
}

const asymRecord = (
  team_code: number,
  team_name: string,
  short_name: string,
  fixtures: TeamFixture[],
): TeamRecord => ({
  run_id: "sample-run-0001",
  as_of: "2026-08-21T17:30:00+00:00",
  season: "2026-27",
  team_code,
  team_name,
  short_name,
  form: null,
  fixtures,
});

/** The forecast vintage: GW1-2 modelled for all four clubs. */
function asymLeague(): TeamRecord[] {
  const l = ASYM_ROW_LAMBDA;
  return [
    // Row One faces Asym (strong attack, weak defence). Each row club's own ease and FDR
    // are unlike any opponent value, so the three sources can never be mistaken.
    asymRecord(201, "Row One", "RW1", [
      asymTeamFixture(1, 1001, 202, "ASY", true, l, l, 150, 1),
      asymTeamFixture(2, 1002, 202, "ASY", false, l, l, 150, 1),
    ]),
    asymRecord(202, "Asym", "ASY", [
      asymTeamFixture(1, 1001, 201, "RW1", false, 1.3, 1.25, 100, 3),
      asymTeamFixture(2, 1002, 201, "RW1", true, 1.3, 1.25, 100, 3),
    ]),
    asymRecord(203, "Row Two", "RW2", [
      asymTeamFixture(1, 1003, 204, "BYS", true, l, l, 70, 5),
      asymTeamFixture(2, 1004, 204, "BYS", false, l, l, 70, 5),
    ]),
    asymRecord(204, "Bysm", "BYS", [
      asymTeamFixture(1, 1003, 203, "RW2", false, 0.8, 1 / 1.3, 100, 3),
      asymTeamFixture(2, 1004, 203, "RW2", true, 0.8, 1 / 1.3, 100, 3),
    ]),
  ];
}

const asymScheduleSide = (
  gw: number,
  fixture: number,
  opponent: number,
  short: string,
  wasHome: boolean,
  official_fdr: number,
): ScheduleFixture => ({
  gw,
  fixture,
  kickoff_time: ASYM_KICKOFFS[gw - 1],
  opponent_team_code: opponent,
  opponent_short_name: short,
  was_home: wasHome,
  official_fdr: official_fdr,
});

/** Current official schedule: GW1-2 as modelled, GW3-5 schedule-only cards. */
function asymSchedule(): FixtureScheduleOverlay {
  const team = (
    team_code: number,
    team_name: string,
    short_name: string,
    fixtures: ScheduleFixture[],
  ): ScheduleTeam => ({ season: "2026-27", team_code, team_name, short_name, fixtures });
  return {
    schema_version: 2,
    semantics: "current_at_export_not_forecast_vintage",
    export_created_at: "2026-08-20T12:00:00+00:00",
    database_sha256: "a".repeat(64),
    teams: [
      team(201, "Row One", "RW1", [
        asymScheduleSide(1, 1001, 202, "ASY", true, 1),
        asymScheduleSide(2, 1002, 202, "ASY", false, 1),
        asymScheduleSide(3, 1005, 204, "BYS", false, 1),
        asymScheduleSide(4, 1006, 202, "ASY", true, 1),
        asymScheduleSide(5, 1007, 202, "ASY", false, 1),
      ]),
      team(202, "Asym", "ASY", [
        asymScheduleSide(1, 1001, 201, "RW1", false, 3),
        asymScheduleSide(2, 1002, 201, "RW1", true, 3),
        asymScheduleSide(3, 1009, 203, "RW2", false, 3),
        asymScheduleSide(4, 1006, 201, "RW1", false, 3),
        asymScheduleSide(5, 1007, 201, "RW1", true, 3),
      ]),
      team(203, "Row Two", "RW2", [
        asymScheduleSide(1, 1003, 204, "BYS", true, 5),
        asymScheduleSide(2, 1004, 204, "BYS", false, 5),
        asymScheduleSide(3, 1009, 202, "ASY", true, 5),
        asymScheduleSide(4, 1010, 204, "BYS", false, 5),
        asymScheduleSide(5, 1011, 204, "BYS", true, 5),
      ]),
      team(204, "Bysm", "BYS", [
        asymScheduleSide(1, 1003, 203, "RW2", false, 3),
        asymScheduleSide(2, 1004, 203, "RW2", true, 3),
        asymScheduleSide(3, 1005, 201, "RW1", true, 1),
        asymScheduleSide(4, 1010, 203, "RW2", true, 5),
        asymScheduleSide(5, 1011, 203, "RW2", false, 5),
      ]),
    ],
  };
}

vi.mock("@/data/load", () => ({
  loadFixtureMatrix: vi.fn(),
  loadNextGw: vi.fn(),
  loadTeamActuals: vi.fn(),
  loadTeamProvisionalActuals: vi.fn(),
  loadSummary: vi.fn(),
}));

beforeEach(() => {
  window.history.replaceState(null, "", "#fixtures");
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-08-20T12:00:00Z"));
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
  vi.mocked(loadFixtureMatrix).mockResolvedValue({
    teams: sample.teams,
    schedule,
    manifest: null,
    easeIndexFormulaVersion: "fixture-ease-v1",
  });
  vi.mocked(loadNextGw).mockResolvedValue({ plans });
  vi.mocked(loadTeamActuals).mockResolvedValue(teamActuals);
  vi.mocked(loadTeamProvisionalActuals).mockResolvedValue({
    schema: "fpl.dashboard-team-provisional-actuals",
    json_schema_version: 1,
    captured_at: null,
    teams: [],
  });
  vi.mocked(loadSummary).mockResolvedValue(summarySample as unknown as SummaryData);
});
afterEach(() => vi.restoreAllMocks());

describe("FixtureMatrixPage", () => {
  it("rolls both fixture layouts to the next dated GW even when the forecast starts earlier", async () => {
    vi.mocked(Date.now).mockReturnValue(Date.parse("2026-10-05T23:30:00Z"));
    const user = userEvent.setup();
    const before = JSON.stringify([sample, schedule]);
    render(<FixtureMatrixPage />);
    expect(await screen.findByLabelText("Calendar from")).toHaveValue("2026-10-06");
    expect(screen.queryByText("GW5")).not.toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Difficulty matrix" }));
    expect(screen.getByRole("columnheader", { name: /^GW6\b/ })).toBeVisible();
    expect(screen.getByRole("columnheader", { name: /^GW6\b/ })).toHaveTextContent("6-Oct");
    expect(screen.getByRole("columnheader", { name: /^GW10\b/ })).toBeVisible();
    expect(screen.getByRole("columnheader", { name: /^GW10\b/ })).toHaveTextContent("10-Oct");
    expect(screen.queryByRole("columnheader", { name: /^GW5\b/ })).not.toBeInTheDocument();
    vi.mocked(Date.now).mockReturnValue(Date.parse("2026-10-07T12:00:00Z"));
    fireEvent.focus(window);
    await waitFor(() => expect(screen.queryByRole("columnheader", { name: /^GW6\b/ })).not.toBeInTheDocument());
    expect(screen.getByRole("columnheader", { name: /^GW7\b/ })).toBeVisible();
    expect(JSON.stringify([sample, schedule])).toBe(before);
  });
  it("defaults to All competitions with the calendar weekly and 10 GWs by default", async () => {
    const user = userEvent.setup();
    render(<FixtureMatrixPage />);
    expect(screen.getByRole("radio", { name: "All competitions" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Goals & %CS" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "GW Matchups" })).toBeInTheDocument();
    await screen.findByRole("radio", { name: "Weekly" });
    expect(screen.getByRole("radio", { name: "Weekly" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "10 GWs" })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: "5 GWs" }));
    await user.click(screen.getByRole("radio", { name: "Daily" }));
    await user.click(screen.getByRole("button", { name: "Reset calendar" }));
    expect(screen.getByRole("radio", { name: "10 GWs" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Weekly" })).toBeChecked();
    expect(screen.getByRole("button", { name: "Capture Club calendar table" })).toBeInTheDocument();
  });
  it("opens Goals & %CS directly from the #fixtures?tab=projections deep link", async () => {
    window.history.replaceState(null, "", "#fixtures?tab=projections");
    render(<FixtureMatrixPage />);
    expect(screen.getByRole("radio", { name: "Goals & %CS" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "All competitions" })).not.toBeChecked();
    await screen.findByRole("button", { name: "Capture Goal projection table" });
    await screen.findByRole("table", { name: "Goal projection" });
  });
  it("shows the current published short-season form and provisional depth without touching future fixtures", async () => {
    const teams = structuredClone(sample.teams);
    const form = teams[0].form!;
    form.season = "2026-27";
    form.as_at_gw = 4;
    Object.assign(form, { source: "published_team_actuals" });
    Object.assign(form.windows.last_5, {
      matches_played: 4, wins: 2, draws: 2, losses: 0, goals_for: 5, goals_against: 2,
      observations: { fixture_ids: [33, 25, 13, 4], gw_from: 1, gw_to: 4,
        provisional_matches: 1, team_xg_matches: 4, team_xgc_matches: 4 },
    });
    const before = JSON.stringify(teams);
    vi.mocked(loadFixtureMatrix).mockResolvedValueOnce({ teams, schedule, manifest: null, easeIndexFormulaVersion: "fixture-ease-v1" });
    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    const table = await screen.findByRole("table", { name: "Fixture matrix" });
    expect(within(table).getByText("2026-27 GW1–4 · 4 matches · 1 provisional")).toBeInTheDocument();
    expect(within(table).getByText(/W2 D2 L0 · 5:2/)).toBeInTheDocument();
    expect(within(table).getAllByTestId("chip").length).toBeGreaterThan(0);
    expect(JSON.stringify(teams)).toBe(before);
  });

  it("renders one row per club with per-GW chips, blank slots, and all colour sources", async () => {
    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeInTheDocument();
    const fullscreenButton = screen.getByRole("button", {
      name: "Enter Fixture matrix table fullscreen",
    });
    expect(fullscreenButton).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Filters" }).nextElementSibling).toContainElement(
      fullscreenButton,
    );
    expect(screen.getAllByRole("button", { name: /Fixture matrix table fullscreen/ })).toHaveLength(1);
    expect(screen.getAllByText("Beta").length).toBeGreaterThan(0);
    // recent form from the anchor season, one compact line
    expect(screen.getByText(/W3 D1 L1/)).toBeInTheDocument();
    // the three colour sources and the three views are reachable
    expect(screen.getByText("Opponent strength")).toBeInTheDocument();
    expect(screen.getByText("Club ease")).toBeInTheDocument();
    expect(screen.getByText("Official FDR")).toBeInTheDocument();
    expect(screen.getByText("Attack")).toBeInTheDocument();
    // per-GW pivot cells: chips for played gameweeks, blank slots for missing ones
    expect(screen.getAllByTestId("chip").length).toBeGreaterThanOrEqual(4);
    expect(screen.getAllByTestId("blank-slot").length).toBeGreaterThanOrEqual(1);
  });

  it("filters team rows with an OR multi-select and clears back to every club", async () => {
    const user = userEvent.setup();
    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    const matrix = await screen.findByRole("table", { name: "Fixture matrix" });

    const teamFilter = screen.getByRole("button", { name: /^Team filter:/ });
    expect(teamFilter).toHaveTextContent("All teams");

    await user.click(teamFilter);
    await user.type(screen.getByRole("textbox", { name: "Search teams" }), "Alpha");
    await user.click(screen.getByRole("checkbox", { name: "ALP" }));
    await user.keyboard("{Escape}");

    expect(within(matrix).getByText("Alpha")).toBeInTheDocument();
    expect(within(matrix).queryByText("Beta")).not.toBeInTheDocument();
    expect(teamFilter).toHaveTextContent("ALP");
    expect(screen.getByText("1 of 2 clubs", { exact: false })).toBeInTheDocument();

    await user.click(teamFilter);
    expect(screen.getByRole("checkbox", { name: "BET" })).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "BET" }));
    await user.keyboard("{Escape}");

    expect(within(matrix).getByText("Alpha")).toBeInTheDocument();
    expect(within(matrix).getByText("Beta")).toBeInTheDocument();
    expect(teamFilter).toHaveTextContent("2 selected");
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeDisabled();
    expect(screen.getByText(/multiple teams are selected because the renderer accepts only one club/i))
      .toBeInTheDocument();

    await user.click(teamFilter);
    await user.click(screen.getByRole("button", { name: "Clear" }));
    await user.keyboard("{Escape}");

    expect(within(matrix).getByText("Alpha")).toBeInTheDocument();
    expect(within(matrix).getByText("Beta")).toBeInTheDocument();
    expect(teamFilter).toHaveTextContent("All teams");
  });

  it("prunes unavailable permanent team codes when the forecast vintage changes", async () => {
    const user = userEvent.setup();
    vi.mocked(loadFixtureMatrix).mockResolvedValueOnce({
      teams: [
        ...sample.teams,
        {
          ...sample.teams[1],
          run_id: "zz-run",
          as_of: "2026-08-28T17:30:00+00:00",
        },
      ],
      schedule,
      manifest: null,
      easeIndexFormulaVersion: "fixture-ease-v1",
    });

    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await screen.findByText("Alpha");
    const teamFilter = screen.getByRole("button", { name: /^Team filter:/ });
    await user.click(teamFilter);
    await user.click(screen.getByRole("checkbox", { name: "ALP" }));
    await user.click(screen.getByRole("checkbox", { name: "BET" }));
    await user.keyboard("{Escape}");

    screen.getByRole("combobox", { name: "Forecast vintage" }).focus();
    await user.keyboard("{Enter}");
    await user.click(screen.getByRole("option", { name: /zz-run/ }));

    expect(await screen.findByText("Beta")).toBeInTheDocument();
    expect(screen.queryByText("Alpha")).not.toBeInTheDocument();
    expect(teamFilter).toHaveTextContent("BET");
  });

  it("adds provisional GW2 to Rolling 5 and labels the mutable team score", async () => {
    const user = userEvent.setup();
    vi.mocked(loadTeamActuals).mockResolvedValueOnce({
      ...teamActuals,
      teams: [
        {
          season: "2026-27",
          team_code: 101,
          actuals: [actual({ gw: 1, fixture: 10, goals_for: 2, goals_against: 1 })],
        },
        {
          season: "2026-27",
          team_code: 102,
          actuals: [
            actual({
              gw: 1,
              fixture: 10,
              opponent_team_code: 101,
              opponent_short_name: "ALP",
              was_home: false,
              goals_for: 1,
              goals_against: 2,
            }),
          ],
        },
      ],
    });
    vi.mocked(loadTeamProvisionalActuals).mockResolvedValueOnce({
      schema: "fpl.dashboard-team-provisional-actuals",
      json_schema_version: 1,
      captured_at: "2026-09-01T09:00:00+07:00",
      teams: [
        {
          season: "2026-27",
          team_code: 101,
          actuals: [
            actual({
              gw: 2,
              fixture: 20,
              kickoff_time: "2026-08-29T14:00:00+00:00",
              goals_for: 3,
              goals_against: 1,
            }),
          ],
        },
        {
          season: "2026-27",
          team_code: 102,
          actuals: [
            actual({
              gw: 2,
              fixture: 20,
              kickoff_time: "2026-08-29T14:00:00+00:00",
              opponent_team_code: 101,
              opponent_short_name: "ALP",
              was_home: false,
              goals_for: 1,
              goals_against: 3,
            }),
          ],
        },
      ],
    });

    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    expect(screen.getByRole("combobox", { name: "Actual scope" })).toHaveTextContent(
      "Rolling 5",
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Provisional team results are included from the live capture at 2026-09-01 02:00 UTC",
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "never used on prediction-vs-actual pages",
    );

    const alphaRow = screen.getByText("Alpha").closest("tr");
    expect(alphaRow).not.toBeNull();
    await user.click(
      within(alphaRow!).getByRole("button", { name: "Expand recent results" }),
    );
    const detail = screen.getByTestId("team-actual-details-101");
    expect(detail).toHaveTextContent(
      "shared window 2026-27 GW2 (provisional), 2026-27 GW1",
    );
    const provisionalRow = detail.querySelector<HTMLElement>('[data-actual-fixture="20"]');
    expect(provisionalRow).not.toBeNull();
    expect(within(provisionalRow!).getByText("Provisional")).toBeInTheDocument();
    const cells = within(provisionalRow!).getAllByRole("cell");
    expect(cells[3]).toHaveTextContent("3");
    expect(cells[4]).toHaveTextContent("1");
  });

  it("defaults to opponent-strength colouring: weak opponent green, strong opponent red", async () => {
    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    // Beta (model λ: scores little, concedes lots) reads ~90 -> green end
    const alphaGw1 = screen.getAllByTestId("chip").find(
      (c) => c.dataset.gw === "1" && c.closest("tr")!.textContent!.includes("Alpha"),
    )!;
    expect(alphaGw1.dataset.bucket).toBe("easier");
    expect(alphaGw1.className).toContain("bg-green");
    // Alpha (model λ: strong both ways) reads ~120 -> red end
    const betaGw1 = screen.getAllByTestId("chip").find(
      (c) => c.dataset.gw === "1" && c.closest("tr")!.textContent!.includes("Beta"),
    )!;
    expect(betaGw1.dataset.bucket).toBe("harder");
    expect(betaGw1.className).toContain("bg-red");
  });

  it("defaults the table to average opponent strength and sorts highest first", async () => {
    const { container } = render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    expect(
      screen.getByRole("columnheader", { name: /Avg Opp str \(GW1-5\)/ }),
    ).toBeInTheDocument();
    const rows = container.querySelectorAll("tbody > tr");
    const firstTeamRow = [...rows].find(
      (r) => r.textContent?.includes("Beta") || r.textContent?.includes("Alpha"),
    );
    // Beta faces strong Alpha (~120); Alpha's measured opponents are weak Beta (~90).
    expect(firstTeamRow!.textContent).toContain("Beta");
  });

  it("switches the average, card headline, and tier bucket together for every source tab", async () => {
    const user = userEvent.setup();
    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    await user.click(screen.getByRole("radio", { name: "Attack" }));
    // Under the opponent source the Attack view colours on the OPPONENT'S DEFENCE strength:
    // Beta concedes heavily (def ~82), so the column name and the card move together.
    expect(
      screen.getByRole("columnheader", { name: /Avg Opp def \(GW1-5\)/ }),
    ).toBeInTheDocument();
    const alphaAttackRow = screen.getByText("Alpha").closest("tr");
    expect(alphaAttackRow).not.toBeNull();
    const alphaAttackGw1 = within(alphaAttackRow!)
      .getAllByTestId("chip")
      .find((chip) => chip.dataset.gw === "1");
    expect(alphaAttackGw1).toHaveTextContent(/GW1 · 82/);
    expect(alphaAttackGw1).toHaveAttribute("data-bucket", "much-easier");
    expect(
      screen.getByText(/highest selected-view modelled published expected goals for at 2\.10/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: "Official FDR" }));
    expect(screen.getByRole("columnheader", { name: "Avg FDR" })).toBeInTheDocument();
    const attackWithFdr = within(alphaAttackRow!)
      .getAllByTestId("chip")
      .find((chip) => chip.dataset.gw === "1");
    expect(attackWithFdr).toHaveTextContent("FDR 2");
    expect(attackWithFdr).toHaveAttribute("data-bucket", "easier");
    expect(attackWithFdr).toHaveAccessibleName(/selected official FDR 2/i);

    await user.click(screen.getByRole("radio", { name: "10 GWs" }));
    expect(screen.getByRole("columnheader", { name: "Avg FDR" })).toBeInTheDocument();
    const scheduleOnlyAttack = within(alphaAttackRow!)
      .getAllByTestId("schedule-chip")
      .find((chip) => chip.dataset.gw === "6" && chip.textContent?.includes("BET"));
    expect(scheduleOnlyAttack).toHaveTextContent("GW6 · FDR 2");
    expect(scheduleOnlyAttack).toHaveAttribute("data-bucket", "easier");
    expect(scheduleOnlyAttack).toHaveAccessibleName(/selected metric is current official FDR 2/i);

    await user.click(screen.getByRole("radio", { name: "Club ease" }));
    await user.click(screen.getByRole("radio", { name: "Defense" }));
    expect(
      screen.getByRole("columnheader", { name: /Avg Club ease \(GW1-10\)/ }),
    ).toBeInTheDocument();
    const alphaDefenseRow = screen.getByText("Alpha").closest("tr");
    expect(alphaDefenseRow).not.toBeNull();
    const alphaDefenseGw1 = within(alphaDefenseRow!)
      .getAllByTestId("chip")
      .find((chip) => chip.dataset.gw === "1");
    expect(alphaDefenseGw1).toHaveTextContent(/GW1 · 131/);
    expect(alphaDefenseGw1).toHaveAttribute("data-bucket", "much-easier");
    expect(alphaDefenseGw1).toHaveAccessibleName(/selected club defense ease index 131/i);
  });

  it("colours Opponent strength by the opponent's defence in Attack and its attack in Defense", async () => {
    const user = userEvent.setup();
    const teams = asymLeague();
    const before = JSON.stringify(teams);
    // Preconditions on the published derivation: the asymmetry is real and the composite hides it.
    const strength = buildOpponentStrength(teams);
    expect(strength.get(202)!.leagueAverage).toBeCloseTo(1, 10);
    expect(strength.get(202)!.attackStrength).toBeCloseTo(130, 6);
    expect(strength.get(202)!.defenceStrength).toBeCloseTo(80, 6);
    expect(strength.get(204)!.attackStrength).toBeCloseTo(80, 6);
    expect(strength.get(204)!.defenceStrength).toBeCloseTo(130, 6);
    expect(strength.get(202)!.index).toBeCloseTo(101.98, 2);
    expect(strength.get(204)!.index).toBeCloseTo(101.98, 2);
    vi.mocked(loadFixtureMatrix).mockResolvedValueOnce({
      teams,
      schedule: asymSchedule(),
      manifest: null,
      easeIndexFormulaVersion: "fixture-ease-v1",
    });
    const { container } = render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Row One")).toBeInTheDocument());

    const rowOne = () => screen.getByText("Row One").closest("tr")!;
    const rowTwo = () => screen.getByText("Row Two").closest("tr")!;
    const card = (row: HTMLElement, gw: string, testId = "chip") =>
      within(row).getAllByTestId(testId).find((c) => c.dataset.gw === gw)!;
    const header = () => screen.getByRole("columnheader", { name: /^Avg Opp/ });
    const order = () =>
      [...container.querySelectorAll("tbody > tr")]
        .map((row) =>
          row.textContent?.includes("Row One")
            ? "Row One"
            : row.textContent?.includes("Row Two")
              ? "Row Two"
              : null,
        )
        .filter((name): name is "Row One" | "Row Two" => name != null);

    // Overall: the composite hides the asymmetry. Both row clubs read an average opponent (102).
    expect(header()).toHaveTextContent("Avg Opp str (GW1-5)");
    expect(
      screen.getByTitle(/Average opponent-strength index across measured GW1-5 fixture cards/),
    ).toBeInTheDocument();
    expect(card(rowOne(), "1")).toHaveTextContent(/GW1 · 102/);
    expect(card(rowOne(), "1")).toHaveAttribute("data-bucket", "average");
    expect(card(rowOne(), "1").className).not.toMatch(/bg-(green|red)/);
    expect(card(rowOne(), "1")).toHaveAccessibleName(/selected opponent strength 102/);
    expect(card(rowTwo(), "1")).toHaveAttribute("data-bucket", "average");
    expect(within(rowOne()).getByText("102.0")).toBeInTheDocument();
    expect(within(rowTwo()).getByText("102.0")).toBeInTheDocument();
    expect(screen.getByText("Green = weak opponent · Red = strong opponent")).toBeInTheDocument();

    // Attack: the OPPONENT'S DEFENCE strength. Asym concedes a lot (80) -> green for Row One;
    // Bysm defends well (130) -> red for Row Two. Header, cards, average and sort move together.
    await user.click(screen.getByRole("radio", { name: "Attack" }));
    expect(header()).toHaveTextContent("Avg Opp def (GW1-5)");
    expect(
      screen.getByTitle(
        /Average opponent defence strength across measured GW1-5 fixture cards; lower = weaker opponent defence/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Avg Opp str/ })).not.toBeInTheDocument();
    expect(card(rowOne(), "1")).toHaveTextContent(/GW1 · 80/);
    expect(card(rowOne(), "1")).toHaveAttribute("data-bucket", "much-easier");
    expect(card(rowOne(), "1").className).toContain("bg-green-600");
    expect(card(rowOne(), "1")).toHaveAccessibleName(/selected opponent defence strength 80/);
    // the full three-number breakdown stays inspectable whichever component is coloured
    expect(card(rowOne(), "1")).toHaveAccessibleName(/Opponent strength 102 · Atk 130 \/ Def 80/);
    expect(card(rowTwo(), "1")).toHaveTextContent(/GW1 · 130/);
    expect(card(rowTwo(), "1")).toHaveAttribute("data-bucket", "much-harder");
    expect(card(rowTwo(), "1").className).toContain("bg-red-600");
    expect(card(rowTwo(), "1")).toHaveAccessibleName(/selected opponent defence strength 130/);
    expect(card(rowTwo(), "1")).toHaveAccessibleName(/Opponent strength 102 · Atk 80 \/ Def 130/);
    // Row One: 80, 80, 130, 80, 80 -> 90.0. Row Two: 130, 130, 80, 130, 130 -> 120.0.
    expect(within(rowOne()).getByText("90.0")).toBeInTheDocument();
    expect(within(rowTwo()).getByText("120.0")).toBeInTheDocument();
    expect(order()).toEqual(["Row Two", "Row One"]);
    expect(
      screen.getByText("Green = weak opponent defence · Red = strong opponent defence"),
    ).toBeInTheDocument();
    // schedule-only cards beyond the modelled horizon use the same view-aware proxy
    expect(card(rowOne(), "3", "schedule-chip")).toHaveTextContent(/GW3 · 130/);
    expect(card(rowOne(), "3", "schedule-chip")).toHaveAttribute("data-bucket", "much-harder");
    expect(card(rowOne(), "3", "schedule-chip")).toHaveAccessibleName(
      /selected metric is selected-vintage opponent defence strength proxy 130 \(lower = weaker opponent defence/,
    );
    expect(card(rowOne(), "4", "schedule-chip")).toHaveTextContent(/GW4 · 80/);
    expect(card(rowOne(), "4", "schedule-chip")).toHaveAttribute("data-bucket", "much-easier");

    // Defense: the OPPONENT'S ATTACK strength. Asym attacks strongly (130) -> red for Row One;
    // Bysm attacks weakly (80) -> green for Row Two. The sort flips with it.
    await user.click(screen.getByRole("radio", { name: "Defense" }));
    expect(header()).toHaveTextContent("Avg Opp atk (GW1-5)");
    expect(
      screen.getByTitle(
        /Average opponent attack strength across measured GW1-5 fixture cards; lower = weaker opponent attack/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Avg Opp def/ })).not.toBeInTheDocument();
    expect(card(rowOne(), "1")).toHaveTextContent(/GW1 · 130/);
    expect(card(rowOne(), "1")).toHaveAttribute("data-bucket", "much-harder");
    expect(card(rowOne(), "1").className).toContain("bg-red-600");
    expect(card(rowOne(), "1")).toHaveAccessibleName(/selected opponent attack strength 130/);
    expect(card(rowOne(), "1")).toHaveAccessibleName(/Opponent strength 102 · Atk 130 \/ Def 80/);
    expect(card(rowTwo(), "1")).toHaveTextContent(/GW1 · 80/);
    expect(card(rowTwo(), "1")).toHaveAttribute("data-bucket", "much-easier");
    expect(card(rowTwo(), "1").className).toContain("bg-green-600");
    // Row One: 130, 130, 80, 130, 130 -> 120.0. Row Two: 80, 80, 130, 80, 80 -> 90.0.
    expect(within(rowOne()).getByText("120.0")).toBeInTheDocument();
    expect(within(rowTwo()).getByText("90.0")).toBeInTheDocument();
    expect(order()).toEqual(["Row One", "Row Two"]);
    expect(
      screen.getByText("Green = weak opponent attack · Red = strong opponent attack"),
    ).toBeInTheDocument();
    expect(card(rowOne(), "3", "schedule-chip")).toHaveTextContent(/GW3 · 80/);
    expect(card(rowOne(), "3", "schedule-chip")).toHaveAttribute("data-bucket", "much-easier");
    expect(card(rowOne(), "3", "schedule-chip")).toHaveAccessibleName(
      /selected metric is selected-vintage opponent attack strength proxy 80 \(lower = weaker opponent attack/,
    );

    // Back to Overall restores the composite exactly.
    await user.click(screen.getByRole("radio", { name: "Overall" }));
    expect(header()).toHaveTextContent("Avg Opp str (GW1-5)");
    expect(card(rowOne(), "1")).toHaveTextContent(/GW1 · 102/);
    expect(card(rowOne(), "1")).toHaveAttribute("data-bucket", "average");
    expect(card(rowOne(), "1")).toHaveAccessibleName(/selected opponent strength 102/);

    // The other two sources never take the opponent component, in any view.
    await user.click(screen.getByRole("radio", { name: "Club ease" }));
    await user.click(screen.getByRole("radio", { name: "Attack" }));
    expect(
      screen.getByRole("columnheader", { name: /Avg Club ease \(GW1-5\)/ }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /Avg Opp/ })).not.toBeInTheDocument();
    expect(card(rowOne(), "1")).toHaveTextContent(/GW1 · 150/);
    expect(card(rowOne(), "1")).toHaveAttribute("data-bucket", "much-easier");
    expect(card(rowOne(), "1")).toHaveAccessibleName(/selected club attack ease index 150/);
    expect(card(rowOne(), "1")).not.toHaveAccessibleName(/opponent/);
    expect(card(rowTwo(), "1")).toHaveTextContent(/GW1 · 70/);
    expect(card(rowTwo(), "1")).toHaveAttribute("data-bucket", "much-harder");
    await user.click(screen.getByRole("radio", { name: "Defense" }));
    expect(card(rowOne(), "1")).toHaveTextContent(/GW1 · 150/);
    expect(card(rowOne(), "1")).toHaveAttribute("data-bucket", "much-easier");
    await user.click(screen.getByRole("radio", { name: "Official FDR" }));
    expect(screen.getByRole("columnheader", { name: "Avg FDR" })).toBeInTheDocument();
    expect(card(rowOne(), "1")).toHaveTextContent(/GW1 · FDR 1/);
    expect(card(rowOne(), "1")).toHaveAttribute("data-bucket", "much-easier");
    expect(card(rowTwo(), "1")).toHaveTextContent(/GW1 · FDR 5/);
    expect(card(rowTwo(), "1")).toHaveAttribute("data-bucket", "much-harder");
    expect(JSON.stringify(teams)).toBe(before);
  });

  it("colours later fixtures with explicit proxies and current official FDR", async () => {
    const user = userEvent.setup();
    const { container } = render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    expect(screen.getByRole("columnheader", { name: /^GW5\b/ })).toBeInTheDocument();
    // the earliest dated kickoff of each GW shows as a compact D-MMM subtitle under the label
    expect(screen.getByRole("columnheader", { name: /^GW1\b/ })).toHaveTextContent("22-Aug");
    expect(screen.getByRole("columnheader", { name: /^GW5\b/ })).toHaveTextContent("5-Oct");
    expect(screen.queryByRole("columnheader", { name: /^GW6\b/ })).not.toBeInTheDocument();
    const firstTeamBefore = [...container.querySelectorAll("tbody > tr")].find(
      (row) => row.textContent?.includes("Beta") || row.textContent?.includes("Alpha"),
    )?.textContent;
    expect(
      screen.getByRole("columnheader", { name: /Avg Opp str \(GW1-5\)/ }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: "10 GWs" }));
    expect(screen.getByRole("columnheader", { name: /^GW10\b/ })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /^GW11\b/ })).not.toBeInTheDocument();
    const alphaRow = screen.getByText("Alpha").closest("tr");
    expect(alphaRow).not.toBeNull();
    const alphaGw6 = within(alphaRow!)
      .getAllByTestId("schedule-chip")
      .find((chip) => chip.dataset.gw === "6" && chip.textContent?.includes("BET"));
    expect(alphaGw6).toBeDefined();
    expect(alphaGw6).toHaveAttribute("data-bucket", "easier");
    expect(alphaGw6!.className).toContain("bg-green");
    expect(alphaGw6).toHaveTextContent(/GW6 · 90/);
    expect(alphaGw6).toHaveAccessibleName(
      /selected metric is selected-vintage opponent strength proxy 90.*GW1-GW4 team lambdas/i,
    );
    const gammaGw6 = within(alphaRow!)
      .getAllByTestId("schedule-chip")
      .find((chip) => chip.dataset.gw === "6" && chip.textContent?.includes("GAM"));
    expect(gammaGw6).toHaveAttribute("data-bucket", "null");
    expect(gammaGw6!.className).toContain("bg-muted");
    const betaRow = screen.getByText("Beta").closest("tr");
    expect(betaRow).not.toBeNull();
    const betaGw6 = within(betaRow!)
      .getAllByTestId("schedule-chip")
      .find((chip) => chip.dataset.gw === "6" && chip.textContent?.includes("ALP"));
    expect(betaGw6).toHaveAttribute("data-bucket", "harder");
    expect(betaGw6!.className).toContain("bg-red");
    expect(
      within(alphaRow!)
        .getAllByTestId("schedule-chip")
        .filter((chip) => chip.dataset.gw === "6"),
    ).toHaveLength(2);
    const betaAfter = screen.getByText("Beta").closest("tr");
    expect(betaAfter).not.toBeNull();
    expect(
      within(betaAfter!)
        .getAllByTestId("blank-slot")
        .some((slot) => slot.dataset.gw === "7"),
    ).toBe(true);
    const firstTeamAfter = [...container.querySelectorAll("tbody > tr")].find(
      (row) => row.textContent?.includes("Beta") || row.textContent?.includes("Alpha"),
    )?.textContent;
    expect(firstTeamAfter?.includes(firstTeamBefore?.includes("Beta") ? "Beta" : "Alpha")).toBe(true);

    await user.click(screen.getByRole("radio", { name: "Club ease" }));
    expect(
      screen.getByRole("columnheader", { name: /Avg Club ease \(GW1-10\)/ }),
    ).toBeInTheDocument();
    const easeGw6 = within(alphaRow!)
      .getAllByTestId("schedule-chip")
      .find((chip) => chip.dataset.gw === "6" && chip.textContent?.includes("BET"));
    expect(easeGw6).toHaveAttribute("data-bucket", "much-easier");
    expect(easeGw6!.className).toContain("bg-green");
    expect(easeGw6).toHaveTextContent(/GW6 · 132/);
    expect(easeGw6).toHaveAccessibleName(/fixture-ease-proxy-v1/i);

    await user.click(screen.getByRole("radio", { name: "Official FDR" }));
    expect(screen.getByRole("columnheader", { name: "Avg FDR" })).toBeInTheDocument();
    const fdrGw6 = within(alphaRow!)
      .getAllByTestId("schedule-chip")
      .find((chip) => chip.dataset.gw === "6" && chip.textContent?.includes("BET"));
    expect(fdrGw6).toHaveAttribute("data-bucket", "easier");
    expect(fdrGw6!.className).toContain("bg-green");
    expect(fdrGw6).toHaveTextContent("GW6 · FDR 2");
    expect(fdrGw6).toHaveAccessibleName(/current official FDR 2/i);

    await user.click(within(alphaRow!).getByRole("button", { name: "Expand recent results" }));
    expect(screen.getByRole("table", { name: "Alpha recent results" })).toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: "15 GWs" }));
    expect(screen.getByRole("columnheader", { name: /^GW15\b/ })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /^GW16\b/ })).not.toBeInTheDocument();
  });

  it("keeps every modelled, blank, and schedule-only GW card in identical fixed columns", async () => {
    const user = userEvent.setup();
    const { container } = render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    const expectFixedGameweekLayout = (expectedColumnCount: number) => {
      const headers = screen
        .getAllByRole("columnheader")
        .filter((header) => header.getAttribute("data-column-kind") === "gameweek");
      expect(headers).toHaveLength(expectedColumnCount);
      for (const header of headers) {
        expect(header).toHaveClass("w-20", "min-w-20", "max-w-20");
      }

      const gameweekCells = [
        ...container.querySelectorAll<HTMLElement>('td[data-column-kind="gameweek"]'),
      ];
      expect(gameweekCells.length).toBeGreaterThan(0);
      for (const cell of gameweekCells) {
        expect(cell).toHaveClass("w-20", "min-w-20", "max-w-20");
      }

      const modelledCards = screen.queryAllByTestId("chip");
      const blankCards = screen.queryAllByTestId("blank-slot");
      const scheduleCards = screen.queryAllByTestId("schedule-chip");
      expect(modelledCards.length).toBeGreaterThan(0);
      for (const card of [...modelledCards, ...blankCards, ...scheduleCards]) {
        expect(card).toHaveClass("w-16", "min-w-16", "max-w-16");
      }
      for (const stack of screen.queryAllByTestId("fixture-card-stack")) {
        expect(stack).toHaveClass("w-16", "min-w-16", "max-w-16");
      }
    };

    expectFixedGameweekLayout(5);

    await user.click(screen.getByRole("radio", { name: "10 GWs" }));
    expectFixedGameweekLayout(10);
    const gw6Proxy = screen
      .getAllByTestId("schedule-chip")
      .find((chip) => chip.dataset.gw === "6" && chip.textContent?.includes("BET"));
    expect(gw6Proxy).toHaveTextContent(/GW6 · 90/);
    expect(gw6Proxy).toHaveAccessibleName(/selected-vintage opponent strength proxy/i);

    await user.click(screen.getByRole("radio", { name: "15 GWs" }));
    expectFixedGameweekLayout(15);
    expect(screen.getByRole("columnheader", { name: /^GW15\b/ })).toHaveClass(
      "w-20",
      "min-w-20",
      "max-w-20",
    );
  });

  it("shows the shared rolling window, DGWs, nulls, and explicit season isolation", async () => {
    const user = userEvent.setup();
    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    expect(screen.getByRole("combobox", { name: "Actual scope" })).toHaveTextContent("Rolling 5");
    const alphaRow = screen.getByText("Alpha").closest("tr");
    expect(alphaRow).not.toBeNull();
    await user.click(within(alphaRow!).getByRole("button", { name: "Expand recent results" }));

    const currentDetail = screen.getByTestId("team-actual-details-101");
    expect(currentDetail).toHaveTextContent(
      "shared window 2026-27 GW6, 2026-27 GW5, 2026-27 GW4, 2026-27 GW3, 2026-27 GW2",
    );
    const currentFixtures = [
      ...currentDetail.querySelectorAll<HTMLElement>("[data-actual-fixture]"),
    ];
    expect(currentFixtures.map((row) => row.dataset.actualFixture)).toEqual([
      "602",
      "601",
      "500",
      "400",
      "300",
      "200",
    ]);
    expect(currentFixtures[0]).toHaveTextContent("GAM (A)");
    expect(currentFixtures[1]).toHaveTextContent("GW6 · 2026-09-19");
    expect(currentFixtures[1]).toHaveTextContent("BET (H)");
    expect(currentFixtures[1]).toHaveTextContent(/0\s*0\s*–\s*–\s*–\s*–/);
    expect(within(currentDetail).queryByText(/lambda|ease|probability|modelled|schedule only/i)).toBeNull();

    screen.getByRole("combobox", { name: "Actual scope" }).focus();
    await user.keyboard("{Enter}");
    await user.click(await screen.findByRole("option", { name: "2025-26" }));
    await waitFor(() => expect(screen.queryByTestId("team-actual-details-101")).toBeNull());
    const alphaPriorRow = screen.getByText("Alpha").closest("tr");
    await user.click(
      within(alphaPriorRow!).getByRole("button", { name: "Expand recent results" }),
    );
    const priorDetail = screen.getByTestId("team-actual-details-101");
    expect(priorDetail).toHaveTextContent("2025-26");
    expect(priorDetail).toHaveTextContent("GW38");
    expect(priorDetail).toHaveTextContent("OME (A)");
    expect(priorDetail).not.toHaveTextContent("GW6");
  });

  it("continues the rolling five through the prior season without per-club backfill", async () => {
    vi.mocked(loadTeamActuals).mockResolvedValueOnce({
      ...teamActuals,
      teams: [
        {
          ...teamActuals.teams[0],
          actuals: [
            actual({ gw: 35, fixture: 350, kickoff_time: "2026-05-03T15:00:00+00:00" }),
            actual({ gw: 36, fixture: 360, kickoff_time: "2026-05-10T15:00:00+00:00" }),
            actual({ gw: 37, fixture: 370, kickoff_time: "2026-05-17T15:00:00+00:00" }),
            teamActuals.teams[0].actuals[0],
          ],
        },
        {
          season: "2026-27",
          team_code: 101,
          actuals: [actual({ gw: 1, fixture: 100 })],
        },
      ],
    });
    const user = userEvent.setup();
    render(<FixtureMatrixPage />);
    await userEvent.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    const alphaRow = screen.getByText("Alpha").closest("tr");
    await user.click(within(alphaRow!).getByRole("button", { name: "Expand recent results" }));
    const detail = screen.getByTestId("team-actual-details-101");
    expect(detail).toHaveTextContent(
      "shared window 2026-27 GW1, 2025-26 GW38, 2025-26 GW37, 2025-26 GW36, 2025-26 GW35",
    );
    expect(
      [...detail.querySelectorAll<HTMLElement>("[data-actual-fixture]")].map(
        (row) => row.dataset.actualFixture,
      ),
    ).toEqual(["100", "380", "370", "360", "350"]);

    const betaRow = screen.getByText("Beta").closest("tr");
    await user.click(within(betaRow!).getByRole("button", { name: "Expand recent results" }));
    expect(screen.getByTestId("team-actual-details-102")).toHaveTextContent(
      /No ended results are available/,
    );

    screen.getByRole("combobox", { name: "Actual scope" }).focus();
    await user.keyboard("{Enter}");
    await user.click(await screen.findByRole("option", { name: "2026-27" }));
    const alphaCurrentRow = screen.getByText("Alpha").closest("tr");
    await user.click(
      within(alphaCurrentRow!).getByRole("button", { name: "Expand recent results" }),
    );
    const currentOnlyDetail = screen.getByTestId("team-actual-details-101");
    expect(currentOnlyDetail).toHaveTextContent("shared window 2026-27 GW1");
    expect(currentOnlyDetail).not.toHaveTextContent("2025-26 GW38");
  });

  it("explains when the export carries no recorded vintage", async () => {
    vi.mocked(loadFixtureMatrix).mockResolvedValueOnce({
      teams: [],
      schedule: { ...schedule, teams: [] },
      manifest: null,
      easeIndexFormulaVersion: "fixture-ease-v1",
    });
    render(<FixtureMatrixPage />);
    expect(await screen.findByText(/No recorded forecast vintages/)).toBeInTheDocument();
  });
});


it("shows saved SDP fallback and attack/defence context on modelled fixture cards", async () => {
  const teams = structuredClone(sample.teams);
  for (const team of teams) for (const fixture of team.fixtures) {
    Object.assign(fixture, { environment_selector: "SDP_INCOMPLETE_FALLBACK", stage_a_league_average_team: true });
  }
  vi.mocked(loadFixtureMatrix).mockResolvedValue({ teams, schedule, manifest: null, easeIndexFormulaVersion: "fixture-ease-v1" });
  const user = userEvent.setup();
  render(<FixtureMatrixPage />);
  await user.click(await screen.findByRole("radio", { name: "Difficulty matrix" }));
  const coverage = await screen.findByLabelText("Forecast environment coverage");
  expect(coverage).not.toBeVisible();
  await user.click(screen.getByText("Model coverage & technical notes"));
  expect(coverage).toBeVisible();
  expect(coverage).toHaveTextContent(/fallback fixtures.*cold-start/);
  const chips = screen.getAllByTestId("chip");
  expect(chips[0]).toHaveTextContent(/SDP fallback.*cold-start/);
  expect(chips[0]).toHaveAttribute("title", expect.stringMatching(/Atk .*Def .*λ for .*λ against.*incomplete/));
});

it("renders sequential compact Goal Projection (Blue->Grey) and Clean Sheet % (Green->Red) tables with fullscreen, 10-GW schedule cards, and 2-club rotation", async () => {
  const user = userEvent.setup();
  render(<FixtureMatrixPage />);
  // the page now lands on All competitions; reach the projection tables via the tab toggle
  await user.click(screen.getByRole("radio", { name: "Goals & %CS" }));
  expect(screen.getByRole("radio", { name: "Goals & %CS" })).toBeChecked();
  await screen.findByRole("button", { name: "Capture Goal projection table" });

  const goalsTable = await screen.findByRole("table", { name: "Goal projection" });
  const csTable = await screen.findByRole("table", { name: "Clean sheet %" });

  // both projection tables carry the compact D-MMM date subtitle under each dated GW header
  expect(within(goalsTable).getByRole("columnheader", { name: /^GW1\b/ })).toHaveTextContent("22-Aug");
  expect(within(goalsTable).getByRole("columnheader", { name: /^GW2\b/ })).toHaveTextContent("29-Aug");
  expect(within(csTable).getByRole("columnheader", { name: /^GW3\b/ })).toHaveTextContent("5-Sep");
  expect(within(csTable).getByRole("columnheader", { name: /^GW5\b/ })).toHaveTextContent("5-Oct");

  // Goal projection precedes Clean sheet % in document order, each with its own fullscreen button
  expect(
    goalsTable.compareDocumentPosition(csTable) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "Enter Goal projection table fullscreen" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Enter Clean sheet % table fullscreen" }),
  ).toBeInTheDocument();

  expect(within(goalsTable).getByText("Alpha")).toBeInTheDocument();
  expect(within(csTable).getByText("Beta")).toBeInTheDocument();
  expect(within(goalsTable).getAllByTestId("goals-projection-chip").length).toBeGreaterThanOrEqual(4);
  expect(within(csTable).getAllByTestId("cs-projection-chip").length).toBeGreaterThanOrEqual(4);
  expect(within(goalsTable).getAllByTestId("goals-blank-slot").length).toBeGreaterThanOrEqual(1);
  expect(within(csTable).getAllByTestId("cs-blank-slot").length).toBeGreaterThanOrEqual(1);

  // Select two clubs on the Clean Sheet % table to activate best-of-pair rotation
  await user.click(screen.getByRole("checkbox", { name: "Compare Alpha in rotation pair" }));
  await user.click(screen.getByRole("checkbox", { name: "Compare Beta in rotation pair" }));
  expect(screen.getByTestId("rotation-pair-banner")).toHaveTextContent(/Best-of-pair GK\/DEF rotation/);

  // Extend to 10 GWs and verify later-GW proxy chips derive real colour buckets rather than grey uncoloured boxes
  await user.click(screen.getByRole("radio", { name: "10 GWs" }));
  // schedule-only GW columns keep their earliest official kickoff date as the subtitle
  expect(within(goalsTable).getByRole("columnheader", { name: /^GW10\b/ })).toHaveTextContent("10-Oct");
  const goalScheduleChips = within(goalsTable).getAllByTestId("goals-schedule-chip");
  const csScheduleChips = within(csTable).getAllByTestId("cs-schedule-chip");
  expect(goalScheduleChips.length).toBeGreaterThan(0);
  expect(csScheduleChips.length).toBeGreaterThan(0);
  expect(
    goalScheduleChips.some((chip) => chip.getAttribute("data-bucket") !== "null"),
  ).toBe(true);
  expect(
    csScheduleChips.some((chip) => chip.getAttribute("data-bucket") !== "null"),
  ).toBe(true);

  // Expand Alpha row on Goal projection table to inspect form vs projected summary
  await user.click(
    within(goalsTable).getByRole("button", {
      name: "Expand Alpha goal projection results",
    }),
  );
  expect(screen.getByTestId("goals-actual-details-101")).toHaveTextContent(
    /Form \(Last 5\) vs Projected:/,
  );
});
