// Shared player filters (position/team/price/minutes/availability/form window) plus the
// matching predicate. Used inside a FilterPanel by the Players page and the Next GW
// page's squad table. Unmeasured values never satisfy a bound: null is not 0.

import { useMemo } from "react";
import { Input } from "@/components/ui/input";
import { MultiSelectFilter } from "@/components/MultiSelectFilter";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { PlayerRecord, WindowLabel } from "@/data/types";
import { WINDOW_LABELS } from "@/data/types";
import { AVAILABILITY_LABEL, currentAvailability } from "@/lib/availability";
import { useLanguage } from "@/lib/i18n";
import { playerPrice, type PlayerPriceSource } from "@/lib/playerPrice";

export interface PlayerFilters {
  position: string; // "all" | GK | DEF | MID | FWD
  teamCode: string; // "all" | String(team_code)
  minPrice: string; // £m, "" = unbounded
  maxPrice: string; // £m, "" = unbounded
  minMinutes: string; // L5 in shared routes; selected-Actual Min/g on Players; "" = unbounded
  availabilityStatuses: string[]; // Exact current FPL codes; [] = all, "unknown" = unreported/unrecognised.
  hideUnavailable: boolean;
  formWindow: WindowLabel;
}

export const INITIAL_PLAYER_FILTERS: PlayerFilters = {
  position: "all",
  teamCode: "all",
  minPrice: "",
  maxPrice: "",
  minMinutes: "",
  availabilityStatuses: [],
  hideUnavailable: true,
  formWindow: "last_5",
};

export const POSITIONS = ["GK", "DEF", "MID", "FWD"] as const;
export type PlayerPosition = (typeof POSITIONS)[number];

const AVAILABILITY_OPTIONS = [
  ...Object.entries(AVAILABILITY_LABEL).map(([value, label]) => ({
    value,
    label: label[0].toUpperCase() + label.slice(1),
  })),
  { value: "unknown", label: "Unknown / unreported" },
];

export interface PlayerMultiFilters {
  playerCodes: number[];
  positions: PlayerPosition[];
  teamCodes: number[];
}

export const FORM_WINDOW_LABEL: Record<WindowLabel, string> = {
  last_3: "Last 3",
  last_5: "Last 5",
  last_10: "Last 10",
  season_to_date: "Season",
};

export function matchesPlayerFilters(p: PlayerRecord, f: PlayerFilters, priceSource: PlayerPriceSource = "forecast"): boolean {
  const current = currentAvailability(p);
  if (f.hideUnavailable && current?.status === "u") return false;
  const minPrice = f.minPrice === "" ? null : Number(f.minPrice) * 10;
  const maxPrice = f.maxPrice === "" ? null : Number(f.maxPrice) * 10;
  const minMinutes = f.minMinutes === "" ? null : Number(f.minMinutes);
  if (f.position !== "all" && p.position !== f.position) return false;
  if (f.teamCode !== "all" && String(p.team_code) !== f.teamCode) return false;
  const cost = playerPrice(p, priceSource);
  if (minPrice != null && !(cost != null && cost >= minPrice)) return false;
  if (maxPrice != null && !(cost != null && cost <= maxPrice)) return false;
  if (minMinutes != null && !(p.avg_minutes_last_5 != null && p.avg_minutes_last_5 >= minMinutes))
    return false;
  const status = current?.status;
  const availabilityStatus = status != null && Object.hasOwn(AVAILABILITY_LABEL, status)
    ? status : "unknown";
  if (f.availabilityStatuses.length > 0 && !f.availabilityStatuses.includes(availabilityStatus)) return false;
  return true;
}

interface PlayerFiltersBarProps {
  filters: PlayerFilters;
  onChange: (filters: PlayerFilters) => void;
  teams: [number, string][];
  /** The form-window select does not apply everywhere (e.g. the plan-builder picker); hide it there. */
  showFormWindow?: boolean;
  priceSource?: PlayerPriceSource;
  /** Players-table mode follows its explicit observed Actual range; all other routes keep L5. */
  minutesFilterKind?: "forecast_last_five" | "selected_actual_per_game";
  /** Players-table mode: searchable names plus multi-select position/team dimensions. */
  multiSelect?: {
    players: readonly PlayerRecord[];
    filters: PlayerMultiFilters;
    onChange: (filters: PlayerMultiFilters) => void;
  };
}

export function PlayerFiltersBar({
  filters,
  onChange,
  teams,
  showFormWindow = true,
  priceSource = "forecast",
  minutesFilterKind = "forecast_last_five",
  multiSelect,
}: PlayerFiltersBarProps) {
  const { tx } = useLanguage();
  const set = (patch: Partial<PlayerFilters>) => onChange({ ...filters, ...patch });
  const setMulti = (patch: Partial<PlayerMultiFilters>) => {
    if (multiSelect) multiSelect.onChange({ ...multiSelect.filters, ...patch });
  };
  const availabilityOptions = useMemo(
    () =>
      AVAILABILITY_OPTIONS.map((opt) => ({
        ...opt,
        label:
          opt.value === "a"
            ? tx(opt.label, "พร้อมลงสนาม")
            : opt.value === "d"
              ? tx(opt.label, "ต้องเช็กฟิต")
              : opt.value === "i"
                ? tx(opt.label, "บาดเจ็บ")
                : opt.value === "s"
                  ? tx(opt.label, "ติดโทษแบน")
                  : opt.value === "u"
                    ? tx(opt.label, "ไม่พร้อมลง / ย้ายออก")
                    : opt.value === "n"
                      ? tx(opt.label, "ไม่ได้อยู่ในทีม")
                      : tx(opt.label, "ไม่ระบุสถานะ"),
      })),
    [tx],
  );
  const playerOptions = useMemo(
    () =>
      multiSelect == null
        ? []
        : [...multiSelect.players]
            .sort(
              (left, right) =>
                left.web_name.localeCompare(right.web_name) || left.code - right.code,
            )
            .map((player) => ({
              value: player.code,
              label: `${player.web_name} · ${player.team_short_name} · ${player.position}`,
              searchText: `${player.team_short_name} ${player.position}`,
            })),
    [multiSelect],
  );
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm text-muted-foreground">
      {multiSelect ? (
        <>
          <MultiSelectFilter
            label={tx("Player", "นักเตะ")}
            ariaLabel="Player name filter"
            allLabel={tx("All players", "ทุกคน")}
            options={playerOptions}
            selected={multiSelect.filters.playerCodes}
            onChange={(playerCodes) => setMulti({ playerCodes })}
            searchable
            searchLabel={tx("Search player names", "พิมพ์ชื่อนักเตะ")}
            emptyLabel={tx("No players match that search", "ไม่เจอนักเตะชื่อนี้")}
          />
          <MultiSelectFilter
            label={tx("Position", "ตำแหน่ง")}
            ariaLabel="Position filter"
            allLabel={tx("All positions", "ทุกตำแหน่ง")}
            options={POSITIONS.map((position) => ({ value: position, label: position }))}
            selected={multiSelect.filters.positions}
            onChange={(positions) => setMulti({ positions })}
          />
          <MultiSelectFilter
            label={tx("Team", "ทีม")}
            ariaLabel="Team filter"
            allLabel={tx("All teams", "ทุกทีม")}
            options={teams.map(([code, short]) => ({ value: code, label: short }))}
            selected={multiSelect.filters.teamCodes}
            onChange={(teamCodes) => setMulti({ teamCodes })}
            searchable
            searchLabel={tx("Search teams", "พิมพ์ชื่อทีม")}
            emptyLabel={tx("No teams match that search", "ไม่เจอทีมที่ค้นหา")}
          />
        </>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <span>{tx("Position", "ตำแหน่ง")}</span>
            <Select value={filters.position} onValueChange={(value) => set({ position: value })}>
              <SelectTrigger size="sm" className="w-24" aria-label="Position filter">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{tx("All", "ทั้งหมด")}</SelectItem>
                {POSITIONS.map((p) => (
                  <SelectItem key={p} value={p}>
                    {p}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="flex items-center gap-2">
            <span>{tx("Team", "ทีม")}</span>
            <Select value={filters.teamCode} onValueChange={(value) => set({ teamCode: value })}>
              <SelectTrigger size="sm" className="w-28" aria-label="Team filter">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{tx("All", "ทุกทีม")}</SelectItem>
                {teams.map(([code, short]) => (
                  <SelectItem key={code} value={String(code)}>
                    {short}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </>
      )}
      <div className="flex items-center gap-1">
        <span title={priceSource === "current" ? tx("Latest captured FPL purchase price", "ราคาล่าสุดในเกม FPL") : tx("Price recorded with the selected forecast", "ราคาตอนที่รันโมเดลรอบนี้")}>
          {priceSource === "current" ? tx("Price now £m", "ราคา £m") : tx("Forecast price £m", "ราคาโมเดล £m")}
        </span>
        <Input
          type="number"
          inputMode="decimal"
          min={0}
          step={0.5}
          placeholder={tx("min", "ต่ำสุด")}
          aria-label="Minimum price in millions"
          className="h-8 w-20"
          value={filters.minPrice}
          onChange={(e) => set({ minPrice: e.target.value })}
        />
        <span>–</span>
        <Input
          type="number"
          inputMode="decimal"
          min={0}
          step={0.5}
          placeholder={tx("max", "สูงสุด")}
          aria-label="Maximum price in millions"
          className="h-8 w-20"
          value={filters.maxPrice}
          onChange={(e) => set({ maxPrice: e.target.value })}
        />
      </div>
      <div className="flex items-center gap-2">
        <span
          title={
            minutesFilterKind === "selected_actual_per_game"
              ? tx("Observed minutes divided by games played in the selected Actual range; zero-minute DNPs are excluded", "นาทีเฉลี่ยต่อนัดที่ลงเล่นจริงในช่วงที่เลือก (ไม่นับนัดที่นั่งสำรองไม่ได้ลง)")
              : undefined
          }
        >
          {minutesFilterKind === "selected_actual_per_game" ? tx("Min min/g", "นาที/นัด ขั้นต่ำ") : tx("Min avg min (L5)", "นาทีเฉลี่ย 5 นัดขั้นต่ำ")}
        </span>
        <Input
          type="number"
          inputMode="numeric"
          min={0}
          step={10}
          placeholder={tx("any", "ไม่จำกัด")}
          aria-label={
            minutesFilterKind === "selected_actual_per_game"
              ? "Minimum observed minutes per game played in selected Actual range"
              : "Minimum average minutes over the last 5"
          }
          className="h-8 w-20"
          value={filters.minMinutes}
          onChange={(e) => set({ minMinutes: e.target.value })}
        />
      </div>
      <div title={tx("Select one or more latest FPL statuses. Status and reported chance are separate; unreported status stays unknown. This only filters displayed rows.", "กรองตามสถานะความพร้อมล่าสุดจาก FPL")}>
        <MultiSelectFilter
          label={tx("Avail", "ความฟิต")}
          ariaLabel="Availability filter"
          allLabel={tx("All statuses", "ทุกสถานะ")}
          options={availabilityOptions}
          selected={filters.availabilityStatuses}
          onChange={(availabilityStatuses) => set({
            availabilityStatuses,
            hideUnavailable: availabilityStatuses.includes("u") ? false : filters.hideUnavailable,
          })}
        />
      </div>
      <label
        className="flex cursor-pointer items-center gap-2"
        title={tx("Hide only current FPL status u (unavailable), such as players who left the league. Injured, doubtful, suspended and unknown statuses remain visible. Uses the latest published FPL report; does not change xP or squad decisions.", "ซ่อนเฉพาะคนที่ย้ายออกจากลีกหรือโดนปล่อยยืม (สถานะ u) ส่วนตัวเจ็บหรือติดโทษแบนยังโชว์ให้เห็นตามปกติ")}
      >
        <input
          type="checkbox"
          className="size-4 accent-primary"
          checked={filters.hideUnavailable}
          onChange={(event) => set({
            hideUnavailable: event.target.checked,
            availabilityStatuses: event.target.checked
              ? filters.availabilityStatuses.filter((status) => status !== "u")
              : filters.availabilityStatuses,
          })}
        />
        {tx("Hide unavailable", "ซ่อนตัวย้ายออก")}
      </label>
      {showFormWindow && (
        <div className="flex items-center gap-2">
          <span>{tx("Past form window", "ช่วงฟอร์ม")}</span>
          <Select
            value={filters.formWindow}
            onValueChange={(value) => set({ formWindow: value as WindowLabel })}
          >
            <SelectTrigger size="sm" className="w-28" aria-label="Past form window">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {WINDOW_LABELS.map((label) => (
                <SelectItem key={label} value={label}>
                  {FORM_WINDOW_LABEL[label]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}
    </div>
  );
}
