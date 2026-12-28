import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { LanguageToggle } from "@/components/LanguageToggle";
import { setLanguage } from "@/lib/i18n";
import { GwMatchupsView } from "./GwAnalysisPage";
import { loadFixtureMatrix, loadSummary, type FixtureMatrixData } from "@/data/load";
import { loadSdpStats } from "@/data/sdpStats";
import type { SummaryData, TeamFixture, TeamRecord, VenueUnit } from "@/data/types";
import { copyGwBriefing, downloadGwBriefing, prepareGwBriefingFacebook, shareGwBriefing } from "@/lib/gwBriefingShare";
import { fetchInsightStatus, fetchInsightSummary } from "@/lib/planServer";

vi.mock("@/data/load", () => ({ loadFixtureMatrix: vi.fn(), loadSummary: vi.fn() }));
vi.mock("@/data/sdpStats", async original => ({ ...await original<object>(), loadSdpStats: vi.fn() }));
vi.mock("@/lib/planServer", () => ({ fetchInsightStatus: vi.fn(), fetchInsightSummary: vi.fn() }));
vi.mock("@/lib/gwBriefingShare", async original => ({ ...await original<object>(), copyGwBriefing: vi.fn(), shareGwBriefing: vi.fn(),
  prepareGwBriefingFacebook: vi.fn(), downloadGwBriefing: vi.fn() }));

function fixture(id: number, gw: number, home: boolean, mean: number): TeamFixture {
  return { fixture: id, gw, kickoff_time: `2026-09-${gw === 3 ? "12" : gw === 5 ? "20" : "27"}T14:00:00Z`,
    opponent_team_code: home ? 2 : 1, opponent_short_name: home ? "BET" : "ALP", was_home: home, lambda_for: mean, lambda_against: 1.2,
    probability_clean_sheet: 0.3, attack_ease_index: null, defence_ease_index: null, overall_ease_index: null, ease_index_formula_version: "v1", official_fdr: 3,
    stage_a_league_average_team: false };
}
function matrix(): FixtureMatrixData {
  const teams: TeamRecord[] = ["latest-record", "old-record"].flatMap(run_id => [true, false].map(home => ({
    run_id, season: "2026-27", as_of: run_id === "latest-record" ? "2026-09-18T08:00:00Z" : "2026-09-10T08:00:00Z",
    team_code: home ? 1 : 2, team_name: home ? "Alpha" : "Beta", short_name: home ? "ALP" : "BET", form: null,
    fixtures: run_id === "latest-record" ? [fixture(41, 5, home, 1.8), fixture(61, 7, home, 2.6)] : [fixture(11, 3, home, 0.6)],
  })));
  return { teams, manifest: null, easeIndexFormulaVersion: "v1", schedule: { schema_version: 2, semantics: "current_at_export_not_forecast_vintage",
    export_created_at: "2026-09-19T09:00:00Z", database_sha256: "a".repeat(64), teams: [
      { season: "2026-27", team_code: 1, team_name: "Alpha", short_name: "ALP", fixtures: [fixture(41, 5, true, 1.8), fixture(42, 5, true, 1.8), fixture(61, 7, true, 2.6)] },
    ] } };
}
const summary: SummaryData = { latest_run: { run_id: "latest-record", season: "2026-27", as_of: "2026-09-18T08:00:00Z", created_at: null,
  gw_from: 5, gw_to: 7, status: null, component_modes: null }, roster: { players: 0, teams: 2 }, next_gameweek: null,
  top_xp: [], horizon_top_xp: [], flagged_top_xp: [], easiest_fixtures: [], hardest_fixtures: [], optimizer_plans: [], ease_index_formula_version: "v1" };

beforeEach(() => {
  setLanguage("en", false);
  vi.clearAllMocks();
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-09-19T10:00:00Z"));
  vi.stubGlobal("fetch", vi.fn());
  vi.mocked(loadFixtureMatrix).mockResolvedValue(matrix());
  vi.mocked(loadSummary).mockResolvedValue(summary);
  vi.mocked(loadSdpStats).mockRejectedValue(new Error("Optional statistics absent"));
  vi.mocked(copyGwBriefing).mockResolvedValue(undefined);
  vi.mocked(shareGwBriefing).mockResolvedValue("shared");
  vi.mocked(prepareGwBriefingFacebook).mockResolvedValue({ url: "https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Fwww.thecometfpl.com%2F", instruction: "Briefing copied. Paste the text into Facebook." });
});
afterEach(() => { act(() => setLanguage("en", false)); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

function GwAnalysisPage({ initialGw = null }: { initialGw?: number | null }) {
  const [gw, setGw] = useState(initialGw);
  return <><LanguageToggle /><GwMatchupsView requestedGw={gw} onGwChange={setGw} /></>;
}
async function ready() { return screen.findByLabelText(/Analysis message|ข้อความสรุป GW/) as Promise<HTMLTextAreaElement>; }
function sources() { fireEvent.click(screen.getByText("Sources & how to read this")); }

it("advances the default to the next scheduled GW and preserves an explicit historical selection", async () => {
  render(<GwAnalysisPage />); await ready();
  vi.mocked(Date.now).mockReturnValue(Date.parse("2026-09-24T12:00:00Z"));
  fireEvent.focus(window);
  expect(screen.getByRole("combobox", { name: "Gameweek" })).toHaveValue("7");
  fireEvent.change(screen.getByRole("combobox", { name: "Gameweek" }), { target: { value: "5" } });
  fireEvent.focus(window);
  expect(screen.getByRole("combobox", { name: "Gameweek" })).toHaveValue("5");
});

it("shows the next scheduled GW as unavailable when its forecast has not been published", async () => {
  const data = matrix();
  data.schedule.teams[0].fixtures.push(fixture(51, 6, true, 1.2));
  data.schedule.teams[0].fixtures.at(-1)!.kickoff_time = "2026-09-25T14:00:00Z";
  vi.mocked(Date.now).mockReturnValue(Date.parse("2026-09-24T12:00:00Z"));
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />);
  await screen.findByRole("option", { name: "GW6 (forecast unavailable)" });
  expect(screen.getByRole("combobox", { name: "Gameweek" })).toHaveValue("6");
  expect(screen.queryByRole("textbox", { name: "Analysis message" })).not.toBeInTheDocument();
  expect(screen.queryByRole("article")).not.toBeInTheDocument();
});

it("shows published goal averages, team clean-sheet chances and a collapsed briefing", async () => {
  render(<GwAnalysisPage />);
  const text = await ready();
  expect(screen.getByRole("heading", { name: "The fixture outlook" })).toBeVisible();
  expect(screen.queryByRole("region", { name: "Home & away records" })).toBeNull();
  expect(text).not.toBeVisible();
  fireEvent.click(screen.getByText("Show message text"));
  expect(text).toBeVisible();
  expect(text).toHaveAttribute("readonly");
  expect(text).toHaveAttribute("lang", "en");
  expect(text.value).toContain("GW5 | THE COMET FPL");
  expect(text.value).toContain("1. Alpha vs Beta\n📊 xG: ALP 1.80 – 1.80 BET · 🛡️ %CS: ALP 30.0% – 30.0% BET");
  expect(text.value).not.toContain("(2) - (2)");
  expect(screen.getByText(/Model expected goals \(xG\) and team clean-sheet probabilities/)).toBeInTheDocument();
  const match = screen.getByRole("article", { name: "Alpha v Beta" });
  expect(within(match).getAllByText("1.80")).toHaveLength(2);
  expect(within(match).getByRole("group", { name: "Alpha goal outlook" })).toHaveTextContent("Expected goals: 1.80xG");
  expect(within(match).getAllByText("30.0%")).toHaveLength(2);
  expect(screen.queryByRole("checkbox", { name: /Edit|review/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Reset draft" })).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: /reason/i })).not.toBeInTheDocument();
  expect(screen.getByLabelText("Forecast record").closest("details")).not.toHaveAttribute("open");
  expect(fetchInsightStatus).not.toHaveBeenCalled();
  expect(fetchInsightSummary).not.toHaveBeenCalled();
  expect(fetch).not.toHaveBeenCalled();
});

it("selects only actual published GW keys and retains explicit vintage control in details", async () => {
  render(<GwAnalysisPage />); await ready();
  const gw = screen.getByRole("combobox", { name: "Gameweek" });
  expect(within(gw).getAllByRole("option").map(option => option.textContent)).toEqual(["GW5", "GW7"]);
  expect((await ready()).value).toContain("1/2 fixtures match");
  fireEvent.change(gw, { target: { value: "7" } });
  expect((await ready()).value).toContain("GW7 | THE COMET FPL");
  expect((await ready()).value).toContain("📊 xG: ALP 2.60 – 2.60 BET · 🛡️ %CS: ALP 30.0% – 30.0% BET");
  sources();
  fireEvent.change(screen.getByRole("combobox", { name: "Forecast record" }), { target: { value: "old-record" } });
  expect((await ready()).value).toContain("GW3 | THE COMET FPL");
  expect(gw).toHaveValue("3");
});

it("shares exactly the read-only displayed message without storing user data", async () => {
  const storage = vi.spyOn(Storage.prototype, "setItem");
  render(<GwAnalysisPage />);
  const fullText = (await ready()).value;
  fireEvent.click(screen.getByRole("button", { name: "Copy text" }));
  await waitFor(() => expect(copyGwBriefing).toHaveBeenCalledWith(fullText));
  expect(await screen.findByRole("button", { name: "Copied" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Share" }));
  await waitFor(() => expect(shareGwBriefing).toHaveBeenCalledWith(fullText));
  expect(storage).not.toHaveBeenCalled();
});

it("clears old copy/share feedback when language or GW changes", async () => {
  render(<GwAnalysisPage />); await ready();
  fireEvent.click(screen.getByRole("button", { name: "Copy text" }));
  await screen.findByRole("button", { name: "Copied" });
  fireEvent.click(screen.getByRole("button", { name: "TH" }));
  expect(screen.getByRole("button", { name: "คัดลอกข้อความ" })).toBeEnabled();
  act(() => setLanguage("en", false));
  expect(screen.queryByRole("button", { name: "Copied" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByRole("combobox", { name: "Gameweek" }), { target: { value: "7" } });
  expect((await ready()).value).toContain("GW7");
});

it("copies before offering a Facebook link and downloads the whole post without a popup", async () => {
  const open = vi.spyOn(window, "open");
  render(<GwAnalysisPage />);
  const fullText = (await ready()).value;
  fireEvent.click(screen.getByRole("button", { name: "Copy for Facebook" }));
  expect(await screen.findByRole("link", { name: "Open Facebook and paste" })).toHaveAttribute("rel", "noopener noreferrer");
  expect(prepareGwBriefingFacebook).toHaveBeenCalledWith(fullText);
  expect(open).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "TXT" }));
  expect(downloadGwBriefing).toHaveBeenCalledWith(fullText);
});

it("does not fill a missing goal estimate or clean-sheet probability with zero", async () => {
  const data = matrix();
  data.teams[0].fixtures[0].lambda_for = null;
  data.teams[0].fixtures[0].probability_clean_sheet = null;
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />); await ready();
  const match = screen.getByRole("article", { name: "Alpha v Beta" });
  expect(within(match).getAllByText("—")).toHaveLength(2);
  expect(within(match).queryByText("0%")).not.toBeInTheDocument();
  expect(within(match).queryByText("(0.00)")).not.toBeInTheDocument();
});

it("retains observed zero and exact expected goals without rounded scorelines", async () => {
  const data = matrix();
  data.teams[0].fixtures[0].lambda_for = 0;
  data.teams[1].fixtures[0].lambda_for = 1.77;
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />); await ready();
  expect(screen.getByRole("group", { name: "Alpha goal outlook" })).toHaveTextContent("Expected goals: 0.00xG");
  expect(screen.getByRole("group", { name: "Beta goal outlook" })).toHaveTextContent("Expected goals: 1.77xG");
  expect(data.teams[1].fixtures[0].lambda_for).toBe(1.77);
});

it("keeps a usable post without SDP statistics and labels the missing context", async () => {
  vi.mocked(loadSummary).mockRejectedValue(new Error("No summary"));
  render(<GwAnalysisPage />);
  expect((await ready()).value).toContain("GW5");
  expect(screen.getByText(/Recent team statistics are unavailable/)).toBeInTheDocument();
  vi.mocked(copyGwBriefing).mockRejectedValueOnce(new Error("Copy denied. Download the text instead."));
  fireEvent.click(screen.getByRole("button", { name: "Copy text" }));
  expect(await screen.findByText("Copy denied. Download the text instead.")).toBeInTheDocument();
});

it("offers no invented post when the forecast cannot be loaded", async () => {
  vi.mocked(loadFixtureMatrix).mockRejectedValue(new Error("Missing"));
  render(<GwAnalysisPage />);
  expect(await screen.findByText("This matchweek is not available yet")).toBeInTheDocument();
  expect(screen.queryByRole("textbox", { name: "Analysis message" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Copy text" })).not.toBeInTheDocument();
});

it("keeps the DEMO disclosure in copied text even when optional statistics are absent", async () => {
  const data = matrix();
  data.teams.forEach(team => { team.run_id = `DEMO-${team.run_id}`; });
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />);
  const text = await ready();
  expect(text.value).toMatch(/^DEMO · Synthetic preview only/);
  fireEvent.click(screen.getByRole("button", { name: "Copy text" }));
  await waitFor(() => expect(copyGwBriefing).toHaveBeenCalledWith(text.value));
});

it("does not call pending statistics unavailable or share a briefing that is still loading", async () => {
  let rejectStats!: (error: Error) => void;
  vi.mocked(loadSdpStats).mockReturnValue(new Promise((_resolve, reject) => { rejectStats = reject; }));
  render(<GwAnalysisPage />);
  await screen.findByText(/Loading team statistics for the briefing/);
  expect(screen.queryByText(/Recent team statistics are unavailable/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Copy text" })).not.toBeInTheDocument();
  rejectStats(new Error("Unavailable"));
  await ready();
  expect(screen.getByRole("button", { name: "Copy text" })).toBeEnabled();
});

it("honors a linked GW5 and shows its kickoff in Bangkok time", async () => {
  vi.mocked(Date.now).mockReturnValue(Date.parse("2026-09-24T12:00:00Z"));
  setLanguage("th", false);
  render(<GwAnalysisPage initialGw={5} />);
  const match = await screen.findByRole("article", { name: "Alpha v Beta" });
  expect(screen.getByRole("combobox", { name: "เลือก Gameweek" })).toHaveValue("5");
  expect(within(match).getByText("อา. 20 ก.ย. 21:00 น.")).toBeVisible();
});

function withHistory() {
  const data = matrix();
  const unit = (mean: number, rank: number | null, partial = false): VenueUnit => {
    const measure = (value: number, measured = 6) => ({
      mean: value, measured, paired: 3, references: 8, peer_gap: rank === 14 ? 0.37 : -0.16,
      by_tier: {
        weak: { mean: null, measured: 0 },
        normal: { mean: value, measured: 2 },
        strong: { mean: value, measured: 1 },
      },
    });
    return {
      games: 6, goals: 7, rank,
      tier: (rank === null ? null : rank === 14 ? "weak" : rank === 7 ? "strong" : "normal"),
      groups: { weak: 0, normal: 2, strong: 1, unclassified: 3 },
      measures: {
        expected_goals: measure(mean, partial ? 4 : 6), shots_inside_box: measure(8),
        shots_outside_box: measure(0), touches_in_opposition_box: measure(17), penalty_area_entries: measure(21),
      },
    };
  };
  for (const team of data.teams) {
    const first = team.team_code === 1;
    if (team.run_id === "latest-record") {
      team.fixtures[1].was_home = !first;
    }
    team.matchup = {
      schema_version: 1, competition: "EPL", season: team.season, team_code: team.team_code,
      run_id: team.run_id, as_of: team.as_of.replace("Z", "+00:00"), bootstrap_known_at: team.as_of,
      source_sha256: "a".repeat(64), last_final_gw: 2, revised_kickoffs: 1,
      home: { attack: unit(first ? (team.run_id === "old-record" ? 1.97 : 1.23) : 2.24, 7, first), defence: unit(0.84, 13.5) },
      away: { attack: unit(1.89, null), defence: unit(first ? 1.05 : 0.73, 14) },
    };
  }
  return data;
}

it("displays only the selected fixture's venue records and drops stale values across gameweeks and vintages", async () => {
  const data = withHistory();
  const saved = structuredClone(data.teams);
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />);
  const text = await ready();
  const panel = () => within(screen.getByRole("region", { name: "Home & away records" }));
  expect(panel().getByText("Alpha create at home")).toBeVisible();
  expect(panel().getByText("Beta allow away")).toBeVisible();
  expect(screen.getByText("4/6")).toBeVisible();
  const values = () => within(panel().getByRole("table", { name: "Full venue records" })).getByText("Expected goals (xG)").closest("tr");
  expect(values()).toHaveTextContent(/1\.23.*0\.73/);
  expect(panel().getByText("Weak · #14")).toBeVisible();
  expect(panel().getByText("Strong · #7")).toBeVisible();
  expect(panel().getByText(/0 of 6.*unavailable/i)).toBeVisible();
  fireEvent.change(panel().getByLabelText("Club"), { target: { value: "2" } });
  expect(panel().getByText("Beta create away")).toBeVisible();
  expect(panel().getByText("Alpha allow at home")).toBeVisible();
  expect(panel().getByText("Normal · #13.5")).toBeVisible();
  expect(panel().getByText("Unranked")).toBeVisible();
  fireEvent.click(panel().getByRole("button", { name: "Defence" }));
  expect(values()).toHaveTextContent(/0\.73.*1\.23/);
  fireEvent.click(panel().getByText("Against the same opponents"));
  const peerTable = within(panel().getByRole("table", { name: "Same opponents" }));
  expect(peerTable.getByText("Expected goals (xG)").closest("tr")).toHaveTextContent(/\+0\.37.*-0\.16/);
  expect(text.value).toContain("ALP 1.80 – 1.80 BET");
  expect(data.teams).toEqual(saved);
  fireEvent.change(screen.getByLabelText("Gameweek"), { target: { value: "7" } });
  expect(panel().getByText("Beta create at home")).toBeVisible();
  expect(values()).toHaveTextContent(/2\.24.*1\.05/);
  expect(panel().queryByText("0.73")).toBeNull();
  sources();
  fireEvent.change(screen.getByLabelText("Forecast record"), { target: { value: "old-record" } });
  expect(values()).toHaveTextContent(/1\.97.*0\.73/);
  expect(panel().queryByText("2.24")).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
});

it("keeps the original forecast when venue evidence is absent or inconsistent", async () => {
  const data = withHistory();
  data.teams[1].matchup!.source_sha256 = "b".repeat(64);
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />);
  expect((await ready()).value).toContain("ALP 1.80 – 1.80 BET");
  expect(screen.queryByText("Home & away records")).toBeNull();
});

it("shows historical groups, uncertain measures and peer counts for both units in either language", async () => {
  const data = withHistory();
  const measures = data.teams[0].matchup!.home.attack.measures;
  measures.expected_goals.by_tier.normal.mean = 1.44;
  const shot = measures.shots_inside_box;
  Object.assign(shot, { mean: null, measured: 0, peer_gap: null, paired: 0, references: 0 });
  for (const split of Object.values(shot.by_tier)) Object.assign(split, { mean: null, measured: 0 });
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />); await ready();
  const region = screen.getByRole("region", { name: "Home & away records" });
  const panel = within(region);
  expect(panel.getByText("0/6")).toBeVisible();
  expect(within(panel.getByRole("table", { name: "Full venue records" })).getByText("Shots inside box").closest("tr")).toHaveTextContent("—");
  expect(within(panel.getByRole("table", { name: "Full venue records" })).getByText("Shots outside box").closest("tr")).toHaveTextContent("0.00");
  fireEvent.click(panel.getByRole("button", { name: /Normal.*2/ }));
  expect(panel.getByText(/2 of 6.*small sample/i)).toBeVisible();
  expect(panel.getByText(/3 unclassified/)).toBeVisible();
  expect(panel.getByText("1.44")).toBeVisible();
  expect(panel.getByText("1.23")).toBeVisible();
  expect(panel.getByText("0/2")).toBeVisible();
  fireEvent.click(panel.getByText("Against the same opponents"));
  const peers = within(panel.getByRole("table", { name: "Same opponents" }));
  expect(peers.getByText("Expected goals (xG)").closest("tr")).toHaveTextContent(/-0\.16.*\+0\.37/);
  expect(panel.getAllByText("3 paired · 8 references")[0]).toBeVisible();
  expect(panel.getByText(/more conceded/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "TH" }));
  expect(panel.getByText("Alpha เกมรุกในบ้าน")).toBeVisible();
  expect(panel.getByText("Beta เกมรับนอกบ้าน")).toBeVisible();
  expect(panel.getByText(/ตัวอย่างน้อย/)).toBeVisible();
});

it("suppresses evidence with impossible classified coverage while retaining forecast cards", async () => {
  const data = withHistory();
  const xg = data.teams[0].matchup!.home.attack.measures.expected_goals;
  xg.measured = 2;
  xg.paired = 2;
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />); await ready();
  expect(screen.getByRole("article", { name: "Alpha v Beta" })).toBeVisible();
  expect(screen.queryByRole("region", { name: "Home & away records" })).toBeNull();
});

it("does not combine unrelated cutoffs inside a single forecast record", async () => {
  const data = withHistory();
  data.teams.push({ ...data.teams[0], team_code: 3, as_of: "2026-09-18T09:00:00Z", fixtures: [] });
  vi.mocked(loadFixtureMatrix).mockResolvedValue(data);
  render(<GwAnalysisPage />); await ready();
  expect(screen.getByRole("article", { name: "Alpha v Beta" })).toBeVisible();
  expect(screen.queryByRole("region", { name: "Home & away records" })).toBeNull();
});
