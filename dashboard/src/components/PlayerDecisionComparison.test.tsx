import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { resetLanguageForTests, setLanguage } from "@/lib/i18n";
import sample from "@/data/samplePlayers.json";
import type { PlayerRecord } from "@/data/types";
import { decisionPlayer } from "@/lib/__fixtures__/datedAvailability";
import { PlayerDecisionComparison } from "./PlayerDecisionComparison";

const base = sample.players[0] as PlayerRecord;
const run = { ...base, gw_from: 1, gw_to: 5 };

function forecast(code: number, multiplier = 1): PlayerRecord {
  const raw = multiplier === 0 ? 0 : code === 1 ? 6 : 4;
  return {
    ...base, code, availability_multiplier: multiplier, web_name: "Twin",
    availability_status: multiplier === 1 ? "a" : "d", chance_of_playing: multiplier * 100,
    current_availability: {
      source: "FPL", season: base.season, code, status: "a", chance_of_playing_next_round: 100,
      news: "Report amended", news_added: null, captured_at: "2026-08-24T11:00:00+01:00",
      capture_id: "current", source_sha256: "a".repeat(64), next_gw: 2, semantics: "current_reported_not_forecast",
    },
    fixtures: [10, 11].map(fixture => ({
      ...base.fixtures[0], fixture, gw: 1, expected_points: raw / 2,
      kickoff_time: fixture === 10 ? "2026-08-22T23:30:00Z" : null,
    })),
    decision: {
      schema_version: 1, player_model: "comet_v3_full_engine", forecast_role: "primary",
      recorded_at: "2026-08-21T19:00:00Z", bootstrap_known_at: "2026-08-21T12:00:00Z", next_gw: 1,
      notice_kind: multiplier === 1 ? null : "injury", notice_date: multiplier === 1 ? null : "2026-08-22",
      recent: code === 1 ? { games: 5, minutes_games: 4, starts_games: 3, minutes: 250, starts: 2, sixty: 3 } : null,
      weeks: [1, 2, 3, 4, 5].map(gw => ({
        gw, schedule: gw === 1 ? "scheduled" : "blank", input_role: gw === 1 ? "next_round" : "carried_forward",
        raw_xp: gw === 1 ? raw : 0, adjusted_xp: gw === 1 ? raw * multiplier : 0,
        if_available_xp: multiplier === 0 ? null : gw === 1 ? raw : 0,
        legs: gw === 1 ? [{ fixture: 10, date_relation: multiplier === 1 ? "unknown" : "after" },
          { fixture: 11, date_relation: "unknown" }] : [],
      })),
    },
  };
}

function view(players: PlayerRecord[], selectedRun = run) {
  return <PlayerDecisionComparison players={players} selectedRun={selectedRun} xpBasis="adjusted" venueOnly={false} />;
}

async function pair(players = [forecast(1, .5), forecast(2)]) {
  const user = userEvent.setup();
  const result = render(view(players));
  await user.click(screen.getByRole("button", { name: "Compare players" }));
  await user.click(screen.getByRole("button", { name: /Player A/ }));
  await user.type(screen.getByRole("searchbox"), "twin");
  await user.click(screen.getByRole("button", { name: /Twin.*#1$/ }));
  await user.click(screen.getByRole("button", { name: /Player B/ }));
  expect(within(screen.getByRole("dialog")).queryByText(/#1$/)).toBeNull();
  await user.keyboard("#2{Enter}");
  return { user, ...result };
}

it("compares same-name players by code, shows the change of leader and dated evidence", async () => {
  const { user } = await pair();
  expect(screen.getByText("B +1.00 xP")).toBeVisible();
  expect(screen.getByText("A +2.00 xP")).toBeVisible();
  expect(screen.getByText("250 / 4")).toBeVisible();
  expect(screen.getByText("2 / 3")).toBeVisible();
  expect(screen.getByText("3 / 4")).toBeVisible();
  await user.click(screen.getByRole("radio", { name: "3 GWs" }));
  expect(screen.getByText("GW1–3")).toBeVisible();
  expect(screen.getByText("B +1.00 xP")).toBeVisible();
  await user.click(screen.getByText("Forecast inputs and FPL news"));
  expect(screen.getByText(/doubtful.*50%/)).toBeVisible();
  expect(screen.getAllByText(/Report amended/)[0]).toBeVisible();
  for (const time of ["17:30", "19:00", "12:00", "10:00"]) {
    expect(screen.getAllByText(new RegExp(time + ".*UTC"))[0]).toBeVisible();
  }
  await user.click(screen.getByText("Weekly xP and fixtures"));
  expect(screen.getAllByText(/2026-08-23/)[0]).toBeVisible();
  expect(screen.getAllByText(/Date unknown/)[0]).toBeVisible();
  expect(screen.getAllByText(/Blank/)[0]).toBeVisible();
  expect(screen.getAllByText(/Carried from GW1/)[0]).toBeVisible();
  expect(screen.getAllByText(/Double/)[0]).toBeVisible();
});

it("keeps a missing week out of a five-week comparison and distinguishes a blank", async () => {
  const p = forecast(1);
  Object.assign(p.decision!.weeks[3], { schedule: "missing", if_available_xp: null });
  const { user } = await pair([p, forecast(2)]);
  await user.click(screen.getByRole("radio", { name: "5 GWs" }));
  expect(screen.getByText(/Incomplete schedule/)).toBeVisible();
  expect(screen.queryByText(/\+2.00 xP/)).toBeNull();
  await user.click(screen.getByText("Weekly xP and fixtures"));
  expect(screen.getByText(/Missing schedule/)).toBeVisible();
  expect(screen.getAllByText(/Blank/)[0]).toBeVisible();
});

it("counts reopened weeks in the adjusted comparison and scopes the closed-week message", async () => {
  const opponent = forecast(2);
  const cleared = decisionPlayer(forecast(1));
  cleared.decision!.bootstrap_known_at = opponent.decision!.bootstrap_known_at;
  cleared.decision!.recorded_at = opponent.decision!.recorded_at;
  const { user } = await pair([cleared, opponent]);
  expect(screen.getByText(/No available trials in the scheduled weeks of this range/)).toBeVisible();
  await user.click(screen.getByRole("radio", { name: "5 GWs" }));
  const adjusted = screen.getByRole("row", { name: /Adjusted xP/ });
  expect(within(adjusted).getByText("7.75")).toBeVisible();
  expect(within(adjusted).getByText("A +3.75 xP")).toBeVisible();
  expect(screen.queryByText(/No available trials/)).toBeNull();
  await user.click(screen.getByText("Weekly xP and fixtures"));
  expect(screen.getByText("Adjusted 4.25 · If available 4.25")).toBeVisible();
  expect(screen.getByText("Adjusted 3.50 · If available 3.50")).toBeVisible();
  expect(screen.queryByText(/Zero after notice date/)).toBeNull();
});

it("retains raw zero for audit and explains a zero after a notice without a conditional winner", async () => {
  const { user } = await pair([forecast(1, 0), forecast(2)]);
  expect(screen.getByText(/No available trials/)).toBeVisible();
  expect(screen.getAllByText(/B \+4.00 xP/)).toHaveLength(1);
  await user.click(screen.getByText("Weekly xP and fixtures"));
  expect(screen.getByText(/Raw audit 0.00/)).toBeVisible();
  expect(screen.getByText(/Zero after notice date/)).toBeVisible();
  expect(screen.getByText(/advisory/)).toBeVisible();
});

it("flags a zero multiplier after the notice even with positive raw xP", async () => {
  const a = forecast(1, 0);
  a.fixtures[0].expected_points = 3;
  a.decision!.weeks[0].raw_xp = 3;
  const { user } = await pair([a, forecast(2)]);
  await user.click(screen.getByText("Weekly xP and fixtures"));
  expect(screen.getByText("Raw audit 3.00")).toBeVisible();
  expect(screen.getByText(/Zero after notice date/)).toBeVisible();
});

it("does not flag a raw zero when the multiplier is positive or the fixture falls on the notice date", async () => {
  const a = forecast(1, .5);
  a.fixtures.forEach(f => { f.expected_points = 0; });
  Object.assign(a.decision!.weeks[0], { raw_xp: 0, adjusted_xp: 0, if_available_xp: 0 });
  const b = forecast(2, 0);
  b.decision!.notice_date = "2026-08-23";
  b.decision!.weeks[0].legs[0].date_relation = "on";
  const { user } = await pair([a, b]);
  await user.click(screen.getByText("Weekly xP and fixtures"));
  expect(screen.getByText("On notice date")).toBeVisible();
  expect(screen.queryByText(/Zero after notice date/)).toBeNull();
});

it("clears hidden choices, never revives them", async () => {
  const { rerender } = await pair();
  rerender(view([]));
  expect(screen.getByText(/At least two/)).toBeVisible();
  expect(screen.queryByText(/Twin/)).toBeNull();
  rerender(view([forecast(1), forecast(2)]));
  expect(screen.queryByText(/Twin/)).toBeNull();
});

it("resets across vintages with identical codes", async () => {
  const { rerender } = await pair();
  rerender(view([forecast(1), forecast(2)].map(p => ({ ...p, run_id: "b" })), { ...run, run_id: "b" }));
  expect(screen.queryByText(/Twin/)).toBeNull();
});

it("labels ties and rejects inconsistent source times", async () => {
  const { rerender } = await pair([forecast(1), forecast(2)]);
  const p = forecast(1);
  p.fixtures.forEach(f => { f.expected_points = 2; });
  Object.assign(p.decision!.weeks[0], { raw_xp: 4, adjusted_xp: 4, if_available_xp: 4 });
  rerender(view([p, forecast(2)]));
  expect(screen.getAllByText("Tie")).toHaveLength(2);
  p.decision!.bootstrap_known_at = "2026-08-21T11:00:00Z";
  rerender(view([p, forecast(2)]));
  expect(screen.getByText(/do not match/)).toBeVisible();
});

it("discards an excluded player when the visible squad changes and keeps the other selection", async () => {
  const { user, rerender } = await pair();
  rerender(view([forecast(2), forecast(3), { ...forecast(1), season: "2025-26" }]));
  expect(screen.queryByText(/#1$/)).toBeNull();
  expect(screen.queryByText(/xP$/)).toBeNull();
  rerender(view([forecast(1), forecast(2), forecast(3)]));
  expect(screen.getByRole("button", { name: "Player A" })).toBeVisible();
  expect(screen.getByRole("button", { name: /Player B.*#2/ })).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Player A" }));
  await user.keyboard("nobody");
  expect(screen.getByText("No matching players")).toBeVisible();
  await user.keyboard("{Escape}");
  expect(screen.getByRole("button", { name: "Player A" })).toHaveFocus();
});

it("uses Thai labels and disables windows beyond the selected run", async () => {
  const user = userEvent.setup();
  const players = [forecast(1), forecast(2)];
  players.forEach(p => { p.decision!.weeks.length = 3; });
  setLanguage("th", false);
  try {
    const { unmount } = render(view(players, { ...run, gw_to: 3 }));
    await user.click(screen.getByRole("button", { name: "เปรียบเทียบนักเตะ" }));
    expect(screen.getByRole("radio", { name: "5 GW" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "3 GW" }));
    await user.click(screen.getByRole("button", { name: "นักเตะ A" }));
    await user.keyboard("#1{Enter}");
    await user.click(screen.getByRole("button", { name: "นักเตะ B" }));
    await user.keyboard("#2{Enter}");
    expect(screen.getByText("GW1–3")).toBeVisible();
    expect(screen.getByText("xP ปรับแล้ว")).toBeVisible();
    expect(screen.getByText("xP ถ้าพร้อมลงเล่น")).toBeVisible();
    unmount();
  } finally {
    resetLanguageForTests();
  }
});

it("shows the original reported chance and price next to scores without substituting current values", async () => {
  const b = forecast(2);
  b.chance_of_playing = null;
  b.now_cost = null;
  b.current_price = {
    source: "FPL", code: b.code, season: b.season, now_cost: 130, captured_at: "2026-08-24T11:00:00Z",
    capture_id: "latest", source_sha256: "f".repeat(64), semantics: "current_reported_not_forecast",
  };
  const a = forecast(1, .5);
  a.decision!.recent = { games: 5, minutes_games: 5, starts_games: 5, starts: 5, minutes: 450, sixty: 5 };
  b.decision!.recent = a.decision!.recent;
  await pair([a, b]);
  const table = within(screen.getByRole("table"));
  expect(table.getByRole("row", { name: /GW1 flag.*50%.*–/ })).toBeVisible();
  expect(table.getByRole("row", { name: /Price at forecast.*£12\.8.*–/ })).toBeVisible();
  expect(table.queryByText("Club matches")).toBeNull();
  expect(table.queryByText(/#1/)).toBeNull();
  expect(table.getByRole("columnheader", { name: /A.*Twin.*#1/ })).toBeVisible();
});

it("compares only dated, known fields and scopes a chance change to the original GW", async () => {
  const original = forecast(1, .5);
  const b = { ...forecast(2), current_availability: null };
  const report = { ...original.current_availability!, next_gw: 1, status: "d", chance_of_playing_next_round: 75 };
  const { user, rerender } = await pair([{ ...original, current_availability: report }, b]);
  await user.click(screen.getByText("Forecast inputs and FPL news"));
  expect(screen.getByText(/Flag changed/)).toBeVisible();
  expect(screen.getByText(/No current report/)).toBeVisible();
  function update(fields: Partial<typeof original.current_availability>, player = original) {
    rerender(view([{ ...player, current_availability: { ...report, ...fields } }, b]));
    expect(screen.getByText("B +1.00 xP")).toBeVisible();
    expect(screen.getByText("A +2.00 xP")).toBeVisible();
    expect(screen.getByText("Report amended")).toBeVisible();
  }
  update({ chance_of_playing_next_round: 50 });
  expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
  rerender(view([{ ...original, current_availability: {
    ...report, chance_of_playing_next_round: 50, news: "Training update",
  } }, b]));
  expect(screen.getByText("Training update")).toBeVisible();
  expect(screen.queryByText("Report amended")).toBeNull();
  expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
  expect(screen.getByText("B +1.00 xP")).toBeVisible();
  expect(screen.getByText("A +2.00 xP")).toBeVisible();
  update({ chance_of_playing_next_round: null });
  expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
  update({ chance_of_playing_next_round: 101 });
  expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
  update({ status: null, chance_of_playing_next_round: 50 });
  expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
  update({}, { ...original, chance_of_playing: null });
  expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
  update({ status: "a", chance_of_playing_next_round: null, captured_at: "2026-08-21T12:01:00Z" });
  expect(screen.getByText("Later than original input")).toBeVisible();
  expect(screen.getByText(/Flag changed/)).toBeVisible();
  update({ status: null, chance_of_playing_next_round: 0 });
  expect(screen.getByText(/Flag changed/)).toBeVisible();
  update({ next_gw: 2 });
  expect(screen.getByText(/Different GW/)).toBeVisible();
  expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
  update({ next_gw: null });
  expect(screen.getByText(/GW unknown/)).toBeVisible();
  expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
  update({ next_gw: 2, status: "a" });
  expect(screen.getByText(/Status changed/)).toBeVisible();
  expect(screen.queryByText(/Flag changed/)).toBeNull();
});

it("keeps older, simultaneous and unverified captures visible without claiming changes", async () => {
  const a = forecast(1, .5);
  const b = { ...forecast(2), current_availability: null };
  const { user, rerender } = await pair([a, b]);
  await user.click(screen.getByText("Forecast inputs and FPL news"));
  for (const [captured_at, label] of [
    ["2026-08-21T11:59:59Z", "Earlier than original input"],
    ["2026-08-21T13:00:00+01:00", "Same capture time"],
    ["2026-08-21T23:00:00", "Capture time unverified"],
    ["2026-09-31T12:00:00Z", "Capture time unverified"],
    ["bad", "Capture time unverified"],
  ]) {
    rerender(view([{ ...a, current_availability: { ...a.current_availability!, next_gw: 1, captured_at } }, b]));
    expect(screen.queryByText(/(Flag|Status) changed/)).toBeNull();
    expect(screen.getByText(new RegExp(label))).toBeVisible();
    expect(screen.getByText("Report amended")).toBeVisible();
    expect(screen.getByText(/Original GW1.*50%/)).toBeVisible();
    expect(screen.getByText(/^GW1.*available.*100%/)).toBeVisible();
  }
});
