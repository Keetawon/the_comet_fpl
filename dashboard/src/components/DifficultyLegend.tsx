// Direction-labelled legend for the shared difficulty colour scale, with the
// colour-source toggle: opponent strength (default), the row club's model ease, or the
// official FDR. The three sources are never blended; the toggle switches the displayed
// average, chip headline, and matching colour tier together.

import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import {
  BUCKET_CLASSES,
  EASE_LEGEND,
  FDR_LEGEND,
  OPPONENT_LEGEND,
  type ColorSource,
  type ViewMode,
} from "@/lib/difficulty";

interface DifficultyLegendProps {
  colorSource: ColorSource;
  onColorSourceChange: (source: ColorSource) => void;
  easeIndexFormulaVersion: string;
  /** What the defence view uses for club ease when a page needs a more specific note. */
  defenceScaleNote?: string;
  /**
   * Active analytical view. Opponent strength colours on the opponent's defence strength in
   * Attack and on its attack strength in Defense, so the direction line names that component.
   * Defaults to "overall" for pages without a view toggle.
   */
  view?: ViewMode;
}

const SOURCE_ORDER: readonly ColorSource[] = ["opponent", "ease", "fdr"];

const SOURCE_LABEL: Record<ColorSource, string> = {
  opponent: "Opponent strength",
  ease: "Club ease",
  fdr: "Official FDR",
};

const OPPONENT_DIRECTION: Record<ViewMode, string> = {
  overall: "Green = weak opponent · Red = strong opponent",
  attack: "Green = weak opponent defence · Red = strong opponent defence",
  defense: "Green = weak opponent attack · Red = strong opponent attack",
};

export function DifficultyLegend({
  colorSource,
  onColorSourceChange,
  easeIndexFormulaVersion,
  defenceScaleNote,
  view = "overall",
}: DifficultyLegendProps) {
  const descriptions: Record<ColorSource, string> = {
    opponent:
      "Opponent strength from the vintage's model λ (100 = average club, higher = stronger opponent; display-time derivation, never blended into ease or FDR). " +
      "Under the Attack view it colours by the opponent's defence strength and under the Defense view by the opponent's attack strength, on the same scale and direction, so a lower value is always the greener fixture.",
    ease:
      `Ease index: 100 = league average, higher = easier (formula ${easeIndexFormulaVersion}). ` +
      (defenceScaleNote ?? "Defence view uses the club defence ease index."),
    fdr: "Official FDR, 1 = easiest … 5 = hardest; never blended into the model index.",
  };
  const legend =
    colorSource === "ease" ? EASE_LEGEND : colorSource === "fdr" ? FDR_LEGEND : OPPONENT_LEGEND;
  const direction =
    colorSource === "opponent" ? OPPONENT_DIRECTION[view] : "Green = easier · Red = harder";
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted-foreground">
      <TooltipProvider delayDuration={250}>
        <ToggleGroup
          type="single"
          value={colorSource}
          onValueChange={(value) => {
            if (value) onColorSourceChange(value as ColorSource);
          }}
          variant="outline"
          size="sm"
          className="max-w-full flex-wrap"
          aria-label="Colour source"
        >
          {SOURCE_ORDER.map((source) => (
            <Tooltip key={source}>
              <ToggleGroupItem value={source} asChild>
                <TooltipTrigger>{SOURCE_LABEL[source]}</TooltipTrigger>
              </ToggleGroupItem>
              <TooltipContent side="bottom" sideOffset={8} className="leading-relaxed">
                {descriptions[source]}
              </TooltipContent>
            </Tooltip>
          ))}
        </ToggleGroup>
      </TooltipProvider>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="font-medium">{direction}</span>
        {legend.map(({ bucket, label }) => (
          <span
            key={bucket}
            className={`rounded px-1.5 py-0.5 ${BUCKET_CLASSES[bucket]}`}
          >
            {label}
          </span>
        ))}
      </div>
    </div>
  );
}
