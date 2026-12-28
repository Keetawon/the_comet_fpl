import { useState } from "react";
import type { VenueMetric, VenueSample, VenueTier, VenueUnit } from "@/data/types";
import { formatDisplayDateTime, useLanguage } from "@/lib/i18n";
import type { MatchPreview } from "@/lib/matchPreview";
import { cn } from "@/lib/utils";
import { metrics, tiers, venueMatch, type VenueMatch } from "@/lib/venueMatchup";

const field = "min-h-11 min-w-0 max-w-full rounded-lg border bg-background px-2 text-sm font-medium focus-visible:outline-2";
const toggle = "min-h-10 rounded-lg px-2 text-sm font-medium focus-visible:outline-2 aria-pressed:bg-primary aria-pressed:text-primary-foreground hover:bg-muted";

function useLabels() {
  const { tx } = useLanguage();
  const tier: Record<VenueTier, string> = { weak: tx("Weak", "อ่อน"), normal: tx("Normal", "กลาง"), strong: tx("Strong", "แข็ง") };
  const metric: Record<VenueMetric, string> = {
    expected_goals: tx("Expected goals (xG)", "โอกาสเป็นประตู (xG)"),
    shots_inside_box: tx("Shots inside box", "ยิงในเขตโทษ"),
    shots_outside_box: tx("Shots outside box", "ยิงนอกเขตโทษ"),
    touches_in_opposition_box: tx("Touches in box", "สัมผัสบอลในเขตโทษ"),
    penalty_area_entries: tx("Box entries", "เข้าเขตโทษ"),
  };
  return { tx, tier, metric };
}

function formatGap(value: number) {
  if (Math.abs(value) < 0.005) return "0.00";
  return (value > 0 ? "+" : "") + value.toFixed(2);
}

function Average({ sample, games }: { sample: VenueSample; games: number }) {
  return <div className="flex flex-wrap items-baseline justify-center gap-x-2">
    <span className="font-semibold">{sample.mean?.toFixed(2) ?? "—"}</span>
    <span className="text-xs text-muted-foreground">{sample.measured}/{games}</span>
  </div>;
}

type Side = { name: string; heading: string; unit: VenueUnit; attack: boolean };

function Comparison({ sides, peers = false }: { sides: Side[]; peers?: boolean }) {
  const { metric, tier, tx } = useLabels();
  return <div className="@container">
    <table aria-label={peers ? tx("Same opponents", "คู่แข่งเดียวกัน") : tx("Full venue records", "สถิติรวมแยกเหย้าเยือน")} className="w-full table-fixed text-center text-sm tabular-nums">
      <thead>
        <tr className="grid grid-cols-2 items-start @min-[405px]:table-row">
          <th scope="col" className="col-span-2 mb-2 text-left text-xs font-medium text-muted-foreground @min-[405px]:w-[34%]">
            {peers ? tx("Difference per match", "ส่วนต่างต่อนัด") : tx("Per match · measured / total", "เฉลี่ยต่อนัด · มีข้อมูล / ทั้งหมด")}
          </th>
          {sides.map(({ name, heading, unit, attack }) => <th scope="col" key={name} className="px-1 pb-2 align-top font-semibold">
            <span>{peers ? `${name} · ${attack ? tx("Attack", "เกมรุก") : tx("Defence", "เกมรับ")}` : heading}</span>
            {!peers && <div className="mt-1 space-y-0.5 text-xs font-normal">
              <p className="text-muted-foreground">{unit.games
                ? tx(`${unit.games} games · ${unit.goals} ${attack ? "scored" : "conceded"}`, `${unit.games} นัด · ${attack ? "ยิง" : "เสีย"} ${unit.goals} ลูก`)
                : tx("No games", "ไม่มีนัดที่จบแล้ว")}</p>
              {unit.games > 0 && unit.games < 3 && <p>{tx("Small sample", "ตัวอย่างน้อย")}</p>}
              <p className="font-medium">{unit.tier ? `${tier[unit.tier]} · #${unit.rank}` : tx("Unranked", "ยังไม่มีอันดับ")}</p>
            </div>}
          </th>)}
        </tr>
      </thead>
      <tbody>{metrics.map(key => <tr key={key} className={cn("grid grid-cols-2 items-center border-t @min-[405px]:table-row", !peers && key === "expected_goals" && "bg-muted/60")}>
        <th scope="row" className="col-span-2 px-1 pt-1.5 text-xs font-medium @min-[405px]:py-2 @min-[405px]:text-left @min-[405px]:text-sm">{metric[key]}</th>
        {sides.map(({ unit, name }) => {
          const m = unit.measures[key];
          return <td key={name} className="px-1 pb-1.5 @min-[405px]:py-2">{peers
            ? <><span className="font-semibold">{m.peer_gap === null ? "—" : formatGap(m.peer_gap)}</span>
              <p className="text-xs text-muted-foreground">{tx(`${m.paired} paired · ${m.references} references`, `เทียบได้ ${m.paired} นัด · อ้างอิง ${m.references} นัด`)}</p></>
            : <Average sample={m} games={unit.games} />}</td>;
        })}
      </tr>)}</tbody>
    </table>
  </div>;
}

function OpponentGroups({ selected, opponent }: { selected: Side; opponent: Side }) {
  const { metric, tier, tx } = useLabels();
  const current = opponent.unit.tier;
  const [choice, setChoice] = useState(current);
  const { groups, measures, games } = selected.unit;
  const n = choice ? groups[choice] : 0;
  return <div className="min-w-0 rounded-xl bg-muted/45 p-3">
    <h3 className="text-sm font-semibold">{tx(`${selected.name} vs ${selected.attack ? "defences" : "attacks"}`, `${selected.name} เมื่อเจอ${selected.attack ? "เกมรับ" : "เกมรุก"}`)}</h3>
    <p className="mt-1 text-xs text-muted-foreground">{tx("Grouped before each deadline", "จัดกลุ่มก่อนเดดไลน์ของแต่ละนัด")} · {current
      ? tx(`${opponent.name} at cutoff · ${tier[current]}`, `${opponent.name} อยู่กลุ่ม${tier[current]} ณ วันตัดข้อมูล`)
      : tx(`${opponent.name} unranked at cutoff`, `${opponent.name} ยังไม่มีอันดับ ณ วันตัดข้อมูล`)}</p>
    <div className="my-2 grid grid-cols-3 gap-1" role="group" aria-label={tx("Opponent group", "กลุ่มคู่แข่ง")}>
      {tiers.map(t => <button key={t} type="button" aria-pressed={choice === t} onClick={() => setChoice(t)}
        className={cn(toggle, "border bg-background px-1 text-xs", current === t && "border-primary ring-1 ring-primary")}>
        {tier[t]} <span className="tabular-nums">({groups[t]})</span>
      </button>)}
    </div>
    <p className="mb-1 text-sm font-medium" aria-live="polite">{choice
      ? tx(`${n} of ${games} games${!n ? " · unavailable" : n < 3 ? " · small sample" : ""}`,
        `${n} จาก ${games} นัด${!n ? " · ไม่มีข้อมูล" : n < 3 ? " · ตัวอย่างน้อย" : ""}`)
      : tx("Choose a group to explore", "เลือกกลุ่มเพื่อดูสถิติ")}</p>
    {choice && n > 0 && <dl className="text-sm tabular-nums">{metrics.map(key =>
      <div key={key} className="flex items-center justify-between gap-2 border-t py-1">
        <dt className="text-xs">{metric[key]}</dt>
        <dd><Average sample={measures[key].by_tier[choice]} games={n} /></dd>
      </div>)}</dl>}
    <p className="mt-2 text-xs leading-relaxed text-muted-foreground">{tx(
      `${groups.unclassified} unclassified games stay in the full record. Earlier deadlines can lack a capture or enough games to rank all clubs.`,
      `รวม ${groups.unclassified} นัดที่จัดกลุ่มไม่ได้ไว้ในสถิติรวม เพราะก่อนเดดไลน์อาจไม่มีข้อมูลหรือบางทีมแข่งไม่ครบเกณฑ์`,
    )}</p>
  </div>;
}

export function VenueMatchup({ matches }: { matches: MatchPreview[] }) {
  const { lang, tx } = useLanguage();
  const [fixture, setFixture] = useState<number | null>(null);
  const [away, setAway] = useState(false);
  const [attack, setAttack] = useState(true);
  const available = matches.map(venueMatch).filter((m): m is VenueMatch => !!m);
  const pair = available.find(p => p.match.fixture === fixture) ?? available[0];
  if (!pair) return null;

  const { match, home } = pair;
  function side(atHome: boolean, attacking: boolean): Side {
    const venue = atHome ? "home" : "away";
    const name = match[venue].team.team_name;
    const unit = pair[venue][venue][attacking ? "attack" : "defence"];
    const heading = tx(`${name} ${attacking ? "create" : "allow"} ${atHome ? "at home" : "away"}`,
      `${name} ${attacking ? "เกมรุก" : "เกมรับ"}${atHome ? "ในบ้าน" : "นอกบ้าน"}`);
    return { name, unit, heading, attack: attacking };
  }
  const selected = side(!away, attack);
  const opponent = side(away, !attack);

  return <section aria-labelledby="venue-heading" className="@container comet-glass min-w-0 space-y-3 rounded-2xl border p-3 sm:p-4">
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h2 id="venue-heading" className="text-lg font-semibold tracking-tight">{tx("Home & away records", "สถิติเหย้าและเยือน")}</h2>
        <p className="text-xs leading-relaxed text-muted-foreground">EPL {match.season} · {home.last_final_gw === null
          ? tx("No final games", "ยังไม่มีผลยืนยัน")
          : tx(`Last final GW${home.last_final_gw}`, `ผลยืนยันล่าสุด GW${home.last_final_gw}`)} · {tx("Cutoff", "ตัดข้อมูล")} {formatDisplayDateTime(home.as_of, lang)}</p>
      </div>
      <div className="flex min-w-0 max-w-full flex-wrap items-end gap-2">
        <label className="flex min-w-0 max-w-full grow flex-col gap-1 text-xs font-medium">{tx("Fixture", "คู่แข่งขัน")}
          <select className={field} value={match.fixture} onChange={e => { setFixture(Number(e.target.value)); setAway(false); }}>
            {available.map(({ match: m }) => <option key={m.fixture} value={m.fixture}>{m.home.team.team_name} v {m.away.team.team_name}</option>)}
          </select>
        </label>
        <label className="flex min-w-0 max-w-full grow flex-col gap-1 text-xs font-medium">{tx("Club", "ทีม")}
          <select className={field} value={match[away ? "away" : "home"].team.team_code} onChange={e => setAway(Number(e.target.value) === match.away.team.team_code)}>
            {[match.home, match.away].map(({ team }) => <option key={team.team_code} value={team.team_code}>{team.team_name}</option>)}
          </select>
        </label>
        <div className="grid grow grid-cols-2 rounded-xl border bg-background p-0.5" role="group" aria-label={tx("Perspective", "มุมมอง")}>
          <button className={toggle} type="button" aria-pressed={attack} onClick={() => setAttack(true)}>{tx("Attack", "เกมรุก")}</button>
          <button className={toggle} type="button" aria-pressed={!attack} onClick={() => setAttack(false)}>{tx("Defence", "เกมรับ")}</button>
        </div>
      </div>
    </div>
    <div className="grid gap-4 @min-[790px]:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
      <div className="min-w-0">
        <Comparison sides={[selected, opponent]} />
        <p className="mt-2 text-xs leading-relaxed text-muted-foreground">{tx(
          "Ranks use goals scored or conceded per game at that venue. Check xG and sample size alongside them. Model strength, forecasts and FDR are separate.",
          "จัดอันดับจากประตูที่ยิงหรือเสียต่อนัด แยกเหย้ากับเยือน ดู xG และจำนวนนัดประกอบด้วย สถิตินี้แยกจากค่าความแข็งแกร่งของโมเดล ผลคาดการณ์ และ FDR",
        )}</p>
      </div>
      <OpponentGroups key={`${match.fixture}/${away}/${attack}/${home.source_sha256}`} selected={selected} opponent={opponent} />
    </div>
    <details className="border-t pt-2 text-sm">
      <summary className="cursor-pointer py-1 font-semibold focus-visible:outline-2">{tx("Against the same opponents", "เทียบกับทีมอื่นที่เจอคู่แข่งเดียวกัน")}</summary>
      <p className="mb-3 text-xs leading-relaxed text-muted-foreground">{tx(
        "Compare each attack with other teams facing that defence, and each defence with what that attack created against other teams. Home and away stay separate. Each paired game counts once, regardless of the number of reference games. A positive gap means more created in attack or more conceded in defence.",
        "เทียบเกมรุกกับทีมอื่นที่เจอเกมรับเดียวกัน และเกมรับกับสิ่งที่คู่แข่งทำได้เมื่อเจอทีมอื่น แยกเหย้าและเยือนเสมอ แต่ละนัดที่เทียบได้น้ำหนักเท่ากัน แม้จำนวนนัดอ้างอิงต่างกัน ค่าบวกหมายถึงสร้างโอกาสได้มากขึ้นในเกมรุก หรือปล่อยให้คู่แข่งสร้างโอกาสมากขึ้นในเกมรับ",
      )}</p>
      <Comparison sides={[selected, opponent]} peers />
    </details>
    <details className="text-xs leading-relaxed text-muted-foreground">
      <summary className="cursor-pointer py-1 text-sm font-semibold text-foreground focus-visible:outline-2">{tx("Coverage & rankings", "ข้อมูลและการจัดอันดับ")}</summary>
      <p>{tx(
        "Only confirmed final results count. Provisional form stays separate. All situations count, including penalties and red cards. Only xG has a verified definition. Shot, touch and entry counts use provisional provider definitions. A dash means unavailable.",
        "นับเฉพาะผลยืนยันแล้ว แยกจากฟอร์มที่รวมผลชั่วคราว รวมทุกสถานการณ์ทั้งจุดโทษและใบแดง ยืนยันนิยามแล้วเฉพาะ xG ส่วนการยิง การสัมผัสบอล และการเข้าเขตโทษใช้คำนิยามเบื้องต้นของผู้ให้ข้อมูล ขีดหมายถึงไม่มีข้อมูล",
      )}</p>
      <p className="mt-1">{tx(
        "All 20 clubs need three games at that venue type. More goals scored or fewer conceded rank higher. Ties share the average rank. Strong covers ranks 1–7, weak 14–20 and normal the rest.",
        "ทั้ง 20 ทีมต้องแข่งเหย้าหรือเยือนในกลุ่มนั้นอย่างน้อยทีมละ 3 นัด ยิงมากหรือเสียน้อยได้อันดับดีกว่า ถ้าเท่ากันใช้อันดับเฉลี่ย กลุ่มแข็งอันดับ 1–7 กลุ่มอ่อน 14–20 ที่เหลืออยู่กลุ่มกลาง",
      )}</p>
      <p className="mt-1">{tx(`Corrected kickoffs across the league · ${home.revised_kickoffs}`, `แก้ไขเวลาเตะทั้งลีก ${home.revised_kickoffs} นัด`)}</p>
    </details>
  </section>;
}
