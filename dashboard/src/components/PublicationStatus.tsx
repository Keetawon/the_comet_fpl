import { useEffect, useState } from "react";
import { resolveDataUrl } from "@/data/publicData";
import { useLanguage } from "@/lib/i18n";

interface Status {
  schema: string;
  data_manifest_sha256: string;
  exported_at: string;
  source_known_at: string | null;
  latest_finalized_gw: number | null;
  awaiting_finality: { gw: number; fixtures_completed: number; fixtures_total: number }[];
  latest_forecast: { as_of: string; gw_from: number; gw_to: number } | null;
  current_platform_plan: boolean;
  forecast_rollover_required?: boolean;
  next_fixture_gw?: number | null;
}

/** Status only. No provisional observation is passed into accuracy scoring. */
export function PublicationStatus({ manifestHash, freshnessOnly = false }: { manifestHash: string; freshnessOnly?: boolean }) {
  const { tx } = useLanguage();
  const [status, setStatus] = useState<Status | null>(null);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const update = () => setNow(Date.now());
    const timer = window.setInterval(update, 60_000);
    window.addEventListener("focus", update);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", update);
    };
  }, []);
  useEffect(() => {
    let cancelled = false;
    resolveDataUrl("sdp/publication_status.json").then((url) => fetch(url))
      .then(async (response) => {
        if (!response.ok) return;
        const value: Status = await response.json();
        if (!cancelled && value.schema === "fpl.dashboard-publication-status/v1" &&
            value.data_manifest_sha256 === manifestHash && Array.isArray(value.awaiting_finality)) setStatus(value);
      }).catch(() => { /* Optional older packages remain readable. */ });
    return () => { cancelled = true; };
  }, [manifestHash]);
  if (!status || status.data_manifest_sha256 !== manifestHash) return null;
  // Older immutable receipts also flagged forecasts ahead of an unfinished GW.
  const forecastRolloverRequired = status.forecast_rollover_required &&
    status.latest_forecast != null && status.next_fixture_gw != null &&
    status.latest_forecast.gw_from < status.next_fixture_gw;
  const dates = [status.source_known_at, status.exported_at];
  const unknownFreshness = dates.some((date) => !date || !Number.isFinite(Date.parse(date)));
  // Match the existing operational capture-health limit; forecasts have their own dates.
  const overdue = dates.some((date) => date && now - Date.parse(date) > 8 * 60 * 60 * 1000);
  const warning = (overdue || unknownFreshness) ? <div role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100">
    <p className="font-semibold">{overdue ? tx("Full dashboard update overdue", "ข้อมูลชุดใหญ่ถึงรอบรออัปเดตใหม่") : tx("Full dashboard freshness unavailable", "เช็กเวลาอัปเดตชุดข้อมูลไม่ได้")}</p>
    <p>{overdue ? tx("This page’s match-history source or full export is over 8 hours old.", "ประวัติแมตช์หรือไฟล์ข้อมูลหลักของหน้านี้อัปเดตเกิน 8 ชั่วโมงแล้ว") : tx("This publication is missing a valid source or export date.", "ไม่พบวันที่ส่งออกข้อมูลของชุดนี้")} {tx("Reload to check for a newer update.", "ลองกดรีเฟรชหน้าเว็บเพื่อเช็กข้อมูลชุดใหม่ดูนะครับ")}</p>
    <p className="mt-1 text-xs">{tx("Match-history FPL source:", "แหล่งข้อมูลแมตช์ FPL:")} {status.source_known_at ?? tx("Unavailable", "ไม่มีข้อมูล")} · {tx("Dashboard exported:", "ส่งออกข้อมูลเมื่อ:")} {status.exported_at || tx("Unavailable", "ไม่มีข้อมูล")}</p>
    <p className="mt-1 text-xs">{tx("Forecasts keep their separately displayed dates.", "ส่วนค่าคาดการณ์ของโมเดลจะอ้างอิงตามวันที่รันโมเดลที่แสดงแยกไว้ครับ")}</p>
  </div> : null;
  if (freshnessOnly) return warning;
  return <aside aria-label={tx("Dashboard publication status", "สถานะการอัปเดตข้อมูล")} className="rounded-lg border bg-muted/30 p-3 text-sm">
    {warning}
    <div className="flex flex-wrap gap-x-6 gap-y-2">
      <span><strong>{tx("Officially finalized:", "สรุปแต้มทางการถึง:")}</strong> {status.latest_finalized_gw == null ? tx("Unavailable", "ไม่มีข้อมูล") : tx(`through GW${status.latest_finalized_gw}`, `จบ GW${status.latest_finalized_gw}`)}</span>
      <span><strong>{tx("Latest forecast:", "ช่วงที่โมเดลคาดการณ์:")}</strong> {status.latest_forecast ? `GW${status.latest_forecast.gw_from}–${status.latest_forecast.gw_to}` : tx("Unavailable", "ไม่มีข้อมูล")}</span>
    </div>
    {status.awaiting_finality.map((gw) => <p key={gw.gw} className="mt-2 text-amber-800 dark:text-amber-300">
      <strong>{tx(`GW${gw.gw}: ${gw.fixtures_completed}/${gw.fixtures_total} matches ended.`, `GW${gw.gw}: แข่งจบแล้ว ${gw.fixtures_completed}/${gw.fixtures_total} คู่`)}</strong> {tx("Awaiting official finality; prediction scores remain pending, including all double-gameweek legs.", "รอ FPL ยืนยันโบนัสและสรุปแต้มทางการครบทุกคู่ก่อน ถึงจะนำมาตรวจการบ้านความแม่นโมเดลครับ")}
    </p>)}
    {forecastRolloverRequired && <p className="mt-2 text-amber-800 dark:text-amber-300">{tx(`Next match scope is GW${status.next_fixture_gw}. A new pre-deadline forecast is required; this export has kept the original forecast vintage.`, `กำลังเข้าสู่โปรแกรม GW${status.next_fixture_gw} รอรันโมเดลชุดใหม่ก่อนเดดไลน์ (ตอนนี้ยังแสดงรอบโมเดลชุดเดิมอยู่ครับ)`)}</p>}
    {!status.current_platform_plan && <p className="mt-2 text-amber-800 dark:text-amber-300">{tx("Platform plan update required. Older plans retain their original forecast dates.", "แผนจัดทีมรออัปเดตรอบใหม่ แผนชุดเดิมยังอ้างอิงวันที่คำนวณเดิมครับ")}</p>}
    <details className="mt-2 text-xs text-muted-foreground"><summary className="cursor-pointer">{tx("Refresh and forecast dates", "ดูเวลาอัปเดตข้อมูลและเวลารันโมเดล")}</summary>
      <p>{tx("Match-history FPL source:", "ข้อมูลแมตช์ FPL ล่าสุด:")} {status.source_known_at ?? tx("Unavailable", "ไม่มีข้อมูล")}</p><p>{tx("Dashboard exported:", "อัปโหลดขึ้นเว็บเมื่อ:")} {status.exported_at}</p>
      <p>{tx("Latest forecast as of:", "รันโมเดลล่าสุดเมื่อ:")} {status.latest_forecast?.as_of ?? tx("Unavailable", "ไม่มีข้อมูล")}. {tx("Refreshing results does not regenerate forecasts.", "(การดึงผลแข่งใหม่ไม่ได้เปลี่ยนตัวเลขที่โมเดลทายล่วงหน้าไว้)")}</p>
    </details>
  </aside>;
}
