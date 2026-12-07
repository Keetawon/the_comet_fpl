// Browser-only presentation export. Never fetch a forecast or submit a plan.
import { currentText } from "./i18n";
import { captureMediaUrl } from "./images";

export interface TableCaptureInfo {
  title: string;
  context?: string;
  capturedAt: string;
}

export interface TableCapture {
  blob: Blob;
  width: number;
  height: number;
  filename: string;
}

const TRANSPARENT_PLACEHOLDER =
  "data:image/svg+xml;charset=utf-8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='1' height='1'/%3E";
const MAX_INLINE_IMAGE_BYTES = 512_000;
const MAX_CACHE_ENTRIES = 512;
const MAX_CONCURRENT_IMAGE_FETCHES = 12;

const dataUrlCache = new Map<string, string>();
const inflightDataUrls = new Map<string, Promise<string | null>>();

export function resetCaptureImageCacheForTests(): void {
  dataUrlCache.clear();
  inflightDataUrls.clear();
}

function arrayBufferToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunkSize = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
  }
  return btoa(binary);
}

async function fetchImageDataUrl(url: string, signal: AbortSignal): Promise<string | null> {
  const cached = dataUrlCache.get(url);
  if (cached !== undefined) return cached;
  const existing = inflightDataUrls.get(url);
  if (existing !== undefined) return existing;

  const task = (async () => {
    try {
      const response = await fetch(url, {
        credentials: "omit",
        referrerPolicy: "no-referrer",
        redirect: "error",
        signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]),
      });
      if (!response.ok) return null;
      const contentType = (response.headers.get("Content-Type") ?? "")
        .split(";", 1)[0]
        .trim()
        .toLowerCase();
      if (!contentType.startsWith("image/")) return null;
      const buffer = await response.arrayBuffer();
      if (buffer.byteLength === 0 || buffer.byteLength > MAX_INLINE_IMAGE_BYTES) return null;
      const dataUrl = `data:${contentType};base64,${arrayBufferToBase64(buffer)}`;
      if (dataUrlCache.size >= MAX_CACHE_ENTRIES) {
        const oldest = dataUrlCache.keys().next().value;
        if (oldest !== undefined) dataUrlCache.delete(oldest);
      }
      dataUrlCache.set(url, dataUrl);
      return dataUrl;
    } catch {
      return null;
    } finally {
      inflightDataUrls.delete(url);
    }
  })();

  inflightDataUrls.set(url, task);
  return task;
}

function replaceWithAvatarFallback(img: HTMLImageElement, label: string): void {
  const chip = document.createElement("span");
  chip.setAttribute("aria-hidden", "true");
  chip.style.cssText = img.style.cssText;
  const boxWidth = Number.parseFloat(img.style.width) || 20;
  chip.style.display = "inline-flex";
  chip.style.alignItems = "center";
  chip.style.justifyContent = "center";
  chip.style.fontWeight = "600";
  chip.style.lineHeight = "1";
  chip.style.fontSize = boxWidth <= 16 ? "7px" : boxWidth <= 22 ? "8px" : "9px";
  chip.textContent = label;
  img.replaceWith(chip);
}

/** Pre-fetch and inline club badges and player photos via CORS-safe URLs before SVG
 * serialization so external CDN images without CORS headers render in the exported PNG.
 */
export async function inlineCaptureImages(root: HTMLElement, signal: AbortSignal): Promise<void> {
  const images = Array.from(root.querySelectorAll("img"));
  if (images.length === 0) return;

  const byTargetUrl = new Map<string, HTMLImageElement[]>();
  for (const img of images) {
    const rawSrc = img.getAttribute("src")?.trim() ?? "";
    if (!rawSrc || rawSrc.startsWith("data:")) continue;
    const resolved = img.src || rawSrc;
    if (resolved.startsWith("data:")) continue;
    const targetUrl = captureMediaUrl(resolved) ?? captureMediaUrl(rawSrc) ?? resolved;
    const group = byTargetUrl.get(targetUrl);
    if (group) group.push(img);
    else byTargetUrl.set(targetUrl, [img]);
  }
  if (byTargetUrl.size === 0) return;

  const entries = Array.from(byTargetUrl.entries());
  const results = new Map<string, string | null>();
  let cursor = 0;
  const workerCount = Math.min(MAX_CONCURRENT_IMAGE_FETCHES, entries.length);
  await Promise.all(
    Array.from({ length: workerCount }, async () => {
      while (cursor < entries.length) {
        if (signal.aborted) return;
        const [url] = entries[cursor++];
        results.set(url, await fetchImageDataUrl(url, signal));
      }
    }),
  );
  signal.throwIfAborted();

  const decodes: Promise<unknown>[] = [];
  for (const [url, group] of entries) {
    const dataUrl = results.get(url) ?? null;
    for (const img of group) {
      if (dataUrl !== null) {
        img.removeAttribute("loading");
        img.removeAttribute("decoding");
        img.removeAttribute("srcset");
        img.src = dataUrl;
        if (typeof img.decode === "function") {
          decodes.push(img.decode().catch(() => undefined));
        }
      } else {
        const fallback = img.getAttribute("data-avatar-fallback")?.trim();
        if (fallback) replaceWithAvatarFallback(img, fallback);
        else img.src = TRANSPARENT_PLACEHOLDER;
      }
    }
  }
  if (decodes.length > 0) await Promise.all(decodes);
}

/** Clone the currently rendered rows, including their order and expanded details.
 * Pagination is intentional: capture the current page, never unseen player rows.
 * Inline computed styles retain page-scoped themes without mutating the live table.
 */
export function cloneCaptureContent(source: HTMLElement): HTMLElement {
  const clone = source.cloneNode(true) as HTMLElement;
  const originals = [source, ...source.querySelectorAll<HTMLElement | SVGElement>("*")];
  const copies = [clone, ...clone.querySelectorAll<HTMLElement | SVGElement>("*")];
  originals.forEach((element, index) => {
    const copy = copies[index];
    if (copy !== clone && !clone.contains(copy)) return;
    const style = getComputedStyle(element);
    // Computed longhands already resolve theme variables. Copying the complete
    // theme again on every cell bloats large tables; assign resolved styles once.
    copy.style.cssText = Array.from(style)
      .filter(key => !key.startsWith("--"))
      .map(key => `${key}:${style.getPropertyValue(key)};`).join("");
    copy.removeAttribute("id");
    copy.removeAttribute("autofocus");
    for (const attr of Array.from(copy.attributes)) {
      if (attr.name.startsWith("on")) copy.removeAttribute(attr.name);
    }
    if (element.matches("script, iframe, object, embed, [data-capture-exclude], input[type=password], input[type=hidden]") ||
        style.display === "none" || style.visibility === "hidden" || element.classList.contains("sr-only")) {
      copy.remove();
      return;
    }
    if (style.position === "sticky" || style.position === "fixed") {
      copy.style.position = "static";
      copy.style.inset = "auto";
    }
    if (element.querySelector("table")) {
      // Computed pixel heights on non-scrolling flex ancestors otherwise leave
      // the export footer halfway through a long player table.
      copy.style.height = "auto";
      copy.style.maxHeight = "none";
      copy.style.minHeight = "0";
      copy.style.flex = "0 0 auto";
    }
    // Expand every scroll container, not just the viewport's visible rectangle.
    if (/(auto|scroll|hidden|clip)/.test(style.overflow + style.overflowX + style.overflowY)) {
      copy.style.maxHeight = "none";
      copy.style.height = "auto";
      copy.style.maxWidth = "none";
      copy.style.width = `${Math.max(element.scrollWidth, element.getBoundingClientRect().width)}px`;
      copy.style.overflow = "visible";
      copy.style.flexShrink = "0";
    }
    // Preserve user selections, not the input's initial HTML attributes.
    if (element instanceof HTMLInputElement && copy instanceof HTMLInputElement) {
      copy.value = element.value;
      copy.checked = element.checked;
    }
    if (element instanceof HTMLSelectElement && copy instanceof HTMLSelectElement) copy.value = element.value;
    if (element instanceof HTMLImageElement && copy instanceof HTMLImageElement) {
      copy.loading = "eager";
      copy.decoding = "sync";
      copy.removeAttribute("loading");
      copy.removeAttribute("decoding");
      copy.removeAttribute("srcset");
    }
  });
  clone.style.height = "auto";
  clone.style.maxHeight = "none";
  clone.style.overflow = "visible";
  return clone;
}

/** Canvas conversion must not wait for requestAnimationFrame: opening the preview
 * can hide the source tab and suspend its animation callbacks indefinitely.
 */
export async function captureSvgToPng(svg: string, width: number, height: number, signal: AbortSignal): Promise<Blob> {
  const image = new Image();
  await new Promise<void>((resolve, reject) => {
    const cleanup = () => { image.onload = null; image.onerror = null; signal.removeEventListener("abort", abort); };
    const abort = () => { cleanup(); image.src = ""; reject(signal.reason); };
    image.onload = () => { cleanup(); resolve(); };
    image.onerror = () => { cleanup(); reject(new Error("The browser could not render this image. Try a smaller table view.")); };
    signal.addEventListener("abort", abort, { once: true });
    if (signal.aborted) { abort(); return; }
    image.src = svg;
  });
  signal.throwIfAborted();
  const canvas = document.createElement("canvas");
  const ratio = Math.min(2, Math.sqrt(16_000_000 / (width * height)));
  canvas.width = Math.ceil(width * ratio);
  canvas.height = Math.ceil(height * ratio);
  const context = canvas.getContext("2d");
  if (!context) throw new Error("Image capture is unavailable in this browser.");
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  // Burn the mark into the PNG itself, so cropping the header/footer retains it.
  context.save();
  context.translate(canvas.width / 2, canvas.height / 2);
  context.rotate(-Math.PI / 12);
  context.font = `700 ${Math.min(canvas.width / 18, canvas.height / 3)}px Arial,sans-serif`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.fillStyle = "rgba(180, 83, 9, 0.12)";
  context.fillText("www.thecometfpl.com", 0, 0);
  context.restore();
  return new Promise((resolve, reject) => {
    canvas.toBlob(blob => {
      canvas.width = canvas.height = 0;
      if (blob?.size) resolve(blob);
      else reject(new Error("The browser could not encode this image. Try a smaller table view."));
    }, "image/png");
  });
}

export async function captureTable(source: HTMLElement, info: TableCaptureInfo, progress: (message: string) => void = () => {}): Promise<TableCapture> {
  progress(currentText("1/3 · Expanding the full table width and height…", "1/3 · กำลังกางตารางให้เห็นครบทุกแถวทุกคอลัมน์…"));
  // Freeze the DOM before any await: changing a filter during export cannot mix views.
  const content = cloneCaptureContent(source);
  const stage = document.createElement("div");
  stage.inert = true;
  stage.setAttribute("aria-hidden", "true");
  stage.style.cssText = "position:fixed;left:-100000px;top:0;pointer-events:none;z-index:-1;";
  const sheet = document.createElement("div");
  const background = getComputedStyle(document.body).backgroundColor;
  const foreground = getComputedStyle(document.body).color;
  sheet.style.cssText = `padding:24px;box-sizing:border-box;background:${background};color:${foreground};font:14px 'Geist Variable','IBM Plex Sans Thai','Noto Sans Thai',system-ui,-apple-system,'Segoe UI',Arial,sans-serif;width:max-content;min-width:640px;`;
  const heading = document.createElement("header");
  heading.style.cssText = "border-bottom:3px solid #b45309;padding:0 0 16px;margin-bottom:16px;max-width:1100px;";
  const brand = document.createElement("div");
  brand.textContent = "THE COMET · www.thecometfpl.com";
  brand.style.cssText = "font-size:22px;font-weight:800;letter-spacing:2px;color:#b45309;";
  const title = document.createElement("h1");
  title.textContent = info.title;
  title.style.cssText = "font-size:20px;margin:10px 0 6px;";
  const context = document.createElement("p");
  context.textContent = info.context ?? currentText(
    "Current table view · selected filters and display order",
    "มุมมองตารางตามฟิลเตอร์และการเรียงลำดับที่คุณเลือกไว้ตอนนี้",
  );
  context.style.cssText = "margin:0;line-height:1.5;overflow-wrap:anywhere;";
  heading.append(brand, title, context);
  const footer = document.createElement("footer");
  footer.style.cssText = "border-top:1px solid #b45309;padding-top:12px;margin-top:18px;font-size:12px;line-height:1.6;";
  footer.textContent = currentText(
    `www.thecometfpl.com · Captured ${info.capturedAt} · Image capture time, not a data refresh. Full table width and height; current page, filters and order preserved.`,
    `www.thecometfpl.com · แคปภาพเมื่อ ${info.capturedAt} · แสดงครบเต็มตารางตามหน้า ฟิลเตอร์ และการเรียงลำดับที่เลือกไว้ (เวลาแคปรูป ไม่ใช่เวลารันโมเดลใหม่)`,
  );
  sheet.append(heading, content, footer);
  stage.append(sheet);
  document.body.append(stage);
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      const error = new Error(currentText(
        "Capture took too long. Narrow the table filters and try again; no data was changed.",
        "แคปรูปนานเกินไป ลองบีบฟิลเตอร์ให้ตารางเล็กลงนิดนึงแล้วกดใหม่นะครับ",
      ));
      controller.abort(error);
      reject(error);
    }, 20000);
  });
  const render = async () => {
    const { toSvg } = await import("html-to-image");
    controller.signal.throwIfAborted();
    await inlineCaptureImages(content, controller.signal);
    controller.signal.throwIfAborted();
    // Size the whole branded sheet around the expanded table, including its right
    // padding; otherwise an overflowed table could end flush against the PNG edge.
    sheet.style.width = `${Math.max(592, content.scrollWidth) + 48}px`;
    content.style.width = "100%";
    const width = Math.ceil(sheet.scrollWidth);
    const height = Math.ceil(sheet.scrollHeight);
    if (width > 16000 || height > 16000 || width * height > 32_000_000) {
      throw new Error(currentText(
        "This view is too large for a readable image. Narrow the filters or date range and capture again.",
        "ตารางมุมนี้ใหญ่เกินขนาดรูปที่จะอ่านชัด ลองกรองจำนวนแถวหรือบีบช่วง GW ลงหน่อยแล้วแคปใหม่นะครับ",
      ));
    }
    progress(currentText(
      "2/3 · Creating the image with www.thecometfpl.com watermark…",
      "2/3 · กำลังวาดรูปตารางพร้อมลายน้ำ www.thecometfpl.com…",
    ));
    const svg = await toSvg(sheet, {
      width, height,
      // The snapshot already has complete inline computed styles. Do not copy
      // every CSS property a second time for thousands of table elements.
      includeStyleProperties: [],
      preferredFontFormat: "woff2",
      // Fallback for any remaining non-FPL decorative asset without CORS headers.
      imagePlaceholder: TRANSPARENT_PLACEHOLDER,
      fetchRequestInit: { credentials: "omit", referrerPolicy: "no-referrer", signal: AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]) },
    });
    controller.signal.throwIfAborted();
    progress(currentText(
      "3/3 · Preparing your PNG for download and sharing…",
      "3/3 · กำลังเตรียมไฟล์ PNG ให้พร้อมดาวน์โหลดและแชร์…",
    ));
    const blob = await captureSvgToPng(svg, width, height, controller.signal);
    const slug = info.title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "capture";
    return { blob, width, height, filename: `the-comet-${slug}-${info.capturedAt.slice(0, 10)}.png` };
  };
  try {
    return await Promise.race([render(), deadline]);
  } finally {
    clearTimeout(timer);
    stage.remove();
  }
}

/** Only user-selected image bytes are shared. Never include a URL/query, manager
 * identity, storage, request token, or other hidden page context in the share payload.
 */
export function captureShareData(capture: TableCapture, title: string): ShareData {
  return { files: [new File([capture.blob], capture.filename, { type: "image/png" })], title: `THE COMET · ${title}` };
}
