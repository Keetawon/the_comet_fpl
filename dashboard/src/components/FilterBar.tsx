// Fixture-matrix controls: Overall/Attack/Defense view, venue filter, and a gameweek-range
// control bounded by the vintage horizon. The colour-source toggle lives in the legend
// (DifficultyLegend) so it always sits beside the scale it switches.

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import type { ViewMode } from "@/lib/difficulty";
import { useLanguage } from "@/lib/i18n";

export interface FilterState {
  view: ViewMode;
  venue: "all" | "home" | "away";
  gwFrom: number;
  gwTo: number;
}

interface FilterBarProps {
  filters: FilterState;
  onChange: (filters: FilterState) => void;
  minGw: number;
  maxGw: number;
  showGameweekRange?: boolean;
  /** Clarifies whether this range addresses forecast fixtures or another GW grain. */
  gameweekLabel?: string;
}

const gwOptions = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, i) => from + i);

export function FilterBar({
  filters,
  onChange,
  minGw,
  maxGw,
  showGameweekRange = true,
  gameweekLabel,
}: FilterBarProps) {
  const { tx } = useLanguage();
  const resolvedGwLabel = gameweekLabel ?? tx("Gameweeks", "ช่วง GW");
  const gwFromOptions = gwOptions(minGw, filters.gwTo);
  const gwToOptions = gwOptions(filters.gwFrom, maxGw);
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
      <ToggleGroup
        type="single"
        value={filters.view}
        onValueChange={(value) => {
          if (value) onChange({ ...filters, view: value as ViewMode });
        }}
        variant="outline"
        aria-label={tx("View", "มุมมองวิเคราะห์")}
      >
        <ToggleGroupItem value="overall">{tx("Overall", "ภาพรวม")}</ToggleGroupItem>
        <ToggleGroupItem value="attack">{tx("Attack", "เกมรุก")}</ToggleGroupItem>
        <ToggleGroupItem value="defense">{tx("Defense", "เกมรับ")}</ToggleGroupItem>
      </ToggleGroup>
      <ToggleGroup
        type="single"
        value={filters.venue}
        onValueChange={(value) => {
          if (value) onChange({ ...filters, venue: value as FilterState["venue"] });
        }}
        variant="outline"
        aria-label={tx("Venue filter", "กรองเหย้า/เยือน")}
      >
        <ToggleGroupItem value="all">{tx("All", "ทั้งหมด")}</ToggleGroupItem>
        <ToggleGroupItem value="home">{tx("Home", "เหย้า")}</ToggleGroupItem>
        <ToggleGroupItem value="away">{tx("Away", "เยือน")}</ToggleGroupItem>
      </ToggleGroup>
      {showGameweekRange && <div className="flex items-center gap-2 text-sm text-muted-foreground">
        <span>{resolvedGwLabel}</span>
        <Select
          value={String(filters.gwFrom)}
          onValueChange={(value) =>
            onChange({ ...filters, gwFrom: Math.min(Number(value), filters.gwTo) })
          }
        >
          <SelectTrigger size="sm" className="w-16" aria-label={tx("From gameweek", "ตั้งแต่ GW")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {gwFromOptions.map((gw) => (
              <SelectItem key={gw} value={String(gw)}>
                GW{gw}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span>{tx("to", "ถึง")}</span>
        <Select
          value={String(filters.gwTo)}
          onValueChange={(value) =>
            onChange({ ...filters, gwTo: Math.max(Number(value), filters.gwFrom) })
          }
        >
          <SelectTrigger size="sm" className="w-16" aria-label={tx("To gameweek", "ถึง GW")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {gwToOptions.map((gw) => (
              <SelectItem key={gw} value={String(gw)}>
                GW{gw}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>}
    </div>
  );
}
