import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LanguageToggle } from "@/components/LanguageToggle";
import { Sidebar } from "@/components/Sidebar";
import {
  LANGUAGE_STORAGE_KEY,
  detectBrowserLanguage,
  formatDisplayDateTime,
  initLanguage,
  resetLanguageForTests,
} from "./i18n";

it("shows Bangkok kickoff time and preserves the English UTC instant", () => {
  const kickoff = "2026-12-12T15:00:00Z";
  expect(formatDisplayDateTime(kickoff, "th", { includeWeekday: true })).toBe("ส. 12 ธ.ค. 22:00 น.");
  expect(formatDisplayDateTime("2026-12-12T19:00:00Z", "th")).toBe("13 ธ.ค. 02:00 น.");
  expect(formatDisplayDateTime(kickoff, "en")).toBe("2026-12-12 15:00 UTC");
  expect(formatDisplayDateTime(null, "th")).toBe("—");
});

describe("Thai/English browser-aware i18n", () => {
  beforeEach(() => {
    window.localStorage.clear();
    resetLanguageForTests();
  });

  afterEach(() => {
    window.localStorage.clear();
    resetLanguageForTests();
    vi.restoreAllMocks();
  });

  it("detects Thai from navigator.languages or navigator.language and defaults others to English", () => {
    expect(detectBrowserLanguage({ language: "th-TH", languages: ["th-TH", "th", "en"] })).toBe("th");
    expect(detectBrowserLanguage({ language: "en-US", languages: ["en-US", "th"] })).toBe("th");
    expect(detectBrowserLanguage({ language: "en-US", languages: ["en-US", "en"] })).toBe("en");
    expect(detectBrowserLanguage({ language: "fr-FR", languages: ["fr-FR"] })).toBe("en");
  });

  it("auto-renders Thai navigation for a Thai browser and switches live with persistence via LanguageToggle", () => {
    vi.spyOn(window.navigator, "languages", "get").mockReturnValue(["th-TH", "en-US"]);
    expect(initLanguage()).toBe("th");
    expect(document.documentElement.lang).toBe("th");

    render(
      <div>
        <LanguageToggle />
        <Sidebar active="summary" onNavigate={vi.fn()} />
      </div>,
    );

    expect(screen.getByRole("button", { name: "ภาพรวม GW นี้" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "เช็กโปรแกรม & โพยประตู/%CS" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "ส่องสถิตินักเตะ" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "EN" }));
    expect(document.documentElement.lang).toBe("en");
    expect(window.localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("en");
    expect(screen.getByRole("button", { name: "Summary" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Fixture matrix" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "TH" }));
    expect(document.documentElement.lang).toBe("th");
    expect(window.localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("th");
    expect(screen.getByRole("button", { name: "ภาพรวม GW นี้" })).toBeInTheDocument();
  });
});
