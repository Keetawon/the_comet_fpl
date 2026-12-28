import { useLanguage } from "@/lib/i18n";
import type { XpBasis } from "@/lib/playerDecisions";

export function DecisionBasis({ basis, venueOnly, onChange }: {
  basis: XpBasis;
  venueOnly: boolean;
  onChange: (basis: Exclude<XpBasis, "raw">) => void;
}) {
  const { tx } = useLanguage();
  if (basis === "raw") {
    return <p className="rounded-lg border bg-card p-2 text-[13px] leading-5 text-card-foreground">
      {venueOnly
        ? tx("Raw xP only. A venue filter can split a gameweek. Select all venues for weekly estimates.",
          "แสดงเฉพาะ xP ดิบ เพราะการกรองสนามอาจตัดบางนัดใน GW ออก เลือกทุกสนามเพื่อดูค่ารายสัปดาห์")
        : tx("Raw xP only. This forecast has no V3 weekly estimates.",
          "แสดงเฉพาะ xP ดิบ เพราะชุดคาดการณ์นี้ไม่มีค่ารายสัปดาห์ของ V3")}
    </p>;
  }
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border bg-card p-2 text-xs text-card-foreground">
      <div role="radiogroup" aria-label={tx("V3.1 xP basis · V3 player engine", "วิธีแสดง xP ของ V3.1 จากโมเดลนักเตะ V3")}
        className="inline-flex items-center gap-1 rounded-md bg-muted p-1">
        <span className="px-1 font-medium">V3.1 xP</span>
        {(["adjusted", "conditional"] as const).map(value => (
          <label key={value} className="cursor-pointer rounded px-2 py-1.5 has-checked:bg-background has-checked:font-semibold has-checked:shadow-sm focus-within:ring-2 focus-within:ring-ring">
            <input type="radio" className="sr-only" name="players-xp" checked={basis === value}
              onChange={() => onChange(value)} />
            {value === "adjusted" ? tx("Adjusted", "ปรับแล้ว") : tx("If available", "ถ้าพร้อมลงเล่น")}
          </label>
        ))}
      </div>
      <p className="min-w-0 flex-1 basis-96 text-[13px] leading-5">
        {tx("Adjusted xP uses the original availability flag. If available still includes rotation risk. New reports leave both unchanged.",
          "xP ที่ปรับแล้วใช้สถานะตอนคาดการณ์ แม้พร้อมลงเล่นก็อาจถูกพัก ข่าวใหม่ไม่เปลี่ยนทั้งสองค่า")}
      </p>
    </div>
  );
}
