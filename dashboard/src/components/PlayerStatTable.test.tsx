import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { resetLanguageForTests, setLanguage } from "@/lib/i18n";
import { DecisionBasis } from "./DecisionBasis";
import { it, expect } from "vitest";
import sample from "@/data/samplePlayers.json";
import type { PlayerRecord } from "@/data/types";
import { PlayerStatTable } from "./PlayerStatTable";

it("sorts unavailable raw totals after measured zero in both directions on Players", async () => {
  const user = userEvent.setup();
  const base = sample.players[0] as PlayerRecord;
  const rows = [null, 0, 4].map((totalXp, i) => ({
    player: { ...base, code: i + 1, web_name: ["Missing", "Zero", "Positive"][i] },
    filtered: [], form: null, totalXp,
  }));
  render(<PlayerStatTable fullscreenLabel="Players" formHeading="Form" view="overall" colorSource="opponent"
    formColumnProfile="players" gwFrom={1} gwTo={2} opponentIndexOf={() => null}
    xpBasis="raw" showGwFromXp rows={rows} />);
  const order = () => screen.getAllByRole("button", { name: "Expand fixtures" })
    .map(button => button.closest("tr")!.textContent!.match(/Missing|Zero|Positive/)?.[0]);
  expect(order()).toEqual(["Positive", "Zero", "Missing"]);
  await user.click(screen.getByRole("button", { name: "xP GW1-2" }));
  expect(order()).toEqual(["Zero", "Positive", "Missing"]);
});

it("shows a weekly score once alongside both opponents, preserves blanks and exposes no raw leg score", () => {
  const player = sample.players[0] as PlayerRecord;
  const filtered = [1, 2].map(fixture => ({ ...player.fixtures[0], fixture, gw: 1, expected_points: 6.25 }));
  render(<PlayerStatTable fullscreenLabel="Players" formHeading="Form" view="overall" colorSource="opponent"
    gwFrom={1} gwTo={3} opponentIndexOf={() => 101} xpBasis="adjusted" showGwFromXp
    rows={[{ player: { ...player, fixtures: filtered, availability_multiplier: .25, chance_of_playing: 25,
      availability_status: "d" }, filtered, totalXp: null, gwFromXp: 3.125, form: null,
      decisionWeeks: [
        { gw: 1, schedule: "scheduled", raw_xp: 12.5, if_available_xp: 12.5, adjusted_xp: 3.125,
          legs: filtered.map(({ fixture }) => ({ fixture, date_relation: "unknown" })), input_role: "next_round" },
        { gw: 2, schedule: "blank", raw_xp: 0, if_available_xp: 0, adjusted_xp: 0,
          legs: [], input_role: "carried_forward" },
      ] }]} />);
  const chips = screen.getAllByTestId("chip");
  expect(chips).toHaveLength(2);
  for (const chip of chips) {
    expect(chip).not.toHaveTextContent("6.3");
    expect(chip.title).not.toContain("6.25");
    expect(chip.dataset.bucket).not.toBe("null");
  }
  expect(within(chips[0].closest("td")!).getAllByText("3.13")).toHaveLength(1);
  expect(screen.getByText(/Blank.*0.00/)).toBeVisible();
  expect(screen.getByText("Missing")).toBeVisible();
});

it("keeps the raw audit zero visible alongside unavailable conditional xP in Thai", async () => {
  const user = userEvent.setup();
  const player = { ...sample.players[0] as PlayerRecord, availability_multiplier: 0, chance_of_playing: 0 };
  const filtered = [{ ...player.fixtures[0], fixture: 1, gw: 1, expected_points: 0 }];
  setLanguage("th", false);
  try {
    const { unmount } = render(<>
      <DecisionBasis basis="conditional" venueOnly={false} onChange={() => {}} />
      <PlayerStatTable fullscreenLabel="Players" formHeading="Form" view="overall" colorSource="opponent"
        gwFrom={1} gwTo={1} opponentIndexOf={() => 101} xpBasis="conditional" showGwFromXp
        renderHistory={() => <p>Observed fixtures</p>}
        rows={[{ player, filtered, totalXp: null, gwFromXp: null, form: null,
          decisionWeeks: [{ gw: 1, schedule: "scheduled", raw_xp: 0, if_available_xp: null,
            adjusted_xp: 0, legs: [{ fixture: 1, date_relation: "unknown" }], input_role: "next_round" }] }]} />
    </>);
    expect(screen.getByRole("radio", { name: "ถ้าพร้อมลงเล่น" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "ปรับแล้ว" })).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Expand fixtures" }));
    expect(screen.getByText("Observed fixtures")).toBeVisible();
    expect(screen.getByText("ถ้าพร้อมลงเล่น – xP")).toBeVisible();
    expect(screen.getByText("ปรับแล้ว 0.00 xP")).toBeVisible();
    expect(screen.getByText(/ค่า xP ดิบที่บันทึกไว้ 0.00/)).toBeVisible();
    unmount();
  } finally {
    resetLanguageForTests();
  }
});
