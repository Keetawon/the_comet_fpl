"""Reconcile this single GW16 editorial review with the exact observed sources."""
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from tempfile import TemporaryDirectory
from fpl.storage.public_news import BilingualSummary, CaptureStatus, NewsStore, SummaryRecord, canonical
from fpl.publish.public_news import export_news_feed, validate_news_feed
from fpl.jobs.publish_public_news import add_roundup
from fpl.ingest.fpl_api import FplApiClient
import hashlib
import json
import httpx
import yaml
from pathlib import Path
from fpl.ingest import public_news_web as web
from fpl.ingest.public_news import NewsCaptureConfig

def sha(body):
    return hashlib.sha256(body).hexdigest()

cfg = NewsCaptureConfig.model_validate(yaml.safe_load(Path("config/public_news.yaml").read_text()))
pl = next(s for s in cfg.web_sources if s.source_id == 'premier_league_pulselive')
def fetch(client, code, item_id):
    club = cfg.web_clubs[code]
    if not (cfg.enabled and club.reuse_approved and pl.reuse_approved):
        raise ValueError(code)
    _, raw = web._fetch(client, f"{web.PULSE}text/EN/{item_id}", hosts={web.host(web.PULSE)})
    row = json.loads(raw)
    if row["id"] != item_id:
        raise ValueError(code)
    stamp = web._timestamp(row['date'])
    title = web._plain(row['title'])
    if item_id == 4797197:
        return web.Candidate("https://www.premierleague.com/en/news/4797197", title, code, stamp, web._plain(row['body']), pl.source_id, pl.name)
    if any(not s.reuse_approved for s in cfg.web_sources if s.club == code and s.adapter == 'club_html'):
        raise ValueError(code)
    hosts = set(club.official_hosts)
    url, page = web._article(client, row["hotlinkUrl"], hosts=hosts)
    return web.Candidate(url, title, code, web._published(page) or stamp, web._article_text(page), "official_"+code.lower(), club.official_name)


BASE = "a3e02facf659c2901473b2b1383a150cd5c6aa27d3f4bbdc512b7d6a41025230"
REVIEW = "25d538e160a173626b334d8562acf2eb8b2faa6c479f528fc65a30999d3d1de7"
SOURCES = {
    "ARS": [
        4797454,
        "b246d232ff139a75db147329e85b6e92ad7850a2ff40ef2133496839a9f64926"
    ],
    "MCI": [
        4797360,
        "d975bab6549fce4e68fe62df851008ff16a8931d62f4bb28e95b2ee6fcbd4939"
    ],
    "BRE": [
        4797472,
        "fcc6d5bd2db6408465b7d6acbdc667c02461fb670f3a3f646b80aeb3eec605a3"
    ],
    "CRY": [
        4797428,
        "f5787fb3ede59624f143af521dd4da4f6e5c0356aae205950ef9ade3d24932f2"
    ],
    "AVL": [
        4797508,
        "5f92b3bb110d681184c8f1d305751f591cb863495cb87dcfdf46cf255b62065c"
    ],
    "PL": [
        4797197,
        "b6730c1f659ab2729992de2e29223c37be1f2f3cc486e49cb70dfcc128f7af21"
    ]
}
def now():
    return datetime.now(UTC)

def build(path):
    review = Path("scripts/gw16_review.json").read_bytes()
    if sha(review) != REVIEW or cfg.web_season != "2026-27":
        raise ValueError("Review changed")
    rows = json.loads(review)
    store = NewsStore(path)
    counts = Counter()
    names = {}
    with httpx.Client() as client:
        _, raw = web._fetch(client, "https://data.thecometfpl.com/news/current.json", hosts={"data.thecometfpl.com"})
        if sha(raw.encode()) != BASE:
            raise ValueError("Previous edition has changed")
        old = json.loads(raw)
        validate_news_feed(old)
        items = {}
        for key, (item_id, digest) in SOURCES.items():
            item = fetch(client, "HUL" if key=="PL" else key, item_id)
            if not item.published or sha(item.text.encode()) != digest:
                raise ValueError(f"Source changed: {key}")
            items[key] = item
    for code,(title_en,title_th,en,th) in rows.items():
        club = cfg.web_clubs[code]
        if not club.reuse_approved:
            raise ValueError(code)
        item = replace(items.get(code,items["PL"]),club=code)
        obs, raw_record = web.web_observation(item,pl,club,cfg.web_season,now())
        store.append(obs,raw_record)
        counts[obs.source_id]+=1
        names[obs.source_id]=obs.source_name
        summary = BilingualSummary(title_en=f"{club.team_name} · {title_en}",title_th=f"{club.team_name} · {title_th}",summary_en=en,summary_th=th,category={"NFO":"suspension","BRE":"squad","IPS":"squad"}.get(code,"injury"),has_substantive_update=True)
        record = SummaryRecord(content_sha256=obs.content_sha256,model="Codex-source-reviewed-editorial",prompt_sha256=sha(b"GW16 injury reports in EN and TH. Distinguish absences, doubts and returns. No XI predictions."),summarized_at=now(),summary=summary)
        store.save_summary(record)
        store.review_summary(record,approved=True,reviewed_at=now(),reason="GW16 exact bilingual editorial review "+REVIEW+" and source digest "+SOURCES.get(code,SOURCES["PL"])[1])
        print("Review",code,obs.content_sha256,sha(canonical(record.model_dump(mode="json"))))
    for k,count in counts.items():
        store.record_status(CaptureStatus(source_id=k,source_name=names[k],source_kind="web",checked_at=now(),status="ok",reason="GW16 availability updates checked against the original reports.",observations=count,summarized=count,summary_status="ok",reuse_approved=True))
    doc = export_news_feed(path,as_of=now())
    changed = {cfg.web_clubs[k].team_code for k in rows}
    if {s["team_code"] for s in doc["stories"]} != changed:
        raise ValueError("Incomplete export")
    kept = [s for s in old["stories"] if s["team_code"] not in changed]
    if len(kept)!=7:
        raise ValueError("Expected seven continuing reports")
    keep_sources = {s["source_id"] for s in kept}.difference(counts)
    doc["sources"].extend(s for s in old["sources"] if s["source_id"] in keep_sources)
    doc["stories"].extend(kept)
    with FplApiClient() as api:
        bootstrap = api.raw_bootstrap_static()
    captured = now()
    doc["generated_at"] = captured.isoformat()
    result = add_roundup(doc,bootstrap,captured_at=captured)
    if result["roundup"]["gw"]!=16 or result["roundup"]["season"]!="2026-27":
        raise ValueError("Wrong deadline")
    stories = result["stories"]
    if len(stories)!=20 or len({s["team_code"] for s in stories})!=20 or "briefing pending" in str(stories).lower():
        raise ValueError("Team coverage")
    validate_news_feed(result)
    return result

with TemporaryDirectory() as tmp:
    edition = build(Path(tmp)/"news.sqlite3")
    data = canonical(edition)
    Path("gw16.json").write_bytes(data)
    print("Verified GW16",len(edition["stories"]),sha(data))
