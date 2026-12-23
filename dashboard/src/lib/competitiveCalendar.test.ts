import { describe, expect, it } from "vitest";
import { calendarColumns, calendarFixtures, calendarRange, collapseInternationalDays, dailyCalendarColumns, formatShortDayMonth, gwShortDayMonthLabels, listedClubGaps, footballDate, nextFixtureGameweek, leagueSlot, visibleCalendar } from "./competitiveCalendar";

import { schedule, cups } from "@/data/competitiveSchedule.fixture";
import { internationalBreaksForRange } from "@/data/internationalBreaks";

function cupTie(key: string, kickoff: string, competition = "FAC") {
  const base = calendarFixtures(schedule, cups, "2026-27").find(row => row.gw === null)!;
  return { ...base, key, kickoff, competition };
}

describe("descriptive all-competition calendar", () => {
  it("keeps the 14 January FA Cup ties together through Blackburn v Newcastle on Monday", () => {
    const weekend = Array.from({ length: 13 }, (_, i) =>
      cupTie(`tie-${i}`, `2027-01-${String(8 + i % 3).padStart(2, "0")}T15:00:00Z`));
    const monday = cupTie("blackburn-newcastle", "2027-01-11T19:30:00Z");
    const rows = [...weekend, monday];
    const columns = calendarColumns(rows);
    expect(columns).toHaveLength(1);
    expect(columns[0]).toMatchObject({
      label: "FAC", heading: "Cup week", from: "2027-01-08", to: "2027-01-11",
    });
    expect(columns[0].fixtures).toHaveLength(14);
    expect(columns[0].fixtures.at(-1)).toBe(monday);
    expect(calendarColumns([monday, ...weekend.slice(5), ...weekend.slice(0, 5)])).toEqual(columns);
    expect(dailyCalendarColumns(rows, "2027-01-08", "2027-01-11").at(-1)?.fixtures).toEqual([monday]);
  });

  it("keeps Monday separate from other competitions, distant weekends and PL gameweeks", () => {
    const monday = cupTie("fac-monday", "2027-01-11T19:30:00Z");
    const previous = cupTie("previous-fac", "2027-01-03T19:30:00Z");
    const weekend = cupTie("lc-weekend", "2027-01-10T19:30:00Z", "LC");
    const league = { ...cupTie("league", "2027-01-09T19:30:00Z", "PL"), gw: 20 };
    expect(calendarColumns([monday, previous, weekend, league]).map(c => [c.label, c.from, c.to])).toEqual([
      ["FAC", "2027-01-03", "2027-01-03"],
      ["GW20", "2027-01-09", "2027-01-09"],
      ["LC", "2027-01-10", "2027-01-10"],
      ["FAC", "2027-01-11", "2027-01-11"],
    ]);
  });

  it("does not move Tuesday to Thursday European ties even after a same-competition weekend", () => {
    const weekend = cupTie("weekend", "2027-01-10T19:30:00Z", "UCL");
    const midweek = [12, 13, 14].map(day => cupTie(`europe-${day}`, `2027-01-${day}T20:00:00Z`, "UCL"));
    const columns = calendarColumns([...midweek, weekend]);
    expect(columns).toHaveLength(2);
    expect(columns[0].fixtures).toEqual([weekend]);
    expect(columns[1]).toMatchObject({
      label: "UCL", heading: "Midweek", from: "2027-01-12", to: "2027-01-14", fixtures: midweek,
    });
  });

  it("formats fixed-English D-MMM labels deterministically and rejects invalid dates", () => {
    expect(formatShortDayMonth("2026-12-14")).toBe("14-Dec");
    expect(formatShortDayMonth("2026-09-05")).toBe("5-Sep");
    expect(formatShortDayMonth("2026-01-01")).toBe("1-Jan");
    expect(formatShortDayMonth("2027-10-31")).toBe("31-Oct");
    expect(formatShortDayMonth(null)).toBeNull();
    expect(formatShortDayMonth(undefined)).toBeNull();
    expect(formatShortDayMonth("")).toBeNull();
    expect(formatShortDayMonth("2026-9-5")).toBeNull();
    expect(formatShortDayMonth("14-Dec")).toBeNull();
    expect(formatShortDayMonth("2026-02-31")).toBeNull();
    expect(formatShortDayMonth("2026-13-01")).toBeNull();
  });
  it("labels each GW from its earliest valid kickoff, never inventing undated GWs", () => {
    const schedule: { gw: number; kickoff_time: string | null }[] = [
      { gw: 6, kickoff_time: "2026-10-06T18:00:00+00:00" },
      { gw: 6, kickoff_time: "2026-10-06T14:00:00Z" },
      { gw: 7, kickoff_time: null },
    ];
    const vintage: { gw: number; kickoff_time: string | null }[] = [
      // the current schedule owns GW6's date; a later vintage kickoff cannot displace it
      { gw: 6, kickoff_time: "2026-10-09T14:00:00Z" },
      // the vintage backfills a GW the schedule never dates
      { gw: 7, kickoff_time: "2026-10-17T12:00:00Z" },
      // invalid or missing instants never label a GW
      { gw: 8, kickoff_time: "invalid" },
      { gw: 9, kickoff_time: null },
    ];
    expect(gwShortDayMonthLabels(schedule, vintage)).toEqual(
      new Map([
        [6, "6-Oct"],
        [7, "17-Oct"],
      ]),
    );
    expect(gwShortDayMonthLabels([], [{ gw: 6, kickoff_time: "2026-12-14T20:00:00Z" }])).toEqual(
      new Map([[6, "14-Dec"]]),
    );
    expect(gwShortDayMonthLabels([])).toEqual(new Map());
  });
  it("folds each international window independently without hiding games or expanding the date range", () => {
    const rows = calendarFixtures(schedule, cups, "2026-27");
    const windows = internationalBreaksForRange("2026-27", "2026-09-20", "2026-11-18");
    const daily = dailyCalendarColumns(rows, "2026-09-20", "2026-11-18", windows);
    const before = JSON.stringify(daily);
    const folded = collapseInternationalDays(daily, []);
    expect(folded).toHaveLength(daily.length - 15 - 8);
    expect(folded.filter((c) => c.collapsedDays).map((c) => c.collapsedDays)).toEqual([16, 9]);
    expect(folded.flatMap((c) => c.fixtures)).toEqual(daily.flatMap((c) => c.fixtures));
    expect(collapseInternationalDays(daily, ["2026-09-21"])).toHaveLength(daily.length - 8);
    expect(collapseInternationalDays(daily, windows.map((w) => w.from))).toEqual(daily);
    expect(collapseInternationalDays(folded, [])).toEqual(folded);
    const clipped = collapseInternationalDays(dailyCalendarColumns(rows, "2026-09-21", "2026-09-23", windows), []);
    expect(clipped).toHaveLength(1);
    expect(clipped[0]).toMatchObject({ from: "2026-09-21", to: "2026-09-23", collapsedDays: 3 });
    expect(clipped[0].fixtures).toHaveLength(1);
    expect(JSON.stringify(daily)).toBe(before);
  });
  it("keeps every daily date, all DGW legs and overlapping international annotations", () => {
    const rows = calendarFixtures(schedule, cups, "2026-27");
    const before = JSON.stringify(rows);
    const breaks = internationalBreaksForRange("2026-27", "2026-09-14", "2026-09-22");
    const columns = dailyCalendarColumns(rows, "2026-09-14", "2026-09-22", breaks);
    expect(columns).toHaveLength(9);
    expect(columns[0]).toMatchObject({ heading: "Mon", label: "14 Sept", fixtures: [] });
    expect(columns[5].fixtures).toHaveLength(1);
    expect(columns[7].fixtures).toHaveLength(1);
    expect(columns[7].internationalBreak?.from).toBe("2026-09-21");
    expect(columns[8].internationalBreak).toBeDefined();
    expect(columns[8].fixtures).toEqual([]);
    expect(columns.flatMap((c) => c.fixtures)).toEqual(rows);
    expect(dailyCalendarColumns([...rows].reverse(), "2026-09-14", "2026-09-22", breaks)).toEqual(columns);
    expect(JSON.stringify(rows)).toBe(before);
    expect(dailyCalendarColumns(rows, "2026-09-19", "2026-09-19")[0].fixtures).toHaveLength(1);
    expect(dailyCalendarColumns(rows, "", "2026-09-19")).toEqual([]);
    expect(dailyCalendarColumns(rows, "2026-09-20", "2026-09-19")).toEqual([]);
    expect(() => dailyCalendarColumns(rows, "2026-01-01", "2030-01-01")).toThrow("366 days");
  });
  it("counts clear dates between listed games, retaining predecessors outside the visible range", () => {
    const rows = calendarFixtures(schedule, cups, "2026-27");
    const before = JSON.stringify(rows);
    const gaps = listedClubGaps(rows);
    expect(gaps.has(rows[0].key)).toBe(false);
    expect(gaps.get(rows[1].key)).toMatchObject({ days: 2, previousKickoff: rows[0].kickoff });
    expect(gaps.get(rows[2].key)?.days).toBe(1);
    const oneDay = dailyCalendarColumns(rows, "2026-09-19", "2026-09-19");
    expect(gaps.get(oneDay[0].fixtures[0].key)?.days).toBe(2);
    expect(listedClubGaps([...rows].reverse())).toEqual(gaps);
    expect(listedClubGaps([...rows, { ...rows[0], key: "undated", kickoff: null }]).size).toBe(0);
    expect(listedClubGaps([{ ...rows[0], teamCode: 36 }, ...rows.slice(1)]).has(rows[1].key)).toBe(false);
    expect(JSON.stringify(rows)).toBe(before);
  });
  it("uses UK dates across DST and keeps multiple games on one day", () => {
    const base = calendarFixtures(schedule, cups, "2026-27")[0];
    const rows = [
      { ...base, key: "a", kickoff: "2026-10-24T23:30:00Z" },
      { ...base, key: "b", kickoff: "2026-10-25T14:00:00Z" },
      { ...base, key: "c", kickoff: "2026-10-27T00:30:00Z" },
    ];
    const columns = dailyCalendarColumns(rows, "2026-10-24", "2026-10-27");
    expect(columns).toHaveLength(4);
    expect(columns[0].fixtures).toEqual([]);
    expect(columns[1].fixtures).toHaveLength(2);
    expect(listedClubGaps(rows).get("b")?.days).toBe(0);
    expect(listedClubGaps(rows).get("c")?.days).toBe(1);
  });
  it("adds verified international windows without creating fixtures or hiding overlapping DGW legs", () => {
    const rows = calendarFixtures(schedule, cups, "2026-27");
    const windows = internationalBreaksForRange("2026-27", "2026-09-01", "2027-05-31");
    expect(windows.map((w) => [w.from, w.to])).toEqual([
      ["2026-09-21", "2026-10-06"], ["2026-11-09", "2026-11-17"], ["2027-03-22", "2027-03-30"],
    ]);
    const columns = calendarColumns(rows, windows);
    expect(columns.flatMap((c) => c.fixtures)).toEqual(calendarColumns(rows).flatMap((c) => c.fixtures));
    expect(columns.filter((c) => c.heading === "International break")).toHaveLength(3);
    expect(columns.find((c) => c.label === "GW5")?.fixtures).toHaveLength(2);
    expect(calendarColumns([], internationalBreaksForRange("2026-27", "2026-09-22", "2026-10-01"))).toMatchObject([
      { heading: "International break", from: "2026-09-21", to: "2026-10-06", fixtures: [] },
    ]);
    expect(internationalBreaksForRange("2026-27", "2026-10-06", "2026-10-06")).toHaveLength(1);
    expect(internationalBreaksForRange("2026-27", "2026-10-07", "2026-11-08")).toEqual([]);
    expect(internationalBreaksForRange("2027-28", "2026-09-01", "2027-05-31")).toEqual([]);
    expect(internationalBreaksForRange("2026-27", "", "2026-11-08")).toEqual([]);
    expect(internationalBreaksForRange("2026-27", "2026-11-08", "2026-09-01")).toEqual([]);
  });
  it("keeps each DGW leg, adds cup identity without calling its round a GW", () => {
    const before = JSON.stringify([schedule, cups]);
    const rows = calendarFixtures(schedule, cups, "2026-27");
    expect(rows).toHaveLength(3);
    expect(rows.filter((r) => r.gw === 5)).toHaveLength(2);
    expect(rows.find((r) => r.source === "SDP")).toMatchObject({gw: null, fdr: null, competition: "LC"});
    expect(JSON.stringify([schedule, cups])).toBe(before);
    expect(calendarFixtures(schedule, cups, "2026-27")).toEqual(rows);
  });
  it("starts on today, omits empty days and filters exact clubs", () => {
    const all = calendarFixtures(schedule, cups, "2026-27");
    expect(calendarRange(all, 5, 5, "2026-09-14")).toEqual(["2026-09-14", "2026-09-21"]);
    expect(calendarRange(all, 5, 5, "2026-09-20")).toEqual(["2026-09-20", "2026-09-21"]);
    expect(calendarRange(all, 5, 5, "2026-09-24")).toEqual(["2026-09-24", "2026-09-24"]);
    expect(visibleCalendar(all, [3], "2026-09-14", "2026-09-21").dates).toEqual(["2026-09-16", "2026-09-19", "2026-09-21"]);
    expect(visibleCalendar(all, [36], "2026-09-14", "2026-09-21").rows).toEqual([]);
  });
  it("rolls past completed GWs, preserves an ongoing DGW, and never guesses undated fixtures", () => {
    const fixtures = [...schedule.teams[0].fixtures,
      { gw: 6, kickoff_time: "2026-10-10T14:00:00Z" },
      { gw: 4, kickoff_time: null },
      { gw: 3, kickoff_time: "invalid" }];
    expect(nextFixtureGameweek(fixtures, "2026-09-19")).toBe(5);
    expect(nextFixtureGameweek(fixtures, "2026-09-21")).toBe(5);
    expect(nextFixtureGameweek(fixtures, "2026-09-24")).toBe(6);
    expect(nextFixtureGameweek(fixtures, "2026-10-11")).toBeNull();
    expect(nextFixtureGameweek([], "2026-09-24")).toBeNull();
  });
  it("does not borrow another season or fabricate missing dates/venue", () => {
    expect(calendarFixtures(schedule, {...cups, season: "2025-26"}, "2026-27")).toHaveLength(2);
    const missing = structuredClone(cups);
    missing.competitions[0].matches[0].kickoff_time = null;
    const view = visibleCalendar(calendarFixtures(schedule, missing, "2026-27"), [3], "2026-09-14", "2026-09-21");
    expect(view.undated).toHaveLength(1);
    expect(view.rows).toHaveLength(2);
    expect(view.rows[1].fdr).toBeNull();
  });
  it("uses UK dates across DST and detects duplicate fixtures", () => {
    expect(footballDate("2026-09-16T23:30:00Z")).toBe("2026-09-17");
    expect(footballDate("2026-12-16T23:30:00Z")).toBe("2026-12-16");
    const duplicate = structuredClone(schedule);
    duplicate.teams[0].fixtures.push(duplicate.teams[0].fixtures[0]);
    expect(() => calendarFixtures(duplicate, cups, "2026-27")).toThrow("Duplicate");
  });
  it("groups Weekend / Midweek, keeping DGW legs and cup weekends", () => {
    const all = calendarFixtures(schedule, cups, "2026-27");
    const columns = calendarColumns(all);
    expect(columns.map((c) => [c.heading, c.label])).toEqual([["Midweek", "LC"], ["Weekend", "GW5"]]);
    expect(columns[1].fixtures).toHaveLength(2);
    expect(calendarColumns(all.map((f) => f.gw === null ? {...f, kickoff: "2026-09-19T19:00:00Z"} : f)).some((c) => c.heading === "Cup week")).toBe(true);
    expect(calendarColumns(all.map((f) => f.gw !== null ? {...f, kickoff: null} : f)).find((c) => c.label === "GW5")?.fixtures).toHaveLength(2);
  });
  it("distinguishes a published BGW from absent schedules and undated fixtures", () => {
    const blank = structuredClone(schedule);
    blank.teams.push({...blank.teams[0], team_code: 36, fixtures: []});
    expect(leagueSlot(blank, "2026-27", 3, 5)).toBe("DGW");
    expect(leagueSlot(blank, "2026-27", 36, 5)).toBe("BGW");
    expect(leagueSlot(blank, "2026-27", 999, 5)).toBe("UNAVAILABLE");
    expect(leagueSlot(blank, "2025-26", 36, 5)).toBe("UNAVAILABLE");
    expect(leagueSlot(blank, "2026-27", 36, 99)).toBe("UNAVAILABLE");
    blank.teams[0].fixtures[0].kickoff_time = null;
    expect(leagueSlot(blank, "2026-27", 3, 5)).toBe("DGW");
  });
});
