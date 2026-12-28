"""Capture official FPL inputs for local review with the repository root Python.

Run from the repository root with a new --output directory. The three files
follow the hourly reporting job's evidence format. No credentials are needed.
"""

import argparse
import gzip
import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fpl.ingest.fpl_api import FplApiClient
from fpl.ingest.live_snapshot import capture_payload
from fpl.jobs.refresh_official_fpl import MAX_BYTES, build, encoded


def capture(output: Path) -> dict[str, Any]:
    """Read both sources, validate the season and promote a complete directory."""
    if output.exists() or output.is_symlink():
        raise FileExistsError("Use a new official capture directory")
    with FplApiClient() as client:
        bootstrap = client.raw_bootstrap_static()
        fixtures = client.raw_fixtures()
    document = build(bootstrap, fixtures, captured_at=datetime.now(UTC))
    receipt = encoded(document)
    if len(receipt) > MAX_BYTES:
        raise ValueError("Oversized official reporting receipt")

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix=".official-") as temp:
        stage = Path(temp) / "evidence"
        stage.mkdir()
        for endpoint, raw in (("bootstrap-static", bootstrap), ("fixtures", fixtures)):
            checked = capture_payload(endpoint, raw)
            if checked.sha256 != document["sources"][endpoint] or checked.byte_count > 10_000_000:
                raise ValueError("Invalid or oversized replay input")
            blob = gzip.compress(checked.payload_json.encode(), mtime=0)
            (stage / f"{endpoint}.json.gz").write_bytes(blob)
        (stage / "reporting.json").write_bytes(receipt)
        stage.rename(output)
    return {key: document[key] for key in ("season", "capture_id", "captured_at")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = capture(args.output)
    except Exception as exc:
        # Transport and validation exceptions may contain headers or player data.
        parser.exit(1, f"Local capture failed ({type(exc).__name__}). Use a fresh directory.\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
