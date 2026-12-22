import type { PlayerDecision, PlayerRecord } from "@/data/types";
import fixture from "./datedAvailability.json";

export const { run, cases } = fixture;

export function decisionPlayer(base: PlayerRecord, scenario = cases[0]): PlayerRecord {
  const { player, decision } = scenario;
  return {
    ...base,
    ...player,
    season: run.season,
    fixtures: player.fixtures.map(leg => ({ ...base.fixtures[0], ...leg })),
    decision: {
      schema_version: 1, player_model: "comet_v3_full_engine", forecast_role: "primary",
      recorded_at: base.as_of, bootstrap_known_at: base.as_of, next_gw: run.gw_from, recent: null,
      ...decision as Pick<PlayerDecision, "notice_kind" | "notice_date" | "weeks">,
    },
  };
}
