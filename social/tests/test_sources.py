"""In-memory public releases with synthetic dimensions. No API calls."""

import gzip
import json

import httpx
import pytest

from comet_social import sources as s


def release():
    stamp = "2026-12-25T10:00:00+00:00"
    objects = {}
    manifest = {
        "schema": "fpl.dashboard-read-models",
        "json_schema_version": 9,
        "generated_at": stamp,
        "files": {},
    }
    for path in s.LIMITS:
        if path.startswith("data/") and "manifest" not in path:
            name = path[5:-5]
            objects[path] = s._encoded(
                {
                    "schema": "fpl.dashboard-" + name.replace("_", "-"),
                    "json_schema_version": 1 if "provisional" in path else 9,
                }
            )
            manifest["files"][path[5:]] = {"sha256": s._sha(objects[path])}
    manifest["content_sha256"] = s._digest(
        {k: v for k, v in manifest.items() if k != "generated_at"}
    )
    objects["data/manifest.json"] = s._encoded(manifest)
    objects["sdp/publication_status.json"] = s._encoded(
        {
            "schema": "fpl.dashboard-publication-status/v1",
            "exported_at": stamp,
            "data_manifest_sha256": manifest["content_sha256"],
        }
    )
    inventory = {
        k: {"sha256": s._sha(objects.get(k, b"{}")), "size_bytes": len(objects.get(k, b"{}"))}
        for k in s.INVENTORY
    }
    digest = s._digest(inventory)
    prefix = "generations/" + digest
    files = {prefix + "/" + k: gzip.compress(v) for k, v in objects.items()}
    files["current.json"] = s._encoded(
        {
            "schema": "fpl.public-dashboard-current",
            "schema_version": 1,
            "base_path": prefix,
            "files": inventory,
            "generation_sha256": digest,
            "published_at": stamp,
        }
    )
    raw = {
        "bootstrap-static": {
            "events": [{"id": i, "deadline_time": "2026-08-20T00:00:00Z"} for i in range(1, 39)],
            "teams": list(range(20)),
            "elements": list(range(400)),
        },
        "fixtures": list(range(380)),
    }
    sha = {k: s._sha(s._encoded(v)) for k, v in raw.items()}
    cid = s._sha(s._encoded([stamp, sha]))
    files["live-fpl/current.json"] = s._encoded(
        {
            "schema": "fpl.current-official-reporting",
            "schema_version": 1,
            "season": "2026-27",
            "captured_at": stamp,
            "sources": sha,
            "capture_id": cid,
        }
    )
    for endpoint, r in raw.items():
        files[f"live-fpl/captures/{cid}/{endpoint}.json.gz"] = gzip.compress(s._encoded(r))
    return files


def read(files):
    def handler(request):
        assert request.method == "GET" and "Authorization" not in request.headers
        assert str(request.url).startswith(s.BASE)
        path = request.url.path.lstrip("/")
        if path == "news/current.json":
            return httpx.Response(404)
        if path.endswith("rest_summary.json"):
            return httpx.Response(200, content=b"{}")
        return httpx.Response(200, content=files[path])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return s.load_public(client)


def test_public_replay_and_missing_news():
    d = read(release())
    assert not d["offline"] and len(d["official"]["fixtures"]) == 380
    assert d["warnings"] == ["news_unavailable"]


@pytest.mark.parametrize(
    "suffix", ["fixtures.json.gz", "bootstrap-static.json.gz", "players.json", "summary.json"]
)
def test_corrupt_object_blocks_everything(suffix):
    files = release()
    key = next(k for k in files if k.endswith(suffix))
    files[key] = b'{"altered":true}'
    with pytest.raises(ValueError, match="digest mismatch"):
        read(files)


def test_tampered_pointer_and_oversize_and_duplicate_keys():
    files = release()
    pointer = json.loads(files["current.json"])
    pointer["base_path"] = "../private"
    files["current.json"] = s._encoded(pointer)
    with pytest.raises(ValueError, match="generation"):
        read(files)
    with pytest.raises(ValueError, match="Oversized"):
        s._decoded(gzip.compress(b"z" * 10000), 8)
    with pytest.raises(ValueError, match="Duplicate"):
        s._parse(b'{"a":"b","a":"c"}')
    with pytest.raises(ValueError):
        s.instant("2026-12-02T00:00:00")


def test_redirect_never_followed():
    calls = []

    def redirect(req):
        calls.append(req.url)
        return httpx.Response(302, headers={"Location": "https://invalid.example"})

    with httpx.Client(transport=httpx.MockTransport(redirect), follow_redirects=True) as client:
        with pytest.raises(httpx.HTTPError):
            s.load_public(client)
    assert len(calls) == 1


def test_local_retained_snapshot_requires_original_wire_bytes(tmp_path):
    files = release()
    official = tmp_path / "official"
    official.mkdir()
    sums = []
    for path, raw in files.items():
        if path.startswith("generations/"):
            p = tmp_path / path.split("/", 2)[2]
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(gzip.decompress(raw))
        elif path.startswith("live-fpl/captures/"):
            p = official / path.split("/")[-1]
            sums.append(f"{s._sha(raw)}  snapshots/test/{p.name}")
            p.write_bytes(raw)
        elif path == "live-fpl/current.json":
            (official / "manifest.json").write_bytes(raw)
    (official / "SHA256SUMS").write_text("\n".join(sums))
    assert s.load_local(tmp_path)["offline"]
    (official / "fixtures.json.gz").write_bytes(b"broken")
    with pytest.raises(ValueError, match="snapshot digest"):
        s.load_local(tmp_path)
