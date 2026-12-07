import { currentText, getLanguage } from "./i18n";
import { captureShareData, type TableCapture, type TableCaptureInfo } from "./tableCapture";

// Open synchronously from the user's click so popup blockers can be reported before
// any image work. The preview has no network backend, stored draft, or manager URL.
export function openCapturePreview(info: TableCaptureInfo, preferShare: boolean) {
  const preview = window.open("", "_blank", "popup,width=1200,height=850");
  if (!preview) {
    throw new Error(
      currentText(
        "Allow pop-ups for this Dashboard, then capture again.",
        "เบราว์เซอร์บล็อกหน้าต่างพรีวิวไว้ รบกวนกดอนุญาต Pop-up ให้เว็บนี้ก่อน แล้วกดแคปใหม่อีกทีนะครับ",
      ),
    );
  }
  preview.opener = null;
  const doc = preview.document;
  doc.title = `THE COMET · ${info.title} · ${currentText("Capture", "รูปแคปตาราง")}`;
  doc.documentElement.lang = getLanguage();
  const viewport = doc.createElement("meta");
  viewport.name = "viewport";
  viewport.content = "width=device-width, initial-scale=1";
  doc.head.append(viewport);
  doc.body.style.cssText = "margin:0;background:#f4f4f5;color:#18181b;font:14px/1.5 'Geist Variable','IBM Plex Sans Thai','Noto Sans Thai',system-ui,-apple-system,'Segoe UI',sans-serif;";
  const toolbar = doc.createElement("header");
  toolbar.style.cssText = "position:sticky;top:0;padding:16px 20px;background:white;border-bottom:1px solid #ddd;display:flex;align-items:center;gap:10px;flex-wrap:wrap;z-index:1;";
  const title = doc.createElement("strong");
  title.textContent = currentText("THE COMET · Your capture", "THE COMET · รูปตารางของคุณพร้อมแล้ว");
  title.style.marginRight = "auto";
  const status = doc.createElement("p");
  status.setAttribute("role", "status");
  status.style.cssText = "padding:0 20px;";
  status.textContent = currentText(
    "Expanding your table for a full-height capture…",
    "กำลังกางตารางให้ครบทุกแถวเพื่อสร้างไฟล์ภาพคมชัด…",
  );
  const gallery = doc.createElement("main");
  gallery.style.cssText = "padding:0 20px 24px;overflow:auto;";
  doc.body.append(toolbar, status, gallery);
  toolbar.append(title);
  let url: string | null = null;
  preview.addEventListener("pagehide", () => { if (url) URL.revokeObjectURL(url); }, { once: true });
  return {
    progress(message: string) { if (!preview.closed) status.textContent = message; },
    fail(message: string) { if (!preview.closed) status.textContent = message; },
    ready(capture: TableCapture) {
      if (preview.closed) return;
      url = URL.createObjectURL(capture.blob);
      const image = doc.createElement("img");
      image.src = url;
      image.alt = `THE COMET · ${info.title} · current table capture`;
      image.style.cssText = "display:block;max-width:100%;height:auto;margin:0 auto;box-shadow:0 4px 20px #0001;";
      gallery.append(image);
      status.textContent = currentText(
        "Full table width and height · current page, filters and row order · www.thecometfpl.com watermark. Review before sharing. Capture time is not data freshness.",
        "ได้ภาพเต็มตารางตามฟิลเตอร์และการเรียงลำดับที่เลือกไว้ พร้อมลายน้ำ www.thecometfpl.com เรียบร้อย เช็กความเรียบร้อยก่อนเซฟหรือแชร์ลงเพจได้เลยครับ",
      );
      const style = "border:1px solid #d4d4d8;border-radius:8px;background:white;color:#18181b;padding:10px 14px;font:inherit;cursor:pointer;text-decoration:none;";
      const download = doc.createElement("a");
      download.textContent = currentText("Download PNG", "ดาวน์โหลด PNG");
      download.href = url;
      download.download = capture.filename;
      download.style.cssText = style;
      const zoom = doc.createElement("button");
      zoom.textContent = currentText("Actual size", "ซูมขนาดจริง");
      zoom.style.cssText = style;
      zoom.onclick = () => {
        const full = image.style.maxWidth === "100%";
        image.style.maxWidth = full ? "none" : "100%";
        zoom.textContent = full
          ? currentText("Fit to window", "ย่อพอดีจอ")
          : currentText("Actual size", "ซูมขนาดจริง");
      };
      const share = doc.createElement("button");
      share.textContent = currentText("Share image", "แชร์รูปนี้");
      share.style.cssText = `${style}background:#fef3c7;border-color:#fbbf24;`;
      const data = captureShareData(capture, info.title);
      share.onclick = async () => {
        if (!preview.navigator.canShare?.(data) || !preview.navigator.share) {
          status.textContent = currentText(
            "Image sharing is unavailable in this browser. Use Download PNG, then attach the image in your favourite app.",
            "เบราว์เซอร์นี้ไม่รองรับการกดส่งรูปโดยตรง กดปุ่ม 'ดาวน์โหลด PNG' แล้วเอาไฟล์ไปแนบโพสต์ในแอปได้เลยครับ",
          );
          download.focus();
          return;
        }
        try {
          await preview.navigator.share(data);
          status.textContent = currentText(
            "Image handed to your selected sharing app.",
            "ส่งรูปไปยังแอปที่คุณเลือกเรียบร้อยครับ",
          );
        } catch (error) {
          status.textContent = typeof error === "object" && error !== null && "name" in error && error.name === "AbortError"
            ? currentText("Sharing cancelled. Your image is still available.", "ยกเลิกการแชร์แล้ว รูปยังอยู่ตรงนี้ กดดาวน์โหลดเก็บไว้ได้ครับ")
            : currentText("Sharing was not completed. You can still download the PNG.", "แชร์ไม่สำเร็จ กดดาวน์โหลดไฟล์ PNG ไปใช้แทนได้เลยครับ");
        }
      };
      toolbar.append(download, zoom, share);
      if (preferShare) share.focus();
    },
  };
}
