// External-CDN player photos and club badges with a graceful fallback: on load error
// a small player photo tries the portrait and legacy buckets before swapping to a neutral
// monogram chip, so an offline or missing asset never breaks the row and never implies
// a different player/club.

import { useState } from "react";
import { legacyPlayerPhotoUrl, playerPhotoUrl, teamBadgeUrl } from "@/lib/images";
import { cn } from "@/lib/utils";

const SIZES = {
  sm: { cssPixels: 20, classes: "size-5 text-[8px]" },
  md: { cssPixels: 28, classes: "size-7 text-[9px]" },
  lg: { cssPixels: 48, classes: "size-12 text-xs" },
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
  const primary = playerPhotoUrl(code, SIZES[size].cssPixels);
  const portrait = playerPhotoUrl(code);
  const urls = primary === portrait
    ? [portrait, legacyPlayerPhotoUrl(code)]
    : [primary, portrait, legacyPlayerPhotoUrl(code)];
  const [stage, setStage] = useState(0);
  const [previousPrimary, setPreviousPrimary] = useState(primary);
  if (previousPrimary !== primary) {
    setPreviousPrimary(primary);
    setStage(0);
  }
  const src = urls[stage];
  const box = SIZES[size].classes;
  const monogram = name.slice(0, 2).toUpperCase();
  if (!src) {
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
      src={src}
      alt=""
      data-avatar-fallback={monogram}
      loading="lazy"
      decoding="async"
      onError={() => setStage(stage + 1)}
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
  const box = SIZES[size].classes;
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
