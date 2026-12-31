# Combined Summary gameweek briefing

Summary now offers **Create GW briefing** for its selected forecast and current
schedule gameweek. It produces one English or Thai text message, with Copy text,
native Share, Copy for Facebook and TXT download. A direct LINE link is offered
only when the complete encoded message fits the existing application URL bound;
longer messages use copy/native sharing without truncation. Facebook requires
the user to paste the copied text. No message is posted automatically.

Every scheduled fixture appears once, in kickoff order:

```text
1) Home club (n) - (m) Away club
Kickoff · original expected-goal estimates
Home team news / press conference
Home player rest days and midweek minutes
Away team news / press conference
Away player rest days and midweek minutes
```

The owner-requested order keeps each team's press-conference summary immediately
before its rest section, in both English and Thai and for every DGW leg.

The headline numbers retain Score Prediction's rounded expected-goal display,
explicitly labelled as averages rather than exact-score picks. Missing or moved
forecast fixtures remain in the schedule with unavailable scores. Conflicting
schedule identities prevent a purported complete briefing. No new distribution,
probability, availability adjustment or model quantity is computed.

The rest sections include up to **five players per club**, selected by current-season
observed points per appearance before the selected GW. Selection joins the selected
forecast roster to published actuals by season and permanent player code. Each played
fixture leg counts as an appearance, including both DGW legs; DNPs are excluded.
Finalized rows use replayed 2026/27 points, while explicitly provisional rows use raw
recorded points and the message labels their inclusion. Finalized observations replace
their provisional predecessors only after the existing fixture identity checks. A
missing value on an appeared leg makes that player's average unavailable. No previous
season, future fixture, forecast xP, position or rest-report availability affects ranking.
Equal averages break ties by permanent player code. Fewer than five eligible players
stay fewer; failed or conflicting history never falls back to the full roster.

Each entry is `🟠 Player (90)`, `🟡 Player (30)`, `Player (0)` or `Player (—)`.
Identical rest gaps are grouped once, for example:

```text
• 3d (68.0h) gap: 🟠 Player A (90), 🟡 Player B (30)
• rest unavailable for this fixture: Player C (—)
```

Each DGW fixture has its own numbered section and club leg number, with the same
key-player cohort across the GW. Rest joins require the
exact season, stable player/club codes, fixture, venue and kickoff. A report for
the first leg is never reused for the second leg. Later-leg rest remains unavailable
until the preceding appearance is actually witnessed. Blank weeks add no invented
fixture. The existing top-15 xP widget remains a separate quick view.

Rest uses published kickoff gaps and nominal club minutes. An unknown report is
not zero minutes or proof of rest. A confirmed non-participation can show zero;
a club without a midweek fixture has no measured minute value. Legacy reports
without both additive load fields remain valid. National-team minutes are not
captured, and incomplete schedule coverage stays visible in the message.

News is limited to dated @FFScout injury, suspension, squad and press-conference
reports from the selected season and club, within seven days. A different-GW
edition, demo, future-dated record, unresolved identity or failed source remains
unavailable. Reviewed status text and uncertainty are preserved verbatim, with
post timestamps and attribution. Individual source URLs are omitted from the
shareable message in both languages; the original links remain on the News page.
THE COMET's footer link remains. Source validation and retained news records are
unchanged. Missing reports do not establish fitness.

The existing news publisher now assigns stable club identity only when the exact
reviewed `CLUB | Team news` heading of `ffscout_press_conferences_v2` matches one
unique club name/code in the same edition's official bootstrap registry. It does
not fuzzy-match player names or rewrite captured observations. Three shorter
headings use explicit mappings to Coventry City/9, Hull City/88 and Ipswich Town/40,
checked against the official registry on 16 October. Both exact canonical name
and code must still match. The existing roundup metadata pins registry season,
capture time and SHA-256. No additional
paid call, autonomous summary approval or news-capture scheduler is introduced.

The live feed inspected during implementation was generated on 14 October from
8–9 October reports. Those reports have expired from this briefing; new news
requires the existing capture, factual review and publication process. The UI
honestly shows no verified update until that process publishes current reports.

News, rest and the existing finalized/provisional player actuals load only when the
user opens the briefing. Initial Summary loading is unchanged. The briefing retains
only current-season merged history, reuses the shared validated read-model cache,
and does not request the 15 MB SDP statistics bundle. The existing actuals request
is bounded by the public-data payload budget and shared with Players/Player Analytics.
The established schema-v9 files, forecasts and published payloads are unchanged.

Initial validation: all 829 dashboard tests passed, including DGW separation, all-player
coverage, missing/moved fixtures, stale or misidentified news, null-versus-zero
rest, language switching, source failure and full-text copying. The 80 Python
news checks pass. Dashboard production build, Ruff and strict mypy pass. The
existing repository formatting failures remain separately documented.

Browser verification on the built local page used the actual sanitized GW7 data:
all ten fixtures appeared in kickoff order, the English message contained 13,286
characters, and Copy text confirmed success. Responsive DOM inspection found the
text area narrower than the viewport. Screenshot capture timed out, so no visual
screenshot or physical iOS verification is claimed.

## Owner follow-up: minute markers and current GW7 news

The English unknown-minute legend reads **midweek minutes unknown or did not
play**, with the equivalent Thai wording. It describes the two possibilities;
it does not reclassify missing evidence as confirmed non-participation. The compact
format uses `(—)` for unavailable durations, including witnessed appearances whose
minutes were not measured and clubs without a midweek fixture. Measured zero remains
`(0)`; the descriptive rest report itself retains the detailed participation status.

Each player name in the shared message carries **🟠** for more than 45 published
nominal midweek minutes or **🟡** for a positive total up to and including 45.
Zero, missing minutes and an unavailable fixture-matched report have no marker.
The symbols use the reported total, not xP or a fitness inference. The legend is
included in both languages and remains part of the copied/downloaded text.

The existing bounded, authorized FFScout capture retrieved 47 posts from
15–16 October. Twenty current club reports were selected, using the later Hull
duplicate and excluding promotional posts. Each English/Thai editorial digest
was checked against its complete retained post, with append-only exact-summary
review receipts and `Codex-source-reviewed-editorial` provenance. This is agent
review, not independent human approval. No additional language-provider call or
new unattended capture schedule was used.

All 20 clubs match the current official season registry. Spurs' report explicitly
retains the pending Sunday, 18 October conference and Bentancur's three-gameweek
suspension; it is not labelled a completed conference. Other reports preserve
uncertainty, training-only updates and FFScout's own stated inferences.

The refreshed news edition was published and independently read back with SHA-256
`ffd5e7b46797417ca775b48a5102d264706f90fcf2473677cd81c3ae897070e1`.
Private source/review records and the official registry replay remain under the
existing operations news directory. No forecast generation was republished.

Validation: **838 dashboard tests** and **80 Python news checks** pass. Dashboard
lint and the hosted production build pass with the existing lint warnings. The
new regression checks cover 45 versus 46 minutes, zero/null values, witnessed
appearances with unknown minutes, grouped player names, both languages and no
marker on a later DGW leg without a matching rest report. Python source and the
previously documented unrelated full-suite/format failures are unchanged.

Live text verification found 115 orange and 55 yellow player markers across all
ten GW7 fixtures, with zero/unknown minutes unmarked and all 20 current news links
present in both languages. Copying the entire English message succeeded. The
marker update deployed through Pages run `38985760189` (merge `2047337`).

The screenshot check found that an older Windows emoji font rendered the two
circles as empty boxes. An explicit system emoji fallback alone did not fix it.
The shared message now includes a self-hosted **840-byte** Noto Color Emoji WOFF2
subset restricted to U+1F7E0 and U+1F7E1, with native Apple Color Emoji preferred
on Apple devices. It leaves the Unicode copy/share text unchanged. The font has
no runtime Google request or new npm dependency. Its SIL Open Font License is
included at `dashboard/public/licenses/noto-color-emoji-OFL.txt`.

Source: [Noto Emoji](https://github.com/googlefonts/noto-emoji), obtained via the
Google Fonts CSS API's exact two-character `text` subset using a modern browser
user agent. The retained WOFF2 SHA-256 is
`a15dd66c82288446c8fcaca5275339854715538770c061d1b4d3594e7176e653`.
The subset response was bounded to 20 KB before retention. The legacy TrueType
response was rejected for exceeding the bound and was never saved or shipped.
The built browser preview visually confirms distinct orange/yellow circles on
the affected Windows browser. No forecast or rest data was changed for this fix.

## Owner follow-up: five key players and compact entries

The full-roster section above was replaced by the top-five current-season
points-per-appearance selection described in this document. Per-player entries
now follow `symbol name (midweek minutes)` in both languages, with rest gaps
printed once per group. The score/news ordering, source-link omission and each
separate DGW fixture remain unchanged.

Validation: **845 dashboard tests pass** with two workers, including 33 briefing
checks for ranking, stable tie-breaking, earlier same-season history, DNPs,
provisional points, missing/conflicting observations, on-demand loading, DGW
cohorts and compact minute markers. The initial unrestricted suite hit an existing
Players-page interaction timeout and a subsequent dependent UI failure; the
complete two-worker run passed without test or timeout changes. Lint and both
ordinary and hosted production builds pass, with the existing lint warnings.
No Python source, model, forecast artifact or public data schema changed.

## Monday match correction

The owner identified Coventry's Monday GW6 match being included in GW7's midweek
minutes. The shared descriptive publisher now uses Tuesday-Thursday UTC; Monday
matches remain part of last-appearance and rest-gap history. The briefing and
Summary rest table display the report's explicit convention, retaining accurate
labels for older Monday-Thursday reports. This also fixes Newcastle's appearances
in the same Monday match. Unmeasured midweek load stays `(—)` without a symbol.

Validation: 137 focused Python publisher/job/publication tests and all 846
dashboard tests pass. Strict mypy for the changed publisher, Ruff for changed
Python files, dashboard lint and hosted build pass. Forecasts and model workload
features are unchanged; this correction applies only to descriptive reporting.

The correction is live through merge `8c25ea9` and successful Pages deployment
`39000500786`. The rest-only R2 generation is
`f6b882360aaa5eb1120314e7846252e06ad2bcbca7d5a8a1158e8cce2de0a36f`.
Independent HTTP/hash verification confirms that only `sdp/rest_summary.json`
changed; the other 16 public files and every player's rest-day/hour gap remain
identical. The original evidence cutoff remains October 16 at 19:01:25 UTC.

Live English and Thai briefings show Coventry's five key players as
`Mfuni (—), Cherif (—), Thomas (—), Dasilva (—), Rudoni (—)` without minute
markers, retaining the seven-day/168-hour gap. Newcastle's Monday-only players
are likewise unmarked. Both languages display the Tuesday-Thursday convention
and contain identical player entries. No forecast or model input was regenerated.

## Key-player absences in the pre-deadline preview (31 December 2026)

The owner asked to merge the Summary [key-player notice](key-players-game-theory.md) into this
preview. The message now carries it in two places:

- **At the top:** the clubs that may lose attack and the clubs on a fitness watch.
- **Under each affected club:** who is out or doubtful, why, how many matches they have missed
  and which of the club's other key players are still there. This line comes before the news.

```text
🔑 คีย์แมนที่ขาด · GW19
🚨 อาจกระทบเกมรุก
• Arsenal: Saka 23% (FPL คาดกลับ 2 ม.ค.)

🔑 ขาด: Saka 23% (เจ็บ · พลาดมาแล้ว 10 นัด · FPL คาดกลับ 2 ม.ค.) → อาจกระทบเกมรุก
↳ คีย์แมนคนอื่น: Ødegaard 15%, Havertz 12%, Madueke 10%, Rice 8%
```

- **Same rule as the notice.** `lib/keyPlayers.ts` owns the five players, the 20% line and the
  wording for both. These are attacking key players. The ⏱️ rest line still uses the separate
  five by points per appearance.
- **Return dates.** FPL can mark a player out and still expect him back by match day. The
  preview and the notice then show FPL's date. The club keeps its level.
- **Flags must match the gameweek.** FPL flags describe one gameweek. If they describe another
  one, or if flags or match history are missing, the message says it was not checked. It never
  implies that every club is complete.
- **Dated.** The footer gives the time of the FPL status and the last kickoff in the match
  history. Shares can lag the latest matches.
- **Display only.** xG, %CS, xP and every published file are unchanged. The 20% line is an
  average tendency from past seasons, not a prediction for one match.

Checked in a browser with the public data of 31 December for GW19: Thai at phone width and
English at desktop width, with no page errors. All 1,076 dashboard tests, lint and the
production build pass.
