import { useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUpRight, ShieldCheck, Target } from "lucide-react";
import { Button } from "@/components/ui/button";
import { TeamBadge } from "@/components/Avatars";
import { loadFixtureMatrix, loadSummary, type FixtureMatrixData } from "@/data/load";
import { loadSdpStats, type SdpStatsData } from "@/data/sdpStats";
import { buildMatchPreviews, type MatchPreview } from "@/lib/matchPreview";
import { buildGwBriefing } from "@/lib/gwBriefing";
import { nextFixtureGameweek } from "@/lib/competitiveCalendar";
import { useLanguage } from "@/lib/i18n";
import { useFootballDate } from "@/lib/useFootballDate";
import { ShareBriefing } from "@/components/ShareBriefing";

type Language = "en" | "th";
type PageState = { status: "loading" } | { status: "unavailable" } | { status: "ready"; data: FixtureMatrixData; latestRun: string | null };
type StatsState = { status: "loading" | "unavailable" } | { status: "ready"; data: SdpStatsData };
const fieldClass = "min-h-11 max-w-full rounded-lg border bg-background px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2";
const utc = (value: string) => Number.isFinite(Date.parse(value)) ? `${new Date(value).toISOString().slice(0, 16).replace("T", " ")} UTC` : "Unavailable";
const goal = (value: number | null) => value !== null && Number.isFinite(value) && value >= 0 ? value.toFixed(2) : "—";
const chance = (value: number | null) => value !== null && Number.isFinite(value) && value >= 0 && value <= 1 ? `${(value * 100).toFixed(1)}%` : "—";


function MatchOutlook({ match }: { match: MatchPreview }) {
  const { tx } = useLanguage();
  return <article aria-label={`${match.home.team.team_name} v ${match.away.team.team_name}`} className="comet-glass min-w-0 rounded-2xl border p-3 shadow-sm">
    <div className="mb-3 flex items-start justify-between gap-2 text-xs text-muted-foreground"><span className="font-medium">GW{match.gw}</span><time className="text-right" dateTime={match.kickoff_time ?? undefined}>{match.kickoff_time ? <><span className="block">{utc(match.kickoff_time).slice(0, 10)}</span><span className="block">{utc(match.kickoff_time).slice(11)}</span></> : tx("Kickoff to be confirmed", "รอยืนยันเวลาเตะ")}</time></div>
    <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-1">
      {[match.home, match.away].map((side, index) => <div key={side.team.team_code} className={`row-start-1 min-w-0 text-center ${index === 0 ? "col-start-1" : "col-start-3"}`}>
        <div className="mb-2 flex flex-col items-center gap-1"><TeamBadge teamCode={side.team.team_code} shortName={side.team.short_name} size="md" /><span className="text-[10px] font-semibold tracking-wide text-muted-foreground">{index ? tx("AWAY", "ทีมเยือน") : tx("HOME", "เจ้าบ้าน")}</span></div>
        <h3 className="flex min-h-8 items-center justify-center text-xs font-semibold leading-4">{side.team.team_name}</h3>
        <div className="mt-2 tabular-nums" role="group" aria-label={`${side.team.team_name} goal outlook`}>
          <p className="text-2xl font-semibold leading-none tracking-tight"><span className="sr-only">Expected goals: </span><span>{goal(side.forecast.lambda_for)}</span></p>
          <p className="mt-1 text-[11px] font-normal text-muted-foreground">xG</p>
        </div>
      </div>)}
      <span className="col-start-2 row-start-1 text-[10px] font-medium text-muted-foreground">vs</span>
    </div>
    <div className="mt-3 rounded-lg bg-emerald-50 px-2 py-2 text-center dark:bg-emerald-950/30">
      <p className="text-xs text-emerald-900 dark:text-emerald-200">{tx("%CS (Clean sheet)", "โอกาสคลีนชีต (%CS)")}</p>
      <div className="mt-1 grid grid-cols-2 gap-4 text-sm font-semibold tabular-nums"><span>{chance(match.home.forecast.probability_clean_sheet)}</span><span>{chance(match.away.forecast.probability_clean_sheet)}</span></div>
    </div>
  </article>;
}

export function GwAnalysisPage() {
  const { tx } = useLanguage();
  const today = useFootballDate();
  const [state, setState] = useState<PageState>({ status: "loading" });
  const [stats, setStats] = useState<StatsState>({ status: "loading" });
  const [runId, setRunId] = useState<string | null>(null);
  const [gw, setGw] = useState<number | null>(null);
  const [language, setLanguage] = useState<Language>("th");
  useEffect(() => {
    let active = true;
    Promise.all([loadFixtureMatrix(), loadSummary().catch(() => null)]).then(([data, summary]) => {
      if (active) setState({ status: "ready", data, latestRun: summary?.latest_run?.run_id ?? null });
    }).catch(() => { if (active) setState({ status: "unavailable" }); });
    loadSdpStats().then(data => { if (active) setStats({ status: "ready", data }); }).catch(() => { if (active) setStats({ status: "unavailable" }); });
    return () => { active = false; };
  }, []);
  const teams = useMemo(() => state.status === "ready" ? state.data.teams : [], [state]);
  const runs = [...new Map(teams.map(team => [team.run_id, { id: team.run_id, season: team.season, asOf: team.as_of }])).values()]
    .sort((a, b) => Date.parse(b.asOf) - Date.parse(a.asOf) || a.id.localeCompare(b.id));
  const defaultRun = state.status === "ready" && runs.some(run => run.id === state.latestRun) ? state.latestRun : runs[0]?.id;
  const selectedRun = runs.some(run => run.id === runId) ? runId : defaultRun;
  const runTeams = useMemo(() => teams.filter(team => team.run_id === selectedRun), [teams, selectedRun]);
  const built = useMemo(() => buildMatchPreviews(runTeams), [runTeams]);
  const gameweeks = [...new Set(runTeams.flatMap(team => team.fixtures.map(fixture => fixture.gw)))].filter(value => Number.isInteger(value) && value >= 1 && value <= 38).sort((a, b) => a - b);
  const selectedSeason = runTeams[0]?.season;
  const scheduleTeams = state.status === "ready" ? state.data.schedule.teams.filter(team => team.season === selectedSeason) : [];
  const nextGw = nextFixtureGameweek(scheduleTeams.flatMap(team => team.fixtures), today);
  const defaultGw = selectedRun !== defaultRun ? gameweeks[0] : nextGw;
  const options = [...new Set([...gameweeks, ...(nextGw === null ? [] : [nextGw])])].sort((a, b) => a - b);
  const selectedGw = gw != null && options.includes(gw) ? gw : defaultGw;
  const matches = built.matches.filter(match => match.gw === selectedGw);
  const expectedFixtureIds = scheduleTeams.length ? [...new Set(scheduleTeams.flatMap(team => team.fixtures.filter(fixture => fixture.gw === selectedGw).map(fixture => fixture.fixture)))].sort((a, b) => a - b) : undefined;
  const briefing = selectedGw == null || !gameweeks.includes(selectedGw) ? null : buildGwBriefing({ matches, gw: selectedGw, language, stats: stats.status === "ready" ? stats.data : null,
    exportCreatedAt: state.status === "ready" ? state.data.manifest?.source.export_created_at ?? state.data.schedule.export_created_at : null, expectedFixtureIds });
  const sharedText = briefing?.text ? `${selectedRun?.startsWith("DEMO-") ? "DEMO · Synthetic preview only. Not current football forecasts.\n\n" : ""}${briefing.text}` : "";
  const sides = matches.flatMap(match => [match.home, match.away]);
  const attack = [...sides].filter(side => side.forecast.lambda_for !== null).sort((a, b) => b.forecast.lambda_for! - a.forecast.lambda_for!)[0];
  const defence = [...sides].filter(side => side.forecast.probability_clean_sheet !== null).sort((a, b) => b.forecast.probability_clean_sheet! - a.forecast.probability_clean_sheet!)[0];

  return <div className="mx-auto w-full max-w-7xl space-y-6 p-4 pb-12 lg:p-6">
    <header className="comet-hero relative overflow-hidden rounded-2xl border p-5 text-foreground sm:p-7">
      <div className="flex flex-wrap items-start justify-between gap-5">
        <div className="max-w-xl"><p className="mb-3 text-xs font-semibold uppercase tracking-[0.2em] text-sidebar-accent-foreground">{tx("The Comet · matchweek outlook", "The Comet · ส่องแนวโน้มก่อนเตะ")}</p><h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">{tx("Score Prediction", "คาดการณ์สกอร์รายคู่")}</h1><p className="mt-3 text-sm leading-relaxed text-muted-foreground">{tx("The games, the goal outlook, and a take you can share. A little context before you pick your XI.", "เช็กโอกาสยิง (xG) และลุ้นคลีนชีต (%CS) ครบทุกคู่ในวีคนี้ พร้อมบทสรุปสำเร็จรูปให้ก๊อปไปคุยต่อในกรุ๊ปหรือโพสต์ลงเพจได้ทันที")}</p></div>
        {selectedGw != null && <div className="rounded-xl border border-border px-5 py-3"><p className="text-xs text-muted-foreground">{selectedSeason}</p><p className="mt-1 text-3xl font-semibold tracking-tight">GW{selectedGw}</p></div>}
      </div>
      <a href="#matchweek-analysis" onClick={event => { event.preventDefault(); document.getElementById("matchweek-analysis")?.scrollIntoView({ block: "start" }); }} className="mt-5 inline-flex min-h-11 items-center gap-2 rounded-lg bg-secondary/70 px-4 text-sm font-medium hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2">{tx("Read & share the briefing", "เลื่อนลงไปก๊อปบทสรุปพร้อมแชร์")}<ArrowDown className="size-4" aria-hidden="true" /></a>
    </header>
    {selectedRun?.startsWith("DEMO-") && <p role="note" className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950 dark:bg-amber-950 dark:text-amber-100">DEMO · Synthetic preview data. These are not current football forecasts.</p>}
    {state.status === "loading" ? <p role="status" className="rounded-xl border p-6 text-sm text-muted-foreground">{tx("Loading the matchweek outlook…", "กำลังดึงตัวเลขคาดการณ์รายคู่ รอแป๊บนะครับ…")}</p> : state.status === "unavailable" ? <div role="status" className="rounded-xl border border-dashed p-6"><h2 className="font-semibold">{tx("This matchweek is not available yet", "ยังไม่มีข้อมูลคาดการณ์ของวีคนี้")}</h2><p className="mt-2 text-sm text-muted-foreground">{tx("The forecast could not be loaded. Please try again later.", "โหลดตัวเลขคาดการณ์ไม่สำเร็จ ลองรีเฟรชใหม่อีกทีนะครับ")}</p></div> : <>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-wrap items-end gap-4"><label className="flex flex-col gap-1.5 text-xs font-medium">{tx("Gameweek", "เลือก Gameweek")}<select className={fieldClass} value={selectedGw ?? ""} disabled={!options.length} onChange={event => setGw(Number(event.target.value))}>{selectedGw == null && <option value="">{tx("No upcoming dated fixtures", "ยังไม่มีโปรแกรมที่ระบุวันเตะ")}</option>}{options.map(value => <option key={value} value={value}>GW{value}{gameweeks.includes(value) ? "" : tx(" (forecast unavailable)", " (ยังไม่มีตัวเลขโมเดล)")}</option>)}</select></label><p className="pb-3 text-xs text-muted-foreground">{tx("Forecast dated", "คำนวณเมื่อ")} {utc(runTeams[0]?.as_of ?? "")}</p></div>
        <div className="flex gap-1 rounded-lg border p-1" role="group" aria-label={tx("Post language", "ภาษาของบทสรุปที่จะก๊อปแชร์")}>{(["th", "en"] as const).map(value => <Button key={value} className="min-h-11 px-4" variant={language === value ? "secondary" : "ghost"} aria-pressed={language === value} onClick={() => setLanguage(value)}>{value === "th" ? "ไทย" : "English"}</Button>)}</div>
      </div>
      {matches.length > 0 && <div className="grid gap-3 sm:grid-cols-3">
        <section className="rounded-xl border bg-card p-4"><p className="text-xs font-medium text-muted-foreground">{tx("Games in this view", "จำนวนคู่ในสัปดาห์นี้")}</p><p className="mt-2 text-2xl font-semibold tabular-nums">{matches.length}{expectedFixtureIds && <span className="text-sm font-normal text-muted-foreground"> / {expectedFixtureIds.length} {tx("scheduled", "คู่ตามตาราง")}</span>}</p><p className="mt-1 text-xs text-muted-foreground">{selectedSeason} · GW{selectedGw}</p></section>
        <section className="rounded-xl border bg-amber-50/50 p-4 dark:bg-amber-950/20"><p className="flex items-center gap-2 text-xs font-medium text-amber-950 dark:text-amber-200"><Target className="size-4" aria-hidden="true" />{tx("Highest goal estimate", "ทีมเต็งยิงเยอะสุดวีคนี้")}</p><p className="mt-2 text-xl font-semibold">{attack?.team.team_name ?? tx("Unavailable", "ไม่มีข้อมูล")}</p><p className="mt-1 text-sm text-muted-foreground">{attack ? tx(`${goal(attack.forecast.lambda_for)} expected goals · ${attack.forecast.was_home ? "home" : "away"} vs ${attack.forecast.opponent_short_name}`, `คาดการณ์ ${goal(attack.forecast.lambda_for)} ประตู · ${attack.forecast.was_home ? "เปิดบ้านเจอ" : "บุกเยือน"} ${attack.forecast.opponent_short_name}`) : tx("No measured estimate", "ยังไม่มีตัวเลข")}</p></section>
        <section className="rounded-xl border bg-emerald-50/50 p-4 dark:bg-emerald-950/20"><p className="flex items-center gap-2 text-xs font-medium text-emerald-950 dark:text-emerald-200"><ShieldCheck className="size-4" aria-hidden="true" />{tx("Highest clean-sheet chance", "ทีมเต็งคลีนชีตสูงสุด")}</p><p className="mt-2 text-xl font-semibold">{defence?.team.team_name ?? tx("Unavailable", "ไม่มีข้อมูล")}</p><p className="mt-1 text-sm text-muted-foreground">{defence ? tx(`${chance(defence.forecast.probability_clean_sheet)} · ${defence.forecast.was_home ? "home" : "away"} vs ${defence.forecast.opponent_short_name}`, `โอกาส ${chance(defence.forecast.probability_clean_sheet)} · ${defence.forecast.was_home ? "เปิดบ้านเจอ" : "บุกเยือน"} ${defence.forecast.opponent_short_name}`) : tx("No measured estimate", "ยังไม่มีตัวเลข")}</p></section>
      </div>}
      <section aria-labelledby="fixtures-heading" className="@container"><div className="mb-2 flex flex-wrap items-baseline justify-between gap-2"><h2 id="fixtures-heading" className="text-xl font-semibold tracking-tight">{tx("The fixture outlook", "เจาะแนวโน้มรายคู่")}</h2><a href="#fixtures" className="inline-flex min-h-11 items-center gap-1 text-sm font-medium underline-offset-4 hover:underline">{tx("Fixture calendar", "ไปหน้าตารางโปรแกรมเต็ม")}<ArrowUpRight className="size-4" aria-hidden="true" /></a></div><p className="mb-3 text-sm text-muted-foreground">{tx("Model expected goals (xG) and team clean-sheet probabilities (%CS) for each match — no rounded scoreline picks.", "แสดงค่าเฉลี่ยประตูที่คาดว่าจะยิงได้ (xG) และโอกาสเก็บคลีนชีต (%CS) ของแต่ละทีมตรงจากโมเดล — ไม่ปัดเศษเดาสกอร์มั่วๆ ให้เสียทรง")}</p><div className="grid grid-cols-1 gap-3 @min-[440px]:grid-cols-2 @min-[700px]:grid-cols-3 @min-[960px]:grid-cols-5">{matches.map(match => <MatchOutlook key={match.fixture} match={match} />)}</div>{!matches.length && <p className="rounded-xl border border-dashed p-6 text-sm text-muted-foreground">{tx("No complete match forecasts are available for this gameweek.", "ยังไม่มีตัวเลขคาดการณ์ครบคู่สำหรับ GW นี้")}</p>}</section>
      {stats.status === "unavailable" && <p className="text-sm text-muted-foreground">{tx("Recent team statistics are unavailable. The briefing still includes the published goal outlook.", "ยังไม่มีสถิติฟอร์มล่าสุดของทีม แต่ข้อความสรุปด้านล่างยังมีตัวเลข xG และ %CS ให้ครบครับ")}</p>}
      {stats.status === "loading" ? <p role="status" className="rounded-xl border p-4 text-sm text-muted-foreground">{tx("Loading team statistics for the briefing… Sharing will be ready when this finishes.", "กำลังดึงสถิติทีมมาประกอบบทสรุป รอแป๊บเดียวเดี๋ยวก๊อปแชร์ได้เลย…")}</p> : sharedText && <ShareBriefing key={`${selectedRun}/${selectedGw}/${language}/${sharedText}`} text={sharedText} language={language} />}
      <details className="rounded-xl border bg-muted/20 p-4 text-xs text-muted-foreground"><summary className="min-h-6 cursor-pointer font-medium focus-visible:outline-2">{tx("Sources & how to read this", "ที่มาตัวเลข & วิธีอ่านให้แม่น")}</summary><div className="mt-4 space-y-3 break-words leading-relaxed"><p>{tx("Goal estimates are averages, not scoreline picks or guaranteed outcomes. Clean-sheet chances are team probabilities, not an individual player's chance of earning clean-sheet points. Availability is not folded into these estimates.", "ตัวเลข xG คือค่าเฉลี่ยประตูที่โมเดลมองไว้ ไม่ใช่การฟันธงสกอร์เป๊ะๆ ส่วน %CS คือโอกาสที่ทั้งทีมจะไม่เสียประตู (กองหลังแต่ละคนต้องลงอย่างน้อย 60 นาทีถึงจะได้แต้มคลีนชีตจริงนะ)")}</p><label className="flex max-w-xl flex-col gap-1.5 font-medium">{tx("Forecast record", "เลือกรอบคำนวณโมเดล")}<select className={fieldClass} value={selectedRun ?? ""} onChange={event => { setRunId(event.target.value); setGw(null); }}>{!runs.length && <option value="">{tx("Unavailable", "ไม่มีข้อมูล")}</option>}{runs.map(run => <option key={run.id} value={run.id}>{run.season} · {utc(run.asOf)} · {run.id.slice(0, 10)}</option>)}</select></label><p>{tx("Record:", "รหัสรอบ:")} {selectedRun ?? tx("Unavailable", "ไม่มีข้อมูล")}. {tx("A selected GW may be historical; selection does not establish that it is the next deadline.", "สามารถย้อนดู GW เก่าๆ ได้ตามรอบโมเดลที่เลือก")}</p><p>{tx("Observed statistics updated:", "อัปเดตสถิติแข่งจริงล่าสุด:")} {stats.status === "ready" ? utc(stats.data.as_of) : tx("Unavailable", "ไม่มีข้อมูล")}.</p><p>{briefing?.coverage}</p>{briefing?.warnings.map(warning => <p key={warning}>{warning}</p>)}{!!built.rejected.length && <p>{built.rejected.length} match(es) omitted because their published sides could not be reconciled.</p>}<p>{tx("The current schedule identifies coverage gaps; it does not replace saved forecasts. AI-authored editorial analysis is not connected. The copyable briefing contains published facts only.", "บทสรุปด้านบนสร้างจากตัวเลขจริงของโมเดลล้วนๆ ไม่ได้ใช้ AI แต่งเนื้อหาเพิ่ม เอาไปโพสต์อ้างอิงได้สบายใจครับ")}</p></div></details>
    </>}
  </div>;
}
