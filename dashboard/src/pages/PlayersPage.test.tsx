// Page smoke: the Players pivot renders from a read model without crashing -- one row
// per player of the SELECTED vintage (never one per recorded run), player filters, the
// availability overlay label, per-GW chip columns with blank slots, and expanded fixture
// observations for the selected period or the latest five ended gameweeks.

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { loadFixtureMatrix, loadNextGw, loadPlayerActuals, loadPlayerHorizons, loadPlayerProvisionalActuals, loadPlayers, loadSummary } from "@/data/load";
import playersSample from "@/data/samplePlayers.json";
import teamsSample from "@/data/sampleFixtureMatrix.json";
import nextGwSample from "@/data/sampleNextGw.json";
import horizonsSample from "@/data/samplePlayerHorizons.json";
import summarySample from "@/data/sampleSummary.json";
import { decisionPlayer } from "@/lib/__fixtures__/datedAvailability";
import type {
  NextGwPlan,
  PlayerActualFixture,
  PlayerActualsData,
  PlayerFormWindow,
  PlayerHorizonsData,
  PlayerProvisionalActualFixture,
  PlayerRecord,
  SummaryData,
  TeamFixture,
  TeamRecord,
} from "@/data/types";
import { PLAYER_HORIZON_FIELDS } from "@/data/types";
import {
  fetchManagerTeamMembers,
  type ManagerTeamPlayer,
  type ManagerTeamPreview,
} from "@/lib/planServer";
import { fetchPublicManagerTeam, type PublicManagerSquad } from "@/lib/publicManagerTeam";
import { PlayersPage } from "./PlayersPage";

const plans: NextGwPlan[] = nextGwSample.plans as unknown as NextGwPlan[];
const horizonsData: PlayerHorizonsData = {
  ...(horizonsSample as unknown as Omit<
    PlayerHorizonsData,
    "horizon_fields" | "players"
  >),
  horizon_fields: PLAYER_HORIZON_FIELDS,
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

vi.mock("@/data/load", () => ({
  loadPlayers: vi.fn(),
  loadPlayerActuals: vi.fn(),
  loadPlayerProvisionalActuals: vi.fn(),
  loadPlayerHorizons: vi.fn(),
  loadFixtureMatrix: vi.fn(),
  loadNextGw: vi.fn(),
  loadSummary: vi.fn(),
}));

vi.mock("@/lib/planServer", async () => {
  const actual = await vi.importActual<typeof import("@/lib/planServer")>("@/lib/planServer");
  return { ...actual, fetchManagerTeamMembers: vi.fn() };
});
vi.mock("@/lib/publicManagerTeam", async importOriginal => ({
  ...await importOriginal<object>(), fetchPublicManagerTeam: vi.fn(),
}));

beforeAll(() => {
  HTMLElement.prototype.hasPointerCapture = () => false;
  HTMLElement.prototype.setPointerCapture = () => undefined;
  HTMLElement.prototype.releasePointerCapture = () => undefined;
  HTMLElement.prototype.scrollIntoView = () => undefined;
});

const teamsForRunA: TeamRecord[] = teamsSample.teams.map((t) => ({ ...t, run_id: "run-a" }));

// Asymmetric opponents for the view-aware Opponent strength colouring (the same construction
// as the Fixture matrix test): Asym attack 130 / defence 80, Bysm attack 80 / defence 130,
// both composite ~102 at the league average; the symmetric row clubs pin the mean at 1.0.
const ASYM_ROW_LAMBDA = 0.9701923076923077;
function asymLeague(runId: string): TeamRecord[] {
  const l = ASYM_ROW_LAMBDA;
  const fx = (
    gw: number,
    fixture: number,
    opponent: number,
    short: string,
    wasHome: boolean,
    lambdaFor: number,
    lambdaAgainst: number,
  ): TeamFixture => ({
    gw, fixture, kickoff_time: `2026-09-${String(gw + 10).padStart(2, "0")}T14:00:00+00:00`,
    opponent_team_code: opponent, opponent_short_name: short, was_home: wasHome,
    lambda_for: lambdaFor, lambda_against: lambdaAgainst, probability_clean_sheet: null,
    attack_ease_index: null, defence_ease_index: null, overall_ease_index: null,
    ease_index_formula_version: "fixture-ease-v1", official_fdr: null, stage_a_league_average_team: false,
  });
  const record = (team_code: number, team_name: string, short_name: string, fixtures: TeamFixture[]): TeamRecord => ({
    run_id: runId, as_of: "2026-08-21T17:30:00+00:00", season: "2026-27",
    team_code, team_name, short_name, form: null, fixtures,
  });
  return [
    record(201, "Row One", "RW1", [fx(1, 1001, 202, "ASY", true, l, l), fx(2, 1002, 202, "ASY", false, l, l)]),
    record(202, "Asym", "ASY", [fx(1, 1001, 201, "RW1", false, 1.3, 1.25), fx(2, 1002, 201, "RW1", true, 1.3, 1.25)]),
    record(203, "Row Two", "RW2", [fx(1, 1003, 204, "BYS", true, l, l), fx(2, 1004, 204, "BYS", false, l, l)]),
    record(204, "Bysm", "BYS", [fx(1, 1003, 203, "RW2", false, 0.8, 1 / 1.3), fx(2, 1004, 203, "RW2", true, 0.8, 1 / 1.3)]),
  ];
}

function actualFromForm(
  form: Partial<PlayerFormWindow>,
  patch: Partial<PlayerActualFixture> = {},
): PlayerActualFixture {
  return {
    gw: 1,
    fixture: 901,
    kickoff_time: "2026-08-22T14:00:00+00:00",
    team_code: 101,
    team_short_name: "ALP",
    opponent_team_code: 102,
    opponent_short_name: "BET",
    was_home: true,
    minutes: form.minutes ?? 90,
    starts: form.starts ?? 1,
    goals_scored: form.goals_scored ?? 0,
    assists: form.assists ?? 0,
    clean_sheets: form.clean_sheets ?? 0,
    goals_conceded: form.goals_conceded ?? 0,
    saves: form.saves ?? 0,
    bonus: form.bonus ?? 0,
    bps: form.bps ?? 0,
    defensive_contribution: form.defensive_contribution ?? 0,
    expected_goals: form.expected_goals ?? null,
    expected_assists: form.expected_assists ?? null,
    expected_goals_conceded: form.expected_goals_conceded ?? null,
    points_under_rules_2026_27: form.points_under_rules_2026_27 ?? null,
    ...patch,
  };
}

function provisionalFromActual(
  source: PlayerActualFixture,
  totalPointsAsRecorded: number | null,
): PlayerProvisionalActualFixture {
  const { points_under_rules_2026_27: _replayedPoints, ...fixture } = source;
  return { ...fixture, total_points_as_recorded: totalPointsAsRecorded };
}

type PlayerWithTestActuals = PlayerRecord & { actuals: PlayerActualFixture[] };

const playersWithActuals: PlayerWithTestActuals[] = playersSample.players.map((player, index) => {
  const source = player as unknown as PlayerRecord;
  const form: Partial<PlayerFormWindow> = source.form?.windows.last_5 ?? {};
  return {
    ...source,
    actuals: [
      actualFromForm(form, {
        fixture: 901 + index,
        minutes: index === 0 ? (form.minutes ?? 90) : 0,
        starts: index === 0 ? (form.starts ?? 1) : 0,
      }),
    ],
  };
});

const actualsData: PlayerActualsData = {
  schema: "fpl.dashboard-player-actuals",
  json_schema_version: 9,
  players: playersWithActuals.map((player) => ({
    season: player.season,
    code: player.code,
    actuals: player.actuals,
  })),
};

function managerPreview(players: readonly PlayerRecord[]): ManagerTeamPreview {
  const managerPlayers: ManagerTeamPlayer[] = players.map((player, index) => ({
    element_id: 10_000 + index,
    code: player.code,
    web_name: player.web_name,
    position: player.position as ManagerTeamPlayer["position"],
    team_id: 1,
    team_code: player.team_code,
    now_cost: player.now_cost ?? 0,
    purchase_price: player.now_cost ?? 0,
    selling_price: player.now_cost ?? 0,
  }));
  return {
    capture_id: "manager-capture-1",
    captured_at: "2026-08-27T15:30:00+07:00",
    manager_id: 123456,
    entry_name: "Test XI",
    picks_event: 1,
    planning_gw: 1,
    bank_tenths: 0,
    squad_selling_value_tenths: managerPlayers.reduce(
      (total, player) => total + player.selling_price,
      0,
    ),
    free_transfers_available: 1,
    free_transfers_source: "reconstructed",
    existing_hit_points: 0,
    players: managerPlayers,
  };
}

function managerFilterPlayers(): { squad: PlayerRecord[]; outsider: PlayerRecord } {
  const source = playersWithActuals[0];
  const squad = Array.from({ length: 15 }, (_, index): PlayerRecord => ({
    ...source,
    code: 100 + index,
    web_name: `Squad ${index + 1}`,
    position: index < 5 ? "DEF" : "MID",
    now_cost: 50,
    form: source.form,
  }));
  return {
    squad,
    outsider: {
      ...source,
      code: 999,
      web_name: "Outside Defender",
      position: "DEF",
      now_cost: 50,
      form: source.form,
    },
  };
}

function publicManagerPreview(players: readonly PlayerRecord[]): PublicManagerSquad {
  return {
    schema: "fpl.public-manager-squad", schema_version: 1, source: "official_fpl_public_picks",
    manager_id: 13768, season: "2026-27", picks_event: 4, planning_gw: 5,
    picks_deadline: "2026-09-11T17:30:00Z", captured_at: "2026-09-17T10:00:00Z",
    snapshot_id: "b".repeat(64), active_chip: "freehit",
    players: players.map((player, i) => ({ element_id: i + 1, code: player.code, position: player.position, team_code: player.team_code })),
  };
}

function enableHostedImport() {
  vi.stubEnv("VITE_HOSTED_STATIC", "true");
  vi.stubEnv("VITE_PUBLIC_MANAGER_IMPORT_URL", "https://manager-api.thecometfpl.com/manager-team");
  vi.mocked(loadPlayerHorizons).mockResolvedValue({ ...horizonsData,
    players: horizonsData.players.map(player => ({ ...player,
      horizons: player.horizons.map(horizon => ({ ...horizon, gw_to: horizon.gw_to + 4 })),
    })),
  });
}

function playerWithLastFive(
  code: number,
  webName: string,
  position: string,
  form: Partial<PlayerFormWindow>,
): PlayerWithTestActuals {
  const source = playersSample.players[0] as unknown as PlayerRecord;
  if (source.form == null) throw new Error("sample player must carry observed form");
  return {
    ...source,
    code,
    web_name: webName,
    position,
    actuals: [actualFromForm({ ...source.form.windows.last_5, ...form }, { fixture: 950 + code })],
    form: {
      ...source.form,
      windows: {
        ...source.form.windows,
        last_5: { ...source.form.windows.last_5, ...form },
      },
    },
  };
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  window.localStorage.clear();
  vi.mocked(fetchManagerTeamMembers).mockReset();
  vi.mocked(fetchPublicManagerTeam).mockReset();
  vi.mocked(loadPlayers).mockResolvedValue({ players: playersWithActuals, manifest: null });
  vi.mocked(loadPlayerActuals).mockResolvedValue(actualsData);
  vi.mocked(loadPlayerProvisionalActuals).mockResolvedValue({
    schema: "fpl.dashboard-player-provisional-actuals",
    json_schema_version: 1,
    captured_at: null,
    players: [],
  });
  vi.mocked(loadPlayerHorizons).mockResolvedValue(
    horizonsData,
  );
  vi.mocked(loadFixtureMatrix).mockResolvedValue({
    teams: teamsForRunA,
    schedule: {
      schema_version: 1,
      semantics: "current_at_export_not_forecast_vintage",
      export_created_at: "2026-08-20T00:00:00+00:00",
      database_sha256: "d".repeat(64),
      teams: [],
    },
    manifest: null,
    easeIndexFormulaVersion: "fixture-ease-v1",
  });
  vi.mocked(loadNextGw).mockResolvedValue({ plans });
  vi.mocked(loadSummary).mockResolvedValue(summarySample as unknown as SummaryData);
});

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("PlayersPage", () => {
  it("shows the adjusted total and weekly xP after a dated suspension", async () => {
    const user = userEvent.setup();
    const player = decisionPlayer(playersWithActuals[0]);
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players: [player], manifest: null });
    render(<PlayersPage />);
    const header = await screen.findByRole("columnheader", { name: "5GW Adjusted xP" });
    const index = within(header.closest("table")!).getAllByRole("columnheader").indexOf(header);
    const expand = screen.getByRole("button", { name: "Expand fixtures" });
    expect(within(expand.closest("tr")!).getAllByRole("cell")[index]).toHaveTextContent("7.75");
    expect(screen.getByTitle("Adjusted xP GW2")).toHaveTextContent("4.25");
    expect(screen.getByTitle("Adjusted xP GW3")).toHaveTextContent("3.50");
    await user.click(expand);
    expect(screen.getAllByText(/No available trials this week/)).toHaveLength(1);
  });

  it("ranks one V3 basis across filters, current reports, saved sorts and vintage changes", async () => {
    const user = userEvent.setup();
    const source = playersWithActuals[0];
    function forecast(code: number, web_name: string, xp: number, adjusted: number): PlayerRecord {
      return {
        ...source, code, web_name, availability_status: "d", chance_of_playing: 75,
        availability_multiplier: .75,
        current_availability: {
          source: "FPL", season: source.season, code, status: "a", chance_of_playing_next_round: 100,
          news: "Recovered", news_added: null, captured_at: "2026-09-17T06:34:00Z", capture_id: "latest",
          source_sha256: "a".repeat(64), next_gw: 5, semantics: "current_reported_not_forecast",
        },
        fixtures: [{ ...source.fixtures[0], gw: 1, fixture: 10, expected_points: xp }],
        decision: {
          schema_version: 1, player_model: "comet_v3_full_engine", forecast_role: "primary",
          recorded_at: source.as_of, bootstrap_known_at: source.as_of, next_gw: 1,
          notice_kind: null, notice_date: null, recent: null,
          weeks: [1, 2, 3, 4, 5].map(gw => ({
            gw, schedule: gw === 1 ? "scheduled" : "blank",
            raw_xp: gw === 1 ? xp : 0, adjusted_xp: gw === 1 ? adjusted : 0,
            if_available_xp: gw === 1 ? xp : 0, input_role: gw === 1 ? "next_round" : "carried_forward",
            legs: gw === 1 ? [{ fixture: 10, date_relation: "unknown" }] : [],
          })),
        },
      };
    }
    const a = forecast(1, "Alpha", 4.16, 3.12);
    const b = { ...forecast(2, "Beta", 4, 4), availability_status: "a", availability_multiplier: 1, chance_of_playing: 100 };
    const missing = { ...forecast(3, "Unknown", 10, 7.5), decision: undefined };
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [missing, a, b, { ...source, run_id: "run-b" }], manifest: null,
    });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce({
      ...horizonsData, players: [...horizonsData.players, { ...horizonsData.players[0], run_id: "run-b" }],
    });
    render(<PlayersPage />);
    const first = () => screen.getAllByRole("button", { name: /^(Expand|Collapse) fixtures$/ })[0].closest("tr")!;
    expect(await screen.findByRole("radio", { name: "Adjusted" })).toBeChecked();
    expect(screen.getByText(/Published whole-gameweek GA probabilities stay the same when you switch xP basis/)).toBeVisible();
    expect(screen.getByRole("radiogroup", { name: /V3 player engine/ })).toHaveTextContent("V3.1 xP");
    expect(first()).toHaveTextContent("Beta");
    const fiveWeekHeader = screen.getByRole("columnheader", { name: "5GW Adjusted xP" });
    const index = within(fiveWeekHeader.closest("table")!).getAllByRole("columnheader").indexOf(fiveWeekHeader);
    expect(within(first()).getAllByRole("cell")[index]).toHaveTextContent("4.00");
    const unknown = screen.getByText("Unknown").closest("tr")!;
    expect(within(unknown).getAllByRole("cell")[index]).toHaveTextContent("–");
    expect(within(unknown).getAllByText("Missing")).toHaveLength(5);
    expect(screen.getByRole("columnheader", { name: "Raw 5GW xP/£m" })).toBeVisible();
    expect(screen.getByTestId("insight-summary-panel")).toHaveTextContent(/Beta.*Adjusted xP.*4.000/);
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeDisabled();
    expect(screen.getByText(/AI explanation is unavailable for V3/)).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "If available" }));
    expect(first()).toHaveTextContent("Alpha");
    expect(within(first()).getAllByRole("cell")[index]).toHaveTextContent("4.16");
    await user.click(within(first()).getByRole("button", { name: "Expand fixtures" }));
    expect(screen.getByText("Recovered")).toBeVisible();
    expect(screen.getByText(/Original flag/)).toHaveTextContent(/d.*75%/);
    expect(screen.getByText(/If available 4.16/)).toBeVisible();
    expect(screen.getByText(/Adjusted 3.12/)).toBeVisible();
    expect(screen.getByRole("table", { name: "Alpha recent actual fixtures" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Player" }));
    await user.click(screen.getByRole("radio", { name: "Adjusted" }));
    expect(first()).toHaveTextContent("Alpha");
    await user.click(screen.getByRole("radio", { name: "Away" }));
    expect(screen.getByText(/Raw xP only.*venue/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Compare players" }));
    expect(screen.getByText(/Select both venues to compare/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Player A" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByRole("radio", { name: "Adjusted" })).toBeChecked();
    await user.click(screen.getByRole("button", { name: "Player A" }));
    await user.keyboard("Alpha{Enter}");
    await user.click(screen.getByRole("button", { name: "Player B" }));
    await user.keyboard("Beta{Enter}");
    expect(screen.getByText("B +0.88 xP")).toBeVisible();
    expect(screen.getByText("A +0.16 xP")).toBeVisible();
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeDisabled();
    await user.click(screen.getByRole("combobox", { name: "Forecast vintage" }));
    await user.click(screen.getByRole("option", { name: /run-b/ }));
    expect(screen.getByText(/Raw xP only.*forecast/)).toBeVisible();
    expect(screen.getByText(/Comparison needs V3 weekly estimates/)).toBeVisible();
    expect(screen.queryByRole("radio", { name: "Adjusted" })).toBeNull();
  });

  it("ranks five-GW xP per current £m, retaining missing values and frozen forecasts", async () => {
    const user = userEvent.setup();
    const source = playersWithActuals[0];
    const names = ["Value leader", "Expensive", "Missing price", "Zero price", "Short forecast", "Blank horizon"];
    const costs = [50, 100, null, 0, 50, 50];
    const totals = [30, 40, 30, 30, null, 0];
    const players: PlayerRecord[] = names.map((web_name, index) => ({
      ...source, code: index + 101, web_name, now_cost: 200,
      current_price: costs[index] == null ? null : {
        source: "FPL", season: source.season, code: index + 101, now_cost: costs[index]!,
        captured_at: "2026-09-21T10:00:00Z", capture_id: "current", source_sha256: "b".repeat(64),
        semantics: "current_reported_not_forecast",
      },
    }));
    const horizons: PlayerHorizonsData = { ...horizonsData, players: players.map((player, index) => ({
      run_id: player.run_id, season: player.season, code: player.code,
      horizons: horizonsData.players[0].horizons
        .filter(h => totals[index] != null || h.gw_to < 5)
        .map(h => ({ ...h, xp: totals[index] === 0 ? 0 : h.gw_to === 5 ? totals[index]! : h.xp })),
    })) };
    const before = JSON.stringify({ players, horizons });
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce(horizons);
    render(<PlayersPage />);
    const header = await screen.findByRole("columnheader", { name: "5GW xP/£m" });
    const columnIndex = within(header.closest("table")!).getAllByRole("columnheader").indexOf(header);
    const value = (name: string) => within(screen.getByText(name).closest("tr")!).getAllByRole("cell")[columnIndex];
    expect(value("Value leader")).toHaveTextContent("6.00");
    expect(value("Expensive")).toHaveTextContent("4.00");
    expect(value("Blank horizon")).toHaveTextContent("0.00");
    for (const name of names.slice(2, 5)) expect(value(name)).toHaveTextContent("–");
    const order = () => screen.getAllByRole("button", { name: "Expand fixtures" })
      .map(button => names.find(name => button.closest("tr")!.textContent!.includes(name)));
    await user.click(within(header).getByRole("button"));
    expect(order().slice(0, 3)).toEqual(["Value leader", "Expensive", "Blank horizon"]);
    await user.click(within(header).getByRole("button"));
    expect(order().slice(0, 3)).toEqual(["Blank horizon", "Expensive", "Value leader"]);
    expect(screen.getByRole("columnheader", { name: "Player" })).toHaveClass("sticky", "left-0");
    expect(screen.getByText("Value leader").closest("td")).toHaveClass("sticky", "left-0", "bg-background");
    expect(JSON.stringify({ players, horizons })).toBe(before);
  });

  it("keeps five-GW value separate from venue/To filters and rejects a shortened forecast", async () => {
    const user = userEvent.setup();
    const source = playersWithActuals[0];
    const player: PlayerRecord = { ...source, current_price: {
      source: "FPL", season: source.season, code: source.code, now_cost: 50,
      captured_at: "2026-09-21T10:00:00Z", capture_id: "current", source_sha256: "b".repeat(64),
      semantics: "current_reported_not_forecast",
    } };
    const horizons = { ...horizonsData, players: [{ ...horizonsData.players[0], horizons:
      [2, 10, 18, 24, 30, 36].map((xp, index) => ({ ...horizonsData.players[0].horizons[0], gw_to: index + 1, xp })),
    }] };
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players: [player], manifest: null });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce(horizons);
    render(<PlayersPage />);
    expect(await screen.findByText("6.00")).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "To gameweek" }));
    await user.click(screen.getByRole("option", { name: "GW1" }));
    expect(screen.getByText("6.00")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Away" }));
    expect(screen.getByText("6.00")).toBeInTheDocument();
    await user.click(screen.getByRole("combobox", { name: "To gameweek" }));
    await user.click(screen.getByRole("option", { name: "GW6" }));
    await user.click(screen.getByRole("combobox", { name: "From gameweek" }));
    await user.click(screen.getByRole("option", { name: "GW2" }));
    expect(screen.getByText("6.80")).toBeInTheDocument(); // (36 - 2) / £5m
    await user.click(screen.getByRole("combobox", { name: "From gameweek" }));
    await user.click(screen.getByRole("option", { name: "GW3" }));
    expect(screen.getByTitle(/Unavailable: requires a complete GW3–7 forecast/)).toHaveTextContent("–");
  });

  it("displays, sorts and filters current FPL prices while preserving forecast prices and xP", async () => {
    const user = userEvent.setup();
    const players: PlayerRecord[] = playersWithActuals.map((player, index) => ({
      ...player, now_cost: index === 0 ? 48 : 60,
      current_price: {
        source: "FPL", season: player.season, code: player.code, now_cost: index === 0 ? 49 : 45,
        captured_at: "2026-09-17T13:40:49Z", capture_id: "latest", source_sha256: "b".repeat(64),
        semantics: "current_reported_not_forecast",
      },
    }));
    const before = JSON.stringify(players);
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    render(<PlayersPage />);
    expect(await screen.findByText("£4.9m")).toHaveAttribute("title", expect.stringContaining("Current FPL price"));
    expect(screen.getByText("£4.5m")).toBeInTheDocument();
    expect(screen.queryByText("£4.8m")).not.toBeInTheDocument();
    await user.click(within(screen.getByRole("columnheader", { name: "Price" })).getByRole("button"));
    const names = () => screen.getAllByRole("button", { name: "Expand fixtures" }).map(button => button.closest("tr")!.textContent);
    expect(names()[0]).toContain("Alpha"); // Current 4.9 > 4.5; forecast prices order the other way.
    await user.type(screen.getByRole("spinbutton", { name: "Maximum price in millions" }), "4.8");
    expect(screen.queryByText("Alpha")).not.toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
    expect(screen.getByText(/AI explanation is unavailable while current FPL price filters are active/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByTitle("Published xP for GW1: 7.4")).toHaveTextContent("7.4");
    expect(JSON.stringify(players)).toBe(before);
  });

  it("shows the latest FPL report in the table and expanded profile while retaining forecast xP", async () => {
    const user = userEvent.setup();
    const player = playersWithActuals[0];
    const players: PlayerRecord[] = [{ ...player, availability_status: "a", current_availability: {
      source: "FPL", season: player.season, code: player.code, status: "d",
      chance_of_playing_next_round: 75, news: "Unspecified injury", news_added: null,
      captured_at: "2026-09-17T06:34:00Z", capture_id: "latest", source_sha256: "a".repeat(64),
      next_gw: 5, semantics: "current_reported_not_forecast",
    } }];
    const before = JSON.stringify(players);
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    render(<PlayersPage />);
    expect(await screen.findByText("doubtful")).toBeInTheDocument();
    expect(screen.getByTitle(/Reported next-round chance: 75%/)).toBeInTheDocument();
    expect(screen.getByTitle("Published xP for GW1: 7.4")).toHaveTextContent("7.4");
    await user.click(screen.getByRole("button", { name: "Expand fixtures" }));
    expect(screen.getByText("Unspecified injury")).toBeInTheDocument();
    expect(screen.getByText(/FPL · 2026-27 GW5 · captured 2026-09-17 06:34 UTC/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Availability filter: All statuses" }));
    await user.click(screen.getByRole("checkbox", { name: "Doubtful" }));
    await user.keyboard("{Escape}");
    expect(screen.getByText(/AI explanation is unavailable while current FPL availability filters are active/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /^Alpha \(/ })).toBeInTheDocument();
    expect(JSON.stringify(players)).toBe(before);
  });

  it("hides unavailable players while keeping injured players, with show and reset controls", async () => {
    const user = userEvent.setup();
    const players = playersWithActuals.map((player, index) => ({
      ...player, availability_status: "a", current_availability: {
        source: "FPL" as const, season: player.season, code: player.code,
        status: index === 0 ? "u" : "i", chance_of_playing_next_round: 0,
        news: "Current FPL report", news_added: null, captured_at: "2026-09-17T06:34:00Z",
        capture_id: "latest", source_sha256: "a".repeat(64), next_gw: 5,
        semantics: "current_reported_not_forecast" as const,
      },
    }));
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    const before = JSON.stringify(players);
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Beta")).toBeInTheDocument());
    expect(screen.queryByText("Alpha")).not.toBeInTheDocument();
    expect(screen.getByText(/AI explanation is unavailable while unavailable players are hidden/)).toBeInTheDocument();
    const toggle = screen.getByRole("checkbox", { name: "Hide unavailable" });
    await user.click(toggle);
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(toggle).toBeChecked();
    expect(screen.queryByText("Alpha")).not.toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
    expect(JSON.stringify(players)).toBe(before);
  });

  it("renders the pivot: players, form columns, availability overlay, GW chips", async () => {
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    const fullscreenButton = screen.getByRole("button", {
      name: "Enter Players table fullscreen",
    });
    expect(fullscreenButton).toBeInTheDocument();
    const tableShell = fullscreenButton.closest("[data-fullscreen-mode]");
    expect(tableShell).not.toBeNull();
    expect(screen.getByRole("region", { name: "Filters" }).nextElementSibling).toBe(
      tableShell,
    );
    expect(screen.getByText("Beta")).toBeInTheDocument();
    const appHeader = screen.getByRole("columnheader", { name: "App" });
    expect(appHeader).toHaveAttribute(
      "title",
      "Observed stats from 2026-27 GW1 through 2026-27 GW1",
    );
    expect(screen.getByText("Observed stats")).toBeInTheDocument();
    expect(screen.queryByText("Actual 2026-27 GW1-1 App")).not.toBeInTheDocument();
    expect(screen.getByText("Forecast GWs")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Actual season" })).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Actual from" })).toHaveTextContent("2026-27 GW1");
    expect(screen.getByRole("combobox", { name: "Actual to" })).toHaveTextContent("2026-27 GW1");
    expect(screen.queryByRole("combobox", { name: "Past form window" })).not.toBeInTheDocument();
    expect(
      screen.getByText(/Actual from\/to sets the history for both the table and expanded players/),
    ).toBeInTheDocument();
    expect(screen.getByText(/visible players have observations from 2026-27 GW1/)).toBeInTheDocument();
    expect(screen.getByText(/leads measured observed points in the selected range/)).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /xP GW1-5/ })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^xP GW1$/ })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
    const visibleHeaders = screen
      .getAllByRole("columnheader")
      .map((header) => header.textContent?.trim());
    expect(visibleHeaders.indexOf("xP GW1")).toBe(visibleHeaders.indexOf("Pts") + 1);
    for (const name of ["P(≤2)", "P(≥2)", "P(≥4)", "P(≥6)", "P(≥10)", "P(≥15)"]) {
      expect(screen.queryByRole("columnheader", { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByText(/dense Players table omits the six overlapping/i)).not.toBeInTheDocument();
    // availability is labelled as the official overlay, never as "starts"
    expect(screen.getAllByText(/doubtful/).length).toBeGreaterThan(0);
    expect(
      screen.getByRole("spinbutton", { name: "Minimum price in millions" }),
    ).toBeInTheDocument();
    // one chip per fixture, blank slot for a gameweek with none (GW2 for Beta)
    expect(screen.getAllByTestId("chip").length).toBeGreaterThanOrEqual(4);
    expect(screen.getAllByTestId("blank-slot").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByTitle("Published xP for GW1: 7.4")).toHaveTextContent("7.4");
  });

  it("includes provisional GW2 in the default Actual scope with raw points and disables AI", async () => {
    const user = userEvent.setup();
    const alpha = playersWithActuals[0];
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: [
        {
          season: "2026-27",
          code: alpha.code,
          actuals: [
            actualFromForm({}, { gw: 1, fixture: 9101, points_under_rules_2026_27: 4 }),
          ],
        },
      ],
    });
    vi.mocked(loadPlayerProvisionalActuals).mockResolvedValueOnce({
      schema: "fpl.dashboard-player-provisional-actuals",
      json_schema_version: 1,
      captured_at: "2026-09-01T09:00:00+07:00",
      players: [
        {
          season: "2026-27",
          code: alpha.code,
          actuals: [
            provisionalFromActual(
              actualFromForm(
                {},
                {
                  gw: 2,
                  fixture: 9102,
                  kickoff_time: "2026-08-29T14:00:00+00:00",
                },
              ),
              7,
            ),
          ],
        },
      ],
    });

    render(<PlayersPage />);
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: "Actual to" })).toHaveTextContent(
        "2026-27 GW2 (provisional)",
      ),
    );
    expect(screen.getByRole("combobox", { name: "Actual from" })).toHaveTextContent(
      "2026-27 GW1",
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Provisional stats are included from the live capture at 2026-09-01 02:00 UTC",
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "never scored on prediction-vs-actual pages",
    );

    const alphaRow = screen.getByText("Alpha").closest("tr");
    expect(alphaRow).not.toBeNull();
    expect(within(alphaRow!).getByTitle(/Observed points: 11; includes raw provisional/))
      .toHaveTextContent("11");
    expect(
      within(alphaRow!).getByLabelText("includes provisional raw FPL points"),
    ).toHaveTextContent("P");
    expect(
      within(alphaRow!).getByTitle(
        "Observed points per appearance: 5.5; includes raw provisional FPL points that may change",
      ),
    ).toHaveTextContent("5.5");
    expect(
      within(alphaRow!).getByLabelText(
        "points per appearance include provisional raw FPL points",
      ),
    ).toHaveTextContent("P");
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeDisabled();
    expect(
      screen.getByText(/AI explanation is unavailable while the selected Actual range includes provisional fixtures/),
    ).toBeInTheDocument();

    await user.click(
      within(alphaRow!).getByRole("button", { name: /expand fixtures/i }),
    );
    const detail = screen.getByRole("table", { name: "Alpha recent actual fixtures" });
    const provisionalRow = within(detail).getByText(/2026-27 GW2 · ALP/).closest("tr");
    expect(provisionalRow).not.toBeNull();
    expect(within(provisionalRow!).getByText("Provisional")).toBeInTheDocument();
    expect(within(provisionalRow!).getAllByRole("cell").at(-1)).toHaveTextContent("7");
    expect(within(provisionalRow!).getAllByRole("cell").at(-1)).toHaveAttribute(
      "title",
      "Raw provisional FPL points as recorded; may change",
    );
  });

  it("filters to an exact manager squad by stable code and composes with player filters", async () => {
    const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [...squad, outsider],
      manifest: null,
    });
    vi.mocked(fetchManagerTeamMembers).mockResolvedValue(managerPreview(squad));

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Outside Defender")).toBeInTheDocument());
    await user.type(screen.getByLabelText("FPL manager ID"), "123456");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));

    expect(fetchManagerTeamMembers).toHaveBeenCalledWith("123456", "");
    await waitFor(() => expect(screen.queryByText("Outside Defender")).not.toBeInTheDocument());
    expect(screen.getAllByRole("button", { name: /expand fixtures/i })).toHaveLength(15);
    expect(
      screen.getByText("Verified 15/15 players for Test XI. 15 match the other visible filters."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeDisabled();
    expect(
      screen.getByText(/AI explanation is unavailable while the private My squad filter is active/),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Position filter:/ }));
    await user.click(screen.getByRole("checkbox", { name: "DEF" }));
    await user.keyboard("{Escape}");
    expect(screen.getAllByRole("button", { name: /expand fixtures/i })).toHaveLength(5);
    expect(screen.queryByText("Squad 6")).not.toBeInTheDocument();
    expect(screen.queryByText("Outside Defender")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Show all players" }));
    expect(await screen.findByText("Outside Defender")).toBeInTheDocument();
    expect(screen.queryByText("Squad 6")).not.toBeInTheDocument();
    expect(
      screen.queryByText(/AI explanation is unavailable while the private My squad filter is active/),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Show my squad" }));
    await waitFor(() => expect(screen.queryByText("Outside Defender")).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await screen.findByText("Outside Defender")).toBeInTheDocument();
    expect(await screen.findByText("Squad 6")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show all players" })).not.toBeInTheDocument();
  });

  it("searches player names and composes multi-select player, position, and team filters", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: /^Player name filter:/ }));
    const search = screen.getByRole("textbox", { name: "Search player names" });
    await user.type(search, "alp");
    expect(screen.getByRole("checkbox", { name: /Alpha · ALP · MID/ })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Beta · BET · GK/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /Alpha · ALP · MID/ }));
    await user.keyboard("{Escape}");

    expect(screen.getAllByText("Alpha").length).toBeGreaterThan(0);
    expect(screen.getAllByRole("button", { name: "Expand fixtures" })).toHaveLength(1);
    expect(screen.queryByText("Beta")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Player name filter:/ })).toHaveAccessibleName(
      "Player name filter: Alpha · ALP · MID",
    );
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeDisabled();
    expect(
      screen.getByText(/AI explanation is unavailable while specific player names are selected/),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Player name filter:/ }));
    expect(screen.getByRole("textbox", { name: "Search player names" })).toHaveValue("");
    await user.click(screen.getByRole("checkbox", { name: /Beta · BET · GK/ }));
    await user.keyboard("{Escape}");
    expect(screen.getByRole("button", { name: /^Player name filter:/ })).toHaveTextContent(
      "2 selected",
    );
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Position filter:/ }));
    await user.click(screen.getByRole("checkbox", { name: "MID" }));
    await user.keyboard("{Escape}");
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.queryByText("Beta")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Position filter:/ }));
    await user.click(screen.getByRole("checkbox", { name: "GK" }));
    await user.keyboard("{Escape}");
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Position filter:/ })).toHaveTextContent(
      "2 selected",
    );

    await user.click(screen.getByRole("button", { name: /^Team filter:/ }));
    await user.type(screen.getByRole("textbox", { name: "Search teams" }), "ALP");
    await user.click(screen.getByRole("checkbox", { name: "ALP" }));
    await user.keyboard("{Escape}");
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.queryByText("Beta")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Team filter:/ }));
    await user.click(screen.getByRole("checkbox", { name: "BET" }));
    await user.keyboard("{Escape}");
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Team filter:/ })).toHaveTextContent("2 selected");

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Player name filter:/ })).toHaveTextContent(
      "All players",
    );
    expect(screen.getByRole("button", { name: /^Position filter:/ })).toHaveTextContent(
      "All positions",
    );
    expect(screen.getByRole("button", { name: /^Team filter:/ })).toHaveTextContent("All teams");
  });

  it("preserves the active squad when a replacement manager fetch fails", async () => {
    const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [...squad, outsider],
      manifest: null,
    });
    vi.mocked(fetchManagerTeamMembers)
      .mockResolvedValueOnce(managerPreview(squad))
      .mockRejectedValueOnce(new Error("manager not found"));

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Outside Defender")).toBeInTheDocument());
    const managerId = screen.getByLabelText("FPL manager ID");
    await user.type(managerId, "123456");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));
    await waitFor(() => expect(screen.queryByText("Outside Defender")).not.toBeInTheDocument());

    await user.clear(managerId);
    await user.type(managerId, "654321");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "manager not found The verified My squad filter was kept unchanged.",
    );
    expect(screen.getAllByRole("button", { name: /expand fixtures/i })).toHaveLength(15);
    expect(screen.queryByText("Outside Defender")).not.toBeInTheDocument();
    expect(screen.getByText(/Verified 15\/15 players for Test XI/)).toBeInTheDocument();
  });

  it("returns to the first table page when a manager squad narrows a later page", async () => {
    const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    const extras = Array.from({ length: 44 }, (_, index): PlayerRecord => ({
      ...outsider,
      code: 1_000 + index,
      web_name: `Extra ${index + 1}`,
    }));
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [...squad, outsider, ...extras],
      manifest: null,
    });
    vi.mocked(fetchManagerTeamMembers).mockResolvedValueOnce(managerPreview(squad));

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("1–25 of 60")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("26–50 of 60")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next page" }));
    expect(await screen.findByText("51–60 of 60")).toBeInTheDocument();

    await user.type(screen.getByLabelText("FPL manager ID"), "123456");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));

    expect(await screen.findByText("Squad 1")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /expand fixtures/i })).toHaveLength(15);
    expect(screen.queryByText("No players match the current filters.")).not.toBeInTheDocument();
  });

  it("clears the private squad scope when the forecast vintage changes", async () => {
    const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    const runBPlayers = [...squad, outsider].map((player) => ({
      ...player,
      run_id: "run-b",
    }));
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [...squad, outsider, ...runBPlayers],
      manifest: null,
    });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce({
      ...horizonsData,
      players: [
        ...horizonsData.players,
        ...horizonsData.players.map((player) => ({ ...player, run_id: "run-b" })),
      ],
    });
    vi.mocked(fetchManagerTeamMembers).mockResolvedValueOnce(managerPreview(squad));

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Outside Defender")).toBeInTheDocument());
    await user.type(screen.getByLabelText("FPL manager ID"), "123456");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));
    await waitFor(() => expect(screen.queryByText("Outside Defender")).not.toBeInTheDocument());

    await user.click(screen.getByRole("combobox", { name: "Forecast vintage" }));
    await user.click(screen.getByRole("option", { name: /run-b/ }));

    expect(await screen.findByText("Outside Defender")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show all players" })).not.toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(
      "The My squad filter was cleared because the forecast vintage changed",
    );
  });

  it("removes unavailable name selections when the forecast vintage changes", async () => {
    const user = userEvent.setup();
    const runBPlayer: PlayerRecord = {
      ...playersWithActuals[1],
      run_id: "run-b",
    };
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [...playersWithActuals, runBPlayer],
      manifest: null,
    });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce({
      ...horizonsData,
      players: [
        ...horizonsData.players,
        ...horizonsData.players.map((player) => ({ ...player, run_id: "run-b" })),
      ],
    });

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: /^Player name filter:/ }));
    await user.click(screen.getByRole("checkbox", { name: /Alpha · ALP · MID/ }));
    await user.keyboard("{Escape}");
    expect(screen.queryByText("Beta")).not.toBeInTheDocument();

    await user.click(screen.getByRole("combobox", { name: "Forecast vintage" }));
    await user.click(screen.getByRole("option", { name: /run-b/ }));

    expect(await screen.findByText("Beta")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Player name filter:/ })).toHaveTextContent(
      "All players",
    );
    expect(screen.queryByText("No players match the current filters.")).not.toBeInTheDocument();
  });

  it("ignores a pending manager response after the forecast vintage changes", async () => {
    const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    const runBPlayers = [...squad, outsider].map((player) => ({
      ...player,
      run_id: "run-b",
    }));
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [...squad, outsider, ...runBPlayers],
      manifest: null,
    });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce({
      ...horizonsData,
      players: [
        ...horizonsData.players,
        ...horizonsData.players.map((player) => ({ ...player, run_id: "run-b" })),
      ],
    });
    let resolveManager!: (preview: ManagerTeamPreview) => void;
    vi.mocked(fetchManagerTeamMembers).mockReturnValueOnce(
      new Promise<ManagerTeamPreview>((resolve) => {
        resolveManager = resolve;
      }),
    );

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Outside Defender")).toBeInTheDocument());
    await user.type(screen.getByLabelText("FPL manager ID"), "123456");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));
    expect(screen.getByRole("button", { name: "Fetching squad…" })).toBeDisabled();

    await user.click(screen.getByRole("combobox", { name: "Forecast vintage" }));
    await user.click(screen.getByRole("option", { name: /run-b/ }));
    resolveManager(managerPreview(squad));

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "The My squad filter was cleared because the forecast vintage changed",
      ),
    );
    expect(screen.getByText("Outside Defender")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show all players" })).not.toBeInTheDocument();
  });

  it("rejects a partial manager-to-vintage mapping without changing the table", async () => {
    const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    const incomplete = managerPreview(squad);
    incomplete.players[14] = {
      ...incomplete.players[14],
      element_id: 99_999,
      code: 99_999,
    };
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [...squad, outsider],
      manifest: null,
    });
    vi.mocked(fetchManagerTeamMembers).mockResolvedValueOnce(incomplete);

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Outside Defender")).toBeInTheDocument());
    await user.type(screen.getByLabelText("FPL manager ID"), "123456");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "All 15 manager-squad players must match the selected forecast vintage",
    );
    expect(screen.getAllByRole("button", { name: /expand fixtures/i })).toHaveLength(16);
    expect(screen.getByText("Outside Defender")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show all players" })).not.toBeInTheDocument();
  });

  it("keeps hosted membership import disabled without a public service endpoint", async () => {
    vi.stubEnv("VITE_HOSTED_STATIC", "true");
    vi.stubEnv("VITE_PUBLIC_MANAGER_IMPORT_URL", "");
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    expect(screen.getByLabelText("FPL manager ID")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Show my squad" })).toBeDisabled();
    expect(
      screen.getByText(/Online Manager ID import is not configured/),
    ).toBeInTheDocument();
    expect(fetchManagerTeamMembers).not.toHaveBeenCalled();
    expect(fetchPublicManagerTeam).not.toHaveBeenCalled();
  });

  it("filters hosted Players to public picks without Plan Server, saved ID, or changed forecasts", async () => {
    enableHostedImport(); const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    const players = [...squad, outsider]; const before = JSON.stringify(players);
    window.localStorage.setItem("fpl-manager-id", "999999");
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    vi.mocked(fetchPublicManagerTeam).mockResolvedValue(publicManagerPreview(squad));
    render(<PlayersPage />);
    await screen.findByText("Outside Defender");
    const id = screen.getByLabelText("FPL manager ID");
    expect(id).toHaveValue("");
    await user.type(id, "13768");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));
    await waitFor(() => expect(screen.queryByText("Outside Defender")).not.toBeInTheDocument());
    expect(fetchPublicManagerTeam).toHaveBeenCalledWith("13768");
    expect(fetchManagerTeamMembers).not.toHaveBeenCalled();
    expect(screen.getAllByRole("button", { name: /expand fixtures/i })).toHaveLength(15);
    expect(screen.getByLabelText("Public squad source")).toHaveTextContent("2026-27 GW4. Next planning GW5");
    expect(screen.getByLabelText("Public squad source")).toHaveTextContent("Free Hit squad is temporary");
    expect(screen.getByLabelText("Public squad source")).toHaveTextContent("Transfers not yet public are excluded");
    expect(screen.queryByRole("button", { name: "Explain with AI" })).not.toBeInTheDocument();
    expect(window.localStorage.getItem("fpl-manager-id")).toBe("999999");
    expect(window.location.href).not.toContain("13768");
    expect(JSON.stringify(players)).toBe(before);
    await user.click(screen.getByRole("button", { name: /^Position filter:/ }));
    await user.click(screen.getByRole("checkbox", { name: "DEF" }));
    await user.keyboard("{Escape}");
    expect(screen.getAllByRole("button", { name: /expand fixtures/i })).toHaveLength(5);
    await user.click(screen.getByRole("button", { name: "Show all players" }));
    expect(await screen.findByText("Outside Defender")).toBeInTheDocument();
    expect(screen.queryByLabelText("Public squad source")).not.toBeInTheDocument();
  });

  it.each(["network", "mapping", "vintage"])("keeps an active public membership after a %s failure", async issue => {
    enableHostedImport(); const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players: [...squad, outsider], manifest: null });
    const preview = publicManagerPreview(squad);
    vi.mocked(fetchPublicManagerTeam).mockResolvedValueOnce(preview);
    if (issue === "network") vi.mocked(fetchPublicManagerTeam).mockRejectedValueOnce(new Error("service unavailable"));
    else if (issue === "mapping") vi.mocked(fetchPublicManagerTeam).mockResolvedValueOnce({ ...preview, players: preview.players.slice(1) });
    else vi.mocked(fetchPublicManagerTeam).mockResolvedValueOnce({ ...preview, planning_gw: 6 });
    render(<PlayersPage />);
    await screen.findByText("Outside Defender");
    await user.type(screen.getByLabelText("FPL manager ID"), "13768");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));
    await waitFor(() => expect(screen.queryByText("Outside Defender")).not.toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Show my squad" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The verified My squad filter was kept unchanged");
    expect(screen.getAllByRole("button", { name: /expand fixtures/i })).toHaveLength(15);
    expect(fetchManagerTeamMembers).not.toHaveBeenCalled();
  });

  it("discards a pending public response after a forecast-vintage change", async () => {
    enableHostedImport(); const user = userEvent.setup();
    const { squad, outsider } = managerFilterPlayers();
    const first = [...squad, outsider];
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players: [...first, ...first.map(player => ({ ...player, run_id: "run-b" }))], manifest: null });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce({ ...horizonsData, players: ["run-a", "run-b"].flatMap(runId => horizonsData.players.map(player => ({ ...player, run_id: runId, horizons: player.horizons.map(h => ({ ...h, gw_to: h.gw_to + 4 })) }))) });
    let resolveManager!: (preview: PublicManagerSquad) => void;
    vi.mocked(fetchPublicManagerTeam).mockReturnValueOnce(new Promise(resolve => { resolveManager = resolve; }));
    render(<PlayersPage />);
    await screen.findByText("Outside Defender");
    await user.type(screen.getByLabelText("FPL manager ID"), "13768");
    await user.click(screen.getByRole("button", { name: "Show my squad" }));
    await user.click(screen.getByRole("combobox", { name: "Forecast vintage" }));
    await user.click(screen.getByRole("option", { name: /run-b/ }));
    resolveManager(publicManagerPreview(squad));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("forecast vintage changed"));
    expect(screen.getByText("Outside Defender")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show all players" })).not.toBeInTheDocument();
    expect(fetchManagerTeamMembers).not.toHaveBeenCalled();
  });

  it("switches the Players-only observed columns between Overall, Attack, and Defense", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    // Overall is genuinely balanced: common, attack, and defense form are all present.
    for (const name of ["Starts", "G", "xGI", "xG/90", "xA/90", "xGI/90", "CS", "GC", "Saves/App", "DC/App", "xGC/App", "BPS/App", "Pts/App"]) {
      expect(screen.getByRole("columnheader", { name })).toBeInTheDocument();
    }
    let headers = screen.getAllByRole("columnheader").map((header) => header.textContent?.trim());
    expect(headers.slice(headers.indexOf("xA"), headers.indexOf("xA") + 3)).toEqual([
      "xA",
      "xGI",
      "xG/90",
    ]);
    expect(headers.slice(headers.indexOf("xG/90"), headers.indexOf("xG/90") + 3)).toEqual([
      "xG/90",
      "xA/90",
      "xGI/90",
    ]);
    expect(screen.getByRole("columnheader", { name: "BPS/App" }).querySelector("span")).toHaveAttribute(
      "title",
      "Average observed BPS per appearance between the selected Actual Season–GW endpoints (total BPS divided by appearances); each played double-gameweek leg counts once and DNPs are excluded",
    );
    expect(
      within(screen.getByText("Alpha").closest("tr")!).getByTitle(
        "Observed BPS per appearance: 90.0 (90 total BPS across 1 appearance)",
      ),
    ).toHaveTextContent("90.0");
    expect(
      within(screen.getByText("Alpha").closest("tr")!).getByTitle(
        "Observed xGI/match (≥30m): 2.70",
      ),
    ).toHaveTextContent("2.70");
    expect(
      within(screen.getByText("Alpha").closest("tr")!).getByTitle(
        "Observed xGI/90 (xG/90 + xA/90): 0.54",
      ),
    ).toHaveTextContent("0.54");
    expect(headers.slice(headers.indexOf("BPS/App"), headers.indexOf("BPS/App") + 4)).toEqual([
      "BPS/App",
      "Pts/App",
      "Pts",
      "xP GW1",
    ]);

    await user.click(screen.getByRole("radio", { name: "Defense" }));
    expect(screen.queryByRole("columnheader", { name: "G" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "xG/90" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "xGI/90" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "xGI" })).not.toBeInTheDocument();
    for (const name of ["CS", "GC", "Saves/App", "DC/App", "xGC/App", "Bonus", "BPS/App", "Pts/App", "Pts"]) {
      expect(screen.getByRole("columnheader", { name })).toBeInTheDocument();
    }

    await user.click(screen.getByRole("radio", { name: "Attack" }));
    expect(screen.queryByRole("columnheader", { name: "CS" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "xGC/App" })).not.toBeInTheDocument();
    for (const name of ["G", "A", "xG", "xA", "xGI", "xG/90", "xA/90", "xGI/90", "Bonus", "BPS/App", "Pts/App", "Pts"]) {
      expect(screen.getByRole("columnheader", { name })).toBeInTheDocument();
    }
    headers = screen.getAllByRole("columnheader").map((header) => header.textContent?.trim());
    expect(headers.slice(headers.indexOf("xA"), headers.indexOf("xA") + 3)).toEqual([
      "xA",
      "xGI",
      "xG/90",
    ]);
    expect(headers.slice(headers.indexOf("xG/90"), headers.indexOf("xG/90") + 3)).toEqual([
      "xG/90",
      "xA/90",
      "xGI/90",
    ]);
  });

  it("keeps observed xGI measured-zero distinct from a missing xG or xA component", async () => {
    const user = userEvent.setup();
    const players = [
      playerWithLastFive(11, "Zero xGI", "MID", {
        expected_goals: 0,
        expected_assists: 0,
      }),
      playerWithLastFive(12, "Missing xGI", "MID", {
        expected_goals: 0.4,
        expected_assists: null,
      }),
      playerWithLastFive(13, "Positive xGI", "MID", {
        expected_goals: 0.4,
        expected_assists: 0.3,
      }),
    ];
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: players.map((player) => ({
        season: player.season,
        code: player.code,
        actuals: player.actuals,
      })),
    });

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Zero xGI")).toBeInTheDocument());

    expect(
      within(screen.getByText("Zero xGI").closest("tr")!).getByTitle(
        "Observed xGI/match (≥30m): 0.00",
      ),
    ).toHaveTextContent("0.00");
    expect(
      within(screen.getByText("Missing xGI").closest("tr")!).getByTitle(
        "xGI average is unavailable because no match with ≥30 minutes and both xG and xA measured exists in this scope",
      ),
    ).toHaveTextContent("–");
    expect(
      within(screen.getByText("Positive xGI").closest("tr")!).getByTitle(
        "Observed xGI/match (≥30m): 0.70",
      ),
    ).toHaveTextContent("0.70");
    expect(
      within(screen.getByText("Zero xGI").closest("tr")!).getByTitle(
        "Observed xGI/90 (xG/90 + xA/90): 0.00",
      ),
    ).toHaveTextContent("0.00");
    expect(
      within(screen.getByText("Missing xGI").closest("tr")!).getByTitle(
        "xGI/90 is unmeasured because observed xG/90 or xA/90 is unavailable",
      ),
    ).toHaveTextContent("–");
    expect(
      within(screen.getByText("Positive xGI").closest("tr")!).getByTitle(
        "Observed xGI/90 (xG/90 + xA/90): 0.14",
      ),
    ).toHaveTextContent("0.14");

    const xgiHeader = screen.getByRole("columnheader", { name: "xGI" });
    const table = xgiHeader.closest("table")!;
    const order = () =>
      [...table.querySelectorAll("tbody > tr")]
        .map((row) =>
          ["Zero xGI", "Missing xGI", "Positive xGI"].find((name) =>
            row.textContent?.includes(name),
          ),
        )
        .filter((name): name is string => name != null);

    await user.click(within(xgiHeader).getByRole("button"));
    expect(order()).toEqual(["Positive xGI", "Zero xGI", "Missing xGI"]);
    await user.click(within(xgiHeader).getByRole("button"));
    expect(order()).toEqual(["Zero xGI", "Positive xGI", "Missing xGI"]);

    const xgiPer90Header = screen.getByRole("columnheader", { name: "xGI/90" });
    await user.click(within(xgiPer90Header).getByRole("button"));
    expect(order()).toEqual(["Positive xGI", "Zero xGI", "Missing xGI"]);
    await user.click(within(xgiPer90Header).getByRole("button"));
    expect(order()).toEqual(["Zero xGI", "Positive xGI", "Missing xGI"]);
  });

  it("averages xG, xA, and xGI over >=30-minute matches while leaving per-90 rates on all appearances", async () => {
    const starter = playerWithLastFive(21, "Starter Cameo", "MID", {});
    const cameoOnly = playerWithLastFive(22, "Cameo Only", "MID", {});
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [starter, cameoOnly],
      manifest: null,
    });
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: [
        {
          season: starter.season,
          code: starter.code,
          actuals: [
            actualFromForm({}, { gw: 1, fixture: 911, minutes: 90, expected_goals: 0.6, expected_assists: 0.2 }),
            actualFromForm({}, { gw: 2, fixture: 912, minutes: 30, expected_goals: 0.2, expected_assists: 0.4 }),
            actualFromForm({}, { gw: 3, fixture: 913, minutes: 15, expected_goals: 1.0, expected_assists: 0.5 }),
          ],
        },
        {
          season: cameoOnly.season,
          code: cameoOnly.code,
          actuals: [
            actualFromForm({}, { gw: 1, fixture: 921, minutes: 20, expected_goals: 0.4, expected_assists: 0.2 }),
          ],
        },
      ],
    });

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Starter Cameo")).toBeInTheDocument());

    const starterRow = screen.getByText("Starter Cameo").closest("tr")!;
    // 30+ min matches only: GW1 (0.6/0.2) and GW2 (0.2/0.4) -> means 0.40, 0.30, 0.70.
    expect(within(starterRow).getByTitle("Observed xG/match (≥30m): 0.40")).toHaveTextContent("0.40");
    expect(within(starterRow).getByTitle("Observed xA/match (≥30m): 0.30")).toHaveTextContent("0.30");
    expect(within(starterRow).getByTitle("Observed xGI/match (≥30m): 0.70")).toHaveTextContent("0.70");
    // Per-90 keeps all appearances (>=1m): (0.6+0.2+1.0)/135*90 = 1.20, (0.2+0.4+0.5)/135*90 = 0.7333 -> 1.93.
    expect(within(starterRow).getByTitle("Observed xGI/90 (xG/90 + xA/90): 1.93")).toHaveTextContent("1.93");

    const cameoRow = screen.getByText("Cameo Only").closest("tr")!;
    expect(
      within(cameoRow).getByTitle(
        "xG average is unavailable because no measured match with ≥30 minutes played exists in this scope",
      ),
    ).toHaveTextContent("–");
    expect(
      within(cameoRow).getByTitle(
        "xGI average is unavailable because no match with ≥30 minutes and both xG and xA measured exists in this scope",
      ),
    ).toHaveTextContent("–");
  });

  it("shows and sorts BPS per appearance rather than cumulative BPS", async () => {
    const user = userEvent.setup();
    const highAverage = playerWithLastFive(31, "High average", "MID", {});
    const highTotal = playerWithLastFive(32, "High total", "MID", {});
    const missing = playerWithLastFive(33, "Missing BPS", "MID", {});
    const players = [highAverage, highTotal, missing];
    const actuals = new Map<number, PlayerActualFixture[]>([
      [
        highAverage.code,
        [actualFromForm({}, { fixture: 981, minutes: 90, starts: 1, bps: 30 })],
      ],
      [
        highTotal.code,
        [982, 983, 984, 985].map((fixture) =>
          actualFromForm({}, { fixture, minutes: 90, starts: 1, bps: 10 }),
        ),
      ],
      [
        missing.code,
        [actualFromForm({}, { fixture: 986, minutes: 90, starts: 1, bps: null })],
      ],
    ]);
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: players.map((player) => ({
        season: player.season,
        code: player.code,
        actuals: actuals.get(player.code) ?? [],
      })),
    });

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("High average")).toBeInTheDocument());

    expect(
      within(screen.getByText("High average").closest("tr")!).getByTitle(
        "Observed BPS per appearance: 30.0 (30 total BPS across 1 appearance)",
      ),
    ).toHaveTextContent("30.0");
    expect(
      within(screen.getByText("High total").closest("tr")!).getByTitle(
        "Observed BPS per appearance: 10.0 (40 total BPS across 4 appearances)",
      ),
    ).toHaveTextContent("10.0");
    expect(
      within(screen.getByText("Missing BPS").closest("tr")!).getByTitle(
        "BPS per appearance is unavailable because no complete appeared-fixture BPS evidence exists",
      ),
    ).toHaveTextContent("–");

    const header = screen.getByRole("columnheader", { name: "BPS/App" });
    const table = header.closest("table")!;
    const order = () =>
      [...table.querySelectorAll("tbody > tr")]
        .map((row) =>
          ["High average", "High total", "Missing BPS"].find((name) =>
            row.textContent?.includes(name),
          ),
        )
        .filter((name): name is string => name != null);

    await user.click(within(header).getByRole("button"));
    expect(order()).toEqual(["High average", "High total", "Missing BPS"]);
    await user.click(within(header).getByRole("button"));
    expect(order()).toEqual(["High total", "High average", "Missing BPS"]);
  });

  it("shows and sorts defensive and points rates over appeared fixture legs", async () => {
    const user = userEvent.setup();
    const highAverage = playerWithLastFive(41, "High rate keeper", "GK", {});
    const highTotal = playerWithLastFive(42, "High total keeper", "GK", {});
    const missing = playerWithLastFive(43, "Missing rate keeper", "GK", {});
    const defender = playerWithLastFive(44, "DC defender", "DEF", {});
    const players = [highAverage, highTotal, missing, defender];
    const actuals = new Map<number, PlayerActualFixture[]>([
      [
        highAverage.code,
        [
          actualFromForm({}, {
            fixture: 991,
            saves: 6,
            expected_goals_conceded: 0.4,
            points_under_rules_2026_27: 9,
          }),
          actualFromForm({}, {
            fixture: 992,
            minutes: 0,
            starts: 0,
            saves: 99,
            expected_goals_conceded: 99,
            points_under_rules_2026_27: -1,
          }),
        ],
      ],
      [
        highTotal.code,
        [
          actualFromForm({}, {
            fixture: 993,
            saves: 4,
            expected_goals_conceded: 2,
            points_under_rules_2026_27: 6,
          }),
          actualFromForm({}, {
            fixture: 994,
            saves: 4,
            expected_goals_conceded: null,
            points_under_rules_2026_27: 6,
          }),
        ],
      ],
      [
        missing.code,
        [actualFromForm({}, {
          fixture: 995,
          saves: null,
          expected_goals_conceded: null,
          points_under_rules_2026_27: null,
        })],
      ],
      [
        defender.code,
        [
          actualFromForm({}, {
            fixture: 996,
            defensive_contribution: 8,
            expected_goals_conceded: 0.6,
            points_under_rules_2026_27: 2,
          }),
          actualFromForm({}, {
            fixture: 997,
            defensive_contribution: 4,
            expected_goals_conceded: 1,
            points_under_rules_2026_27: 2,
          }),
        ],
      ],
    ]);
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: players.map((player) => ({
        season: player.season,
        code: player.code,
        actuals: actuals.get(player.code) ?? [],
      })),
    });

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("High rate keeper")).toBeInTheDocument());
    await user.click(screen.getByRole("radio", { name: "Defense" }));

    const highAverageRow = screen.getByText("High rate keeper").closest("tr")!;
    expect(within(highAverageRow).getByTitle("Observed Saves/App: 6.0"))
      .toHaveTextContent("6.0");
    expect(within(highAverageRow).getByTitle("Observed xGC/App: 0.40"))
      .toHaveTextContent("0.40");
    expect(within(highAverageRow).getByTitle("Observed finalized replayed points: 8"))
      .toHaveTextContent("8");
    expect(
      within(highAverageRow).getByTitle(
        "Observed finalized replayed points per appearance: 9.0",
      ),
    ).toHaveTextContent("9.0");

    const highTotalRow = screen.getByText("High total keeper").closest("tr")!;
    expect(within(highTotalRow).getByTitle("Observed Saves/App: 4.0"))
      .toHaveTextContent("4.0");
    expect(within(highTotalRow).getByTitle("Observed xGC/App: 2.00"))
      .toHaveTextContent("2.00");
    expect(
      within(highTotalRow).getByTitle(
        "Observed finalized replayed points per appearance: 6.0",
      ),
    ).toHaveTextContent("6.0");

    const defenderRow = screen.getByText("DC defender").closest("tr")!;
    expect(within(defenderRow).getByTitle("Observed DC/App: 6.0"))
      .toHaveTextContent("6.0");
    const missingRow = screen.getByText("Missing rate keeper").closest("tr")!;
    expect(
      within(missingRow).getByTitle(
        "Saves/App is unavailable because no complete appeared-fixture saves evidence exists",
      ),
    ).toHaveTextContent("–");
    expect(
      within(missingRow).getByTitle(
        "Points per appearance are unavailable because no complete appeared-fixture points evidence exists",
      ),
    ).toHaveTextContent("–");

    const savesHeader = screen.getByRole("columnheader", { name: "Saves/App" });
    const table = savesHeader.closest("table")!;
    const names = [
      "High rate keeper",
      "High total keeper",
      "Missing rate keeper",
      "DC defender",
    ];
    const order = () =>
      [...table.querySelectorAll("tbody > tr")]
        .map((row) => names.find((name) => row.textContent?.includes(name)))
        .filter((name): name is string => name != null);

    await user.click(within(savesHeader).getByRole("button"));
    expect(order().slice(0, 2)).toEqual(["High rate keeper", "High total keeper"]);
    expect(new Set(order().slice(-2))).toEqual(new Set(["Missing rate keeper", "DC defender"]));
    await user.click(within(savesHeader).getByRole("button"));
    expect(order().slice(0, 2)).toEqual(["High total keeper", "High rate keeper"]);
    expect(new Set(order().slice(-2))).toEqual(new Set(["Missing rate keeper", "DC defender"]));

    const pointsHeader = screen.getByRole("columnheader", { name: "Pts/App" });
    await user.click(within(pointsHeader).getByRole("button"));
    expect(order()).toEqual([
      "High rate keeper",
      "High total keeper",
      "DC defender",
      "Missing rate keeper",
    ]);
    await user.click(within(pointsHeader).getByRole("button"));
    expect(order()).toEqual([
      "DC defender",
      "High total keeper",
      "High rate keeper",
      "Missing rate keeper",
    ]);
  });

  it("distinguishes measured zero, unmeasured, and position-inapplicable defense form", async () => {
    const user = userEvent.setup();
    const players = [
      playerWithLastFive(11, "Null Defender", "DEF", {
        clean_sheets: 0,
        goals_conceded: 4,
        saves: 0,
        defensive_contribution: 0,
        expected_goals_conceded: null,
      }),
      playerWithLastFive(12, "Keeper", "GK", {
        clean_sheets: 2,
        goals_conceded: 3,
        saves: 12,
        defensive_contribution: 0,
        expected_goals_conceded: 1.2,
      }),
      playerWithLastFive(13, "Measured Defender", "DEF", {
        clean_sheets: 1,
        goals_conceded: 2,
        saves: 0,
        defensive_contribution: 17,
        expected_goals_conceded: 2.4,
      }),
      playerWithLastFive(14, "Midfielder", "MID", {
        clean_sheets: 1,
        goals_conceded: 7,
        saves: 0,
        defensive_contribution: 9,
        expected_goals_conceded: 3.1,
      }),
    ];
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: players.map((player) => ({
        season: player.season,
        code: player.code,
        actuals: player.actuals,
      })),
    });
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Null Defender")).toBeInTheDocument());
    await user.click(screen.getByRole("radio", { name: "Defense" }));

    const nullDefenderRow = screen.getByText("Null Defender").closest("tr")!;
    expect(within(nullDefenderRow).getByTitle("Observed CS: 0")).toHaveTextContent("0");
    expect(within(nullDefenderRow).getByTitle("Saves/App is not applicable to DEF")).toHaveTextContent(
      "–",
    );
    expect(
      within(nullDefenderRow).getByTitle(
        "xGC/App is unavailable because no measured appeared-fixture xGC evidence exists",
      ),
    ).toHaveTextContent("–");
    const keeperRow = screen.getByText("Keeper").closest("tr")!;
    expect(within(keeperRow).getByTitle("Observed GC: 3")).toHaveTextContent("3");
    expect(within(keeperRow).getByTitle("Observed Saves/App: 12.0")).toHaveTextContent("12.0");
    expect(within(keeperRow).getByTitle("Observed xGC/App: 1.20")).toHaveTextContent("1.20");
    expect(within(keeperRow).getByTitle("DC/App is not applicable to GK")).toHaveTextContent("–");
    const midfielderRow = screen.getByText("Midfielder").closest("tr")!;
    expect(within(midfielderRow).getByTitle("Observed DC/App: 9.0")).toHaveTextContent("9.0");
    for (const metric of ["GC", "Saves/App", "xGC/App"]) {
      expect(
        within(midfielderRow).getByTitle(`${metric} is not applicable to MID`),
      ).toHaveTextContent("–");
    }

    // Undefined/inapplicable values stay last in either sort direction.
    const xgc = screen.getByRole("columnheader", { name: "xGC/App" });
    const table = xgc.closest("table")!;
    const order = () =>
      [...table.querySelectorAll("tbody > tr")]
        .map((row) =>
          ["Null Defender", "Keeper", "Measured Defender", "Midfielder"].find((name) =>
            row.textContent?.includes(name),
          ),
        )
        .filter((name): name is string => name != null);
    await user.click(within(xgc).getByRole("button"));
    const firstDirection = order();
    expect(new Set(firstDirection.slice(-2))).toEqual(new Set(["Null Defender", "Midfielder"]));
    await user.click(within(xgc).getByRole("button"));
    const secondDirection = order();
    expect(new Set(secondDirection.slice(-2))).toEqual(new Set(["Null Defender", "Midfielder"]));
    expect(secondDirection.slice(0, 2)).toEqual(firstDirection.slice(0, 2).reverse());
  });

  it("derives fallback bounds from horizons and never substitutes another vintage", async () => {
    const user = userEvent.setup();
    const duplicated = [
      ...playersWithActuals,
      ...playersWithActuals.map((p, index) => ({
        ...p,
        run_id: "run-b",
        // An empty fixture list must not contaminate the whole run with a synthetic GW0.
        fixtures:
          index === 0
            ? []
            : p.fixtures.map((fixture) => ({ ...fixture, gw: fixture.gw + 1 })),
      })),
    ];
    const runBHorizons = horizonsData.players.map((player) => ({
      ...player,
      run_id: "run-b",
      horizons: player.horizons.slice(0, 3).map((horizon, index) => ({
        ...horizon,
        gw_to: index + 2,
        ...(player.code === 1 && index === 2 ? { p_ge_6: 0.93 } : {}),
      })),
    }));
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players: duplicated, manifest: null });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce({
      ...horizonsData,
      players: [
        ...horizonsData.players,
        ...runBHorizons,
      ],
    });
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    expect(screen.getAllByText("Alpha").length).toBe(1);
    expect(screen.getAllByText("Beta").length).toBe(1);
    // the vintage selector appears and names the default architecture
    const vintage = screen.getByRole("combobox", { name: "Forecast vintage" });
    await user.click(vintage);
    await user.click(screen.getByRole("option", { name: /run-b/ }));
    await waitFor(() =>
      expect(screen.getByRole("combobox", { name: "From gameweek" })).toHaveTextContent("GW2"),
    );
    expect(screen.getByRole("combobox", { name: "To gameweek" })).toHaveTextContent("GW4");
    const alpha = screen.getByText("Alpha").closest("tr")!;
    expect(within(alpha).getByText("17.0")).toBeInTheDocument();
  });

  it("selects the exact cumulative xP endpoint without directing readers to retired analytics", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeInTheDocument();
    const alpha = () => screen.getByText("Alpha").closest("tr")!;
    expect(screen.getByTestId("insight-summary-panel")).not.toHaveTextContent(/Player analytics/i);
    expect(within(alpha()).getByText("27.0")).toBeInTheDocument();

    await user.click(screen.getByRole("combobox", { name: "To gameweek" }));
    await user.click(screen.getByRole("option", { name: "GW1" }));
    expect(screen.queryByRole("columnheader", { name: "xP GW1-1" })).not.toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /^xP GW1$/ })).toBeInTheDocument();
    expect(within(alpha()).getByText("7.4")).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "P(≥6)" })).not.toBeInTheDocument();
  });

  it("changes exact Actual endpoints independently from forecast GWs and resets both", async () => {
    const user = userEvent.setup();
    const players = playersWithActuals.map((player, index) => ({
      ...player,
      actuals:
        index === 0
          ? [
              actualFromForm({ goals_scored: 1 }, { gw: 1, fixture: 971 }),
              actualFromForm({ goals_scored: 2 }, { gw: 2, fixture: 972 }),
            ]
          : [actualFromForm({}, { gw: 1, fixture: 973, minutes: 0, starts: 0 })],
    }));
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: players.map((player) => ({
        season: player.season,
        code: player.code,
        actuals: player.actuals,
      })),
    });
    render(<PlayersPage />);
    await waitFor(() =>
      expect(screen.getByText("2026-27 GW1 → 2026-27 GW2")).toBeInTheDocument(),
    );

    const forecastFrom = screen.getByRole("combobox", { name: "From gameweek" });
    const forecastTo = screen.getByRole("combobox", { name: "To gameweek" });
    const alpha = () => screen.getByText("Alpha").closest("tr")!;
    expect(within(alpha()).getByTitle("Observed G: 3")).toHaveTextContent("3");

    await user.click(screen.getByRole("combobox", { name: "Actual from" }));
    await user.click(screen.getByRole("option", { name: "2026-27 GW2" }));
    expect(screen.getByRole("combobox", { name: "Actual from" })).toHaveTextContent(
      "2026-27 GW2",
    );
    expect(screen.getByRole("columnheader", { name: "App" })).toHaveAttribute(
      "title",
      "Observed stats from 2026-27 GW2 through 2026-27 GW2",
    );
    expect(within(alpha()).getByTitle("Observed G: 2")).toHaveTextContent("2");
    expect(forecastFrom).toHaveTextContent("GW1");
    expect(forecastTo).toHaveTextContent("GW5");

    await user.click(forecastTo);
    await user.click(screen.getByRole("option", { name: "GW1" }));
    expect(screen.getByRole("combobox", { name: "Actual from" })).toHaveTextContent("2026-27 GW2");

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByRole("combobox", { name: "Actual from" })).toHaveTextContent("2026-27 GW1");
    expect(screen.getByRole("combobox", { name: "Actual to" })).toHaveTextContent("2026-27 GW2");
    expect(forecastTo).toHaveTextContent("GW5");
  });

  it("filters minimum minutes per game over played fixtures in the selected Actual range", async () => {
    const user = userEvent.setup();
    const source = playersWithActuals[0];
    const threeAppearances: PlayerRecord = {
      ...source,
      code: 31,
      web_name: "Three appearances",
      avg_minutes_last_5: 10,
    };
    const fiveAppearances: PlayerRecord = {
      ...source,
      code: 32,
      web_name: "Five appearances",
      avg_minutes_last_5: 90,
    };
    const noAppearances: PlayerRecord = {
      ...source,
      code: 33,
      web_name: "No appearances",
      avg_minutes_last_5: 90,
    };
    const actualRows = (
      player: PlayerRecord,
      minutes: readonly number[],
      fixtureBase: number,
    ) => ({
      season: player.season,
      code: player.code,
      actuals: minutes.map((value, index) =>
        actualFromForm(
          {},
          {
            gw: index + 1,
            fixture: fixtureBase + index,
            minutes: value,
            starts: value > 0 ? 1 : 0,
          },
        ),
      ),
    });
    vi.mocked(loadPlayers).mockResolvedValueOnce({
      players: [threeAppearances, fiveAppearances, noAppearances],
      manifest: null,
    });
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: [
        actualRows(threeAppearances, [90, 90, 90, 0, 0], 3100),
        actualRows(fiveAppearances, [70, 70, 70, 70, 70], 3200),
        actualRows(noAppearances, [0, 0, 0, 0, 0], 3300),
      ],
    });

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Three appearances")).toBeInTheDocument());
    expect(screen.getByText("Min min/g")).toBeInTheDocument();
    const minimum = screen.getByRole("spinbutton", {
      name: "Minimum observed minutes per game played in selected Actual range",
    });

    await user.type(minimum, "80");
    await waitFor(() => expect(screen.queryByText("Five appearances")).not.toBeInTheDocument());
    expect(screen.getByText("Three appearances")).toBeInTheDocument();
    expect(screen.queryByText("No appearances")).not.toBeInTheDocument();
    expect(
      within(screen.getByText("Three appearances").closest("tr")!).getByTitle(
        "Observed Min/g: 90",
      ),
    ).toHaveTextContent("90");
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeDisabled();
    expect(
      screen.getByText(/AI explanation is unavailable while Min min\/g is active/),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("combobox", { name: "Actual from" }));
    await user.click(screen.getByRole("option", { name: "2026-27 GW4" }));
    await waitFor(() => expect(screen.queryByText("Three appearances")).not.toBeInTheDocument());

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(minimum).toHaveValue(null);
    expect(screen.getByText("Three appearances")).toBeInTheDocument();
    expect(screen.getByText("Five appearances")).toBeInTheDocument();
    expect(screen.getByText("No appearances")).toBeInTheDocument();
  });

  it("defaults the main aggregate to five exact cross-season keys without per-player backfill", async () => {
    const user = userEvent.setup();
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: [
        {
          season: "2026-27",
          code: playersWithActuals[0].code,
          actuals: [
            actualFromForm({ goals_scored: 1 }, { gw: 1, fixture: 990 }),
            actualFromForm({ goals_scored: 1 }, { gw: 1, fixture: 991 }),
          ],
        },
        {
          season: "2026-27",
          code: playersWithActuals[1].code,
          actuals: [actualFromForm({}, { gw: 1, fixture: 992, minutes: 0, starts: 0 })],
        },
        {
          season: "2025-26",
          code: playersWithActuals[0].code,
          actuals: [
            actualFromForm({ goals_scored: 20 }, { gw: 34, fixture: 1034 }),
            actualFromForm({ goals_scored: 2 }, { gw: 35, fixture: 1035 }),
            actualFromForm({ goals_scored: 3 }, { gw: 36, fixture: 1036 }),
            actualFromForm({ goals_scored: 5 }, { gw: 38, fixture: 1038 }),
          ],
        },
        {
          season: "2025-26",
          code: playersWithActuals[1].code,
          actuals: [actualFromForm({}, { gw: 37, fixture: 2037 })],
        },
        {
          season: "2024-25",
          code: playersWithActuals[0].code,
          actuals: [actualFromForm({ goals_scored: 99 }, { gw: 38, fixture: 2438 })],
        },
      ],
    });
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    expect(screen.getByRole("combobox", { name: "Actual from" })).toHaveTextContent(
      "2025-26 GW35",
    );
    expect(screen.getByRole("combobox", { name: "Actual to" })).toHaveTextContent(
      "2026-27 GW1",
    );
    expect(screen.getByRole("columnheader", { name: "App" })).toHaveAttribute(
      "title",
      "Observed stats from 2025-26 GW35 through 2026-27 GW1",
    );
    expect(screen.getByText("2025-26 GW35 → 2026-27 GW1")).toBeInTheDocument();
    expect(within(screen.getByText("Alpha").closest("tr")!).getByTitle("Observed G: 12"))
      .toHaveTextContent("12");

    await user.click(screen.getByRole("combobox", { name: "Actual from" }));
    expect(screen.queryByRole("option", { name: "2024-25 GW38" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "2025-26 GW38" }));
    const aggregate = within(screen.getByText("Alpha").closest("tr")!);
    expect(aggregate.getByTitle("Observed G: 7")).toHaveTextContent("7");

    await user.click(aggregate.getByRole("button", { name: /expand fixtures/i }));
    const details = () => within(screen.getByRole("table", { name: "Alpha recent actual fixtures" }));
    expect(details().getAllByText(/2026-27 GW1 · ALP/)).toHaveLength(2);
    expect(details().getByText(/2025-26 GW38 · ALP/)).toBeInTheDocument();
    expect(details().queryByText(/2025-26 GW35/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Latest 5 GWs" }));
    expect(details().getByText(/2025-26 GW35 · ALP/)).toBeInTheDocument();
    expect(details().queryByText(/2025-26 GW34/)).not.toBeInTheDocument();
    expect(aggregate.getByTitle("Observed G: 7")).toHaveTextContent("7");
    await user.click(screen.getByRole("button", { name: "Selected period" }));
    expect(details().queryByText(/2025-26 GW35/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(screen.getByRole("combobox", { name: "Actual from" })).toHaveTextContent(
      "2025-26 GW35",
    );
  });

  it("syncs expanded fixtures to Actual GW1–5 and resets the latest view on range changes", async () => {
    const user = userEvent.setup();
    const code = playersWithActuals[0].code;
    vi.mocked(loadPlayerProvisionalActuals).mockClear();
    vi.mocked(loadPlayerActuals).mockClear().mockResolvedValueOnce({
      ...actualsData,
      players: [
        {
          season: "2025-26",
          code,
          actuals: [actualFromForm({}, {
            gw: 38, fixture: 938, kickoff_time: "2026-05-24T15:00:00Z",
          })],
        },
        {
          season: "2026-27",
          code,
          actuals: Array.from({ length: 17 }, (_, i) =>
            actualFromForm({}, {
              gw: i + 1,
              fixture: 1001 + i,
              kickoff_time: new Date(Date.UTC(2026, 7, 22 + 7 * i, 14)).toISOString(),
            }),
          ),
        },
      ],
    });
    render(<PlayersPage />);
    const from = await screen.findByRole("combobox", { name: "Actual from" });
    const to = screen.getByRole("combobox", { name: "Actual to" });
    const button = (name: string | RegExp) => screen.getByRole("button", { name });
    const shownGws = () =>
      within(screen.getByRole("table", { name: "Alpha recent actual fixtures" }))
        .getAllByText(/GW\d+ · ALP/).map(cell => cell.textContent?.match(/GW\d+/)?.[0]);
    expect(from).toHaveTextContent("2026-27 GW13");
    await user.click(button("Season"));
    expect(from).toHaveTextContent(/^2026-27 GW1$/);
    await user.click(to);
    await user.click(screen.getByRole("option", { name: "2026-27 GW5" }));
    expect(screen.queryByRole("table", { name: "Alpha recent actual fixtures" })).toBeNull();
    await user.click(within(screen.getByText("Alpha").closest("tr")!).getByRole("button", {
      name: "Expand fixtures",
    }));
    expect(button("Selected period")).toHaveAttribute("aria-pressed", "true");
    expect(shownGws()).toEqual(["GW5", "GW4", "GW3", "GW2", "GW1"]);
    await user.click(button("Latest 5 GWs"));
    expect(button("Latest 5 GWs")).toHaveAttribute("aria-pressed", "true");
    expect(shownGws()).toEqual(["GW17", "GW16", "GW15", "GW14", "GW13"]);
    expect(to).toHaveTextContent("2026-27 GW5");

    await user.click(button("Last 3"));
    expect(button("Selected period")).toHaveAttribute("aria-pressed", "true");
    expect(shownGws()).toEqual(["GW17", "GW16", "GW15"]);
    await user.click(button("Last 10"));
    expect(from).toHaveTextContent("2026-27 GW8");
    expect(shownGws()).toHaveLength(5);
    expect(screen.getByText("5 of 10 fixtures")).toBeInTheDocument();
    expect(screen.getByText("Apps")).toHaveTextContent("Apps 10");
    await user.click(button(/Show all/));
    expect(shownGws()).toHaveLength(10);
    expect(shownGws().at(-1)).toBe("GW8");
    await user.click(button(/Show less/));
    expect(shownGws()).toHaveLength(5);
    await user.click(button("Last 5"));
    expect(from).toHaveTextContent("2026-27 GW13");
    expect(screen.queryByRole("button", { name: /Show all/ })).not.toBeInTheDocument();
    expect(loadPlayerActuals).toHaveBeenCalledTimes(1);
    expect(loadPlayerProvisionalActuals).toHaveBeenCalledTimes(1);
  });

  it("keeps comparison state local and leaves a player's missing selected GW empty", async () => {
    const user = userEvent.setup();
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: [
        {
          season: "2026-27",
          code: playersWithActuals[0].code,
          actuals: [actualFromForm({}, { gw: 1, fixture: 901 })],
        },
        {
          season: "2026-27",
          code: playersWithActuals[1].code,
          actuals: [actualFromForm({}, {
            gw: 2, fixture: 902, team_short_name: "BET", team_code: 102,
            opponent_short_name: "ALP", opponent_team_code: 101,
            kickoff_time: "2026-08-29T14:00:00Z",
          })],
        },
      ],
    });
    render(<PlayersPage />);
    await user.click(await screen.findByRole("combobox", { name: "Actual from" }));
    await user.click(screen.getByRole("option", { name: "2026-27 GW2" }));
    for (const name of ["Alpha", "Beta"]) {
      await user.click(within(screen.getByText(name).closest("tr")!).getByRole("button", {
        name: "Expand fixtures",
      }));
    }
    const alpha = screen.getByRole("table", { name: "Alpha recent actual fixtures" });
    const beta = screen.getByRole("table", { name: "Beta recent actual fixtures" });
    expect(alpha).toHaveTextContent("No ended fixtures in this period.");
    expect(beta).toHaveTextContent("2026-27 GW2 · BET");
    await user.click(within(alpha.closest("td")!).getByRole("button", { name: "Latest 5 GWs" }));
    expect(alpha).toHaveTextContent("2026-27 GW1 · ALP");
    expect(within(beta.closest("td")!).getByRole("button", { name: "Selected period" }))
      .toHaveAttribute("aria-pressed", "true");
  });

  it("expands the default five GWs across seasons with DGWs and gaps intact", async () => {
    const user = userEvent.setup();
    const alpha = playersWithActuals[0];
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: [
        ...actualsData.players.map((player) =>
          player.code === alpha.code
            ? {
                ...player,
                actuals: [
                  actualFromForm(
                    {},
                    {
                      gw: 1,
                      fixture: 1010,
                      kickoff_time: "2026-08-15T12:00:00+00:00",
                      expected_goals: 0.25,
                      expected_assists: 0.15,
                    },
                  ),
                  actualFromForm(
                    {},
                    {
                      gw: 1,
                      fixture: 1011,
                      kickoff_time: "2026-08-15T23:00:00+07:00",
                      opponent_team_code: 103,
                      opponent_short_name: "GAM",
                      was_home: false,
                      expected_goals: 0.4,
                      expected_assists: 0.2,
                    },
                  ),
                ],
              }
            : { ...player, actuals: [] },
        ),
        {
          season: "2025-26",
          code: alpha.code,
          actuals: [
            actualFromForm(
              {},
              { gw: 34, fixture: 1034, kickoff_time: "2026-04-26T14:00:00+00:00" },
            ),
            actualFromForm(
              {},
              {
                gw: 35,
                fixture: 1035,
                kickoff_time: "2026-05-03T14:00:00+00:00",
                expected_goals: 0,
                expected_assists: 0,
              },
            ),
            actualFromForm(
              {},
              {
                gw: 36,
                fixture: 1036,
                kickoff_time: "2026-05-10T14:00:00+00:00",
                minutes: 0,
                starts: 0,
                goals_scored: 0,
                assists: 0,
                expected_goals: null,
                expected_assists: 0,
                bps: null,
              },
            ),
            actualFromForm(
              {},
              {
                gw: 38,
                fixture: 1038,
                kickoff_time: "2026-05-24T15:00:00+00:00",
                team_code: 104,
                team_short_name: "OLD",
                opponent_team_code: 105,
                opponent_short_name: "OME",
                was_home: false,
              },
            ),
          ],
        },
        {
          season: "2025-26",
          code: playersWithActuals[1].code,
          actuals: [actualFromForm({}, { gw: 37, fixture: 2037 })],
        },
      ],
    });
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    const alphaRow = screen.getByText("Alpha").closest("tr");
    expect(alphaRow).not.toBeNull();
    await user.click(within(alphaRow!).getByRole("button", { name: /expand fixtures/i }));

    const detailTable = screen.getByRole("table", { name: "Alpha recent actual fixtures" });
    expect(detailTable.closest("td")).toHaveTextContent(/Alpha.*2025-26 GW35.*2026-27 GW1.*newest first/i);
    const detail = within(detailTable);
    expect(detail.getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
      "Match",
      "Status",
      "Opp (H/A)",
      "Min",
      "Start",
      "G",
      "A",
      "xG",
      "xA",
      "xGI",
      "CS",
      "GC",
      "Saves",
      "DC",
      "xGC",
      "Bonus",
      "BPS",
      "Pts",
    ]);
    expect(detail.getAllByRole("columnheader")).toHaveLength(18);
    expect(
      detail.getByRole("columnheader", {
        name: "Opponent and venue; H means home, A means away",
      }),
    ).toHaveAttribute("title", "Opponent and venue; H = home, A = away");
    expect(detail.queryByRole("columnheader", { name: "Kickoff (UTC)" })).not.toBeInTheDocument();
    expect(detail.queryByRole("columnheader", { name: "xP" })).not.toBeInTheDocument();
    expect(detail.queryByText("Club λ for")).not.toBeInTheDocument();

    const fixtureRows = detail.getAllByRole("row").slice(1);
    expect(fixtureRows).toHaveLength(5);
    expect(fixtureRows.map((row) => within(row).getAllByRole("cell")[0].textContent)).toEqual([
      "2026-27 GW1 · ALP2026-08-15",
      "2026-27 GW1 · ALP2026-08-15",
      "2025-26 GW38 · OLD2026-05-24",
      "2025-26 GW36 · ALP2026-05-10",
      "2025-26 GW35 · ALP2026-05-03",
    ]);
    const latestCells = within(fixtureRows[0]).getAllByRole("cell");
    expect(latestCells[0]).toHaveAttribute(
      "title",
      "2026-27 GW1 · ALP · 2026-08-15 16:00 UTC",
    );
    expect(latestCells[0]).toHaveAccessibleName(
      "2026-27, gameweek 1, club ALP, kickoff 2026-08-15 16:00 UTC",
    );
    expect(latestCells[1]).toHaveTextContent("Final");
    expect(latestCells[2]).toHaveTextContent("GAM (A)");
    expect(latestCells[2]).toHaveAccessibleName("Opponent GAM, away");
    const earlierDgwCells = within(fixtureRows[1]).getAllByRole("cell");
    expect(earlierDgwCells[2]).toHaveTextContent("BET (H)");
    expect(earlierDgwCells[2]).toHaveAccessibleName("Opponent BET, home");
    const priorSeasonCells = within(fixtureRows[2]).getAllByRole("cell");
    expect(priorSeasonCells[0]).toHaveTextContent("2025-26 GW38 · OLD");
    expect(priorSeasonCells[2]).toHaveTextContent("OME (A)");
    expect(priorSeasonCells[2]).toHaveAccessibleName("Opponent OME, away");
    expect(within(fixtureRows[3]).getAllByRole("cell")[3]).toHaveTextContent("0");
    expect(within(fixtureRows[3]).getAllByRole("cell")[9]).toHaveTextContent("–");
    expect(within(fixtureRows[3]).getAllByRole("cell")[16]).toHaveTextContent("–");
    expect(within(fixtureRows[4]).getAllByRole("cell")[9]).toHaveTextContent("0.00");
    expect(detail.queryByText("2025-26 GW34")).not.toBeInTheDocument();
  });

  it("does not fall back to forecast fixtures when selected actual history is empty", async () => {
    const user = userEvent.setup();
    const alpha = playersWithActuals[0];
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      ...actualsData,
      players: actualsData.players.map((player) =>
        player.code === alpha.code ? { ...player, actuals: [] } : player,
      ),
    });
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    const alphaRow = screen.getByText("Alpha").closest("tr");
    await user.click(within(alphaRow!).getByRole("button", { name: /expand fixtures/i }));
    expect(
      await screen.findByText("No ended fixtures in this period."),
    ).toBeInTheDocument();
    expect(screen.queryByText("Club λ for")).not.toBeInTheDocument();
  });

  it("sorts through a keyboard-focusable button that carries aria-sort", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    const header = screen.getByRole("columnheader", { name: /^Price/ });
    expect(header).toHaveAttribute("aria-sort", "none");
    await user.click(within(header).getByRole("button"));
    expect(header).toHaveAttribute("aria-sort", "descending");
  });

  it("sorts by the selected Forecast From GW xP by default", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    const gwXp = screen.getByRole("columnheader", { name: /^xP GW1$/ });
    const rangeXp = screen.getByRole("columnheader", { name: /xP GW1-5/ });
    expect(gwXp).toHaveAttribute("aria-sort", "descending");
    expect(rangeXp).toHaveAttribute("aria-sort", "none");
    await user.click(within(gwXp).getByRole("button"));
    expect(gwXp).toHaveAttribute("aria-sort", "ascending");
  });

  it("strictly sums and sorts published first-GW xP, keeping missing values last", async () => {
    const user = userEvent.setup();
    const source = playersWithActuals[0];
    const sourceFixture = source.fixtures[0];
    const player = (
      code: number,
      webName: string,
      fixtures: PlayerRecord["fixtures"],
    ): PlayerRecord => ({ ...source, code, web_name: webName, fixtures });
    const players = [
      player(21, "High xP", [{ ...sourceFixture, fixture: 921, expected_points: 7 }]),
      player(22, "Double xP", [
        { ...sourceFixture, fixture: 922, expected_points: 2.25 },
        { ...sourceFixture, fixture: 923, expected_points: 3.5 },
      ]),
      player(23, "Blank xP", [
        { ...sourceFixture, gw: 2, fixture: 924, expected_points: 4 },
      ]),
      player(24, "Missing xP", [
        { ...sourceFixture, fixture: 925, expected_points: null },
      ]),
    ];
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    vi.mocked(loadPlayerHorizons).mockResolvedValueOnce({ ...horizonsData, players: [] });

    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("High xP")).toBeInTheDocument());
    const header = screen.getByRole("columnheader", { name: /^xP GW1$/ });
    const table = header.closest("table")!;
    const order = () =>
      [...table.querySelectorAll("tbody > tr")]
        .map((row) =>
          ["High xP", "Double xP", "Blank xP", "Missing xP"].find((name) =>
            row.textContent?.includes(name),
          ),
        )
        .filter((name): name is string => name != null);

    expect(order()).toEqual(["High xP", "Double xP", "Blank xP", "Missing xP"]);
    expect(
      within(screen.getByText("Double xP").closest("tr")!).getByTitle(
        "Published xP for GW1: 5.8",
      ),
    ).toHaveTextContent("5.8");
    expect(
      within(screen.getByText("Blank xP").closest("tr")!).getByTitle(
        "Published xP for GW1: 0.0",
      ),
    ).toHaveTextContent("0.0");
    expect(
      within(screen.getByText("Missing xP").closest("tr")!).getByTitle(
        "Published xP for GW1 is unavailable",
      ),
    ).toHaveTextContent("–");

    await user.click(within(header).getByRole("button"));
    expect(order()).toEqual(["Blank xP", "Double xP", "High xP", "Missing xP"]);
  });

  it("keeps unavailable totals after measured zero when switching to a venue filter", async () => {
    const user = userEvent.setup();
    const base = playersWithActuals[0];
    const names = ["Missing", "Zero", "Positive"];
    const players = names.map((web_name, i) => ({
      ...base, code: i + 1, web_name,
      fixtures: [{ ...base.fixtures[0], gw: 1, was_home: i !== 0, expected_points: i === 1 ? 0 : 4 }],
    }));
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    render(<PlayersPage />);
    const header = await screen.findByRole("columnheader", { name: "xP GW1-5" });
    await user.click(within(header).getByRole("button"));
    await user.click(screen.getByRole("radio", { name: "Home" }));
    const order = () => screen.getAllByRole("button", { name: "Expand fixtures" })
      .map(button => names.find(name => button.closest("tr")!.textContent!.includes(name)));
    expect(header).toHaveAttribute("aria-sort", "descending");
    expect(order()).toEqual(["Positive", "Zero", "Missing"]);
    await user.click(within(header).getByRole("button"));
    expect(header).toHaveAttribute("aria-sort", "ascending");
    expect(order()).toEqual(["Zero", "Positive", "Missing"]);
  });

  it("shows stored GA probabilities after horizon xP, sorts them and follows Forecast From", async () => {
    const user = userEvent.setup();
    const players: PlayerRecord[] = playersWithActuals.map((player, index) => ({
      ...player,
      goal_involvement: index !== 0 ? null : {
        schema_version: 1, threshold: 2, model: "component_baseline",
        semantics: "whole_gameweek_probability_and_mean_next_5",
        gameweeks: [0.42, 0, 0.1, 0.2, 0.3, 0.4].map((p, i) => ({
          gw: i + 1, probability_ge_2: p,
          // Deliberately distinct: the UI selects the published mean, never recomputes it.
          mean_next_5: i === 0 ? 0.1234 : i === 1 ? 0.2 : null,
        })),
      },
    }));
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players, manifest: null });
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent?.trim());
    expect(headers.slice(headers.indexOf("xP GW1-5") + 1, headers.indexOf("xP GW1-5") + 3))
      .toEqual(["GA≥2 GW1 Published", "Avg_GA≥2 5GWs Published"]);
    expect(screen.getByText("Published GA probabilities cover whole gameweeks and stay the same across xP bases.")).toBeVisible();
    expect(screen.getAllByTitle(/Published whole-gameweek probabilities.*xP basis/)).toHaveLength(2);
    const alpha = () => within(screen.getByText("Alpha").closest("tr")!);
    expect(alpha().getByText("42.0%")).toBeInTheDocument();
    expect(alpha().getByText("12.3%")).toBeInTheDocument();
    const legacy = within(screen.getByText("Beta").closest("tr")!);
    expect(legacy.getAllByTitle("Probability unavailable for this forecast or filter")).toHaveLength(2);
    const header = screen.getByRole("columnheader", { name: "GA≥2 GW1 Published" });
    await user.click(within(header).getByRole("button"));
    expect(header).not.toHaveAttribute("aria-sort", "none");
    const body = header.closest("table")!.querySelector("tbody")!;
    expect(body.querySelector("tr")!).toHaveTextContent("Alpha");
    await user.click(within(header).getByRole("button"));
    expect(body.querySelector("tr")!).toHaveTextContent("Alpha");

    await user.click(screen.getByRole("combobox", { name: "From gameweek" }));
    await user.click(screen.getByRole("option", { name: "GW2" }));
    expect(screen.getByRole("columnheader", { name: "GA≥2 GW2 Published" })).toBeInTheDocument();
    expect(alpha().getByText("0.0%")).toBeInTheDocument();
    expect(alpha().getByText("20.0%")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Actual from" })).toHaveTextContent("2026-27 GW1");
  });

  it("updates the next-GW xP column from Forecast From without changing actual scope", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    const actualFrom = screen.getByRole("combobox", { name: "Actual from" });
    const actualTo = screen.getByRole("combobox", { name: "Actual to" });
    expect(actualFrom).toHaveTextContent("2026-27 GW1");
    expect(actualTo).toHaveTextContent("2026-27 GW1");
    expect(screen.getByRole("columnheader", { name: /^xP GW1$/ })).toBeInTheDocument();

    await user.click(screen.getByRole("combobox", { name: "From gameweek" }));
    await user.click(screen.getByRole("option", { name: "GW2" }));

    expect(screen.getByRole("columnheader", { name: /^xP GW2$/ })).toBeInTheDocument();
    expect(actualFrom).toHaveTextContent("2026-27 GW1");
    expect(actualTo).toHaveTextContent("2026-27 GW1");
    expect(
      within(screen.getByText("Alpha").closest("tr")!).getByTitle(
        "Published xP for GW2: 5.1",
      ),
    ).toHaveTextContent("5.1");
  });

  it("resets an xGI sort when the derived attack column disappears", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    const xgi = screen.getByRole("columnheader", { name: "xGI" });
    const gwXp = screen.getByRole("columnheader", { name: /^xP GW1$/ });
    await user.click(within(xgi).getByRole("button"));
    expect(xgi).not.toHaveAttribute("aria-sort", "none");
    expect(gwXp).toHaveAttribute("aria-sort", "none");

    await user.click(screen.getByRole("radio", { name: "Defense" }));
    await waitFor(() => expect(gwXp).toHaveAttribute("aria-sort", "descending"));
    expect(screen.queryByRole("columnheader", { name: "xGI" })).not.toBeInTheDocument();
  });

  it("says so when no players match the current filters", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());
    await user.type(screen.getByRole("spinbutton", { name: "Minimum price in millions" }), "99");
    expect(await screen.findByText("No players match the current filters.")).toBeInTheDocument();
  });

  it("clears both fixture and player filters back to the Players defaults", async () => {
    const user = userEvent.setup();
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Alpha")).toBeInTheDocument());

    const view = screen.getByRole("radiogroup", { name: "View" });
    const venue = screen.getByRole("radiogroup", { name: "Venue filter" });
    const availability = screen.getByRole("button", { name: "Availability filter: All statuses" });
    const minPrice = screen.getByRole("spinbutton", { name: "Minimum price in millions" });

    await user.click(within(view).getByRole("radio", { name: "Defense" }));
    await user.click(within(venue).getByRole("radio", { name: "Away" }));
    expect(screen.queryByRole("columnheader", { name: "P(≥6)" })).not.toBeInTheDocument();
    expect(screen.queryByText(/dense Players table omits the six overlapping/i)).not.toBeInTheDocument();
    await user.click(availability);
    await user.click(screen.getByRole("checkbox", { name: "Doubtful" }));
    await user.click(screen.getByRole("checkbox", { name: "Injured" }));
    await user.keyboard("{Escape}");
    await user.type(minPrice, "99");
    expect(await screen.findByText("No players match the current filters.")).toBeInTheDocument();

    const clear = screen.getByRole("button", { name: "Clear filters" });
    await user.click(clear);

    expect(screen.getByText("Alpha")).toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
    expect(within(view).getByRole("radio", { name: "Overall" })).toBeChecked();
    expect(within(venue).getByRole("radio", { name: "All" })).toBeChecked();
    expect(screen.queryByRole("columnheader", { name: "P(≥6)" })).not.toBeInTheDocument();
    expect(availability).toHaveAccessibleName("Availability filter: All statuses");
    expect(minPrice).toHaveValue(null);
    expect(clear).toHaveFocus();
  });

  it("colours Opponent strength chips by the opponent's defence in Attack and its attack in Defense, keeping xP", async () => {
    const user = userEvent.setup();
    const source = playersWithActuals[0];
    // One forward facing Asym (attack 130 / defence 80 / overall 102) in GW1.
    const player: PlayerRecord = {
      ...source,
      code: 777,
      web_name: "Asym Forward",
      position: "FWD",
      team_code: 201,
      team_short_name: "RW1",
      fixtures: [
        {
          gw: 1, fixture: 1001, kickoff_time: "2026-08-22T14:00:00+00:00",
          opponent_team_code: 202, opponent_short_name: "ASY", was_home: true,
          expected_points: 6.2, probability_appears: null, probability_sixty_minutes: null,
          expected_goals: null, expected_assists: null, probability_clean_sheet: null,
          team_attack_ease_index: 150, team_defence_ease_index: 70, team_overall_ease_index: 110,
          team_official_fdr: 1,
          team_lambda_for: ASYM_ROW_LAMBDA, team_lambda_against: ASYM_ROW_LAMBDA,
          team_probability_clean_sheet: null,
        },
      ],
    };
    const before = JSON.stringify(player);
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players: [player], manifest: null });
    vi.mocked(loadFixtureMatrix).mockResolvedValueOnce({
      teams: asymLeague("run-a"),
      schedule: {
        schema_version: 1,
        semantics: "current_at_export_not_forecast_vintage",
        export_created_at: "2026-08-20T00:00:00+00:00",
        database_sha256: "d".repeat(64),
        teams: [],
      },
      manifest: null,
      easeIndexFormulaVersion: "fixture-ease-v1",
    });
    render(<PlayersPage />);
    await waitFor(() => expect(screen.getByText("Asym Forward")).toBeInTheDocument());
    const row = screen.getByText("Asym Forward").closest("tr")!;
    const chip = () => within(row).getAllByTestId("chip").find((c) => c.dataset.gw === "1")!;
    const view = screen.getByRole("radiogroup", { name: "View" });
    expect(within(view).getByRole("radio", { name: "Overall" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Opponent strength" })).toBeChecked();

    // Overall: the composite hides the asymmetry (102, average); the headline is the published xP.
    expect(chip()).toHaveTextContent(/GW1 · 6\.2/);
    expect(chip()).toHaveAttribute("data-bucket", "average");
    expect(chip()).toHaveAccessibleName(/^GW1 vs ASY \(H\): colour source opponent strength 102; xP 6\.20/);

    // Attack: the opponent's DEFENCE strength (80, Asym concedes a lot) -> green; xP unchanged.
    await user.click(within(view).getByRole("radio", { name: "Attack" }));
    expect(chip()).toHaveTextContent(/GW1 · 6\.2/);
    expect(chip()).toHaveAttribute("data-bucket", "much-easier");
    expect(chip().className).toContain("bg-green-600");
    expect(chip()).toHaveAccessibleName(/^GW1 vs ASY \(H\): colour source opponent defence strength 80; xP 6\.20/);
    expect(screen.getByText("Green = weak opponent defence · Red = strong opponent defence")).toBeInTheDocument();

    // Defense: the opponent's ATTACK strength (130, Asym attacks strongly) -> red; xP unchanged.
    await user.click(within(view).getByRole("radio", { name: "Defense" }));
    expect(chip()).toHaveTextContent(/GW1 · 6\.2/);
    expect(chip()).toHaveAttribute("data-bucket", "much-harder");
    expect(chip().className).toContain("bg-red-600");
    expect(chip()).toHaveAccessibleName(/^GW1 vs ASY \(H\): colour source opponent attack strength 130; xP 6\.20/);
    expect(screen.getByTitle("Published xP for GW1: 6.2")).toHaveTextContent("6.2");

    // Club ease colours on the club's own ease indices, never the opponent component; the
    // opponent primitive is still named by the view's component inside the tooltip.
    await user.click(screen.getByRole("radio", { name: "Club ease" }));
    expect(chip()).toHaveTextContent(/GW1 · 6\.2/);
    expect(chip()).toHaveAttribute("data-bucket", "much-harder"); // team_defence_ease_index 70
    expect(chip()).not.toHaveAccessibleName(/colour source/);
    expect(chip()).toHaveAccessibleName(/, opponent attack strength 130$/);
    await user.click(within(view).getByRole("radio", { name: "Attack" }));
    expect(chip()).toHaveAttribute("data-bucket", "much-easier"); // team_attack_ease_index 150
    expect(chip()).toHaveAccessibleName(/, opponent defence strength 80$/);
    await user.click(screen.getByRole("radio", { name: "Official FDR" }));
    expect(chip()).toHaveTextContent(/GW1 · FDR 1/);
    expect(JSON.stringify(player)).toBe(before);
  });

  it("explains when the export carries no players at all", async () => {
    vi.mocked(loadPlayers).mockResolvedValueOnce({ players: [], manifest: null });
    render(<PlayersPage />);
    expect(await screen.findByText(/No recorded forecast vintages/)).toBeInTheDocument();
  });
});
