# Hybrid web-first public news (2026-11-27)

## Capture and publication

The checked-in configuration runs free web collection over a 72-hour window.
It sets both `x_enabled: false` and `summarize: false`. A bearer token beside the
store or in the process environment does not enable X. The private capture
receipt includes the number of X requests actually sent.

Use `--include-x` for an explicit X capture, or set `x_enabled: true` in a
private config. The configured @FFScout source still requires reuse approval
and a bearer token. The shipped config leaves reuse approval unset for
publication (`reuse_approved: false`). `--web-only` takes precedence over a
private config's X setting. X reservations are made per attempt before issuing
the request. The checked-in request bound is ten results and one page, with
the existing incomplete-window guard. An operator can configure the bound and
window for an approved follow-up. The official FPL snapshot overlay remains
available via `--fpl-snapshot` and its explicit `--season`.

The web adapters filter headlines and links before article requests, bound
response reads to 1 MB and keep at most 12,000 characters of cleaned text per
article. They require a timezone-aware publication date from the source.
Article publication metadata supersedes the feed timestamp when available.
An edit timestamp does not establish the publication date. Syndicated club
stories keep their verified official club attribution and canonical article
link. A league-origin article is credited to the Premier League. The stored
link omits tracking queries and fragments.

For syndicated club teasers under 450 characters, the adapter checks the
club article for a longer team update even when the teaser mentions an injury.
If the optional read fails, an independently qualifying teaser stays available
for review and the receipt records the skipped read. The headline filter
also checks for Lionesses coverage. The preview parser recognises
“In contrast, [away club]” as a change of side in the Team News section.

The capture selects the two newest distinct qualifying primary reports per
club. Sports Mole is consulted for teams with no qualifying primary report in
the window, including retained primary observations. It uses the article's
Team News section and requires an identifiable split between the two clubs.
Predictions and projected lineups are excluded. A feed with usable evidence
and unreadable articles records a successful check with a skipped-article count.
A failed source with no usable evidence is recorded as an error. Other sources
continue independently.

Captured article text and hashes stay in private SQLite. For a reviewed
edition, use an authorized private configuration with `summarize: true` and
review the English and Thai summaries against the evidence. AI output alone
cannot publish. The publisher requires a retained capture receipt, a
substantive bilingual summary with exact approval at export time, a publication
date within seven days, and a source that is still approved for reuse.
Set `reuse_approved: false` on an individual `web_sources` entry or on a
`web_clubs` entry to withdraw that club's official publisher identity. When a
club's direct index and syndicated articles share one identity, both approvals
are required. Capture records the withdrawal even when networking is disabled.
The public feed reserves its 50 source slots for published stories first and
fills the remaining slots with the most recently checked sources.

The roundup resolves web reports against the active official FPL registry by
season and unique permanent club code, taking the display name from that
registry. Consolidated text uses the highest-priority report per club, with the
newest report winning within its tier. The News page retains individual
approved stories and their original article links. The Summary GW Briefing
names the actual publisher. The compact briefing and all-team roundup omit
standalone “Not specified” / “ไม่ระบุ” rows for any status when there is a
substantive line to show. The original reviewed summaries remain intact.

## Configured sources

The [configuration](../config/public_news.yaml) contains the season-specific
20-club codes and exact URLs. The Premier League's PulseLive English text feed
and injury rail are primary sources for the full club registry.

| Club | Direct official club index | Regional RSS |
|---|---|---|
| ARS | — | football.london |
| AVL | Aston Villa | Birmingham Live |
| BHA | — | Sussex Express |
| BOU | — | — |
| BRE | Brentford | — |
| CHE | — | football.london |
| COV | — | CoventryLive |
| CRY | — | — |
| EVE | — | Liverpool Echo |
| FUL | — | — |
| HUL | — | Hull Live |
| IPS | Ipswich Town | East Anglian Daily Times |
| LEE | Leeds United | Yorkshire Evening Post |
| LIV | — | Liverpool Echo |
| MCI | Manchester City | Manchester Evening News |
| MUN | Manchester United | Manchester Evening News |
| NEW | Newcastle United | ChronicleLive |
| NFO | — | Nottinghamshire Live |
| SUN | — | Sunderland Echo |
| TOT | — | football.london |

Sports Mole's Premier League previews are the only Tier 2 source. Hayters,
Bournemouth Echo, Premier Injuries, The Guardian and Fantasy Football Scout's
website/API are excluded.

## Live verification

The 27 November 2026 capture finished at **16:25 UTC** in a fresh temporary
SQLite store outside dashboard assets. The adjacent `.env` contained an inert
test bearer token. The job used the checked-in config with summarization off.

| Result | Clubs | Observations |
|---|---|---:|
| Tier 1 | ARS, AVL, BHA, BOU, BRE, CHE, COV, EVE, HUL, IPS, LEE, LIV, MCI, MUN, NEW, NFO, SUN, TOT | 31 |
| Tier 2 | CRY, FUL | 2 |
| No captured report | — | 0 |

In the original verification, Sussex Express retained one qualifying Brighton
report and hit an error reading another candidate. The regression test now
checks that this outcome reports a successful partial read. The receipt reported **0 X requests**. The
reservation table held **0 rows and $0.00 reserved** across both paid
providers. The summaries table was empty. Coverage counts are captured
candidates for review. The live check did not publish an edition or modify the
production news store.

To repeat in a fresh private scratch directory:

~~~powershell
$env:PYTHONPATH = "src"
python -m fpl.jobs.capture_public_news --config config/public_news.yaml --store <scratch>/news.sqlite3 --output <scratch>/receipt.json
~~~
