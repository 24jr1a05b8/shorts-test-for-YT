from __future__ import annotations

from pathlib import Path

import pytest

from app.models.transcript import Transcript, TranscriptStatus
from app.models.video_asset import AssetStatus
from app.pipeline.ingestion.service import IngestionService
from app.pipeline.transcription.backend import (
    TranscriptionBackend,
    TranscriptionResult,
    TranscriptionSegmentResult,
)
from app.pipeline.transcription.errors import (
    TranscriptionBackendError,
    VideoAssetNotFoundError,
    VideoAssetNotReadyError,
)
from app.pipeline.transcription.service import TranscriptionService


class _StubBackend(TranscriptionBackend):
    """A TranscriptionBackend the service should be indifferent to the
    implementation of — proves the service depends only on the abstract
    interface, never on faster-whisper directly."""

    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error
        self.calls: list[Path] = []

    def transcribe(self, audio_path: Path, language: str | None = None) -> TranscriptionResult:
        self.calls.append(audio_path)
        if self._error:
            raise self._error
        return self._result


def _ready_asset(storage, db_session, video_path, filename="valid.mp4"):
    service = IngestionService(storage=storage, session=db_session)
    asset = service.ingest_upload(temp_file_path=str(video_path), original_filename=filename)
    assert asset.status == AssetStatus.READY
    return asset


def _sample_result():
    return TranscriptionResult(
        language="en",
        duration_seconds=2.0,
        segments=[
            TranscriptionSegmentResult(start_time=0.0, end_time=1.0, text="hello", sequence=0),
            TranscriptionSegmentResult(start_time=1.0, end_time=2.0, text="world", sequence=1),
        ],
        model_size="small",
        device="cpu",
        compute_type="int8",
        transcription_seconds=0.8,
    )


def test_transcribe_video_missing_asset_raises(db_session, storage):
    backend = _StubBackend()
    service = TranscriptionService(storage=storage, session=db_session, backend=backend)

    with pytest.raises(VideoAssetNotFoundError):
        service.transcribe_video("does-not-exist")


def test_transcribe_video_not_ready_raises(db_session, storage, valid_video_path):
    ingestion = IngestionService(storage=storage, session=db_session)
    asset = ingestion.ingest_upload(temp_file_path=str(valid_video_path), original_filename="x.mp4")
    asset.status = AssetStatus.PROCESSING  # simulate ingestion mid-flight
    db_session.commit()

    backend = _StubBackend()
    service = TranscriptionService(storage=storage, session=db_session, backend=backend)

    with pytest.raises(VideoAssetNotReadyError):
        service.transcribe_video(asset.id)


def test_transcribe_video_no_audio_marks_status_without_calling_backend(
    db_session, storage, no_audio_video_path
):
    asset = _ready_asset(storage, db_session, no_audio_video_path, "silent.mp4")
    backend = _StubBackend(result=_sample_result())  # would fail loudly if called
    service = TranscriptionService(storage=storage, session=db_session, backend=backend)

    transcript = service.transcribe_video(asset.id)

    assert transcript.status == TranscriptStatus.NO_AUDIO
    assert transcript.segments == []
    assert backend.calls == []  # never invoked — short-circuited before ffmpeg/whisper


def test_transcribe_video_success_persists_transcript_and_segments(
    db_session, storage, valid_video_path
):
    asset = _ready_asset(storage, db_session, valid_video_path)
    backend = _StubBackend(result=_sample_result())
    service = TranscriptionService(storage=storage, session=db_session, backend=backend)

    transcript = service.transcribe_video(asset.id)

    assert transcript.status == TranscriptStatus.COMPLETE
    assert transcript.language == "en"
    assert transcript.duration_seconds == 2.0
    assert transcript.model_size == "small"
    assert transcript.realtime_factor == pytest.approx(0.8 / 2.0)
    assert len(transcript.segments) == 2
    assert [s.text for s in transcript.segments] == ["hello", "world"]
    assert [s.sequence for s in transcript.segments] == [0, 1]
    assert backend.calls == [storage.resolve(f"audio/{asset.id}.wav")]

    # Actually persisted to the DB, not just held in memory on this instance.
    reloaded = db_session.get(Transcript, transcript.id)
    assert reloaded is not None
    assert reloaded.status == TranscriptStatus.COMPLETE
    assert len(reloaded.segments) == 2


def test_transcribe_video_backend_failure_marks_transcript_failed(
    db_session, storage, valid_video_path
):
    asset = _ready_asset(storage, db_session, valid_video_path)
    backend = _StubBackend(error=TranscriptionBackendError("model blew up"))
    service = TranscriptionService(storage=storage, session=db_session, backend=backend)

    transcript = service.transcribe_video(asset.id)

    assert transcript.status == TranscriptStatus.FAILED
    assert transcript.error_code == "transcription_backend_failed"
    assert "model blew up" in transcript.error_message
    assert transcript.segments == []


def test_retranscribe_replaces_previous_segments(db_session, storage, valid_video_path):
    asset = _ready_asset(storage, db_session, valid_video_path)
    backend = _StubBackend(result=_sample_result())
    service = TranscriptionService(storage=storage, session=db_session, backend=backend)

    first = service.transcribe_video(asset.id)
    first_id = first.id
    assert len(first.segments) == 2

    smaller_result = TranscriptionResult(
        language="en",
        duration_seconds=1.0,
        segments=[TranscriptionSegmentResult(start_time=0.0, end_time=1.0, text="only one", sequence=0)],
        model_size="small",
        device="cpu",
        compute_type="int8",
        transcription_seconds=0.3,
    )
    backend._result = smaller_result

    second = service.transcribe_video(asset.id)

    # Same Transcript row reused (unique video_asset_id), not a duplicate.
    assert second.id == first_id
    assert len(second.segments) == 1
    assert second.segments[0].text == "only one"

    all_transcripts = db_session.query(Transcript).filter(Transcript.video_asset_id == asset.id).all()
    assert len(all_transcripts) == 1
