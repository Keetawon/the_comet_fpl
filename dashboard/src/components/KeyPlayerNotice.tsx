import { useEffect, useMemo, useState } from "react";
import { TriangleAlert } from "lucide-react";
import { loadPlayerActuals, loadPlayerProvisionalActuals } from "@/data/load";
import type { FixtureScheduleOverlay, PlayerObservedActualsRecord, PlayerRecord } from "@/data/types";
import { currentAvailability } from "@/lib/availability";
import { formatDisplayDateTime, useLanguage } from "@/lib/i18n";
import {
  buildClubKeyPlayers, keyPlayerDetail, keyPlayerReason, keyPlayerShare, MIN_CLUB_MATCHES, noticeLevelLabel,
  type ClubKeyPlayers, type KeyPlayer, type NoticeLevel,
} from "@/lib/keyPlayers";
import { mergePlayerActualRecords } from "@/lib/playerActuals";
import { TeamBadge } from "./Avatars";

type History = { status: "loading" | "unavailable" } | { status: "ready"; actuals: PlayerObservedActualsRecord[] };
interface Props { players: PlayerRecord[]; schedule: FixtureScheduleOverlay; season: string; gw: number | null }

const LEVEL_TONE: Record<NoticeLevel, string> = {
  likely: "bg-red-900 text-white dark:bg-red-950 dark:text-red-50",
  watch: "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200",
  unclear: "bg-muted text-muted-foreground",
  none: "bg-muted text-muted-foreground",
};

/** Which clubs go into the next gameweek without their key players. Reader context only. */
export function KeyPlayerNotice({ players, schedule, season, gw }: Props) {
  const { lang, tx } = useLanguage();
  const [history, setHistory] = useState<History>({ status: "loading" });
  useEffect(() => {
    let active = true;
    Promise.all([loadPlayerActuals(), loadPlayerProvisionalActuals()])
      .then(([finalized, provisional]) => mergePlayerActualRecords(
        finalized.players.filter(row => row.season === season),
        provisional.players.filter(row => row.season === season),
      ))
      .then(actuals => { if (active) setHistory({ status: "ready", actuals }); })
      .catch(() => { if (active) setHistory({ status: "unavailable" }); });
    return () => { active = false; };
  }, [season]);

  const clubs = useMemo(() => history.status === "ready"
    ? buildClubKeyPlayers(players, history.actuals, season) : [], [history, players, season]);
  // FPL flags describe FPL's own next gameweek, which can be later than a week still being played.
  const report = useMemo(() => {
    const reports = players.flatMap(player => currentAvailability(player) ?? []);
    const capturedAt = reports.reduce<string | null>((latest, row) =>
      latest === null || Date.parse(row.captured_at) > Date.parse(latest) ? row.captured_at : latest, null);
    return { capturedAt, gw: reports.find(row => row.captured_at === capturedAt)?.next_gw ?? gw };
  }, [players, gw]);
  const affected = clubs.filter(row => row.level === "likely");
  const others = clubs.filter(row => row.level !== "likely");
  const watched = others.filter(row => row.level === "watch").length;
  const teams = new Map(schedule.teams.filter(team => team.season === season).map(team => [team.team_code, team]));

  const flagged = (rows: readonly KeyPlayer[], kickoff: string | null | undefined) => rows.map((row, index) => (
    <span key={row.player.code} title={currentAvailability(row.player)?.news ?? undefined}>
      {index > 0 && ", "}<span className="font-medium">{keyPlayerShare(row)}</span>
      <span className="text-muted-foreground"> ({keyPlayerDetail(row, kickoff, tx)})</span>
    </span>
  ));
  const club = (row: ClubKeyPlayers) => {
    const team = teams.get(row.teamCode);
    const shortName = team?.short_name ?? row.key[0].player.team_short_name;
    const opponents = team?.fixtures.filter(fixture => fixture.gw === report.gw) ?? [];
    const out = row.key.filter(({ state }) => state === "out");
    const doubt = row.key.filter(({ state }) => state === "doubt");
    const rest = row.key.filter(({ state }) => state === "fit" || state === "unknown");
    return <li key={row.teamCode} className="min-w-0 space-y-1 rounded-xl border p-3 text-xs leading-relaxed">
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <span className="flex min-w-0 items-center gap-1.5">
          <TeamBadge teamCode={row.teamCode} shortName={shortName} />
          <span className="text-sm font-medium">{team?.team_name ?? shortName}</span>
          <span className="text-muted-foreground">{opponents.map(fixture =>
            `${fixture.opponent_short_name} (${fixture.was_home == null ? "?" : fixture.was_home ? "H" : "A"})`).join(", ")}</span>
        </span>
        <span className={`rounded-md px-1.5 py-0.5 text-[11px] font-medium ${LEVEL_TONE[row.level]}`}>{
          row.level === "none" && row.key.some(({ state }) => state === "unknown") ? tx("Status unknown", "ไม่ทราบสถานะ") : noticeLevelLabel(row.level, tx)}</span>
      </div>
      {out.length > 0 && <p>{tx("Out: ", "ขาด: ")}{flagged(out, opponents[0]?.kickoff_time)}</p>}
      {doubt.length > 0 && <p>{tx("Doubtful: ", "ต้องลุ้น: ")}{flagged(doubt, opponents[0]?.kickoff_time)}</p>}
      {rest.length > 0 && <p className="text-muted-foreground">{tx("Other key players: ", "คีย์แมนคนอื่น: ")}{rest.map(keyPlayerShare).join(", ")}</p>}
      {row.otherStarters.length > 0 && <p className="text-muted-foreground">{tx("Other starters flagged: ", "ตัวจริงคนอื่นที่ติดธง: ")}
        {row.otherStarters.map(other => `${other.player.web_name} (${keyPlayerReason(other, tx)})`).join(", ")}</p>}
    </li>;
  };

  return <section className="comet-glass min-w-0 rounded-2xl border p-4 sm:p-5" aria-labelledby="key-player-notice">
    <h2 id="key-player-notice" className="flex items-center gap-2 text-base font-semibold tracking-tight">
      <TriangleAlert className="size-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
      {tx("Key players missing", "คีย์แมนที่ขาด")}{report.gw !== null && ` · GW${report.gw}`}
    </h2>
    {history.status !== "ready" ? <p role="status" className="mt-2 text-sm text-muted-foreground">
      {history.status === "loading" ? tx("Checking each club's key players…", "กำลังเช็กคีย์แมนของแต่ละทีม…")
        : tx("Match history is unavailable, so key players cannot be checked.", "โหลดสถิติรายนัดไม่ได้ จึงยังเช็กคีย์แมนไม่ได้")}
    </p> : clubs.length === 0 ? <p className="mt-2 text-sm text-muted-foreground">
      {tx(`Key players appear once a club has played ${MIN_CLUB_MATCHES} matches this season.`, `จะเริ่มแสดงเมื่อทีมแข่งครบ ${MIN_CLUB_MATCHES} นัดในฤดูกาลนี้`)}
    </p> : <>
      <p className="mt-1 mb-3 text-xs text-muted-foreground">
        {tx("% = share of the club's xG + xA in the matches he played this season.", "% = ส่วนแบ่ง xG + xA ของทีมในนัดที่เขาลงเล่นฤดูกาลนี้")}
        {" "}{report.capturedAt === null ? tx("No current FPL report.", "ยังไม่มีสถานะล่าสุดจาก FPL")
          : <>{tx("FPL status", "สถานะ FPL")} {formatDisplayDateTime(report.capturedAt, lang)}</>}
      </p>
      {affected.length > 0 ? <ul className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">{affected.map(club)}</ul>
        : report.capturedAt !== null && <p className="text-sm text-muted-foreground">{tx("No club is missing key players worth 20% or more.", "ยังไม่มีทีมที่ขาดคีย์แมนรวมกันถึง 20%")}</p>}
      {others.length > 0 && <details className="mt-3 text-xs">
        <summary className="cursor-pointer py-1 font-medium focus-visible:outline-2">
          {tx(`Key players at other clubs (${others.length})`, `ดูคีย์แมนอีก ${others.length} ทีม`)}
          {watched > 0 && tx(` · ${watched} on fitness watch`, ` · ต้องลุ้นความฟิต ${watched} ทีม`)}
        </summary>
        <ul className="mt-2 grid gap-2 md:grid-cols-2 xl:grid-cols-3">{others.map(club)}</ul>
      </details>}
      <details className="mt-1 text-xs text-muted-foreground">
        <summary className="cursor-pointer py-1 font-medium focus-visible:outline-2">{tx("How to read this", "วิธีอ่าน")}</summary>
        <div className="space-y-1 py-1 leading-relaxed">
          <p>{tx("Since 2022-23, clubs missing key players worth 20% or more created about 8% less xG than expected (likely range 3–12%). Below 20% there was no clear effect. This is an average, not a prediction for one match.",
            "ตั้งแต่ฤดูกาล 2022-23 ทีมที่ขาดคีย์แมนรวมกันตั้งแต่ 20% ขึ้นไป สร้าง xG ต่ำกว่าที่คาดราว 8% (ช่วงที่เป็นไปได้ 3–12%) ถ้าต่ำกว่า 20% ยังไม่เห็นผลชัด ตัวเลขนี้เป็นค่าเฉลี่ย ไม่ใช่คำทำนายของนัดใดนัดหนึ่ง")}</p>
          <p>{tx("The share measures chance creation, so defenders and holding midfielders rank low. Losing them can still matter, but we could not measure it.",
            "ส่วนแบ่งนี้วัดการสร้างโอกาสยิง กองหลังและกลางรับจึงได้ตัวเลขน้อย การขาดพวกเขาอาจกระทบเช่นกัน แต่ยังวัดผลไม่ได้")}</p>
          <p>{tx("This notice does not change xP or any forecast.", "Notice นี้ไม่ได้ปรับค่า xP หรือตัวเลขคาดการณ์ใด ๆ")}</p>
        </div>
      </details>
    </>}
  </section>;
}
