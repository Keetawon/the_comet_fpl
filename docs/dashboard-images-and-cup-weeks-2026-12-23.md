# Dashboard images and cup weeks · 2026-12-23

The four theme backgrounds use WebP at quality 85 and keep their original pixel
dimensions. The source PNGs are retained in `dashboard/artwork/backgrounds`.
Player avatars up to 40 CSS pixels try the square CDN photo, then the portrait,
legacy portrait and monogram. Larger avatars start with the portrait. Table
capture uses the existing R2 portrait for either current CDN size.

The weekly calendar includes a Monday cup tie in the preceding weekend’s cup
column when the selected rows include a Friday–Sunday tie in the same
competition. Blackburn v Newcastle remains Monday 11 January at 19:30 UK and
joins the single FAC column for 8–11 January 2027. Daily view keeps its dates.

The public `players.json` carries three vintages in 11.6 MB of uncompressed JSON.
Players displays one vintage at a time. This remains a separate payload issue.
