import type { PlayerRecord } from "@/data/types";
import { availabilityLabel, currentAvailability, hasCurrentAvailabilityConcern } from "@/lib/availability";
import { useLanguage } from "@/lib/i18n";

function timestamp(value: string): string {
  return Number.isFinite(Date.parse(value))
    ? `${new Date(value).toISOString().slice(0, 16).replace("T", " ")} UTC`
    : "unknown date";
}

function thaiAvailabilityLabel(status: string | null): string {
  switch (status) {
    case "a":
      return "พร้อมลงสนาม";
    case "d":
      return "ต้องเช็กฟิต";
    case "i":
      return "บาดเจ็บ";
    case "s":
      return "ติดโทษแบน";
    case "u":
      return "ไม่พร้อมลง";
    case "n":
      return "ไม่ได้อยู่ในทีม";
    default:
      return "ไม่ระบุสถานะ";
  }
}

export function AvailabilityBadge({ player, details = false }: { player: PlayerRecord; details?: boolean }) {
  const { tx } = useLanguage();
  const current = currentAvailability(player);
  const legacy = player.current_availability === undefined;
  const status = current?.status ?? (legacy ? player.availability_status : null);
  const chance = current ? current.chance_of_playing_next_round : legacy ? player.chance_of_playing : null;
  const label = tx(
    status == null ? "Unknown" : availabilityLabel(status),
    thaiAvailabilityLabel(status),
  );
  const source = current
    ? tx(
        `FPL · ${current.next_gw == null ? "next GW unknown" : `${current.season} GW${current.next_gw}`} · captured ${timestamp(current.captured_at)}`,
        `FPL · ${current.next_gw == null ? "ไม่ระบุ GW ถัดไป" : `${current.season} GW${current.next_gw}`} · ดึงข้อมูล ${timestamp(current.captured_at)}`,
      )
    : legacy
      ? tx(`Forecast status · ${timestamp(player.as_of)}`, `สถานะตอนรันโมเดล · ${timestamp(player.as_of)}`)
      : tx("Current FPL availability not published", "ยังไม่มีรายงานความฟิตล่าสุดจาก FPL");
  const title = [
    source,
    chance == null ? null : tx(`Reported next-round chance: ${chance}%`, `โอกาสลงนัดหน้าตามรายงาน FPL: ${chance}%`),
    current?.news,
    tx("Reported availability only; published xP is unchanged.", "ข้อมูลรายงานความฟิตจาก FPL (ไม่ได้ปรับแก้เลข xP ที่แสดง)"),
  ].filter(Boolean).join("\n");
  const tone = status === "i" || status === "s" || chance === 0
    ? "rounded bg-red-900 px-1.5 py-0.5 text-white dark:bg-red-950 dark:text-red-50"
    : hasCurrentAvailabilityConcern(player)
      ? "text-amber-600 dark:text-amber-400"
      : "text-muted-foreground";
  return (
    <span className="inline-flex flex-col text-xs" title={title}>
      <span className={`self-start whitespace-nowrap font-medium ${tone}`}>
        {label}
      </span>
      {(legacy || details) && <span className="text-[10px] text-muted-foreground">{source}</span>}
      {details && current?.news && <span className="text-muted-foreground">{current.news}</span>}
    </span>
  );
}
