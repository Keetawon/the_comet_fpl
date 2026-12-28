import { render, screen, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { loadPlayerForecastVsActual, loadTeamForecastVsActual } from "@/data/load";
import players from "@/data/samplePlayerForecastVsActual.json";
import teams from "@/data/sampleTeamForecastVsActual.json";
import type { DeadlineReport, PlayerForecastVsActualData, TeamForecastVsActualData } from "@/data/types";
import { PlayerForecastVsActualPage } from "@/pages/PlayerForecastVsActualPage";
import { TeamForecastVsActualPage } from "@/pages/TeamForecastVsActualPage";
import { resetLanguageForTests, setLanguage } from "@/lib/i18n";

vi.mock("@/data/load", () => ({
  loadPlayerForecastVsActual: vi.fn(), loadTeamForecastVsActual: vi.fn(),
}));

afterEach(resetLanguageForTests);

function report(done = false): DeadlineReport {
  const stamp = (day: number) => `2026-11-${day}T10:00:00+00:00`;
  const errors = { raw_bias: null, adjusted_bias: null, raw_mae: null, adjusted_mae: null };
  const origins = [12, 13].map((gw) => {
    const open = gw === 13;
    const leads = [1, 2, 3].map(lead => {
      const complete = done && !open && lead === 1;
      const counts = { total: 2, blank: 0, changed: 0, pending: complete ? 0 : 2,
        missing: complete ? 1 : 0, scored: complete ? 1 : 0 };
      return {
        lead, target_gw: gw + lead - 1, status: open ? "preview" as const : complete ? "complete" as const : "pending" as const,
        engines: { v3: 2, other: 0, unknown: 4 }, players: counts, teams: { ...counts },
        errors: complete ? { raw_bias: -1.23, adjusted_bias: 0.45, raw_mae: 1.23, adjusted_mae: 0.45 } : errors,
        goal_crps: complete ? 0.327 : null, clean_sheet_brier: complete ? 0.173 : null,
      };
    });
    return {
      gw, deadline: stamp(open ? 20 : 12), status: open ? "preview" as const : "locked" as const,
      eligible_count: open ? 1 : 3, run_id: (open ? "b" : "a").repeat(64),
      created_at: stamp(open ? 18 : 11), as_of: stamp(open ? 17 : 10), leads,
      horizons: [{ weeks: 3 as const, eligible: 2, scored: 0, missing: 2, errors,
        positions: (["GK", "DEF", "MID", "FWD"] as const).map(position => ({
          position, eligible: position === "MID" ? 2 : 0, scored: 0, spearman: null,
        })) }],
      captain: done && !open ? { eligible: 2, code: 42, adjusted_xp: 4.51, points: 5 }
        : { eligible: open ? 0 : 2, code: null, adjusted_xp: null, points: null },
    };
  });
  return {
    schema_version: 1, player_model: "comet_v3_full_engine", season: "2026-27",
    anchor_run_id: "b".repeat(64), as_of: stamp(17), bootstrap_known_at: stamp(16),
    export_created_at: stamp(19), source_sha256: "c".repeat(64), last_checked_gw: done ? 12 : 11,
    primary_count: 5, excluded_shadow: 7, excluded_older: 17, excluded_late: 1,
    appearance_calibration: null, minutes_60_calibration: null, origins,
  };
}

function mount(view: string, data: DeadlineReport) {
  if (view === "players") {
    vi.mocked(loadPlayerForecastVsActual).mockResolvedValue({ ...players, deadline_monitor: data } as unknown as PlayerForecastVsActualData);
    render(<PlayerForecastVsActualPage />);
  } else {
    vi.mocked(loadTeamForecastVsActual).mockResolvedValue({ ...teams, deadline_monitor: data } as unknown as TeamForecastVsActualData);
    render(<TeamForecastVsActualPage />);
  }
}

it.each(["players", "teams"])("keeps %s deadline decisions separate from the selected older vintage", async view => {
  mount(view, report());
  const panel = await screen.findByRole("region", { name: "V3 deadline report" });
  expect(panel).toHaveTextContent("0 of 1");
  expect(panel).toHaveTextContent("2026-11-16");
  const summary = screen.getByRole("button", { name: "Inspect deadlines" });
  summary.focus();
  await userEvent.keyboard("{Enter}");
  expect(summary).toHaveAttribute("aria-expanded", "true");
  expect(panel).toHaveTextContent("Awaiting official check");
  expect(panel).toHaveTextContent("0 / 2");
  expect(panel).not.toHaveTextContent("0.000");
  expect(panel).toHaveTextContent(view === "players" ? "60+" : "Unknown engine 4");
  fireEvent.change(screen.getByLabelText("Opening GW"), { target: { value: "13" } });
  expect(panel).toHaveTextContent("Deadline still open");
  expect(panel).not.toHaveTextContent("2026-11-10");
});

it.each(["players", "teams"])("shows only published %s scores and clears them on lead changes", async view => {
  mount(view, report(true));
  const panel = await screen.findByRole("region", { name: "V3 deadline report" });
  fireEvent.click(screen.getByText("Inspect deadlines"));
  expect(panel).toHaveTextContent("1 of 1");
  expect(panel).toHaveTextContent("Incomplete outcomes");
  expect(panel).toHaveTextContent(view === "players" ? "-1.230" : "0.327");
  expect(panel).toHaveTextContent(view === "players" ? "+0.450" : "0.173");
  if (view === "players") {
    expect(panel).toHaveTextContent("4.510");
    expect(panel).toHaveTextContent("MID 0 / 2");
  }
  fireEvent.change(screen.getByLabelText("Forecast week"), { target: { value: "2" } });
  expect(panel).toHaveTextContent("Awaiting official check");
  expect(panel).not.toHaveTextContent(view === "players" ? "-1.230" : "0.327");
});

it("shows distinct position rankings for complete three and five week horizons", async () => {
  const data = report(true);
  const [origin] = data.origins;
  data.origins = [origin];
  data.primary_count = origin.eligible_count + data.excluded_late;
  data.anchor_run_id = origin.run_id;
  origin.deadline = origin.created_at;
  data.bootstrap_known_at = data.as_of = origin.created_at;
  origin.as_of = data.as_of;
  data.last_checked_gw = 16;
  const first = origin.leads[0];
  origin.leads = [1, 2, 3, 4, 5].map(lead => ({
    ...first, lead, target_gw: origin.gw + lead - 1,
    players: { ...first.players, missing: 0, scored: 2 },
    teams: { ...first.teams, missing: 0, scored: 2 },
  }));
  origin.horizons = ([3, 5] as const).map(weeks => ({
    weeks, eligible: 2, scored: 2, missing: 0, errors: first.errors,
    positions: origin.horizons[0].positions.map(p => p.position === "MID"
      ? { ...p, scored: 2, spearman: weeks === 3 ? 1 : -1 } : p),
  }));
  mount("players", data);
  fireEvent.click(await screen.findByText("Inspect deadlines"));
  for (const [weeks, rank] of [[3, "+1.000"], [5, "-1.000"]]) {
    const section = screen.getByText(`Cumulative points from GW12 · ${weeks} GW`).parentElement;
    expect(section).toHaveTextContent(`MID 2 / 2 · ${rank}`);
  }
});

it("labels preview and official checks in Thai", async () => {
  setLanguage("th", false);
  mount("players", report());
  const panel = await screen.findByRole("region", { name: /รายงาน.*V3/ });
  expect(panel).toHaveTextContent("รอผลยืนยัน");
  expect(panel).toHaveTextContent("ก่อนปิดรับ");
});

it.each(["coverage", "errors", "status", "shape", "extra"])("suppresses invalid %s without breaking the page", async kind => {
  const data = report();
  const first = data.origins[0].leads[0];
  if (kind === "coverage") first.teams.scored = 1;
  if (kind === "errors") first.errors.raw_bias = 0;
  if (kind === "status") data.origins[0].status = "preview";
  if (kind === "extra") Object.assign(first.errors, { note: "unexpected" });
  if (kind === "shape") data.origins[0].leads = [];
  mount("players", data);
  await screen.findByLabelText("Player forecast vintage");
  expect(screen.queryByRole("region", { name: "V3 deadline report" })).toBeNull();
});

function anchorFields(data: DeadlineReport) {
  const origin = data.origins[1];
  return { run_id: origin.run_id, as_of: origin.as_of, created_at: origin.created_at, season: data.season,
    component_modes: { forecast_role: "primary", "player_components.model": data.player_model },
    gw_from: origin.gw, gw_to: origin.leads[2].target_gw };
}

it.each([{run_id: "missing"}, {season: "2025-26"}, {as_of: null}, {created_at: "2026-11-18T10:00:00.000001Z"}, {gw_to: 16}])(
  "discards a report unrelated to the visible anchor %j", async override => {
    vi.resetModules();
    const data = report();
    const run = { ...players.runs[0], ...anchorFields(data), ...override };
    const payload = { ...players, runs: [run], deadline_monitor: data };
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => payload })));
    try {
      const actual = await vi.importActual<typeof import("@/data/load")>("@/data/load");
      const page = await actual.loadPlayerForecastVsActual();
      expect(page).not.toHaveProperty("deadline_monitor");
      expect(page.runs).toHaveLength(1);
    } finally {
      vi.unstubAllGlobals();
    }
  },
);

it("renders the public extensions through both real schema-v9 loaders", async () => {
  vi.resetModules();
  const data = report(true);
  vi.stubGlobal("fetch", vi.fn(async (input: string) => {
    const sample = input.endsWith("player_forecast_vs_actual.json") ? players
      : input.endsWith("team_forecast_vs_actual.json") ? teams : null;
    return { ok: !!sample, status: sample ? 200 : 404, json: async () => ({ ...sample, runs: sample && [...sample.runs, { ...sample.runs[0], ...anchorFields(data) }], deadline_monitor: data }) };
  }));
  try {
    const actual = await vi.importActual<typeof import("@/data/load")>("@/data/load");
    vi.mocked(loadPlayerForecastVsActual).mockImplementationOnce(actual.loadPlayerForecastVsActual);
    vi.mocked(loadTeamForecastVsActual).mockImplementationOnce(actual.loadTeamForecastVsActual);
    const player = render(<PlayerForecastVsActualPage />);
    expect(await screen.findByRole("region", { name: "V3 deadline report" })).toHaveTextContent("1 of 1");
    player.unmount();
    render(<TeamForecastVsActualPage />);
    expect(await screen.findByRole("region", { name: "V3 deadline report" })).toHaveTextContent("1 of 1");
  } finally {
    vi.unstubAllGlobals();
  }
});
