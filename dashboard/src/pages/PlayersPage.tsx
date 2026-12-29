// Players page: the player-form pivot. One row per player of the SELECTED vintage (the
// export carries every recorded run -- the vintage selector picks one, so players never
// repeat), merging an exact cross-season range of ended actuals with the vintage's
// per-fixture xP. The table and expanded history share the same observed endpoints,
// defaulting to the latest five published GWs. The recent comparison is local to each row.

import { useEffect, useMemo, useRef, useState } from "react";
import type { SortingState } from "@tanstack/table-core";
import { LoaderCircle, RotateCcw, UserRoundSearch } from "lucide-react";
import { PlayerDecisionComparison } from "@/components/PlayerDecisionComparison";
import { DecisionBasis } from "@/components/DecisionBasis";
import { eligibleDecision, sumDecisionWeeks, type DecisionRun, type XpBasis } from "@/lib/playerDecisions";
import { DifficultyLegend } from "@/components/DifficultyLegend";
import { FilterBar, type FilterState } from "@/components/FilterBar";
import { FilterPanel } from "@/components/FilterPanel";
import { InsightSummaryPanel } from "@/components/InsightSummaryPanel";
import {
  INITIAL_PLAYER_FILTERS,
  PlayerFiltersBar,
  matchesPlayerFilters,
  type PlayerFilters,
  type PlayerMultiFilters,
  type PlayerPosition,
} from "@/components/PlayerFiltersBar";
import { PlayerStatTable, type PlayerStatRow } from "@/components/PlayerStatTable";
import { PlayerFixtureHistory } from "@/components/PlayerFixtureHistory";
import { VintageSelect } from "@/components/VintageSelect";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  loadFixtureMatrix,
  loadNextGw,
  loadPlayerActuals,
  loadPlayerHorizons,
  loadPlayerProvisionalActuals,
  loadPlayers,
  loadSummary,
} from "@/data/load";
import type { DashboardManifest, NextGwPlan, PlayerHorizonsRecord, PlayerObservedActualsRecord, PlayerRecord, TeamRecord } from "@/data/types";
import type { ColorSource } from "@/lib/difficulty";
import { currentAvailability } from "@/lib/availability";
import { buildOpponentStrength, opponentStrengthForView } from "@/lib/opponentStrength";
import {
  actualGameweekLabel,
  actualGameweeksChronological,
  aggregateObservedPoints,
  aggregatePlayerActuals,
  averageBpsPerAppearance,
  averageExpectedAssistsPer30PlusMatch,
  averageExpectedGoalInvolvementsPer30PlusMatch,
  averageExpectedGoalsConcededPerAppearance,
  averageExpectedGoalsPer30PlusMatch,
  averageMinutesPerAppearance,
  averageObservedCountPerAppearance,
  averageObservedPointsPerAppearance,
  latestPlayerActualDetails,
  mergePlayerActualRecords,
} from "@/lib/playerActuals";
import { indexPlayerHorizons, playerHorizon } from "@/lib/playerHorizons";
import { fetchManagerTeamMembers, type ManagerTeamPreview } from "@/lib/planServer";
import { loadPlanServerToken } from "@/lib/planServerToken";
import { fetchPublicManagerTeam, publicManagerImportUrl, publicSquadMembers, type PublicManagerSquad } from "@/lib/publicManagerTeam";
import { rawPlayerGameweekXp } from "@/lib/userDraft";
import { defaultVintageRunId, vintageOptions } from "@/lib/vintage";
import { useLanguage } from "@/lib/i18n";
import {
  compactInsightScope,
  insightFact,
  maxPriceTenthsScope,
  minPriceTenthsScope,
  playerPositionScope,
  publishedInsightProvenance,
} from "@/lib/insights";

interface ActualRange {
  fromIndex: number;
  toIndex: number;
}

type ManagerSquadFilter = {
  playerCodes: ReadonlySet<number>;
} & ({ source: "local"; preview: ManagerTeamPreview } | { source: "public"; preview: PublicManagerSquad });

const PLAYERS_TABLE_INITIAL_SORTING: SortingState = [{ id: "gwFromXp", desc: true }];
const INITIAL_PLAYER_MULTI_FILTERS: PlayerMultiFilters = {
  playerCodes: [],
  positions: [],
  teamCodes: [],
};

function matchesPlayerMultiFilters(player: PlayerRecord, filters: PlayerMultiFilters): boolean {
  if (filters.playerCodes.length > 0 && !filters.playerCodes.includes(player.code)) return false;
  if (
    filters.positions.length > 0 &&
    !filters.positions.includes(player.position as PlayerPosition)
  )
    return false;
  if (filters.teamCodes.length > 0 && !filters.teamCodes.includes(player.team_code)) return false;
  return true;
}

function initialManagerId(): string {
  try {
    return window.localStorage.getItem("fpl-manager-id") ?? "";
  } catch {
    return "";
  }
}

function managerSquadForRun(
  preview: ManagerTeamPreview,
  runPlayers: readonly PlayerRecord[],
  runGwFrom: number,
): ManagerSquadFilter {
  if (preview.planning_gw !== runGwFrom) {
    throw new Error(
      `The fetched squad is for GW${preview.planning_gw}, but the selected forecast starts at GW${runGwFrom}. Select the current forecast vintage and fetch the squad again.`,
    );
  }
  const playersByCode = new Map(runPlayers.map((player) => [player.code, player]));
  const mismatched = preview.players.filter((managerPlayer) => {
    const forecastPlayer = playersByCode.get(managerPlayer.code);
    return (
      forecastPlayer == null ||
      forecastPlayer.position !== managerPlayer.position ||
      forecastPlayer.team_code !== managerPlayer.team_code ||
      forecastPlayer.now_cost !== managerPlayer.now_cost
    );
  });
  if (mismatched.length > 0) {
    throw new Error(
      "All 15 manager-squad players must match the selected forecast vintage. Select the current vintage and fetch the squad again.",
    );
  }
  return {
    source: "local",
    preview,
    playerCodes: new Set(preview.players.map((player) => player.code)),
  };
}

function previousSeason(season: string): string | null {
  const matched = /^(\d{4})-(\d{2})$/.exec(season);
  if (matched == null) return null;
  const start = Number(matched[1]);
  return `${start - 1}-${String(start % 100).padStart(2, "0")}`;
}

function latestFiveActualRange(gameweekCount: number): ActualRange | null {
  if (gameweekCount === 0) return null;
  return {
    fromIndex: Math.max(0, gameweekCount - 5),
    toIndex: gameweekCount - 1,
  };
}

type PageState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | {
      status: "ready";
      players: PlayerRecord[];
      playerActuals: PlayerObservedActualsRecord[];
      provisionalCapturedAt: string | null;
      playerHorizons: PlayerHorizonsRecord[];
      teams: TeamRecord[];
      plans: NextGwPlan[];
      manifest: DashboardManifest | null;
      manifestRuns: DecisionRun[];
      easeVersion: string;
      gwFrom: number;
      gwTo: number;
      defaultRunId: string;
    };

export function PlayersPage() {
  const { tx } = useLanguage();
  const hostedStatic = import.meta.env.VITE_HOSTED_STATIC === "true";
  const managerImportEnabled = !hostedStatic || publicManagerImportUrl() !== null;
  const [state, setState] = useState<PageState>({ status: "loading" });
  const [runId, setRunId] = useState<string | null>(null);
  const [preferredBasis, setPreferredBasis] = useState<Exclude<XpBasis, "raw">>("adjusted");
  const [colorSource, setColorSource] = useState<ColorSource>("opponent");
  const [filters, setFilters] = useState<FilterState | null>(null);
  const [playerFilters, setPlayerFilters] = useState<PlayerFilters>(INITIAL_PLAYER_FILTERS);
  const [playerMultiFilters, setPlayerMultiFilters] = useState<PlayerMultiFilters>(
    INITIAL_PLAYER_MULTI_FILTERS,
  );
  const [customRange, setActualRange] = useState<ActualRange | null>(null);
  const [managerId, setManagerId] = useState(() => hostedStatic ? "" : initialManagerId());
  const [managerSquad, setManagerSquad] = useState<ManagerSquadFilter | null>(null);
  const [managerLoading, setManagerLoading] = useState(false);
  const [managerError, setManagerError] = useState<string | null>(null);
  const managerRequestRef = useRef(0);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      loadPlayers(),
      loadPlayerActuals(),
      loadPlayerProvisionalActuals(),
      loadPlayerHorizons(),
      loadFixtureMatrix(),
      loadNextGw(),
      loadSummary(),
    ])
      .then(([playersData, actualsData, provisionalActuals, horizonsData, teamsData, nextGw, summary]) => {
        if (cancelled) return;
        // The manifest owns run bounds when present. Without it, the validated horizon
        // vectors are authoritative: fixture arrays omit blank weeks and may be empty.
        const horizonRuns = new Map<string, DecisionRun>();
        for (const player of horizonsData.players) {
          const first = player.horizons[0];
          const last = player.horizons.at(-1);
          if (!first || !last || horizonRuns.has(player.run_id)) continue;
          horizonRuns.set(player.run_id, {
            as_of: playersData.players.find(p => p.run_id === player.run_id && p.season === player.season)?.as_of ?? "",
            run_id: player.run_id,
            season: player.season,
            gw_from: first.gw_to,
            gw_to: last.gw_to,
          });
        }
        const runs =
          playersData.manifest?.runs ??
          [...horizonRuns.values()].sort((a, b) => a.run_id.localeCompare(b.run_id));
        const defaultRun = defaultVintageRunId(
          runs,
          nextGw.plans,
          summary.latest_run?.run_id ?? null,
        );
        const runRecords = playersData.players.filter((p) => p.run_id === defaultRun);
        const defaultRunRecord = runs.find((run) => run.run_id === defaultRun);
        const gwFrom = defaultRunRecord?.gw_from ?? 1;
        const gwTo = defaultRunRecord?.gw_to ?? 1;
        const first = runRecords[0] ?? playersData.players[0];
        setState({
          status: "ready",
          players: playersData.players,
          playerActuals: mergePlayerActualRecords(
            actualsData.players,
            provisionalActuals.players,
          ),
          provisionalCapturedAt: provisionalActuals.captured_at,
          playerHorizons: horizonsData.players,
          teams: teamsData.teams,
          plans: nextGw.plans,
          manifest: playersData.manifest,
          manifestRuns: runs,
          easeVersion:
            playersData.manifest?.ease_index_formula_version ?? teamsData.easeIndexFormulaVersion,
          gwFrom,
          gwTo,
          defaultRunId: defaultRun ?? first?.run_id ?? "",
        });
        setRunId(defaultRun ?? first?.run_id ?? null);
        setFilters({ view: "overall", venue: "all", gwFrom, gwTo });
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

  useEffect(
    () => () => {
      managerRequestRef.current += 1;
    },
    [],
  );

  const runPlayers = useMemo(
    () =>
      state.status === "ready"
        ? state.players.filter((p) => p.run_id === (runId ?? state.defaultRunId))
        : [],
    [state, runId],
  );

  const runTeams = useMemo(
    () =>
      state.status === "ready"
        ? state.teams.filter((t) => t.run_id === (runId ?? state.defaultRunId))
        : [],
    [state, runId],
  );

  const opponentStrength = useMemo(() => buildOpponentStrength(runTeams), [runTeams]);
  // Under the opponent source the chip colour follows the analytical view: the opponent's
  // defence strength in Attack and its attack strength in Defense. The headline stays xP.
  const opponentIndexOf = useMemo(
    () => (teamCode: number) =>
      opponentStrengthForView(opponentStrength.get(teamCode), filters?.view ?? "overall"),
    [opponentStrength, filters?.view],
  );

  const teams = useMemo(() => {
    const seen = new Map<number, string>();
    for (const p of runPlayers) if (!seen.has(p.team_code)) seen.set(p.team_code, p.team_short_name);
    return [...seen.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  }, [runPlayers]);

  const horizonIndex = useMemo(
    () => indexPlayerHorizons(state.status === "ready" ? state.playerHorizons : []),
    [state],
  );

  const selectedRun = useMemo(() => {
    if (state.status !== "ready") return null;
    const activeRunId = runId ?? state.defaultRunId;
    return state.manifestRuns.find((run) => run.run_id === activeRunId) ?? null;
  }, [state, runId]);

  // Choose a single basis for the run before applying any player or private squad filter.
  const decisions = useMemo(() => new Map(runPlayers.map(player =>
    [player, eligibleDecision(player, selectedRun)])), [runPlayers, selectedRun]);
  const enriched = [...decisions.values()].some(Boolean);
  const xpBasis: XpBasis = enriched && filters?.venue === "all" ? preferredBasis : "raw";
  const basisLabel = xpBasis === "adjusted" ? tx("Adjusted", "ปรับแล้ว")
    : xpBasis === "conditional" ? tx("If available", "ถ้าพร้อมลงเล่น") : tx("Raw", "ดิบ");

  const rollingActualSeasons = useMemo(() => {
    if (selectedRun == null) return [];
    const previous = previousSeason(selectedRun.season);
    return [selectedRun.season, ...(previous == null ? [] : [previous])];
  }, [selectedRun]);

  const rollingActualRecords = useMemo(() => {
    if (state.status !== "ready") return [];
    const codes = new Set(runPlayers.map((player) => player.code));
    const seasons = new Set(rollingActualSeasons);
    return state.playerActuals.filter(
      (record) => codes.has(record.code) && seasons.has(record.season),
    );
  }, [rollingActualSeasons, runPlayers, state]);
  const rollingActualsByCode = useMemo(() => {
    const recordsByCode = new Map<number, PlayerObservedActualsRecord[]>();
    for (const record of rollingActualRecords) {
      const existing = recordsByCode.get(record.code);
      if (existing == null) recordsByCode.set(record.code, [record]);
      else existing.push(record);
    }
    return recordsByCode;
  }, [rollingActualRecords]);
  const actualGameweeks = useMemo(
    () => actualGameweeksChronological(rollingActualRecords, rollingActualSeasons),
    [rollingActualRecords, rollingActualSeasons],
  );
  // Render the correct default on the first ready frame, including after a vintage switch.
  const actualRange = useMemo(
    () => customRange ?? latestFiveActualRange(actualGameweeks.length),
    [customRange, actualGameweeks.length],
  );
  const selectedActualGameweeks = useMemo(
    () =>
      actualRange == null ||
      actualRange.fromIndex < 0 ||
      actualRange.toIndex >= actualGameweeks.length ||
      actualRange.fromIndex > actualRange.toIndex
        ? []
        : actualGameweeks.slice(actualRange.fromIndex, actualRange.toIndex + 1),
    [actualGameweeks, actualRange],
  );
  const actualFrom = selectedActualGameweeks[0] ?? null;
  const actualTo = selectedActualGameweeks.at(-1) ?? null;
  const selectedActualsIncludeProvisional = selectedActualGameweeks.some(
    (gameweek) => gameweek.outcome_status === "provisional",
  );

  const cumulativeOutcomesAvailable =
    filters != null &&
    selectedRun != null &&
    filters.venue === "all" &&
    filters.gwFrom === selectedRun.gw_from;

  const latestWeeks = useMemo(() => actualGameweeks.slice(-5), [actualGameweeks]);
  const historyPresets = [
    ...[3, 5, 10].map((count) => ({
      label: tx(`Last ${count}`, `${count} GW หลัง`),
      fromIndex: actualGameweeks.length - count,
    })),
    {
      label: tx("Season", "ฤดูกาลนี้"),
      fromIndex: actualGameweeks.findIndex((week) => week.season === selectedRun?.season),
    },
  ];

  useEffect(() => {
    if (selectedRun == null) return;
    setFilters((current) =>
      current == null || (current.gwFrom === selectedRun.gw_from && current.gwTo === selectedRun.gw_to)
        ? current
        : {
            ...current,
            gwFrom: selectedRun.gw_from,
            gwTo: selectedRun.gw_to,
          },
    );
  }, [selectedRun]);

  // Observed stats depend on the player filters and Actual endpoints only. Changing
  // a forecast GW, venue, or view must not rescan two seasons of observations.
  const observedPlayers = useMemo(() => {
    const minimumMinutesPerGame =
      playerFilters.minMinutes === "" ? null : Number(playerFilters.minMinutes);
    const sharedFilters = { ...playerFilters, minMinutes: "" };
    const wanted = runPlayers.filter(
      (player) =>
        (managerSquad == null || managerSquad.playerCodes.has(player.code)) &&
        matchesPlayerFilters(player, sharedFilters, "current") &&
        matchesPlayerMultiFilters(player, playerMultiFilters),
    );
    return wanted.map((player) => {
      const selectedActuals = latestPlayerActualDetails(
        rollingActualsByCode.get(player.code) ?? [],
        selectedActualGameweeks,
      );
      const observedPoints = aggregateObservedPoints(selectedActuals);
      const observedPointsPerAppearance =
        averageObservedPointsPerAppearance(selectedActuals);
      return {
        player,
        actualDetails: selectedActuals,
        form: aggregatePlayerActuals(selectedActuals),
        bpsPerAppearance: averageBpsPerAppearance(selectedActuals),
        minutesPerAppearance: averageMinutesPerAppearance(selectedActuals),
        savesPerAppearance: averageObservedCountPerAppearance(selectedActuals, "saves"),
        defensiveContributionPerAppearance: averageObservedCountPerAppearance(
          selectedActuals,
          "defensive_contribution",
        ),
        expectedGoalsConcededPerAppearance: averageExpectedGoalsConcededPerAppearance(selectedActuals),
        expectedGoalsPer30PlusMatch: averageExpectedGoalsPer30PlusMatch(selectedActuals),
        expectedAssistsPer30PlusMatch: averageExpectedAssistsPer30PlusMatch(selectedActuals),
        expectedGoalInvolvementsPer30PlusMatch: averageExpectedGoalInvolvementsPer30PlusMatch(selectedActuals),
        observedPointsPerAppearance: observedPointsPerAppearance.pointsPerAppearance,
        pointsPerAppearanceProvisional: observedPointsPerAppearance.includesProvisional,
        observedPoints: observedPoints.points,
        actualPointsProvisional: observedPoints.includesProvisional,
      };
    })
      .filter(
        ({ minutesPerAppearance }) =>
          minimumMinutesPerGame == null ||
          (Number.isFinite(minimumMinutesPerGame) &&
            minutesPerAppearance != null &&
            minutesPerAppearance >= minimumMinutesPerGame),
      );
  }, [
    runPlayers,
    playerFilters,
    playerMultiFilters,
    selectedActualGameweeks,
    rollingActualsByCode,
    managerSquad,
  ]);

  const rows: PlayerStatRow[] = useMemo(() => {
    if (!filters) return [];
    return observedPlayers.map((observed) => {
      const { player } = observed;
      const filtered = player.fixtures
        .filter(
          (f) =>
            f.gw >= filters.gwFrom &&
            f.gw <= filters.gwTo &&
            (filters.venue === "all" ||
              (filters.venue === "home" ? f.was_home === true : f.was_home === false)),
        )
        .sort((a, b) => a.gw - b.gw || (a.kickoff_time ?? "").localeCompare(b.kickoff_time ?? ""));
      const xpValues = filtered
        .map((f) => f.expected_points)
        .filter((v): v is number => v != null);
      const horizon = cumulativeOutcomesAvailable
        ? playerHorizon(
            horizonIndex,
            player.run_id,
            player.season,
            player.code,
            filters.gwTo,
          )
        : null;
      const gwFromHorizon = cumulativeOutcomesAvailable
        ? playerHorizon(
            horizonIndex,
            player.run_id,
            player.season,
            player.code,
            filters.gwFrom,
          )
        : null;
      const filteredGwFromXp =
        player.fixtures.length === 0
          ? null
          : rawPlayerGameweekXp({ ...player, fixtures: filtered }, filters.gwFrom);
      // Fixed five-GW value view, across both venues. Cumulative endpoints include
      // blank/double GWs; never present a partial horizon as five gameweeks.
      const fiveGwEnd = filters.gwFrom + 4;
      const fiveGwEndXp = selectedRun != null && fiveGwEnd <= selectedRun.gw_to
        ? playerHorizon(horizonIndex, player.run_id, player.season, player.code, fiveGwEnd)?.xp
        : null;
      const beforeFiveGwXp = filters.gwFrom === selectedRun?.gw_from
        ? 0
        : playerHorizon(horizonIndex, player.run_id, player.season, player.code, filters.gwFrom - 1)?.xp;
      const fiveGwXp = fiveGwEndXp != null && beforeFiveGwXp != null &&
        Number.isFinite(fiveGwEndXp) && Number.isFinite(beforeFiveGwXp)
        ? fiveGwEndXp - beforeFiveGwXp : null;
      const decision = decisions.get(player) ?? null;
      const rangeXp = (to: number, raw: number | null) => xpBasis === "raw"
        ? raw : sumDecisionWeeks(decision, filters.gwFrom, to)[xpBasis];
      const involvement = filters.venue === "all"
        ? player.goal_involvement?.gameweeks.find((row) => row.gw === filters.gwFrom)
        : undefined;
      return {
        ...observed,
        // Suppress the shared detail row's retired prior-season form anchor on this page.
        player: { ...player, form: null },
        filtered,
        decisionWeeks: decision?.weeks,
        gwFromXp: rangeXp(filters.gwFrom, gwFromHorizon?.xp ?? filteredGwFromXp),
        fiveGwXp,
        decisionFiveGwXp: rangeXp(fiveGwEnd, fiveGwXp),
        goalInvolvementProbability: involvement?.probability_ge_2 ?? null,
        goalInvolvementMean5: involvement?.mean_next_5 ?? null,
        totalXp: rangeXp(filters.gwTo, horizon?.xp ?? (xpValues.length ? xpValues.reduce((a, b) => a + b, 0) : null)),
        horizon,
      } satisfies PlayerStatRow;
    });
  }, [observedPlayers, decisions, xpBasis, filters, cumulativeOutcomesAvailable, horizonIndex, selectedRun]);

  const comparisonPlayers = useMemo(() => rows.map(row => row.player), [rows]);

  const managerIdValid =
    /^\d{1,10}$/.test(managerId.trim()) && Number(managerId.trim()) > 0;

  const clearManagerSquad = () => {
    managerRequestRef.current += 1;
    setManagerSquad(null);
    setManagerLoading(false);
    setManagerError(null);
  };

  const importManagerSquad = async () => {
    if (!managerIdValid || state.status !== "ready" || selectedRun == null) {
      setManagerError("Enter a positive FPL manager ID.");
      return;
    }
    const requestId = ++managerRequestRef.current;
    setManagerLoading(true);
    setManagerError(null);
    try {
      let nextSquad: ManagerSquadFilter;
      if (hostedStatic) {
        const preview = await fetchPublicManagerTeam(managerId.trim());
        const members = publicSquadMembers(preview, selectedRun, runPlayers);
        nextSquad = { source: "public", preview, playerCodes: new Set(members.map(player => player.code)) };
      } else {
        const preview = await fetchManagerTeamMembers(managerId.trim(), loadPlanServerToken());
        nextSquad = managerSquadForRun(preview, runPlayers, selectedRun.gw_from);
      }
      if (requestId !== managerRequestRef.current) return;
      setManagerSquad(nextSquad);
      try {
        if (!hostedStatic) window.localStorage.setItem("fpl-manager-id", String(nextSquad.preview.manager_id));
      } catch {
        // The verified squad remains active in component state when storage is unavailable.
      }
    } catch (error: unknown) {
      if (requestId !== managerRequestRef.current) return;
      const message = error instanceof Error ? error.message : String(error);
      setManagerError(
        managerSquad
          ? `${message} The verified My squad filter was kept unchanged.`
          : `${message} The current table scope was kept unchanged.`,
      );
    } finally {
      if (requestId === managerRequestRef.current) setManagerLoading(false);
    }
  };

  if (state.status === "loading") {
    return <p role="status" className="p-6 text-muted-foreground">Loading read models…</p>;
  }
  if (state.status === "error") {
    return (
      <div className="p-6">
        <h1 className="mb-2 text-lg font-semibold">Players</h1>
        <p role="alert" className="max-w-xl text-sm text-destructive">{state.message}</p>
      </div>
    );
  }
  if (!state.players.length) {
    return (
      <div className="p-6">
        <h1 className="mb-2 text-lg font-semibold">Players</h1>
        <p className="max-w-xl text-sm text-muted-foreground">
          No recorded forecast vintages in this export. Generate one first (see
          dashboard/README.md).
        </p>
      </div>
    );
  }

  const activeRunId = runId ?? state.defaultRunId;
  const activeRun = runPlayers[0];
  const changeVintage = (nextRunId: string) => {
    if (nextRunId === activeRunId) return;
    const nextPlayers = state.players.filter((player) => player.run_id === nextRunId);
    const nextPlayerCodes = new Set(nextPlayers.map((player) => player.code));
    const nextTeamCodes = new Set(nextPlayers.map((player) => player.team_code));
    setPlayerMultiFilters((current) => ({
      playerCodes: current.playerCodes.filter((code) => nextPlayerCodes.has(code)),
      positions: current.positions,
      teamCodes: current.teamCodes.filter((code) => nextTeamCodes.has(code)),
    }));
    const hadManagerScope = managerSquad != null;
    const cancelledManagerFetch = managerLoading;
    managerRequestRef.current += 1;
    setManagerLoading(false);
    setManagerSquad(null);
    setManagerError(
      hadManagerScope || cancelledManagerFetch
        ? "The My squad filter was cleared because the forecast vintage changed. Fetch the squad again to verify all 15 players."
        : null,
    );
    setPreferredBasis("adjusted");
    setActualRange(null);
    setRunId(nextRunId);
  };
  const clearFilters = () => {
    setFilters({
      view: "overall",
      venue: "all",
      gwFrom: selectedRun?.gw_from ?? state.gwFrom,
      gwTo: selectedRun?.gw_to ?? state.gwTo,
    });
    setPlayerFilters({ ...INITIAL_PLAYER_FILTERS });
    setPlayerMultiFilters({ ...INITIAL_PLAYER_MULTI_FILTERS });
    clearManagerSquad();
    setActualRange(null);
  };
  const rankedRows = [...rows]
    .filter((row): row is PlayerStatRow & { totalXp: number } => row.totalXp != null)
    .sort((left, right) => right.totalXp - left.totalXp || left.player.code - right.player.code);
  const topXp = rankedRows[0];
  const actualRows = rows.filter((row) => row.form != null);
  const measuredActualPoints = actualRows
    .filter(
      (row): row is PlayerStatRow & { observedPoints: number } =>
        row.observedPoints != null,
    )
    .sort(
      (left, right) =>
        right.observedPoints - left.observedPoints ||
        left.player.code - right.player.code,
    );
  const actualPointsLeader = measuredActualPoints[0];
  const flaggedCount = rows.filter(
    (row) => row.player.availability_status != null && row.player.availability_status !== "a",
  ).length;
  const insightFacts = [
    insightFact(
      "coverage.filtered_players",
      "coverage",
      tx(
        `${rows.length} players match the visible filters. ${rows.length - rankedRows.length} have no ${basisLabel} xP value in this scope.`,
        `พบนักเตะ ${rows.length} คน ไม่มีค่า xP (${basisLabel}) ในช่วงนี้ ${rows.length - rankedRows.length} คน`,
      ),
      ["players.json", "player_horizons.json"],
    ),
    ...(topXp ? [
      insightFact(
        "rank.highest_xp",
        "rank",
        tx(
          `${topXp.player.web_name} has the highest visible ${basisLabel} xP total at ${topXp.totalXp.toFixed(3)} from GW${filters?.gwFrom} through GW${filters?.gwTo}.`,
          `${topXp.player.web_name} มี xP (${basisLabel}) รวมสูงสุดในตาราง ${topXp.totalXp.toFixed(3)} ช่วง GW${filters?.gwFrom}–${filters?.gwTo}`,
        ),
        ["players.json", "player_horizons.json"],
      ),
    ] : []),
    insightFact(
      "coverage.flagged_overlay",
      "coverage",
      `${flaggedCount} visible players carry a non-available status in the selected forecast vintage.`,
      ["players.json"],
    ),
    insightFact(
      "coverage.selected_season_actuals",
      "coverage",
      actualFrom == null || actualTo == null
        ? "No ended player observations are published for the current/prior-season scope."
        : `${actualRows.length} visible players have observations from ${actualGameweekLabel(actualFrom)} through ${actualGameweekLabel(actualTo)}${selectedActualsIncludeProvisional ? "; provisional rows may still change" : ""}.`,
      selectedActualsIncludeProvisional
        ? ["player_actuals.json", "player_provisional_actuals.json"]
        : ["player_actuals.json"],
    ),
    ...(actualPointsLeader ? [
      insightFact(
        "rank.current_actual_points",
        "rank",
        `${actualPointsLeader.player.web_name} leads measured observed points in the selected range with ${actualPointsLeader.observedPoints}${selectedActualsIncludeProvisional ? "; provisional fixtures use raw FPL points and may change" : ""}.`,
        selectedActualsIncludeProvisional
          ? ["player_actuals.json", "player_provisional_actuals.json"]
          : ["player_actuals.json"],
      ),
    ] : []),
  ];
  const insightCaveats = [
    xpBasis === "raw"
      ? "Raw xP totals sum already-published player-fixture values or select an exact cumulative endpoint."
      : tx("Only complete ranges of stored weekly estimates are ranked.", "จัดอันดับเฉพาะช่วงที่มีค่าคาดการณ์ครบทุก GW"),
    tx("The table omits overlapping cumulative probabilities.", "ตารางนี้ไม่แสดงความน่าจะเป็นสะสมที่มีช่วงเวลาทับซ้อนกัน"),
    "Current FPL availability is separate reporting context; forecast status facts and raw xP retain the selected vintage.",
    "Actual endpoints use exact ended season/GW keys from the forecast season and its immediate predecessor.",
    ...(selectedActualsIncludeProvisional
      ? [
          "Provisional rows come from ended fixtures in the latest live capture. Raw FPL points, bonus, BPS, and other stats may change; prediction monitoring remains finalized-only.",
        ]
      : []),
    ...(managerSquad
      ? [
          managerSquad.source === "public"
            ? "My squad uses the latest publicly revealed FPL picks; unrevealed transfers are excluded and Free Hit picks can be temporary. It only filters published rows and changes no statistic."
            : "My squad membership comes from a private local manager capture and only filters already-published player rows; it does not change any statistic.",
        ]
      : []),
  ];
  const multiSelectInsightUnavailableReason =
    playerMultiFilters.playerCodes.length > 0
      ? "AI explanation is unavailable while specific player names are selected because that scope is not part of the typed public insight contract. Deterministic facts remain available."
      : playerMultiFilters.positions.length > 1 || playerMultiFilters.teamCodes.length > 1
        ? "AI explanation is unavailable while multiple positions or teams are selected because the renderer accepts only one of each. Deterministic facts remain available."
        : undefined;
  const unavailablePlayerInsightReason =
    playerFilters.hideUnavailable && runPlayers.some((player) => currentAvailability(player)?.status === "u")
      ? "AI explanation is unavailable while unavailable players are hidden because this display filter is outside the renderer contract. Deterministic facts use the visible players."
      : playerFilters.availabilityStatuses.length > 0
        ? "AI explanation is unavailable while current FPL availability filters are active because the renderer uses forecast-vintage status. Deterministic facts remain available."
        : undefined;
  const provisionalInsightUnavailableReason = selectedActualsIncludeProvisional
    ? "AI explanation is unavailable while the selected Actual range includes provisional fixtures. Deterministic facts remain available, and prediction monitoring remains finalized-only."
    : undefined;
  const minutesPerGameInsightUnavailableReason =
    playerFilters.minMinutes === ""
      ? undefined
      : "AI explanation is unavailable while Min min/g is active because that selected-Actual-range metric is not part of the typed public insight contract. Deterministic facts remain available.";
  const currentPriceInsightUnavailableReason = playerFilters.minPrice !== "" || playerFilters.maxPrice !== ""
    ? "AI explanation is unavailable while current FPL price filters are active because the renderer uses forecast-vintage prices. Deterministic facts remain available."
    : undefined;

  return (
    <div className="flex flex-col gap-3 p-4 lg:p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-lg font-semibold">{tx("Players", "ส่องสถิตินักเตะ")}</h1>
        <div className="flex flex-wrap items-center gap-3">
          <VintageSelect
            options={vintageOptions(state.manifestRuns, state.plans)}
            value={activeRunId}
            onChange={changeVintage}
          />
          <p className="text-xs text-muted-foreground">
            {tx(`${runPlayers.length} players`, `นักเตะทั้งหมด ${runPlayers.length} คน`)} · {tx("as of", "คำนวณเมื่อ")}{" "}
            {activeRun?.as_of?.replace("T", " ").slice(0, 16)} UTC · {tx("forecast season", "ซีซัน")}{" "}
            {activeRun?.season}
          </p>
        </div>
      </div>

      <DecisionBasis basis={xpBasis} venueOnly={enriched && filters?.venue !== "all"} onChange={setPreferredBasis} />

      <div className="rounded-lg border bg-card p-2">
        <DifficultyLegend
          colorSource={colorSource}
          onColorSourceChange={setColorSource}
          easeIndexFormulaVersion={state.easeVersion}
          defenceScaleNote="Defence view colours on the club's defence ease index (higher = the club concedes less)."
          view={filters?.view ?? "overall"}
        />
        <p className="mt-1 text-xs text-muted-foreground">
          {xpBasis !== "raw" ? tx(
            "Each GW shows one xP total across all fixtures. Colours follow the selected source. Published whole-gameweek GA probabilities stay the same when you switch xP basis. A dash means no estimate.",
            "แต่ละ GW แสดง xP รวมทุกนัดเพียงครั้งเดียว สีอิงตามแหล่งที่เลือก ความน่าจะเป็น GA ที่เผยแพร่ครอบคลุมทั้ง GW และไม่เปลี่ยนตามวิธีแสดง xP ขีดหมายถึงไม่มีค่าประมาณ",
          ) : tx(
            "Observed form columns follow Overall, Attack, or Defense. Chip headline is fixture xP; its colour follows the selected source (under Opponent strength: the opponent's overall strength, their defence strength in Attack, or their attack strength in Defense). GW columns are the pivot -- one per gameweek, two chips in a double gameweek.",
            "สลับแท็บ 'ภาพรวม / เกมรุก / เกมรับ' เพื่อส่องสถิติจริงตามมุมที่อยากเจาะ ตัวเลขบนป้ายโปรแกรมด้านขวาคือแต้มคาดการณ์ (xP) รายนัด ส่วนสีป้ายบอกความยากของคู่แข่งในนัดนั้น (ถ้ามีเกมเบิ้ล DGW จะโชว์ 2 ป้ายซ้อนกันให้เห็นชัดๆ)",
          )}
        </p>
      </div>


      <PlayerDecisionComparison
        key={managerSquad ? "private" : "public"}
        players={comparisonPlayers}
        selectedRun={selectedRun}
        xpBasis={xpBasis}
        venueOnly={enriched && filters?.venue !== "all"}
      />

      <FilterPanel>
        <div className="flex flex-col gap-2">
          {filters && (
            <div className="flex flex-wrap items-start justify-between gap-2">
              <FilterBar
                filters={filters}
                onChange={setFilters}
                minGw={selectedRun?.gw_from ?? state.gwFrom}
                maxGw={selectedRun?.gw_to ?? state.gwTo}
                gameweekLabel={tx("Forecast GWs", "ช่วง GW คาดการณ์")}
              />
              <Button type="button" variant="outline" size="sm" onClick={clearFilters}>
                <RotateCcw className="size-3.5" aria-hidden />
                {tx("Clear filters", "ล้างตัวกรอง")}
              </Button>
            </div>
          )}
          <section
            className="rounded-lg border bg-background/50 p-3"
            aria-labelledby="players-squad-filter-heading"
            aria-busy={managerLoading}
          >
            <div className="flex flex-wrap items-end gap-2">
              <div className="mr-auto min-w-56 max-w-md">
                <h2 id="players-squad-filter-heading" className="text-sm font-medium">
                  {tx("My squad", "ส่องเฉพาะ 15 ตัวในทีมของฉัน")}
                </h2>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {tx(
                    "Filter this table to a verified public FPL squad. Published forecasts and actual stats are unchanged.",
                    "กรอก Manager ID เพื่อกรองดูเฉพาะนักเตะ 15 คนในทีมคุณ เทียบฟอร์มนัดที่ผ่านมาและ xP ล่วงหน้าได้ทันที (ระบบไม่เซฟ ID ทิ้งไว้)",
                  )}
                </p>
              </div>
              <form
                className="flex flex-wrap items-end gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  void importManagerSquad();
                }}
              >
                <div className="w-44">
                  <label htmlFor="players-manager-id" className="text-xs font-medium">
                    FPL manager ID
                  </label>
                  <Input
                    id="players-manager-id"
                    className="mt-1"
                    inputMode="numeric"
                    autoComplete="off"
                    value={managerId}
                    disabled={!managerImportEnabled || managerLoading}
                    aria-invalid={managerId.length > 0 && !managerIdValid}
                    aria-describedby="players-manager-id-hint"
                    placeholder="e.g. 123456"
                    onChange={(event) => {
                      setManagerId(event.target.value);
                      setManagerError(null);
                    }}
                  />
                </div>
                <Button
                  type="submit"
                  size="sm"
                  disabled={!managerImportEnabled || !managerIdValid || managerLoading}
                >
                  {managerLoading ? (
                    <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
                  ) : (
                    <UserRoundSearch className="size-3.5" aria-hidden />
                  )}
                  {managerLoading ? tx("Fetching squad…", "กำลังดึงทีม…") : tx("Show my squad", "ดึงทีมของฉัน")}
                </Button>
                {managerSquad && (
                  <Button type="button" variant="outline" size="sm" onClick={clearManagerSquad}>
                    {tx("Show all players", "กลับไปดูทุกคน")}
                  </Button>
                )}
              </form>
            </div>
            <p id="players-manager-id-hint" className="mt-2 text-[11px] text-muted-foreground">
              {!managerImportEnabled
                ? tx("Online Manager ID import is not configured. All published players remain available.", "โหมดดึงทีมออนไลน์ยังไม่เปิดใช้งาน แต่ยังส่องสถิตินักเตะทุกคนได้ตามปกติครับ")
                : managerId.trim() && !managerIdValid
                  ? tx("Use 1–10 digits and a value greater than zero.", "ใส่เป็นตัวเลข 1–10 หลัก (มากกว่า 0) นะครับ")
                  : tx("Use the number in fantasy.premierleague.com/entry/{id}.", "ดูตัวเลข ID ได้จากลิงก์หน้าทีมของคุณ fantasy.premierleague.com/entry/{id}")}
            </p>
            {managerSquad && (
              <p role="status" className="mt-2 text-xs text-emerald-700 dark:text-emerald-300">
                Verified 15/15 players for{" "}
                {managerSquad.source === "local" ? managerSquad.preview.entry_name || `manager #${managerSquad.preview.manager_id}` : "the latest revealed public picks"}.
                {` ${rows.length} match the other visible filters.`}
              </p>
            )}
            {managerSquad?.source === "public" && (
              <div className="mt-2 space-y-1 text-xs text-muted-foreground" aria-label="Public squad source">
                <p>Official FPL public picks · {managerSquad.preview.season} GW{managerSquad.preview.picks_event}. Next planning GW{managerSquad.preview.planning_gw}. Fetched {new Date(managerSquad.preview.captured_at).toISOString().slice(0, 16).replace("T", " ")} UTC.</p>
                <p>Transfers not yet public are excluded. This is not authenticated live ownership. Published player prices and forecasts stay unchanged; your Manager ID is not saved.</p>
                {managerSquad.preview.active_chip && <p>Chip in the source GW: {managerSquad.preview.active_chip}. A Free Hit squad is temporary and may differ from the permanent team.</p>}
              </div>
            )}
            {managerError && (
              <p role="alert" className="mt-2 text-xs text-destructive">
                {managerError}
              </p>
            )}
          </section>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <PlayerFiltersBar
              filters={playerFilters}
              onChange={setPlayerFilters}
              teams={teams}
              showFormWindow={false}
              priceSource="current"
              minutesFilterKind="selected_actual_per_game"
              multiSelect={{
                players: runPlayers,
                filters: playerMultiFilters,
                onChange: setPlayerMultiFilters,
              }}
            />
            {actualGameweeks.length > 0 && actualRange != null && (
              <div className="flex w-full flex-wrap items-center gap-2 text-sm text-muted-foreground">
                <div className="grid w-full grid-cols-[auto_minmax(0,1fr)] items-center gap-2 md:flex md:w-auto">
                  <span>{tx("Actual from", "สถิติจริงตั้งแต่")}</span>
                  <Select
                    value={String(actualRange.fromIndex)}
                    onValueChange={(value) => setActualRange({
                      fromIndex: Number(value),
                      toIndex: Math.max(Number(value), actualRange.toIndex),
                    })}
                  >
                    <SelectTrigger size="sm" className="w-full text-xs md:w-52" aria-label="Actual from">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {actualGameweeks.map((gameweek, index) => (
                        <SelectItem
                          key={`${gameweek.season}-${gameweek.gw}`}
                          value={String(index)}
                        >
                          {actualGameweekLabel(gameweek)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <span>{tx("Actual to", "ถึง")}</span>
                  <Select
                    value={String(actualRange.toIndex)}
                    onValueChange={(value) => setActualRange({
                      fromIndex: Math.min(actualRange.fromIndex, Number(value)),
                      toIndex: Number(value),
                    })}
                  >
                    <SelectTrigger size="sm" className="w-full text-xs md:w-52" aria-label="Actual to">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {actualGameweeks.map((gameweek, index) => (
                        <SelectItem
                          key={`${gameweek.season}-${gameweek.gw}`}
                          value={String(index)}
                        >
                          {actualGameweekLabel(gameweek)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div
                  role="group"
                  aria-label={tx("History shortcuts", "เลือกช่วงสถิติย้อนหลัง")}
                  className="flex flex-wrap items-center gap-1"
                >
                  {historyPresets.map(({ label, fromIndex }) => {
                    const active = fromIndex >= 0 && actualRange.toIndex === actualGameweeks.length - 1 &&
                      actualRange.fromIndex === fromIndex;
                    return (
                      <Button
                        key={label}
                        type="button"
                        size="sm"
                        className="px-2 text-xs"
                        variant={active ? "default" : "outline"}
                        aria-pressed={active}
                        disabled={fromIndex < 0}
                        onClick={() => setActualRange({ fromIndex, toIndex: actualGameweeks.length - 1 })}
                      >
                        {label}
                      </Button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
          <p className="text-xs text-muted-foreground">
            {tx(
              "Actual from/to sets the history for both the table and expanded players. Forecast GWs control upcoming fixtures and xP.",
              "เลือกช่วงสถิติจริงเพื่อดูทั้งยอดรวมและผลงานรายนัด กดลูกศรหน้าชื่อนักเตะเพื่อเทียบกับ 5 GW ล่าสุด ส่วนช่วง GW คาดการณ์ใช้ดูโปรแกรมและ xP ล่วงหน้า",
            )}
          </p>
          {selectedActualsIncludeProvisional && (
            <p
              role="status"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-100"
            >
              Provisional stats are included from the live capture at{" "}
              {state.provisionalCapturedAt
                ? new Date(state.provisionalCapturedAt).toISOString().replace("T", " ").slice(0, 16)
              : "unknown time"} UTC. These display-only rows are not yet attached to the immutable
              outcome ledger; raw FPL points, bonus, BPS, and other source values may still change.
              They are never scored on prediction-vs-actual pages.
            </p>
          )}
          {actualGameweeks.length === 0 && (
            <p role="status" className="text-xs text-amber-700 dark:text-amber-300">
              No ended player observations are published for the forecast season or its immediate
              predecessor. Observed columns stay unavailable.
            </p>
          )}
        </div>
      </FilterPanel>

      {filters && (
        <PlayerStatTable
          fullscreenLabel={tx("Players table", "ตารางส่องสถิตินักเตะ & แต้มคาดการณ์ (xP)")}
          pageSize={25}
          priceSource="current"
          rows={rows}
          xpBasis={xpBasis}
          view={filters.view}
          colorSource={colorSource}
          gwFrom={filters.gwFrom}
          gwTo={filters.gwTo}
          opponentIndexOf={opponentIndexOf}
          formHeading={
            actualFrom == null || actualTo == null
              ? "Actual unavailable"
              : `Actual ${actualGameweekLabel(actualFrom)}–${actualGameweekLabel(actualTo)}`
          }
          formTitle={
            actualFrom == null || actualTo == null
              ? "No ended current/prior-season observations published"
              : `Observed stats from ${actualGameweekLabel(actualFrom)} through ${actualGameweekLabel(actualTo)}${selectedActualsIncludeProvisional ? "; provisional values may change" : ""}`
          }
          formScopeLabel={
            actualFrom == null || actualTo == null
              ? "No ended current/prior-season GWs"
              : actualFrom.season === actualTo.season && actualFrom.gw === actualTo.gw
                ? actualGameweekLabel(actualFrom)
                : `${actualGameweekLabel(actualFrom)} → ${actualGameweekLabel(actualTo)}`
          }
          formColumnProfile="players"
          showGwFromXp
          renderHistory={({ player, actualDetails }) => (
            <PlayerFixtureHistory
              key={`${player.run_id}:${player.code}:${actualRange?.fromIndex}:${actualRange?.toIndex}`}
              player={player}
              selected={actualDetails ?? []}
              selectedWeeks={selectedActualGameweeks}
              latestWeeks={latestWeeks}
              records={rollingActualsByCode.get(player.code) ?? []}
            />
          )}
          initialSorting={PLAYERS_TABLE_INITIAL_SORTING}
        />
      )}

      <p className="text-xs text-muted-foreground">
        Prices, current availability and chance-of-playing come from the latest published FPL report;
        hover for its gameweek, capture time and news, or expand a player to view them. Legacy
        packages label forecast status with its original date; missing current prices stay unavailable.
        Price filters and sorting use the displayed current prices. Forecast/plan prices and xP stay unchanged. Player-fixture probabilities are
        null until the ledger persists them — never 0. Club λ/ease/CS are the primitives behind
        the chip colour.
      </p>
      <InsightSummaryPanel
        items={insightFacts}
        caveats={insightCaveats}
        remote={{
          page: "players",
          provenance: publishedInsightProvenance(state.manifest, {
            ...selectedRun!,
            as_of: activeRun?.as_of,
          }),
          scope: compactInsightScope({
            gw_from: filters?.gwFrom,
            gw_to: filters?.gwTo,
            actual_season_from: actualFrom?.season,
            actual_gw_from: actualFrom?.gw,
            actual_season_to: actualTo?.season,
            actual_gw_to: actualTo?.gw,
            position: playerPositionScope(playerMultiFilters.positions[0] ?? "all"),
            team_code: playerMultiFilters.teamCodes[0],
            view: filters?.view === "defense" ? "defence" : filters?.view,
            venue: filters?.venue,
            min_price_tenths: minPriceTenthsScope(playerFilters.minPrice),
            max_price_tenths: maxPriceTenthsScope(playerFilters.maxPrice),
            availability: "all", // Current status selections disable this forecast-vintage renderer above.
          }),
          unavailableReason: managerSquad
            ? "AI explanation is unavailable while the private My squad filter is active. Deterministic facts remain available."
            : xpBasis !== "raw"
              ? tx("AI explanation is unavailable for V3 weekly estimates. The summary uses the selected xP basis.",
                "AI ยังไม่รองรับค่ารายสัปดาห์ของ V3 สรุปนี้ใช้ xP ตามที่เลือก")
              : minutesPerGameInsightUnavailableReason ??
              currentPriceInsightUnavailableReason ??
              unavailablePlayerInsightReason ??
              provisionalInsightUnavailableReason ??
              multiSelectInsightUnavailableReason,
          localScopeKey: JSON.stringify({
            runId: activeRunId,
            xpBasis,
            filters,
            playerFilters,
            playerMultiFilters,
            actualRange,
            colorSource,
            managerScope: managerSquad ? "private_manager_squad" : "all_players",
          }),
        }}
      />
    </div>
  );
}
