#!/usr/bin/env python3
"""
Dev CLI: create an Autonomous Creation project from a topic (A1).

This is the command-line entry point for the A1 foundation. It creates and
persists a `CreationProject` (status `draft`) representing the future
generated Short.

It deliberately does NOT run any later stage — content planning, script,
scenes, visuals, TTS, composition, validation, or render. Those are later
milestones (A2-A6) and are not invoked here.

Usage:
    cd backend
    python ../scripts/dev_autocreate.py "Why do rainbows have seven colors?" --age preschool

`--age` is optional; it defaults to the configured CLIPMINER_AGE_TARGET
(or "preschool").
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
from app.db import init_db, session_scope  # noqa: E402
from app.pipeline.planning.errors import CreationError  # noqa: E402
from app.pipeline.planning.service import CreationProjectService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create an Autonomous Creation project from a topic (A1)."
    )
    parser.add_argument("topic", help="The topic/idea for the Short.")
    parser.add_argument(
        "--age",
        dest="age_target",
        default=None,
        help=(
            "Target audience bucket (e.g. preschool, early_elementary, "
            "late_elementary). Defaults to CLIPMINER_AGE_TARGET."
        ),
    )
    args = parser.parse_args()

    configure_logging()
    settings.ensure_storage_dirs()
    init_db()

    with session_scope() as session:
        service = CreationProjectService(session=session)
        try:
            project = service.create_project(topic=args.topic, age_target=args.age_target)
        except CreationError as exc:
            print(f"Could not create project: [{exc.code}] {exc.message}", file=sys.stderr)
            return 1

        print(
            json.dumps(
                {
                    "id": project.id,
                    "topic": project.topic,
                    "age_target": project.age_target,
                    "mode": project.mode.value,
                    "status": project.status.value,
                },
                indent=2,
            )
        )
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
