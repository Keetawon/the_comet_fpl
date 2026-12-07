import { useEffect, useState } from "react";
import { loadLiveFpl, type LiveFpl } from "@/data/liveFpl";
import { useLanguage } from "@/lib/i18n";

/** This feed has its own clock. It never makes an old SDP export or forecast look current. */
export function OfficialFplStatus() {
  const { tx } = useLanguage();
  const [live, setLive] = useState<LiveFpl | null | undefined>(undefined);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    let cancelled = false;
    loadLiveFpl().then(value => { if (!cancelled) setLive(value); });
    const tick = () => setNow(Date.now());
    const timer = window.setInterval(tick, 60_000);
    window.addEventListener("focus", tick);
    return () => { cancelled = true; window.clearInterval(timer); window.removeEventListener("focus", tick); };
  }, []);
  if (import.meta.env.VITE_PUBLIC_DATA_POINTER !== "https://data.thecometfpl.com/current.json") return null;
  const overdue = live && now - Date.parse(live.captured_at) > 3 * 60 * 60 * 1000;
  return <aside aria-label={tx("Official FPL updates", "อัปเดตสถานะล่าสุดจาก Official FPL")} className="border-b bg-muted/30 px-4 py-2 text-xs text-muted-foreground lg:px-6">
    {live === undefined
      ? tx("Checking current official FPL reporting…", "กำลังเช็กข้อมูลอาการเจ็บและราคาล่าสุดจาก FPL…")
      : live === null
        ? tx(
            "Current FPL feed unavailable. Showing the last dashboard publication; check its source dates.",
            "ตอนนี้ดึงฟีดสดจาก FPL ไม่ได้ เลยโชว์ข้อมูลชุดล่าสุดที่เพิ่งอัปโหลดแทน เช็กเวลาอัปเดตก่อนจัดทีมนะครับ",
          )
        : <>
          <strong className={overdue ? "text-amber-700 dark:text-amber-300" : ""}>
            {tx("Official FDR, injuries and prices", "ราคา อาการเจ็บ & ค่า FDR จาก FPL")}
            {overdue ? tx(" — update overdue", " — รอบอัปเดตช้ากว่าปกติ") : ""}:
          </strong> {new Date(live.captured_at).toLocaleString()} · {tx("Official FPL capture.", "ดึงจาก FPL โดยตรง")}
          {" "}{tx("Forecasts and match statistics keep their own dates.", "(ส่วนเลขคาดการณ์ xP และสถิติแมตช์จะอ้างอิงตามรอบโมเดลของแต่ละตาราง)")}
        </>}
    {live !== undefined && <button type="button" className="ml-2 underline" onClick={() => window.location.reload()}>{tx("Check latest", "รีเฟรชเช็กล่าสุด")}</button>}
  </aside>;
}
