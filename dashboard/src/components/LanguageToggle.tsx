import { cn } from "@/lib/utils";
import { useLanguage, type AppLanguage } from "@/lib/i18n";

export function LanguageToggle() {
  const { lang, setLanguage, tx } = useLanguage();
  const options: readonly { code: AppLanguage; label: string; title: string }[] = [
    { code: "th", label: "TH", title: "เปลี่ยนเป็นภาษาไทย" },
    { code: "en", label: "EN", title: "Switch to English" },
  ];

  return (
    <div
      role="group"
      aria-label={tx("Display language", "ภาษาที่แสดง")}
      className="inline-flex h-9 shrink-0 items-center rounded-full border bg-muted/60 p-0.5 text-xs font-semibold"
    >
      {options.map((option) => {
        const active = lang === option.code;
        return (
          <button
            key={option.code}
            type="button"
            aria-pressed={active}
            title={option.title}
            onClick={() => setLanguage(option.code)}
            className={cn(
              "h-8 min-w-9 rounded-full px-2.5 transition-colors focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring",
              active
                ? "bg-primary text-primary-foreground shadow-xs"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
