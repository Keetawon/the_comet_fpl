// External-CDN player photos and club badges with a graceful fallback: on load error
// the <img> tries the legacy bucket (for player photos) and then swaps to a neutral
// monogram chip, so an offline or missing asset never breaks the row and never implies
// a different player/club.

import { useState } from "react";
import { legacyPlayerPhotoUrl, playerPhotoUrl, teamBadgeUrl } from "@/lib/images";
import { cn } from "@/lib/utils";

const SIZES = {
  sm: "size-5 text-[8px]",
  md: "size-7 text-[9px]",
} as const;

interface AvatarProps {
  className?: string;
  size?: keyof typeof SIZES;
}

export function PlayerPhoto({
  code,
  name,
  className,
  size = "md",
}: AvatarProps & { code: number; name: string }) {
  const [stage, setStage] = useState<"primary" | "legacy" | "failed">("primary");
  const [prevCode, setPrevCode] = useState(code);
  if (prevCode !== code) {
    setPrevCode(code);
    setStage("primary");
  }
  const box = SIZES[size];
  const monogram = name.slice(0, 2).toUpperCase();
  if (stage === "failed") {
    return (
      <span
        aria-hidden
        className={cn(
          "inline-flex shrink-0 items-center justify-center rounded-sm bg-muted font-semibold text-muted-foreground",
          box,
          className,
        )}
      >
        {monogram}
      </span>
    );
  }
  return (
    <img
      src={stage === "primary" ? playerPhotoUrl(code) : legacyPlayerPhotoUrl(code)}
      alt=""
      data-avatar-fallback={monogram}
      loading="lazy"
      decoding="async"
      onError={() => setStage(stage === "primary" ? "legacy" : "failed")}
      className={cn("shrink-0 rounded-sm bg-muted object-cover object-top", box, className)}
    />
  );
}

export function TeamBadge({
  teamCode,
  shortName,
  className,
  size = "sm",
}: AvatarProps & { teamCode: number; shortName: string }) {
  const [failed, setFailed] = useState(false);
  const [prevCode, setPrevCode] = useState(teamCode);
  if (prevCode !== teamCode) {
    setPrevCode(teamCode);
    setFailed(false);
  }
  const box = SIZES[size];
  const monogram = shortName.slice(0, 3).toUpperCase();
  if (failed) {
    return (
      <span
        aria-hidden
        className={cn(
          "inline-flex shrink-0 items-center justify-center rounded-sm bg-muted font-semibold text-muted-foreground",
          box,
          className,
        )}
      >
        {monogram}
      </span>
    );
  }
  return (
    <img
      src={teamBadgeUrl(teamCode)}
      alt=""
      data-avatar-fallback={monogram}
      loading="lazy"
      decoding="async"
      onError={() => setFailed(true)}
      className={cn("shrink-0 rounded-sm bg-muted object-contain", box, className)}
    />
  );
}
