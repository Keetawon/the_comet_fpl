// Summary landing page: a player-first overview from the same
// read models the exploratory pages use (one SELECTED vintage -- the default architecture
// an optimizer plan references). Sections: gameweek focus, availability,
// availability watch (the reported injury/doubt overlay), top 15 next-GW players with
// separate observed midweek context, and teams to watch (schedule ease with recent form and the next
// fixtures). Every number links back to a page that exposes its primitives; headline EV
// is never compared across architectures.

import { useEffect, useMemo, useState } from "react";
import { ArrowUpRight, CalendarDays } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { InsightSummaryPanel } from "@/components/InsightSummaryPanel";
import { PlayerPhoto, TeamBadge } from "@/components/Avatars";
import { FixtureTicker } from "@/components/FixtureTicker";
import { VintageSelect } from "@/components/VintageSelect";
import { SummaryRestTable } from "@/components/SummaryRestTable";
import { SummaryGwBriefing } from "@/components/SummaryGwBriefing";
import { KeyPlayerNotice } from "@/components/KeyPlayerNotice";
import { NewsFeed } from "@/components/NewsFeed";
import { PublicationStatus } from "@/components/PublicationStatus";
import {
  loadFixtureMatrix,
  loadNextGw,
  loadPlayers,
  loadSummary,
} from "@/data/load";
import type {
  DashboardManifest,
  FixtureScheduleOverlay,
  NextGwPlan,
  PlayerRecord,
  SummaryData,
  TeamRecord,
} from "@/data/types";
import { currentAvailability, hasCurrentAvailabilityConcern } from "@/lib/availability";
import { AvailabilityBadge } from "@/components/AvailabilityBadge";
import { summaryNextGw, topNextPlayers } from "@/lib/summaryRest";
import { nextFixtureGameweek } from "@/lib/competitiveCalendar";
import { useFootballDate } from "@/lib/useFootballDate";
import { rawPlayerGameweekXp } from "@/lib/userDraft";
import { chipBucket, chipMetric } from "@/lib/fixtureChips";
import { buildOpponentStrength } from "@/lib/opponentStrength";
import {
  planDisplayLabel,
  platformPlans,
  resolvedPlanKind,
} from "@/lib/nextGw";
import { defaultVintageRunId, vintageOptions } from "@/lib/vintage";
import { compactInsightScope, publishedInsightProvenance } from "@/lib/insights";
import { formatDisplayDateTime, useLanguage } from "@/lib/i18n";
import { isHostedStatic } from "@/lib/pageAccess";

type PageState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | {
      status: "ready";
      summary: SummaryData;
      players: PlayerRecord[];
      teams: TeamRecord[];
      schedule: FixtureScheduleOverlay;
      plans: NextGwPlan[];
      manifest: DashboardManifest | null;
      runs: { run_id: string; season: string; gw_from: number; gw_to: number }[];
      defaultRunId: string;
    };

const fmt = (value: number | null | undefined, digits = 1) =>
  value == null ? "–" : value.toFixed(digits);

const price = (value: number | null) => (value == null ? "–" : `£${(value / 10).toFixed(1)}m`);

function savedCustomPlanId(): string | null {
  try {
    return window.localStorage.getItem("fpl-solved-plan");
  } catch {
    return null;
  }
}

function Card({
  title,
  children,
  className,
}: {
  title: string;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section className={`comet-glass min-w-0 rounded-2xl border p-4 sm:p-5 ${className ?? ""}`}>
      <h2 className="mb-3 text-base font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}

export function SummaryPage() {
  const { lang, tx } = useLanguage();
  const today = useFootballDate();
  const [state, setState] = useState<PageState>({ status: "loading" });
  const [runId, setRunId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([loadSummary(), loadPlayers(), loadFixtureMatrix(), loadNextGw()])
      .then(([summary, playersData, teamsData, nextGw]) => {
        if (cancelled) return;
        const seen = new Map<string, { run_id: string; season: string; gw_from: number; gw_to: number }>();
        for (const p of playersData.players) {
          const gws = p.fixtures.map((f) => f.gw);
          if (!gws.length) continue;
          const from = Math.min(...gws);
          const to = Math.max(...gws);
          const existing = seen.get(p.run_id);
          if (!existing) seen.set(p.run_id, { run_id: p.run_id, season: p.season, gw_from: from, gw_to: to });
          else
            seen.set(p.run_id, {
              ...existing,
              gw_from: Math.min(existing.gw_from, from),
              gw_to: Math.max(existing.gw_to, to),
            });
        }
        const runs =
          playersData.manifest?.runs ??
          [...seen.values()].sort((a, b) => a.run_id.localeCompare(b.run_id));
        const defaultRun = defaultVintageRunId(
          runs,
          nextGw.plans,
          summary.latest_run?.run_id ?? null,
        );
        setState({
          status: "ready",
          summary,
          players: playersData.players,
          teams: teamsData.teams,
          schedule: teamsData.schedule,
          plans: nextGw.plans,
          manifest: playersData.manifest ?? teamsData.manifest,
          runs,
          defaultRunId: defaultRun ?? runs[0]?.run_id ?? "",
        });
        setRunId(defaultRun ?? runs[0]?.run_id ?? null);
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setState({ status: "error", message: error instanceof Error ? error.message : String(error) });
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const view = useMemo(() => {
    if (state.status !== "ready") return null;
    const activeRunId = runId ?? state.defaultRunId;
    const players = state.players.filter((p) => p.run_id === activeRunId);
    const teams = state.teams.filter((t) => t.run_id === activeRunId);
    const run = state.runs.find((r) => r.run_id === activeRunId);
    if (!run || !players.length) return null;

    const gwFrom = run.gw_from;
    const gwTo = run.gw_to;
    const opponentStrength = buildOpponentStrength(teams);
    const opponentIndexOf = (code: number) => opponentStrength.get(code)?.index ?? null;

    const scheduleFixtures = state.schedule.teams.filter((team) => team.season === run.season).flatMap((team) => team.fixtures);
    const nextGw = summaryNextGw(state.summary, run, nextFixtureGameweek(scheduleFixtures, today));
    const nextFixtures = scheduleFixtures.filter((fixture) => fixture.gw === nextGw);
    const firstKickoff = nextFixtures.flatMap((fixture) => fixture.kickoff_time ? [fixture.kickoff_time] : [])
      .sort((a, b) => Date.parse(a) - Date.parse(b))[0] ?? null;
    const fixtureCount = new Set(nextFixtures.map((fixture) => fixture.fixture)).size;
    const withXp = players
      .map((player) => ({ player, next: nextGw === null ? null : rawPlayerGameweekXp(player, nextGw) }))
      .sort((a, b) => (b.next ?? -Infinity) - (a.next ?? -Infinity) || a.player.code - b.player.code);

    const topNext = topNextPlayers(players, nextGw);
    const flagged = withXp
      .filter(
        ({ player }) => hasCurrentAvailabilityConcern(player),
      )
      .slice(0, 8);

    const swingTo = Math.min(gwTo, gwFrom + 4);
    const rankedRuns = (metric: "lambda_for" | "probability_clean_sheet") => teams
      .flatMap((team) => {
        const fixtures = team.fixtures.filter(({ gw }) => gw >= gwFrom && gw <= swingTo);
        const values = fixtures.map(fixture => fixture[metric]);
        if (!values.length || !values.every((value): value is number => value != null && Number.isFinite(value))) return [];
        return [{ team, total: values.reduce((sum, value) => sum + value, 0), count: values.length }];
      })
      .sort((a, b) => b.total - a.total || a.team.team_code - b.team.team_code)
      .slice(0, 3);
    const attacking = rankedRuns("lambda_for");
    const cleanSheets = rankedRuns("probability_clean_sheet");

    return { run, players, teams, gwFrom, gwTo, nextGw, firstKickoff, fixtureCount, opponentIndexOf, topNext, flagged, swingTo, attacking, cleanSheets };
  }, [state, runId, today]);

  if (state.status === "loading") {
    return <p role="status" className="p-6 text-muted-foreground">{tx("Loading your gameweek overview…", "กำลังเตรียมสรุปภาพรวม GW นี้ให้ รอแป๊บนะครับ…")}</p>;
  }
  if (state.status === "error") {
    return (
      <div className="p-6">
        <h1 className="mb-2 text-lg font-semibold">{tx("Summary", "ภาพรวม GW นี้")}</h1>
        <p role="alert" className="max-w-xl text-sm text-destructive">{state.message}</p>
      </div>
    );
  }
  if (!view) {
    return (
      <div className="p-6">
        <h1 className="mb-2 text-lg font-semibold">{tx("Summary", "ภาพรวม GW นี้")}</h1>
        <p className="text-sm text-muted-foreground">
          {tx(
            "The gameweek overview is not available yet. Check back after the next update.",
            "ตอนนี้ยังไม่มีข้อมูลภาพรวมของ GW นี้ ลองแวะกลับมาดูใหม่หลังอัปเดตรอบถัดไปนะครับ",
          )}
        </p>
      </div>
    );
  }

  const { summary } = state;
  const first = view.players[0];
  const hosted = isHostedStatic();
  const officialPlans = hosted ? [] : platformPlans(state.plans);
  const customPlans = hosted ? [] : state.plans.filter((plan) => resolvedPlanKind(plan) === "user_custom");
  const savedCustomId = hosted ? null : savedCustomPlanId();
  const customPlan =
    customPlans.find((plan) => plan.optimizer_run_id === savedCustomId) ?? customPlans[0] ?? null;
  const visibleTopNext = view.topNext[0];
  const localInsightItems = [
    {
      id: "coverage.visible_scope",
      statement: tx(
        `${view.players.length} players and ${view.teams.length} clubs are visible for GW${view.gwFrom} through GW${view.gwTo}.`,
        `มีข้อมูลนักเตะ ${view.players.length} คน จากครบทั้ง ${view.teams.length} สโมสร สำหรับช่วง GW${view.gwFrom} ถึง GW${view.gwTo}`,
      ),
    },
    ...(visibleTopNext?.xp == null ? [] : [{
      id: "rank.visible_next_xp",
      statement: tx(
        `${visibleTopNext.player.web_name} has the highest visible GW${view.nextGw} xP at ${visibleTopNext.xp.toFixed(3)}.`,
        `${visibleTopNext.player.web_name} ยืนหนึ่งแต้มคาดการณ์ (xP) สูงสุดใน GW${view.nextGw} ที่ ${visibleTopNext.xp.toFixed(2)} แต้ม`,
      ),
    }]),
  ];
  const summaryMatchesVisible = summary.latest_run?.run_id === view.run.run_id;

  return (
    <div className="flex min-w-0 flex-col gap-4 p-4 lg:p-6">
      {state.manifest && <PublicationStatus manifestHash={state.manifest.content_sha256} freshnessOnly />}
      <header className="comet-hero flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 text-foreground sm:px-5">
        <div>
          <p className="text-xs text-muted-foreground">{view.run.season}</p>
          <h1 className="text-2xl font-semibold tracking-tight">{tx("Summary", "ภาพรวม GW นี้")}</h1>
        </div>
        <div className="space-y-1 text-sm">
          <p className="font-semibold">{view.nextGw === null ? tx("Next GW not covered", "ยังไม่มีตัวเลข GW ถัดไปในรอบนี้") : <>GW{view.nextGw} · {view.fixtureCount} {tx("fixtures", "คู่")}</>}</p>
          <p className="flex items-center gap-2 text-xs text-muted-foreground"><CalendarDays className="size-4" aria-hidden="true" />{view.firstKickoff ? <>
            {tx("First kickoff", "คู่แรกเตะ")} <time dateTime={view.firstKickoff}>{formatDisplayDateTime(view.firstKickoff, lang, { includeWeekday: true })}</time>
          </> : tx("Kickoff information unavailable", "ยังไม่ระบุเวลาเตะคู่แรก")}</p>
        </div>
      </header>
      <SummaryGwBriefing teams={view.teams} players={view.players} schedule={state.schedule} run={view.run} gw={view.nextGw} />
      <KeyPlayerNotice players={view.players} schedule={state.schedule} season={view.run.season} gw={view.nextGw} />

      <div className="grid min-w-0 items-start gap-4 xl:grid-cols-12">
        <div className="min-w-0 xl:col-span-7"><SummaryRestTable players={view.topNext} gw={view.nextGw} /></div>
        <div className="min-w-0 xl:col-span-5">
          <Card title={tx("Availability & latest team news", "เช็กตัวเจ็บและข่าวทีมล่าสุด")}>
            <h3 className="text-sm font-medium">{tx("Availability watch", "ตัวติดธง")}</h3>
            <p className="mt-1 mb-3 text-xs text-muted-foreground">{tx("Latest FPL flags, ordered by next-GW xP. Flags and published xP are shown separately.", "ธงล่าสุดจาก FPL เรียงตาม xP ของ GW ถัดไป ธงกับ xP แสดงแยกกัน")}</p>
          {view.flagged.length ? (
            <ul className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-2">
              {view.flagged.map(({ player, next }) => (
                <li key={player.code} className="space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex min-w-0 items-center gap-1.5">
                      <PlayerPhoto code={player.code} name={player.web_name} />
                      <span className="min-w-0 truncate">
                        <span className="font-medium">{player.web_name}</span>
                        <span className="ml-1 text-xs text-muted-foreground">
                          {player.team_short_name} · {player.position}
                        </span>
                      </span>
                    </span>
                    <span className="tabular-nums text-xs text-muted-foreground" title="GW xP">
                      {fmt(next)}
                    </span>
                  </div>
                  <AvailabilityBadge player={player} />
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-xs text-muted-foreground">{tx("No flagged players in the published current FPL reports.", "ตอนนี้ยังไม่มีตัวหลักติดธงเจ็บในรายงาน FPL ล่าสุด")}</p>
          )}
          {view.players.some((player) => currentAvailability(player) == null) && <details className="mt-2 text-xs text-muted-foreground">
            <summary className="cursor-pointer">{tx("Availability coverage", "ที่มาของสถานะความฟิต")}</summary>
            <p className="mt-1">{tx("Current availability is unknown for players without a published FPL report; forecast status is retained separately.", "นักเตะที่ยังไม่มีรายงานล่าสุดจาก FPL จะขึ้นว่ายังไม่ทราบสถานะ ส่วนสถานะตอนคำนวณเก็บแยกไว้")}</p>
          </details>}
          <a href="#players" className="mt-3 inline-flex min-h-11 items-center text-xs font-medium underline underline-offset-4">{tx("Check all players and statuses", "ดูนักเตะและสถานะความฟิตทั้งหมด")} <ArrowUpRight className="ml-1 size-3.5" aria-hidden="true" /></a>
            <div className="border-t pt-3"><NewsFeed compact /></div>
          </Card>
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <Card title={tx("Top attacking runs", "🔥 3 ทีมเกมรุกน่าลงทุน")}>
          <TeamWatchList teams={view.attacking} metric="goals" opponentIndexOf={view.opponentIndexOf} gwFrom={view.gwFrom} gwTo={view.swingTo} />
        </Card>
        <Card title={tx("Top clean-sheet runs", "🛡️ 3 ทีมเต็งคลีนชีตสูงสุด")}>
          <TeamWatchList teams={view.cleanSheets} metric="cleanSheets" opponentIndexOf={view.opponentIndexOf} gwFrom={view.gwFrom} gwTo={view.swingTo} />
        </Card>
      </div>
      {!hosted && <details className="rounded-2xl border bg-card p-4 sm:p-5">
        <summary className="cursor-pointer text-sm font-semibold focus-visible:outline-2">Your local plans</summary>
        <p className="my-3 text-xs leading-relaxed text-muted-foreground">Saved planning scenarios, with their own forecast dates. These do not update when news changes.</p>
        <div className="grid gap-3 lg:grid-cols-2">
        {officialPlans.map((plan) => {
          const week = plan.weeks[0];
          const squadXp = week.players.reduce((a, p) => a + (p.expected_points ?? 0), 0);
          const totalHits = plan.weeks.reduce((a, w) => a + w.hit_points, 0);
          const xi = week.players.filter((p) => p.role === "starting_xi");
          const bench = week.players.filter((p) => p.role !== "starting_xi");
          const captain = xi.find((p) => p.code === week.captain_code);
          const vice = xi.find((p) => p.code === week.vice_captain_code);
          return (
            <Card
              key={plan.optimizer_run_id}
              title={
                resolvedPlanKind(plan) === "platform_default"
                  ? "Platform recommendation — default"
                  : "Platform diagnostic sensitivity"
              }
            >
              <p className="text-sm">
                <span className="text-2xl font-semibold tabular-nums">{fmt(squadXp)}</span>{" "}
                <span className="text-xs text-muted-foreground">GW{week.gw} squad xP</span>
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                cost {price(week.squad_cost)} · hits -{fmt(totalHits, 0)} · C{" "}
                <span className="font-medium text-foreground">{captain?.web_name ?? "–"}</span> · V{" "}
                <span className="font-medium text-foreground">{vice?.web_name ?? "–"}</span>
              </p>
              <p className="mt-2 text-xs leading-relaxed">
                <span className="text-muted-foreground">XI: </span>
                {xi.map((p) => p.web_name).join(", ")}
              </p>
              <p className="text-xs leading-relaxed">
                <span className="text-muted-foreground">Bench: </span>
                {bench.map((p) => p.web_name).join(", ")}
              </p>
              <p className="mt-1 text-[10px] text-muted-foreground">
                {planDisplayLabel(plan)} · development-only · see the Next GW page
              </p>
              <p className="mt-1 text-xs text-muted-foreground">Plan as of {plan.as_of ? `${plan.as_of.replace("T", " ").slice(0, 16)} UTC` : "unknown date"}</p>
            </Card>
          );
        })}
        {customPlan && (
          <Card title="Your custom plan">
            <p className="text-sm">
              <span className="text-2xl font-semibold tabular-nums">
                {fmt(
                  customPlan.weeks[0].players.reduce(
                    (total, player) => total + (player.expected_points ?? 0),
                    0,
                  ),
                )}
              </span>{" "}
              <span className="text-xs text-muted-foreground">
                GW{customPlan.weeks[0].gw} squad xP
              </span>
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              {customPlan.policy.locked_codes.length} locked ·{" "}
              {customPlan.policy.excluded_codes.length} excluded · bench floor{" "}
              {Math.round(customPlan.policy.min_bench_appearance * 100)}%
            </p>
            <p className="mt-2 text-xs">
              This rule-specific scenario stays separate from the platform recommendation.
            </p>
            <p className="mt-1 text-xs text-muted-foreground">Plan as of {customPlan.as_of ? `${customPlan.as_of.replace("T", " ").slice(0, 16)} UTC` : "unknown date"}</p>
            <a
              className="mt-2 inline-block text-xs font-medium text-primary"
              href={`#plan-builder?run=${encodeURIComponent(customPlan.optimizer_run_id)}`}
            >
              Open your plan in Plan Builder →
            </a>
          </Card>
        )}
        {!hosted && !officialPlans.length && (
          <Card title="Platform optimizer squads">
            <p className="text-xs text-muted-foreground">
              No saved platform plan in this update.
            </p>
          </Card>
        )}
        </div>
      </details>}

      <details className="rounded-2xl border bg-card p-4 sm:p-5">
        <summary className="cursor-pointer text-sm font-semibold focus-visible:outline-2">{tx("Data & forecast details", "รายละเอียดรอบคำนวณ & วิธีอ่านตัวเลข")}</summary>
        <div className="mt-4 space-y-3 text-xs leading-relaxed text-muted-foreground">
          <p>{view.run.season} · GW{view.gwFrom}-{view.gwTo} · {tx("forecast as of", "คำนวณเมื่อ")} {formatDisplayDateTime(first?.as_of, lang)}</p>
          <VintageSelect options={vintageOptions(state.runs, state.plans)} value={runId ?? state.defaultRunId} onChange={setRunId} />
          <p className="break-all">{tx("Forecast reference:", "รหัสรอบโมเดล:")} {view.run.run_id}</p>
          <p>{tx("xP means expected FPL points, not guaranteed points. Rankings use the selected forecast; the latest FPL availability and observed match information are shown separately.", "xP คือแต้มคาดการณ์เฉลี่ยจากโมเดล (ไม่ได้การันตีแต้มจริงนะ!) การจัดอันดับยึดจากรอบโมเดลที่เลือก ส่วนธงอาการเจ็บและสถิติแมตช์กลางสัปดาห์ดึงมาโชว์เทียบแยกให้เห็นชัดๆ ครับ")}</p>
          <p>{tx("Green fixture chips indicate weaker opponents; red indicates stronger opponents. Team form labels identify its season, match count and any provisional results.", "ป้ายโปรแกรมสีเขียว = เจอคู่แข่งที่รับมือง่ายกว่า, สีแดง = เจอของแข็ง ส่วนป้ายฟอร์มทีมจะบอกจำนวนนัดที่แข่งแล้วและผลแข่งสดที่ยังรอ FPL สรุปเป็นทางการ")}</p>
          <p>{tx("Deadlines are not sourced in this export. The kickoff above is not an FPL deadline.", "เวลาเตะคู่แรกด้านบนคือเวลาเขี่ยบอลจริง ไม่ใช่เวลาปิดเดดไลน์จัดทีม FPL นะครับ อย่าลืมส่งทีมก่อนเดดไลน์ล่ะ!")}</p>
        </div>
      </details>
      <InsightSummaryPanel
        items={localInsightItems}
        caveats={[
          tx(
            "Expected clean sheets are a count summed from published match probabilities. Average %CS is per fixture.",
            "Exp. CS คือจำนวนคลีนชีตที่คาดจากผลรวม %CS รายแมตช์ ส่วน %CS เฉลี่ยคิดต่อนัด",
          ),
          tx(
            "Summary ranks describe one immutable forecast vintage.",
            "อันดับในหน้านี้สะท้อนข้อมูลของรอบโมเดล (Vintage) ที่เลือกไว้เท่านั้น",
          ),
        ]}
        remote={{
          page: "summary",
          provenance: publishedInsightProvenance(state.manifest, {
            ...view.run,
            as_of: view.players[0]?.as_of,
          }),
          scope: compactInsightScope({ gw_from: view.gwFrom, gw_to: view.gwTo }),
          localScopeKey: view.run.run_id,
          unavailableReason: summaryMatchesVisible
            ? undefined
            : "AI explanation is unavailable because the visible vintage differs from summary.json.",
        }}
      />
    </div>
  );
}

function TeamWatchList({
  teams,
  metric,
  opponentIndexOf,
  gwFrom,
  gwTo,
}: {
  teams: { team: TeamRecord; total: number; count: number }[];
  metric: "goals" | "cleanSheets";
  opponentIndexOf: (code: number) => number | null;
  gwFrom: number;
  gwTo: number;
}) {
  const { tx } = useLanguage();
  return <>
    <p className="mb-3 text-xs text-muted-foreground">GW{gwFrom}–{gwTo} · {tx("Clubs with projections for every published fixture in the range", "เฉพาะทีมที่มีตัวเลขครบทุกนัดในช่วงนี้")}</p>
    {teams.length === 0 ? <p className="text-sm text-muted-foreground">{tx("No complete projections in this range.", "ยังไม่มีทีมที่มีตัวเลขครบในช่วงนี้")}</p> : <ul className="space-y-3">
      {teams.map(({ team, total, count }) => {
        const form = team.form?.windows.last_5 ?? null;
        return (
          <li key={team.team_code}>
            <div className="flex items-center justify-between gap-2">
              <span className="flex min-w-0 flex-wrap items-center gap-1.5">
                <TeamBadge teamCode={team.team_code} shortName={team.short_name} />
                <span className="font-medium">{team.team_name}</span>
                {team.form && (
                  <Badge variant="outline" className="text-[11px]">
                    {team.form.source === "published_team_actuals" ? tx("Observed", "ฟอร์มจริง") : tx("Archived", "ข้อมูลเก่า")} {tx("form", "")} {team.form.season} GW{team.form.as_at_gw}
                  </Badge>
                )}
              </span>
              <span className="shrink-0 text-right text-xs tabular-nums">
                <span className="text-sm font-semibold">{fmt(total, 2)}</span>{" "}
                {metric === "goals" ? tx("Proj. Goals", "ประตูคาดการณ์") : <>{tx("Exp. CS", "คลีนชีตคาดการณ์")} · {Math.round(total / count * 100)}% {tx("avg", "เฉลี่ย")}</>}
              </span>
            </div>
            <p className="mb-1 text-xs tabular-nums text-muted-foreground" title={form?.observations ? tx(
              `Measured across ${form.observations.team_xg_matches} matches for xG and ${form.observations.team_xgc_matches} for xGC`,
              `มีข้อมูล xG ${form.observations.team_xg_matches} นัด และ xGC ${form.observations.team_xgc_matches} นัด`,
            ) : undefined}>
              {form
                ? `W${fmt(form.wins, 0)} D${fmt(form.draws, 0)} L${fmt(form.losses, 0)} · xG ${fmt(
                    form.team_xg_per_match,
                    2,
                  )}/m · xGC ${fmt(form.team_xgc_per_match, 2)}/m`
                : tx("no form data", "ยังไม่มีสถิติฟอร์ม")}
              {form?.observations && (
                <> · {tx(`${form.matches_played} matches`, `แข่งแล้ว ${form.matches_played} นัด`)}
                  {form.observations.provisional_matches > 0 && tx(` · ${form.observations.provisional_matches} provisional`, ` · รอยืนยัน ${form.observations.provisional_matches} นัด`)}
                </>
              )}
            </p>
            <p className="mb-1 text-xs text-muted-foreground">{count} {tx("projected fixtures", "นัดที่มีตัวเลข")}</p>
            <FixtureTicker
              fixtures={[...team.fixtures].sort(
                (a, b) => a.gw - b.gw || (a.kickoff_time ?? "").localeCompare(b.kickoff_time ?? ""),
              )}
              minGw={gwFrom}
              maxGw={gwTo}
              metricOf={(f) => chipMetric(f, "overall", "opponent", opponentIndexOf(f.opponent_team_code))}
              bucketOf={(f) => chipBucket(f, "overall", "opponent", opponentIndexOf(f.opponent_team_code))}
            />
          </li>
        );
      })}
    </ul>}
    <a href="#fixtures?tab=projections" className="mt-3 inline-flex min-h-11 items-center gap-1 text-xs font-medium underline underline-offset-4">
      {tx("Open Goals & %CS", "เปิดโพยประตู & %CS")} <ArrowUpRight className="size-3.5" aria-hidden="true" />
    </a>
  </>;
}
