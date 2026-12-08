import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { loadCompetitiveSchedule } from "@/data/competitiveSchedule";
import type { TeamRecord } from "@/data/types";
import { cups, schedule } from "@/data/competitiveSchedule.fixture";
import { BUCKET_CLASSES } from "@/lib/difficulty";
import { CompetitiveFixtureCalendar } from "./CompetitiveFixtureCalendar";

vi.mock("@/data/competitiveSchedule", () => ({loadCompetitiveSchedule: vi.fn()}));
const teams = [{run_id: "unchanged", as_of: "2026-09-14T00:00:00Z", season: "2026-27",
  team_code: 3, team_name: "Arsenal", short_name: "ARS", form: null, fixtures: []}] as TeamRecord[];

describe("club calendar interactions", () => {
  beforeEach(() => {
    vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-09-14T12:00:00Z"));
    vi.mocked(loadCompetitiveSchedule).mockResolvedValue(cups);
  });
  afterEach(() => vi.restoreAllMocks());
  it("opens from today's UK date and the next GW, preserves manual dates, and resets to today", async () => {
    vi.mocked(Date.now).mockReturnValue(Date.parse("2026-09-23T23:30:00Z"));
    const current = structuredClone(schedule);
    current.teams[0].fixtures.push({ ...current.teams[0].fixtures[0], fixture: 60, gw: 6, kickoff_time: "2026-10-10T14:00:00Z" });
    const before = JSON.stringify(current);
    render(<CompetitiveFixtureCalendar teams={teams} schedule={current} fromGw={5} toGw={5} />);
    await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
    expect(screen.getByLabelText("Calendar from")).toHaveValue("2026-09-24");
    expect(screen.getByLabelText("Calendar to")).toHaveValue("2026-10-10");
    // Weekly GW headers carry the compact D-MMM date of the GW's earliest dated fixture
    expect(screen.getByRole("columnheader", { name: /GW6/ })).toBeVisible();
    expect(screen.getByRole("columnheader", { name: /GW6/ })).toHaveTextContent("10-Oct");
    expect(screen.queryByText("GW5")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Arsenal: CUP/ })).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Calendar from"), { target: { value: "2026-09-14" } });
    expect(screen.getByRole("columnheader", { name: /GW5/ })).toBeVisible();
    expect(screen.getByRole("columnheader", { name: /GW5/ })).toHaveTextContent("19-Sep");
    vi.mocked(Date.now).mockReturnValue(Date.parse("2026-09-25T12:00:00Z"));
    fireEvent.focus(window);
    expect(screen.getByLabelText("Calendar from")).toHaveValue("2026-09-14");
    fireEvent.click(screen.getByRole("button", { name: "Reset calendar" }));
    expect(screen.getByLabelText("Calendar from")).toHaveValue("2026-09-25");
    expect(JSON.stringify(current)).toBe(before);
  });
  it("does not reopen a completed GW when the schedule has no future dated fixtures", async () => {
    vi.mocked(Date.now).mockReturnValue(Date.parse("2026-09-24T12:00:00Z"));
    render(<CompetitiveFixtureCalendar teams={teams} schedule={schedule} fromGw={5} toGw={5} />);
    await screen.findByText(/No upcoming dated Premier League fixtures/);
    expect(screen.getByLabelText("Calendar from")).toHaveValue("2026-09-24");
    expect(screen.queryByText("GW5")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
  it("expands and collapses daily international dates with keyboard focus, fixtures and CSV preserved", async () => {
    const user = userEvent.setup();
    render(<CompetitiveFixtureCalendar teams={teams} schedule={schedule} fromGw={5} toGw={5} />);
    await screen.findByRole("button", {name: /Arsenal: CUP/});
    await user.clear(screen.getByLabelText("Calendar to"));
    await user.type(screen.getByLabelText("Calendar to"), "2026-10-07");
    await user.click(screen.getByRole("radio", {name: "Daily"}));
    const expand = screen.getByRole("button", {name: /Expand international break/});
    expect(expand).toHaveAttribute("aria-expanded", "false");
    const table = screen.getByRole("table", {name: "All competitions by day"});
    expect(within(table).getAllByRole("columnheader")).toHaveLength(10);
    expect(screen.getByRole("button", {name: /Arsenal: AVL/})).toHaveTextContent("21 Sept");
    expect(screen.getByText(/24 days · 9 columns/)).toBeVisible();
    const create = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:calendar");
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await user.click(screen.getByRole("button", {name: "CSV"}));
    const csv = await new Promise<string>((resolve) => {
      const reader = new FileReader(); reader.onload = () => resolve(reader.result as string);
      reader.readAsText(create.mock.calls[0][0] as Blob);
    });
    expect(csv).toContain("International break · 2026-09-21 – 2026-10-06");
    expect(csv).toContain("AVL");
    expect(csv).toContain("1d listed gap");
    create.mockRestore(); click.mockRestore();
    expand.focus(); await user.keyboard("{Enter}");
    const collapse = screen.getByRole("button", {name: /Collapse international break/});
    await waitFor(() => expect(collapse).toHaveFocus());
    expect(collapse).toHaveAttribute("aria-expanded", "true");
    expect(within(table).getAllByRole("columnheader")).toHaveLength(25);
    expect(screen.getByRole("button", {name: /Arsenal: AVL/})).toHaveTextContent("1d listed gap");
    await user.keyboard("{Enter}");
    await waitFor(() => expect(screen.getByRole("button", {name: /Expand international break/})).toHaveFocus());
    expect(within(table).getAllByRole("columnheader")).toHaveLength(10);
    await user.click(screen.getByRole("radio", {name: "Weekly"}));
    expect(screen.queryByRole("button", {name: /Expand international break/})).not.toBeInTheDocument();
    expect(screen.getByText("DGW · 2 fixtures")).toBeVisible();
  });
  it("switches Weekly/Daily without changing fixtures and exports daily dates and listed gaps", async () => {
    const user = userEvent.setup();
    const before = JSON.stringify([schedule, cups]);
    render(<CompetitiveFixtureCalendar teams={teams} schedule={schedule} fromGw={5} toGw={5} />);
    await screen.findByRole("button", {name: /Arsenal: CUP/});
    await user.click(screen.getByRole("radio", {name: "Daily"}));
    // Daily headers already show the day & month in their own label, so no extra GW date subtitle appears
    expect(screen.queryByText("19-Sep")).not.toBeInTheDocument();
    const table = screen.getByRole("table", {name: "All competitions by day"});
    expect(within(table).getAllByRole("columnheader")).toHaveLength(9);
    expect(screen.getByRole("button", {name: /Arsenal: BHA/})).toHaveTextContent("2d listed gap");
    expect(screen.getByRole("button", {name: /Arsenal: BHA/})).toHaveTextContent("15:00");
    expect(within(table).getAllByText("DGW")).toHaveLength(2);
    expect(screen.getByRole("button", {name: /Arsenal: International break/}).closest("td")?.className).toContain("bg-yellow-100");
    const create = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:calendar");
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await user.click(screen.getByRole("button", {name: "CSV"}));
    const csv = await new Promise<string>((resolve) => {
      const reader = new FileReader(); reader.onload = () => resolve(reader.result as string);
      reader.readAsText(create.mock.calls[0][0] as Blob);
    });
    expect(csv).toContain("Sat · 2026-09-19");
    expect(csv).toContain("2d listed gap");
    expect(csv).toContain("No listed club fixture; rest unconfirmed");
    expect(csv).toContain("International break");
    expect(csv).toContain("AVL"); // A club game is retained even inside an international window.
    create.mockRestore(); click.mockRestore();
    await user.click(screen.getByRole("radio", {name: "Weekly"}));
    expect(screen.getByRole("table", {name: "All competitions by period"})).toBeVisible();
    expect(screen.getByText("DGW · 2 fixtures")).toBeVisible();
    expect(JSON.stringify([schedule, cups])).toBe(before);
  });
  it("clips Daily to exact dates while Weekly retains the whole DGW, and reset restores Weekly", async () => {
    const user = userEvent.setup();
    render(<CompetitiveFixtureCalendar teams={teams} schedule={schedule} fromGw={5} toGw={5} />);
    await screen.findByRole("button", {name: /Arsenal: CUP/});
    await user.click(screen.getByRole("radio", {name: "Daily"}));
    await user.clear(screen.getByLabelText("Calendar from"));
    await user.type(screen.getByLabelText("Calendar from"), "2026-09-19");
    await user.clear(screen.getByLabelText("Calendar to"));
    await user.type(screen.getByLabelText("Calendar to"), "2026-09-19");
    expect(screen.getByRole("button", {name: /Arsenal: BHA/})).toHaveTextContent("2d listed gap");
    expect(screen.queryByRole("button", {name: /Arsenal: AVL/})).not.toBeInTheDocument();
    await user.click(screen.getByRole("radio", {name: "Weekly"}));
    expect(screen.getByRole("button", {name: /Arsenal: AVL/})).toBeVisible();
    await user.click(screen.getByRole("radio", {name: "Daily"}));
    await user.click(screen.getByRole("button", {name: "Reset calendar"}));
    expect(screen.getByRole("radio", {name: "Weekly"})).toBeChecked();
  });
  it("shows league difficulty, keeps cup blue, and supports a reversible empty range", async () => {
    const user = userEvent.setup();
    render(<CompetitiveFixtureCalendar teams={teams} schedule={schedule} fromGw={5} toGw={5} />);
    const cup = await screen.findByRole("button", {name: /Arsenal: CUP/});
    expect(cup.className).toContain("bg-blue-100");
    expect(cup.textContent).toContain("LC");
    // Weekly column headers show the compact D-MMM date under both the GW label and the cup-week label
    expect(screen.getByRole("columnheader", { name: /GW5/ })).toHaveTextContent("19-Sep");
    expect(screen.getByRole("columnheader", { name: /LC/ })).toHaveTextContent("16-Sep");
    const international = screen.getByRole("button", { name: /Arsenal: International break/ });
    expect(international.closest("td")?.className).toContain("bg-yellow-100");
    expect(screen.getByText("DGW · 2 fixtures")).toBeVisible();
    await user.click(screen.getByRole("radio", {name: "Official FDR"}));
    expect(screen.getByRole("button", {name: /Arsenal: BHA/}).className).toContain("red");
    expect(cup.className).toContain("bg-blue-100");
    expect(international.closest("td")?.className).toContain("bg-yellow-100");
    await user.clear(screen.getByLabelText("Calendar from"));
    await user.type(screen.getByLabelText("Calendar from"), "2027-01-01");
    expect(screen.getByRole("alert")).toHaveTextContent("end date");
    await user.click(screen.getByRole("button", {name: "Reset calendar"}));
    expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2);
  });
  it("colours PL fixtures by the selected opponent strength component and resets to Overall", async () => {
    const user = userEvent.setup();
    const arsenalFixture = {
      ...schedule.teams[0].fixtures[0],
      lambda_for: 0.7, lambda_against: 0.75, probability_clean_sheet: null,
      attack_ease_index: null, defence_ease_index: null, overall_ease_index: null,
      ease_index_formula_version: "fixture-ease-v1", stage_a_league_average_team: false,
      official_fdr: 5,
    };
    const forecastTeams: TeamRecord[] = [
      { ...teams[0], fixtures: [arsenalFixture] },
      {
        ...teams[0], team_code: 36, team_name: "Brighton", short_name: "BHA",
        fixtures: [{
          ...arsenalFixture, fixture: 39,
          opponent_team_code: 7, opponent_short_name: "AVL",
          lambda_for: 1.3, lambda_against: 1.25,
        }],
      },
    ];
    const current = structuredClone(schedule);
    current.teams[0].fixtures[0].official_fdr = 2;
    render(<CompetitiveFixtureCalendar teams={forecastTeams} schedule={current} fromGw={5} toGw={5} />);

    const pl = screen.getByRole("button", { name: /Arsenal: BHA/ });
    const cup = await screen.findByRole("button", { name: /Arsenal: CUP/ });
    const cupClasses = cup.className;
    expect(cup).toHaveClass("bg-blue-100");
    expect(screen.getByRole("radio", { name: "Overall" })).toBeChecked();
    expect(pl).toHaveClass(BUCKET_CLASSES.average);
    await user.hover(pl);
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Opponent strength: 102.0");

    await user.click(screen.getByRole("radio", { name: "Attack" }));
    expect(pl).toHaveClass(BUCKET_CLASSES["much-easier"]);
    expect(cup.className).toBe(cupClasses);
    expect(screen.getByText(/PL colours use opponent defence strength.*lower = weaker opponent defence/)).toBeVisible();
    await user.hover(pl);
    let tooltip = await screen.findByRole("tooltip");
    expect(tooltip).toHaveTextContent("Opponent defence strength: 80.0");
    expect(tooltip).toHaveTextContent("Opponent strength 102 · Atk 130 / Def 80");

    await user.click(screen.getByRole("radio", { name: "Defense" }));
    expect(pl).toHaveClass(BUCKET_CLASSES["much-harder"]);
    expect(cup.className).toBe(cupClasses);
    expect(screen.getByText(/PL colours use opponent attack strength.*lower = weaker opponent attack/)).toBeVisible();
    await user.hover(pl);
    expect(await screen.findByRole("tooltip")).toHaveTextContent("Opponent attack strength: 130.0");

    await user.click(screen.getByRole("radio", { name: "Official FDR" }));
    expect(screen.queryByLabelText("Calendar opponent strength view")).not.toBeInTheDocument();
    expect(pl).toHaveClass(BUCKET_CLASSES.easier);
    expect(cup.className).toBe(cupClasses);
    await user.hover(pl);
    tooltip = await screen.findByRole("tooltip");
    expect(tooltip).toHaveTextContent("Official FDR: 2.0");
    expect(tooltip).not.toHaveTextContent("Opponent strength");

    await user.click(screen.getByRole("button", { name: "Reset calendar" }));
    expect(screen.getByRole("radio", { name: "Opponent strength" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Overall" })).toBeChecked();
    expect(pl).toHaveClass(BUCKET_CLASSES.average);
  });
  it("a missing sidecar leaves PL visible and discloses unknown cup coverage", async () => {
    vi.mocked(loadCompetitiveSchedule).mockRejectedValue(new Error("HTTP 404"));
    render(<CompetitiveFixtureCalendar teams={teams} schedule={schedule} fromGw={5} toGw={5} />);
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("cup workload is unknown"));
    expect(screen.getByRole("button", {name: /Arsenal: BHA/})).toBeVisible();
  });
  it("keeps international breaks visible in an otherwise empty date range", async () => {
    const user = userEvent.setup();
    render(<CompetitiveFixtureCalendar teams={teams} schedule={schedule} fromGw={5} toGw={5} />);
    await screen.findByRole("button", {name: /Arsenal: CUP/});
    await user.clear(screen.getByLabelText("Calendar to"));
    await user.type(screen.getByLabelText("Calendar to"), "2026-10-01");
    await user.clear(screen.getByLabelText("Calendar from"));
    await user.type(screen.getByLabelText("Calendar from"), "2026-09-22");
    expect(screen.getByRole("button", {name: /Arsenal: International break/})).toBeVisible();
    expect(screen.queryByRole("button", {name: /Arsenal: BHA/})).not.toBeInTheDocument();
    expect(screen.queryByText("BGW")).not.toBeInTheDocument();
    expect(screen.getByText(/0 listed fixtures/)).toBeVisible();
    const create = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:calendar");
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    await user.click(screen.getByRole("button", { name: "CSV" }));
    const csv = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as string);
      reader.readAsText(create.mock.calls[0][0] as Blob);
    });
    expect(csv).toContain("International break · 21 Sep–6 Oct");
    expect(csv).toContain("2026-09-21 – 2026-10-06");
    expect(csv).toContain("not confirmed player rest");
    expect(csv).toContain("https://www.premierleague.com/");
    create.mockRestore(); click.mockRestore();
  });
  it("keeps a BGW column when the only selected club is blank", async () => {
    const user = userEvent.setup();
    const extra = {...teams[0], team_code: 36, team_name: "Brighton", short_name: "BHA"};
    const withBlank = {...schedule, teams: [...schedule.teams, {...schedule.teams[0], team_code: 36, fixtures: []}]};
    render(<CompetitiveFixtureCalendar teams={[...teams, extra]} schedule={withBlank} fromGw={5} toGw={5} />);
    await screen.findByRole("button", {name: /Arsenal: CUP/});
    await user.click(screen.getByRole("button", {name: "Calendar teams: All teams"}));
    await user.click(screen.getByRole("checkbox", {name: "Brighton"}));
    await user.keyboard("{Escape}");
    const table = screen.getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    expect(within(table).getByText("GW5")).toBeVisible();
    expect(within(table).getByText("BGW")).toBeVisible();
    expect(within(table).queryByText("Midweek")).not.toBeInTheDocument();
  });
});
