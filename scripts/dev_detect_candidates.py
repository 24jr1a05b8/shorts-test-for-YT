#!/usr/bin/env python3
"""
Dev CLI: run candidate detection on an already-transcribed VideoAsset
without starting the API server.

Same rationale as scripts/dev_transcribe.py (Phase 2): validate the core
pipeline stage end-to-end from the command line before any API endpoint
exists for it.

Usage:
    python scripts/dev_detect_candidates.py <video_id> [--full]

`<video_id>` must already have a COMPLETE transcript — run
scripts/dev_transcribe.py first.

Requires CLIPMINER_LLM_PROVIDER=anthropic and CLIPMINER_LLM_API_KEY to be
set (candidate detection makes a real LLM call).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.api.deps import get_llm_provider  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db import init_db, session_scope  # noqa: E402
from app.models.candidate import CandidateRunStatus  # noqa: E402
from app.pipeline.candidates.errors import CandidateDetectionError  # noqa: E402
from app.pipeline.candidates.llm_detector import LLMCandidateDetector  # noqa: E402
from app.pipeline.candidates.service import CandidateDetectionService  # noqa: E402
from app.pipeline.llm.errors import LLMError  # noqa: E402


def _format_timestamp(seconds: float) -> str:
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 3 candidate detection on a transcribed video.")
    parser.add_argument("video_id", help="id of a VideoAsset with a COMPLETE transcript.")
    parser.add_argument(
        "--full",
        action="store_true",
        help="Print the full transcript_excerpt/reason for every candidate instead of a truncated preview.",
    )
    args = parser.parse_args()

    configure_logging()
    settings.ensure_storage_dirs()
    init_db()

    try:
        llm_provider = get_llm_provider()
    except LLMError as exc:
        print(f"LLM provider not available: [{exc.code}] {exc.message}", file=sys.stderr)
        return 1

    detector = LLMCandidateDetector(
        provider=llm_provider,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
    )

    with session_scope() as session:
        service = CandidateDetectionService(session=session, detector=detector)

        try:
            run = service.detect_candidates(args.video_id)
        except CandidateDetectionError as exc:
            print(f"Candidate detection could not start: [{exc.code}] {exc.message}", file=sys.stderr)
            return 1

        if run.status == CandidateRunStatus.FAILED:
            print(f"Video: {args.video_id}")
            print(f"Status: FAILED [{run.error_code}] {run.error_message}")
            return 1

        print(f"Video: {args.video_id}")
        print(f"Provider/model: {run.llm_provider}/{run.llm_model}")
        print(f"Candidates: {run.candidate_count}")
        print()

        for c in run.candidates:
            start = _format_timestamp(c.start_time)
            end = _format_timestamp(c.end_time)
            print(f"[{c.sequence}] [{start} \u2192 {end}] {c.title}  (confidence={c.confidence})")
            excerpt = c.transcript_excerpt if args.full else c.transcript_excerpt[:160]
            reason = c.reason if args.full else c.reason[:160]
            suffix = "" if args.full or len(c.transcript_excerpt) <= 160 else "..."
            print(f"    excerpt: {excerpt}{suffix}")
            print(f"    reason:  {reason}")
            print()

        return 0


if __name__ == "__main__":
    raise SystemExit(main())
