from __future__ import annotations

import pytest

from app.models.video_asset import AssetStatus
from app.pipeline.ingestion.service import IngestionService
from app.pipeline.transcription.audio import audio_relative_path, extract_audio
from app.pipeline.transcription.errors import AudioExtractionError, NoAudioInVideoError


def _ingest(storage, db_session, video_path, filename):
    service = IngestionService(storage=storage, session=db_session)
    asset = service.ingest_upload(temp_file_path=str(video_path), original_filename=filename)
    assert asset.status == AssetStatus.READY
    return asset


def test_extract_audio_from_valid_video(db_session, storage, valid_video_path):
    asset = _ingest(storage, db_session, valid_video_path, "valid.mp4")

    relative_path = extract_audio(asset, storage)

    assert relative_path == audio_relative_path(asset)
    assert storage.exists(relative_path)
    wav_path = storage.resolve(relative_path)
    assert wav_path.stat().st_size > 44  # more than a bare WAV header


def test_extract_audio_is_idempotent(db_session, storage, valid_video_path):
    asset = _ingest(storage, db_session, valid_video_path, "valid.mp4")

    first = extract_audio(asset, storage)
    first_mtime = storage.resolve(first).stat().st_mtime

    second = extract_audio(asset, storage)

    assert second == first
    # Reused, not re-extracted.
    assert storage.resolve(second).stat().st_mtime == first_mtime


def test_extract_audio_no_audio_track_raises_no_audio_error(db_session, storage, no_audio_video_path):
    asset = _ingest(storage, db_session, no_audio_video_path, "silent.mp4")
    assert asset.has_audio is False

    with pytest.raises(NoAudioInVideoError):
        extract_audio(asset, storage)


def test_extract_audio_missing_local_path_raises(db_session, storage, valid_video_path):
    asset = _ingest(storage, db_session, valid_video_path, "valid.mp4")
    asset.local_path = None

    with pytest.raises(AudioExtractionError):
        extract_audio(asset, storage)
