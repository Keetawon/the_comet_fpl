import { useMemo, useState } from "react";
import { ChevronDown, Columns2, Search } from "lucide-react";
import { Popover } from "radix-ui";
import type { DecisionWeek, PlayerDecision, PlayerRecord } from "@/data/types";
import { AVAILABILITY_LABEL, availabilityLabel, currentAvailability } from "@/lib/availability";
import { useLanguage } from "@/lib/i18n";
import { eligibleDecision, sumDecisionWeeks, type DecisionRun, type XpBasis } from "@/lib/playerDecisions";
import { Button } from "./ui/button";
import { Input } from "./ui/input";

interface Props {
  players: readonly PlayerRecord[];
  selectedRun: DecisionRun | null;
  xpBasis: XpBasis;
  venueOnly: boolean;
}

const columns = "grid grid-cols-2 gap-3";
const summary = "cursor-pointer py-2 font-medium focus-visible:ring-2 focus-visible:ring-ring";
const ukDate = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Europe/London", year: "numeric", month: "2-digit", day: "2-digit",
});

function instant(value: string) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):\d\d(?::\d\d(?:\.\d+)?)?(?:Z|[+-]\d\d:\d\d)$/.test(value)) return NaN;
  const time = Date.parse(value);
  // Date.parse silently rolls some impossible calendar dates into the next month.
  const day = value.slice(0, 10);
  return Number.isFinite(time) && new Date(day).toISOString().startsWith(day) ? time : NaN;
}

function utc(value: string) {
  const time = instant(value);
  if (!Number.isFinite(time)) return "–";
  return new Date(time).toISOString().replace("T", " ").replace(/(\.000)?Z$/, " UTC");
}

function knownChance(chance: number | null) {
  return chance != null && Number.isFinite(chance) && chance >= 0 && chance <= 100;
}

function name(p: PlayerRecord) {
  return `${p.web_name} · ${p.team_short_name} ${p.position} · #${p.code}`;
}

function Picker({ label, players, selected, exclude, onSelect }: {
  label: string;
  players: readonly PlayerRecord[];
  selected?: PlayerRecord;
  exclude?: number;
  onSelect: (code: number) => void;
}) {
  const { tx } = useLanguage();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const term = query.trim().toLowerCase();
  const matches = open ? players.filter(p => p.code !== exclude && name(p).toLowerCase().includes(term)) : [];
  function choose(p: PlayerRecord) {
    onSelect(p.code);
    setOpen(false);
    setQuery("");
  }
  return (
    <Popover.Root open={open} onOpenChange={next => { setOpen(next); setQuery(""); }}>
      <Popover.Trigger asChild>
        <Button type="button" variant="outline" className="h-auto min-h-10 min-w-0 justify-start whitespace-normal text-left">
          <Search aria-hidden className="text-muted-foreground" />
          <span>{label}{selected && <span className="block font-normal">{name(selected)}</span>}</span>
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="start" collisionPadding={8} sideOffset={4} aria-label={label}
          className="z-50 w-80 max-w-[calc(100vw-1rem)] rounded-lg border bg-popover p-2 text-popover-foreground shadow-md">
          <Input type="search" aria-label={label} autoComplete="off" value={query}
            placeholder={tx("Name, club or code", "ชื่อ สโมสร หรือรหัส")}
            onChange={event => setQuery(event.target.value)}
            onKeyDown={event => {
              if (event.key === "Enter" && !event.nativeEvent.isComposing && matches[0]) choose(matches[0]);
            }} />
          <div className="mt-1 max-h-[min(15rem,40dvh)] overflow-y-auto overscroll-contain">
            {matches.length === 0 && <p role="status" className="p-2 text-sm">{tx("No matching players", "ไม่พบนักเตะ")}</p>}
            {matches.map(p => <button type="button" key={p.code} onClick={() => choose(p)}
              className="block w-full rounded px-2 py-2 text-left text-sm [overflow-wrap:anywhere] hover:bg-accent focus-visible:bg-accent focus-visible:outline-offset-[-2px]">
              {name(p)}
            </button>)}
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

function Evidence({ player, decision }: { player: PlayerRecord; decision: PlayerDecision }) {
  const { tx } = useLanguage();
  const current = currentAvailability(player);
  const labels: Record<string, string> = {
    a: "พร้อม", d: "รอเช็ก", i: "บาดเจ็บ", s: "ติดโทษแบน", u: "ไม่พร้อม", n: "ลงไม่ได้", x: "ยังไม่ประกาศ",
  };
  const elapsed = current ? instant(current.captured_at) - instant(decision.bootstrap_known_at) : NaN;
  const timing = !Number.isFinite(elapsed) ? tx("Capture time unverified", "ยืนยันเวลาเก็บข้อมูลไม่ได้")
    : elapsed < 0 ? tx("Earlier than original input", "ก่อนข้อมูลเดิม")
    : elapsed === 0 ? tx("Same capture time", "เวลาเดียวกับข้อมูลเดิม")
    : tx("Later than original input", "หลังข้อมูลเดิม");
  const sameWeek = current?.next_gw === decision.next_gw;
  const statusChanged = current?.status && player.availability_status
    && Object.hasOwn(AVAILABILITY_LABEL, current.status) && Object.hasOwn(AVAILABILITY_LABEL, player.availability_status)
    && current.status !== player.availability_status;
  const chanceChanged = sameWeek && knownChance(current.chance_of_playing_next_round)
    && knownChance(player.chance_of_playing) && current.chance_of_playing_next_round !== player.chance_of_playing;
  const changed = elapsed > 0 && (statusChanged || chanceChanged);
  function flag(status: string | null, chance: number | null) {
    return tx(availabilityLabel(status), status ? labels[status] ?? status : "–")
      + " · " + (!knownChance(chance) ? "–" : `${chance}%`);
  }
  const notice = {
    injury: tx("Injury", "บาดเจ็บ"), suspension: tx("Suspension", "ติดโทษแบน"),
    parent_club: tx("Parent club", "พบต้นสังกัด"),
  };
  return <div className="space-y-1">
    <strong>{player.web_name} · #{player.code}</strong>
    <p>{tx("Original", "เดิม")} GW{decision.next_gw} · {flag(player.availability_status, player.chance_of_playing)} · ×{player.availability_multiplier}</p>
    <p>{decision.notice_kind
      ? `${notice[decision.notice_kind]} · ${decision.notice_date}`
      : tx("No verified notice date", "ไม่มีวันที่ประกาศที่ยืนยันได้")}</p>
    <p className="border-t pt-2 font-medium">{tx("FPL report", "รายงาน FPL")}
      {changed && <span className="text-amber-800 dark:text-amber-300">{sameWeek
        ? tx(" · Flag changed", " · สถานะหรือโอกาสเปลี่ยน") : tx(" · Status changed", " · สถานะเปลี่ยน")}</span>}</p>
    {current ? <>
      <p className="text-muted-foreground">{timing}</p>
      <p>{current.next_gw == null ? tx("GW unknown", "ไม่ทราบ GW")
        : `GW${current.next_gw}${sameWeek ? "" : tx(" · Different GW", " · คนละ GW")}`} · {flag(current.status, current.chance_of_playing_next_round)}</p>
      <p className="text-muted-foreground">{tx("Captured", "เก็บข้อมูล")} {utc(current.captured_at)}</p>
      {current.news && <p>{current.news}</p>}
      {current.news_added && <p>{tx("News added", "เพิ่มข่าว")} {utc(current.news_added)}</p>}
    </> : <p>{tx("No current report", "ไม่มีรายงานล่าสุด")}</p>}
  </div>;
}

function Week({ player, week }: { player: PlayerRecord; week: DecisionWeek }) {
  const { tx } = useLanguage();
  const relation = {
    before: tx("Before notice date", "ก่อนวันที่ระบุ"), on: tx("On notice date", "ตรงวันที่ระบุ"),
    after: tx("After notice date", "หลังวันที่ระบุ"), unknown: tx("Timing unverified", "ยังเทียบวันที่ไม่ได้"),
  };
  return <div className="space-y-1">
    <strong>{player.web_name} · #{player.code}</strong>
    {week.schedule === "missing" ? <p>{tx("Missing schedule", "ข้อมูลโปรแกรมไม่ครบ")}</p> : <>
      {week.schedule === "blank" && <p>{tx("Blank · No fixture", "ไม่มีนัดแข่งขัน")}</p>}
      {week.legs.length === 2 && <p>{tx("Double · One total", "แข่งสองนัด · รวมครั้งเดียว")}</p>}
      <p>{tx("Adjusted", "ปรับแล้ว")} {week.adjusted_xp.toFixed(2)} · {tx("If available", "ถ้าพร้อมลงเล่น")} {week.if_available_xp?.toFixed(2) ?? "–"}</p>
    </>}
    <p className="text-muted-foreground">{tx("Raw audit", "ค่าดิบ")} {week.raw_xp.toFixed(2)}</p>
    {week.legs.map(leg => {
      const f = player.fixtures.find(item => item.fixture === leg.fixture)!;
      const date = f.kickoff_time && utc(f.kickoff_time) !== "–" ? ukDate.format(new Date(f.kickoff_time)) : null;
      const notice = player.decision?.notice_date;
      const zeroAfter = date && notice && date > notice && leg.date_relation === "after"
        && week.schedule === "scheduled" && week.if_available_xp === null && week.adjusted_xp === 0;
      return <div key={leg.fixture} className="border-l-2 pl-2">
        <p>{f.opponent_short_name} ({f.was_home == null ? "–" : f.was_home ? tx("H", "เหย้า") : tx("A", "เยือน")}) · {date ?? tx("Date unknown", "ไม่ทราบวัน")}</p>
        {zeroAfter ? <strong className="text-amber-800 dark:text-amber-300">{tx("Zero after notice date (×0)", "แต้มปรับแล้วเป็นศูนย์หลังวันที่ระบุ (×0)")}</strong>
          : <p className="text-muted-foreground">{relation[date && player.decision?.notice_date ? leg.date_relation : "unknown"]}</p>}
      </div>;
    })}
  </div>;
}

function Scores({ players, run, span, basis }: {
  players: [PlayerRecord, PlayerRecord];
  run: DecisionRun;
  span: number;
  basis: XpBasis;
}) {
  const { tx } = useLanguage();
  const [a, b] = players.map(p => eligibleDecision(p, run));
  if (!a || !b) return <p role="status">{tx("A player lacks verified V3 estimates for this forecast.",
    "นักเตะที่เลือกมีข้อมูล V3 ที่ตรวจสอบแล้วไม่ครบในชุดนี้")}</p>;
  if (a.recorded_at !== b.recorded_at || a.bootstrap_known_at !== b.bootstrap_known_at) {
    return <p role="status">{tx("Forecast source times do not match.", "เวลาของแหล่งข้อมูลคาดการณ์ไม่ตรงกัน")}</p>;
  }
  const evidence = [a, b];
  const to = run.gw_from + span - 1;
  const totals = evidence.map(d => sumDecisionWeeks(d, run.gw_from, to));
  const labels = { adjusted: tx("Adjusted xP", "xP ปรับแล้ว"), conditional: tx("If available xP", "xP ถ้าพร้อมลงเล่น") };
  function score(key: keyof typeof labels) {
    const values = totals.map(t => t[key]);
    const [left, right] = values;
    const gap = left == null || right == null ? null : left - right;
    const tied = gap != null && Math.abs(gap) < 1e-9;
    const lead = gap == null ? "–" : tied ? tx("Tie", "เท่ากัน")
      : `${gap > 0 ? "A" : "B"} ${Math.abs(gap) < .01 ? "<0.01" : "+" + Math.abs(gap).toFixed(2)} xP`;
    return <tr className={key === basis ? "bg-muted" : ""}>
      <th scope="row" className="py-2 pl-2 text-left font-medium">{labels[key]}
        <span className="block font-semibold text-emerald-800 dark:text-emerald-300">{lead}</span>
      </th>
      {values.map((v, i) => <td key={i} className="text-lg font-semibold">{v?.toFixed(2) ?? "–"}</td>)}
    </tr>;
  }
  function recent(label: string, key: "minutes" | "sixty" | "starts") {
    return <tr><th scope="row" className="py-1 pl-2 text-left font-normal">{label}</th>
      {evidence.map(({ recent: r }, i) => <td key={i}>
        {r ? `${r[key] ?? "–"} / ${key === "starts" ? r.starts_games : r.minutes_games}` : "–"}
      </td>)}
    </tr>;
  }
  return <>
    <div aria-live="polite">
      <table className="w-full table-fixed text-center tabular-nums">
        <thead><tr>
          <th scope="col" className="w-2/5 py-2 pl-2 text-left">{span === 1 ? `GW${to}` : `GW${run.gw_from}–${to}`}</th>
          {players.map((p, i) => <th scope="col" key={p.code} aria-label={`${i ? "B" : "A"} · ${name(p)}`}>
            {i ? "B" : "A"} · {p.web_name}
            <span className="block font-normal text-muted-foreground">{p.team_short_name} · {p.position}</span></th>)}
        </tr></thead>
        <tbody>
          {score("adjusted")}
          {score("conditional")}
          <tr className="border-t">
            <th scope="row" className="py-1 pl-2 text-left font-normal">{tx(`GW${run.gw_from} flag`, `สถานะ GW${run.gw_from}`)}</th>
            {players.map(p => <td key={p.code}>{p.chance_of_playing == null ? "–" : `${p.chance_of_playing}%`}</td>)}
          </tr>
          <tr>
            <th scope="row" className="py-1 pl-2 text-left font-normal">{tx("Price at forecast", "ราคาตอนคาดการณ์")}</th>
            {players.map(p => <td key={p.code}>{p.now_cost == null ? "–" : `£${(p.now_cost / 10).toFixed(1)}m`}</td>)}
          </tr>
          <tr><th colSpan={3} className="border-t py-2 pl-2 text-left font-medium">
            {tx("Last 5 final club matches at cutoff · Total / measured matches",
              "5 นัดล่าสุดของสโมสรที่จบสมบูรณ์ก่อนคาดการณ์ · ผลรวม / นัดที่มีข้อมูล")}
          </th></tr>
          {recent(tx("Minutes", "นาที"), "minutes")}
          {recent(tx("Starts", "ตัวจริง"), "starts")}
          {recent(tx("60+ min", "60 นาทีขึ้นไป"), "sixty")}
          {evidence.some(({ recent: r }) => r && (r.minutes_games !== 5 || r.starts_games !== 5)) && (
            <tr><th scope="row" className="py-1 pl-2 text-left font-normal">{tx("Club matches", "นัดของสโมสร")}</th>
              {evidence.map((d, i) => <td key={i}>{d.recent?.games ?? "–"}</td>)}</tr>
          )}
        </tbody>
      </table>
      {totals.some(t => t.adjusted == null) && <p>{tx("Incomplete schedule. Check the weekly fixtures.",
        "ข้อมูลโปรแกรมไม่ครบ โปรดดูรายละเอียดรายสัปดาห์")}</p>}
      {players.map((p, i) => {
        const weeks = evidence[i].weeks.filter(w => w.gw <= to && w.schedule === "scheduled");
        return weeks.length > 0 && weeks.every(w => w.if_available_xp === null) && <p key={p.code}>
          {i ? "B" : "A"} · {tx("No available trials in the scheduled weeks of this range.",
            "ไม่มีรอบจำลองที่พร้อมลงเล่นในสัปดาห์ที่มีนัดในช่วงที่เลือก")}
        </p>;
      })}
    </div>
    <details className="border-t">
      <summary className={summary}>{tx("Forecast inputs and FPL news", "ข้อมูลตอนคาดการณ์และข่าว FPL")}</summary>
      <div className="mb-3 flex flex-wrap gap-x-4 text-muted-foreground">
        <span>{tx("Forecast cutoff", "ตัดข้อมูล")} {utc(run.as_of)}</span>
        <span>{tx("Recorded", "บันทึก")} {utc(a.recorded_at)}</span>
        <span>{tx("FPL bootstrap", "ข้อมูล FPL")} {utc(a.bootstrap_known_at)}</span>
      </div>
      <div className={columns}>{players.map((p, i) => <Evidence key={p.code} player={p} decision={evidence[i]} />)}</div>
      <p className="pt-2 text-muted-foreground">{tx("Percentages are reported chances of playing in the stated GW. Reports leave both estimates unchanged.",
        "เปอร์เซ็นต์คือโอกาสลงเล่นที่รายงานสำหรับ GW ที่ระบุ รายงานไม่เปลี่ยนทั้งสองค่า")}</p>
    </details>
    <details className="border-t">
      <summary className={summary}>{tx("Weekly xP and fixtures", "xP และโปรแกรมรายสัปดาห์")}</summary>
      <p className="text-muted-foreground">{tx("UK match dates. Original notice dates are advisory and cannot confirm eligibility or a start.",
        "วันแข่งตามเวลาสหราชอาณาจักร วันที่ในประกาศเดิมใช้ประกอบการพิจารณาเท่านั้น ไม่ยืนยันสิทธิ์ลงเล่นหรือการเป็นตัวจริง")}</p>
      {a.weeks.slice(0, span).map((week, index) => <div key={week.gw} className="mt-3">
        <h3 className="mb-1 rounded bg-muted px-2 py-1 font-medium">GW{week.gw} · {week.input_role === "next_round"
          ? tx("Original flag", "สถานะเดิม") : tx(`Carried from GW${a.next_gw}`, `ใช้สถานะเดิมจาก GW${a.next_gw}`)}</h3>
        <div className={columns}>{players.map((p, i) => <Week key={p.code} player={p} week={evidence[i].weeks[index]} />)}</div>
      </div>)}
    </details>
  </>;
}

function Compare({ players, run, basis }: { players: readonly PlayerRecord[]; run: DecisionRun; basis: XpBasis }) {
  const { tx } = useLanguage();
  const [span, setSpan] = useState(1);
  const [first, setFirst] = useState<number>();
  const [second, setSecond] = useState<number>();
  const options = useMemo(() => {
    const scoped = players.filter(p => p.run_id === run.run_id && p.season === run.season);
    const unique = new Set<number>();
    const repeated = new Set<number>();
    for (const p of scoped) {
      if (unique.has(p.code)) repeated.add(p.code);
      unique.add(p.code);
    }
    return scoped.filter(p => !repeated.has(p.code)).sort((a, b) => a.web_name.localeCompare(b.web_name) || a.code - b.code);
  }, [players, run]);
  const a = options.find(p => p.code === first);
  const b = options.find(p => p.code === second);
  // Discard hidden codes before paint so widening a filter cannot revive private selections.
  if (first != null && !a) setFirst(undefined);
  if (second != null && !b) setSecond(undefined);
  if (options.length < 2) return <p role="status">{tx("At least two players must match the filters.",
    "ต้องมีนักเตะที่ตรงกับตัวกรองอย่างน้อยสองคน")}</p>;
  return <>
    <div className={columns}>
      <Picker label={tx("Player A", "นักเตะ A")} players={options} selected={a} exclude={second} onSelect={setFirst} />
      <Picker label={tx("Player B", "นักเตะ B")} players={options} selected={b} exclude={first} onSelect={setSecond} />
    </div>
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <div role="radiogroup" aria-label={tx("Comparison range", "ช่วงที่เปรียบเทียบ")} className="inline-flex rounded-md bg-muted p-1">
        {[1, 3, 5].map(n => <label key={n}
          className="cursor-pointer rounded px-2 py-1.5 has-disabled:cursor-default has-disabled:opacity-50 has-checked:bg-background has-checked:font-semibold has-checked:shadow-sm focus-within:ring-2 focus-within:ring-ring">
          <input type="radio" name="comparison-span" className="sr-only" disabled={run.gw_from + n - 1 > run.gw_to}
            checked={n === span} onChange={() => setSpan(n)} />
          {tx(n === 1 ? "1 GW" : `${n} GWs`, `${n} GW`)}
        </label>)}
      </div>
      <span className="text-muted-foreground">{tx(`From forecast GW${run.gw_from}, independent of table dates.`,
        `เริ่มที่ GW${run.gw_from} ของชุดคาดการณ์ แยกจากช่วงในตาราง`)}</span>
    </div>
    {a && b && a.code !== b.code && <Scores players={[a, b]} run={run} span={span} basis={basis} />}
  </>;
}

export function PlayerDecisionComparison({ players, selectedRun, xpBasis, venueOnly }: Props) {
  const { tx } = useLanguage();
  const [open, setOpen] = useState(false);
  return <section className="min-w-0 rounded-lg border bg-card text-card-foreground">
    <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
      className="flex w-full items-center gap-2 rounded-lg px-3 py-2.5 text-sm font-medium hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
      <Columns2 className="size-4" aria-hidden />
      {tx("Compare players", "เปรียบเทียบนักเตะ")}
      <ChevronDown className={`ml-auto size-4 ${open ? "rotate-180" : ""}`} aria-hidden />
    </button>
    {open && <div className="mx-auto max-w-3xl space-y-3 px-3 pt-1 pb-3 text-[13px] leading-5 [overflow-wrap:anywhere]">
      {venueOnly ? <p>{tx("Select both venues to compare complete gameweeks.", "เลือกทั้งเหย้าและเยือนเพื่อเปรียบเทียบเต็ม GW")}</p>
        : xpBasis === "raw" || !selectedRun ? <p>{tx("Comparison needs V3 weekly estimates for this forecast.", "ต้องมีค่ารายสัปดาห์ของ V3 จึงจะเปรียบเทียบได้")}</p>
        : <Compare key={selectedRun.run_id} players={players} run={selectedRun} basis={xpBasis} />}
    </div>}
  </section>;
}
