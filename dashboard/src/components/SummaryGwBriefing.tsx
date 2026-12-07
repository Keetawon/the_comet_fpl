import { useEffect, useId, useMemo, useState } from "react";
import { ChevronDown, MessageSquareText } from "lucide-react";
import { loadPlayerActuals, loadPlayerProvisionalActuals } from "@/data/load";
import { loadNewsFeed, type PublicNewsFeed } from "@/data/newsFeed";
import { loadRestSummary, type RestSummary } from "@/data/restSummary";
import type { FixtureScheduleOverlay, PlayerObservedActualsRecord, PlayerRecord, TeamRecord } from "@/data/types";
import { mergePlayerActualRecords } from "@/lib/playerActuals";
import { buildSummaryBriefing, type BriefingLanguage } from "@/lib/summaryBriefing";
import { useLanguage } from "@/lib/i18n";
import { ShareBriefing } from "./ShareBriefing";
import { Button } from "./ui/button";

interface Props {
  teams: TeamRecord[];
  players: PlayerRecord[];
  schedule: FixtureScheduleOverlay;
  run: { run_id: string; season: string };
  gw: number | null;
}
type Reports = { status: "loading" } | { status: "ready"; news: PublicNewsFeed | null; rest: RestSummary | null; actuals: PlayerObservedActualsRecord[] | null };

/** Load public context and points history only when requested. No SDP bundle or AI request. */
export function SummaryGwBriefing(props: Props) {
  const { lang, tx } = useLanguage();
  const [opened, setOpened] = useState(false);
  const contentId = useId();
  return <section className="comet-glass min-w-0 rounded-2xl border px-3 sm:px-4">
    <Button variant="ghost" className="min-h-11 w-full justify-between gap-2 whitespace-normal px-0 text-left" aria-expanded={opened} aria-controls={contentId} disabled={props.gw === null} onClick={() => setOpened(value => !value)}>
      <span className="flex items-center gap-2">
        <MessageSquareText className="size-4 shrink-0" aria-hidden="true" />
        <span>{opened ? tx("Hide GW briefing", "ซ่อนโพยสรุป GW") : tx("Copy GW briefing (LINE / Facebook)", "สร้างโพยข้อความสรุป GW ไปแชร์ (LINE / FB)")}</span>
      </span>
      <ChevronDown className={`size-4 shrink-0 text-muted-foreground transition-transform ${opened ? "rotate-180" : ""}`} aria-hidden="true" />
    </Button>
    <div id={contentId} hidden={!opened} className="space-y-3 pb-3">
      {opened && props.gw !== null && <LoadedBriefing key={props.run.run_id + "/" + props.run.season + "/" + props.gw} {...props} gw={props.gw} language={lang} />}
    </div>
  </section>;
}

function LoadedBriefing({ language, ...props }: Props & { gw: number; language: BriefingLanguage }) {
  const { teams, players, schedule, run, gw } = props;
  const [reports, setReports] = useState<Reports>({ status: "loading" });
  const [revision, setRevision] = useState(0);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    let active = true;
    Promise.all([
      loadNewsFeed().catch(() => null), loadRestSummary().catch(() => null),
      loadPlayerActuals().catch(() => null), loadPlayerProvisionalActuals().catch(() => null),
    ]).then(([news, rest, finalized, provisional]) => {
      if (!active) return;
      let actuals: PlayerObservedActualsRecord[] | null = null;
      if (finalized && provisional && (provisional.captured_at === null || Date.parse(provisional.captured_at) <= Date.now())) {
        try {
          // Retain only this season after the standard, identity-checked display merge.
          actuals = mergePlayerActualRecords(finalized.players.filter(row => row.season === run.season), provisional.players.filter(row => row.season === run.season));
        } catch { /* Conflicting observations withhold ranking; score/news text remains usable. */ }
      }
      setReports({ status: "ready", news, rest, actuals }); setNow(Date.now());
    });
    return () => { active = false; };
  }, [revision, run.season]);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  const briefing = useMemo(() => reports.status === "ready" ? buildSummaryBriefing({ teams, players, schedule, run, gw, ...reports, language, now }) : null,
    [teams, players, schedule, run, gw, reports, language, now]);
  const th = language === "th";
  if (reports.status === "loading") return <p role="status" className="rounded-xl border p-4 text-sm text-muted-foreground">{th ? "กำลังเตรียมข้อมูลโปรแกรม ข่าวความพร้อม และวันพักนักเตะ…" : "Preparing all fixtures, team news and rest reports…"}</p>;
  return <>
    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
      <p>{th
        ? `${briefing?.fixtures ?? 0} คู่ · มีตัวเลขคาดการณ์ ${briefing?.forecasts ?? 0} คู่${reports.news === null ? " · ยังไม่มีข่าวทีม" : ""}${reports.rest === null ? " · ยังไม่มีข้อมูลวันพัก" : ""}${reports.actuals === null ? " · ยังไม่มีอันดับตัวหลัก" : ""}`
        : <>{briefing?.fixtures ?? 0} fixtures · {briefing?.forecasts ?? 0} matching forecasts. {reports.news === null ? "News unavailable. " : ""}{reports.rest === null ? "Rest report unavailable. " : ""}{reports.actuals === null ? "Key-player ranking unavailable." : ""}</>}</p>
      <Button variant="ghost" onClick={() => { setReports({ status: "loading" }); setRevision(value => value + 1); }}>{th ? "โหลดข้อมูลใหม่" : "Refresh reports"}</Button>
    </div>
    {briefing?.text ? <ShareBriefing key={`${language}/${briefing.text}`} text={briefing.text} language={language} title={th ? `สรุป GW${props.gw} พร้อมแชร์` : `GW${props.gw} · ready to share`} />
      : <p role="status" className="rounded-xl border p-4 text-sm text-muted-foreground">{briefing?.warnings.join(" ") ?? (th ? "ยังไม่สามารถสร้างข้อความสรุปได้" : "The briefing is unavailable.")}</p>}
  </>;
}
