import { useEffect, useMemo, useState } from "react";
import { formatDisplayDateTime, useLanguage } from "@/lib/i18n";
import { useFootballDate } from "@/lib/useFootballDate";
import { Download } from "lucide-react";
import { loadCompetitiveSchedule, type CompetitiveSchedule } from "@/data/competitiveSchedule";
import { INTERNATIONAL_BREAK_SOURCE, internationalBreaksForRange } from "@/data/internationalBreaks";
import type { FixtureScheduleOverlay, TeamRecord } from "@/data/types";
import { calendarColumns, calendarFixtures, calendarRange, collapseInternationalDays, dailyCalendarColumns, footballDate, formatShortDayMonth, nextFixtureGameweek, listedClubGaps, MAX_DAILY_DAYS, leagueSlot, visibleCalendar, type CalendarFixture } from "@/lib/competitiveCalendar";
import { BUCKET_CLASSES, FDR_LEGEND, OPPONENT_LEGEND, NULL_BUCKET_CLASS, fdrBucket, type ViewMode } from "@/lib/difficulty";
import { buildOpponentStrength, opponentStrengthBucket, opponentStrengthForView, opponentStrengthLabel } from "@/lib/opponentStrength";
import { DecisionTableFullscreen } from "@/components/DecisionTableFullscreen";
import { MultiSelectFilter } from "@/components/MultiSelectFilter";
import { TeamBadge } from "@/components/Avatars";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

const stamp = (value: string) => new Date(value).toLocaleString("en-GB", { timeZone: "Europe/London", dateStyle: "medium", timeStyle: "short" });
const kickoffTime = (value: string) => new Date(value).toLocaleTimeString("en-GB", { timeZone: "Europe/London", hour: "2-digit", minute: "2-digit" });
const CUP_COLOURS = [
  { code: "UCL", name: "Champions League", classes: "bg-blue-950 text-white" },
  { code: "UEL", name: "Europa League", classes: "bg-blue-800 text-white" },
  { code: "UECL", name: "Conference League", classes: "bg-blue-600 text-white" },
  { code: "FAC", name: "FA Cup", classes: "bg-blue-300 text-blue-950" },
  { code: "LC", name: "League Cup", classes: "bg-blue-100 text-blue-950" },
] as const;
const cupColour = (competition: string) => CUP_COLOURS.find((c) => c.code === competition)?.classes ?? "bg-sky-100 text-sky-950";
const internationalClass = "bg-yellow-100 text-yellow-950 dark:bg-yellow-950 dark:text-yellow-100";
const venue = (home: boolean | null) => home === null ? "venue TBC" : home ? "H" : "A";

export function CompetitiveFixtureCalendar({ teams, schedule, fromGw, toGw }: {
  teams: TeamRecord[]; schedule: FixtureScheduleOverlay; fromGw: number; toGw: number;
}) {
  const { lang, tx } = useLanguage();
  const [data, setData] = useState<CompetitiveSchedule | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<number[]>([]);
  const [range, setRange] = useState<[string, string] | null>(null);
  const [horizon, setHorizon] = useState(toGw - fromGw + 1);
  const [colour, setColour] = useState<"opponent" | "fdr">("opponent");
  const [strengthView, setStrengthView] = useState<ViewMode>("overall");
  const [view, setView] = useState<"weekly" | "daily">("weekly");
  const [expandedBreaks, setExpandedBreaks] = useState<string[]>([]);
  useEffect(() => {
    let active = true;
    loadCompetitiveSchedule().then((value) => { if (active) setData(value); })
      .catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : "Schedule unavailable"); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);
  const season = teams[0]?.season ?? "";
  const all = useMemo(() => calendarFixtures(schedule, data, season), [schedule, data, season]);
  const today = useFootballDate();
  const nextGw = nextFixtureGameweek(schedule.teams.filter((t) => t.season === season).flatMap((t) => t.fixtures), today);
  const firstGw = nextGw ?? fromGw;
  const defaults = calendarRange(all, firstGw, firstGw + horizon - 1, today);
  const [from, to] = range ?? defaults;
  const dailyTooWide = view === "daily" && (Date.parse(to) - Date.parse(from)) / 86_400_000 + 1 > MAX_DAILY_DAYS;
  const invalidRange = !from || !to || from > to || dailyTooWide;
  const clubs = [...teams].filter((t) => !selected.length || selected.includes(t.team_code)).sort((a, b) => a.team_name.localeCompare(b.team_name));
  const eligible = range === null ? all.filter((f) => f.gw === null || (f.gw >= firstGw && f.gw < firstGw + horizon)) : all;
  const visible = visibleCalendar(view === "daily" ? all : eligible, clubs.map((t) => t.team_code), from, to);
  const globalRange = visibleCalendar(eligible, teams.map((t) => t.team_code), from, to);
  const selectedGws = new Set((range === null ? eligible.filter((f) => !f.kickoff || footballDate(f.kickoff) >= from) : globalRange.rows).filter((f) => f.gw !== null).map((f) => f.gw));
  // Once a GW is selected, keep every leg, even an undated or later DGW leg.
  // Preserve its column when the selected club has a genuine blank.
  const breaks = internationalBreaksForRange(season, from, to);
  const dailyColumns = view === "daily" && !invalidRange ? dailyCalendarColumns(visible.rows, from, to, breaks) : [];
  const columns = view === "daily" ? collapseInternationalDays(dailyColumns, expandedBreaks)
    : calendarColumns([...all.filter((f) => f.gw !== null && selectedGws.has(f.gw)), ...visible.rows.filter((f) => f.gw === null)], breaks);
  const gaps = useMemo(() => listedClubGaps(all), [all]);
  const columnWidth = view === "daily" ? 76 : 84;
  const displayed = columns.flatMap((c) => c.fixtures).filter((f) => clubs.some((t) => t.team_code === f.teamCode));
  const cells = new Map<string, CalendarFixture[]>();
  for (const column of columns) for (const f of column.fixtures) {
    const key = `${f.teamCode}:${column.key}`;
    const entries = cells.get(key) ?? [];
    entries.push(f); cells.set(key, entries);
  }
  const cellFixtures = (code: number, day: string) => cells.get(`${code}:${day}`) ?? [];
  const slotLabel = (code: number, column: typeof columns[number]) => column.key.startsWith("gw:")
    ? leagueSlot(schedule, season, code, Number(column.key.slice(3))) : null;
  const strength = useMemo(() => buildOpponentStrength(teams), [teams]);
  const legend = colour === "opponent" ? OPPONENT_LEGEND : FDR_LEGEND;
  const strengthLabel = opponentStrengthLabel(strengthView);
  const strengthDirection = strengthView === "attack" ? " (lower = weaker opponent defence)"
    : strengthView === "defense" ? " (lower = weaker opponent attack)" : "";
  const strengthContext = `${strengthLabel.toLowerCase()}${strengthDirection}`;
  const displayKickoff = (value: string) => lang === "th" ? formatDisplayDateTime(value, lang) : stamp(value) + " UK";
  const description = (f: CalendarFixture, formatKickoff = stamp) => {
    const competition = f.gw === null ? f.competition : `GW${f.gw}`;
    return `${f.opponent} (${venue(f.home)}) · ${competition} · ${f.kickoff ? formatKickoff(f.kickoff) : "Date TBC"}`;
  };
  const gapText = (f: CalendarFixture) => gaps.has(f.key) ? `${gaps.get(f.key)!.days}d listed gap` : "Gap unavailable";
  const breakControlId = (start: string) => `calendar-break-${season}-${start}`;
  const toggleBreak = (start: string) => {
    setExpandedBreaks((previous) => previous.includes(start) ? previous.filter((s) => s !== start) : [...previous, start]);
    // The first daily header replaces the collapsed header; retain keyboard focus.
    requestAnimationFrame(() => document.getElementById(breakControlId(start))?.focus());
  };
  const exportCsv = () => {
    const cell = (s: string) => `"${(/^[=+@\-\t\r]/.test(s) ? "'" + s : s).replaceAll('"', '""')}"`;
    const lines = [["Team", ...columns.map((c) => `${c.heading} · ${view === "daily" ? (c.collapsedDays ? `${c.from} – ${c.to}` : c.from) : c.label}`)], ...clubs.map((t) => [t.team_name, ...columns.map((c) => {
      const international = c.internationalBreak ? `International break | ${c.internationalBreak.from} – ${c.internationalBreak.to} | ${INTERNATIONAL_BREAK_SOURCE.url} | National-team window; not confirmed player rest` : "";
      if (view === "daily") return [international, ...cellFixtures(t.team_code, c.key).map((f) => `${description(f)} UK | ${gapText(f)} (clear calendar days between listed club fixtures, not player rest)`)].filter(Boolean).join(" | ") || "No listed club fixture; rest unconfirmed";
      if (international) return international;
      const slot = slotLabel(t.team_code, c);
      const fixtures = cellFixtures(t.team_code, c.key).map((fixture) => description(fixture)).join(" | ");
      return slot === "BGW" || slot === "UNAVAILABLE" ? slot : slot === "DGW" ? `DGW | ${fixtures}` : fixtures;
    })])];
    const url = URL.createObjectURL(new Blob(["\uFEFF" + lines.map((r) => r.map(cell).join(",")).join("\r\n")], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `club-calendar-${view}-${season}-${from}-${to}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    // Keep the blob alive until the browser has started consuming the download.
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  return <section className="space-y-3" aria-label="All-competition fixture calendar">
    <div className="rounded-lg border bg-card p-3 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div><h2 className="font-semibold">{tx("Club calendar · all competitions", "ปฏิทินโปรแกรมแข่งครบทุกถ้วย")}</h2><p className="text-xs text-muted-foreground">{season} · {view === "daily" ? tx("Every calendar day, including days without listed club games. Times are UK local.", "คอลัมน์และระยะห่างนับตามวันที่ UK ส่วนเวลาเตะในการ์ดเป็นเวลาไทย") : tx("Weekends by GW, cup fixtures between them.", "ดูง่ายๆ เรียงตาม GW พรีเมียร์ลีก คั่นด้วยบอลถ้วยยุโรปและบอลถ้วยในประเทศ")} {tx("Hover or tap a match for details.", "เอาเมาส์ชี้หรือแตะที่แมตช์เพื่อดูเวลาเตะได้ครับ")}</p></div>
        <Button variant="outline" size="sm" onClick={exportCsv} disabled={invalidRange || !columns.length}><Download className="size-3.5" /> CSV</Button>
      </div>
      <div className="flex flex-wrap gap-3 items-end text-sm">
        <ToggleGroup type="single" value={view} onValueChange={(v) => { if (v) setView(v as typeof view); }} variant="outline" size="sm" aria-label="Calendar view">
          <ToggleGroupItem value="weekly">{tx("Weekly", "รายสัปดาห์")}</ToggleGroupItem><ToggleGroupItem value="daily">{tx("Daily", "รายวัน")}</ToggleGroupItem>
        </ToggleGroup>
        <MultiSelectFilter label={tx("Team", "ทีม")} ariaLabel="Calendar teams" allLabel={tx("All teams", "ทุกทีม")} selected={selected} onChange={setSelected}
          options={[...teams].sort((a,b) => a.team_name.localeCompare(b.team_name)).map((t) => ({value: t.team_code, label: t.team_name}))} searchable searchLabel={tx("Search calendar teams", "ค้นหาทีม")} />
        <ToggleGroup type="single" value={range === null ? String(horizon) : ""} onValueChange={(v) => { if (v) { setHorizon(Number(v)); setRange(null); } }} variant="outline" size="sm" aria-label="Calendar horizon">
          {[5, 10, 15].map((n) => <ToggleGroupItem key={n} value={String(n)}>{n} GWs</ToggleGroupItem>)}
        </ToggleGroup>
        <label className="grid gap-1 text-xs text-muted-foreground">{tx("From", "ตั้งแต่วันที่")}<input aria-label="Calendar from" type="date" className="rounded border bg-background px-2 py-1.5 text-foreground" value={from} onChange={(e) => setRange([e.target.value, to])} /></label>
        <label className="grid gap-1 text-xs text-muted-foreground">{tx("To", "ถึงวันที่")}<input aria-label="Calendar to" type="date" className="rounded border bg-background px-2 py-1.5 text-foreground" value={to} onChange={(e) => setRange([from, e.target.value])} /></label>
        <Button variant="ghost" size="sm" onClick={() => { setRange(null); setHorizon(toGw - fromGw + 1); setSelected([]); setColour("opponent"); setStrengthView("overall"); setView("weekly"); setExpandedBreaks([]); }}>{tx("Reset calendar", "รีเซ็ตค่า")}</Button>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <ToggleGroup type="single" value={colour} onValueChange={(v) => { if (v) setColour(v as typeof colour); }} variant="outline" size="sm" aria-label="Calendar difficulty source">
          <ToggleGroupItem value="opponent">{tx("Opponent strength", "ความแกร่งคู่แข่ง")}</ToggleGroupItem><ToggleGroupItem value="fdr">{tx("Official FDR", "ค่า FDR ของ FPL")}</ToggleGroupItem>
        </ToggleGroup>
        {colour === "opponent" && (
          <ToggleGroup type="single" value={strengthView} onValueChange={(v) => { if (v) setStrengthView(v as ViewMode); }} variant="outline" size="sm" aria-label="Calendar opponent strength view">
            <ToggleGroupItem value="overall">{tx("Overall", "ภาพรวม")}</ToggleGroupItem>
            <ToggleGroupItem value="attack">{tx("Attack", "เกมรุก")}</ToggleGroupItem>
            <ToggleGroupItem value="defense">{tx("Defense", "เกมรับ")}</ToggleGroupItem>
          </ToggleGroup>
        )}
        {legend.map((l) => <span key={l.bucket} className={`rounded px-2 py-1 ${BUCKET_CLASSES[l.bucket]}`}>{l.label}</span>)}
        <span className="flex flex-wrap items-center gap-1" aria-label="Cup colours, darkest to lightest">
          {CUP_COLOURS.map((c) => <span key={c.code} title={c.name} className={`rounded px-2 py-1 ${c.classes}`}>{c.code}</span>)}
        </span>
        <span className={`rounded px-2 py-1 ${internationalClass}`}>{tx("International break", "เบรกทีมชาติ")}</span>
      </div>
      <p className="text-xs text-muted-foreground">{tx(`PL colours use ${colour === "opponent" ? `${strengthContext} from the selected forecast (${teams[0]?.as_of.slice(0, 10)})` : "current official FPL difficulty"}. Blue runs darkest to lightest: Champions League → Europa League → Conference League → FA Cup → League Cup. Shades identify competitions, not opponent difficulty. Yellow = international break, not confirmed player rest. A blank cell means no listed fixture.`, `นัดพรีเมียร์ลีกลงสีตาม${colour === "opponent" ? `ความแกร่งคู่แข่งจากโมเดล (${teams[0]?.as_of.slice(0, 10)})` : "ค่า FDR ของ FPL"} ส่วนโทนสีน้ำเงินบอกถ้วยที่เตะ (เข้มไปอ่อน: UCL → UEL → UECL → FA Cup → คาราบาวคัพ) และสีเหลืองคือช่วงเบรกทีมชาติ เช็กเลยว่าทีมไหนคิวชุกจนเสี่ยงโรเตชัน!`)}</p>
      {view === "daily" && <p className="text-xs text-muted-foreground">Listed gap = clear calendar days between the club’s previous and next listed games, excluding both match dates. This is not player recovery time: appearances, training, travel and national-team games are unknown. Missing cup schedules can hide games; an undated club fixture makes the gap unavailable.</p>}
      {view === "daily" && breaks.length > 0 && <p className="text-xs text-muted-foreground">International dates are folded by default. Use + Expand / − Collapse in a yellow column header to inspect individual days. Listed club games remain visible in either view.</p>}
    </div>
    {range === null && nextGw === null && <p className="text-sm text-muted-foreground">No upcoming dated Premier League fixtures in the published schedule. Choose dates to browse the retained calendar.</p>}
    {loading && <p role="status" className="text-sm text-muted-foreground">Loading retained cup and European schedules…</p>}
    {(error || (data && data.season !== season)) && <p role="alert" className="rounded border border-amber-400 bg-amber-50 p-3 text-sm text-amber-950">{error ?? `No competitive schedule for ${season}`}. Only official PL fixtures are shown; cup workload is unknown.</p>}
    {data?.season === season && <div className="rounded-lg border bg-card p-3 space-y-1.5">
      <div className="flex flex-wrap gap-1.5 text-xs">{data.competitions.map((c) => <span key={c.competition_id} className="rounded border bg-muted/40 px-2 py-1">{c.name}: {c.status === "NOT_PUBLISHED" ? tx("not yet listed", "ยังไม่ประกาศตาราง") : c.status === "AVAILABLE" ? tx(`${c.matches.length} listed matches`, `มีตารางแล้ว ${c.matches.length} นัด`) : c.status.toLowerCase()}</span>)}</div>
      <p className="text-xs text-muted-foreground">{tx("Counts above cover the retained season catalogues. Retained schedules may change; future draws and competitions outside these six sources are not covered.", "จำนวนนัดด้านบนนับจากตารางบอลถ้วยที่ประกาศอย่างเป็นทางการแล้ว (รอบถัดไปที่ยังไม่จับสลากจะยังไม่แสดง)")} {teams.filter((t) => !data.verified_team_codes.includes(t.team_code)).length > 0 && tx("Some clubs lack verified SDP identity; their cup schedule is unavailable.", "บางทีมยังไม่มีข้อมูลรหัส SDP สำหรับตารางบอลถ้วย")}</p>
    </div>}
    {invalidRange ? <p role="alert" className="rounded-lg border bg-card p-3 text-sm">{dailyTooWide ? tx("Daily view supports up to 366 days. Shorten the date range or use Weekly.", "มุมมองรายวันดูได้สูงสุด 366 วัน ลองบีบช่วงวันที่หรือสลับเป็นรายสัปดาห์นะครับ") : tx("Choose both dates, with the end date on or after the start date.", "กรุณาเลือกวันเริ่มต้นและวันสิ้นสุดให้ถูกต้อง")}</p> : <>
      <p className="rounded-lg border bg-card px-3 py-2 text-xs text-muted-foreground">{tx(`${clubs.length} clubs · ${view === "daily" ? `${dailyColumns.length} days · ${columns.length} columns` : `${columns.length} periods`} · ${new Set(displayed.map((r) => r.key.slice(0, r.key.lastIndexOf(":")))).size} listed fixtures. ${view === "daily" ? "Only games on the selected dates are shown; DGW legs keep their official GW. Empty days are not BGWs. Use Weekly for the complete GW/BGW view." : "Weekend columns include all official GW legs, including weekday games. DGW = multiple PL fixtures; BGW = no PL fixture in the published schedule."} Missing schedules stay unavailable.`, `แสดง ${clubs.length} สโมสร · ${view === "daily" ? `${dailyColumns.length} วัน (${columns.length} คอลัมน์)` : `${columns.length} ช่วงการแข่งขัน`} · รวม ${new Set(displayed.map((r) => r.key.slice(0, r.key.lastIndexOf(":")))).size} แมตช์ที่มีตารางเตะแล้ว (${view === "daily" ? "แสดงตามวันแข่งจริง ช่องว่างคือวันที่ไม่มีคิวเตะ ไม่ใช่ BGW" : "DGW = เตะพรีเมียร์ลีก 2 นัดใน GW เดียว, BGW = ไม่มีโปรแกรมพรีเมียร์ลีกใน GW นั้น"})`)}</p>
      <DecisionTableFullscreen
        label={tx("Club calendar table", "ปฏิทินโปรแกรมแข่งครบทุกถ้วย")}
        captureContext={tx(
          `${season} · All competitions · ${view} · ${from} to ${to} · ${clubs.length} clubs · ${colour === "opponent" ? strengthContext : "Official FDR"}. Blue darkest to lightest: UCL > UEL > UECL > FAC > LC (competition, not difficulty); yellow: international break. Forecast as of ${teams[0]?.as_of ?? "unavailable"}; schedule exported ${schedule.export_created_at ?? "unavailable"}. Missing cup schedules remain unknown.`,
          `${season} · ปฏิทินโปรแกรมครบทุกถ้วย (${view === "daily" ? "รายวัน" : "รายสัปดาห์"}) · ${from} ถึง ${to} · ${clubs.length} สโมสร · นัดพรีเมียร์ลีกลงสีตาม${colour === "opponent" ? "ความแกร่งคู่แข่งจากโมเดล" : "ค่า FDR ของ FPL"} · โทนสีน้ำเงิน (เข้มไปอ่อน): UCL > UEL > UECL > FA Cup > คาราบาวคัพ · สีเหลือง: เบรกทีมชาติ`,
        )}
      >
        {({isFullscreen}) => <div className={`${isFullscreen ? "min-h-0 flex-1" : "max-h-[72vh]"} overflow-auto overscroll-contain`}>
          <TooltipProvider delayDuration={200}>
            <table aria-label={view === "daily" ? "All competitions by day" : "All competitions by period"} className="table-fixed border-collapse text-xs tabular-nums" style={{width: 152 + columns.length * columnWidth}}>
              <colgroup><col style={{width:152}} />{columns.map((c) => <col key={c.key} style={{width:columnWidth}} />)}</colgroup>
              <thead className="sticky top-0 z-20 bg-muted"><tr><th scope="col" className="sticky left-0 z-30 border-b border-r bg-muted px-3 py-2 text-left">Club</th>
                {columns.map((c, index) => {
                  const window = c.internationalBreak;
                  const canToggle = view === "daily" && window && (c.collapsedDays || columns[index - 1]?.internationalBreak?.from !== window.from);
                  // Weekly GW and cup columns add a compact D-MMM date line under the label so the
                  // calendar date of each gameweek is visible at a glance. Daily columns already
                  // show the day & month in c.label, and international labels carry their own dates.
                  const weeklyDate = view === "weekly" && (c.key.startsWith("gw:") || c.key.startsWith("cups:"))
                    ? formatShortDayMonth(c.from)
                    : null;
                  const heading = <><span className={`block text-[10px] text-muted-foreground ${view === "daily" ? "leading-tight" : ""}`}>{c.heading}</span><span className={`block leading-tight ${view === "daily" ? "text-[10px]" : "text-[11px]"}`}>{c.label}</span>{weeklyDate != null && <span className="block text-[10px] leading-tight font-normal text-muted-foreground tabular-nums">{weeklyDate}</span>}</>;
                  return <th key={c.key} scope="col" title={`${c.from} – ${c.to} · UK dates${window ? " · International break" : ""}`} className={`border-b border-r px-1 text-center font-medium ${view === "daily" ? "py-1" : "py-2"} ${window ? internationalClass : view === "weekly" && c.heading !== "Weekend" ? "bg-sky-50 text-sky-950 dark:bg-sky-950 dark:text-sky-100" : ""}`}>
                    {canToggle && window ? <button type="button" id={breakControlId(window.from)} aria-expanded={!c.collapsedDays} aria-label={`${c.collapsedDays ? "Expand" : "Collapse"} international break ${window.from} to ${window.to}`} onClick={() => toggleBreak(window.from)} className="min-h-11 w-full rounded focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring">
                      {heading}<span className="mt-0.5 block text-[9px] font-semibold">{c.collapsedDays ? "+ Expand" : "− Collapse"}</span>
                    </button> : <>{heading}{view === "daily" && window && <span className="text-[9px]">INT</span>}</>}
                  </th>;
                })}</tr></thead>
              <tbody>{clubs.map((t) => <tr key={t.team_code}><th scope="row" className="sticky left-0 z-10 border-b border-r bg-card px-3 py-1.5 text-left font-medium"><span className="flex items-center gap-2 whitespace-nowrap"><TeamBadge teamCode={t.team_code} shortName={t.short_name} size="sm" />{t.team_name}</span></th>
                {columns.map((c) => <td key={c.key} className={`border-b border-r p-0.5 align-middle text-center ${c.internationalBreak ? internationalClass : view === "daily" && (c.heading === "Sat" || c.heading === "Sun") ? "bg-muted/25" : ""}`}>
                  {c.internationalBreak && <Tooltip><TooltipTrigger asChild><button type="button" className={`w-full rounded px-1 text-[10px] font-medium ${view === "daily" ? "py-0.5" : "py-2"}`} aria-label={`${t.team_name}: International break · ${c.label}`}>{view === "daily" && !c.collapsedDays ? "INT" : "INT break"}</button></TooltipTrigger><TooltipContent className="block max-w-72 space-y-1 p-3 text-xs"><p className="font-semibold">International break · {c.internationalBreak.label}</p><p>{c.internationalBreak.from} – {c.internationalBreak.to} · {INTERNATIONAL_BREAK_SOURCE.name}</p>{c.collapsedDays && <p>{c.collapsedDays} selected calendar {c.collapsedDays === 1 ? "day" : "days"} folded into this column. Expand using its header.</p>}<p>National-team window; individual call-ups, appearances and rest are not established. Club fixtures remain as listed.</p></TooltipContent></Tooltip>}
                  {view === "daily" && !c.internationalBreak && !cellFixtures(t.team_code, c.key).length && <span title="No listed club fixture; player rest is unconfirmed" className="text-muted-foreground/50">—</span>}
                  {slotLabel(t.team_code, c) === "BGW" && <span title="No Premier League fixture assigned in the current published schedule; subsequent amendments may change this." className="block rounded border border-dashed px-1 py-2 font-medium text-muted-foreground">BGW<span className="block text-[9px] font-normal">No PL fixture</span></span>}
                  {slotLabel(t.team_code, c) === "UNAVAILABLE" && <span className="text-[10px] text-muted-foreground">Unavailable</span>}
                  {slotLabel(t.team_code, c) === "DGW" && <span className="mb-0.5 block rounded bg-blue-50 text-[9px] font-semibold text-blue-800 dark:bg-blue-950 dark:text-blue-200">DGW · {cellFixtures(t.team_code, c.key).length} fixtures</span>}
                  {cellFixtures(t.team_code, c.key).map((f) => {
                  const opponent = strength.get(f.opponentCode ?? -1);
                  const value = colour === "fdr" ? f.fdr : opponentStrengthForView(opponent, strengthView);
                  const bucket = colour === "fdr" ? fdrBucket(value ?? null) : opponentStrengthBucket(value);
                  return <Tooltip key={f.key}><TooltipTrigger asChild><button type="button" className={`block w-full rounded-sm px-1 leading-tight ${view === "daily" ? "py-0.5" : "py-1"} ${f.gw === null ? cupColour(f.competition) : bucket ? BUCKET_CLASSES[bucket] : NULL_BUCKET_CLASS}`} aria-label={t.team_name + ": " + description(f, lang === "th" ? displayKickoff : stamp)}><span className="block font-semibold">{f.opponent} <span className="font-normal">({venue(f.home)})</span></span>{c.collapsedDays && f.kickoff && <span className="block text-[9px]">{new Date(f.kickoff).toLocaleDateString("en-GB", { timeZone: "Europe/London", day: "numeric", month: "short" })}</span>}<span className="block text-[10px]">{f.gw === null ? f.competition : `GW${f.gw}`}{view === "daily" && f.kickoff ? ` · ${lang === "th" ? displayKickoff(f.kickoff) : kickoffTime(f.kickoff)}` : ""}</span>{view === "daily" && <><span className="block text-[9px]">{gapText(f)}</span>{f.gw !== null && leagueSlot(schedule, season, f.teamCode, f.gw) === "DGW" && <span className="block text-[9px] font-semibold">DGW</span>}</>}</button></TooltipTrigger>
                    <TooltipContent side="top" className="block max-w-72 space-y-1 p-3 text-xs">
                      <p className="font-semibold">{t.team_name} · {f.opponentName} ({venue(f.home)})</p>
                      <p>{f.competitionName}{f.gw !== null ? ` · GW${f.gw}` : ""}</p>
                      <p>{f.kickoff ? displayKickoff(f.kickoff) : "Date/time TBC"} · {f.status}</p>
                      {view === "daily" && <p>{gapText(f)}{gaps.has(f.key) ? ` since ${stamp(gaps.get(f.key)!.previousKickoff)} UK. Counts clear dates between listed club games; not confirmed player rest.` : ": no previous dated game, or an undated club fixture remains."}</p>}
                      {f.gw !== null && <>
                        <p>{colour === "fdr" ? "Official FDR" : strengthLabel}: {value == null ? "Unavailable" : value.toFixed(1)}</p>
                        {colour === "opponent" && opponent?.index != null && (
                          <p>Opponent strength {opponent.index.toFixed(0)} · Atk {opponent.attackStrength?.toFixed(0) ?? "—"} / Def {opponent.defenceStrength?.toFixed(0) ?? "—"}</p>
                        )}
                      </>}
                      <p>{f.source} {f.source === "FPL" ? "schedule export" : "source version"}: {stamp(f.knownAt)} UK</p>
                    </TooltipContent>
                  </Tooltip>;
                })}</td>)}</tr>)}</tbody>
            </table>
          </TooltipProvider>
          {!columns.length && <p className="p-6 text-sm text-muted-foreground">No listed fixtures in this range. Check schedule coverage above.</p>}
        </div>}
      </DecisionTableFullscreen>
    </>}
    {visible.undated.length > 0 && <details className="rounded-lg border bg-card p-3 text-sm"><summary>{tx(`Date/time to be confirmed · ${visible.undated.length} club entries (not assigned to a day)`, `รอยืนยันวันและเวลาเตะ · ${visible.undated.length} รายการ`)}</summary><ul className="mt-2 text-xs space-y-1">{visible.undated.map((f) => <li key={f.key}>{teams.find((t) => t.team_code === f.teamCode)?.team_name}: {description(f)}</li>)}</ul></details>}
    <details className="rounded-lg border bg-card p-3 text-xs text-muted-foreground"><summary className="cursor-pointer font-medium text-foreground">{tx("Sources & schedule coverage", "แหล่งข้อมูลและความครอบคลุมของตารางแข่ง")}</summary><p className="mt-2">FPL schedule exported {stamp(schedule.export_created_at)} UK. This calendar is separate from immutable prediction vintages and does not change xP, optimizer inputs or player minutes.</p>
      <p className="mt-2">International breaks: {season === "2026-27" ? <><a href={INTERNATIONAL_BREAK_SOURCE.url} target="_blank" rel="noreferrer" className="underline">{INTERNATIONAL_BREAK_SOURCE.name}</a>, published {INTERNATIONAL_BREAK_SOURCE.publishedOn}; verified {stamp(INTERNATIONAL_BREAK_SOURCE.verifiedAt)} UK. Yellow covers each published window: one column in Weekly, expandable dates in Daily. Dates are not inferred from missing fixtures; no individual national-team participation is captured here.</> : "No verified international calendar retained for this season."}</p>
      {data?.season === season && <><p>SDP calendar exported {stamp(data.as_of)} UK. Source timestamps below are the retained payload version times; unchanged captures do not advance them. Coverage is the provider’s listed schedule, not proof that all future rounds are known.</p>{data.competitions.map((c) => <div className="mt-2" key={c.competition_id}><strong>{c.name}</strong> · {c.status}{c.issues.length ? ` · ${c.issues.join(", ")}` : ""}<ul>{c.sources.map((s) => <li key={s.payload_id}>{stamp(s.known_at)} UK · SHA256 <code className="break-all">{s.sha256}</code></li>)}</ul></div>)}</>}
    </details>
  </section>;
}
