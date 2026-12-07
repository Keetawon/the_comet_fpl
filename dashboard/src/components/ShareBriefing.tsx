import { useEffect, useRef, useState } from "react";
import { Check, Copy, Download, Share2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { copyGwBriefing, downloadGwBriefing, gwBriefingLineUrl, prepareGwBriefingFacebook, shareGwBriefing } from "@/lib/gwBriefingShare";
import { useLanguage } from "@/lib/i18n";
import "./ShareBriefing.css";
type Language = "en" | "th";

/** Read-only public text. Users edit their copy in their own app, never this page. */
export function ShareBriefing({ text, language, title }: { text: string; language: Language; title?: string }) {
  const { tx } = useLanguage();
  const [feedback, setFeedback] = useState("");
  const [copied, setCopied] = useState(false);
  const [facebook, setFacebook] = useState<{ url: string; instruction: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const version = useRef(0);
  const disclosure = useRef<HTMLDetailsElement>(null);
  useEffect(() => () => { version.current += 1; }, []);
  const lineUrl = text.trim() ? gwBriefingLineUrl(text) : null;
  const act = async (action: "copy" | "share" | "line" | "facebook" | "download") => {
    if (!text.trim() || busy) return;
    const current = ++version.current;
    setBusy(true); setFeedback(""); setFacebook(null); setCopied(false);
    try {
      let message = "";
      if (action === "copy") { await copyGwBriefing(text); message = language === "th" ? "คัดลอกแล้ว นำไปวางและแก้ไขในแอปที่คุณใช้ได้เลย" : "Copied. Paste and edit in your favourite app."; }
      else if (action === "share") {
        const result = await shareGwBriefing(text);
        message = result === "shared" ? tx("Opened sharing app.", "เปิดเมนูแชร์แล้ว") : result === "copied" ? tx("Copied. Paste in your favourite app.", "คัดลอกแล้ว นำไปวางในแอปที่ใช้ได้เลย") : tx("Sharing cancelled.", "ยกเลิกการแชร์แล้ว");
      } else if (action === "line") {
        await copyGwBriefing(text);
        message = tx("Full briefing copied. Open LINE and paste it into your chat.", "คัดลอกโพยครบแล้ว เปิด LINE แล้ววางในแชตได้เลย");
      } else if (action === "facebook") {
        const prepared = await prepareGwBriefingFacebook(text);
        if (current === version.current) setFacebook(prepared);
        message = prepared.instruction;
      } else { downloadGwBriefing(text); message = tx("Text download started.", "เริ่มดาวน์โหลดไฟล์ข้อความแล้ว"); }
      if (current === version.current) { setFeedback(message); setCopied(action === "copy"); }
    } catch (error) {
      if (current === version.current) {
        if (action !== "download" && disclosure.current) disclosure.current.open = true;
        setFeedback(tx(error instanceof Error ? error.message : "Sharing is unavailable. Download the text instead.", "แชร์อัตโนมัติไม่สำเร็จ ลองคัดลอกข้อความเองหรือดาวน์โหลด TXT"));
      }
    } finally { if (current === version.current) setBusy(false); }
  };
  return <section id="matchweek-analysis" aria-labelledby="analysis-heading" className="comet-glass overflow-hidden rounded-2xl border shadow-sm">
    <div className="p-4">
      <h2 id="analysis-heading" className="mb-2 text-base font-semibold">{title ?? tx("Share the GW briefing", "โพยสรุป GW พร้อมแชร์")}</h2>
      <div className="flex flex-wrap gap-2" role="group" aria-label={tx("Share analysis", "ปุ่มแชร์บทสรุป")}>
        <Button className="min-h-11 gap-2" disabled={busy || !text} onClick={() => { void act("copy"); }}>{copied ? <Check className="size-4" aria-hidden="true" /> : <Copy className="size-4" aria-hidden="true" />}{copied ? tx("Copied", "ก๊อปแล้ว!") : tx("Copy text", "คัดลอกข้อความ")}</Button>
        <Button className="min-h-11 gap-2" variant="outline" disabled={busy || !text} onClick={() => { void act("share"); }}><Share2 className="size-4" aria-hidden="true" />{tx("Share", "แชร์")}</Button>
        {lineUrl
          ? <Button className="min-h-11" variant="outline" asChild><a href={lineUrl} target="_blank" rel="noopener noreferrer">LINE</a></Button>
          : <Button className="min-h-11" variant="outline" disabled={busy || !text} onClick={() => { void act("line"); }}>LINE</Button>}
        <Button className="min-h-11" variant="ghost" disabled={busy || !text} onClick={() => { void act("facebook"); }}>{tx("Copy for Facebook", "ก๊อปไปโพสต์ Facebook")}</Button>
        <Button className="min-h-11 gap-2" variant="ghost" disabled={busy || !text} onClick={() => { void act("download"); }}><Download className="size-4" aria-hidden="true" />TXT</Button>
      </div>
      <div className="mt-2 text-sm" role="status" aria-live="polite">{feedback}{facebook && <a href={facebook.url} target="_blank" rel="noopener noreferrer" className="mt-2 block font-medium underline underline-offset-4">{tx("Open Facebook and paste", "เปิด Facebook แล้วกดวางโพสต์ได้เลย")}</a>}</div>
      <details ref={disclosure} className="mt-2 group">
        <summary className="w-fit cursor-pointer py-2 text-xs font-medium focus-visible:outline-2"><span className="group-open:hidden">{tx("Show message text", "กางข้อความสรุป")}</span><span className="hidden group-open:inline">{tx("Hide message text", "ซ่อนข้อความสรุป")}</span></summary>
        <label htmlFor="score-analysis-text" className="sr-only">{tx("Analysis message", "ข้อความสรุป GW")}</label>
        <textarea id="score-analysis-text" readOnly lang={language} value={text} className="briefing-message min-h-80 w-full resize-y rounded-xl border bg-muted/30 p-4 text-sm leading-7 focus-visible:outline-2 focus-visible:outline-offset-2 sm:min-h-[26rem]" />
      </details>
    </div>
  </section>;
}

