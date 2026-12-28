// @vitest-environment node
import { afterEach, describe, expect, it, vi } from "vitest";
import worker, {
  handleFetch,
  runScheduledRefresh,
  type Env,
  type ExecutionContextLike,
} from "./official-fpl-scheduler";

const NOW = new Date("2026-12-28T11:17:00Z");

function baseEnv(overrides: Partial<Env> = {}): Env {
  return {
    GITHUB_DISPATCH_TOKEN: "synthetic_dispatch_token_do_not_log",
    GITHUB_REPOSITORY: "Keetawon/the_comet_fpl",
    WORKFLOW_FILE: "official-fpl-refresh.yml",
    WORKFLOW_REF: "main",
    LIVE_FPL_URL: "https://data.thecometfpl.com/live-fpl/current.json",
    MIN_AGE_MINUTES: "25",
    ...overrides,
  };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("official FPL refresh Cloudflare cron scheduler", () => {
  it("skips dispatch when the public R2 pointer is already fresh", async () => {
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const fetcher = vi.fn<typeof fetch>(async () =>
      new Response(null, {
        status: 200,
        headers: { "Last-Modified": "Mon, 28 Dec 2026 11:02:00 GMT" },
      }),
    );

    const result = await runScheduledRefresh(baseEnv(), fetcher, NOW);

    expect(result).toEqual({
      action: "skipped",
      reason: "fresh",
      ageMinutes: 15,
      lastModified: "Mon, 28 Dec 2026 11:02:00 GMT",
      dispatchStatus: null,
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0]?.[0]).toBe("https://data.thecometfpl.com/live-fpl/current.json");
    expect(fetcher.mock.calls[0]?.[1]).toMatchObject({ method: "HEAD", redirect: "manual" });
    expect(logSpy).toHaveBeenCalledTimes(1);
    expect(String(logSpy.mock.calls[0]?.[0])).not.toContain("synthetic_dispatch_token");
  });

  it("dispatches official-fpl-refresh.yml on main when the pointer is stale", async () => {
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(null, {
          status: 200,
          headers: { "Last-Modified": "Mon, 28 Dec 2026 10:43:00 GMT" },
        }),
      )
      .mockResolvedValueOnce(new Response(null, { status: 204 }));

    const result = await runScheduledRefresh(baseEnv(), fetcher, NOW);

    expect(result).toEqual({
      action: "dispatched",
      reason: "stale",
      ageMinutes: 34,
      lastModified: "Mon, 28 Dec 2026 10:43:00 GMT",
      dispatchStatus: 204,
    });
    expect(fetcher).toHaveBeenCalledTimes(2);
    const [dispatchUrl, init] = fetcher.mock.calls[1] ?? [];
    expect(dispatchUrl).toBe(
      "https://api.github.com/repos/Keetawon/the_comet_fpl/actions/workflows/official-fpl-refresh.yml/dispatches",
    );
    expect(init).toMatchObject({
      method: "POST",
      redirect: "manual",
      body: JSON.stringify({ ref: "main" }),
    });
    expect(init?.headers).toMatchObject({
      Accept: "application/vnd.github+json",
      Authorization: "Bearer synthetic_dispatch_token_do_not_log",
      "X-GitHub-Api-Version": "2022-11-28",
    });
    expect(String(logSpy.mock.calls[0]?.[0])).not.toContain("synthetic_dispatch_token");
  });

  it.each([
    ["missing Last-Modified", new Response(null, { status: 200 }), "missing_last_modified"],
    ["future Last-Modified", new Response(null, { status: 200, headers: { "Last-Modified": "Mon, 28 Dec 2026 11:30:00 GMT" } }), "future_last_modified"],
    ["redirect on HEAD", new Response(null, { status: 302, headers: { Location: "https://evil.example/" } }), "head_status_302"],
    ["R2 503", new Response(null, { status: 503 }), "head_status_503"],
  ])("falls back to dispatching when HEAD check returns %s", async (_label, headResponse, expectedReason) => {
    vi.spyOn(console, "log").mockImplementation(() => {});
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(headResponse)
      .mockResolvedValueOnce(new Response(null, { status: 204 }));

    const result = await runScheduledRefresh(baseEnv(), fetcher, NOW);
    expect(result.action).toBe("dispatched");
    expect(result.reason).toBe(expectedReason);
    expect(fetcher).toHaveBeenCalledTimes(2);
  });

  it("dispatches when HEAD throws a transport error", async () => {
    vi.spyOn(console, "log").mockImplementation(() => {});
    const fetcher = vi.fn<typeof fetch>()
      .mockRejectedValueOnce(new Error("timeout"))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));

    const result = await runScheduledRefresh(baseEnv(), fetcher, NOW);
    expect(result.action).toBe("dispatched");
    expect(result.reason).toBe("head_error");
  });

  it("fails explicitly and never leaks token when GitHub rejects dispatch", async () => {
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const fetcher = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 500 }))
      .mockResolvedValueOnce(new Response("Unauthorized", { status: 401 }));

    await expect(runScheduledRefresh(baseEnv(), fetcher, NOW)).rejects.toThrow("HTTP 401");
    expect(errSpy).toHaveBeenCalledTimes(1);
    expect(String(errSpy.mock.calls[0]?.[0])).not.toContain("synthetic_dispatch_token");
  });

  it.each([
    ["missing token", { GITHUB_DISPATCH_TOKEN: "   " }],
    ["invalid repo", { GITHUB_REPOSITORY: "Keetawon/the_comet_fpl/extra" }],
    ["non-yaml workflow", { WORKFLOW_FILE: "../evil.sh" }],
    ["non-main ref", { WORKFLOW_REF: "feature/test" }],
    ["unexpected pointer URL", { LIVE_FPL_URL: "https://evil.example/live-fpl/current.json" }],
    ["query string on pointer URL", { LIVE_FPL_URL: "https://data.thecometfpl.com/live-fpl/current.json?x=1" }],
    ["age above safety limit", { MIN_AGE_MINUTES: "95" }],
    ["age too small", { MIN_AGE_MINUTES: "1" }],
  ])("fails closed on invalid config: %s", async (_label, override) => {
    const fetcher = vi.fn<typeof fetch>();
    await expect(runScheduledRefresh(baseEnv(override), fetcher, NOW)).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("rejects all public HTTP requests with 404 no-store and wires scheduled via ctx.waitUntil", async () => {
    const response = handleFetch();
    expect(response.status).toBe(404);
    expect(response.headers.get("Cache-Control")).toBe("no-store");
    expect(worker.fetch().status).toBe(404);

    const waitUntil = vi.fn();
    const ctx: ExecutionContextLike = { waitUntil };
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(null, {
        status: 200,
        headers: { "Last-Modified": new Date().toUTCString() },
      }),
    );
    vi.spyOn(console, "log").mockImplementation(() => {});

    worker.scheduled({ cron: "17,47 * * * *", scheduledTime: Date.now() }, baseEnv(), ctx);
    expect(waitUntil).toHaveBeenCalledTimes(1);
    await waitUntil.mock.calls[0]?.[0];
    expect(fetchSpy).toHaveBeenCalledTimes(1);
  });
});
