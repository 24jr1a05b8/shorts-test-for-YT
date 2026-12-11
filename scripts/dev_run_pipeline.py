#!/usr/bin/env python3
"""
Dev CLI: run the ingestion pipeline against a local video file without
starting the API server or a browser.

This exists so the core pipeline can be validated end-to-end from the
command line (Phase 0 principle: don't build UI before the core pipeline
works). As later phases land, this script will grow to also print the
transcript, candidate moments, and scores for the same run.

Usage:
    cd backend
    python ../scripts/dev_run_pipeline.py /path/to/video.mp4
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow running from the scripts/ directory without installing the package.
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db import session_scope, init_db  # noqa: E402
from app.pipeline.ingestion.service import IngestionService  # noqa: E402
from app.storage.base import LocalStorageBackend  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 1 ingestion on a local video file.")
    parser.add_argument("video_path", help="Path to a local video file (mp4/mov/mkv/webm).")
    args = parser.parse_args()

    configure_logging()
    settings.ensure_storage_dirs()
    init_db()

    storage = LocalStorageBackend(root=settings.storage_root)

    with session_scope() as session:
        service = IngestionService(storage=storage, session=session)
        asset = service.ingest_upload(
            temp_file_path=args.video_path,
            original_filename=Path(args.video_path).name,
        )

        result = {
            "id": asset.id,
            "status": asset.status.value,
            "duration_seconds": asset.duration_seconds,
            "width": asset.width,
            "height": asset.height,
            "fps": asset.fps,
            "video_codec": asset.video_codec,
            "has_audio": asset.has_audio,
            "file_size_bytes": asset.file_size_bytes,
            "local_path": asset.local_path,
            "error_code": asset.error_code,
            "error_message": asset.error_message,
        }
        print(json.dumps(result, indent=2))

        return 0 if asset.status.value == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
