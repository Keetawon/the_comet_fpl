// Browser-only squad sandbox. By default it uses the current published forecast;
// an explicit optimizer-run hash handoff may instead seed that exact plan's first-week squad.
// The recorded squad rules remain bound to an exact same-season audited plan. This page never
// runs the optimizer or writes a decision artifact. Structural FPL squad rules are enforced while
// budget is deliberately advisory so managers can explore future value-growth scenarios.

import { useEffect, useMemo, useRef, useState } from "react";
import { useLanguage } from "@/lib/i18n";
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Check,
  CircleAlert,
  LoaderCircle,
  Plus,
  RotateCcw,
  Trash2,
  UserRoundSearch,
} from "lucide-react";

import { PlayerPhoto, TeamBadge } from "@/components/Avatars";
import { AvailabilityBadge } from "@/components/AvailabilityBadge";
import { DecisionTableFullscreen } from "@/components/DecisionTableFullscreen";
import {
  INITIAL_PLAYER_FILTERS,
  PlayerFiltersBar,
  matchesPlayerFilters,
  type PlayerFilters,
} from "@/components/PlayerFiltersBar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { loadNextGw, loadOptimizerAudit, loadPlayers, loadSummary } from "@/data/load";
import type {
  AuditPlan,
  DashboardManifest,
  NextGwPlan,
  OptimizerAuditData,
  PlayerRecord,
  RulesSnapshot,
  SummaryData,
} from "@/data/types";
import {
  buildUserDraftLoadedHorizonContext,
  deriveUserDraftRules,
  rawPlayerGameweekXp,
  screenUserDraftHorizon,
  userDraftSelectionGuard,
  userDraftStructure,
  userDraftTotals,
  type UserDraftRules,
} from "@/lib/userDraft";
import {
  fetchManagerTeamMembers,
  fetchManagerTeamMembersCapture,
  type ManagerTeamPreview,
} from "@/lib/planServer";
import {
  loadPlanServerToken,
  rememberPlanServerToken,
} from "@/lib/planServerToken";
import {
  clearSquadDraftHandoff,
  squadDraftHandoff,
} from "@/lib/squadDraftHandoff";
import { cn } from "@/lib/utils";
import {
  fetchPublicManagerTeam,
  publicManagerImportUrl,
  publicSquadDraft,
  type PublicManagerSquad,
} from "@/lib/publicManagerTeam";

const PLAYER_PAGE_SIZE = 40;
export const USER_DRAFT_STORAGE_KEY = "the-comet-user-draft-v1";

type SortKey = "player" | "price" | "total3" | "total5" | `gw:${number}`;
type SortDirection = "asc" | "desc";

const POSITION_LABELS: Readonly<Record<string, string>> = {
  GK: "Goalkeepers",
  DEF: "Defenders",
  MID: "Midfielders",
  FWD: "Forwards",
};

interface ReadyState {
  status: "ready";
  plan: NextGwPlan;
  auditPlan: AuditPlan;
  forecast: Pick<NonNullable<SummaryData["latest_run"]>, "run_id" | "season" | "as_of" | "gw_from" | "gw_to">;
  players: PlayerRecord[];
  rules: UserDraftRules;
  loadedGws: number[];
}

type PageState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | ReadyState;

type DraftSeedSource = "manual" | "optimized" | "manager_current" | "manager_public";

interface StoredDraftV2 {
  version: 2;
  optimizerRunId: string;
  forecastRunId: string;
  season: string;
  playerCodes: number[];
}

interface StoredDraft {
  version: 3;
  seedSource: DraftSeedSource;
  optimizerRunId: string;
  forecastRunId: string;
  season: string;
  managerCaptureId: string | null;
  playerCodes: number[];
}

interface RestoredDraft {
  players: PlayerRecord[];
  warning: string | null;
  seedSource: DraftSeedSource;
  managerCaptureId: string | null;
  migrate: boolean;
}

function formatPrice(tenths: number | null): string {
  return tenths == null ? "–" : `£${(tenths / 10).toFixed(1)}m`;
}

function formatXp(value: number | null): string {
  return value == null ? "–" : value.toFixed(1);
}

function platformDefaultPlan(plans: readonly NextGwPlan[]): NextGwPlan {
  const defaults = plans.filter((plan) => plan.plan_kind === "platform_default");
  if (defaults.length !== 1) {
    throw new Error(
      `Squad Draft requires exactly one platform-default plan; found ${defaults.length}. ` +
        "Re-publish the dashboard read models.",
    );
  }
  return defaults[0];
}

function planForHandoff(
  plans: readonly NextGwPlan[],
  optimizerRunId: string | null,
): NextGwPlan {
  if (optimizerRunId == null) return platformDefaultPlan(plans);
  const matches = plans.filter((plan) => plan.optimizer_run_id === optimizerRunId);
  if (matches.length !== 1) {
    throw new Error(
      `Squad Draft cannot find one optimizer plan for handoff ${optimizerRunId}; found ${matches.length}. ` +
        "Re-publish the dashboard read models.",
    );
  }
  return matches[0];
}

function matchingAuditPlan(
  plan: NextGwPlan,
  audit: OptimizerAuditData,
): AuditPlan {
  const matches = audit.plans.filter(
    (candidate) =>
      candidate.optimizer_run_id === plan.optimizer_run_id &&
      candidate.decision_sha256 === plan.decision_sha256 &&
      candidate.forecast_run_id === plan.forecast_run_id &&
      candidate.plan_kind === plan.plan_kind &&
      candidate.season === plan.season &&
      candidate.gw_from === plan.gw_from &&
      candidate.gw_to === plan.gw_to &&
      candidate.as_of === plan.as_of,
  );
  if (matches.length !== 1) {
    throw new Error(
      "Squad Draft cannot find one exact rules snapshot for the selected optimizer plan. " +
        "Re-publish next_gw.json and optimizer_audit.json together.",
    );
  }
  return matches[0];
}

function resolveReadyState(
  allPlayers: readonly PlayerRecord[],
  plans: readonly NextGwPlan[],
  audit: OptimizerAuditData,
  optimizerRunId: string | null,
  latestRun: SummaryData["latest_run"],
  manifest: DashboardManifest | null,
): ReadyState {
  const plan = planForHandoff(plans, optimizerRunId);
  const auditPlan = matchingAuditPlan(plan, audit);
  const snapshot: RulesSnapshot = auditPlan.rules_snapshot;
  // An old optimizer plan supplies recorded squad rules, not the current forecast vintage.
  // Explicit handoffs still reproduce their original plan and forecast together.
  const forecast = optimizerRunId == null && latestRun != null
    ? latestRun
    : { ...plan, run_id: plan.forecast_run_id };
  if (optimizerRunId == null && latestRun != null) {
    const matchingRuns = manifest?.runs.filter((run) =>
      run.run_id === forecast.run_id && run.season === forecast.season &&
      run.as_of === forecast.as_of && run.gw_from === forecast.gw_from &&
      run.gw_to === forecast.gw_to,
    );
    if (matchingRuns?.length !== 1) {
      throw new Error(
        "Squad Draft cannot bind the current forecast to the published player manifest. " +
          "Refresh and republish summary.json and players.json together.",
      );
    }
  }
  if (snapshot.season !== forecast.season || auditPlan.season !== forecast.season) {
    throw new Error(
      "Squad Draft rules and selected forecast belong to different seasons. " +
        "Re-publish the dashboard read models together.",
    );
  }
  const rules = deriveUserDraftRules(snapshot);
  const loadedGws = Array.from(
    { length: Math.min(5, forecast.gw_to - forecast.gw_from + 1) },
    (_, index) => forecast.gw_from + index,
  );
  if (loadedGws.length === 0) {
    throw new Error("Squad Draft requires at least one loaded forecast gameweek.");
  }

  const runPlayers = allPlayers.filter(
    (player) =>
      player.run_id === forecast.run_id &&
      player.season === forecast.season &&
      player.now_cost != null &&
      Number.isFinite(player.now_cost) &&
      player.now_cost >= 0,
  );
  const codes = new Set(runPlayers.map((player) => player.code));
  if (codes.size !== runPlayers.length) {
    throw new Error(
      "Squad Draft found duplicate players in the selected forecast vintage.",
    );
  }
  if (runPlayers.length === 0) {
    throw new Error(
      "Squad Draft found no priced players for the selected forecast vintage.",
    );
  }
  return { status: "ready", plan, auditPlan, forecast, players: runPlayers, rules, loadedGws };
}

function restoreDraft(
  state: ReadyState,
): RestoredDraft {
  const empty = (warning: string | null): RestoredDraft => ({
    players: [],
    warning,
    seedSource: "manual",
    managerCaptureId: null,
    migrate: false,
  });
  let raw: string | null;
  try {
    raw = window.localStorage.getItem(USER_DRAFT_STORAGE_KEY);
  } catch {
    return empty("Browser storage is unavailable; this draft will last only for this tab.");
  }
  if (!raw) return empty(null);

  let candidate: unknown;
  try {
    candidate = JSON.parse(raw);
  } catch {
    return empty("The saved Squad Draft was invalid and was not restored.");
  }
  if (!candidate || typeof candidate !== "object") {
    return empty("The saved Squad Draft was invalid and was not restored.");
  }
  const stored = candidate as Partial<StoredDraft> | Partial<StoredDraftV2>;
  if (
    (stored.version !== 2 && stored.version !== 3) ||
    stored.optimizerRunId !== state.plan.optimizer_run_id ||
    stored.forecastRunId !== state.forecast.run_id ||
    stored.season !== state.forecast.season
  ) {
    return empty(
      "A saved draft belongs to another optimizer run or forecast vintage, so a new draft was started.",
    );
  }
  if (!Array.isArray(stored.playerCodes)) {
    return empty("The saved Squad Draft was invalid and was not restored.");
  }

  let seedSource: DraftSeedSource = "manual";
  let managerCaptureId: string | null = null;
  let migrate = stored.version === 2;
  if (stored.version === 3) {
    if (
      stored.seedSource !== "manual" &&
      stored.seedSource !== "optimized" &&
      stored.seedSource !== "manager_current" &&
      stored.seedSource !== "manager_public"
    ) {
      return empty("The saved Squad Draft had invalid seed provenance and was not restored.");
    }
    seedSource = stored.seedSource;
    const capture =
      typeof stored.managerCaptureId === "string"
        ? stored.managerCaptureId.trim()
        : "";
    if ((seedSource === "manager_current" || seedSource === "manager_public") && !capture) {
      return empty(
        "The saved current-team draft had no manager capture id and was not restored.",
      );
    }
    if (seedSource !== "manager_current" && seedSource !== "manager_public" && capture) {
      return empty(
        "The saved Squad Draft mixed incompatible seed provenance and was not restored.",
      );
    }
    managerCaptureId = capture || null;
  }

  const byCode = new Map(state.players.map((player) => [player.code, player]));
  const restored: PlayerRecord[] = [];
  let dropped = false;
  for (const code of stored.playerCodes) {
    if (!Number.isInteger(code)) {
      dropped = true;
      continue;
    }
    const player = byCode.get(code);
    if (!player || !userDraftSelectionGuard(restored, player, state.rules).allowed) {
      dropped = true;
      continue;
    }
    restored.push(player);
  }
  const warnings: string[] = [];
  if (seedSource === "manager_public") {
    warnings.push("Restored your edited public-picks draft. Fetch again to check the latest published team; this is not live ownership.");
  }
  if (migrate) {
    warnings.push(
      "The legacy saved draft was restored as manual because it did not record its original seed source.",
    );
  }
  if (dropped) {
    warnings.push(
      "Some saved players were unavailable or broke the current structural rules and were omitted.",
    );
  }
  return {
    players: restored,
    warning: warnings.length ? warnings.join(" ") : null,
    seedSource,
    managerCaptureId,
    migrate,
  };
}

function forwardedDraft(state: ReadyState): PlayerRecord[] {
  const weeks = state.plan.weeks.filter((week) => week.gw === state.plan.gw_from);
  if (weeks.length !== 1) {
    throw new Error(
      "Squad Draft handoff requires exactly one first-gameweek optimizer squad.",
    );
  }
  const planPlayers = weeks[0].players;
  if (planPlayers.length !== state.rules.squadSize) {
    throw new Error(
      `Squad Draft handoff expected ${state.rules.squadSize} optimized players; ` +
        `found ${planPlayers.length}.`,
    );
  }

  const byCode = new Map(state.players.map((player) => [player.code, player]));
  const selected: PlayerRecord[] = [];
  for (const planPlayer of planPlayers) {
    const player = byCode.get(planPlayer.code);
    if (!player) {
      throw new Error(
        `Squad Draft handoff player ${planPlayer.code} is missing from forecast ` +
          `${state.plan.forecast_run_id}.`,
      );
    }
    const guard = userDraftSelectionGuard(selected, player, state.rules);
    if (!guard.allowed) {
      throw new Error(
        `Squad Draft handoff is not structurally legal at player ${planPlayer.code} ` +
          `(${guard.reason ?? "unknown rule"}).`,
      );
    }
    selected.push(player);
  }
  if (!userDraftStructure(selected, state.rules).isComplete) {
    throw new Error("Squad Draft handoff did not produce a complete structural squad.");
  }
  return selected;
}

function managerCurrentDraft(
  state: ReadyState,
  preview: ManagerTeamPreview,
): PlayerRecord[] {
  if (preview.planning_gw !== state.forecast.gw_from) {
    throw new Error(
      `Manager capture plans GW${preview.planning_gw}, but the selected forecast starts at GW${state.forecast.gw_from}. ` +
        "Refresh and republish the matching forecast before importing this team.",
    );
  }
  const byCode = new Map(state.players.map((player) => [player.code, player]));
  const selected: PlayerRecord[] = [];
  for (const captured of preview.players) {
    const player = byCode.get(captured.code);
    if (!player) {
      throw new Error(
        `Current-team player ${captured.web_name} (${captured.code}) is missing from forecast ` +
          `${state.forecast.run_id}.`,
      );
    }
    if (
      player.position !== captured.position ||
      player.team_code !== captured.team_code ||
      player.now_cost !== captured.now_cost
    ) {
      throw new Error(
        `Current-team player ${captured.web_name} does not match the selected forecast roster.`,
      );
    }
    const guard = userDraftSelectionGuard(selected, player, state.rules);
    if (!guard.allowed) {
      throw new Error(
        `Current team is not structurally legal at ${captured.web_name} ` +
          `(${guard.reason ?? "unknown rule"}).`,
      );
    }
    selected.push(player);
  }
  if (!userDraftStructure(selected, state.rules).isComplete) {
    throw new Error("Current-team import did not produce a complete structural squad.");
  }
  return selected;
}

function storeDraft(
  state: ReadyState,
  players: readonly PlayerRecord[],
  seedSource: DraftSeedSource,
  managerCaptureId: string | null,
): string | null {
  if ((seedSource === "manager_current" || seedSource === "manager_public") && !managerCaptureId?.trim()) {
    throw new Error("Current-team draft storage requires a manager capture id.");
  }
  const payload: StoredDraft = {
    version: 3,
    seedSource,
    optimizerRunId: state.plan.optimizer_run_id,
    forecastRunId: state.forecast.run_id,
    season: state.forecast.season,
    managerCaptureId: seedSource === "manager_current" || seedSource === "manager_public" ? managerCaptureId : null,
    playerCodes: players.map((player) => player.code),
  };
  try {
    window.localStorage.setItem(USER_DRAFT_STORAGE_KEY, JSON.stringify(payload));
    return null;
  } catch {
    return "Browser storage is unavailable; this draft will last only for this tab.";
  }
}

function guardReasonLabel(reason: ReturnType<typeof userDraftSelectionGuard>["reason"]): string {
  switch (reason) {
    case "duplicate_player":
      return "Already selected";
    case "squad_full":
      return "Draft is full";
    case "unknown_position":
      return "Position is not in the recorded rules";
    case "position_full":
      return "Position quota is full";
    case "club_full":
      return "Three-player club limit reached";
    default:
      return "Add player";
  }
}

function DraftPager({
  page,
  pageCount,
  total,
  placement,
  onChange,
}: {
  page: number;
  pageCount: number;
  total: number;
  placement: "top" | "bottom";
  onChange: (page: number) => void;
}) {
  const first = total === 0 ? 0 : page * PLAYER_PAGE_SIZE + 1;
  const last = Math.min((page + 1) * PLAYER_PAGE_SIZE, total);
  return (
    <nav
      aria-label={`Squad Draft player pages (${placement})`}
      className={cn(
        "flex items-center justify-between gap-2 rounded-md border bg-background/95 px-2 py-1.5 shadow-sm backdrop-blur",
        placement === "top" ? "sticky top-2 z-20 mb-2" : "mt-3",
      )}
    >
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={page === 0}
        onClick={() => onChange(Math.max(0, page - 1))}
      >
        Previous players
      </Button>
      <span className="text-center text-xs tabular-nums text-muted-foreground">
        Page {page + 1} of {pageCount}
        {total > 0 && (
          <span className="hidden sm:inline"> · showing {first}–{last} of {total}</span>
        )}
      </span>
      <Button
        type="button"
        size="sm"
        variant="outline"
        disabled={page >= pageCount - 1}
        onClick={() => onChange(Math.min(pageCount - 1, page + 1))}
      >
        Next players
      </Button>
    </nav>
  );
}

function SortHeader({
  label,
  sortKey,
  activeKey,
  direction,
  onSort,
  className,
}: {
  label: string;
  sortKey: SortKey;
  activeKey: SortKey;
  direction: SortDirection;
  onSort: (key: SortKey) => void;
  className?: string;
}) {
  const active = activeKey === sortKey;
  const Icon = !active ? ArrowUpDown : direction === "asc" ? ArrowUp : ArrowDown;
  return (
    <TableHead
      className={className}
      aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : "none"}
    >
      <button
        type="button"
        className="inline-flex items-center gap-1 hover:text-primary"
        onClick={() => onSort(sortKey)}
        aria-label={`Sort by ${label}`}
      >
        {label} <Icon className="size-3" aria-hidden />
      </button>
    </TableHead>
  );
}

function DraftSquadTable({
  selected,
  rules,
  loadedGws,
  disabled,
  onRemove,
}: {
  selected: readonly PlayerRecord[];
  rules: UserDraftRules;
  loadedGws: readonly number[];
  disabled?: boolean;
  onRemove: (code: number) => void;
}) {
  const [sortKey, setSortKey] = useState<SortKey>("total5");
  const [direction, setDirection] = useState<SortDirection>("desc");
  const totals = useMemo(() => userDraftTotals(selected, loadedGws), [selected, loadedGws]);
  const projections = useMemo(
    () =>
      new Map(
        selected.map((player) => [player.code, userDraftTotals([player], loadedGws)]),
      ),
    [selected, loadedGws],
  );

  const sortedByPosition = useMemo(() => {
    const valueOf = (player: PlayerRecord): string | number | null => {
      const projection = projections.get(player.code);
      if (sortKey === "player") return player.web_name.toLocaleLowerCase();
      if (sortKey === "price") return player.now_cost;
      if (sortKey === "total3") return projection?.totalThreeGameweeksXp ?? null;
      if (sortKey === "total5") return projection?.totalFiveGameweeksXp ?? null;
      return rawPlayerGameweekXp(player, Number(sortKey.slice(3)));
    };
    const comparePlayers = (left: PlayerRecord, right: PlayerRecord) => {
      const leftValue = valueOf(left);
      const rightValue = valueOf(right);
      if (leftValue == null && rightValue == null) return left.code - right.code;
      if (leftValue == null) return 1;
      if (rightValue == null) return -1;
      const comparison =
        typeof leftValue === "string" && typeof rightValue === "string"
          ? leftValue.localeCompare(rightValue)
          : Number(leftValue) - Number(rightValue);
      return (direction === "asc" ? comparison : -comparison) || left.code - right.code;
    };
    return rules.positions.map((rule) => ({
      ...rule,
      label: POSITION_LABELS[rule.position] ?? rule.position,
      players: selected
        .filter((player) => player.position === rule.position)
        .sort(comparePlayers),
    }));
  }, [selected, projections, sortKey, direction, rules.positions]);

  const chooseSort = (next: SortKey) => {
    if (next === sortKey) setDirection((current) => (current === "asc" ? "desc" : "asc"));
    else {
      setSortKey(next);
      setDirection(next === "player" ? "asc" : "desc");
    }
  };

  return (
    <DecisionTableFullscreen label="Squad Draft players table" captureContext={`${selected.length} selected players · GWs ${loadedGws.join(", ")} · Forecast as of ${selected[0]?.as_of ?? "unavailable"} · Manual Squad Draft; raw xP, not a new optimizer result.`}>
      {({ isFullscreen }) => (
        <Table
          containerClassName={cn(isFullscreen && "min-h-0 flex-1 overflow-auto")}
          className="min-w-[980px]"
        >
          <TableCaption className="sr-only">
            Selected Squad Draft players with raw expected points by gameweek.
          </TableCaption>
          <TableHeader className="sticky top-0 z-10 bg-background">
            <TableRow>
              <SortHeader
                label="Player"
                sortKey="player"
                activeKey={sortKey}
                direction={direction}
                onSort={chooseSort}
                className="sticky left-0 z-20 min-w-52 bg-background"
              />
              <TableHead>Team</TableHead>
              <TableHead>Pos</TableHead>
              <SortHeader
                label="Price"
                sortKey="price"
                activeKey={sortKey}
                direction={direction}
                onSort={chooseSort}
                className="text-right"
              />
              <SortHeader
                label="Total 3 GWs xP"
                sortKey="total3"
                activeKey={sortKey}
                direction={direction}
                onSort={chooseSort}
                className="text-right"
              />
              <SortHeader
                label="Total 5 GWs xP"
                sortKey="total5"
                activeKey={sortKey}
                direction={direction}
                onSort={chooseSort}
                className="text-right"
              />
              {loadedGws.map((gw) => (
                <SortHeader
                  key={gw}
                  label={`GW${gw} xP`}
                  sortKey={`gw:${gw}`}
                  activeKey={sortKey}
                  direction={direction}
                  onSort={chooseSort}
                  className="text-right"
                />
              ))}
              <TableHead className="text-right">Remove</TableHead>
            </TableRow>
          </TableHeader>
          {selected.length === 0 && (
            <TableBody aria-label="Draft selection status">
              <TableRow>
                <TableCell
                  colSpan={7 + loadedGws.length}
                  className="h-24 text-center text-muted-foreground"
                >
                  No players selected. Add anyone from the full player list below.
                </TableCell>
              </TableRow>
            </TableBody>
          )}
          {sortedByPosition.map((group) => (
            <TableBody
              key={group.position}
              aria-label={`${group.label} (${group.players.length}/${group.squad})`}
            >
              <TableRow className="border-y bg-muted/40 hover:bg-muted/40">
                <TableHead
                  scope="rowgroup"
                  colSpan={7 + loadedGws.length}
                  className="h-8 px-3 text-xs font-semibold text-foreground"
                >
                  {group.label} ({group.players.length}/{group.squad})
                </TableHead>
              </TableRow>
              {group.players.map((player) => {
                const projection = projections.get(player.code);
                return (
                  <TableRow
                    key={player.code}
                    data-player-code={player.code}
                    data-position={player.position}
                  >
                    <TableCell className="sticky left-0 z-[1] bg-background">
                      <div className="flex items-center gap-2">
                        <PlayerPhoto code={player.code} name={player.web_name} />
                        <span className="flex flex-col gap-0.5">
                          <span className="font-medium">{player.web_name}</span>
                          <AvailabilityBadge player={player} />
                        </span>
                      </div>
                    </TableCell>
                    <TableCell>
                      <span className="inline-flex items-center gap-1.5">
                        <TeamBadge
                          teamCode={player.team_code}
                          shortName={player.team_short_name}
                        />
                        {player.team_short_name}
                      </span>
                    </TableCell>
                    <TableCell>{player.position}</TableCell>
                    <TableCell className="text-right tabular-nums">
                      {formatPrice(player.now_cost)}
                    </TableCell>
                    <TableCell className="text-right font-medium tabular-nums">
                      {formatXp(projection?.totalThreeGameweeksXp ?? null)}
                    </TableCell>
                    <TableCell className="text-right font-semibold tabular-nums">
                      {formatXp(projection?.totalFiveGameweeksXp ?? null)}
                    </TableCell>
                    {loadedGws.map((gw) => (
                      <TableCell key={gw} className="text-right tabular-nums">
                        {formatXp(projection?.xpByGw[gw] ?? null)}
                      </TableCell>
                    ))}
                    <TableCell className="text-right">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-sm"
                        disabled={disabled}
                        aria-label={`Remove ${player.web_name}`}
                        title={`Remove ${player.web_name}`}
                        onClick={() => onRemove(player.code)}
                      >
                        <Trash2 className="size-3.5" />
                      </Button>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          ))}
          <TableFooter aria-label="Draft squad totals">
            <TableRow>
              <TableCell colSpan={3} role="rowheader" className="font-semibold">
                Draft squad total ({totals.selectedCount}/{rules.squadSize})
              </TableCell>
              <TableCell className="text-right font-semibold tabular-nums">
                {formatPrice(totals.totalCostTenths)}
              </TableCell>
              <TableCell className="text-right font-semibold tabular-nums">
                {formatXp(totals.totalThreeGameweeksXp)}
              </TableCell>
              <TableCell className="text-right font-semibold tabular-nums">
                {formatXp(totals.totalFiveGameweeksXp)}
              </TableCell>
              {loadedGws.map((gw) => (
                <TableCell key={gw} className="text-right font-semibold tabular-nums">
                  {formatXp(totals.xpByGw[gw] ?? null)}
                </TableCell>
              ))}
              <TableCell />
            </TableRow>
          </TableFooter>
        </Table>
      )}
    </DecisionTableFullscreen>
  );
}

export function UserDraftPage() {
  const { tx } = useLanguage();
  const hostedStatic = import.meta.env.VITE_HOSTED_STATIC === "true";
  const [state, setState] = useState<PageState>({ status: "loading" });
  const [selected, setSelected] = useState<PlayerRecord[]>([]);
  const [seedSource, setSeedSource] = useState<DraftSeedSource>("manual");
  const [managerCaptureId, setManagerCaptureId] = useState<string | null>(null);
  const [managerPreview, setManagerPreview] = useState<ManagerTeamPreview | null>(null);
  const [publicPreview, setPublicPreview] = useState<PublicManagerSquad | null>(null);
  const [managerId, setManagerId] = useState("");
  const [managerImporting, setManagerImporting] = useState(false);
  const [managerImportError, setManagerImportError] = useState<string | null>(null);
  const [serverToken, setServerToken] = useState(() => hostedStatic ? "" : loadPlanServerToken());
  const [tokenStorageWarning, setTokenStorageWarning] = useState<string | null>(null);
  const managerImportRequestRef = useRef(0);
  const handoffServerTokenRef = useRef(serverToken);
  const [storageWarning, setStorageWarning] = useState<string | null>(null);
  const [handoffNotice, setHandoffNotice] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [filters, setFilters] = useState<PlayerFilters>(INITIAL_PLAYER_FILTERS);
  const [page, setPage] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let handoff: ReturnType<typeof squadDraftHandoff>;
    try {
      handoff = squadDraftHandoff(window.location.hash);
      if (hostedStatic && handoff?.source === "optimized") {
        throw new Error("Optimizer handoffs remain local. Open Squad Draft without a handoff to build a manual team.");
      }
    } catch (error: unknown) {
      setState({
        status: "error",
        message: error instanceof Error ? error.message : String(error),
      });
      return;
    }
    Promise.all([loadPlayers(), loadNextGw(), loadOptimizerAudit(), loadSummary()])
      .then(async ([playersData, nextGw, audit, summary]) => {
        const ready = resolveReadyState(
          playersData.players,
          nextGw.plans,
          audit,
          handoff?.optimizerRunId ?? null,
          summary.latest_run,
          playersData.manifest,
        );
        let restored: RestoredDraft;
        let preview: ManagerTeamPreview | null = null;
        if (handoff == null) {
          restored = restoreDraft(ready);
        } else if (handoff.source === "optimized") {
          restored = {
            players: forwardedDraft(ready),
            warning: null,
            seedSource: "optimized",
            managerCaptureId: null,
            migrate: false,
          };
        } else {
          if (hostedStatic) {
            throw new Error(
              "Captured-manager Squad Draft handoffs require the trusted local Plan Server.",
            );
          }
          preview = await fetchManagerTeamMembersCapture(
            handoff.managerCaptureId ?? "",
            handoffServerTokenRef.current,
          );
          if (preview.capture_id !== handoff.managerCaptureId) {
            throw new Error(
              "Plan server returned a different manager capture than the handoff requested.",
            );
          }
          restored = {
            players: managerCurrentDraft(ready, preview),
            warning: null,
            seedSource: "manager_current",
            managerCaptureId: preview.capture_id,
            migrate: false,
          };
        }
        if (cancelled) return;
        const shouldStore = handoff != null || restored.migrate;
        const persistedWarning = shouldStore
          ? storeDraft(
              ready,
              restored.players,
              restored.seedSource,
              restored.managerCaptureId,
            )
          : null;
        const warning = [restored.warning, persistedWarning].filter(Boolean).join(" ") || null;
        setState(ready);
        setSelected(restored.players);
        setSeedSource(restored.seedSource);
        setManagerCaptureId(restored.managerCaptureId);
        setManagerPreview(preview);
        setStorageWarning(warning);
        if (handoff?.source === "optimized") {
          setHandoffNotice(
            `Forwarded ${restored.players.length} optimized players from ${ready.plan.display_label}.`,
          );
          clearSquadDraftHandoff();
        } else if (handoff?.source === "manager_current" && preview) {
          setHandoffNotice(
            `Forwarded ${restored.players.length} players from ${preview.entry_name || `manager #${preview.manager_id}`}'s captured current team.`,
          );
          clearSquadDraftHandoff();
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setState({
            status: "error",
            message: error instanceof Error ? error.message : String(error),
          });
        }
      });
    return () => {
      cancelled = true;
      managerImportRequestRef.current += 1;
    };
  }, [hostedStatic]);

  const persistSelection = (
    ready: ReadyState,
    next: PlayerRecord[],
    nextSeedSource = seedSource,
    nextManagerCaptureId = managerCaptureId,
  ) => {
    setSelected(next);
    setSeedSource(nextSeedSource);
    setManagerCaptureId(nextManagerCaptureId);
    setStorageWarning(
      storeDraft(ready, next, nextSeedSource, nextManagerCaptureId),
    );
  };

  const importManagerTeam = async (ready: ReadyState) => {
    if (!/^\d{1,10}$/.test(managerId.trim()) || Number(managerId.trim()) <= 0) {
      setManagerImportError("Enter a positive FPL manager ID.");
      return;
    }
    const requestId = ++managerImportRequestRef.current;
    setManagerImporting(true);
    setManagerImportError(null);
    try {
      if (hostedStatic) {
        const preview = await fetchPublicManagerTeam(managerId.trim());
        if (requestId !== managerImportRequestRef.current) return;
        const imported = publicSquadDraft(preview, ready.forecast, ready.players, ready.rules);
        persistSelection(ready, imported, "manager_public", preview.snapshot_id);
        setPublicPreview(preview);
        setManagerPreview(null);
        setHandoffNotice(`Imported ${imported.length} players from the public GW${preview.picks_event} team.`);
        return;
      }
      const preview = await fetchManagerTeamMembers(managerId.trim(), serverToken);
      if (requestId !== managerImportRequestRef.current) return;
      // Resolve and validate the complete replacement before changing UI or browser storage.
      const imported = managerCurrentDraft(ready, preview);
      persistSelection(ready, imported, "manager_current", preview.capture_id);
      setManagerPreview(preview);
      setHandoffNotice(
        `Imported ${imported.length} current players for ${preview.entry_name || `manager #${preview.manager_id}`}.`,
      );
    } catch (error: unknown) {
      if (requestId !== managerImportRequestRef.current) return;
      setManagerImportError(error instanceof Error ? error.message : String(error));
    } finally {
      if (requestId === managerImportRequestRef.current) setManagerImporting(false);
    }
  };

  const teams = useMemo(() => {
    if (state.status !== "ready") return [];
    const unique = new Map<number, string>();
    for (const player of state.players) {
      if (!unique.has(player.team_code)) unique.set(player.team_code, player.team_short_name);
    }
    return [...unique.entries()].sort((left, right) => left[1].localeCompare(right[1]));
  }, [state]);

  const candidates = useMemo(() => {
    if (state.status !== "ready") return [];
    const needle = search.trim().toLocaleLowerCase();
    return state.players
      .filter(
        (player) =>
          matchesPlayerFilters(player, filters) &&
          (!needle ||
            player.web_name.toLocaleLowerCase().includes(needle) ||
            player.team_short_name.toLocaleLowerCase().includes(needle) ||
            player.position.toLocaleLowerCase().includes(needle)),
      )
      .map((player) => ({
        player,
        projection: userDraftTotals([player], state.loadedGws),
      }))
      .sort((left, right) => {
        const leftXp = left.projection.totalFiveGameweeksXp;
        const rightXp = right.projection.totalFiveGameweeksXp;
        if (leftXp == null && rightXp == null) {
          return left.player.web_name.localeCompare(right.player.web_name);
        }
        if (leftXp == null) return 1;
        if (rightXp == null) return -1;
        return rightXp - leftXp || left.player.web_name.localeCompare(right.player.web_name);
      });
  }, [state, search, filters]);

  if (state.status === "loading") {
    return <p role="status" className="p-6 text-muted-foreground">Loading Squad Draft…</p>;
  }
  if (state.status === "error") {
    return (
      <div className="p-6">
        <h1 className="mb-2 text-lg font-semibold">Squad Draft</h1>
        <p role="alert" className="max-w-2xl text-sm text-destructive">{state.message}</p>
      </div>
    );
  }

  const structure = userDraftStructure(selected, state.rules);
  const totals = userDraftTotals(selected, state.loadedGws);
  const screen = screenUserDraftHorizon(selected, state.rules, state.loadedGws);
  const lineupContext = buildUserDraftLoadedHorizonContext(
    selected,
    state.rules,
    state.loadedGws,
  );
  const overBudget =
    totals.totalCostTenths != null && totals.totalCostTenths > state.rules.budgetTenths;
  const pageCount = Math.max(1, Math.ceil(candidates.length / PLAYER_PAGE_SIZE));
  const safePage = Math.min(page, pageCount - 1);
  const visibleCandidates = candidates.slice(
    safePage * PLAYER_PAGE_SIZE,
    (safePage + 1) * PLAYER_PAGE_SIZE,
  );
  const managerIdValid =
    /^\d{1,10}$/.test(managerId.trim()) && Number(managerId.trim()) > 0;

  return (
    <div className="flex flex-col gap-4 p-4 lg:p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-3xl">
          <h1 className="text-lg font-semibold">{tx("Squad Draft", "ลองจัดทีม (Squad Draft)")}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {tx(
              "Build a what-if squad and compare its published expected points. Position and club limits apply; the displayed cost is advisory.",
              "ลองจัดทีม 15 ตัวในฝันหรือดึงทีมปัจจุบันมาลองขยับเปลี่ยนตัว เทียบแต้มคาดการณ์ (xP) ล่วงหน้าได้เลย (จำกัดโควตาตำแหน่งและทีมละไม่เกิน 3 คนตามกติกาจริง ส่วนงบราคาโชว์ไว้ช่วยกะคร่าวๆ ไม่ล็อกการทดลองครับ)",
            )}
          </p>
        </div>
        <div className="text-right text-xs text-muted-foreground">
          <p>{state.forecast.season} · GW{state.loadedGws[0]}–GW{state.loadedGws.at(-1)}</p>
          <p>
            {tx("Forecast as of", "คำนวณเมื่อ")} {state.forecast.as_of?.replace("T", " ").slice(0, 16) ?? "unavailable"} UTC
          </p>
          <details className="mt-2 max-w-sm">
            <summary className="cursor-pointer">{tx("Draft rules and forecast record", "ดูกติกาดราฟต์และรอบโมเดล")}</summary>
            <div className="mt-2 space-y-1 break-words">
              <p>Forecast {state.forecast.run_id}</p>
              <p>Squad rules: {state.plan.display_label} · {state.auditPlan.rules_snapshot.season}</p>
              <p>{tx("Cost is shown but never blocks an experimental draft. Nothing here re-runs or replaces the optimizer.", "ราคารวมแสดงไว้ช่วยเช็กงบเฉยๆ จัดเกินงบเพื่อทดลองเทียบตัวได้เต็มที่ครับ")}</p>
              {!hostedStatic && <p>An optimizer handoff starts from that run's optimized first-week squad; you can then edit it freely.</p>}
            </div>
          </details>
        </div>
      </div>

      {storageWarning && (
        <p
          role="status"
          className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200"
        >
          {storageWarning}
        </p>
      )}

      {handoffNotice && (
        <p
          role="status"
          className="rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/30 dark:text-emerald-200"
        >
          {handoffNotice} This is now an editable browser draft.
        </p>
      )}

      <section
        className="rounded-xl border bg-card p-4 shadow-sm"
        aria-labelledby="manager-draft-import-heading"
        aria-busy={managerImporting}
      >
        <div className="flex items-start gap-2">
          <UserRoundSearch className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden />
          <div>
            <h2 id="manager-draft-import-heading" className="font-semibold">
              {hostedStatic
                ? tx("Import your public FPL team", "ดึงทีม FPL ล่าสุดของคุณเข้ามาจัดต่อ")
                : tx("Import your current FPL team", "ดึงทีม FPL ปัจจุบันของคุณ")}
            </h2>
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-muted-foreground">
              {hostedStatic
                ? tx(
                    "Enter your Manager ID to load the latest 15 players FPL has made public after a deadline. Unrevealed transfers for the next GW are not included. No FPL login is needed. Your editable draft stays in this browser.",
                    "แค่กรอก Manager ID ก็ดึง 15 นักเตะจากเดดไลน์ล่าสุดมาตั้งต้นได้เลย ไม่ต้องล็อกอินรหัสผ่าน! (หมายเหตุ: ตัวที่คุณเพิ่งกดย้ายล่วงหน้าสำหรับวีคถัดไปที่ FPL ยังไม่เปิดเผยจะยังไม่ติดมานะ มาขยับเปลี่ยนเพิ่มเองด้านล่างได้ และข้อมูลดราฟต์จะเก็บไว้ในเบราว์เซอร์เครื่องคุณเท่านั้น)",
                  )
                : "This shortcut fetches your current 15 and replaces this browser draft only after every player maps into the exact forecast and recorded squad rules. It does not optimize transfers or create a suggestion; use Plan Builder for that."}
            </p>
          </div>
        </div>
        {hostedStatic && !publicManagerImportUrl() && (
          <p className="mt-3 rounded-lg border border-sky-200 bg-sky-50 p-3 text-xs text-sky-800 dark:border-sky-900 dark:bg-sky-950/30 dark:text-sky-200">
            Online Manager ID import has not been enabled on this site yet. You can build and save
            a draft manually below; an unavailable import never replaces your draft.
          </p>
        )}
        <form
          className={cn("mt-3 grid items-end gap-2", hostedStatic ? "sm:grid-cols-[minmax(0,20rem)_auto] sm:justify-start" : "md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto]")}
          onSubmit={(event) => {
            event.preventDefault();
            void importManagerTeam(state);
          }}
        >
          <div className="w-full max-w-xs">
            <label htmlFor="draft-manager-id" className="text-xs font-medium">
              FPL manager ID
            </label>
            <Input
              id="draft-manager-id"
              className="mt-1"
              inputMode="numeric"
              autoComplete="off"
              value={managerId}
              aria-invalid={managerId.length > 0 && !managerIdValid}
              aria-describedby="draft-manager-id-hint"
              disabled={managerImporting}
              onChange={(event) => {
                setManagerId(event.target.value);
                setManagerImportError(null);
              }}
              placeholder="e.g. 123456"
            />
            <p id="draft-manager-id-hint" className="mt-1 text-[10px] text-muted-foreground">
              {managerId.trim() && !managerIdValid
                ? "Use 1-10 digits and a value greater than zero."
                : "The number in fantasy.premierleague.com/entry/{id}."}
            </p>
          </div>
          {!hostedStatic && <div className="w-full max-w-xs">
            <label htmlFor="draft-plan-server-token" className="text-xs font-medium">
              Plan server token{" "}
              <span className="font-normal text-muted-foreground">(LAN only)</span>
            </label>
            <Input
              id="draft-plan-server-token"
              type="password"
              autoComplete="off"
              className="mt-1 font-mono"
              value={serverToken}
              disabled={managerImporting}
              onChange={(event) => {
                setServerToken(event.target.value);
                setTokenStorageWarning(null);
              }}
              placeholder="leave blank on this computer"
            />
            <button
              type="button"
              className="mt-1 text-[10px] font-medium text-primary underline-offset-2 hover:underline disabled:opacity-50"
              disabled={managerImporting}
              onClick={() => {
                setTokenStorageWarning(
                  rememberPlanServerToken(serverToken)
                    ? null
                    : "Token storage is unavailable; this tab will keep using it.",
                );
              }}
            >
              Remember token on this browser
            </button>
          </div>}
          <Button type="submit" disabled={!managerIdValid || managerImporting || (hostedStatic && !publicManagerImportUrl())}>
            {managerImporting ? (
              <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
            ) : (
              <UserRoundSearch className="size-3.5" aria-hidden />
            )}
            {managerImporting ? "Fetching team…" : hostedStatic ? "Fetch public team" : "Fetch current team"}
          </Button>
        </form>
        {tokenStorageWarning && !hostedStatic && (
          <p role="status" className="mt-2 text-xs text-amber-700 dark:text-amber-300">
            {tokenStorageWarning}
          </p>
        )}
        {managerImportError && (
          <p role="alert" className="mt-2 text-xs text-destructive">
            {managerImportError} Your existing draft was kept unchanged.
          </p>
        )}
        {publicPreview && (
          <div className="mt-3 space-y-1 rounded-lg border bg-muted/20 p-3 text-xs" aria-label="Imported public team">
            <p><strong>Official FPL public picks · {publicPreview.season} GW{publicPreview.picks_event}</strong></p>
            <p>Fetched {publicPreview.captured_at.replace("T", " ").slice(0, 16)} UTC. Next planning GW{publicPreview.planning_gw}.</p>
            <p>Transfers not yet public are excluded. This is not authenticated live ownership. Bank, selling values and free transfers are unavailable here; draft costs use the published forecast prices.</p>
            {publicPreview.active_chip && <p className="font-medium">Chip in the source GW: {publicPreview.active_chip}. A Free Hit squad is temporary and may differ from the permanent team.</p>}
          </div>
        )}
        {managerPreview && (
          <div
            className="mt-3 grid gap-2 rounded-lg border bg-muted/20 p-3 text-xs sm:grid-cols-2 lg:grid-cols-4"
            aria-label="Imported manager values"
          >
            <p>
              <span className="block text-muted-foreground">Captured team</span>
              <strong>{managerPreview.entry_name || `Manager #${managerPreview.manager_id}`}</strong>
              {" · "}picks GW{managerPreview.picks_event}
            </p>
            <p>
              <span className="block text-muted-foreground">Current selling value</span>
              <strong>{formatPrice(managerPreview.squad_selling_value_tenths)}</strong>
            </p>
            <p>
              <span className="block text-muted-foreground">Bank</span>
              <strong>{formatPrice(managerPreview.bank_tenths)}</strong>
            </p>
            <p>
              <span className="block text-muted-foreground">Free transfers for GW{managerPreview.planning_gw}</span>
              <strong>{managerPreview.free_transfers_available}</strong>
              {" · "}{managerPreview.free_transfers_source}
            </p>
            <p className="sm:col-span-2 lg:col-span-4 text-muted-foreground">
              Selling value and bank are manager-capture values. Prices and totals in the draft
              table remain advisory now-costs from forecast {state.forecast.run_id.slice(0, 12)}…
            </p>
          </div>
        )}
      </section>

      <section className="rounded-xl border bg-card p-4 shadow-sm" aria-label="Draft status">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={structure.isComplete ? "default" : "outline"}>
              {structure.isComplete ? <Check className="size-3" /> : null}
              {structure.selectedCount}/{state.rules.squadSize} players
            </Badge>
            {state.rules.positions.map(({ position, squad }) => (
              <Badge key={position} variant="outline">
                {position} {structure.positionCounts[position] ?? 0}/{squad}
              </Badge>
            ))}
            <Badge variant="outline">max {state.rules.maximumPerClub} per club</Badge>
            <Badge variant="outline">seed: {seedSource.replace("_", " ")}</Badge>
          </div>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={selected.length === 0 || managerImporting}
            onClick={() => {
              persistSelection(state, [], "manual", null);
              setManagerPreview(null);
              setPublicPreview(null);
              setHandoffNotice(null);
            }}
          >
            <RotateCcw className="size-3.5" /> Clear draft
          </Button>
        </div>
        <div
          className={cn(
            "mt-3 flex items-start gap-2 rounded-lg border px-3 py-2 text-sm",
            overBudget
              ? "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-100"
              : "border-border bg-muted/30 text-muted-foreground",
          )}
        >
          {overBudget && <CircleAlert className="mt-0.5 size-4 shrink-0" />}
          <p>
            Advisory forecast now-cost <span className="font-semibold text-foreground">{formatPrice(totals.totalCostTenths)}</span>
            {overBudget
              ? ` — ${formatPrice((totals.totalCostTenths ?? 0) - state.rules.budgetTenths)} above the recorded ${formatPrice(state.rules.budgetTenths)} budget. This is allowed here for planning.`
              : ` · recorded budget ${formatPrice(state.rules.budgetTenths)}. Affordability is advisory on this page.`}
          </p>
        </div>
      </section>

      <section aria-labelledby="draft-table-heading" className="space-y-2">
        <div>
          <h2 id="draft-table-heading" className="font-semibold">{tx("Your selected players", "ขุมกำลัง 15 ตัวที่คุณเลือกไว้")}</h2>
          <p className="text-xs text-muted-foreground">
            {tx(
              "Raw player xP only. Positions stay grouped; sorting ranks players within each position and never changes the totals in the final row.",
              "แสดงค่า xP รายคนแยกตามตำแหน่ง กดเรียงลำดับภายในแต่ละตำแหน่งเพื่อเทียบฟอร์มกันได้เลย",
            )}
          </p>
        </div>
        <DraftSquadTable
          selected={selected}
          rules={state.rules}
          loadedGws={state.loadedGws}
          disabled={managerImporting}
          onRemove={(code) =>
            persistSelection(state, selected.filter((player) => player.code !== code))
          }
        />
      </section>

      <section
        className="rounded-xl border bg-card p-4 shadow-sm"
        aria-labelledby="chip-screen-heading"
      >
        <h2 id="chip-screen-heading" className="font-semibold">{tx("Loaded-horizon chip screen", "สแกนจังหวะน่าลุ้นกดตัวช่วย (Chip Screen)")}</h2>
        <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
          {tx(
            `Descriptive xP context for GW${state.loadedGws[0]}–GW${state.loadedGws.at(-1)} only — not a chip recommendation. It does not know chip inventory, later fixtures, future availability, autosubs, selling values, or your live team.`,
            `ส่องตัวเลข xP ของชุด 15 คนนี้ในช่วง GW${state.loadedGws[0]}–GW${state.loadedGws.at(-1)} เผื่อช่วยเล็งจังหวะ Bench Boost หรือ Triple Captain เบื้องต้น (เป็นตัวเลขช่วยสกรีนเฉยๆ ไม่ใช่คำสั่งกดชิปนะครับ เพราะยังไม่ได้รวมโปรแกรมไกลกว่านี้หรือสิทธิ์ชิปที่เหลือของคุณ)`,
          )}
        </p>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <div className="rounded-lg border bg-muted/20 p-3">
            <p className="text-xs font-medium text-muted-foreground">Bench Boost screen</p>
            {lineupContext.highestBenchXpGameweek ? (
              <p className="mt-1 text-sm">
                Highest measured bench after choosing the best legal XI: <strong>GW{lineupContext.highestBenchXpGameweek.gw}</strong>{" "}
                at <strong>{formatXp(lineupContext.highestBenchXpGameweek.benchXp)} xP</strong>.
                This ignores autosubs and every gameweek beyond the loaded horizon.
              </p>
            ) : (
              <p className="mt-1 text-sm text-muted-foreground">
                Complete a structurally legal {state.rules.squadSize}-player squad to screen the
                projected bench gameweeks. Unknown xP makes that gameweek unavailable.
              </p>
            )}
          </div>
          <div className="rounded-lg border bg-muted/20 p-3">
            <p className="text-xs font-medium text-muted-foreground">Single-player xP screen</p>
            {screen.highestIndividualPlayerGameweek ? (
              <p className="mt-1 text-sm">
                Highest selected-player fixture-week: <strong>{screen.highestIndividualPlayerGameweek.playerName}</strong>{" "}
                in <strong>GW{screen.highestIndividualPlayerGameweek.gw}</strong> at{" "}
                <strong>{formatXp(screen.highestIndividualPlayerGameweek.expectedPoints)} xP</strong>.
                This is only a Triple Captain shortlist signal.
              </p>
            ) : (
              <p className="mt-1 text-sm text-muted-foreground">
                Add a player to begin the single-player screen.
              </p>
            )}
          </div>
        </div>
      </section>

      <section className="rounded-xl border bg-card p-4 shadow-sm" aria-labelledby="add-player-heading">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 id="add-player-heading" className="font-semibold">{tx("Add players", "เลือกนักเตะเข้าทีม")}</h2>
            <p className="text-xs text-muted-foreground">
              {tx(
                "Full priced roster for the exact selected optimizer forecast vintage.",
                "ค้นหาและกดบวกนักเตะเข้าดราฟต์เพื่อเทียบแต้มรวม 5 นัดหน้าได้เลย",
              )}
            </p>
          </div>
          <Input
            aria-label="Search Squad Draft players"
            className="w-full sm:w-72"
            placeholder="Search player, club, or position"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setPage(0);
            }}
          />
        </div>
        <div className="mt-3 rounded-lg border bg-muted/20 p-3">
          <PlayerFiltersBar
            filters={filters}
            teams={teams}
            showFormWindow={false}
            onChange={(next) => {
              setFilters(next);
              setPage(0);
            }}
          />
        </div>

        <div className="mt-3">
          <DraftPager
            page={safePage}
            pageCount={pageCount}
            total={candidates.length}
            placement="top"
            onChange={setPage}
          />
          <ul aria-label="Squad Draft player list" className="grid gap-2 lg:grid-cols-2">
            {visibleCandidates.map(({ player, projection }) => {
              const guard = userDraftSelectionGuard(selected, player, state.rules);
              const isSelected = guard.reason === "duplicate_player";
              const reason = guardReasonLabel(guard.reason);
              return (
                <li
                  key={player.code}
                  className={cn(
                    "flex min-w-0 items-center gap-2 rounded-lg border p-2",
                    guard.reason === "duplicate_player" &&
                      "border-emerald-300 bg-emerald-50/70 dark:border-emerald-800 dark:bg-emerald-950/20",
                  )}
                >
                  <PlayerPhoto code={player.code} name={player.web_name} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{player.web_name}</p>
                    <p className="truncate text-[11px] text-muted-foreground">
                      {player.team_short_name} · {player.position} · {formatPrice(player.now_cost)}
                    </p>
                    <AvailabilityBadge player={player} />
                  </div>
                  <div className="shrink-0 text-right">
                    <p className="text-sm font-semibold tabular-nums">
                      {formatXp(projection.totalFiveGameweeksXp)}
                    </p>
                    <p className="text-[9px] text-muted-foreground">5-GW xP</p>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    variant={isSelected ? "outline" : "default"}
                    disabled={managerImporting || (!isSelected && !guard.allowed)}
                    title={isSelected ? `Remove ${player.web_name} from draft` : reason}
                    aria-label={
                      isSelected
                        ? `Remove ${player.web_name} from draft`
                        : guard.allowed
                          ? `Add ${player.web_name}`
                          : `${player.web_name}: ${reason}`
                    }
                    aria-pressed={isSelected}
                    onClick={() =>
                      persistSelection(
                        state,
                        isSelected
                          ? selected.filter((selectedPlayer) => selectedPlayer.code !== player.code)
                          : [...selected, player],
                      )
                    }
                  >
                    {isSelected ? (
                      <Check className="size-3.5" />
                    ) : (
                      <Plus className="size-3.5" />
                    )}
                    {isSelected ? "Selected" : "Add"}
                  </Button>
                </li>
              );
            })}
          </ul>
          {visibleCandidates.length === 0 && (
            <p className="py-8 text-center text-sm text-muted-foreground">
              No priced players match these filters.
            </p>
          )}
          <DraftPager
            page={safePage}
            pageCount={pageCount}
            total={candidates.length}
            placement="bottom"
            onChange={setPage}
          />
        </div>
      </section>

      <p className="text-xs leading-relaxed text-muted-foreground">
        Expected points and prices come from the recorded platform forecast vintage. A blank
        gameweek is zero only when that gameweek is inside the loaded horizon; any unknown fixture
        xP propagates as “–”. Current availability is an FPL report for its stated next gameweek,
        separate from the forecast vintage, and never changes this draft’s published xP.
      </p>
    </div>
  );
}
