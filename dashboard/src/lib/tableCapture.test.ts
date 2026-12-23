import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { toSvg } from "html-to-image";
import { captureMediaUrl, playerPhotoUrl, teamBadgeUrl } from "./images";
import {
  captureShareData,
  captureSvgToPng,
  captureTable,
  cloneCaptureContent,
  inlineCaptureImages,
  resetCaptureImageCacheForTests,
} from "./tableCapture";

vi.mock("html-to-image", () => ({ toSvg: vi.fn() }));
beforeEach(() => {
  vi.spyOn(HTMLImageElement.prototype, "src", "set").mockImplementation(function (this: HTMLImageElement, value) {
    this.setAttribute("src", value);
    if (value) queueMicrotask(() => this.dispatchEvent(new Event("load")));
  });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
    drawImage: vi.fn(), save: vi.fn(), translate: vi.fn(), rotate: vi.fn(),
    fillText: vi.fn(), restore: vi.fn(),
  } as unknown as CanvasRenderingContext2D);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(callback => callback(new Blob(["png"], { type: "image/png" })));
});
afterEach(() => { resetCaptureImageCacheForTests(); document.body.replaceChildren(); vi.unstubAllEnvs(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("table image capture", () => {
  it("retains displayed order, missing values and selection while expanding scroll bounds only on the clone", () => {
    const source = document.createElement("div");
    source.style.cssText = "overflow:auto;max-height:80px;width:200px";
    source.innerHTML = '<div style="height:80px;display:flex;flex-direction:column"><table><thead style="position:sticky;top:0"><tr><th>xP</th></tr></thead><tbody><tr><td>Beta —</td></tr><tr><td>Alpha 0</td></tr></tbody></table></div><input type="checkbox"><span hidden>Filtered out</span><span data-capture-exclude>manager-123</span><input type="password" value="secret">';
    document.body.append(source);
    Object.defineProperty(source, "scrollWidth", { value: 900 });
    source.querySelector("input")!.checked = true;
    const before = source.outerHTML;
    const copy = cloneCaptureContent(source);
    expect(copy.textContent).toBe("xPBeta —Alpha 0");
    expect(copy.querySelector("input")!.checked).toBe(true);
    expect(copy.querySelector("input[type=password]")).toBeNull();
    expect(copy.querySelector("thead")!.style.position).toBe("static");
    expect(copy.querySelector("div")!.style.height).toBe("auto");
    expect(copy.style.width).toBe("900px");
    expect(copy.style.maxHeight).toBe("none");
    expect(copy.style.overflow).toBe("visible");
    expect(source.outerHTML).toBe(before);
  });

  it("freezes rows before async rendering and adds a branded timestamp without altering source data", async () => {
    Object.defineProperty(document, "fonts", { configurable: true, value: { ready: Promise.resolve() } });
    const source = document.createElement("div");
    source.textContent = "Arsenal 3 —";
    document.body.append(source);
    vi.mocked(toSvg).mockImplementation(async (sheet, options) => {
      expect(sheet.textContent).toContain("Arsenal 3 —");
      expect(sheet.textContent).not.toContain("Changed filter");
      expect(sheet.textContent).toContain("THE COMET");
      expect(sheet.textContent).toContain("www.thecometfpl.com");
      expect(options?.includeStyleProperties).toEqual([]);
      expect(sheet.textContent).toContain("GW5–14 · Weekly");
      expect(sheet.textContent).toContain("not a data refresh");
      return "data:image/svg+xml,test";
    });
    const result = captureTable(source, { title: "Club calendar", context: "GW5–14 · Weekly", capturedAt: "2026-09-15T09:00:00Z" });
    source.textContent = "Changed filter";
    expect((await result).filename).toBe("the-comet-club-calendar-2026-09-15.png");
    expect(document.body.children).toHaveLength(1);
    expect(source.textContent).toBe("Changed filter");
  });

  it("cleans up after rendering failure and sends only the image/title in a share", async () => {
    Object.defineProperty(document, "fonts", { configurable: true, value: { ready: Promise.resolve() } });
    vi.mocked(toSvg).mockRejectedValueOnce(new Error("render failed"));
    const source = document.createElement("div");
    document.body.append(source);
    await expect(captureTable(source, { title: "Draft", capturedAt: "2026-09-15T09:00:00Z" })).rejects.toThrow("render failed");
    expect(document.body.children).toHaveLength(1);
    const data = captureShareData({ blob: new Blob(["png"]), filename: "draft.png", width: 1, height: 1 }, "Draft");
    expect(Object.keys(data).sort()).toEqual(["files", "title"]);
    expect(data.files![0].name).toBe("draft.png");
    expect(data.files![0].type).toBe("image/png");
  });

  it("finishes with suspended animation frames and an unrelated font that never loads", async () => {
    Object.defineProperty(document, "fonts", { configurable: true, value: { ready: new Promise(() => {}) } });
    const frame = vi.spyOn(window, "requestAnimationFrame").mockImplementation(() => 1);
    vi.mocked(toSvg).mockResolvedValueOnce("data:image/svg+xml,test");
    const source = document.createElement("div");
    document.body.append(source);
    const progress = vi.fn();
    const image = await captureTable(source, { title: "Players", capturedAt: "2026-09-16T02:00:00Z" }, progress);
    expect(image.blob.type).toBe("image/png");
    expect(frame).not.toHaveBeenCalled();
    expect(progress.mock.calls.map(([message]) => message.slice(0, 3))).toEqual(["1/3", "2/3", "3/3"]);
  });

  it("bounds a stuck resource/render and cleans up rather than leaving Preparing forever", async () => {
    vi.useFakeTimers();
    vi.mocked(toSvg).mockImplementationOnce(() => new Promise(() => {}));
    const source = document.createElement("div");
    document.body.append(source);
    const result = captureTable(source, { title: "Players", capturedAt: "2026-09-16T02:00:00Z" });
    const rejection = expect(result).rejects.toThrow("Capture took too long");
    await vi.advanceTimersByTimeAsync(20000);
    await rejection;
    expect(document.body.children).toHaveLength(1);
  });

  it("rejects an aborted PNG render before decoding", async () => {
    const controller = new AbortController();
    controller.abort(new Error("cancelled"));
    await expect(captureSvgToPng("data:image/svg+xml,test", 100, 200, controller.signal)).rejects.toThrow("cancelled");
    expect(HTMLCanvasElement.prototype.toBlob).not.toHaveBeenCalled();
  });

  it("maps club badges and player photos to CORS-safe R2 or local proxy URLs", () => {
    vi.stubEnv("VITE_PUBLIC_DATA_POINTER", "https://data.thecometfpl.com/current.json");
    expect(captureMediaUrl(teamBadgeUrl(3))).toBe("https://data.thecometfpl.com/media/badges/70/t3.png");
    expect(captureMediaUrl(playerPhotoUrl(141746))).toBe("https://data.thecometfpl.com/media/players/110x140/141746.png");
    expect(captureMediaUrl(playerPhotoUrl(141746, 28))).toBe("https://data.thecometfpl.com/media/players/110x140/141746.png");
    expect(captureMediaUrl("https://resources.premierleague.com/premierleague/photos/players/110x140/p141746.png"))
      .toBe("https://data.thecometfpl.com/media/players/110x140/141746.png");
    expect(captureMediaUrl("https://example.com/other.png")).toBeNull();

    vi.stubEnv("VITE_PUBLIC_DATA_POINTER", "");
    expect(captureMediaUrl(teamBadgeUrl(3))).toBe("/fpl-media/premierleague/badges/70/t3.png");
    expect(captureMediaUrl(playerPhotoUrl(141746))).toBe("/fpl-media/premierleague25/photos/players/110x140/141746.png");
    expect(captureMediaUrl(playerPhotoUrl(141746, 28))).toBe("/fpl-media/premierleague25/photos/players/40x40/141746.png");
  });

  it("inlines the R2 portrait for a square avatar in a PNG capture", async () => {
    vi.stubEnv("VITE_PUBLIC_DATA_POINTER", "https://data.thecometfpl.com/current.json");
    const bytes = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(bytes, { headers: { "Content-Type": "image/png" } }),
    );
    const root = document.createElement("div");
    root.innerHTML = `<img src="${playerPhotoUrl(141746, 28)}" data-avatar-fallback="SA">`;
    await inlineCaptureImages(root, new AbortController().signal);
    expect(fetchSpy.mock.calls.map(([url]) => String(url))).toEqual([
      "https://data.thecometfpl.com/media/players/110x140/141746.png",
    ]);
    expect(root.querySelector("img")).toHaveAttribute("src", expect.stringMatching(/^data:image\/png;base64,/));
  });

  it("deduplicates badge fetches, inlines PNG data URLs, and degrades missing photos to monogram chips", async () => {
    vi.stubEnv("VITE_PUBLIC_DATA_POINTER", "https://data.thecometfpl.com/current.json");
    const pngBytes = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/t3.png")) {
        return new Response(pngBytes, { status: 200, headers: { "Content-Type": "image/png" } });
      }
      return new Response("Not found", { status: 404, headers: { "Content-Type": "text/plain" } });
    });

    const root = document.createElement("div");
    root.innerHTML = [
      `<img id="b1" src="${teamBadgeUrl(3)}" data-avatar-fallback="ARS" loading="lazy" decoding="async" style="width:20px;height:20px">`,
      `<img id="b2" src="${teamBadgeUrl(3)}" data-avatar-fallback="ARS" loading="lazy" decoding="async" style="width:14px;height:14px">`,
      `<img id="p1" src="${playerPhotoUrl(999999)}" data-avatar-fallback="BF" loading="lazy" decoding="async" style="width:28px;height:28px">`,
    ].join("");
    document.body.append(root);

    await inlineCaptureImages(root, new AbortController().signal);

    // Two identical Arsenal badges collapse into one network request + one failed player request.
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    const imgs = root.querySelectorAll("img");
    expect(imgs).toHaveLength(2);
    expect(imgs[0].getAttribute("src")).toMatch(/^data:image\/png;base64,/);
    expect(imgs[1].getAttribute("src")).toBe(imgs[0].getAttribute("src"));
    expect(imgs[0].hasAttribute("loading")).toBe(false);
    expect(imgs[0].hasAttribute("decoding")).toBe(false);

    // Missing player photo degrades to a monogram chip instead of a blank hole.
    const fallbackChip = root.querySelector("span");
    expect(fallbackChip?.textContent).toBe("BF");

    // Second capture reuses cached badge data URL with zero additional badge fetches.
    const second = document.createElement("div");
    second.innerHTML = `<img src="${teamBadgeUrl(3)}" data-avatar-fallback="ARS">`;
    await inlineCaptureImages(second, new AbortController().signal);
    expect(fetchSpy).toHaveBeenCalledTimes(2);
    expect(second.querySelector("img")!.getAttribute("src")).toMatch(/^data:image\/png;base64,/);
  });
});
