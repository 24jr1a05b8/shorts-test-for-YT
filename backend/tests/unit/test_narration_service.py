from __future__ import annotations

import pytest

from app.models.creation import (
    CreationStatus,
    NarrationAsset,
    NarrationAssetStatus,
    ScriptSection,
)
from app.pipeline.planning.errors import InvalidProjectStateError, ProjectNotFoundError
from app.pipeline.planning.planner import ContentPlanResult, ContentPlanner, PlanningInput
from app.pipeline.planning.service import CreationProjectService
from app.pipeline.narration.errors import (
    NarrationGenerationFailedError,
    NarrationProviderConfigurationError,
)
from app.pipeline.narration.provider import NarrationProvider, NarrationResult
from app.pipeline.script.writer import ScriptResult, ScriptInput, ScriptSectionResult, ScriptWriter
from app.storage.base import LocalStorageBackend

TOPIC = "Why do rainbows have seven colors?"


class _FakePlanner(ContentPlanner):
    def plan(self, planning_input: PlanningInput) -> ContentPlanResult:
        return ContentPlanResult("Rainbow Colors", "Why seven colors.", "Look up!", model="m", provider="p")


class _FakeWriter(ScriptWriter):
    def __init__(self, sections=None):
        self._sections = sections

    def write(self, script_input: ScriptInput) -> ScriptResult:
        sections = self._sections or [
            ScriptSectionResult("Hook", "Look up!"),
            ScriptSectionResult("Why", "Sunlight bends."),
        ]
        return ScriptResult(sections=sections, model="m", provider="p")


class _FakeNarrationProvider(NarrationProvider):
    def __init__(self, error=None, result=None):
        self._error = error
        self._result = result
        self.captured: list = []

    def generate(self, request):
        self.captured.append(request)
        if self._error is not None:
            raise self._error
        return self._result or NarrationResult(
            provider="fake",
            provider_asset_id=f"audio-{request.sequence}",
            duration_seconds=2.0,
        )


def _scripted_project(db_session, age_target: str | None = None, sections=None):
    """A project that has run A1+A2 (plan + script), so A5 is allowed."""
    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC, age_target=age_target)
    service.generate_plan(project.id, _FakePlanner())
    service.generate_script(project.id, _FakeWriter(sections))
    return project


def _narration_of(db_session, project_id):
    return (
        db_session.query(NarrationAsset)
        .filter(NarrationAsset.project_id == project_id)
        .order_by(NarrationAsset.sequence)
        .all()
    )


def test_generate_narration_success_sets_status_and_persists_one_per_section(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    result = service.generate_narration(project.id, _FakeNarrationProvider())

    assert result.status == CreationStatus.NARRATION
    assert result.error_code is None
    assert len(_narration_of(db_session, project.id)) == 2


def test_generate_narration_associates_each_asset_with_its_section(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    sections = (
        db_session.query(ScriptSection)
        .filter(ScriptSection.project_id == project.id)
        .order_by(ScriptSection.sequence)
        .all()
    )

    service.generate_narration(project.id, _FakeNarrationProvider())

    assert [n.script_section_id for n in _narration_of(db_session, project.id)] == [
        s.id for s in sections
    ]


def test_generate_narration_is_deterministic_in_order(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    provider = _FakeNarrationProvider()

    service.generate_narration(project.id, provider)

    assert [r.sequence for r in provider.captured] == [0, 1]
    assert [r.text for r in provider.captured] == ["Look up!", "Sunlight bends."]
    assert [n.sequence for n in _narration_of(db_session, project.id)] == [0, 1]


def test_generate_narration_persists_provider_and_audio_metadata(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    service.generate_narration(project.id, _FakeNarrationProvider())

    asset = _narration_of(db_session, project.id)[0]
    assert asset.status == NarrationAssetStatus.READY
    assert asset.provider == "fake"
    assert asset.provider_asset_id == "audio-0"
    assert asset.duration_seconds == 2.0
    assert asset.audio_format == "wav"
    assert asset.sample_rate == 48000
    assert asset.channels == 1
    assert asset.language == "en"
    # External-reference provider: storage stays null.
    assert asset.storage_key is None


def test_generate_narration_propagates_age_target_and_voice(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session, age_target="early_elementary")
    provider = _FakeNarrationProvider()

    service.generate_narration(project.id, provider)

    request = provider.captured[0]
    assert request.age_target == "early_elementary"
    assert request.voice_id == "kids_early_elementary_bright"
    assert request.speaking_style
    assert request.text == "Look up!"  # verbatim


def test_generate_narration_stores_inline_bytes_via_storage_backend(db_session, tmp_storage_dir):
    storage = LocalStorageBackend(root=tmp_storage_dir)
    service = CreationProjectService(db_session, storage=storage)
    project = _scripted_project(db_session)
    provider = _FakeNarrationProvider(
        result=NarrationResult(provider="fake", audio_bytes=b"RIFFfakewav")
    )

    service.generate_narration(project.id, provider)

    asset = _narration_of(db_session, project.id)[0]
    assert asset.storage_key is not None
    # Bytes went through the existing StorageBackend, not the database.
    # (Asserted platform-neutrally: LocalStorageBackend joins with the OS
    # separator, so check the resolved path rather than a "/"-prefixed key.)
    absolute = storage.resolve(asset.storage_key)
    assert absolute.exists()
    assert absolute.read_bytes() == b"RIFFfakewav"
    assert absolute.parent.name == "narration"
    assert absolute.name.endswith(".wav")


def test_generate_narration_inline_bytes_without_storage_marks_failed(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    provider = _FakeNarrationProvider(
        result=NarrationResult(provider="fake", audio_bytes=b"RIFF")
    )

    result = service.generate_narration(project.id, provider)

    assert result.status == CreationStatus.FAILED
    assert result.error_code == "narration_storage_unavailable"
    assert _narration_of(db_session, project.id) == []


def test_generate_narration_requires_script(db_session):
    from app.pipeline.scenes.errors import ProjectNotScriptedError

    service = CreationProjectService(db_session)
    project = service.create_project(topic=TOPIC)

    with pytest.raises(ProjectNotScriptedError) as exc_info:
        service.generate_narration(project.id, _FakeNarrationProvider())

    assert exc_info.value.code == "project_not_scripted"


def test_generate_narration_missing_project_raises(db_session):
    service = CreationProjectService(db_session)

    with pytest.raises(ProjectNotFoundError):
        service.generate_narration("does-not-exist", _FakeNarrationProvider())


def test_generate_narration_invalid_state_raises(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    project.status = CreationStatus.READY
    db_session.commit()

    with pytest.raises(InvalidProjectStateError):
        service.generate_narration(project.id, _FakeNarrationProvider())


def test_generate_narration_runs_from_scripting_without_visual_assets(db_session):
    """A5 is parallel to A4: it must not require scenes or visual assets."""
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    assert project.status == CreationStatus.SCRIPTING

    result = service.generate_narration(project.id, _FakeNarrationProvider())

    assert result.status == CreationStatus.NARRATION
    assert result.visual_assets == []  # A4 never ran, and A5 doesn't care


def test_generate_narration_runs_from_assets_state(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    project.status = CreationStatus.ASSETS
    db_session.commit()

    result = service.generate_narration(project.id, _FakeNarrationProvider())

    assert result.status == CreationStatus.NARRATION


def test_generate_narration_without_provider_raises_configuration_error(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    with pytest.raises(NarrationProviderConfigurationError) as exc_info:
        service.generate_narration(project.id, None)

    assert exc_info.value.code == "narration_provider_not_configured"
    # Configuration problem, not a project failure.
    assert service.get_project(project.id).status == CreationStatus.SCRIPTING


def test_generate_narration_provider_failure_marks_failed_and_persists_nothing(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    result = service.generate_narration(
        project.id, _FakeNarrationProvider(error=NarrationGenerationFailedError("tts down"))
    )

    assert result.status == CreationStatus.FAILED
    assert result.error_code == "narration_generation_failed"
    assert _narration_of(db_session, project.id) == []


def test_generate_narration_partial_failure_persists_no_assets(db_session):
    """Atomic: failing on section 2 of 2 must not leave section 1 behind."""

    class _FailsOnSecond(NarrationProvider):
        def generate(self, request):
            if request.sequence == 1:
                raise NarrationGenerationFailedError("second failed")
            return NarrationResult(provider="fake", provider_asset_id="audio-0")

    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)

    result = service.generate_narration(project.id, _FailsOnSecond())

    assert result.status == CreationStatus.FAILED
    assert _narration_of(db_session, project.id) == []


def test_generate_narration_invalid_result_marks_failed(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    provider = _FakeNarrationProvider(result="not a NarrationResult")  # type: ignore[arg-type]

    result = service.generate_narration(project.id, provider)

    assert result.status == CreationStatus.FAILED
    assert result.error_code == "invalid_narration_result"


def test_generate_narration_single_section_project(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(
        db_session, sections=[ScriptSectionResult("Only", "Just one beat.")]
    )

    result = service.generate_narration(project.id, _FakeNarrationProvider())

    assert result.status == CreationStatus.NARRATION
    assert len(_narration_of(db_session, project.id)) == 1


def test_generate_narration_regenerating_replaces_existing_assets(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    service.generate_narration(project.id, _FakeNarrationProvider())
    assert len(_narration_of(db_session, project.id)) == 2

    result = service.generate_narration(project.id, _FakeNarrationProvider())

    assert result.status == CreationStatus.NARRATION
    assert len(_narration_of(db_session, project.id)) == 2


def test_narration_retrieval_is_ordered(db_session):
    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    service.generate_narration(project.id, _FakeNarrationProvider())

    fetched = service.get_project(project.id)

    assert [n.sequence for n in fetched.narration_assets] == [0, 1]
    assert [n.provider_asset_id for n in fetched.narration_assets] == ["audio-0", "audio-1"]


def test_a4_does_not_depend_on_narration_state(db_session):
    """A4 must remain independent: narration state does not satisfy its guard."""
    from app.pipeline.scenes.parser import ParsedScene, SceneParser, SceneResult
    from app.pipeline.visuals.provider import VisualAssetResult

    class _FakeSceneParser(SceneParser):
        def parse(self, scene_input):
            return SceneResult(scenes=[ParsedScene("Look up!", "Sky.", 0)], model="m", provider="p")

    class _FakeVisualProvider:
        def generate(self, request):  # never reached
            return VisualAssetResult(provider="fake")

    service = CreationProjectService(db_session)
    project = _scripted_project(db_session)
    # Give the project scenes, so A4 gets past its scene prerequisite and
    # fails (as it must) purely on status.
    service.generate_scenes(project.id, _FakeSceneParser())
    project = service.get_project(project.id)
    assert project.scenes
    project.status = CreationStatus.NARRATION
    db_session.commit()

    with pytest.raises(InvalidProjectStateError):
        service.generate_visual_assets(project.id, _FakeVisualProvider())  # type: ignore[arg-type]