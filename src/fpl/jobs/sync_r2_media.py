"""CLI job to mirror club badges and player photos to the public R2 bucket."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fpl.publish.r2_media import sync_r2_media


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Mirror missing club badges and player photos to Cloudflare R2."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        required=True,
        help="Published dashboard data directory containing players.json and fixture_matrix.json.",
    )
    parser.add_argument(
        "--r2-config",
        type=Path,
        required=True,
        help="External non-secret R2 publication config JSON.",
    )
    parser.add_argument(
        "--sdp-dir",
        type=Path,
        default=None,
        help="Optional companion sdp/ directory.",
    )
    args = parser.parse_args()
    report = sync_r2_media(args.data_dir, args.r2_config, sdp_dir=args.sdp_dir)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
