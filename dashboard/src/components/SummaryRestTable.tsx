import { useEffect, useState } from "react";
import { Clock3 } from "lucide-react";
import { loadRestSummary, type PlayerRest, type RestSummary } from "@/data/restSummary";
import { matchingRest, type RankedNextPlayer } from "@/lib/summaryRest";
import { PlayerPhoto } from "@/components/Avatars";
import { AvailabilityBadge } from "@/components/AvailabilityBadge";
import { hasCurrentAvailabilityConcern } from "@/lib/availability";
import { useLanguage } from "@/lib/i18n";

type RestState = { status: "loading" } | { status: "unavailable" } | { status: "ready"; data: RestSummary };
const utcTime = (value: string) => new Date(value).toISOString().slice(0, 16).replace("T", " ");
const matchDate = (value: string) => new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "Europe/London" }).format(new Date(value));

export function SummaryRestTable({ players, gw }: { players: RankedNextPlayer[]; gw: number | null }) {
  const { tx } = useLanguage();
  const [state, setState] = useState<RestState>({ status: "loading" });
  useEffect(() => {
    let cancelled = false;
    loadRestSummary().then((data) => { if (!cancelled) setState({ status: "ready", data }); })
      .catch(() => { if (!cancelled) setState({ status: "unavailable" }); });
    return () => { cancelled = true; };
  }, []);
  const report = state.status === "ready" ? state.data : null;
  const statusLabel = (rest: PlayerRest | null) =>
    rest?.verdict === "midweek_played"
      ? tx("Played midweek", "ลงเตะกลางสัปดาห์")
      : rest?.verdict === "full_rest"
        ? tx("No midweek appearance", "ไม่ได้ลงกลางสัปดาห์")
        : tx("Unknown", "ยังไม่ยืนยัน");

  return <section className="min-w-0 overflow-hidden rounded-2xl border bg-card" aria-labelledby="summary-next-players">
    <div className="flex flex-wrap items-start justify-between gap-3 border-b p-4 sm:p-5">
      <div>
        <h2 id="summary-next-players" className="flex items-center gap-2 text-base font-semibold"><Clock3 className="size-4 text-muted-foreground" aria-hidden="true" />{tx("Top 15 players", "15 แข้งแต้มคาดการณ์สูงสุด")}{gw === null ? tx(" · next GW", " · GW ถัดไป") : ` · GW${gw}`}</h2>
        <p className="mt-1 max-w-xl text-xs leading-relaxed text-muted-foreground">{tx("Expected points for one gameweek, with availability flags and recent club football alongside. Check both before making your pick.", "ส่อง 15 ตัวเต็ง xP สูงสุดของวีคนี้ เทียบคู่กับธงอาการเจ็บและภาระเกมกลางสัปดาห์ จะได้ไม่เผลอกดกัปตันตัวเพิ่งกรอบมาครับ")}</p>
      </div>
      <a href="#players" className="inline-flex min-h-11 items-center text-xs font-medium underline underline-offset-4 focus-visible:outline-2">{tx("View all players", "ดูนักเตะทั้งหมด")}</a>
    </div>
    <div className="space-y-1 bg-muted/30 px-4 py-3 text-xs text-muted-foreground">
      {report ? <p>{tx("Club football updated", "อัปเดตข้อมูลแมตช์สโมสรล่าสุด")} <span className="font-medium text-foreground">{utcTime(report.as_of)} UTC</span></p>
        : <p role="status">{state.status === "loading" ? tx("Loading club football updates…", "กำลังเช็กประวัติลงสนามกลางสัปดาห์…") : tx("Rest evidence unavailable. Expected points are still shown; unknown does not mean rested.", "ยังไม่มีข้อมูลแมตช์กลางสัปดาห์ ตัวเลข xP ยังดูได้ปกติ (คำว่า 'ยังไม่ยืนยัน' ไม่ได้แปลว่านักเตะได้พักนะครับ)")}</p>}
      <details className="pt-1">
        <summary className="cursor-pointer py-1 font-medium focus-visible:outline-2">{tx("About points & rest", "วิธีอ่านค่า xP & วันพัก")}</summary>
        <div className="space-y-1 py-2 leading-relaxed">
          <p>{tx("Ranked by published raw xP for this GW only. Midweek context does not change the ranking or forecast.", "เรียงตามค่า xP ของ GW นี้เพียวๆ ส่วนข้อมูลลงเตะกลางสัปดาห์เอาไว้ดูประกอบเฉยๆ ไม่ได้ไปหักลดค่า xP ซ้ำครับ")}</p>
          {report && <p>{tx(`Previous ${report.window_hours} hours · midweek: ${report.midweek_definition === "Tuesday_through_Thursday_UTC" ? "Tue–Thu" : "Mon–Thu"} UTC.`, `ย้อนหลัง ${report.window_hours} ชั่วโมง · นับเกมกลางสัปดาห์ช่วง ${report.midweek_definition === "Tuesday_through_Thursday_UTC" ? "อังคาร–พฤหัส" : "จันทร์–พฤหัส"} (UTC)`)}</p>}
          <p>{tx("Club participation only; national-team call-ups are not captured. Gaps are kickoff-to-kickoff, not verified recovery or fitness.", "นับเฉพาะแมตช์สโมสร (ไม่รวมทีมชาติ) และระยะห่างนับจากเวลาเตะถึงเวลาเตะ ไม่ใช่คำยืนยันความฟิตจากสโมสรครับ")}</p>
        </div>
      </details>
    </div>
    {gw === null || players.length === 0 ? <p className="p-4 text-sm text-muted-foreground">
      {gw === null ? tx("The published next GW is not covered by the selected forecast. Select a current vintage to see this ranking.", "รอบโมเดลที่เลือกยังไม่ครอบคลุม GW ถัดไป ลองสลับเป็นรอบโมเดลล่าสุดเพื่อดูอันดับครับ") : tx("No players with complete published xP for this GW.", "ยังไม่มีข้อมูล xP นักเตะสำหรับ GW นี้")}
    </p> : <div className="overflow-x-auto" role="region" aria-label={tx("Top 15 players and midweek context", "15 แข้ง xP สูงสุดและข้อมูลแมตช์กลางสัปดาห์")} tabIndex={0}>
      <table className="w-full min-w-[900px] text-left text-xs">
        <caption className="sr-only">Top 15 players by raw GW{gw} xP, with separate observed midweek participation and UK calendar-day kickoff gaps.</caption>
        <thead className="bg-muted/40 text-muted-foreground"><tr>
          <th scope="col" className="px-4 py-2.5 font-medium">{tx("Player", "นักเตะ")}</th>
          <th scope="col" className="px-3 py-2.5 text-right font-medium">xP GW{gw}</th>
          <th scope="col" className="px-3 py-2.5 font-medium">{tx("Midweek club football", "เกมสโมสรกลางสัปดาห์")}</th>
          <th scope="col" className="px-3 py-2.5 font-medium">{tx("Last witnessed match", "แมตช์ล่าสุดที่ลง")}</th>
          <th scope="col" className="px-3 py-2.5 font-medium">{tx("Next PL match", "นัดถัดไปในพรีเมียร์ลีก")}</th>
          <th scope="col" className="px-4 py-2.5 text-right font-medium">{tx("Kickoff gap", "ระยะพัก")}</th>
        </tr></thead>
        <tbody>{players.map(({ player, xp }, index) => {
          const { rest, reason } = matchingRest(report, player, gw, Date.now());
          const last = rest?.last_appearance;
          const next = rest?.next_fixture;
          const details = [...(rest?.unknown_reasons ?? []), ...(reason ? [reason] : [])];
          return <tr key={player.code} className="border-t align-top hover:bg-muted/20">
            <td className="px-4 py-3"><div className="flex items-center gap-2"><span className="w-4 text-right tabular-nums text-muted-foreground">{index + 1}</span><PlayerPhoto code={player.code} name={player.web_name} /><div><p className="font-medium">{player.web_name}</p><p className="mt-0.5 text-muted-foreground">{player.team_short_name} · {player.position}</p>{hasCurrentAvailabilityConcern(player) && <div className="mt-1"><AvailabilityBadge player={player} /></div>}</div></div></td>
            <td className="px-3 py-3 text-right text-sm font-semibold tabular-nums">{xp.toFixed(1)}</td>
            <td className="max-w-64 px-3 py-3">
              <span className={`inline-flex rounded-md px-2 py-1 font-medium ${rest?.verdict === "midweek_played" ? "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200" : rest?.verdict === "full_rest" ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200" : "bg-muted text-muted-foreground"}`}>{statusLabel(rest)}</span>
              {rest && rest.midweek_appearances > 0 && <p className="mt-1 text-muted-foreground">{tx(`${rest.midweek_appearances} appearance(s)`, `ลง ${rest.midweek_appearances} นัด`)} · {rest.midweek_nominal_minutes == null ? tx("duration unavailable", "ไม่ระบุนาที") : `${rest.midweek_nominal_minutes.toFixed(0)} nominal min`}</p>}
              {rest?.international_window_overlap && <p className="mt-1 text-amber-700 dark:text-amber-300">{tx("International window overlaps", "คาบเกี่ยวช่วงเบรกทีมชาติ")}</p>}
              <details className="mt-1.5 text-muted-foreground"><summary className="cursor-pointer text-[11px] underline-offset-2 hover:underline focus-visible:outline-2">{tx("Evidence & limits", "ดูที่มาข้อมูล")}</summary>
                <div className="mt-1 max-w-60 space-y-1 break-words whitespace-normal text-[11px]">
                  {details.map((text) => <p key={text}>{text}</p>)}
                  {rest?.evidence_versions?.map((source) => <p key={`${source.competition_id}-${source.provider_match_id}-${source.version_id}`}>SDP match {source.provider_match_id} · {source.roster_proven ? "side interpreted" : "side unproven"} · known {source.known_at === null ? "Unavailable" : `${utcTime(source.known_at)} UTC`} · version {source.version_id ?? "Unavailable"}</p>)}
                  {last && <p>Last observed SDP match: {last.provider_match_id}</p>}
                  {last?.observed_team_code != null && last.observed_team_code !== player.team_code && <p>That appearance was for club code {last.observed_team_code}; current forecast club code {player.team_code}. Fixture-time membership is preserved.</p>}
                  <p>{tx("Provider nominal period-clock minutes are not FPL minutes. An unknown record never proves rest. This is not an availability recommendation.", "นาทีในตารางนี้เป็นเวลาตามนาฬิกาการแข่งขันจาก SDP (อาจต่างจากนาที FPL เล็กน้อย) และถ้าขึ้นว่ายังไม่ยืนยัน ไม่ได้แปลว่านักเตะได้พักเต็มร้อยนะครับ")}</p>
                </div>
              </details>
            </td>
            <td className="px-3 py-3">{last ? <><p>{last.opponent_name ?? tx("Opponent unavailable", "ไม่ระบุคู่แข่ง")} · {matchDate(last.kickoff)}</p><p className="mt-0.5 text-muted-foreground">{last.competition_name}</p><p className="mt-0.5 text-muted-foreground">SDP: {last.nominal_minutes == null ? tx("Unavailable", "ไม่มีข้อมูล") : `${last.nominal_minutes.toFixed(0)} nominal min`}{last.fpl_minutes != null && ` · FPL: ${last.fpl_minutes} min`}</p></> : <span className="text-muted-foreground">{tx("Unavailable", "ไม่มีข้อมูล")}</span>}</td>
            <td className="px-3 py-3">{next?.kickoff ? <><p>{next.opponent_name ?? tx("Opponent unavailable", "ไม่ระบุคู่แข่ง")} ({next.was_home === true ? "H" : next.was_home === false ? "A" : "?"})</p><p className="mt-0.5 text-muted-foreground">GW{next.gw} · {matchDate(next.kickoff)} UK</p></> : <span className="text-muted-foreground">{tx("Unavailable", "ไม่มีข้อมูล")}</span>}</td>
            <td className="px-4 py-3 text-right">{rest?.rest_days != null && rest.rest_hours != null ? <span className="inline-block" title={`${rest.rest_hours.toFixed(1)} hours between kickoffs; ${rest.rest_days} calendar days in Europe/London`}><span className="font-medium tabular-nums">{rest.rest_days}d</span><span className="mt-0.5 block text-[10px] text-muted-foreground">UK dates</span></span> : <span className="text-muted-foreground">—</span>}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>}
  </section>;
}
