// Key players per club, for a reader notice only. A player's share is his xG + xA divided by
// the club's xG + xA in the matches he played, so a long absence does not hide his importance.
// Nothing here changes xP, a forecast or an optimizer input. Evidence and limits:
// docs/key-players-game-theory.md.

import type { PlayerObservedActualsRecord, PlayerRecord } from "@/data/types";
import { currentAvailability } from "./availability";

export const KEY_PLAYERS_PER_CLUB = 5;
export const MIN_CLUB_MATCHES = 4;
/** Clubs missing at least this share created less than usual in past seasons. */
export const NOTICE_SHARE = 0.2;

export type KeyPlayerState = "fit" | "doubt" | "out" | "unknown";
export type NoticeLevel = "likely" | "watch" | "unclear" | "none";

export interface KeyPlayer {
  player: PlayerRecord;
  share: number;
  starts: number;
  /** Club matches since his last appearance. */
  missed: number;
  state: KeyPlayerState;
}

export interface ClubKeyPlayers {
  teamCode: number;
  matches: number;
  /** Largest share first. */
  key: KeyPlayer[];
  /** Other regular starters who are out or doubtful. Their effect is not measured. */
  otherStarters: KeyPlayer[];
  outShare: number;
  level: NoticeLevel;
}

function reportedState(player: PlayerRecord): KeyPlayerState {
  const current = currentAvailability(player);
  if (current == null) return "unknown";
  const { status, chance_of_playing_next_round: chance } = current;
  if (chance === 0 || status === "i" || status === "s" || status === "n") return "out";
  if (status === "d" || (chance != null && chance < 100)) return "doubt";
  return status === "a" ? "fit" : "unknown";
}

const total = (players: readonly KeyPlayer[], state: KeyPlayerState) =>
  players.reduce((sum, row) => sum + (row.state === state ? row.share : 0), 0);

const LEVEL_ORDER: Record<NoticeLevel, number> = { likely: 0, watch: 1, unclear: 2, none: 3 };

/** One entry per club with enough measured matches this season, most affected first. */
export function buildClubKeyPlayers(
  players: readonly PlayerRecord[],
  actuals: readonly PlayerObservedActualsRecord[],
  season: string,
): ClubKeyPlayers[] {
  type Match = { kickoff: number; involvement: number; measured: boolean };
  const clubs = new Map<number, Map<number, Match>>();
  const rowsByCode = new Map<number, PlayerObservedActualsRecord["actuals"]>();
  for (const record of actuals) {
    if (record.season !== season) continue;
    rowsByCode.set(record.code, record.actuals);
    for (const row of record.actuals) {
      const matches = clubs.get(row.team_code) ?? new Map<number, Match>();
      const match = matches.get(row.fixture) ?? { kickoff: Date.parse(row.kickoff_time), involvement: 0, measured: true };
      if (row.minutes === 0) { /* On the squad list but created nothing. */ }
      else if (row.minutes == null || row.expected_goals == null || row.expected_assists == null) match.measured = false;
      else match.involvement += row.expected_goals + row.expected_assists;
      matches.set(row.fixture, match);
      clubs.set(row.team_code, matches);
    }
  }

  const squads = new Map<number, KeyPlayer[]>();
  const order = new Map([...clubs].map(([teamCode, matches]) => [teamCode, [...matches]
    .filter(([, match]) => match.measured)
    .sort(([a, left], [b, right]) => left.kickoff - right.kickoff || a - b)
    .map(([fixture]) => fixture)]));
  for (const player of players) {
    const fixtures = order.get(player.team_code);
    if (player.season !== season || fixtures == null || fixtures.length < MIN_CLUB_MATCHES) continue;
    // FPL "u" means he has left the squad, so he is no longer the club's key player.
    if (currentAvailability(player)?.status === "u") continue;
    const played = new Map((rowsByCode.get(player.code) ?? [])
      .filter(row => row.team_code === player.team_code && row.minutes != null && row.minutes > 0)
      .map(row => [row.fixture, row]));
    let own = 0, club = 0, starts = 0, last = -1;
    for (const [index, fixture] of fixtures.entries()) {
      const row = played.get(fixture);
      if (!row) continue;
      own += row.expected_goals! + row.expected_assists!;
      club += clubs.get(player.team_code)!.get(fixture)!.involvement;
      // Unmeasured starts are not zero starts; an hour on the pitch stands in, as in the study.
      starts += row.starts ?? (row.minutes! >= 60 ? 1 : 0);
      last = index;
    }
    if (club <= 0 || starts < Math.min(4, Math.floor(fixtures.length / 2))) continue;
    const squad = squads.get(player.team_code) ?? [];
    squad.push({ player, share: own / club, starts, missed: fixtures.length - 1 - last, state: reportedState(player) });
    squads.set(player.team_code, squad);
  }

  return [...squads].map(([teamCode, squad]) => {
    squad.sort((a, b) => b.share - a.share || a.player.code - b.player.code);
    const matches = order.get(teamCode)!.length;
    const key = squad.slice(0, KEY_PLAYERS_PER_CLUB);
    const outShare = total(key, "out");
    const level: NoticeLevel = outShare >= NOTICE_SHARE ? "likely"
      : outShare + total(key, "doubt") >= NOTICE_SHARE ? "watch"
      : outShare > 0 ? "unclear" : "none";
    return {
      teamCode, matches, key, outShare, level,
      otherStarters: squad.slice(KEY_PLAYERS_PER_CLUB)
        .filter(row => (row.state === "out" || row.state === "doubt") && row.starts * 2 >= matches),
    };
  }).sort((a, b) => LEVEL_ORDER[a.level] - LEVEL_ORDER[b.level] || b.outShare - a.outShare || a.teamCode - b.teamCode);
}

/** Picks the reader's language; `useLanguage().tx` and the briefing's own picker both fit. */
type Say = (en: string, th: string) => string;

export const keyPlayerShare = ({ player, share }: KeyPlayer) => `${player.web_name} ${Math.round(share * 100)}%`;

export function noticeLevelLabel(level: NoticeLevel, say: Say): string {
  switch (level) {
    case "likely": return say("May hurt their attack", "อาจกระทบเกมรุก");
    case "watch": return say("Fitness watch", "ต้องลุ้นความฟิต");
    case "unclear": return say("Effect unclear", "ผลกระทบยังไม่ชัด");
    case "none": return say("No key player out", "ไม่มีคีย์แมนขาด");
  }
}

export function keyPlayerReason({ player }: KeyPlayer, say: Say): string {
  const current = currentAvailability(player);
  switch (current?.status) {
    case "i": return say("injured", "เจ็บ");
    case "s": return say("suspended", "แบน");
    case "n": return say("ineligible", "ลงไม่ได้");
    case "d": return current.chance_of_playing_next_round == null ? say("doubtful", "ลุ้นฟิต")
      : say(`${current.chance_of_playing_next_round}% to play`, `ลุ้นฟิต ${current.chance_of_playing_next_round}%`);
    default: return say("not fully fit", "ไม่ฟิตเต็มที่");
  }
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const THAI_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];

/** FPL's own return date when it is no later than match day, so "out" is not read as certain. */
export function returnByKickoff({ player }: KeyPlayer, kickoff: string | null | undefined, say: Say): string | null {
  const found = /(?:Suspended until|Expected back) (\d{1,2}) ([A-Z][a-z]{2})$/.exec(currentAvailability(player)?.news ?? "");
  const month = found ? MONTHS.indexOf(found[2]) : -1;
  const match = Date.parse(kickoff ?? "");
  if (!found || month < 0 || !Number.isFinite(match)) return null;
  // FPL prints no year: take the one closest to the match.
  const year = new Date(match).getUTCFullYear();
  const back = [year - 1, year, year + 1].map(value => Date.UTC(value, month, Number(found[1])))
    .reduce((best, value) => Math.abs(value - match) < Math.abs(best - match) ? value : best);
  return back <= match ? say(`FPL: back ${found[1]} ${found[2]}`, `FPL คาดกลับ ${found[1]} ${THAI_MONTHS[month]}`) : null;
}

/** "injured, missed 10, FPL: back 2 Jan" */
export function keyPlayerDetail(row: KeyPlayer, kickoff: string | null | undefined, say: Say): string {
  return [keyPlayerReason(row, say), row.missed > 0 && say(`missed ${row.missed}`, `พลาดมาแล้ว ${row.missed} นัด`), returnByKickoff(row, kickoff, say)]
    .filter(Boolean).join(say(", ", " · "));
}
