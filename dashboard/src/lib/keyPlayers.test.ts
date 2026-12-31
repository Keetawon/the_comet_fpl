import { describe, expect, it } from "vitest";
import type { CurrentPlayerAvailability, PlayerObservedActualsRecord, PlayerRecord } from "@/data/types";
import { buildClubKeyPlayers, returnByKickoff } from "./keyPlayers";

const season = "2026-27";
const player = (code: number, status: string | null = "a", chance: number | null = null, extra: Partial<PlayerRecord> = {}) => ({
  season, code, web_name: `P${code}`, position: "MID", team_code: 3, team_short_name: "ARS",
  current_availability: status === null ? null : {
    source: "FPL", semantics: "current_reported_not_forecast", season, code, status, chance_of_playing_next_round: chance,
  } as CurrentPlayerAvailability, ...extra,
}) as PlayerRecord;
type Row = Partial<PlayerObservedActualsRecord["actuals"][number]>;
/** One row per match; null leaves the player out of that match's squad. */
const record = (code: number, xg: (number | null | Row)[], extra: Row = {}, recordSeason = season) => ({
  season: recordSeason, code, actuals: xg.flatMap((value, index) => value === null ? [] : [{
    fixture: index + 1, gw: index + 1, kickoff_time: new Date(Date.UTC(2026, 7, 21 + 7 * index)).toISOString(), team_code: 3,
    minutes: value === 0 ? 0 : 90, starts: value === 0 ? 0 : 1, expected_assists: 0,
    ...(typeof value === "number" ? { expected_goals: value } : value), ...extra,
  }]),
}) as PlayerObservedActualsRecord;
const one = (players: PlayerRecord[], actuals: PlayerObservedActualsRecord[]) => buildClubKeyPlayers(players, actuals, season)[0];

describe("buildClubKeyPlayers", () => {
  it("keeps a long-term absentee at the top by using only the matches he played", () => {
    const club = one([player(1, "i", 0), player(2)], [
      record(1, [0.6, 0.6, 0.6, 0.6, 0, 0, 0, 0]), record(2, [0.4, 0.4, 0.4, 0.4, 1, 1, 1, 1]),
    ]);
    expect(club.key.map(row => row.player.code)).toEqual([2, 1]);
    expect(club.key[1]).toMatchObject({ starts: 4, missed: 4, state: "out" });
    expect(club.key[1].share).toBeCloseTo(0.6); // not 2.4 / 8
    expect(club).toMatchObject({ level: "likely", matches: 8 });
  });

  it("names several key players and adds up the ones who are out", () => {
    const shares = [0.3, 0.2, 0.15, 0.12, 0.11, 0.07, 0.05];
    const actuals = shares.map((share, index) => record(index + 1, [share, share, share, share]));
    const club = one([player(1), player(2), player(3, "s", 0), player(4, "i", 0), player(5, "d", 50), player(6, "i", 0), player(7)], actuals);
    expect(club.key.map(row => row.player.code)).toEqual([1, 2, 3, 4, 5]);
    expect(club.outShare).toBeCloseTo(0.27); // the sixth player and the doubt are not counted
    expect(club.level).toBe("likely");
    expect(club.otherStarters.map(row => row.player.code)).toEqual([6]);
  });

  it.each([
    ["s", 0, "watch", "d", 75], ["i", 0, "unclear", "a", 100], ["a", null, "none", "a", null], ["a", null, "none", null, null],
  ] as const)("a %s/%s player worth 15%% gives %s when the 10%% one is %s/%s", (status, chance, level, otherStatus, otherChance) => {
    const club = one([player(1), player(2, status, chance), player(3, otherStatus, otherChance)],
      [record(1, [0.75, 0.75, 0.75, 0.75]), record(2, [0.15, 0.15, 0.15, 0.15]), record(3, [0.1, 0.1, 0.1, 0.1])]);
    expect(club.level).toBe(level);
  });

  it("drops players who left the squad and matches played for another club or season", () => {
    const actuals = [record(1, [0.5, 0.5, 0.5, 0.5]), record(2, [0.5, 0.5, 0.5, 0.5]), record(3, [9, 9, 9, 9], { team_code: 8 }), record(2, [9, 9, 9, 9], {}, "2025-26")];
    const clubs = buildClubKeyPlayers([player(1, "u", 0), player(2), player(3)], actuals, season);
    expect(clubs).toHaveLength(1);
    expect(clubs[0].key.map(row => [row.player.code, row.share])).toEqual([[2, 0.5]]);
  });

  it("never reads an unmeasured value as zero", () => {
    const missing = { expected_goals: null };
    const club = one([player(1), player(2)], [
      record(1, [0.5, 0.5, 0.5, 0.5, missing]), record(2, [0.5, 0.5, 0.5, 0.5, 5], { starts: null }),
    ]);
    expect(club.matches).toBe(4); // the partly measured match is left out for everyone
    expect(club.key.map(row => [row.share, row.starts])).toEqual([[0.5, 4], [0.5, 4]]);
  });

  it("waits for four club matches and ignores occasional starters", () => {
    expect(buildClubKeyPlayers([player(1)], [record(1, [1, 1, 1])], season)).toEqual([]);
    const club = one([player(1), player(2)], [record(1, [1, 1, 1, 1]), record(2, [9, 0, 0, 0])]);
    expect(club.key.map(row => row.player.code)).toEqual([1]);
  });

  it("counts both legs of a double gameweek", () => {
    const club = one([player(1), player(2)], [record(1, [0.2, 0.2, 0.2, 0.2], { gw: 4 }), record(2, [0.6, 0.6, 0.6, 0.6], { gw: 4 })]);
    expect(club).toMatchObject({ matches: 4 });
    expect(club.key[1].share).toBeCloseTo(0.25);
  });
});

it.each([
  ["Thigh injury - Expected back 2 Jan", "2027-01-02T15:00:00Z", "FPL: back 2 Jan"],
  ["Suspended until 30 Dec", "2027-01-02T15:00:00Z", "FPL: back 30 Dec"], // the previous calendar year
  ["Groin injury - Expected back 16 Jan", "2027-01-02T15:00:00Z", null],
  ["Expected back 2 Jan", "2026-12-30T19:30:00Z", null],
  ["Hamstring injury - Unknown return date", "2027-01-02T15:00:00Z", null],
  ["Expected back 2 Jan", null, null],
])("reads FPL's return date in %j for a %s match", (news, kickoff, expected) => {
  const row = { player: player(1, "i", 0), share: 0.2, starts: 4, missed: 1, state: "out" as const };
  row.player.current_availability!.news = news;
  expect(returnByKickoff(row, kickoff, en => en)).toBe(expected);
});
