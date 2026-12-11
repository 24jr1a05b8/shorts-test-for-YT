#!/usr/bin/env python3
"""
Dev CLI: transcribe an already-ingested VideoAsset without starting the API
server.

Same rationale as scripts/dev_run_pipeline.py (Phase 1): validate the core
pipeline stage end-to-end from the command line before any API endpoint or
UI exists for it.

Usage:
    cd backend
    python ../scripts/dev_transcribe.py <video_id> [--language en] [--full]

`<video_id>` is the id printed by dev_run_pipeline.py (or returned by
POST /api/videos/upload|youtube) for a video that has already been ingested
(Phase 1) and is in READY status.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Allow running from the scripts/ directory without installing the package.
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db import init_db, session_scope  # noqa: E402
from app.models.transcript import TranscriptStatus  # noqa: E402
from app.pipeline.transcription.errors import TranscriptionError  # noqa: E402
from app.pipeline.transcription.faster_whisper_backend import FasterWhisperBackend  # noqa: E402
from app.pipeline.transcription.service import TranscriptionService  # noqa: E402
from app.storage.base import LocalStorageBackend  # noqa: E402


def _format_timestamp(seconds: float) -> str:
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 2 transcription on an ingested VideoAsset.")
    parser.add_argument("video_id", help="id of a VideoAsset already ingested via Phase 1.")
    parser.add_argument(
        "--language",
        default=None,
        help="Force a language (ISO 639-1, e.g. 'en'). Default: auto-detect / CLIPMINER_WHISPER_LANGUAGE.",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Print every segment instead of a truncated preview.",
    )
    parser.add_argument(
        "--preview-count",
        type=int,
        default=10,
        help="How many segments to preview when --full is not passed (default: 10).",
    )
    args = parser.parse_args()

    configure_logging()
    settings.ensure_storage_dirs()
    init_db()

    storage = LocalStorageBackend(root=settings.storage_root)
    backend = FasterWhisperBackend()  # uses settings.whisper_* by default

    with session_scope() as session:
        service = TranscriptionService(storage=storage, session=session, backend=backend)

        wall_start = time.perf_counter()
        try:
            transcript = service.transcribe_video(args.video_id, language=args.language)
        except TranscriptionError as exc:
            print(f"Transcription could not start: [{exc.code}] {exc.message}", file=sys.stderr)
            return 1
        wall_elapsed = time.perf_counter() - wall_start

        video_asset_id = transcript.video_asset_id

        if transcript.status == TranscriptStatus.FAILED:
            print(f"Video: {args.video_id}")
            print(f"Status: FAILED [{transcript.error_code}] {transcript.error_message}")
            return 1

        if transcript.status == TranscriptStatus.NO_AUDIO:
            print(f"Video: {args.video_id}")
            print("Status: NO_AUDIO — this video has no audio track. Nothing to transcribe.")
            return 0

        segments = transcript.segments
        print(f"Video: {video_asset_id}")
        print(f"Duration: {_format_timestamp(transcript.duration_seconds or 0.0)}")
        print(f"Language: {transcript.language}")
        print(f"Segments: {len(segments)}")
        print(
            f"Model: {transcript.model_size}  Device: {transcript.device}  "
            f"Compute: {transcript.compute_type}"
        )
        if transcript.transcription_seconds is not None:
            rtf = transcript.realtime_factor
            rtf_str = f"{rtf:.2f}x" if rtf is not None else "n/a"
            print(
                f"Transcription time: {_format_timestamp(transcript.transcription_seconds)}  "
                f"Realtime factor: {rtf_str}"
            )
        print(f"Wall time (incl. audio extraction/model load): {wall_elapsed:.1f}s")
        print()

        shown = segments if args.full else segments[: args.preview_count]
        for seg in shown:
            start = _format_timestamp(seg.start_time)
            end = _format_timestamp(seg.end_time)
            print(f"[{start} \u2192 {end}] {seg.text}")

        if not args.full and len(segments) > len(shown):
            print(f"... ({len(segments) - len(shown)} more segments; pass --full to see all)")

        return 0


if __name__ == "__main__":
    raise SystemExit(main())
