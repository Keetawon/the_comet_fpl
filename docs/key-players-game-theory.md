# Key players: does a club's next match change when one is missing?

Study `key_player_absence_v1`, 30 December 2026. Development-only: the scheduled forecast,
production config, optimizer and frozen evaluations are unchanged.
[Preregistration](key-players-preregistration.md) ·
[held-out result](../results/key_player_absence_v1.json) ·
[GW19 list](../results/key_players_2026_27_gw19.json)

## Answer

**Yes in attack, but less than reputation suggests.** Over 2,786 team-sides, a club missing its
leading creator produced 8.0% less xG, relative to V3's uncorrected rate, than one that had him
(95% interval 2.8% to 13.0%). That is roughly 0.12 xG a match. Team-mates recover about three quarters of what the absentee used to supply.

**In defence, no effect could be confirmed.** Missing defenders and goalkeepers looked harmful
on the development seasons and did not on the held-out ones.

**V3 already has a rule for this, and it cannot tell players apart.** Every regular midfielder
or forward costs the same 0.22 × minutes share, so Haaland and a holding midfielder are equal.

## Which game theory fits

| Concept | Question it answers | Use here |
|---|---|---|
| Shapley value | Who earns the credit? | A player's share of the club's xG + xA. In an additive game the Shapley value is exactly each player's own term, so no sampling is needed |
| Marginal contribution, `v(N) − v(N∖i)` | What does losing this player cost? | The absence effect. It is far smaller than the credit because team-mates respond |
| Key group | What if two are out together? | The value function is concave, so joint losses exceed the sum of single ones |
| Best response | Whom does the coach pick instead? | Tested as a replacement model and rejected: no predictive value (t = 0.1) |
| Network key player (Ballester, Calvó-Armengol and Zenou) | Whose removal shrinks everyone's output most? | The closest theory to the question, but it needs a passing network. The repository has none |

The distinction between credit and criticality matters most. A player with 28% of the credit does
not take 28% of the goals with him. The fitted cost is `1 − (1 − 0.28)^0.24`, or 7.5%.

## Results

Every arm corrects the same V3 rate, refitted before each gameweek. Constants were frozen on
2022-23 to 2024-25. 2025-26 and 2026-27 GW1–17 (940 sides) were then scored once.

| Gate | Development | Held-out | Verdict |
|---|---|---|---|
| P1 A stronger named XI creates more | slope 0.65, t 4.6 | slope 0.68, t 3.4 | SUPPORTED |
| P2 Lost credit lowers the club's xG | slope 0.24, t 2.4 | slope 0.31, t 2.3 | SUPPORTED |
| P3 Player credit beats V3's headcount | xG loss −0.39% | xG loss −0.63%, 95% interval just above zero | SUPPORTED, fragile |

**Do not adopt on P3.** The registered seed gives a lower bound of +0.00001. Five other bootstrap
seeds, tried afterwards, all put it slightly below zero. The key-player arm also does not beat
making no correction at all (−0.04% on xG, interval across zero), and goals barely move (+0.03%).

Splitting the arms afterwards shows where the gain comes from:

| Part alone, against no correction | Held-out xG loss | 95% interval of the gain |
|---|---:|---|
| V3 defence rule | 1.09% worse | −0.0077 to −0.0005 |
| Key-player defence term | 0.63% worse | −0.0049 to +0.0002 |
| V3 attack rule | 0.27% better | −0.0026 to +0.0045 |
| Key-player attack term | 0.51% better | −0.0007 to +0.0044 |

With absentees taken from the last capture before each real 2026-27 deadline, all three
comparisons between the arms usable before a deadline are inconclusive (260 sides, 26 leader absences).

### When it is big enough to matter

Found after scoring, so treat this threshold as a hypothesis:

| Credit missing from regulars | Sides | xG against V3's expectation | Goals |
|---|---:|---:|---:|
| Under 2% | 498 | 1.06 | 1.06 |
| 2–10% | 1,038 | 1.02 | 1.03 |
| 10–20% | 781 | 1.04 | 1.04 |
| 20–30% | 334 | 0.95 | 0.93 |
| 30% or more | 135 | 0.93 | 0.90 |

At 20% or more, xG is 8.7% lower than below it (3.6% to 13.5%) and goals 11.1% lower
(3.4% to 18.1%). One ordinary starter does not reach it. A dominant creator does alone, or two
or three regular attackers together.

## Current list, before GW19

Share of the club's credit, then the change in its scoring rate if that player alone misses out.
Results are final through GW17. The last two columns apply both rules to the players FPL listed as out on 29 December; both show
the club's own attack only. Defenders appear for what they create, not for how they defend.

| Club | GW19 | Most critical | Second | Third | Out on 29 December (lost credit) | Credit rule | V3 rule |
|---|---|---|---|---|---|---:|---:|
| ARS | IPS (H) | Havertz 14% (-3.6%) | Ødegaard 14% (-3.6%) | Rice 9% (-2.3%) | Saka (7%) | -1.6% | 0 |
| AVL | BOU (A) | N.Jackson 22% (-5.7%) | Manzambi 15% (-3.8%) | McGinn 13% (-3.1%) | Gomes, Goretzka, Watkins (9%) | -2.1% | -3.3% |
| BHA | MUN (H) | Groß 17% (-4.4%) | De Cuyper 14% (-3.4%) | Gomez 12% (-3.1%) | Yalcouyé, Dunk (2%) | -0.5% | 0 |
| BOU | AVL (H) | Tavernier 17% (-4.3%) | Evanilson 17% (-4.3%) | Rayan 12% (-2.9%) | Truffert (5%) | -1.2% | 0 |
| BRE | CRY (H) | Thiago 19% (-4.8%) | O.Dango 14% (-3.6%) | Lewis-Potter 12% (-2.9%) | Jensen, Wilson (5%) | -1.2% | 0 |
| CHE | NEW (H) | Palmer 19% (-4.8%) | Rogers 14% (-3.7%) | Neto 14% (-3.4%) | Emegha (5%) | -1.3% | 0 |
| COV | LIV (A) | Rudoni 17% (-4.4%) | Thomas-Asante 13% (-3.2%) | Awoniyi 8% (-1.9%) | Awoniyi, Yirenkyi (11%) | -2.7% | 0 |
| CRY | BRE (A) | Yeremy 16% (-4.0%) | Mateta 15% (-3.7%) | Wharton 9% (-2.3%) | Mateta, Timber, Sarr (18%) | -4.7% | 0 |
| EVE | LEE (A) | Barry 23% (-6.1%) | Dewsbury-Hall 16% (-4.1%) | Garner 9% (-2.3%) | Grealish (7%) | -1.8% | -3.7% |
| FUL | NFO (A) | Iwobi 14% (-3.4%) | Muniz 11% (-2.8%) | Gonzalo 10% (-2.6%) | Bobb, King, Sessegnon (19%) | -5.0% | -3.5% |
| HUL | SUN (A) | McBurnie 20% (-5.2%) | Belloumi 15% (-3.9%) | Thomas 10% (-2.4%) | McBurnie, Gourna-Douath, Stroud, Iroegbunam, Norton-Cuffy (33%) | -9.1% | -10.9% |
| IPS | ARS (A) | Enciso 18% (-4.7%) | Emersonn 16% (-3.9%) | Fatawu 10% (-2.6%) | Palacios (4%) | -0.9% | -3.4% |
| LEE | EVE (H) | Calvert-Lewin 27% (-7.4%) | Bogle 9% (-2.2%) | Tanaka 8% (-2.0%) | Aaronson (2%) | -0.4% | 0 |
| LIV | COV (H) | Isak 19% (-5.0%) | Wirtz 15% (-3.7%) | Szoboszlai 12% (-2.9%) | Kerkez, Gravenberch (3%) | -0.8% | 0 |
| MCI | TOT (H) | Haaland 28% (-7.5%) | Enzo 10% (-2.4%) | Doku 9% (-2.1%) | none | 0 | 0 |
| MUN | BHA (A) | B.Fernandes 24% (-6.4%) | Mbeumo 17% (-4.4%) | Cunha 8% (-1.9%) | Yoro (2%) | -0.4% | 0 |
| NEW | CHE (A) | Barnes 19% (-5.0%) | J.Murphy 8% (-2.0%) | Fernandez-Pardo 8% (-1.9%) | none | 0 | 0 |
| NFO | FUL (H) | Gibbs-White 22% (-5.8%) | Delap 15% (-3.7%) | Ndoye 13% (-3.3%) | none | 0 | 0 |
| SUN | HUL (H) | E.Le Fée 13% (-3.3%) | Isidor 10% (-2.5%) | Hume 9% (-2.3%) | Brobbey, N.Angulo, Xhaka, Talbi (25%) | -6.5% | -6.6% |
| TOT | MCI (A) | Solanke 13% (-3.2%) | Maddison 11% (-2.7%) | Kudus 9% (-2.2%) | Sávio, Richarlison (4%) | -0.9% | 0 |

- **Most dependent on one player:** Man City (Haaland), Leeds (Calvert-Lewin), Man Utd
  (B.Fernandes), Everton (Barry), Aston Villa (N.Jackson) and Nottingham Forest (Gibbs-White).
  Hull's McBurnie also qualifies and is already out.
- **Hull and Sunderland** are past the 20% level now. Fulham and Crystal Palace are close.
- **Crystal Palace shows the gap in V3's rule.** It deducts nothing for 18% of lost credit because
  each absentee is below its 45% recent-minutes cutoff. Mateta played every minute of GW15 and
  GW16 but has 44.2% over ten matches. Credit fades gradually instead, as the club's rating
  absorbs an absence.

## Summary page notice

The owner chose a reader notice over a model change (30 December 2026). The dashboard's Summary
page now lists five key players per club and says which are out or doubtful. It does not change
xP, a forecast or an optimizer input.

**Its share is not the credit in the table above.** That credit fades while a player is out,
because the club's rating absorbs the loss, so Saka shows 7% after ten missed matches. A reader
wants to know how much he matters when he plays. The notice therefore divides his xG + xA by
Arsenal's total in the matches he played this season: 23%, ahead of Ødegaard 15%, Havertz 12%,
Madueke 10% and Rice 8% (30 December, before GW19).

| Key-player share with zero minutes | Sides | xG against all five available | Goals |
|---|---:|---:|---:|
| Under 10% | 293 | -4.7% (-11.0 to +1.6) | -7.3% (-16.1 to +2.1) |
| 10–20% | 754 | -2.0% (-6.5 to +2.8) | -3.3% (-10.0 to +4.4) |
| 20% or more | 666 | -7.8% (-12.2 to -2.7) | -9.5% (-16.5 to -2.0) |

This is a [descriptive check](../results/key_player_notice_v1.json) over 2022-23 to 2026-27 GW17,
relative to V3's uncorrected rate. It was run after the study and is not a new gate. It uses
players who got zero minutes, while the notice uses FPL flags before the deadline.

- **May hurt their attack:** key players who are out total 20% or more.
- **Fitness watch:** the total reaches 20% only if the doubtful players also miss out.
- **Effect unclear:** someone is out but the total stays below 20%.
- Other regular starters with a flag are named without an effect, which matters most for
  defenders and holding midfielders.
- If FPL expects a player back by match day, his return date is shown next to him. The level
  does not change.
- The shareable [gameweek preview](summary-gameweek-briefing-2026-10-17.md) carries the same
  absences.
- Players FPL marks `u` have left the squad and are not counted. Clubs appear after four matches
  with measured xG.

## Limits

- Zero minutes includes rest and rotation. Clubs may rest leaders in matches that differ in other
  ways, so these are associations, not causal effects.
- The strongest signal is the named XI. FPL deadlines pass before most team sheets, so it cannot
  help the scheduled forecast.
- Player with-and-without records had almost no predictive value (t = 0.7 for xG). Do not rank
  key players by them.
- About 25 feature variants were tried on development seasons.
- The replay lacks SDP inputs, so its base rate is close to production V3 but not equal to it.
- Credit counts goals and assists. A ball-winner or a dominant centre-back will not appear.

## Data defect found

The archive stores `starts = 0` for every player in 2022-23 GW1–15, where it should be unmeasured
(`NULL`). `build_v3_runtime` reads those rows as observed non-starts. V3's decay makes the effect
on current forecasts small by construction; it was not measured. The study works around it and
does not change the mart.

## Next steps, each needing owner approval

1. The attack-only shadow rule proposed earlier is dropped. The owner chose the notice instead.
2. Test removing V3's defensive absence penalty. It is the clearest weakness found here, but the
   evidence is post-hoc.
3. For defenders and midfield anchors, collect passing or on-ball value data first.

## Reproduce

```bash
python -m fpl.jobs.build_db --db fpl.duckdb
python -m fpl.jobs.load_snapshots --db fpl.duckdb \
  snapshots/player-history/2026-27/gw-17 snapshots/daily/2026-12-29/2026-12-29T143413Z
python scripts/key_player_study.py develop --db fpl.duckdb
python scripts/key_player_study.py report --db fpl.duckdb \
  --as-of 2026-12-30T00:00:00+00:00 --out key_players.json
python scripts/key_player_study.py notice --db fpl.duckdb \
  --as-of 2026-12-30T00:00:00+00:00 --out notice.json
```

`evaluate` refuses to run again while the held-out result exists.

## Sources

- Ballester, Calvó-Armengol and Zenou (2006),
  [Who's Who in Networks. Wanted: The Key Player](https://www.econometricsociety.org/publications/econometrica/2006/09/01/whos-who-networks-wanted-key-player).
- Cefis, Metulini and Carpita (2026),
  [a restricted Shapley value for football built on xG and passing networks](https://arxiv.org/abs/2603.11016).
- Bajons and Hornik (2024),
  [regularized adjusted plus-minus for football](https://arxiv.org/abs/2407.17832).
- Eliakim and colleagues (2020),
  [injury days and Premier League position](https://bmjopensem.bmj.com/content/6/1/e000675).
