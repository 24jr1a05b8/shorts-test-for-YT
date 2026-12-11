#!/usr/bin/env python3
"""
Dev CLI: run a creation stage against an existing CreationProject.

Supported stages: `plan` (A2 content planning), `script` (A2 script
generation), `scenes` (A3 scene breakdown / storyboard), `assets` (A4 visual
assets), `narration` (A5 TTS/narration), and `compose` (A6 composition
specification — data only, no rendering). It deliberately refuses any
later stage — validation, render, and publish are not implemented yet.

Usage:
    cd backend
    python ../scripts/dev_creation_step.py <project_id> plan
    python ../scripts/dev_creation_step.py <project_id> script
    python ../scripts/dev_creation_step.py <project_id> scenes
    python ../scripts/dev_creation_step.py <project_id> assets
    python ../scripts/dev_creation_step.py <project_id> narration
    python ../scripts/dev_creation_step.py <project_id> compose

The stage and the project id may be given in either order, so these also
work:
    python ../scripts/dev_creation_step.py narration <project_id>

The LLM stages (plan/script/scenes) require CLIPMINER_LLM_PROVIDER +
CLIPMINER_LLM_API_KEY. `assets` and `narration` additionally require their
own providers (CLIPMINER_VISUAL_PROVIDER / CLIPMINER_NARRATION_PROVIDER);
none are wired yet, so they report a configuration error rather than failing
obscurely. `compose` needs no provider — only scenes plus READY visual and
narration rows already in the DB.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Allow running from the scripts/ directory without installing the package.
BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.api.deps import (
    get_llm_provider,
    get_narration_provider,
    get_visual_asset_provider,
)  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.db import init_db, session_scope  # noqa: E402
from app.models.creation import CreationStatus  # noqa: E402
from app.pipeline.llm.errors import LLMError  # noqa: E402
from app.pipeline.planning.errors import CreationError  # noqa: E402
from app.pipeline.planning.planner import LLMContentPlanner  # noqa: E402
from app.pipeline.planning.service import CreationProjectService  # noqa: E402
from app.pipeline.composition.service import CompositionService  # noqa: E402
from app.pipeline.scenes.parser import LLMSceneParser  # noqa: E402
from app.pipeline.script.writer import LLMScriptWriter  # noqa: E402

STAGES = ("plan", "script", "scenes", "assets", "narration", "compose")


def _normalize_argv(argv: list[str]) -> list[str]:
    """
    Accept the two positionals in either order.

    The documented form is `<project_id> <stage>`, but `scenes <project_id>`
    is also accepted, so swap when the first positional is a stage name and
    the second is not.

    Returns the ARGS only (no program name): `parse_args()` defaults to
    `sys.argv[1:]`, so a list passed to it must not include argv[0].
    """
    args = argv[1:]
    positionals = [a for a in args if not a.startswith("-")]
    if (
        len(positionals) == 2
        and positionals[0] in STAGES
        and positionals[1] not in STAGES
    ):
        swapped = [positionals[1], positionals[0]]
        rest = [a for a in args if a.startswith("-")]
        return [*swapped, *rest]
    return args


def _print_project(project) -> None:
    payload = {
        "id": project.id,
        "topic": project.topic,
        "age_target": project.age_target,
        "status": project.status.value,
        "error_code": project.error_code,
        "error_message": project.error_message,
    }
    if project.plan is not None:
        payload["plan"] = {
            "title": project.plan.title,
            "learning_objective": project.plan.learning_objective,
            "hook": project.plan.hook,
        }
    if project.sections:
        payload["sections"] = [
            {
                "sequence": s.sequence,
                "heading": s.heading,
                "narration": s.narration,
                "estimated_seconds": s.estimated_seconds,
            }
            for s in project.sections
        ]
    if project.scenes:
        payload["scenes"] = [
            {
                "sequence": s.sequence,
                "script_section_id": s.script_section_id,
                "narration_text": s.narration_text,
                "visual_brief": s.visual_brief,
                "start_time": s.start_time,
                "end_time": s.end_time,
                "status": s.status.value,
            }
            for s in project.scenes
        ]
    if project.visual_assets:
        payload["visual_assets"] = [
            {
                "sequence": a.sequence,
                "scene_id": a.scene_id,
                "asset_type": a.asset_type.value,
                "status": a.status.value,
                "aspect_ratio": a.aspect_ratio,
                "provider": a.provider,
                "provider_asset_id": a.provider_asset_id,
                "storage_key": a.storage_key,
                "width": a.width,
                "height": a.height,
            }
            for a in project.visual_assets
        ]
    if project.narration_assets:
        payload["narration_assets"] = [
            {
                "sequence": n.sequence,
                "script_section_id": n.script_section_id,
                "status": n.status.value,
                "provider": n.provider,
                "provider_asset_id": n.provider_asset_id,
                "storage_key": n.storage_key,
                "voice_id": n.voice_id,
                "duration_seconds": n.duration_seconds,
                "audio_format": n.audio_format,
                "sample_rate": n.sample_rate,
                "channels": n.channels,
                "language": n.language,
            }
            for n in project.narration_assets
        ]
    if project.composition is not None:
        payload["composition"] = {
            "status": project.composition.status.value,
            "aspect_ratio": project.composition.aspect_ratio,
            "width": project.composition.width,
            "height": project.composition.height,
            "fps": project.composition.fps,
            "duration_seconds": project.composition.duration_seconds,
            "spec_version": project.composition.spec_version,
            "segments": [
                {
                    "sequence": s.sequence,
                    "scene_id": s.scene_id,
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "duration_seconds": s.duration_seconds,
                    "timing_source": s.timing_source,
                    "visual_asset_id": s.visual_asset_id,
                    "narration_asset_id": s.narration_asset_id,
                    "transition": s.transition,
                }
                for s in project.composition.segments
            ],
        }
    print(json.dumps(payload, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run a creation stage (plan / script / scenes / assets / narration / compose)."
    )
    parser.add_argument("project_id", help="id of an existing CreationProject.")
    parser.add_argument(
        "stage",
        choices=STAGES,
        help="stage to run: plan (A2), script (A2), scenes (A3), assets (A4), narration (A5), compose (A6).",
    )
    args = parser.parse_args(_normalize_argv(sys.argv))

    configure_logging()
    settings.ensure_storage_dirs()
    init_db()

    try:
        provider = get_llm_provider()
    except LLMError as exc:
        print(f"LLM provider not available: [{exc.code}] {exc.message}", file=sys.stderr)
        return 1

    with session_scope() as session:
        service = CreationProjectService(session=session)
        try:
            if args.stage == "plan":
                planner = LLMContentPlanner(
                    provider=provider,
                    temperature=settings.llm_temperature,
                    max_tokens=settings.llm_max_tokens,
                )
                project = service.generate_plan(args.project_id, planner)
            elif args.stage == "script":
                writer = LLMScriptWriter(
                    provider=provider,
                    temperature=settings.llm_temperature,
                    max_tokens=settings.llm_max_tokens,
                )
                project = service.generate_script(args.project_id, writer)
            elif args.stage == "scenes":
                scene_parser = LLMSceneParser(
                    provider=provider,
                    temperature=settings.llm_temperature,
                    max_tokens=settings.llm_max_tokens,
                )
                project = service.generate_scenes(args.project_id, scene_parser)
            elif args.stage == "assets":
                # Resolved lazily: only the assets stage needs a visual
                # provider, and VisualProviderConfigurationError is a
                # CreationError, so it reports cleanly below.
                visual_provider = get_visual_asset_provider()
                project = service.generate_visual_assets(args.project_id, visual_provider)
            elif args.stage == "narration":
                # A5 TTS (one asset per script section).
                narration_provider = get_narration_provider()
                project = service.generate_narration(args.project_id, narration_provider)
            else:  # "compose" — A6 composition specification (data only).
                # No provider needed: A6 only reads already-persisted scenes /
                # visual / narration rows and computes timing + placement.
                project = CompositionService(session=session).compose(args.project_id)
        except CreationError as exc:
            print(
                f"Stage '{args.stage}' could not run: [{exc.code}] {exc.message}",
                file=sys.stderr,
            )
            return 1

        _print_project(project)
        return 0 if project.status != CreationStatus.FAILED else 1


if __name__ == "__main__":
    raise SystemExit(main())
