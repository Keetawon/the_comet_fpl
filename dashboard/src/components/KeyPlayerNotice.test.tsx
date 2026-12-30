import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { loadPlayerActuals, loadPlayerProvisionalActuals } from "@/data/load";
import type { FixtureScheduleOverlay, PlayerRecord } from "@/data/types";
import { setLanguage } from "@/lib/i18n";
import { KeyPlayerNotice } from "./KeyPlayerNotice";

vi.mock("@/data/load", () => ({ loadPlayerActuals: vi.fn(), loadPlayerProvisionalActuals: vi.fn() }));

const season = "2026-27";
const flag = (code: number, status: string, chance: number | null, news = "") => ({
  source: "FPL", semantics: "current_reported_not_forecast", season, code, status, chance_of_playing_next_round: chance,
  news, news_added: null, next_gw: 19, captured_at: "2026-12-30T12:18:00Z", capture_id: "c", source_sha256: "a".repeat(64),
});
const squad: [number, number, string, number, string, number | null, string?][] = [
  [1, 3, "Saka", 0.23, "i", 0, "Thigh injury"], [2, 3, "Ødegaard", 0.4, "a", null], [3, 3, "Rice", 0.37, "a", 100],
  [4, 43, "Haaland", 0.7, "a", null], [5, 43, "Foden", 0.3, "d", 75],
];
const players = squad.map(([code, team_code, web_name, , status, chance, news]) => ({
  season, code, web_name, team_code, team_short_name: team_code === 3 ? "ARS" : "MCI", position: "MID",
  current_availability: flag(code, status, chance, news),
})) as PlayerRecord[];
const fixture = (gw: number, opponent_short_name: string) => ({ gw, fixture: gw, kickoff_time: null, opponent_team_code: 40, opponent_short_name, was_home: true });
const schedule = { teams: [
  { season, team_code: 3, team_name: "Arsenal", short_name: "ARS", fixtures: [fixture(18, "FUL"), fixture(19, "IPS")] },
  { season, team_code: 43, team_name: "Man City", short_name: "MCI", fixtures: [fixture(19, "TOT")] },
] } as unknown as FixtureScheduleOverlay;
const history = () => squad.map(([code, team_code, , share]) => ({ season, code, actuals: [1, 2, 3, 4].map(gw => ({
  gw, fixture: team_code * 100 + gw, kickoff_time: `2026-09-0${gw}T14:00:00Z`, team_code, minutes: 90, starts: 1, expected_goals: share, expected_assists: 0,
})) }));
const show = (rows = players) => render(<KeyPlayerNotice players={rows} schedule={schedule} season={season} gw={18} />);

beforeEach(() => {
  setLanguage("en", false);
  vi.mocked(loadPlayerActuals).mockResolvedValue({ players: history() } as never);
  vi.mocked(loadPlayerProvisionalActuals).mockResolvedValue({ players: [], captured_at: null } as never);
});

it("names who is out, who remains and the gameweek the FPL flags describe", async () => {
  show();
  const arsenal = (await screen.findByText("Arsenal")).closest("li")!;
  expect(screen.getByRole("heading", { name: /Key players missing · GW19/ })).toBeVisible();
  expect(arsenal).toHaveTextContent("IPS (H)");
  expect(arsenal).not.toHaveTextContent("FUL");
  expect(arsenal).toHaveTextContent("May hurt their attack");
  expect(arsenal).toHaveTextContent("Out: Saka 23% (injured)");
  expect(arsenal).toHaveTextContent("Other key players: Ødegaard 40%, Rice 37%");
  expect(within(arsenal).getByTitle("Thigh injury")).toBeVisible();
});

it("keeps less affected clubs one click away, with the fitness watch counted", async () => {
  show();
  const summary = await screen.findByText(/Key players at other clubs \(1\) · 1 on fitness watch/);
  expect(screen.getByText("Man City")).not.toBeVisible();
  await userEvent.click(summary);
  expect(screen.getByText("Man City").closest("li")).toHaveTextContent("Doubtful: Foden 30% (75% to play)");
});

it("reads naturally in Thai", async () => {
  setLanguage("th", false);
  show();
  const arsenal = (await screen.findByText("Arsenal")).closest("li")!;
  expect(arsenal).toHaveTextContent("อาจกระทบเกมรุก");
  expect(arsenal).toHaveTextContent("ขาด: Saka 23% (เจ็บ)");
});

it("never calls a club complete without a current FPL report", async () => {
  show(players.map(player => ({ ...player, current_availability: null })));
  expect(await screen.findByText(/No current FPL report/)).toBeVisible();
  expect(screen.queryByText(/No club is missing/)).not.toBeInTheDocument();
  expect(screen.queryByText("No key player out")).not.toBeInTheDocument();
  expect(screen.getAllByText("Status unknown")).toHaveLength(2);
});

it("says so when match history cannot be loaded", async () => {
  vi.mocked(loadPlayerActuals).mockRejectedValue(new Error("offline"));
  show();
  expect(await screen.findByText(/key players cannot be checked/)).toBeVisible();
});
