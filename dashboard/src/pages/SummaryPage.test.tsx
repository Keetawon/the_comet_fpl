import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLanguage } from "@/lib/i18n";
import type { TeamFixture, TeamRecord } from "@/data/types";
import { SummaryPage } from "./SummaryPage";

const { load } = vi.hoisted(() => {
  const run = { run_id: "frozen", season: "2026-27", gw_from: 5, gw_to: 5 };
  const plan = {
    forecast_run_id: run.run_id, component_modes: null,
    policy: { locked_codes: [], excluded_codes: [], min_bench_appearance: 0 },
    weeks: [{ gw: 5, players: [], hit_points: 0, squad_cost: 1000 }],
  };
  return { load: {
    loadSummary: vi.fn().mockResolvedValue({ latest_run: run, next_gameweek: { gw: 5 } }),
    loadPlayers: vi.fn().mockResolvedValue({ manifest: null, players: [{
      ...run, code: 1, web_name: "Observed player", position: "DEF", team_short_name: "TST",
      now_cost: 50, availability_status: "a", as_of: "2026-09-15T00:00:00Z",
      fixtures: [{ fixture: 51, gw: 5, expected_points: 4.5, opponent_short_name: "OPP", was_home: true }],
    }] }),
    loadFixtureMatrix: vi.fn().mockResolvedValue({ manifest: null, teams: [], schedule: { teams: [{ season: "2026-27", fixtures: [
      { fixture: 51, gw: 5, kickoff_time: "2026-09-20T14:00:00Z" },
      { fixture: 61, gw: 6, kickoff_time: "2026-09-26T14:00:00Z" },
    ] }] } }),
    loadNextGw: vi.fn().mockResolvedValue({ plans: [
      { ...plan, optimizer_run_id: "formal", plan_kind: "platform_default" },
      { ...plan, optimizer_run_id: "private", plan_kind: "user_custom" },
    ] }),
    loadPlayerActuals: vi.fn().mockResolvedValue({ players: [] }),
    loadPlayerProvisionalActuals: vi.fn().mockResolvedValue({ players: [], captured_at: null }),
  } };
});
vi.mock("@/data/load", () => load);
vi.mock("@/data/restSummary", () => ({ loadRestSummary: vi.fn().mockRejectedValue(new Error("Old generation without rest evidence")) }));
// No insight request is part of this presentation test.
vi.mock("@/components/InsightSummaryPanel", () => ({ InsightSummaryPanel: () => null }));
vi.mock("@/components/NewsFeed", () => ({ NewsFeed: () => <p>Latest published news</p> }));

beforeEach(() => {
  setLanguage("en", false);
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-09-19T12:00:00Z"));
});
afterEach(() => { vi.unstubAllEnvs(); vi.restoreAllMocks(); });

it.each([false, true])("keeps published xP but hides all optimizer cards when hosted=%s", async hosted => {
  vi.stubEnv("VITE_HOSTED_STATIC", String(hosted));
  render(<SummaryPage />);
  await screen.findByRole("heading", { name: "Summary" });
  expect(screen.getAllByText("4.5")).toHaveLength(1);
  expect(screen.queryByText(/Platform recommendation/ ) !== null).toBe(!hosted);
  expect(screen.queryByText("Your custom plan") !== null).toBe(!hosted);
  expect(screen.queryByRole("link", { name: /Open your plan in Plan Builder/ }) !== null).toBe(!hosted);
});

it("uses current FPL reports in the availability watch while retaining raw xP", async () => {
  vi.stubEnv("VITE_HOSTED_STATIC", "true");
  const player = {
    run_id: "frozen", season: "2026-27", code: 1, web_name: "Observed player", position: "DEF",
    team_short_name: "TST", now_cost: 50, availability_status: "a", as_of: "2026-09-15T00:00:00Z",
    fixtures: [{ fixture: 51, gw: 5, expected_points: 4.5, opponent_short_name: "OPP", was_home: true }],
    current_availability: {
      source: "FPL", season: "2026-27", code: 1, status: "d", chance_of_playing_next_round: 75,
      news: "Unspecified injury", news_added: null, captured_at: "2026-09-17T06:34:00Z",
      capture_id: "latest", source_sha256: "a".repeat(64), next_gw: 5,
      semantics: "current_reported_not_forecast",
    },
  };
  const before = JSON.stringify(player);
  load.loadPlayers.mockResolvedValueOnce({ manifest: null, players: [player] });
  render(<SummaryPage />);
  expect(await screen.findAllByText("doubtful")).toHaveLength(2);
  expect(screen.getAllByTitle(/Unspecified injury/)).toHaveLength(2);
  expect(screen.getAllByText("4.5")).toHaveLength(2);
  expect(JSON.stringify(player)).toBe(before);
});

it("shows the key-player notice without touching published xP", async () => {
  const flagged = {
    run_id: "frozen", season: "2026-27", code: 1, web_name: "Creator", position: "MID", team_code: 3,
    team_short_name: "ARS", now_cost: 50, availability_status: "i", as_of: "2026-09-15T00:00:00Z",
    fixtures: [{ fixture: 51, gw: 5, expected_points: 4.5, opponent_short_name: "OPP", was_home: true }],
    current_availability: {
      source: "FPL", season: "2026-27", code: 1, status: "i", chance_of_playing_next_round: 0, news: "Knock",
      news_added: null, captured_at: "2026-09-17T06:34:00Z", capture_id: "latest", source_sha256: "a".repeat(64),
      next_gw: 5, semantics: "current_reported_not_forecast",
    },
  };
  load.loadPlayers.mockResolvedValueOnce({ manifest: null, players: [flagged] });
  load.loadPlayerActuals.mockResolvedValueOnce({ players: [{ season: "2026-27", code: 1, actuals: [1, 2, 3, 4].map(gw => ({
    gw, fixture: gw, kickoff_time: `2026-08-0${gw}T14:00:00Z`, team_code: 3, minutes: 90, starts: 1, expected_goals: 0.5, expected_assists: 0.1,
  })) }] });
  render(<SummaryPage />);
  const notice = (await screen.findByRole("heading", { name: "Key players missing · GW5" })).closest("section")!;
  expect(await within(notice).findByText("May hurt their attack")).toBeVisible();
  expect(notice).toHaveTextContent("Out: Creator 100% (injured)");
  expect(screen.getAllByText("4.5")).toHaveLength(2);
});

it("puts player decisions first and keeps forecast controls behind an accessible disclosure", async () => {
  vi.stubEnv("VITE_HOSTED_STATIC", "true");
  const user = userEvent.setup();
  render(<SummaryPage />);
  await screen.findByRole("heading", { name: "Summary" });
  expect(screen.queryByRole("navigation", { name: "Explore this gameweek" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Copy GW briefing (LINE / Facebook)" })).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByText("2026-09-20 14:00 UTC")).toBeVisible();
  const panel = screen.getByRole("heading", { name: "Availability & latest team news" }).parentElement!;
  expect(within(panel).getByText("Latest published news")).toBeVisible();
  const details = screen.getByText("Data & forecast details").closest("details")!;
  expect(details).not.toHaveAttribute("open");
  expect(screen.getByText("Forecast reference: frozen")).not.toBeVisible();
  await user.click(screen.getByText("Data & forecast details"));
  expect(details).toHaveAttribute("open");
  expect(screen.getByText("Forecast reference: frozen")).toBeVisible();
  expect(screen.queryByText("Your local plans")).not.toBeInTheDocument();
});

it("never relabels an uncovered forecast as the current gameweek", async () => {
  vi.mocked(Date.now).mockReturnValue(Date.parse("2026-09-24T12:00:00Z"));
  load.loadSummary.mockResolvedValueOnce({ latest_run: { run_id: "frozen", season: "2026-27", gw_from: 5, gw_to: 5 }, next_gameweek: { gw: 6 } });
  render(<SummaryPage />);
  expect(await screen.findByText("Next GW not covered")).toBeInTheDocument();
  expect(screen.getByText("Kickoff information unavailable")).toBeInTheDocument();
  expect(screen.getByText(/published next GW is not covered/)).toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

it("rolls the homepage forward even when retained summary metadata still calls GW5 next", async () => {
  render(<SummaryPage />);
  await screen.findByRole("heading", { name: "Top 15 players · GW5" });
  vi.mocked(Date.now).mockReturnValue(Date.parse("2026-09-24T12:00:00Z"));
  fireEvent.focus(window);
  expect(await screen.findByText("Next GW not covered")).toBeVisible();
  expect(screen.queryByRole("heading", { name: "Top 15 players · GW5" })).not.toBeInTheDocument();
  expect(screen.queryByText(/First kickoff 2026-09-20/)).not.toBeInTheDocument();
});

it("shows the first kickoff in Bangkok time for Thai managers", async () => {
  setLanguage("th", false);
  render(<SummaryPage />);
  expect(await screen.findByText("อา. 20 ก.ย. 21:00 น.")).toBeVisible();
});

it("ranks complete attacking and clean-sheet totals independently and counts both DGW legs", async () => {
  const run = { run_id: "frozen", season: "2026-27", gw_from: 5, gw_to: 10 };
  const fixture = (id: number, gw: number, goals: number | null, cs: number | null): TeamFixture => ({
    fixture: id, gw, kickoff_time: "2026-09-20T14:00:00Z", was_home: true,
    opponent_team_code: 99, opponent_short_name: "OPP", lambda_for: goals, lambda_against: 1,
    probability_clean_sheet: cs, attack_ease_index: null, defence_ease_index: null,
    overall_ease_index: null, official_fdr: null, ease_index_formula_version: "v1",
    stage_a_league_average_team: false,
  });
  const team = (team_code: number, team_name: string, fixtures: TeamFixture[]): TeamRecord => ({
    ...run, team_code, team_name, short_name: team_name.slice(0, 3), fixtures,
    form: null, as_of: "2026-09-15T00:00:00Z",
  });
  const teams = [
    team(1, "Alpha", [fixture(1, 5, 1.8, 0.22), fixture(2, 5, 2.3, 0.34), fixture(3, 10, 10, 1)]),
    team(2, "Beta", [fixture(4, 6, 1.2, 0.68)]),
    team(3, "Partial", [fixture(5, 6, 5, 0.9), fixture(6, 7, null, null)]),
  ];
  load.loadSummary.mockResolvedValueOnce({ latest_run: run });
  load.loadPlayers.mockResolvedValueOnce({ manifest: null, players: [{
    ...run, code: 1, web_name: "Player", position: "DEF", team_short_name: "ALP",
    availability_status: "a", as_of: "2026-09-15T00:00:00Z",
    fixtures: [{ ...fixture(1, 5, 1.8, 0.22), expected_points: 4.5 }, fixture(3, 10, 10, 1)],
  }] });
  load.loadFixtureMatrix.mockResolvedValueOnce({ teams, manifest: null, schedule: { teams: [] } });
  render(<SummaryPage />);
  const attack = (await screen.findByRole("heading", { name: "Top attacking runs" })).parentElement!;
  const defence = screen.getByRole("heading", { name: "Top clean-sheet runs" }).parentElement!;
  expect(within(within(attack).getAllByRole("listitem")[0]).getByText("Alpha")).toBeVisible();
  expect(within(attack).getByText("4.10")).toBeVisible();
  expect(within(defence).getAllByRole("listitem")[0]).toHaveTextContent("Beta");
  expect(within(defence).getByText(/Exp\. CS · 28% avg/)).toHaveTextContent("0.56");
  expect(within(attack).queryByText("Partial")).not.toBeInTheDocument();
  expect(within(defence).queryByText("Partial")).not.toBeInTheDocument();
  expect(within(attack).getByRole("link", { name: "Open Goals & %CS" })).toHaveAttribute("href", "#fixtures?tab=projections");
});
