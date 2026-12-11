from __future__ import annotations

import types

import pytest

from app.models.transcript import Transcript, TranscriptStatus
from app.models.video_asset import AssetStatus
from app.pipeline.ingestion.service import IngestionService
from app.pipeline.transcription import faster_whisper_backend as fwb
from app.pipeline.transcription.faster_whisper_backend import FasterWhisperBackend
from app.pipeline.transcription.service import TranscriptionService


class _FakeInfo:
    def __init__(self, language="en", duration=3.0):
        self.language = language
        self.duration = duration


class _FakeSegment:
    def __init__(self, start, end, text):
        self.start = start
        self.end = end
        self.text = text


@pytest.fixture(autouse=True)
def clear_model_cache():
    fwb._MODEL_CACHE.clear()
    yield
    fwb._MODEL_CACHE.clear()


def test_full_transcription_pipeline_with_real_audio_extraction(
    db_session, storage, valid_video_path, monkeypatch
):
    """
    Exercises the real chain end to end:

        VideoAsset -> extract_audio (real ffmpeg) -> FasterWhisperBackend
        -> normalize_segments -> Transcript + TranscriptSegments (real DB)

    Only the whisper *model* itself is faked, since pulling a real model in
    CI would need a network download and GPU-independent CPU time we don't
    want in the unit/integration test suite. Everything around it — ffmpeg,
    the backend's own transcribe() orchestration, normalization, and
    persistence — is real.
    """
    ingestion = IngestionService(storage=storage, session=db_session)
    asset = ingestion.ingest_upload(temp_file_path=str(valid_video_path), original_filename="clip.mp4")
    assert asset.status == AssetStatus.READY

    fake_model = types.SimpleNamespace()
    fake_model.transcribe = lambda audio_path, language=None, beam_size=5: (
        [
            _FakeSegment(0.0, 1.2, "This is the first segment."),
            _FakeSegment(1.2, 2.9, "And this is the second one."),
        ],
        _FakeInfo(language="en", duration=3.0),
    )
    monkeypatch.setattr(fwb, "_load_model", lambda *a, **kw: fake_model)

    backend = FasterWhisperBackend()
    service = TranscriptionService(storage=storage, session=db_session, backend=backend)

    transcript = service.transcribe_video(asset.id)

    assert transcript.status == TranscriptStatus.COMPLETE
    assert transcript.language == "en"
    assert transcript.model_size == "small"  # Phase 2 locked default
    assert transcript.device == "cpu"
    assert len(transcript.segments) == 2
    assert transcript.segments[0].text == "This is the first segment."
    assert transcript.segments[1].sequence == 1

    # The extracted audio file really exists on disk via the StorageBackend.
    audio_path = storage.resolve(f"audio/{asset.id}.wav")
    assert audio_path.exists()
    assert audio_path.stat().st_size > 44

    # Round-trips through the real DB.
    reloaded = db_session.get(Transcript, transcript.id)
    assert reloaded.video_asset_id == asset.id
    assert len(reloaded.segments) == 2


def test_full_pipeline_no_audio_video_skips_whisper_entirely(
    db_session, storage, no_audio_video_path, monkeypatch
):
    ingestion = IngestionService(storage=storage, session=db_session)
    asset = ingestion.ingest_upload(temp_file_path=str(no_audio_video_path), original_filename="silent.mp4")
    assert asset.status == AssetStatus.READY
    assert asset.has_audio is False

    load_model_calls = []
    monkeypatch.setattr(fwb, "_load_model", lambda *a, **kw: load_model_calls.append(1))

    backend = FasterWhisperBackend()
    service = TranscriptionService(storage=storage, session=db_session, backend=backend)

    transcript = service.transcribe_video(asset.id)

    assert transcript.status == TranscriptStatus.NO_AUDIO
    assert transcript.segments == []
    assert load_model_calls == []  # whisper model never loaded — no audio, no work
