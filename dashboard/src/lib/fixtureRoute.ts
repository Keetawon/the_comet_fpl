export type FixtureTab = "projections" | "matchups" | "calendar" | "matrix";

export function canonicalFixtureHash(hash: string): string {
  const [route, query] = hash.split("?", 2);
  if (route !== "#gw-analysis" && route !== "#score-prediction") return hash;
  const params = new URLSearchParams(query);
  params.set("tab", "matchups");
  return `#fixtures?${params}`;
}

export function fixtureRoute(hash: string): { tab: FixtureTab; gw: number | null } {
  const [route, query] = canonicalFixtureHash(hash).split("?", 2);
  const params = new URLSearchParams(route === "#fixtures" ? query : "");
  const tab = params.get("tab");
  const gw = Number(params.get("gw"));
  return {
    tab: tab === "matchups" || tab === "calendar" || tab === "matrix" ? tab : "projections",
    gw: Number.isInteger(gw) && gw >= 1 && gw <= 38 ? gw : null,
  };
}
