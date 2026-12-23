// FPL CDN image URLs, constructible client-side from the permanent `code` and
// `team_code` keys already present in the read models. Player photos use the active
// `premierleague25` bucket (with legacy `premierleague` fallback in Avatars.tsx);
// every <img> degrades to a neutral monogram on error so a missing asset never renders
// wrong data -- only a fallback chip.

const PL_CDN_ORIGIN = "https://resources.premierleague.com/";
const PUBLIC_R2_POINTER = "https://data.thecometfpl.com/current.json";
const PUBLIC_R2_MEDIA_BASE = "https://data.thecometfpl.com/media/";
const BADGE_PATH = /^premierleague\/(badges\/70\/t\d{1,5}\.png)$/;
const PLAYER_25_PATH = /^premierleague25\/photos\/players\/(?:40x40|110x140)\/(\d{1,9})\.png$/;
const PLAYER_LEGACY_PATH = /^premierleague\/photos\/players\/110x140\/p(\d{1,9})\.png$/;

export function playerPhotoUrl(code: number, cssPixels = Infinity): string {
  const size = cssPixels <= 40 ? "40x40" : "110x140";
  return `${PL_CDN_ORIGIN}premierleague25/photos/players/${size}/${code}.png`;
}

export function legacyPlayerPhotoUrl(code: number): string {
  return `${PL_CDN_ORIGIN}premierleague/photos/players/110x140/p${code}.png`;
}

export function teamBadgeUrl(teamCode: number): string {
  return `${PL_CDN_ORIGIN}premierleague/badges/70/t${teamCode}.png`;
}

/** Resolve a CORS-safe URL for PNG table capture without altering live <img> rendering. */
export function captureMediaUrl(src: string): string | null {
  if (!src.startsWith(PL_CDN_ORIGIN)) return null;
  const relative = src.slice(PL_CDN_ORIGIN.length);
  const badge = BADGE_PATH.exec(relative);
  const player25 = PLAYER_25_PATH.exec(relative);
  const playerLegacy = PLAYER_LEGACY_PATH.exec(relative);
  const r2Subpath = badge
    ? badge[1]
    : player25
      ? `players/110x140/${player25[1]}.png`
      : playerLegacy
        ? `players/110x140/${playerLegacy[1]}.png`
        : null;
  if (!r2Subpath) return null;
  if (import.meta.env.VITE_PUBLIC_DATA_POINTER?.trim() === PUBLIC_R2_POINTER) {
    return `${PUBLIC_R2_MEDIA_BASE}${r2Subpath}`;
  }
  const base = (import.meta.env.BASE_URL || "/").replace(/\/?$/, "/");
  return `${base}fpl-media/${relative}`;
}
