from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_llm_provider,
    get_narration_provider,
    get_storage,
    get_visual_asset_provider,
)
from app.core.config import settings
from app.core.logging import get_logger
from app.db import get_session
from app.pipeline.planning.errors import (
    CreationError,
    InvalidProjectStateError,
    ProjectNotFoundError,
)
from app.pipeline.planning.planner import LLMContentPlanner
from app.pipeline.planning.service import CreationProjectService
from app.pipeline.composition.errors import (
    CompositionError,
    MissingNarrationAssetError,
    MissingVisualAssetError,
)
from app.pipeline.composition.service import CompositionService
from app.pipeline.scenes.errors import ProjectNotScriptedError
from app.pipeline.scenes.parser import LLMSceneParser
from app.pipeline.script.errors import ProjectNotPlannedError
from app.pipeline.script.writer import LLMScriptWriter
from app.schemas.creation import (
    CompositionResponse,
    CreationProjectCreateRequest,
    CreationProjectDetailResponse,
    CreationProjectResponse,
    NarrationAssetResponse,
    VisualAssetResponse,
)
from app.pipeline.narration.errors import (
    InvalidNarrationResultError,
    NarrationError,
    NarrationGenerationFailedError,
    NarrationProviderConfigurationError,
    NarrationStorageUnavailableError,
)
from app.pipeline.visuals.errors import (
    InvalidVisualAssetResultError,
    ProjectNotScenesError,
    VisualAssetError,
    VisualGenerationFailedError,
    VisualProviderConfigurationError,
)
from app.storage.base import StorageBackend

router = APIRouter(prefix="/api/creation", tags=["creation"])
logger = get_logger(__name__)


@router.post(
    "/projects",
    response_model=CreationProjectResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_project(
    payload: CreationProjectCreateRequest,
    session: Session = Depends(get_session),
):
    """
    Create a new Autonomous Creation project from a topic.

    A1 scope: this persists a `CreationProject` (status `draft`) that later
    generation stages (A2-A6) build on. It does NOT generate a script,
    scenes, visuals, narration, or a video.

    Domain validation failures (blank topic, unknown age bucket) return 422
    with a `{error_code, message}` body, matching the other Phase 1-3
    endpoints' error shape.
    """
    service = CreationProjectService(session=session)
    try:
        project = service.create_project(topic=payload.topic, age_target=payload.age_target)
    except CreationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return CreationProjectResponse.model_validate(project)


@router.get("/projects", response_model=list[CreationProjectResponse])
def list_projects(session: Session = Depends(get_session)):
    service = CreationProjectService(session=session)
    return [CreationProjectResponse.model_validate(p) for p in service.list_projects()]


@router.get("/projects/{project_id}", response_model=CreationProjectDetailResponse)
def get_project(project_id: str, session: Session = Depends(get_session)):
    service = CreationProjectService(session=session)
    try:
        project = service.get_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return CreationProjectDetailResponse.model_validate(project)


@router.post("/projects/{project_id}/plan", response_model=CreationProjectDetailResponse)
def generate_project_plan(
    project_id: str,
    session: Session = Depends(get_session),
    llm_provider=Depends(get_llm_provider),
):
    """
    Run content planning for a project (A2) and persist its content plan.

    Uses the configured `LLMProvider` (injected via `Depends(get_llm_provider)`,
    same as the candidate API). The plan is validated deterministically before
    it's stored. On success the project status becomes `planning`; if the LLM
    call fails or returns unusable output, the project is marked `failed`
    (returned with 200 — the request succeeded, the generation did not).

    If `CLIPMINER_LLM_PROVIDER` isn't configured, the dependency raises
    `LLMConfigurationError`, which the app-level handler in main.py turns into
    a clean 503.
    """
    planner = LLMContentPlanner(
        provider=llm_provider,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
    )
    service = CreationProjectService(session=session)
    try:
        project = service.generate_plan(project_id, planner)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except InvalidProjectStateError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except CreationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return CreationProjectDetailResponse.model_validate(project)


@router.post("/projects/{project_id}/script", response_model=CreationProjectDetailResponse)
def generate_project_script(
    project_id: str,
    session: Session = Depends(get_session),
    llm_provider=Depends(get_llm_provider),
):
    """
    Run script generation for a project (A2) and persist its `ScriptSection`s.

    Requires a content plan to exist (run `/plan` first). On success the project
    status becomes `scripting` — a script exists but nothing downstream has run,
    so the project is NOT marked ready. Failures mark the project `failed`
    (returned with 200). Missing project → 404; missing plan or a disallowed
    status → 409.
    """
    writer = LLMScriptWriter(
        provider=llm_provider,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
    )
    service = CreationProjectService(session=session)
    try:
        project = service.generate_script(project_id, writer)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except (ProjectNotPlannedError, InvalidProjectStateError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except CreationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return CreationProjectDetailResponse.model_validate(project)


@router.post("/projects/{project_id}/scenes", response_model=CreationProjectDetailResponse)
def generate_project_scenes(
    project_id: str,
    session: Session = Depends(get_session),
    llm_provider=Depends(get_llm_provider),
):
    """
    Run scene breakdown for a project (A3) and persist its `Scene` rows.

    Requires a script to exist (run `/script` first). Produces a storyboard
    only — no images, video, or audio are generated, and no VisualAsset /
    NarrationAsset / Composition records are created. On success the project
    status becomes `scenes` (never `ready`, and never an A4/A5/A6 state).
    Failures mark the project `failed` (returned with 200). Missing project →
    404; missing script or a disallowed status → 409.
    """
    parser = LLMSceneParser(
        provider=llm_provider,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
    )
    service = CreationProjectService(session=session)
    try:
        project = service.generate_scenes(project_id, parser)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except (ProjectNotScriptedError, InvalidProjectStateError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except CreationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return CreationProjectDetailResponse.model_validate(project)


@router.post("/projects/{project_id}/assets", response_model=CreationProjectDetailResponse)
def generate_project_assets(
    project_id: str,
    session: Session = Depends(get_session),
    visual_provider=Depends(get_visual_asset_provider),
):
    """
    Generate a visual asset for every scene of a project (A4).

    Requires scenes to exist (run `/scenes` first) and a configured visual
    provider. Produces one provider-neutral visual asset per scene and marks
    the project `assets` — never `ready`, and never an A5/A6 state. Provider
    failures mark the project `failed` and return 200 (the request succeeded,
    the generation did not); nothing is persisted in that case.

    No concrete visual provider is implemented yet, so
    `get_visual_asset_provider` raises during dependency resolution and the
    app-level handler in main.py turns it into a clean 503.
    """
    service = CreationProjectService(session=session)
    try:
        project = service.generate_visual_assets(project_id, visual_provider)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except (ProjectNotScenesError, InvalidProjectStateError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except VisualProviderConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except (
        VisualGenerationFailedError,
        InvalidVisualAssetResultError,
        VisualAssetError,
    ) as exc:
        # Safety net — generate_visual_assets catches these internally and
        # persists a FAILED project, so nothing should reach here.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return CreationProjectDetailResponse.model_validate(project)


@router.get("/projects/{project_id}/assets", response_model=list[VisualAssetResponse])
def list_project_assets(project_id: str, session: Session = Depends(get_session)):
    """List a project's visual assets in deterministic sequence order."""
    service = CreationProjectService(session=session)
    try:
        project = service.get_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return [VisualAssetResponse.model_validate(a) for a in project.visual_assets]


@router.post("/projects/{project_id}/narration", response_model=CreationProjectDetailResponse)
def generate_project_narration(
    project_id: str,
    session: Session = Depends(get_session),
    storage: StorageBackend = Depends(get_storage),
    narration_provider=Depends(get_narration_provider),
):
    """
    Generate narration audio for every script section of a project (A5).

    Parallel to A4: requires a script (run `/script` first) but NOT visual
    assets. Produces one narration asset per script section and marks the
    project `narration` — never `ready`, never an A6 state. Generation failures
    mark the project `failed` and return 200 with nothing persisted.

    A5 uses no FFmpeg, produces no subtitles, and adds no music/SFX.
    """
    service = CreationProjectService(session=session, storage=storage)
    try:
        project = service.generate_narration(project_id, narration_provider)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except (ProjectNotScriptedError, InvalidProjectStateError) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except NarrationProviderConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except (
        NarrationGenerationFailedError,
        InvalidNarrationResultError,
        NarrationStorageUnavailableError,
        NarrationError,
    ) as exc:
        # Safety net — generate_narration catches these internally and persists
        # a FAILED project, so nothing should reach here.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return CreationProjectDetailResponse.model_validate(project)


@router.get("/projects/{project_id}/narration", response_model=list[NarrationAssetResponse])
def list_project_narration(project_id: str, session: Session = Depends(get_session)):
    """List a project's narration assets in deterministic sequence order."""
    service = CreationProjectService(session=session)
    try:
        project = service.get_project(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return [NarrationAssetResponse.model_validate(a) for a in project.narration_assets]


@router.post("/projects/{project_id}/compose", response_model=CreationProjectDetailResponse)
def compose_project(project_id: str, session: Session = Depends(get_session)):
    """
    Build the composition specification for a project (A6).

    Requires scenes plus READY visual and narration assets (A4/A5, in either
    order). **Produces data only** — no FFmpeg, no video file, no captions,
    music, safety check, or publishing. On success the project becomes
    `composing` and the composition is returned as a `draft`.

    Prerequisite failures return 409 and leave the project untouched;
    an internal build failure returns 200 with `status:"failed"`.
    """
    service = CompositionService(session=session)
    try:
        project = service.compose(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except (
        ProjectNotScenesError,
        InvalidProjectStateError,
        MissingVisualAssetError,
        MissingNarrationAssetError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    except CompositionError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    return CreationProjectDetailResponse.model_validate(project)


@router.get("/projects/{project_id}/composition", response_model=CompositionResponse)
def get_project_composition(project_id: str, session: Session = Depends(get_session)):
    """Fetch a project's persisted composition, segments in sequence order."""
    service = CompositionService(session=session)
    try:
        composition = service.get_composition(project_id)
    except ProjectNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error_code": exc.code, "message": exc.message},
        ) from exc
    if composition is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error_code": "composition_not_found",
                "message": f"Project '{project_id}' has no composition yet. Run 'compose' first.",
            },
        )
    return CompositionResponse.model_validate(composition)
