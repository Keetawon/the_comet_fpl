/** Share published news only, never the current page's private filters or query. */
import { compareNewsReports, type PublicNewsFeed } from "@/data/newsFeed";
import { compactReviewedNews } from "./summaryBriefing";

export type NewsLanguage = "en" | "th";

const TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."] as const;
const pad2 = (n: number) => String(n).padStart(2, "0");

export function newsRoundupText(feed: PublicNewsFeed, language: NewsLanguage): string {
  const thai = language === "th";
  const stamp = (value: string) => {
    const ms = Date.parse(value);
    if (thai) {
      const bkk = new Date(ms + 7 * 3600_000);
      return `${bkk.getUTCDate()} ${TH_MONTHS[bkk.getUTCMonth()]} ${pad2(bkk.getUTCHours())}:${pad2(bkk.getUTCMinutes())} น.`;
    }
    return new Date(ms).toISOString().slice(0, 16).replace("T", " ") + " UTC";
  };
  // A source's printed club label is presentation only, never a player/team identity join.
  const label = (story: PublicNewsFeed["stories"][number]) => story.team_name || story.title.en.split(" | ")[0];
  const clubs = new Set<number>();
  const stories = [...feed.stories].sort(compareNewsReports).filter(story => {
    if (story.team_code === null) return true;
    if (clubs.has(story.team_code)) return false;
    clubs.add(story.team_code);
    return true;
  }).sort((a, b) => label(a).localeCompare(label(b), "en") || compareNewsReports(a, b));
  return [
    ...(feed.demo ? [thai ? "🧪 ข่าวสมมติ — ไม่ใช่ข่าวจริง" : "🧪 SIMULATED NEWS — NOT REAL NEWS"] : []),
    "☄️ THE COMET FPL · " + (thai ? "สรุปข่าวตัวเจ็บทุกทีม" : "All-team news roundup"),
    `${thai ? "อัปเดต" : "Edition published"}: ${stamp(feed.generated_at)}`,
    thai ? "❌ พลาดลง  |  ⚠️ รอเช็กฟิต  |  ✅ พร้อมลง" : "❌ Unavailable  |  ⚠️ Doubtful / uncertain  |  ✅ Confirmed fit / available",
    "━━━━━━━━━━━━━━━━━━",
    ...stories.map(story => [
      `🔹 ${label(story).toUpperCase()}`,
      // Preserve reviewed status lines verbatim while dropping empty filler placeholders.
      thai && story.summary.th
        ? compactReviewedNews(story.summary.th)
        : (thai ? "[รอคำแปลไทย]\n" : "") + compactReviewedNews(story.summary.en),
      "",
    ].join("\n")),
    ...(stories.length ? [] : [thai ? "ยังไม่มีข่าวที่ตรวจแล้ว" : "No reviewed reports available.", ""]),
    "━━━━━━━━━━━━━━━━━━",
    thai
      ? "📌 ซ้อมแล้วไม่ได้แปลว่าพร้อมลงเล่น · ไม่มีข้อมูลไม่ได้แปลว่าฟิต · ข่าวจากแหล่งที่เลือก ไม่ใช่การยืนยันตัวจริง"
      : "📌 Training alone does not confirm availability. No report does not mean fit. Selected-source reports, not a confirmed XI.",
    "THE COMET FPL",
    `https://www.thecometfpl.com/#news?lang=${language}`,
  ].join("\n");
}

/** Share the reviewed text and website link only on demand; source links stay on cards. */
export async function shareNewsRoundup(text: string): Promise<"shared" | "copied" | "cancelled"> {
  if (navigator.share) {
    try {
      await navigator.share({ title: "THE COMET FPL · All-team news roundup", text });
      return "shared";
    } catch (error) {
      if (typeof error === "object" && error !== null && "name" in error && error.name === "AbortError") return "cancelled";
    }
  }
  await navigator.clipboard.writeText(text);
  return "copied";
}

export function newsStoryUrl(id: string, language: NewsLanguage): string {
  if (!/^[a-zA-Z0-9_-]{1,128}$/.test(id)) throw new Error("Invalid public story identity.");
  const query = new URLSearchParams({ story: id, lang: language });
  return `https://www.thecometfpl.com/#news?${query}`;
}

export function newsShareLinks(id: string, language: NewsLanguage, text: string) {
  const url = newsStoryUrl(id, language);
  return {
    url,
    line: `https://social-plugins.line.me/lineit/share?${new URLSearchParams({ url, text })}`,
    facebook: `https://www.facebook.com/sharer/sharer.php?${new URLSearchParams({ u: url })}`,
  };
}

export async function shareNews(id: string, language: NewsLanguage, text: string): Promise<"shared" | "copied" | "cancelled"> {
  const url = newsStoryUrl(id, language);
  if (navigator.share) {
    try {
      await navigator.share({ title: "THE COMET · Premier League news", text, url });
      return "shared";
    } catch (error) {
      if (typeof error === "object" && error !== null && "name" in error && error.name === "AbortError") return "cancelled";
      // A denied or unsupported native share can still offer the public permalink.
    }
  }
  if (!navigator.clipboard?.writeText) throw new Error("Copy is unavailable in this browser. Use the story link.");
  await navigator.clipboard.writeText(url);
  return "copied";
}
