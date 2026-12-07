// Lightweight reactive EN/TH language store with browser-locale detection (`navigator.languages`)
// and localStorage persistence. Works both inside <App /> and in isolated component unit tests.

import { useCallback, useSyncExternalStore } from "react";

export type AppLanguage = "en" | "th";

const bangkokTime = new Intl.DateTimeFormat("th-TH", {
  timeZone: "Asia/Bangkok",
  weekday: "narrow",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export function formatDisplayDateTime(
  iso: string | null | undefined,
  lang: AppLanguage,
  { includeWeekday = false }: { includeWeekday?: boolean } = {},
): string {
  // An instant requires an explicit offset so output never depends on the device timezone.
  if (!iso || !/T.*(?:Z|[+-]\d{2}:?\d{2})$/i.test(iso)) return "—";
  const date = new Date(iso);
  if (!Number.isFinite(date.getTime())) return "—";
  if (lang === "en") return `${date.toISOString().slice(0, 16).replace("T", " ")} UTC`;
  const parts = Object.fromEntries(bangkokTime.formatToParts(date).map(({ type, value }) => [type, value]));
  const weekday = includeWeekday ? `${parts.weekday}. ` : "";
  return `${weekday}${parts.day} ${parts.month} ${parts.hour}:${parts.minute} น.`;
}

export const LANGUAGE_STORAGE_KEY = "comet:lang";

const listeners = new Set<() => void>();
let activeLanguage: AppLanguage | null = null;

function isThaiLocaleTag(tag: unknown): boolean {
  return typeof tag === "string" && /^th(?:-|$)/i.test(tag.trim());
}

/** Detect Thai if the user's browser language list includes `th` / `th-TH`; otherwise English. */
export function detectBrowserLanguage(
  nav: Pick<Navigator, "language" | "languages"> | undefined =
    typeof navigator !== "undefined" ? navigator : undefined,
): AppLanguage {
  if (!nav) return "en";
  const candidates =
    Array.isArray(nav.languages) && nav.languages.length > 0
      ? nav.languages
      : [nav.language];
  return candidates.some(isThaiLocaleTag) ? "th" : "en";
}

export function readPreferredLanguage(): AppLanguage {
  if (typeof window !== "undefined") {
    try {
      const stored = window.localStorage.getItem(LANGUAGE_STORAGE_KEY);
      if (stored === "en" || stored === "th") return stored;
    } catch {
      // Restricted storage falls back cleanly to browser locale detection.
    }
  }
  return detectBrowserLanguage();
}

function applyDocumentLanguage(lang: AppLanguage): void {
  if (typeof document !== "undefined") {
    document.documentElement.lang = lang;
  }
}

export function getLanguage(): AppLanguage {
  if (activeLanguage === null) {
    activeLanguage = readPreferredLanguage();
    applyDocumentLanguage(activeLanguage);
  }
  return activeLanguage;
}

export function setLanguage(next: AppLanguage, persist = true): void {
  const previous = activeLanguage;
  activeLanguage = next;
  applyDocumentLanguage(next);
  if (persist && typeof window !== "undefined") {
    try {
      window.localStorage.setItem(LANGUAGE_STORAGE_KEY, next);
    } catch {
      // Switching language still works for the current session when storage is blocked.
    }
  }
  if (previous !== next) {
    for (const listener of listeners) listener();
  }
}

export function initLanguage(): AppLanguage {
  const preferred = readPreferredLanguage();
  const changed = activeLanguage !== preferred;
  activeLanguage = preferred;
  applyDocumentLanguage(preferred);
  if (changed) {
    for (const listener of listeners) listener();
  }
  return preferred;
}

export function subscribeLanguage(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function resetLanguageForTests(): void {
  activeLanguage = null;
  listeners.clear();
  if (typeof document !== "undefined") {
    document.documentElement.lang = "en";
  }
}

export function pickText<T>(lang: AppLanguage, en: T, th: T): T {
  return lang === "th" ? th : en;
}

export function currentText<T>(en: T, th: T): T {
  return getLanguage() === "th" ? th : en;
}

export function useLanguage() {
  const lang = useSyncExternalStore(subscribeLanguage, getLanguage, () => "en" as AppLanguage);
  const tx = useCallback(<T,>(en: T, th: T): T => (lang === "th" ? th : en), [lang]);
  return {
    lang,
    isThai: lang === "th",
    setLanguage,
    tx,
  };
}
