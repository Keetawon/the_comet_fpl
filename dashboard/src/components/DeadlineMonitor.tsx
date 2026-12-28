import { useId, useState } from "react";
import type { DeadlineErrors, DeadlineOrigin, DeadlineReport } from "@/data/types";
import { validDeadlineReport } from "@/lib/deadlineMonitor";
import { useLanguage } from "@/lib/i18n";

type View = "players" | "teams";
const stamp = (time: string) => time.slice(0, 19).replace("T", " ");
const format = (n: number | null) => n === null ? "—" : n.toFixed(3);
const signed = (n: number | null) => (n !== null && n > 0 ? "+" : "") + format(n);
const selectStyle = "mt-1 block h-9 w-full rounded-md border bg-background px-2 text-sm text-foreground";

function PairedErrors({ errors }: { errors: DeadlineErrors }) {
  const { tx } = useLanguage();
  if (errors.raw_bias === null) return null;
  return (
    <div className="grid gap-2 sm:grid-cols-2">
      <div className="rounded-md bg-muted p-2">
        <strong>{tx("Raw xP", "xP เดิม")}</strong>
        <p>{tx("Bias", "ส่วนต่างเฉลี่ย")} {signed(errors.raw_bias)} · MAE {format(errors.raw_mae)}</p>
      </div>
      <div className="rounded-md bg-muted p-2">
        <strong>{tx("Availability-adjusted xP", "xP ที่ปรับตามความพร้อมแล้ว")}</strong>
        <p>{tx("Bias", "ส่วนต่างเฉลี่ย")} {signed(errors.adjusted_bias)} · MAE {format(errors.adjusted_mae)}</p>
      </div>
    </div>
  );
}

function PlayerContext({ origin }: { origin: DeadlineOrigin }) {
  const { tx } = useLanguage();
  const c = origin.captain;
  return (
    <div className="space-y-2 border-t pt-3">
      <p className="text-muted-foreground">{tx(
        "Both estimates use the same players. Bias averages replay points minus xP. Positive means more points than forecast. MAE averages the absolute gaps.",
        "เทียบนักเตะกลุ่มเดียวกันทั้งสองแบบ ส่วนต่างเฉลี่ยคิดจากแต้มตามกติกา 2026/27 ลบ xP ค่าบวกหมายถึงได้แต้มมากกว่าที่คาด ส่วน MAE คือค่าเฉลี่ยของขนาดความคลาดเคลื่อน",
      )}</p>
      {origin.status === "locked" && (
        <div>
          <h3 className="font-medium">{tx("League captain check", "เช็กกัปตันจากทั้งลีก")} · GW{origin.gw}</h3>
          <p>{tx("Highest adjusted xP among eligible players", "เลือกคนที่มี xP หลังปรับสูงสุดจากผู้ที่เข้าเกณฑ์")} ({c.eligible}) · {tx("No captain multiplier", "ไม่คูณแต้มกัปตัน")}</p>
          {c.code !== null
            ? <p>{tx("Player", "รหัสนักเตะ")} #{c.code} · xP {format(c.adjusted_xp)} · {tx("Replay points", "แต้มตามกติกา")} {c.points}</p>
            : <p>{tx("No final comparison available.", "ยังไม่มีผลยืนยันให้เปรียบเทียบ")}</p>}
        </div>
      )}
      {origin.horizons.map(h => (
        <div key={h.weeks} className="space-y-1 border-t pt-2">
          <h3 className="font-medium">{tx("Cumulative points from", "แต้มสะสมตั้งแต่")} GW{origin.gw} · {h.weeks} GW</h3>
          <p>{tx("All weeks scored / scheduled every week", "ตรวจครบทุกสัปดาห์ / มีแข่งทุกสัปดาห์")} {h.scored} / {h.eligible} · {tx("Incomplete", "ข้อมูลไม่ครบ")} {h.missing}</p>
          <PairedErrors errors={h.errors} />
          <p className="text-muted-foreground">{tx("By position · scored / eligible · Spearman rank correlation of adjusted xP and replay points (— unavailable)",
            "แยกตามตำแหน่ง · ตรวจครบ / เข้าเกณฑ์ · ความสัมพันธ์ของอันดับ xP หลังปรับกับอันดับแต้มตามกติกาแบบ Spearman (— คำนวณไม่ได้)")}</p>
          <ul className="flex flex-wrap gap-x-4">
            {h.positions.map(p => <li key={p.position}>{p.position} {p.scored} / {p.eligible} · {p.spearman === null ? "—" : signed(p.spearman)}</li>)}
          </ul>
        </div>
      ))}
      <p className="text-muted-foreground">{tx("Appearance and 60+ minute calibration unavailable. V3 has no verified probabilities for these events.",
        "ยังตรวจความแม่นของโอกาสลงเล่นและโอกาสเล่น 60+ นาทีไม่ได้ เพราะ V3 ไม่มีค่าความน่าจะเป็นที่ยืนยันแล้ว")}</p>
    </div>
  );
}

function Report({ report: r, view }: { report: DeadlineReport; view: View }) {
  const { tx } = useLanguage();
  const locked = r.origins.filter(o => o.status === "locked");
  const scored = locked.filter(o => o.leads[0][view].scored > 0);
  const checked = locked.filter(o => o.leads[0].status === "complete");
  const previews = r.origins.filter(o => o.status === "preview");
  const latest = locked.at(-1) ?? r.origins.at(-1)!;
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();
  const [gw, setGw] = useState(latest.gw);
  const [week, setWeek] = useState(1);
  const origin = r.origins.find(o => o.gw === gw) ?? latest;
  const lead = origin.leads[week - 1] ?? origin.leads[0];
  const c = lead[view];
  const preview = origin.status === "preview";
  const title = tx("V3 deadline report", "รายงานผลตามเส้นตาย V3");
  const state = lead.status === "preview" ? tx("Deadline still open", "ตัวอย่างก่อนปิดรับทีม")
    : lead.status === "pending" ? tx("Awaiting official check", "รอผลยืนยันจาก FPL")
    : !c.scored ? tx("No scorable results", "ไม่มีข้อมูลที่ตรวจได้")
    : tx("Scored", "ตรวจผลแล้ว");

  return (
    <section aria-label={title} className="min-w-0 space-y-2 rounded-lg border bg-card p-4 text-sm tabular-nums [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-baseline justify-between gap-1">
        <h2 className="font-semibold">{title}</h2>
        <p className="text-xs text-muted-foreground">{tx("All retained forecasts · independent of vintage and filters", "รวมทุกรอบที่เก็บไว้ · ไม่ขึ้นกับรอบหรือตัวกรองที่เลือก")}</p>
      </div>
      <p className="font-medium">{tx(
        `${scored.length} of ${locked.length} locked opening weeks have final ${view === "players" ? "player" : "V3 team"} scores`,
        `สัปดาห์แรกที่มีผล${view === "players" ? "นักเตะ" : "ทีม V3"}ให้ตรวจ ${scored.length} จาก ${locked.length} รอบที่ปิดรับทีมแล้ว`,
      )}</p>
      <p>{tx("Primary updates", "อัปเดตโมเดลหลัก")} {r.primary_count} · {tx("Opening weeks checked", "สัปดาห์แรกที่ยืนยันผลแล้ว")} {checked.length}
        {" · "}{tx("Last FPL check", "FPL ยืนยันผลล่าสุด")} {r.last_checked_gw === null ? "—" : `GW${r.last_checked_gw}`}
        {" · "}{tx("FPL snapshot", "ข้อมูล FPL ณ")} {stamp(r.bootstrap_known_at)} UTC</p>
      <div className="flex flex-wrap gap-2">
        {locked.length > checked.length && <span className="rounded bg-muted px-2 py-1">{tx("Awaiting official check", "รอผลยืนยันจาก FPL")} · {locked.filter(o => o.leads[0].status === "pending").map(o => `GW${o.gw}`).join(", ")}</span>}
        {previews.length > 0 && <span className="rounded bg-muted px-2 py-1">{tx("Open preview", "ตัวอย่างก่อนปิดรับทีม")} · {previews.map(o => `GW${o.gw}`).join(", ")}</span>}
      </div>
      <div>
        <button type="button" aria-expanded={expanded} aria-controls={detailsId}
          onClick={() => setExpanded(!expanded)}
          className="flex min-h-9 cursor-pointer items-center gap-2 rounded-md px-1 font-medium hover:bg-muted">
          <span aria-hidden="true">{expanded ? "−" : "+"}</span>
          <span>{tx("Inspect deadlines", "ดูรายละเอียดแต่ละรอบ")}</span>
        </button>
        <div id={detailsId} hidden={!expanded} className="mt-3 space-y-3">
          <p className="text-xs text-muted-foreground">{r.player_model} · {r.season} · {tx("Excluded", "ไม่นับ")} {tx("shadow", "รอบเปรียบเทียบ")} {r.excluded_shadow} · {tx("older engines", "โมเดลรุ่นก่อน")} {r.excluded_older} · {tx("late primary", "โมเดลหลักหลังปิดรับทีม")} {r.excluded_late}</p>
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="min-w-0">{tx("Opening GW", "GW แรกของรอบ")}
              <select className={selectStyle} value={origin.gw} onChange={e => { setGw(Number(e.target.value)); setWeek(1); }}>
                {r.origins.map(o => <option key={o.gw} value={o.gw}>GW{o.gw} · {o.status === "preview" ? tx("Preview", "ก่อนปิดรับทีม") : tx("Locked", "ปิดรับทีมแล้ว")}</option>)}
              </select>
            </label>
            <label className="min-w-0">{tx("Forecast week", "สัปดาห์ที่ทาย")}
              <select className={selectStyle} value={lead.lead} onChange={e => setWeek(Number(e.target.value))}>
                {origin.leads.map(l => <option key={l.lead} value={l.lead}>{tx("Week", "สัปดาห์ที่")} {l.lead} · GW{l.target_gw}</option>)}
              </select>
            </label>
          </div>
          <div className="space-y-1 text-xs text-muted-foreground">
            <p>{preview ? tx("Latest preview", "ตัวอย่างล่าสุด") : tx("Last update by deadline", "รอบล่าสุดก่อนหรือ ณ เวลาปิดรับทีม")} · {tx("Eligible updates", "รอบที่เข้าเกณฑ์")} {origin.eligible_count} · {tx("Run", "รหัสรอบ")} {origin.run_id.slice(0, 12)}</p>
            <p>UTC · {tx("Data cutoff", "ตัดข้อมูล")} {stamp(origin.as_of)} · {tx("Recorded", "บันทึก")} {stamp(origin.created_at)} · {tx("Deadline", "ปิดรับทีม")} {stamp(origin.deadline)}</p>
          </div>
          <div aria-live="polite" className="space-y-2">
            <h3 className="font-medium">GW{lead.target_gw} · {state}{c.missing > 0 && ` · ${tx("Incomplete outcomes", "ผลไม่ครบ")} ${c.missing}`}</h3>
            {view === "teams" && <p>{tx("Fixture sides", "จำนวนทีมรายนัด")} · V3 {lead.engines.v3} · {tx("Other engines", "โมเดลอื่น")} {lead.engines.other} · {tx("Unknown engine", "ไม่ทราบโมเดล")} {lead.engines.unknown}</p>}
            <p>{view === "players" ? tx("Players scored", "นักเตะที่ตรวจได้") : tx("V3 sides scored", "ทีม V3 ที่ตรวจได้")} {c.scored} / {c.total}
              {view === "players" && ` · ${tx("Blank", "ไม่มีแข่ง")} ${c.blank}`} · {tx("Fixture changes", "โปรแกรมเปลี่ยน")} {c.changed} · {tx("Pending", "รอยืนยัน")} {c.pending}</p>
            {!c.scored ? <p>{tx("No error estimate available.", "ยังคำนวณความคลาดเคลื่อนไม่ได้")}</p>
              : view === "players" ? <PairedErrors errors={lead.errors} />
              : <>
                <p className="rounded-md bg-muted p-2">{tx("Goals CRPS", "CRPS จำนวนประตู")} {format(lead.goal_crps)} · {tx("Clean-sheet Brier", "Brier คลีนชีต")} {format(lead.clean_sheet_brier)}</p>
                <p className="text-muted-foreground">{tx("CRPS scores the distribution of goals scored. Brier averages squared probability errors for clean sheets. Lower is better for both.",
                  "CRPS วัดความคลาดเคลื่อนของการกระจายจำนวนประตูที่ยิงได้ ส่วน Brier วัดค่าเฉลี่ยกำลังสองของความคลาดเคลื่อนในการทายโอกาสคลีนชีต ทั้งสองค่ายิ่งต่ำยิ่งดี")}</p>
              </>}
          </div>
          {view === "players" && <PlayerContext origin={origin} />}
        </div>
      </div>
    </section>
  );
}

export function DeadlineMonitor({ report, view }: { report?: DeadlineReport; view: View }) {
  if (!validDeadlineReport(report)) return null;
  return <Report key={report.source_sha256} report={report} view={view} />;
}
