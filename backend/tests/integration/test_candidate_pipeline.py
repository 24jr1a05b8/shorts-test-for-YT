from __future__ import annotations

import json
import types

import pytest

from app.models.candidate import CandidateDetectionRun, CandidateRunStatus
from app.models.transcript import Transcript, TranscriptStatus
from app.models.video_asset import AssetStatus
from app.pipeline.candidates.llm_detector import LLMCandidateDetector
from app.pipeline.candidates.service import CandidateDetectionService
from app.pipeline.ingestion.service import IngestionService
from app.pipeline.llm.provider import LLMProvider, LLMResponse
from app.pipeline.transcription import faster_whisper_backend as fwb
from app.pipeline.transcription.faster_whisper_backend import FasterWhisperBackend
from app.pipeline.transcription.service import TranscriptionService


class _FakeWhisperInfo:
    def __init__(self, language="en", duration=10.0):
        self.language = language
        self.duration = duration


class _FakeWhisperSegment:
    def __init__(self, start, end, text):
        self.start = start
        self.end = end
        self.text = text


class _FakeLLMProvider(LLMProvider):
    """A real (non-mocked-at-the-detector-level) LLMProvider implementation
    that returns a canned but structurally valid response — exercises the
    real LLMCandidateDetector JSON parsing/normalization path without a
    network call."""

    def __init__(self, candidates_json_text: str):
        self._text = candidates_json_text
        self.calls = 0

    def complete(self, system_prompt, user_prompt, *, temperature=0.0, max_tokens=2048):
        self.calls += 1
        assert "transcript" in user_prompt.lower() or "[" in user_prompt  # sanity: real transcript was embedded
        return LLMResponse(text=self._text, model="fake-model-v1", provider="fake")


@pytest.fixture(autouse=True)
def clear_whisper_model_cache():
    fwb._MODEL_CACHE.clear()
    yield
    fwb._MODEL_CACHE.clear()


def _make_real_completed_transcript(db_session, storage, valid_video_path, monkeypatch):
    """Builds a real, DB-persisted COMPLETE Transcript using the actual
    Phase 2 pipeline (real ffmpeg extraction), with only the whisper model
    itself mocked — same technique as
    tests/integration/test_transcription_pipeline.py."""
    ingestion = IngestionService(storage=storage, session=db_session)
    asset = ingestion.ingest_upload(temp_file_path=str(valid_video_path), original_filename="clip.mp4")
    assert asset.status == AssetStatus.READY

    fake_model = types.SimpleNamespace()
    fake_model.transcribe = lambda audio_path, language=None, beam_size=5: (
        [
            _FakeWhisperSegment(0.0, 1.5, "This is the opening hook of the video."),
            _FakeWhisperSegment(1.5, 3.0, "Now we get into the main content."),
        ],
        _FakeWhisperInfo(language="en", duration=3.0),
    )
    monkeypatch.setattr(fwb, "_load_model", lambda *a, **kw: fake_model)

    transcription_service = TranscriptionService(
        storage=storage, session=db_session, backend=FasterWhisperBackend()
    )
    transcript = transcription_service.transcribe_video(asset.id)
    assert transcript.status == TranscriptStatus.COMPLETE
    return asset, transcript


def test_full_candidate_pipeline_transcript_to_persisted_candidates(
    db_session, storage, valid_video_path, monkeypatch
):
    """
    Exercises the real chain: a genuine Phase 2 Transcript ->
    CandidateDetectionService -> the real LLMCandidateDetector (real JSON
    parsing + real normalize_candidates deriving excerpts from the real
    transcript segments) -> persisted CandidateDetectionRun +
    CandidateMoment rows. Only the network call inside LLMProvider is
    faked, exactly as only the whisper model was faked in Phase 2's
    equivalent integration test.
    """
    asset, transcript = _make_real_completed_transcript(db_session, storage, valid_video_path, monkeypatch)

    llm_output = json.dumps(
        [
            {
                "start_time": 0.0,
                "end_time": 3.0,
                "title": "The hook that grabs you",
                "transcript_excerpt": "LLM's own guess, should be overridden",
                "reason": "Strong, self-contained opening.",
                "confidence": 0.85,
            },
            {
                # Deliberately hallucinated/out-of-range candidate — must be
                # dropped by normalization, not persisted.
                "start_time": 50.0,
                "end_time": 60.0,
                "title": "Should never appear",
                "transcript_excerpt": "fabricated",
                "reason": "fabricated",
                "confidence": 0.99,
            },
        ]
    )
    provider = _FakeLLMProvider(candidates_json_text=llm_output)
    detector = LLMCandidateDetector(provider=provider)
    service = CandidateDetectionService(session=db_session, detector=detector)

    run = service.detect_candidates(asset.id)

    assert run.status == CandidateRunStatus.COMPLETE
    assert run.llm_provider == "fake"
    assert run.llm_model == "fake-model-v1"
    # The out-of-range candidate was dropped by normalize_candidates.
    assert run.candidate_count == 1
    assert len(run.candidates) == 1

    candidate = run.candidates[0]
    assert candidate.title == "The hook that grabs you"
    # Excerpt is derived from the REAL transcript segments, not the LLM's guess.
    assert "opening hook" in candidate.transcript_excerpt
    assert candidate.transcript_excerpt != "LLM's own guess, should be overridden"

    # Round-trips through the real DB.
    reloaded = db_session.get(CandidateDetectionRun, run.id)
    assert reloaded.transcript_id == transcript.id
    assert len(reloaded.candidates) == 1
    assert provider.calls == 1


def test_full_candidate_pipeline_malformed_llm_output_marks_run_failed(
    db_session, storage, valid_video_path, monkeypatch
):
    asset, _ = _make_real_completed_transcript(db_session, storage, valid_video_path, monkeypatch)

    provider = _FakeLLMProvider(candidates_json_text="Sorry, I can't format that as JSON.")
    detector = LLMCandidateDetector(provider=provider)
    service = CandidateDetectionService(session=db_session, detector=detector)

    run = service.detect_candidates(asset.id)

    assert run.status == CandidateRunStatus.FAILED
    assert run.error_code == "invalid_candidate_output"
    assert run.candidates == []


def test_full_candidate_pipeline_zero_candidates_is_valid_complete_run(
    db_session, storage, valid_video_path, monkeypatch
):
    asset, _ = _make_real_completed_transcript(db_session, storage, valid_video_path, monkeypatch)

    provider = _FakeLLMProvider(candidates_json_text="[]")
    detector = LLMCandidateDetector(provider=provider)
    service = CandidateDetectionService(session=db_session, detector=detector)

    run = service.detect_candidates(asset.id)

    assert run.status == CandidateRunStatus.COMPLETE
    assert run.candidate_count == 0
    assert run.candidates == []
