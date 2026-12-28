/**
 * Reliable Cloudflare Cron dispatcher for GitHub Actions `official-fpl-refresh.yml`.
 *
 * GitHub Actions `on: schedule` routinely drops ~80% of hourly runs (4-11h gaps),
 * pushing `live-fpl/current.json` past Matchday's 90-minute safety limit.
 * This scheduled-only Worker checks the public R2 pointer's `Last-Modified` header
 * with a lightweight HEAD request (< 1ms CPU, safe on Workers Free tier) and dispatches
 * `official-fpl-refresh.yml` on `main` whenever the feed is stale or unreadable.
 *
 * No public HTTP routes, no R2 write credentials, no Facebook credentials, and no
 * duplication of the Python validation/publication pipeline.
 */
export interface Env {
  GITHUB_DISPATCH_TOKEN: string;
  GITHUB_REPOSITORY: string;
  WORKFLOW_FILE: string;
  WORKFLOW_REF: string;
  LIVE_FPL_URL: string;
  MIN_AGE_MINUTES: string;
}

export interface ScheduledEventLike {
  readonly cron: string;
  readonly scheduledTime: number;
}

export interface ExecutionContextLike {
  waitUntil(promise: Promise<unknown>): void;
}

export interface SchedulerResult {
  readonly action: "skipped" | "dispatched";
  readonly reason: string;
  readonly ageMinutes: number | null;
  readonly lastModified: string | null;
  readonly dispatchStatus: number | null;
}

const REPO_PATTERN = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const WORKFLOW_PATTERN = /^[A-Za-z0-9_.-]+\.ya?ml$/;
const ALLOWED_LIVE_FPL_ORIGIN = "https://data.thecometfpl.com";
const ALLOWED_LIVE_FPL_PATH = "/live-fpl/current.json";
const HEAD_TIMEOUT_MS = 8_000;
const DISPATCH_TIMEOUT_MS = 10_000;

interface ValidatedConfig {
  readonly token: string;
  readonly repo: string;
  readonly workflow: string;
  readonly ref: string;
  readonly liveFplUrl: string;
  readonly minAgeMinutes: number;
}

function validateConfig(env: Env): ValidatedConfig {
  const token = typeof env.GITHUB_DISPATCH_TOKEN === "string" ? env.GITHUB_DISPATCH_TOKEN.trim() : "";
  if (!token) {
    throw new Error("GITHUB_DISPATCH_TOKEN secret is required.");
  }
  const repo = typeof env.GITHUB_REPOSITORY === "string" ? env.GITHUB_REPOSITORY.trim() : "";
  if (!REPO_PATTERN.test(repo)) {
    throw new Error("GITHUB_REPOSITORY must be owner/repo.");
  }
  const workflow = typeof env.WORKFLOW_FILE === "string" ? env.WORKFLOW_FILE.trim() : "";
  if (!WORKFLOW_PATTERN.test(workflow)) {
    throw new Error("WORKFLOW_FILE must be a YAML workflow filename.");
  }
  const ref = typeof env.WORKFLOW_REF === "string" ? env.WORKFLOW_REF.trim() : "";
  if (ref !== "main") {
    throw new Error("WORKFLOW_REF must remain pinned to main.");
  }
  const rawUrl = typeof env.LIVE_FPL_URL === "string" ? env.LIVE_FPL_URL.trim() : "";
  let parsedUrl: URL;
  try {
    parsedUrl = new URL(rawUrl);
  } catch {
    throw new Error("LIVE_FPL_URL must be a valid HTTPS URL.");
  }
  if (parsedUrl.origin !== ALLOWED_LIVE_FPL_ORIGIN || parsedUrl.pathname !== ALLOWED_LIVE_FPL_PATH || parsedUrl.search) {
    throw new Error("LIVE_FPL_URL must target the fixed public live-fpl pointer.");
  }
  const minAgeMinutes = Number(env.MIN_AGE_MINUTES);
  if (!Number.isSafeInteger(minAgeMinutes) || minAgeMinutes < 5 || minAgeMinutes > 85) {
    throw new Error("MIN_AGE_MINUTES must be an integer between 5 and 85.");
  }
  return { token, repo, workflow, ref, liveFplUrl: parsedUrl.toString(), minAgeMinutes };
}

interface FreshnessCheck {
  readonly fresh: boolean;
  readonly reason: string;
  readonly ageMinutes: number | null;
  readonly lastModified: string | null;
}

async function checkFreshness(
  liveFplUrl: string,
  minAgeMinutes: number,
  fetcher: typeof fetch,
  now: Date,
): Promise<FreshnessCheck> {
  try {
    const response = await fetcher(liveFplUrl, {
      method: "HEAD",
      headers: { "Cache-Control": "no-cache" },
      redirect: "manual",
      signal: AbortSignal.timeout(HEAD_TIMEOUT_MS),
    });
    await response.body?.cancel();
    if (response.status !== 200) {
      return { fresh: false, reason: `head_status_${response.status}`, ageMinutes: null, lastModified: null };
    }
    const lastModified = response.headers.get("Last-Modified");
    if (!lastModified) {
      return { fresh: false, reason: "missing_last_modified", ageMinutes: null, lastModified: null };
    }
    const parsedMs = Date.parse(lastModified);
    if (!Number.isFinite(parsedMs)) {
      return { fresh: false, reason: "invalid_last_modified", ageMinutes: null, lastModified };
    }
    const ageMinutes = Math.round(((now.getTime() - parsedMs) / 60_000) * 10) / 10;
    if (ageMinutes < 0) {
      return { fresh: false, reason: "future_last_modified", ageMinutes, lastModified };
    }
    if (ageMinutes < minAgeMinutes) {
      return { fresh: true, reason: "fresh", ageMinutes, lastModified };
    }
    return { fresh: false, reason: "stale", ageMinutes, lastModified };
  } catch {
    return { fresh: false, reason: "head_error", ageMinutes: null, lastModified: null };
  }
}

export async function runScheduledRefresh(
  env: Env,
  fetcher: typeof fetch = fetch,
  now: Date = new Date(),
): Promise<SchedulerResult> {
  const config = validateConfig(env);
  const check = await checkFreshness(config.liveFplUrl, config.minAgeMinutes, fetcher, now);
  if (check.fresh) {
    console.log(
      JSON.stringify({
        event: "official_fpl_refresh_skipped",
        reason: check.reason,
        age_minutes: check.ageMinutes,
        min_age_minutes: config.minAgeMinutes,
        last_modified: check.lastModified,
      }),
    );
    return {
      action: "skipped",
      reason: check.reason,
      ageMinutes: check.ageMinutes,
      lastModified: check.lastModified,
      dispatchStatus: null,
    };
  }

  const dispatchUrl = `https://api.github.com/repos/${config.repo}/actions/workflows/${config.workflow}/dispatches`;
  const response = await fetcher(dispatchUrl, {
    method: "POST",
    headers: {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${config.token}`,
      "Content-Type": "application/json",
      "User-Agent": "the-comet-fpl-official-scheduler",
      "X-GitHub-Api-Version": "2022-11-28",
    },
    body: JSON.stringify({ ref: config.ref }),
    redirect: "manual",
    signal: AbortSignal.timeout(DISPATCH_TIMEOUT_MS),
  });
  await response.body?.cancel();

  if (response.status !== 204) {
    console.error(
      JSON.stringify({
        event: "official_fpl_refresh_dispatch_failed",
        reason: check.reason,
        age_minutes: check.ageMinutes,
        dispatch_status: response.status,
        workflow: config.workflow,
        ref: config.ref,
      }),
    );
    throw new Error(`GitHub workflow dispatch failed with HTTP ${response.status}.`);
  }

  console.log(
    JSON.stringify({
      event: "official_fpl_refresh_dispatched",
      reason: check.reason,
      age_minutes: check.ageMinutes,
      last_modified: check.lastModified,
      dispatch_status: response.status,
      workflow: config.workflow,
      ref: config.ref,
    }),
  );
  return {
    action: "dispatched",
    reason: check.reason,
    ageMinutes: check.ageMinutes,
    lastModified: check.lastModified,
    dispatchStatus: response.status,
  };
}

export function handleFetch(): Response {
  return new Response("Not found.", {
    status: 404,
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
    },
  });
}

export default {
  fetch: (): Response => handleFetch(),
  scheduled: (_controller: ScheduledEventLike, env: Env, ctx: ExecutionContextLike): void => {
    ctx.waitUntil(runScheduledRefresh(env));
  },
};
