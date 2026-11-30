// Page smoke: Summary and Next GW render from read models. Product ownership is explicit:
// Next GW shows only the platform default and diagnostic, while a user-custom plan remains
// in Plan Builder (and gets its own clearly labelled Summary card).

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  loadFixtureMatrix,
  loadNextGw,
  loadPlayerActuals,
  loadPlayerProvisionalActuals,
  loadPlayers,
  loadSummary,
} from "@/data/load";
import summarySample from "@/data/sampleSummary.json";
import nextGwSample from "@/data/sampleNextGw.json";
import playersSample from "@/data/samplePlayers.json";
import teamsSample from "@/data/sampleFixtureMatrix.json";
import type { NextGwPlan, SummaryData, TeamRecord } from "@/data/types";
import { NextGwPage } from "./NextGwPage";
import { SummaryPage } from "./SummaryPage";

const plans: NextGwPlan[] = nextGwSample.plans as unknown as NextGwPlan[];
const customPlan: NextGwPlan = {
  ...plans[0],
  optimizer_run_id: "custom-locked-plan",
  decision_sha256: "custom-decision",
  plan_kind: "user_custom",
  display_label: "Your plan — 1 lock, 1 exclusion",
  policy: {
    locked_codes: [1],
    excluded_codes: [2],
    min_bench_appearance: 0.25,
  },
};

function completeFiveWeekPlan(): NextGwPlan {
  const benchPerPlayer = [1, 2, 3, 4, 2];
  const positionFor = (code: number) => {
    if (code === 1 || code === 12) return "GK";
    if (code <= 5 || code === 13) return "DEF";
    if (code <= 9 || code === 14) return "MID";
    return "FWD";
  };
  const weeks = Array.from({ length: 5 }, (_, index) => {
    const gw = index + 1;
    return {
      gw,
      hit_points: 0,
      squad_cost: 1000,
      captain_code: 1,
      vice_captain_code: 2,
      players: Array.from({ length: 15 }, (_, playerIndex) => {
        const code = playerIndex + 1;
        const isStarter = code <= 11;
        return {
          code,
          web_name: `Player ${code}`,
          position: positionFor(code),
          team_code: 100 + code,
          team_short_name: `T${code}`,
          now_cost: 50,
          role: isStarter
            ? "starting_xi"
            : code === 12
              ? "bench_goalkeeper"
              : "bench_outfield",
          bench_order_index: code >= 13 ? code - 12 : null,
          is_captain: code === 1,
          is_vice_captain: code === 2,
          transferred_in: false,
          transferred_out: false,
          expected_points: isStarter ? 2 : benchPerPlayer[index],
        };
      }),
    };
  });
  const player_xp = Object.fromEntries(
    Array.from({ length: 15 }, (_, playerIndex) => {
      const code = playerIndex + 1;
      return [
        String(code),
        Object.fromEntries(
          weeks.map((week, index) => [
            String(week.gw),
            code <= 11 ? 2 : benchPerPlayer[index],
          ]),
        ),
      ];
    }),
  );
  return { ...plans[0], weeks, player_xp } as NextGwPlan;
}

vi.mock("@/data/load", () => ({
  loadSummary: vi.fn(),
  loadNextGw: vi.fn(),
  loadPlayers: vi.fn(),
  loadPlayerActuals: vi.fn(),
  loadPlayerProvisionalActuals: vi.fn(),
  loadFixtureMatrix: vi.fn(),
}));

const teamsForRunA: TeamRecord[] = teamsSample.teams.map((t) => ({ ...t, run_id: "run-a" }));

beforeEach(() => {
  vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-08-20T12:00:00Z"));
  window.localStorage.clear();
  vi.mocked(loadSummary).mockResolvedValue(summarySample as unknown as SummaryData);
  vi.mocked(loadNextGw).mockResolvedValue({ plans });
  vi.mocked(loadPlayers).mockResolvedValue({ players: playersSample.players, manifest: null });
  vi.mocked(loadPlayerActuals).mockResolvedValue({
    schema: "fpl.dashboard-player-actuals",
    json_schema_version: 9,
    players: [],
  });
  vi.mocked(loadPlayerProvisionalActuals).mockResolvedValue({
    schema: "fpl.dashboard-player-provisional-actuals",
    json_schema_version: 1,
    captured_at: null,
    players: [],
  });
  vi.mocked(loadFixtureMatrix).mockResolvedValue({
    teams: teamsForRunA,
    schedule: {
      schema_version: 1,
      semantics: "current_at_export_not_forecast_vintage",
      export_created_at: "2026-08-20T00:00:00+00:00",
      database_sha256: "d".repeat(64),
      teams: teamsForRunA,
    },
    manifest: null,
    easeIndexFormulaVersion: "fixture-ease-v1",
  });
});
afterEach(() => vi.restoreAllMocks());

it("does not present the previous GW plan as the next GW suggestion", async () => {
  vi.mocked(Date.now).mockReturnValue(Date.parse("2026-08-29T12:00:00Z"));
  const before = JSON.stringify(plans);
  render(<NextGwPage />);
  expect(await screen.findByText(/No platform optimizer plan is published for 2026-27 GW2/)).toBeVisible();
  expect(screen.queryByRole("columnheader", { name: "Plan xP GW1" })).not.toBeInTheDocument();
  expect(JSON.stringify(plans)).toBe(before);
});

it("selects the available next-GW plan instead of an older default", async () => {
  vi.mocked(Date.now).mockReturnValue(Date.parse("2026-08-29T12:00:00Z"));
  const next = structuredClone(plans[0]);
  next.optimizer_run_id = "next-gw-plan";
  next.gw_from += 1; next.gw_to += 1;
  next.weeks = next.weeks.map((week) => ({ ...week, gw: week.gw + 1 }));
  vi.mocked(loadNextGw).mockResolvedValue({ plans: [...plans, next] });
  render(<NextGwPage />);
  expect(await screen.findByRole("columnheader", { name: "Plan xP GW2" })).toBeVisible();
  expect(screen.queryByRole("columnheader", { name: "Plan xP GW1" })).not.toBeInTheDocument();
});

describe("SummaryPage", () => {
  it("shows next GW, optimizer squad summaries, availability watch, and watchlists", async () => {
    render(<SummaryPage />);
    await waitFor(() => expect(screen.getByText(/2026-27 · GW1-3/)).toBeInTheDocument());
    expect(screen.getByText(/First kickoff 2026-08-22 14:00 UTC/)).toBeInTheDocument();
    expect(screen.getByText(/Deadlines are not sourced/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Explain with AI" })).toBeInTheDocument();
    // one platform card per formal plan, labelled by product role, never comparing EV
    expect(screen.getByText("Platform recommendation — default")).toBeInTheDocument();
    expect(screen.getByText("Platform diagnostic sensitivity")).toBeInTheDocument();
    expect(screen.getAllByText(/GW1 squad xP/).length).toBe(2); // one card per plan
    // Legacy forecast status must not masquerade as current FPL reporting.
    expect(screen.getByText(/Availability watch/)).toBeInTheDocument();
    expect(screen.getByText(/Current availability is unknown/)).toBeInTheDocument();
    expect(screen.queryByText(/doubtful 75%/)).not.toBeInTheDocument();
    // player and team watchlists derive from the selected vintage
    expect(screen.getByRole("heading", { name: "Top 15 players · GW1" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "A kinder run of fixtures" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "A tougher run ahead" })).toBeInTheDocument();
  });

  it("separates a saved custom plan from the formal platform cards", async () => {
    window.localStorage.setItem("fpl-solved-plan", customPlan.optimizer_run_id);
    vi.mocked(loadNextGw).mockResolvedValue({ plans: [customPlan, plans[1], plans[0]] });

    render(<SummaryPage />);

    expect(await screen.findByText("Your custom plan")).toBeInTheDocument();
    expect(screen.getByText(/1 locked · 1 excluded · bench floor 25%/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open your plan in Plan Builder/ })).toHaveAttribute(
      "href",
      "#plan-builder?run=custom-locked-plan",
    );
    expect(screen.getByText("Platform recommendation — default")).toBeInTheDocument();
    expect(screen.getByText("Platform diagnostic sensitivity")).toBeInTheDocument();
  });

  it("still renders when browser storage rejects the saved custom-plan lookup", async () => {
    vi.mocked(loadNextGw).mockResolvedValue({ plans: [customPlan, plans[1], plans[0]] });
    const storage = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("storage denied", "SecurityError");
    });
    try {
      render(<SummaryPage />);
      expect(await screen.findByText("Your custom plan")).toBeInTheDocument();
      expect(screen.getByText("Platform recommendation — default")).toBeInTheDocument();
      expect(screen.getByRole("link", { name: /Open your plan in Plan Builder/ })).toHaveAttribute(
        "href",
        "#plan-builder?run=custom-locked-plan",
      );
    } finally {
      storage.mockRestore();
    }
  });
});

describe("NextGwPage", () => {
  it("renders the default plan's XI, captain, bench, the squad pivot, and the diff card", async () => {
    render(<NextGwPage />);
    await waitFor(() =>
      expect(screen.getByText(/Platform Next GW suggestion — GW1/)).toBeInTheDocument(),
    );
    expect(screen.getByText(/Formation/).textContent).toContain("captain Alpha");
    expect(screen.getByRole("heading", { name: "Insight summary" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Explain with AI" })).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: "Enter Next GW suggestion players table fullscreen",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Formation/).textContent).toContain("vice Beta");
    expect(screen.getByText(/Bench \(autosub order/)).toBeInTheDocument();
    // the squad table is the shared pivot: plan EV columns beside the GW fixture chips
    expect(screen.getByRole("columnheader", { name: /Plan xP GW1/ })).toBeInTheDocument();
    // Players-page view switching must not widen this decision table's legacy form profile.
    expect(screen.getByRole("columnheader", { name: "G" })).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Starts" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "CS" })).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "DC" })).not.toBeInTheDocument();
    for (const name of ["Saves/App", "DC/App", "xGC/App", "Pts/App"]) {
      expect(screen.queryByRole("columnheader", { name })).not.toBeInTheDocument();
    }
    expect(screen.getAllByTestId("chip").length).toBeGreaterThan(0);
    // This shared table intentionally keeps its prospective fixture expansion.
    const tableShell = screen
      .getByRole("button", { name: "Enter Next GW suggestion players table fullscreen" })
      .closest<HTMLElement>("[data-fullscreen-mode]");
    expect(tableShell).not.toBeNull();
    await userEvent.click(
      within(tableShell!).getAllByRole("button", { name: /expand fixtures/i })[0],
    );
    expect(within(tableShell!).getByText("Club λ for")).toBeInTheDocument();
    expect(within(tableShell!).getByRole("columnheader", { name: "xP" })).toBeInTheDocument();
    // captain badge marks Alpha in the table
    expect(screen.getAllByText("C").length).toBeGreaterThan(0);
    // the diff card reports overlap and never compares EV across architectures
    expect(screen.getByText(/Default vs diagnostic \(GW1\)/)).toBeInTheDocument();
    expect(screen.getByText(/squad overlap 2\/3/)).toBeInTheDocument();
    expect(screen.getByText(/captain differs/)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Forward team to Squad Draft" }),
    ).toHaveAttribute("href", "#squad-draft?optimizer_run_id=opt-default");
  });

  it("widens the EV horizon via the bounded selector", async () => {
    const user = userEvent.setup();
    render(<NextGwPage />);
    await waitFor(() =>
      expect(screen.getByText(/Platform Next GW suggestion — GW1/)).toBeInTheDocument(),
    );
    await user.click(screen.getByText("3 GWs"));
    expect(await screen.findByText("19.0")).toBeInTheDocument(); // 7.4 + 6.1 + 5.5
  });

  it("switches the pivot to compare the whole roster", async () => {
    const user = userEvent.setup();
    render(<NextGwPage />);
    await waitFor(() =>
      expect(screen.getByText(/Platform Next GW suggestion — GW1/)).toBeInTheDocument(),
    );
    await user.click(screen.getByText("Compare all players"));
    // the whole run-a roster (Alpha, Beta) renders -- Gamma has no read-model row
    expect(await screen.findByText("Squad only")).toBeInTheDocument();
    expect(screen.getAllByText("Alpha").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Beta").length).toBeGreaterThan(0);
  });

  it("colour-codes suggestion rows by role: captain gold, vice pale gold, bench grey", async () => {
    render(<NextGwPage />);
    await waitFor(() =>
      expect(screen.getByText(/Platform Next GW suggestion — GW1/)).toBeInTheDocument(),
    );
    const rowsOf = (name: string) =>
      screen.getAllByText(name).flatMap((element) => {
        const row = element.closest("tr");
        return row ? [row] : [];
      });
    // Alpha captains the default plan: a gold-highlighted row with an amber accent.
    expect(rowsOf("Alpha").some((row) => row.className.includes("bg-amber-100"))).toBe(true);
    // Beta is the vice-captain starter: the paler amber variant.
    expect(rowsOf("Beta").some((row) => row.className.includes("bg-amber-50"))).toBe(true);
    expect(screen.getByText(/row colours: gold = captain/)).toBeInTheDocument();
  });

  it("ignores a saved custom V3 plan and keeps the formal selector unique and platform-only", async () => {
    // Reproduce the screenshot bug exactly: a custom V3 plan sorts before the formal V3 plan,
    // shares its architecture, and is also the locally saved solved run.
    window.localStorage.setItem("fpl-solved-plan", customPlan.optimizer_run_id);
    vi.mocked(loadNextGw).mockResolvedValue({ plans: [customPlan, plans[1], plans[0]] });

    render(<NextGwPage />);
    await waitFor(() =>
      expect(screen.getByText(/Platform Next GW suggestion — GW1/)).toBeInTheDocument(),
    );

    expect(screen.getByText(/Formal platform recommendation/)).toBeInTheDocument();
    expect(screen.getByText(/Optimizer run opt-default/)).toBeInTheDocument();
    expect(screen.queryByText(/custom-locked/)).not.toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Platform model" })).toHaveTextContent(
      plans[0].display_label,
    );
    expect(screen.queryByText(customPlan.display_label)).not.toBeInTheDocument();
  });

  it("shows full post-transfer plan xP sums as player-table footer rows", async () => {
    const user = userEvent.setup();
    vi.mocked(loadNextGw).mockResolvedValue({
      plans: [completeFiveWeekPlan(), plans[1]],
    });

    render(<NextGwPage />);
    await screen.findByText(/Platform Next GW suggestion/);

    expect(
      screen.queryByRole("region", { name: "Squad xP and Bench Boost outlook" }),
    ).not.toBeInTheDocument();
    const footer = screen.getByRole("rowgroup", { name: "Planned squad xP totals" });
    const xiRow = within(footer).getByRole("rowheader", {
      name: "Planned XI xP (11)",
    }).closest("tr");
    const benchRow = within(footer).getByRole("rowheader", {
      name: "Planned bench xP (4)",
    }).closest("tr");
    const squadRow = within(footer).getByRole("rowheader", {
      name: "Planned squad xP (15)",
    }).closest("tr");

    expect(xiRow).toHaveTextContent("110.0");
    expect(xiRow).toHaveTextContent("22.0");
    expect(benchRow).toHaveTextContent("48.0");
    expect(benchRow).toHaveTextContent("4.0");
    expect(benchRow).toHaveTextContent("8.0");
    expect(benchRow).toHaveTextContent("12.0");
    expect(benchRow).toHaveTextContent("16.0");
    expect(squadRow).toHaveTextContent("158.0");
    expect(squadRow).toHaveTextContent("26.0");
    expect(
      within(footer).getByTitle(
        "Highest complete planned bench xP in the loaded horizon",
      ),
    ).toHaveTextContent("16.0");
    expect(within(footer).getAllByRole("row").at(-1)).toBe(squadRow);
    expect(footer).not.toHaveTextContent("Full selected post-transfer plan");
    expect(
      screen.getByText(
        /Full selected post-transfer plan; raw player xP sums, unaffected by table filters/,
      ),
    ).toHaveTextContent(
      "Highest complete bench xP in this loaded horizon: GW4.",
    );

    await user.click(screen.getByText("3 GWs"));
    expect(benchRow).toHaveTextContent("24.0");
    expect(squadRow).toHaveTextContent("90.0");

    await user.click(screen.getByText("Compare all players"));
    expect(benchRow).toHaveTextContent("48.0");
    expect(squadRow).toHaveTextContent("158.0");
  });

  it("displays xG, xA, and xGI as >=30-minute per-match averages in the selected form window", async () => {
    const fixture = (gw: number, minutes: number, xg: number, xa: number) => ({
      gw,
      fixture: gw * 10,
      kickoff_time: `2026-04-0${gw}T14:00:00+00:00`,
      team_code: 101,
      team_short_name: "ALP",
      opponent_team_code: 102,
      opponent_short_name: "BET",
      was_home: true,
      minutes,
      starts: minutes >= 60 ? 1 : 0,
      goals_scored: 0,
      assists: 0,
      clean_sheets: 0,
      goals_conceded: 0,
      saves: 0,
      bonus: 0,
      bps: 15,
      defensive_contribution: 1,
      expected_goals: xg,
      expected_assists: xa,
      expected_goals_conceded: 1,
      points_under_rules_2026_27: 2,
    });
    vi.mocked(loadPlayerActuals).mockResolvedValueOnce({
      schema: "fpl.dashboard-player-actuals",
      json_schema_version: 9,
      players: [
        {
          season: "2025-26",
          code: 1,
          actuals: [
            fixture(1, 90, 0.8, 0.2),
            fixture(2, 45, 0.4, 0.4),
            fixture(3, 10, 1.5, 1.5), // excluded (<30m)
          ],
        },
      ],
    });

    render(<NextGwPage />);
    await waitFor(() => expect(screen.getByRole("columnheader", { name: "xGI" })).toBeInTheDocument());
    const alphaRow = within(screen.getByRole("table")).getByText("Alpha").closest("tr")!;
    expect(within(alphaRow).getByTitle("Observed xG/match (≥30m): 0.60")).toHaveTextContent("0.60");
    expect(within(alphaRow).getByTitle("Observed xA/match (≥30m): 0.30")).toHaveTextContent("0.30");
    expect(within(alphaRow).getByTitle("Observed xGI/match (≥30m): 0.90")).toHaveTextContent("0.90");
  });
});
