from __future__ import annotations

from pathlib import Path

import pytest

from app.pipeline.ingestion.errors import CorruptVideoError, FileNotFoundOrUnreadableError
from app.pipeline.ingestion.metadata import extract_metadata, raise_if_no_audio
from app.pipeline.ingestion.errors import NoAudioTrackError


def test_extract_metadata_valid_video(valid_video_path):
    meta = extract_metadata(valid_video_path)

    assert 2.5 <= meta.duration_seconds <= 3.5
    assert meta.width == 320
    assert meta.height == 240
    assert meta.fps > 0
    assert meta.video_codec in {"h264", "libx264"}
    assert meta.has_audio is True
    assert meta.file_size_bytes > 0


def test_extract_metadata_no_audio(no_audio_video_path):
    meta = extract_metadata(no_audio_video_path)
    assert meta.has_audio is False

    with pytest.raises(NoAudioTrackError):
        raise_if_no_audio(meta)


def test_extract_metadata_corrupt_file(corrupt_video_path):
    with pytest.raises(CorruptVideoError):
        extract_metadata(corrupt_video_path)


def test_extract_metadata_missing_file(tmp_storage_dir):
    missing = tmp_storage_dir / "does_not_exist.mp4"
    with pytest.raises(FileNotFoundOrUnreadableError):
        extract_metadata(missing)
