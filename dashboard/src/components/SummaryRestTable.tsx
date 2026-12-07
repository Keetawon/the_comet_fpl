import { useEffect, useState } from "react";
import { Clock3 } from "lucide-react";
import { loadRestSummary, type PlayerRest, type RestSummary } from "@/data/restSummary";
import { matchingRest, type RankedNextPlayer } from "@/lib/summaryRest";
import { PlayerPhoto } from "@/components/Avatars";
import { AvailabilityBadge } from "@/components/AvailabilityBadge";
import { hasCurrentAvailabilityConcern } from "@/lib/availability";
import { formatDisplayDateTime, useLanguage } from "@/lib/i18n";

type RestState = { status: "loading" } | { status: "unavailable" } | { status: "ready"; data: RestSummary };

export function SummaryRestTable({ players, gw }: { players: RankedNextPlayer[]; gw: number | null }) {
  const { lang, tx } = useLanguage();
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
    <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 border-b px-3 py-2 sm:px-4">
      <div>
        <h2 id="summary-next-players" className="flex items-center gap-2 text-base font-semibold"><Clock3 className="size-4 text-muted-foreground" aria-hidden="true" />{tx("Top 15 players", "15 แข้งแต้มคาดการณ์สูงสุด")}{gw === null ? tx(" · next GW", " · GW ถัดไป") : ` · GW${gw}`}</h2>
      </div>
      <a href="#players" className="inline-flex min-h-11 items-center text-xs font-medium underline underline-offset-4 focus-visible:outline-2">{tx("View all players", "ดูนักเตะทั้งหมด")}</a>
    </div>
    <div className="space-y-1 bg-muted/30 px-3 py-2 sm:px-4 text-xs text-muted-foreground">
      {report ? <p>{tx("Club football updated", "อัปเดตข้อมูลแมตช์สโมสรล่าสุด")} <span className="font-medium text-foreground">{formatDisplayDateTime(report.as_of, lang)}</span></p>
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
    </p> : <div className="min-w-0" role="region" aria-label={tx("Top 15 players and midweek context", "15 แข้ง xP สูงสุดและข้อมูลแมตช์กลางสัปดาห์")} tabIndex={0}>
      <table className="w-full table-fixed text-left text-xs">
        <caption className="sr-only">{tx(`Top 15 players by raw GW${gw} xP, with separate observed midweek participation and UK calendar-day kickoff gaps.`, `15 อันดับนักเตะ xP สูงสุดของ GW${gw} พร้อมข้อมูลการลงสนามกลางสัปดาห์และวันพักแยกต่างหาก`)}</caption>
        <thead className="bg-muted/40 text-muted-foreground"><tr>
          <th scope="col" className="w-6 py-2 text-center font-medium"><span className="sr-only">{tx("Rank", "อันดับ")}</span>#</th>
          <th scope="col" className="w-[34%] px-1 py-2 font-medium">{tx("Player", "นักเตะ")}</th>
          <th scope="col" className="w-[19%] px-1 py-2 font-medium">{tx("Next match", "นัดถัดไป")}</th>
          <th scope="col" className="px-1 py-2 font-medium">{tx("Midweek", "กลางสัปดาห์")}</th>
          <th scope="col" className="w-14 px-1 py-2 text-right font-medium sm:w-20 sm:pr-4">xP GW{gw}</th>
        </tr></thead>
        <tbody>{players.map(({ player, xp }, index) => {
          const { rest, reason } = matchingRest(report, player, gw, Date.now());
          const last = rest?.last_appearance;
          const next = rest?.next_fixture;
          const fixtures = player.fixtures.filter(fixture => fixture.gw === gw);
          const details = [...(rest?.unknown_reasons ?? []), ...(reason ? [reason] : [])];
          return <tr key={player.code} className="border-t align-top hover:bg-muted/20">
            <td className="py-2 text-center tabular-nums text-muted-foreground">{index + 1}</td>
            <td className="px-1 py-2"><div className="flex items-start gap-1.5">
              <PlayerPhoto code={player.code} name={player.web_name} />
              <div className="min-w-0 [overflow-wrap:anywhere]">
                <p className="font-medium">{player.web_name}</p>
                <p className="mt-0.5 text-muted-foreground">{player.team_short_name} · {player.position}</p>
                {hasCurrentAvailabilityConcern(player) && <AvailabilityBadge player={player} />}
              </div>
            </div></td>
            <td className="px-1 py-2">{fixtures.length ? fixtures.map(fixture => (
              <p className="whitespace-nowrap" key={fixture.fixture}>
                {fixture.opponent_short_name} ({fixture.was_home == null ? "?" : fixture.was_home ? "H" : "A"})
              </p>
            )) : "—"}</td>
            <td className="px-1 py-2">
              <span className={`inline-flex rounded-md px-1.5 py-0.5 text-[11px] font-medium ${rest?.verdict === "midweek_played" ? "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200" : rest?.verdict === "full_rest" ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-200" : "bg-muted text-muted-foreground"}`}>{statusLabel(rest)}</span>
              {rest?.midweek_appearances ? <p className="mt-0.5 text-[11px] text-muted-foreground">{rest.midweek_nominal_minutes == null ? tx("Duration unavailable", "ไม่ระบุนาที") : tx(rest.midweek_nominal_minutes.toFixed(0) + " nominal min", rest.midweek_nominal_minutes.toFixed(0) + " นาที (SDP)")}</p> : null}
              <details className="mt-1.5 text-muted-foreground"><summary className="cursor-pointer text-[11px] underline-offset-2 hover:underline focus-visible:outline-2">{tx("Evidence & limits", "ดูที่มาข้อมูล")}</summary>
                <div className="mt-1 max-w-60 space-y-1 break-words whitespace-normal text-[11px]">
                  {rest?.international_window_overlap && <p>{tx("International window overlaps", "คาบเกี่ยวช่วงเบรกทีมชาติ")}</p>}
                  {details.map((text) => <p key={text}>{text}</p>)}
                  {rest?.evidence_versions?.map((source) => <p key={`${source.competition_id}-${source.provider_match_id}-${source.version_id}`}>SDP match {source.provider_match_id} · {source.roster_proven ? "side interpreted" : "side unproven"} · known {formatDisplayDateTime(source.known_at, lang)} · version {source.version_id ?? "Unavailable"}</p>)}
                  {last && <p>{tx("Last observed SDP match", "แมตช์ล่าสุดจาก SDP")} {last.provider_match_id} · {last.opponent_name ?? "—"} · {last.competition_name} · {formatDisplayDateTime(last.kickoff, lang)} · SDP {last.nominal_minutes == null ? "—" : last.nominal_minutes.toFixed(0)} min{last.fpl_minutes != null && <> · FPL {last.fpl_minutes} min</>}</p>}
                  {next?.kickoff && <p>{tx("Next kickoff", "เวลาเตะนัดถัดไป")} · {next.opponent_name ?? "—"} · {formatDisplayDateTime(next.kickoff, lang)}</p>}
                  {rest?.rest_days != null && rest.rest_hours != null && <p>{tx("Kickoff gap", "ระยะห่างระหว่างเวลาเตะ")} · {rest.rest_hours.toFixed(1)}h · {rest.rest_days}d (UK)</p>}
                  {last?.observed_team_code != null && last.observed_team_code !== player.team_code && <p>That appearance was for club code {last.observed_team_code}; current forecast club code {player.team_code}. Fixture-time membership is preserved.</p>}
                  <p>{tx("Provider nominal period-clock minutes are not FPL minutes. An unknown record never proves rest. This is not an availability recommendation.", "นาทีในตารางนี้เป็นเวลาตามนาฬิกาการแข่งขันจาก SDP (อาจต่างจากนาที FPL เล็กน้อย) และถ้าขึ้นว่ายังไม่ยืนยัน ไม่ได้แปลว่านักเตะได้พักเต็มร้อยนะครับ")}</p>
                </div>
              </details>
            </td>
            <td className="px-1 py-2 text-right text-sm font-semibold tabular-nums sm:pr-4">{xp.toFixed(1)}</td>
          </tr>;
        })}</tbody>
      </table>
    </div>}
  </section>;
}
