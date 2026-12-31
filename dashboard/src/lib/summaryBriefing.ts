import { compareNewsReports, safeNewsSourceUrl } from "@/data/newsFeed";
import type { PublicNewsFeed } from "@/data/newsFeed";
import type { PlayerRest, RestSummary } from "@/data/restSummary";
import type { FixtureScheduleOverlay, PlayerObservedActualsRecord, PlayerRecord, TeamRecord } from "@/data/types";
import { currentAvailability } from "./availability";
import { buildMatchPreviews, previewNews, previewRest, type MatchPreview } from "./matchPreview";
import {
  buildClubKeyPlayers, keyPlayerDetail, keyPlayerShare, noticeLevelLabel, returnByKickoff,
  type ClubKeyPlayers, type KeyPlayer, type KeyPlayerState,
} from "./keyPlayers";
import { averageObservedPointsPerAppearance } from "./playerActuals";
import { formatDisplayDateTime, type AppLanguage } from "./i18n";

export type BriefingLanguage = AppLanguage;
export interface SummaryBriefingInput {
  teams: readonly TeamRecord[];
  players: readonly PlayerRecord[];
  schedule: FixtureScheduleOverlay;
  run: { run_id: string; season: string };
  gw: number;
  news: PublicNewsFeed | null;
  rest: RestSummary | null;
  actuals: readonly PlayerObservedActualsRecord[] | null;
  now: number;
  language: BriefingLanguage;
}
export interface SummaryBriefing { text: string; fixtures: number; forecasts: number; warnings: string[] }

const EMPTY_STATUS_LINE = /^(?:(?:❌|⚠️|✅)\s*(?:Not specified\.?|ไม่ระบุ)|⚠️\s*(?:None reported\.?|ไม่มีรายชื่อรอเช็กฟิตเพิ่มเติม))$/u;

/** Trim pure filler placeholder lines while keeping every reviewed status line verbatim. */
export function compactReviewedNews(text: string): string {
  const kept = text
    .split("\n")
    .map(line => line.trimEnd())
    .filter(line => line.trim() !== "" && !EMPTY_STATUS_LINE.test(line.trim()));
  return kept.length ? kept.join("\n") : text;
}

const DIVIDER = "━━━━━━━━━━━━━━━━━━";
const RULED_OUT_STATUSES = new Set(["i", "s", "u", "n"]);
const isRuledOutByOfficialFpl = (player: PlayerRecord): boolean => {
  const current = currentAvailability(player);
  const status = current ? current.status : player.availability_status;
  const chance = current ? current.chance_of_playing_next_round : player.chance_of_playing;
  return (status !== null && RULED_OUT_STATUSES.has(status)) || chance === 0;
};
const decimal = (value: number | null) => value !== null && Number.isFinite(value) && value >= 0 ? value.toFixed(2) : "—";
const percent = (value: number | null) => value !== null && Number.isFinite(value) && value >= 0 && value <= 1 ? `${(value * 100).toFixed(1)}%` : "—";
const sameKickoff = (a: string | null, b: string | null) => a === b || a !== null && b !== null && Date.parse(a) === Date.parse(b);
const SCOUT_POST = /^https:\/\/(?:www\.)?(?:x\.com|twitter\.com)\/FFScout\/status\/\d+$/i;
const NEWS_WINDOW = 7 * 86400_000;

/** Join current schedule, one saved forecast and separately dated public context. No model arithmetic. */
export function buildSummaryBriefing(input: SummaryBriefingInput): SummaryBriefing {
  const { run, gw, schedule, players, rest, now, language } = input;
  const say = (en: string, th: string) => language === "th" ? th : en;
  const warnings: string[] = [];
  const unavailable = (reason: string): SummaryBriefing => ({ text: "", fixtures: 0, forecasts: 0, warnings: [reason] });
  if (!Number.isInteger(gw) || gw < 1 || gw > 38 || !Number.isFinite(now)) return unavailable(say("Next gameweek unavailable.", "ยังไม่มีข้อมูลเกมวีคถัดไป"));
  const teams = input.teams.filter(team => team.run_id === run.run_id && team.season === run.season);
  const roster = players.filter(player => player.run_id === run.run_id && player.season === run.season);
  const cutoffs = new Set([...teams, ...roster].map(row => Date.parse(row.as_of)));
  if (cutoffs.size !== 1 || !Number.isFinite([...cutoffs][0]) || [...cutoffs][0] > now ||
      [...teams, ...roster].some(row => !/(?:Z|[+-]\d{2}:\d{2})$/.test(row.as_of))) return unavailable(say("A single forecast cutoff could not be verified.", "ยังยืนยันเวลาตัดข้อมูลคาดการณ์ชุดเดียวกันไม่ได้"));
  const asOf = new Date([...cutoffs][0]).toISOString();
  const published = buildMatchPreviews(teams).matches.filter(match => match.gw === gw);
  // Null scalars are explicit placeholders for current fixtures without a usable saved forecast.
  const scheduled = buildMatchPreviews(schedule.teams.filter(team => team.season === run.season).map(team => ({
    ...team, run_id: run.run_id, as_of: asOf, form: null,
    fixtures: team.fixtures.filter(fixture => fixture.gw === gw).map(fixture => ({
      ...fixture, lambda_for: null, lambda_against: null, probability_clean_sheet: null,
      attack_ease_index: null, defence_ease_index: null, overall_ease_index: null,
      ease_index_formula_version: "unavailable", official_fdr: fixture.official_fdr ?? null, stage_a_league_average_team: false,
    })),
  })));
  if (scheduled.rejected.length) return unavailable(say("The current fixture schedule has conflicting or missing sides. A complete briefing is unavailable.", "ตารางแข่งขันมีคู่แข่งที่ข้อมูลขัดแย้งหรือไม่ครบ จึงยังสร้างสรุปครบทุกคู่ไม่ได้"));
  if (!scheduled.matches.length) return unavailable(say(`No scheduled fixtures for GW${gw}.`, `ไม่มีคู่แข่งขันใน GW${gw}`));
  let forecasts = 0;
  const matches = scheduled.matches.map(current => {
    const forecast = published.find(match => match.fixture === current.fixture && match.gw === current.gw &&
      match.home.team.team_code === current.home.team.team_code && match.away.team.team_code === current.away.team.team_code &&
      sameKickoff(match.kickoff_time, current.kickoff_time));
    if (forecast) { forecasts += 1; return forecast; }
    return current;
  });
  const clubFixtures = new Map<number, number[]>();
  for (const match of matches) for (const side of [match.home, match.away]) {
    const ids = clubFixtures.get(side.team.team_code) ?? [];
    ids.push(match.fixture); clubFixtures.set(side.team.team_code, ids);
  }
  let news = input.news;
  if (news?.demo) { news = null; warnings.push(say("Demo news excluded.", "ไม่ใช้ข่าวสมมติ")); }
  if (news?.roundup && (news.roundup.season !== run.season || news.roundup.gw !== gw)) {
    news = null;
    warnings.push(say("The news edition belongs to another gameweek; awaiting this GW's update.", "ชุดข่าวเป็นของเกมวีคอื่น รออัปเดตสำหรับ GW นี้"));
  }
  if (news && (!Number.isFinite(Date.parse(news.generated_at)) || Date.parse(news.generated_at) > now)) news = null;
  const freshRest = rest && rest.season === run.season && Number.isFinite(Date.parse(rest.as_of)) && Date.parse(rest.as_of) <= now ? rest : null;
  if (forecasts < matches.length) warnings.push(say(`${matches.length - forecasts} fixture(s) have no matching saved forecast; shown as —.`, `${matches.length - forecasts} คู่ไม่มีคาดการณ์ที่ตรงกับตารางปัจจุบัน แสดงเป็น —`));

  // One current-season cohort for the whole GW, including every DGW leg. Never
  // substitute forecast xP, archived form or rest-report availability for observed points.
  const historyBefore = Math.min(now, ...matches.flatMap(match => match.kickoff_time === null ? [] : [Date.parse(match.kickoff_time)]));
  const earlier = (input.actuals ?? []).filter(record => record.season === run.season).map(record => ({
    ...record, actuals: record.actuals.filter(row => row.gw < gw && Date.parse(row.kickoff_time) < historyBefore),
  }));
  const averages = new Map(earlier.map(record => [record.code, averageObservedPointsPerAppearance(record.actuals)]));
  const includesProvisional = [...averages.values()].some(value => value.includesProvisional);

  // Attacking key players joined to FPL flags for this exact gameweek. Never an input to a forecast.
  const flags = roster.flatMap(player => currentAvailability(player) ?? []);
  const flagsAt = Math.max(...flags.map(flag => Date.parse(flag.captured_at)));
  const flagsGw = flags.find(flag => Date.parse(flag.captured_at) === flagsAt)?.next_gw ?? null;
  const keyClubs = flagsGw === gw && flagsAt <= now
    ? buildClubKeyPlayers(roster, earlier, run.season).filter(club => clubFixtures.has(club.teamCode)) : [];
  const historyUntil = new Date(Math.max(0, ...earlier.flatMap(record => record.actuals.map(row => Date.parse(row.kickoff_time))))).toISOString();
  const inState = (club: ClubKeyPlayers, state: KeyPlayerState) => club.key.filter(row => row.state === state);
  const keyLines = (teamCode: number, kickoff: string | null): string[] => {
    const club = keyClubs.find(row => row.teamCode === teamCode);
    if (!club) return [];
    const out = inState(club, "out"), doubt = inState(club, "doubt");
    if (!out.length && !doubt.length) return [];
    const detail = (rows: KeyPlayer[]) => rows.map(row => `${keyPlayerShare(row)} (${keyPlayerDetail(row, kickoff, say)})`).join(", ");
    const others = club.key.filter(row => !out.includes(row) && !doubt.includes(row));
    return [
      `🔑 ${[out.length && say("Out: ", "ขาด: ") + detail(out), doubt.length && say("Doubtful: ", "ต้องลุ้น: ") + detail(doubt)].filter(Boolean).join(" | ")}${
        club.level === "none" ? "" : ` → ${club.level === "watch" ? say("may hurt their attack if they miss out", "ถ้าไม่ได้ลง อาจกระทบเกมรุก") : noticeLevelLabel(club.level, say)}`}`,
      ...(others.length ? [`↳ ${say("Other key players: ", "คีย์แมนคนอื่น: ")}${others.map(keyPlayerShare).join(", ")}`] : []),
    ];
  };
  const keyHeadline = (): string[] => {
    const title = say(`🔑 KEY PLAYERS MISSING · GW${gw}`, `🔑 คีย์แมนที่ขาด · GW${gw}`);
    if (!keyClubs.length) return [`${title}: ${flagsGw !== null && flagsGw !== gw
      ? say(`not checked; the latest FPL status is for GW${flagsGw}`, `ยังไม่ได้เช็ก สถานะ FPL ล่าสุดเป็นของ GW${flagsGw}`)
      : say("not checked; current FPL status or match history is unavailable", "ยังเช็กไม่ได้ เพราะไม่มีสถานะ FPL ล่าสุดหรือสถิติรายนัดไม่พอ")}`];
    const summary = (club: ClubKeyPlayers) => {
      const fixture = matches.flatMap(match => [match.home, match.away].map(side => ({ side, match }))).find(({ side }) => side.team.team_code === club.teamCode)!;
      const list = (state: KeyPlayerState) => inState(club, state).map(row => {
        const back = returnByKickoff(row, fixture.match.kickoff_time, say);
        return keyPlayerShare(row) + (back ? ` (${back})` : "");
      }).join(" + ");
      const out = list("out"), doubt = list("doubt");
      return `• ${fixture.side.team.team_name}: ${[out, doubt && `${say("doubtful", "ลุ้น")} ${doubt}`].filter(Boolean).join(" · ")}`;
    };
    const group = (level: "likely" | "watch", icon: string) => {
      const clubs = keyClubs.filter(club => club.level === level);
      return clubs.length ? [`${icon} ${noticeLevelLabel(level, say)}`, ...clubs.map(summary)] : [];
    };
    const body = [...group("likely", "🚨"), ...group("watch", "⚠️")];
    return [title, ...(body.length ? body : [say("No club has key players worth 20% or more flagged by FPL.", "ยังไม่มีทีมที่คีย์แมนติดธง FPL รวมกันถึง 20%")])];
  };

  const windowDays = freshRest ? Math.round(freshRest.window_hours / 24) : null;
  const restLabel = (row: PlayerRest | null): string => {
    if (!row) return say("rest unavailable for this fixture", "ยังไม่มีวันพักของคู่นี้");
    const noWitnessedWindowApp = row.rest_days === null && row.rest_hours === null &&
      row.last_appearance === null && row.unknown_reasons.includes("no_witnessed_appearance_in_window");
    const gap = row.rest_days === null || row.rest_hours === null
      ? noWitnessedWindowApp && windowDays !== null
        ? say(`no witnessed app in last ${windowDays}d`, `ไม่พบนัดลงเล่นใน ${windowDays} วันล่าสุด`)
        : say("rest unknown", "ไม่ทราบวันพัก")
      : say(`${row.rest_days}d (${row.rest_hours.toFixed(1)}h) gap`, `พัก ${row.rest_days} วัน (${row.rest_hours.toFixed(1)} ชม.)`);
    return `${gap}${row.last_appearance?.observed_team_code != null && row.last_appearance.observed_team_code !== row.team_code
      ? say("; last appearance for a previous club", "; นัดล่าสุดเล่นให้สโมสรเดิม") : ""}`;
  };
  const newsLines = (match: MatchPreview, teamCode: number): string[] => {
    const [story] = previewNews(news, match, roster, now).stories.filter(story => story.team_code === teamCode &&
      ((story.source_kind === "x" && SCOUT_POST.test(story.source_url)) ||
        (story.source_kind === "web" && story.rendering === "ai_summary" && safeNewsSourceUrl(story.source_url))) &&
      ["injury", "suspension", "squad", "press_conference"].includes(story.category) && story.published_at !== null &&
      Date.parse(story.published_at) >= now - NEWS_WINDOW && Date.parse(story.published_at) <= now &&
      (match.kickoff_time === null || Date.parse(story.published_at) < Date.parse(match.kickoff_time))).sort(compareNewsReports);
    if (!story) return [say("• No verified update from selected public reports in the last 7 days (fitness unconfirmed).", "• ยังไม่มีอัปเดตจากรายงานสาธารณะที่เลือกใน 7 วันล่าสุด (ยังไม่ยืนยันความฟิต)")];
    const body = language === "th" && story.summary.th
      ? compactReviewedNews(story.summary.th)
      : `${language === "th" ? "[รอคำแปลไทย] " : ""}${compactReviewedNews(story.summary.en)}`;
    return [
      body,
      `(${story.source_kind === "web" ? story.source_name : "@FFScout"} · ${formatDisplayDateTime(story.published_at, language)})`,
    ];
  };
  const lines = [
    say(
      `☄️ GW${gw} BRIEFING | THE COMET FPL (${matches.length} fixtures · ${run.season})`,
      `☄️ สรุปก่อนเกม GW${gw} | THE COMET FPL (${matches.length} คู่ · ${run.season})`,
    ),
    say(
      `Forecast: ${formatDisplayDateTime(asOf, "en")} · News: ${formatDisplayDateTime(news?.generated_at, "en")} · Rest: ${formatDisplayDateTime(freshRest?.as_of, "en")}`,
      `คาดการณ์: ${formatDisplayDateTime(asOf, "th")} · ข่าว: ${formatDisplayDateTime(news?.generated_at, "th")} · พัก: ${formatDisplayDateTime(freshRest?.as_of, "th")}`,
    ),
  ];
  if (run.run_id.startsWith("DEMO-")) lines.unshift(say("DEMO — synthetic forecasts, not current predictions.", "DEMO — ข้อมูลคาดการณ์สมมติ ไม่ใช่ผลปัจจุบัน"));
  lines.push(DIVIDER, ...keyHeadline());
  for (const [index, match] of matches.entries()) {
    const hShort = match.home.team.short_name, aShort = match.away.team.short_name;
    lines.push(
      DIVIDER,
      `${index + 1}) ${match.home.team.team_name} vs ${match.away.team.team_name}`,
      `📊 xG: ${hShort} ${decimal(match.home.forecast.lambda_for)} – ${decimal(match.away.forecast.lambda_for)} ${aShort} · 🛡️ %CS: ${hShort} ${percent(match.home.forecast.probability_clean_sheet)} – ${percent(match.away.forecast.probability_clean_sheet)} ${aShort}`,
      `🕒 ${formatDisplayDateTime(match.kickoff_time, language, { includeWeekday: true })}`,
    );
    const doubleLegs = [match.home, match.away].flatMap(side => {
      const fixtures = clubFixtures.get(side.team.team_code)!;
      return fixtures.length > 1 ? [`${side.team.short_name} ${fixtures.indexOf(match.fixture) + 1}/${fixtures.length}`] : [];
    });
    if (doubleLegs.length) lines.push(`DGW · ${doubleLegs.join(" · ")}`);
    if (match.kickoff_time !== null && Date.parse(match.kickoff_time) <= now) lines.push(say("Kickoff has passed; this remains the saved pre-match forecast.", "ผ่านเวลาเตะแล้ว ตัวเลขนี้ยังเป็นคาดการณ์ก่อนเกมที่บันทึกไว้"));
    const report = previewRest(freshRest, match, roster, now);
    for (const [sideIndex, side] of [match.home, match.away].entries()) {
      const sideBadge = sideIndex ? "✈️" : "🏠";
      const sideLabel = sideIndex ? say("Away", "ทีมเยือน") : say("Home", "เจ้าบ้าน");
      lines.push("", `${sideBadge} ${side.team.short_name} (${sideLabel})`, ...keyLines(side.team.team_code, match.kickoff_time), ...newsLines(match, side.team.team_code));
      const rows = report.rows.filter(row => row.player.team_code === side.team.team_code &&
        !isRuledOutByOfficialFpl(row.player) && averages.get(row.player.code)?.pointsPerAppearance != null)
        .sort((a, b) => averages.get(b.player.code)!.pointsPerAppearance! - averages.get(a.player.code)!.pointsPerAppearance! || a.player.code - b.player.code)
        .slice(0, 5);
      const groups = new Map<string, string[]>();
      for (const row of rows) {
        const label = restLabel(row.rest), names = groups.get(label) ?? [];
        const minutes = row.rest?.midweek_nominal_minutes;
        const marker = row.rest && row.rest.midweek_appearances > 0 && typeof minutes === "number" && Number.isFinite(minutes) && minutes > 0
          ? minutes > 45 ? "🟠 " : "🟡 " : "";
        names.push(`${marker}${row.player.web_name} (${minutes == null ? "—" : minutes.toFixed(0)})`); groups.set(label, names);
      }
      if (!rows.length) lines.push(say("⏱️ Key-player ranking unavailable: no usable current-season points per appearance.", "⏱️ ยังจัดอันดับนักเตะหลักไม่ได้: ไม่มีแต้มเฉลี่ยต่อนัดในฤดูกาลนี้"));
      for (const [label, names] of groups) lines.push(`⏱️ ${label}: ${names.join(", ")}`);
      if (clubFixtures.get(side.team.team_code)!.indexOf(match.fixture) > 0 && rows.some(row => row.rest === null)) lines.push(
        say("Later DGW leg: rest will be updated after the earlier appearance is known; no assumed minutes or recovery.", "นัดหลังใน DGW: รอข้อมูลการลงเล่นนัดก่อนเพื่ออัปเดตวันพัก ไม่สมมตินาทีหรือการฟื้นตัว"));
    }
  }
  const midweekDays = freshRest === null ? "—" : freshRest.midweek_definition === "Tuesday_through_Thursday_UTC" ? say("Tue–Thu", "อ.–พฤ.") : say("Mon–Thu", "จ.–พฤ.");
  lines.push(
    DIVIDER,
    say(
      `📌 Notes: xG = model expected goals; %CS = team clean-sheet probability. ⏱️ = up to 5 per team by ${run.season} points per appearance before GW${gw}${includesProvisional ? " (includes provisional points)" : ""}, excluding FPL injured/suspended/unavailable. Midweek (${midweekDays} UTC, ${freshRest?.window_hours ?? "—"}h): 🟠 >45 · 🟡 1–45 · 0 = 0 min · (—) = midweek minutes unknown or did not play. Rest counts witnessed club kickoffs only; national-team minutes are not captured. News comes from selected public reports, not confirmed lineups.`,
      `📌 หมายเหตุ: xG = ค่าเฉลี่ยประตูคาดการณ์จากโมเดล · %CS = โอกาสเก็บคลีนชีตของทีม · ⏱️ นักเตะหลักคัดสูงสุดทีมละ 5 คนตามแต้มเฉลี่ยต่อนัดฤดูกาล ${run.season} ก่อน GW${gw}${includesProvisional ? " (รวมแต้มชั่วคราว)" : ""} (ไม่รวมตัวเจ็บ/แบน/ย้ายทีมตามสถานะ FPL) · กลางสัปดาห์คือ ${midweekDays} UTC (${freshRest?.window_hours ?? "—"} ชม.): 🟠 >45 · 🟡 1–45 · 0 = 0 นาที · (—) = ไม่ทราบนาทีกลางสัปดาห์ หรือไม่ได้ลงเล่น · วันพักนับเฉพาะนัดสโมสรที่มีหลักฐาน ไม่รวมทีมชาติ · ข่าวมาจากรายงานสาธารณะที่เลือก ไม่ใช่การยืนยันตัวจริง`,
    ),
    ...(keyClubs.length ? [say(
      `🔑 Key players: up to 5 per club by share of the club's xG + xA in the matches they played this season. Clubs missing 20% or more have created less than usual on average; this is not a prediction for one match and does not change the model's numbers. FPL status: ${formatDisplayDateTime(new Date(flagsAt).toISOString(), "en")}. Match history up to the ${formatDisplayDateTime(historyUntil, "en")} kickoff.`,
      `🔑 คีย์แมน = สูงสุดทีมละ 5 คนตามส่วนแบ่ง xG + xA ของทีมในนัดที่เขาลงเล่นฤดูกาลนี้ · ทีมที่ขาดรวมกันตั้งแต่ 20% มักสร้างโอกาสได้น้อยลงโดยเฉลี่ย ไม่ใช่คำทำนายของนัดนี้ และไม่ได้ปรับตัวเลขโมเดล · สถานะ FPL: ${formatDisplayDateTime(new Date(flagsAt).toISOString(), "th")} · สถิติรายนัดถึงคู่ที่เตะ ${formatDisplayDateTime(historyUntil, "th")}`,
    )] : []),
    ...warnings,
    "🌐 https://www.thecometfpl.com/#summary",
  );
  return { text: lines.join("\n"), fixtures: matches.length, forecasts, warnings };
}
